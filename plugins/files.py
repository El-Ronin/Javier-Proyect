import difflib
import os
import re
import secrets
import threading
import time
import unicodedata

DEFAULT_MAX_DOWNLOAD_MB = 100
DEFAULT_MAX_DOWNLOAD_BYTES = DEFAULT_MAX_DOWNLOAD_MB * 1024 * 1024
MAX_DOWNLOAD_BYTES = DEFAULT_MAX_DOWNLOAD_BYTES

FOLDER_ALIASES: dict[str, str] = {
    "escritorio": "desktop",
    "desktop": "desktop",
    "documentos": "documents",
    "documento": "documents",
    "documents": "documents",
    "docs": "documents",
    "descargas": "downloads",
    "descarga": "downloads",
    "downloads": "downloads",
    "imagenes": "pictures",
    "imagen": "pictures",
    "fotos": "pictures",
    "foto": "pictures",
    "pictures": "pictures",
    "musica": "music",
    "music": "music",
    "videos": "videos",
    "video": "videos",
    "todas": "all",
    "todos": "all",
    "todo": "all",
    "all": "all",
    "": "all",
}

FOLDER_LABELS: dict[str, str] = {
    "desktop": "Escritorio",
    "documents": "Documentos",
    "downloads": "Descargas",
    "pictures": "Imágenes",
    "music": "Música",
    "videos": "Videos",
}

TYPE_EXTENSIONS: dict[str, set[str]] = {
    "ppt": {".pptx", ".ppt", ".odp"},
    "pptx": {".pptx", ".ppt", ".odp"},
    "powerpoint": {".pptx", ".ppt", ".odp"},
    "presentacion": {".pptx", ".ppt", ".odp"},
    "diapositiva": {".pptx", ".ppt", ".odp"},
    "diapositivas": {".pptx", ".ppt", ".odp"},
    "pdf": {".pdf"},
    "word": {".docx", ".doc", ".odt", ".rtf"},
    "doc": {".docx", ".doc", ".odt", ".rtf"},
    "docx": {".docx", ".doc", ".odt", ".rtf"},
    "documento": {".docx", ".doc", ".odt", ".rtf"},
    "excel": {".xlsx", ".xls", ".csv", ".ods"},
    "xlsx": {".xlsx", ".xls", ".csv", ".ods"},
    "planilla": {".xlsx", ".xls", ".csv", ".ods"},
    "hoja": {".xlsx", ".xls", ".csv", ".ods"},
    "csv": {".csv", ".xlsx", ".xls"},
    "imagen": {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"},
    "imagenes": {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"},
    "foto": {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"},
    "fotos": {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"},
    "video": {".mp4", ".mkv", ".avi", ".mov", ".webm"},
    "videos": {".mp4", ".mkv", ".avi", ".mov", ".webm"},
    "audio": {".mp3", ".wav", ".flac", ".m4a", ".ogg"},
    "mp3": {".mp3", ".wav", ".flac", ".m4a", ".ogg"},
    "musica": {".mp3", ".wav", ".flac", ".m4a", ".ogg"},
    "zip": {".zip", ".rar", ".7z"},
    "comprimido": {".zip", ".rar", ".7z"},
    "rar": {".zip", ".rar", ".7z"},
    "txt": {".txt", ".md"},
    "texto": {".txt", ".md"},
    "nota": {".txt", ".md"},
    "notas": {".txt", ".md"},
}

BLOCKED_DIRS = {
    ".git",
    ".ssh",
    ".gnupg",
    ".aws",
    ".azure",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    "appdata",
    "$recycle.bin",
}

BLOCKED_FILENAMES = {
    "settings.json",
    "id_rsa",
    "id_ed25519",
    "known_hosts",
    "credentials",
    "ntuser.dat",
    "desktop.ini",
    "thumbs.db",
    ".env",
}

BLOCKED_EXTENSIONS = {
    ".key",
    ".pem",
    ".pfx",
    ".p12",
    ".kdbx",
    ".jks",
    ".keystore",
    ".env",
    ".rdp",
    ".lnk",
    ".sys",
    ".dll",
}

_STOP_WORDS = {
    "el",
    "la",
    "los",
    "las",
    "un",
    "una",
    "unos",
    "unas",
    "de",
    "del",
    "en",
    "por",
    "para",
    "mi",
    "mis",
    "archivo",
    "archivos",
    "fichero",
    "ficheros",
    "enviame",
    "manda",
    "mandame",
    "pasa",
    "pasame",
    "busca",
    "buscame",
    "trae",
    "traeme",
}

_SHELL_FOLDER_KEYS = {
    "desktop": ("Desktop", "Desktop"),
    "documents": ("Personal", "Documents"),
    "downloads": ("{374DE290-123F-4565-9164-39C4925E467B}", "Downloads"),
    "pictures": ("My Pictures", "Pictures"),
    "music": ("My Music", "Music"),
    "videos": ("My Video", "Videos"),
}


def _strip_accents(text: str) -> str:
    norm = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(ch for ch in norm if not unicodedata.combining(ch))


def _normalize_text(text: str) -> str:
    cleaned = _strip_accents(text).lower()
    cleaned = re.sub(r"[^a-z0-9._\-\s]+", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _format_size(num_bytes: int) -> str:
    size = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024.0 or unit == "GB":
            if unit == "B":
                return f"{int(size)} B"
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{int(num_bytes)} B"


def _read_windows_shell_folder(reg_value_name: str) -> str | None:
    if os.name != "nt":
        return None
    try:
        import winreg

        subkey = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey) as key:
            raw_val, _ = winreg.QueryValueEx(key, reg_value_name)
        if not isinstance(raw_val, str) or not raw_val.strip():
            return None
        expanded = os.path.expandvars(raw_val.strip())
        expanded = os.path.expanduser(expanded)
        if re.search(r"%[^%]+%", expanded):
            return None
        return os.path.abspath(expanded)
    except OSError:
        return None


def obtener_carpetas_permitidas() -> dict[str, str]:
    """Devuelve las carpetas personales del usuario existentes en disco."""
    home = os.path.expanduser("~")
    carpetas: dict[str, str] = {}
    for folder_id, (reg_name, fallback_name) in _SHELL_FOLDER_KEYS.items():
        candidate = _read_windows_shell_folder(reg_name)
        if not candidate or not os.path.isdir(candidate):
            candidate = os.path.join(home, fallback_name)
        if os.path.isdir(candidate):
            carpetas[folder_id] = os.path.realpath(candidate)
    return carpetas


def _normalizar_carpeta(carpeta: str) -> str:
    key = _normalize_text(carpeta or "")
    return FOLDER_ALIASES.get(key, "all")


def _resolver_extensiones(tipo: str, tokens: list[str]) -> tuple[set[str], list[str]]:
    expected_exts: set[str] = set()
    tipo_norm = _normalize_text(tipo or "").lstrip(".")
    if tipo_norm:
        if tipo_norm in TYPE_EXTENSIONS:
            expected_exts.update(TYPE_EXTENSIONS[tipo_norm])
        else:
            expected_exts.add(f".{tipo_norm}")

    remaining_tokens: list[str] = []
    for tok in tokens:
        clean_tok = tok.lstrip(".")
        if not tipo_norm and clean_tok in TYPE_EXTENSIONS:
            expected_exts.update(TYPE_EXTENSIONS[clean_tok])
        else:
            remaining_tokens.append(tok)

    if not remaining_tokens and tokens:
        remaining_tokens = list(tokens)

    return expected_exts, remaining_tokens


def _es_archivo_sensible(real_path: str, real_root: str) -> bool:
    rel = os.path.relpath(real_path, real_root)
    parts = [p.lower() for p in rel.split(os.sep) if p]
    if not parts:
        return True
    for part in parts[:-1]:
        if part in BLOCKED_DIRS:
            return True
    fname = parts[-1]
    if fname in BLOCKED_FILENAMES or fname.startswith(".env.") or fname.startswith("id_rsa"):
        return True
    _, ext = os.path.splitext(fname)
    if ext in BLOCKED_EXTENSIONS:
        return True
    return False


def _check_ruta_base(
    path: str, allowed_roots: dict[str, str] | None = None
) -> tuple[bool, int]:
    if not path or not isinstance(path, str):
        return False, 0
    roots = allowed_roots if allowed_roots is not None else obtener_carpetas_permitidas()
    if not roots:
        return False, 0

    try:
        real_path = os.path.realpath(path)
    except OSError:
        return False, 0

    if not os.path.isfile(real_path):
        return False, 0

    try:
        size = os.path.getsize(real_path)
    except OSError:
        return False, 0

    for root in roots.values():
        try:
            real_root = os.path.realpath(root)
            if os.path.commonpath([real_path, real_root]) == real_root:
                if _es_archivo_sensible(real_path, real_root):
                    return False, 0
                return True, size
        except (OSError, ValueError):
            continue
    return False, 0


def es_ruta_permitida(
    path: str,
    allowed_roots: dict[str, str] | None = None,
    max_bytes: int | None = DEFAULT_MAX_DOWNLOAD_BYTES,
) -> bool:
    """Verifica contención dentro de carpetas personales, tamaño y ausencia de archivos sensibles."""
    ok, size = _check_ruta_base(path, allowed_roots=allowed_roots)
    if not ok:
        return False
    limit = DEFAULT_MAX_DOWNLOAD_BYTES if max_bytes is None else max(1, int(max_bytes))
    return size <= limit


def _score_candidate(
    filename: str,
    rel_path: str,
    ext: str,
    mtime: float,
    query_norm: str,
    name_tokens: list[str],
    expected_exts: set[str],
    now: float,
) -> float:
    fname_norm = _normalize_text(filename)
    stem_norm = _normalize_text(os.path.splitext(filename)[0])
    rel_norm = _normalize_text(rel_path)

    ext_match = bool(expected_exts and ext in expected_exts)
    if expected_exts and not ext_match and not name_tokens:
        return 0.0

    score = 0.0
    if ext_match:
        score += 35.0
    elif expected_exts:
        # Penaliza fuertemente cuando se pidió un tipo concreto y no coincide
        score -= 18.0

    if query_norm and query_norm == stem_norm:
        score += 90.0
    elif query_norm and query_norm in fname_norm:
        score += 62.0

    matched_tokens = 0
    for tok in name_tokens:
        if tok in stem_norm:
            matched_tokens += 1
            score += 28.0
        elif tok in fname_norm:
            matched_tokens += 1
            score += 22.0
        elif tok in rel_norm:
            matched_tokens += 1
            score += 10.0

    if name_tokens:
        coverage = matched_tokens / len(name_tokens)
        score += coverage * 25.0
        target_for_fuzzy = " ".join(name_tokens)
        ratio = difflib.SequenceMatcher(None, target_for_fuzzy, stem_norm).ratio()
        if ratio >= 0.45:
            score += ratio * 28.0
    elif ext_match:
        score += 25.0

    # Si hay tokens de búsqueda y ninguno ni el fuzzy ni la extensión superaron el umbral
    if name_tokens and matched_tokens == 0:
        ratio = difflib.SequenceMatcher(None, " ".join(name_tokens), stem_norm).ratio()
        if ratio < 0.55 and not ext_match:
            return 0.0

    # Desempate suave por archivo más reciente (hasta +5 pts)
    age_days = max(0.0, (now - mtime) / 86400.0)
    score += max(0.0, 5.0 - min(5.0, age_days * 0.1))

    return score


def buscar_archivos(
    consulta: str = "",
    carpeta: str = "todas",
    tipo: str = "",
    limite: int = 5,
    max_profundidad: int = 4,
    allowed_roots: dict[str, str] | None = None,
    max_bytes: int | None = DEFAULT_MAX_DOWNLOAD_BYTES,
) -> list[dict]:
    """Busca archivos del usuario de forma segura y acotada en carpetas personales."""
    limit_bytes = DEFAULT_MAX_DOWNLOAD_BYTES if max_bytes is None else max(1, int(max_bytes))
    roots = allowed_roots if allowed_roots is not None else obtener_carpetas_permitidas()
    if not roots:
        return []

    carpeta_key = _normalizar_carpeta(carpeta)
    if carpeta_key != "all" and carpeta_key in roots:
        target_roots = [(carpeta_key, roots[carpeta_key])]
    else:
        target_roots = list(roots.items())

    raw_tokens = [
        t for t in _normalize_text(consulta).split() if t and t not in _STOP_WORDS
    ]
    expected_exts, name_tokens = _resolver_extensiones(tipo, raw_tokens)
    query_norm = " ".join(name_tokens)

    limite = max(1, min(20, int(limite or 5)))
    max_profundidad = max(0, min(6, int(max_profundidad)))

    resultados: list[dict] = []
    scanned = 0
    max_files = 15000
    deadline = time.monotonic() + 3.0
    now = time.time()

    for folder_id, root_path in target_roots:
        real_root = os.path.realpath(root_path)
        if not os.path.isdir(real_root):
            continue
        root_depth = real_root.rstrip(os.sep).count(os.sep)

        for dirpath, dirnames, filenames in os.walk(real_root, followlinks=False):
            if time.monotonic() > deadline or scanned >= max_files:
                break

            cur_depth = os.path.realpath(dirpath).rstrip(os.sep).count(os.sep) - root_depth
            if cur_depth >= max_profundidad:
                dirnames[:] = []
            else:
                dirnames[:] = [
                    d
                    for d in dirnames
                    if d.lower() not in BLOCKED_DIRS
                    and not d.startswith(".")
                    and not os.path.islink(os.path.join(dirpath, d))
                ]

            for fname in filenames:
                if time.monotonic() > deadline or scanned >= max_files:
                    break
                scanned += 1
                full_path = os.path.join(dirpath, fname)
                if os.path.islink(full_path):
                    continue
                ok_base, file_size = _check_ruta_base(
                    full_path, allowed_roots={folder_id: real_root}
                )
                if not ok_base:
                    continue

                ext = os.path.splitext(fname)[1].lower()
                try:
                    stat = os.stat(full_path)
                except OSError:
                    continue

                rel_path = os.path.relpath(full_path, real_root)
                score = _score_candidate(
                    filename=fname,
                    rel_path=rel_path,
                    ext=ext,
                    mtime=stat.st_mtime,
                    query_norm=query_norm,
                    name_tokens=name_tokens,
                    expected_exts=expected_exts,
                    now=now,
                )
                if score <= 0.0:
                    continue

                resultados.append(
                    {
                        "nombre": fname,
                        "carpeta": FOLDER_LABELS.get(folder_id, folder_id),
                        "ruta_relativa": rel_path,
                        "tamano_bytes": file_size,
                        "tamano_texto": _format_size(file_size),
                        "modificado_epoch": stat.st_mtime,
                        "extension": ext,
                        "puntaje": round(score, 2),
                        "demasiado_grande": file_size > limit_bytes,
                        "ruta_absoluta": os.path.realpath(full_path),
                    }
                )

    resultados.sort(key=lambda item: (item["puntaje"], item["modificado_epoch"]), reverse=True)
    return resultados[:limite]


class FileShareStore:
    """Almacén en memoria de tokens temporales para descargas seguras desde el chat."""

    def __init__(self, ttl_seconds: int = 1800, max_entries: int = 200):
        self.ttl_seconds = int(ttl_seconds)
        self.max_entries = int(max_entries)
        self._lock = threading.Lock()
        self._entries: dict[str, dict] = {}

    def _prune_locked(self, now: float) -> int:
        expired = [k for k, v in self._entries.items() if v["expires_at"] <= now]
        for k in expired:
            self._entries.pop(k, None)
        removed = len(expired)
        while len(self._entries) >= self.max_entries:
            oldest_key = min(self._entries, key=lambda k: self._entries[k]["created_at"])
            self._entries.pop(oldest_key, None)
            removed += 1
        return removed

    def prune(self) -> int:
        now = time.monotonic()
        with self._lock:
            return self._prune_locked(now)

    def register(self, file_info: dict) -> dict:
        now = time.monotonic()
        token = secrets.token_urlsafe(24)
        entry = {
            "path": file_info["ruta_absoluta"],
            "nombre": file_info["nombre"],
            "carpeta": file_info.get("carpeta", ""),
            "tamano_texto": file_info.get("tamano_texto", ""),
            "extension": file_info.get("extension", ""),
            "created_at": now,
            "expires_at": now + self.ttl_seconds,
        }
        with self._lock:
            self._prune_locked(now)
            self._entries[token] = entry

        return {
            "token": token,
            "nombre": entry["nombre"],
            "carpeta": entry["carpeta"],
            "tamano_texto": entry["tamano_texto"],
            "extension": entry["extension"],
            "url": f"/api/asistente/archivo/{token}",
        }

    def resolve(
        self,
        token: str,
        allowed_roots: dict[str, str] | None = None,
        max_bytes: int | None = DEFAULT_MAX_DOWNLOAD_BYTES,
    ) -> tuple[str | None, str | None]:
        if not token or not isinstance(token, str):
            return None, None
        now = time.monotonic()
        with self._lock:
            self._prune_locked(now)
            entry = self._entries.get(token)
            if not entry:
                return None, None
            path = entry["path"]
            nombre = entry["nombre"]

        if not es_ruta_permitida(path, allowed_roots=allowed_roots, max_bytes=max_bytes):
            return None, None
        return path, nombre
