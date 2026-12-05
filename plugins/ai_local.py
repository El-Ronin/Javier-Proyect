import atexit
import gzip
import hashlib
import html
import json
import logging
import os
import re
import secrets
import shutil
import socket
import subprocess
import tarfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

import psutil

from plugins.local_hardware import (
    evaluate_model_compatibility,
    get_pc_hardware_profile,
    inspect_gguf_file,
    parse_model_filename_hints,
    sanitize_local_model_config,
)
from runtime_paths import (
    DEFAULT_LOCAL_MODEL_ID,
    get_ai_bin_dir,
    get_ai_bundles_dir,
    get_ai_models_dir,
    get_bundled_ai_assets_dir,
    get_llama_server_path,
    get_log_dir,
)
from version import APP_VERSION

LLAMA_CPP_REPO = "ggml-org/llama.cpp"
LLAMA_CPP_API_LATEST = f"https://api.github.com/repos/{LLAMA_CPP_REPO}/releases/latest"
LLAMA_CPP_API_RELEASES = f"https://api.github.com/repos/{LLAMA_CPP_REPO}/releases?per_page=8"
LLAMA_CPP_WEB_LATEST = f"https://github.com/{LLAMA_CPP_REPO}/releases/latest"
LLAMA_CPP_RELEASES_URL = f"https://github.com/{LLAMA_CPP_REPO}/releases"
LLAMA_CPP_EXPANDED_ASSETS_TMPL = f"https://github.com/{LLAMA_CPP_REPO}/releases/expanded_assets/{{tag}}"
LLAMA_ALLOWED_PREFIX = f"https://github.com/{LLAMA_CPP_REPO}/releases/download/"
HF_BROWSE_GGUF_URL = "https://huggingface.co/models?library=gguf&sort=trending"

CUSTOM_MODEL_PREFIX = "custom:"
CUSTOM_DOWNLOAD_ALLOWED_HOSTS = (
    "huggingface.co",
    "hf.co",
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
)
_CUSTOM_FILENAME_SAFE_RE = re.compile(r"[^A-Za-z0-9._-]+")

_LLAMA_EXCLUDE_TOKENS = (
    "arm64",
    "aarch64",
    "macos",
    "darwin",
    "ubuntu",
    "linux",
    "cudart",
    "xcframework",
    "src",
    "source",
    ".sha256",
    ".sig",
    ".asc",
)
_LLAMA_GPU_BACKENDS = ("cuda", "rocm", "hip", "sycl", "vulkan", "openvino")
_LLAMA_NON_CPU_BACKENDS = ("cuda", "rocm", "hip", "sycl", "openvino")

LOCAL_MODELS: dict[str, dict] = {
    "llama-3.2-1b": {
        "id": "llama-3.2-1b",
        "name": "Llama 3.2 1B (Rápido · ~0.8 GB)",
        "short_name": "Llama 3.2 1B",
        "size_label": "~0.8 GB",
        "size_gb": 0.81,
        "params_b": 1.2,
        "quant": "Q4_K_M",
        "architecture": "llama",
        "context_length_max": 32768,
        "block_count": 16,
        "head_count": 32,
        "head_count_kv": 8,
        "head_dim": 64,
        "filename": "Llama-3.2-1B-Instruct-Q4_K_M.gguf",
        "source_provider": "Hugging Face · Bartowski (Llama 3.2)",
        "repo_url": "https://huggingface.co/bartowski/Llama-3.2-1B-Instruct-GGUF",
        "url": "https://huggingface.co/bartowski/Llama-3.2-1B-Instruct-GGUF/resolve/main/Llama-3.2-1B-Instruct-Q4_K_M.gguf",
        "fallback_urls": [
            "https://huggingface.co/lmstudio-community/Llama-3.2-1B-Instruct-GGUF/resolve/main/Llama-3.2-1B-Instruct-Q4_K_M.gguf",
        ],
        "bundle_names": [
            "Llama-3.2-1B-Instruct-Q4_K_M.gguf.zip",
            "Llama-3.2-1B-Instruct-Q4_K_M.gguf.gz",
            "Llama-3.2-1B-Instruct-Q4_K_M.gguf",
            "llama-3.2-1b.zip",
        ],
        "description": "Modelo ultracompacto ideal para equipos con 4–8 GB de RAM o respuesta inmediata.",
        "min_bytes": 300 * 1024 * 1024,
        "recommended": False,
    },
    "qwen2.5-1.5b": {
        "id": "qwen2.5-1.5b",
        "name": "Qwen 2.5 1.5B (Ligero · ~1.1 GB)",
        "short_name": "Qwen 2.5 1.5B",
        "size_label": "~1.1 GB",
        "size_gb": 1.12,
        "params_b": 1.5,
        "quant": "Q4_K_M",
        "architecture": "qwen2",
        "context_length_max": 32768,
        "block_count": 28,
        "head_count": 12,
        "head_count_kv": 2,
        "head_dim": 128,
        "filename": "qwen2.5-1.5b-instruct-q4_k_m.gguf",
        "source_provider": "Hugging Face · Qwen Oficial",
        "repo_url": "https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF",
        "url": "https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/qwen2.5-1.5b-instruct-q4_k_m.gguf",
        "fallback_urls": [
            "https://huggingface.co/bartowski/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/Qwen2.5-1.5B-Instruct-Q4_K_M.gguf",
        ],
        "bundle_names": [
            "qwen2.5-1.5b-instruct-q4_k_m.gguf.zip",
            "qwen2.5-1.5b-instruct-q4_k_m.gguf.gz",
            "qwen2.5-1.5b-instruct-q4_k_m.gguf",
            "qwen2.5-1.5b.zip",
        ],
        "description": "Buen equilibrio en español y seguimiento de instrucciones con bajo consumo de RAM.",
        "min_bytes": 400 * 1024 * 1024,
        "recommended": False,
    },
    "qwen2.5-3b": {
        "id": "qwen2.5-3b",
        "name": "Qwen 2.5 3B (Recomendado · ~1.9 GB)",
        "short_name": "Qwen 2.5 3B",
        "size_label": "~1.9 GB",
        "size_gb": 1.93,
        "params_b": 3.0,
        "quant": "Q4_K_M",
        "architecture": "qwen2",
        "context_length_max": 32768,
        "block_count": 36,
        "head_count": 16,
        "head_count_kv": 2,
        "head_dim": 128,
        "filename": "qwen2.5-3b-instruct-q4_k_m.gguf",
        "source_provider": "Hugging Face · Qwen Oficial",
        "repo_url": "https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF",
        "url": "https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF/resolve/main/qwen2.5-3b-instruct-q4_k_m.gguf",
        "fallback_urls": [
            "https://huggingface.co/bartowski/Qwen2.5-3B-Instruct-GGUF/resolve/main/Qwen2.5-3B-Instruct-Q4_K_M.gguf",
        ],
        "bundle_names": [
            "qwen2.5-3b-instruct-q4_k_m.gguf.zip",
            "qwen2.5-3b-instruct-q4_k_m.gguf.gz",
            "qwen2.5-3b-instruct-q4_k_m.gguf",
            "qwen2.5-3b.zip",
        ],
        "description": "Modelo recomendado para uso diario: precisión sólida en español y ejecución de herramientas.",
        "min_bytes": 800 * 1024 * 1024,
        "recommended": True,
    },
}


class DownloadCancelledError(Exception):
    pass


def is_valid_custom_model_id(model_id: str) -> bool:
    if not isinstance(model_id, str) or not model_id.startswith(CUSTOM_MODEL_PREFIX):
        return False
    fname = model_id[len(CUSTOM_MODEL_PREFIX):]
    if not fname or "/" in fname or "\\" in fname or ".." in fname:
        return False
    if not fname.lower().endswith(".gguf"):
        return False
    return bool(re.fullmatch(r"[A-Za-z0-9._-]{3,140}", fname))


def _sanitize_gguf_filename(raw_name: str, fallback: str = "modelo_personalizado.gguf") -> str:
    base = os.path.basename(str(raw_name or "").strip())
    if not base:
        base = fallback
    clean = _CUSTOM_FILENAME_SAFE_RE.sub("_", base).strip("._")
    if not clean:
        clean = "modelo_personalizado"
    if not clean.lower().endswith(".gguf"):
        clean = f"{clean}.gguf"
    if len(clean) > 130:
        stem = clean[:-5][:125]
        clean = f"{stem}.gguf"
    return clean


def _unique_dest_path(directory: str, filename: str) -> str:
    os.makedirs(directory, exist_ok=True)
    candidate = os.path.join(directory, filename)
    if not os.path.exists(candidate):
        return candidate
    stem, ext = os.path.splitext(filename)
    for idx in range(1, 100):
        cand = os.path.join(directory, f"{stem}_{idx}{ext}")
        if not os.path.exists(cand):
            return cand
    return os.path.join(directory, f"{stem}_{secrets.token_hex(3)}{ext}")


def _validate_custom_download_url(url: str) -> str:
    clean = str(url or "").strip()
    if not clean or "\r" in clean or "\n" in clean:
        raise ValueError("La URL proporcionada no es válida.")
    parsed = urllib.parse.urlparse(clean)
    if parsed.scheme.lower() != "https":
        raise ValueError("Solo se permiten URLs seguras con protocolo HTTPS.")
    host = (parsed.hostname or "").strip().lower()
    if not host or not any(
        host == allowed or host.endswith("." + allowed)
        for allowed in CUSTOM_DOWNLOAD_ALLOWED_HOSTS
    ):
        raise ValueError(
            "Fuente no permitida. Usa enlaces directos de Hugging Face (huggingface.co) o GitHub Releases (github.com)."
        )
    if ".." in urllib.parse.unquote(parsed.path or ""):
        raise ValueError("La ruta de la URL contiene segmentos no permitidos.")
    # Convertir enlaces /blob/ de Hugging Face a /resolve/ automáticamente si el usuario pegó la vista web
    if host in ("huggingface.co", "hf.co") and "/blob/" in parsed.path:
        new_path = parsed.path.replace("/blob/", "/resolve/", 1)
        clean = urllib.parse.urlunparse(parsed._replace(path=new_path))
    return clean


def _pick_windows_llama_asset(assets: list[dict], prefer_gpu: bool = False) -> dict | None:
    if not isinstance(assets, list):
        return None

    candidates: list[tuple[int, dict]] = []
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        name = (asset.get("name") or "").strip().lower()
        if not name:
            continue
        is_zip = name.endswith(".zip")
        is_tar = name.endswith(".tar.gz") or name.endswith(".tgz")
        if not (is_zip or is_tar):
            continue
        if any(bad in name for bad in _LLAMA_EXCLUDE_TOKENS):
            continue
        if "win" not in name:
            continue
        if not any(arch in name for arch in ("x64", "x86_64", "amd64")):
            continue

        has_gpu = any(b in name for b in _LLAMA_GPU_BACKENDS)
        has_non_cpu_gpu = any(b in name for b in _LLAMA_NON_CPU_BACKENDS)

        if prefer_gpu:
            if "vulkan" in name and not has_non_cpu_gpu:
                prio = 1 if is_zip else 2
            elif "cpu" in name and not has_gpu:
                prio = 3 if is_zip else 4
            elif "avx2" in name and not has_gpu:
                prio = 5
            elif any(tok in name for tok in ("avx", "noavx", "openblas")) and "avx512" not in name and not has_gpu:
                prio = 6
            elif "bin-win" in name and not has_gpu:
                prio = 7
            else:
                continue
        else:
            if "cpu" in name and not has_gpu:
                prio = 1 if is_zip else 2
            elif "avx2" in name and not has_gpu:
                prio = 3
            elif any(tok in name for tok in ("avx", "noavx", "openblas")) and "avx512" not in name and not has_gpu:
                prio = 4
            elif "vulkan" in name and not has_non_cpu_gpu:
                prio = 5
            elif "bin-win" in name and not has_gpu:
                prio = 6
            else:
                continue

        candidates.append((prio, asset))

    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    return candidates[0][1]


def _validate_llama_asset(asset: dict) -> tuple[str, str | None]:
    download_url = asset.get("browser_download_url")
    if (
        not isinstance(download_url, str)
        or not download_url.startswith(LLAMA_ALLOWED_PREFIX)
        or "\r" in download_url
        or "\n" in download_url
        or ".." in urllib.parse.unquote(urllib.parse.urlparse(download_url).path)
    ):
        raise ValueError("URL de descarga de llama.cpp no permitida.")

    expected_sha256: str | None = None
    digest_field = asset.get("digest")
    if isinstance(digest_field, str):
        m = re.fullmatch(r"sha256:([0-9a-fA-F]{64})", digest_field.strip())
        if m:
            expected_sha256 = m.group(1).lower()

    return download_url, expected_sha256


def _extract_llama_release(payload: dict | list, prefer_gpu: bool = False) -> tuple[str, str | None]:
    if isinstance(payload, dict):
        target_asset = _pick_windows_llama_asset(payload.get("assets") or [], prefer_gpu=prefer_gpu)
        if not target_asset:
            tag = payload.get("tag_name") or "latest"
            sample = [str(a.get("name") or "") for a in (payload.get("assets") or [])[:12] if isinstance(a, dict)]
            logging.getLogger("javier.ai_local").warning(
                "Sin binario Windows x64 en release %s (assets: %s)", tag, sample
            )
            raise ValueError("No se encontró un binario compatible de Windows x64 en las releases recientes de llama.cpp.")
        return _validate_llama_asset(target_asset)

    if not isinstance(payload, list):
        raise ValueError("Respuesta de release de llama.cpp inválida.")

    stable_releases = [
        r for r in payload
        if isinstance(r, dict) and not r.get("draft") and not r.get("prerelease")
    ]
    pre_releases = [
        r for r in payload
        if isinstance(r, dict) and not r.get("draft") and r.get("prerelease")
    ]

    inspected: list[str] = []
    for rel in stable_releases + pre_releases:
        tag = str(rel.get("tag_name") or "?")
        assets = rel.get("assets") or []
        inspected.append(f"{tag}({len(assets)})")
        target_asset = _pick_windows_llama_asset(assets, prefer_gpu=prefer_gpu)
        if target_asset:
            return _validate_llama_asset(target_asset)

    logging.getLogger("javier.ai_local").warning(
        "No se encontró binario Windows x64 en releases recientes de llama.cpp: %s",
        ", ".join(inspected[:10]),
    )
    raise ValueError("No se encontró un binario compatible de Windows x64 en las releases recientes de llama.cpp.")


def _safe_extract_llama_zip(zip_path: str, dest_dir: str) -> str:
    os.makedirs(dest_dir, exist_ok=True)
    real_dest = os.path.realpath(dest_dir)

    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            if member.is_dir():
                continue
            raw_name = member.filename.replace("\\", "/")
            if raw_name.startswith("/") or ":" in raw_name:
                raise ValueError(f"Entrada zip no permitida: {member.filename}")
            candidate_target = os.path.realpath(os.path.join(real_dest, raw_name))
            try:
                common = os.path.commonpath([real_dest, candidate_target])
            except ValueError as exc:
                raise ValueError(f"Ruta zip inválida: {member.filename}") from exc
            if common != real_dest:
                raise ValueError(f"Zip-slip detectado en entrada: {member.filename}")

            base = os.path.basename(raw_name)
            if not base:
                continue
            ext = os.path.splitext(base)[1].lower()
            if ext not in (".exe", ".dll"):
                continue

            out_path = os.path.realpath(os.path.join(real_dest, base))
            if os.path.commonpath([real_dest, out_path]) != real_dest:
                raise ValueError(f"Destino de extracción no permitido: {base}")

            with zf.open(member, "r") as src, open(out_path, "wb") as dst:
                while True:
                    chunk = src.read(65536)
                    if not chunk:
                        break
                    dst.write(chunk)

    server_exe = os.path.join(real_dest, "llama-server.exe")
    if not os.path.isfile(server_exe):
        raise ValueError("El archivo zip de llama.cpp no contiene llama-server.exe.")

    with open(server_exe, "rb") as f:
        magic = f.read(2)
    if magic != b"MZ":
        raise ValueError("llama-server.exe extraído no es un ejecutable Windows válido (MZ).")

    return server_exe


def _safe_extract_llama_tar_gz(tar_path: str, dest_dir: str) -> str:
    os.makedirs(dest_dir, exist_ok=True)
    real_dest = os.path.realpath(dest_dir)

    with tarfile.open(tar_path, "r:gz") as tf:
        for member in tf.getmembers():
            if member.isdir():
                continue
            if member.issym() or member.islnk() or not member.isreg():
                raise ValueError(f"Entrada tar no permitida: {member.name}")
            raw_name = member.name.replace("\\", "/")
            if raw_name.startswith("/") or ":" in raw_name or ".." in raw_name.split("/"):
                raise ValueError(f"Entrada tar no permitida: {member.name}")
            candidate_target = os.path.realpath(os.path.join(real_dest, raw_name))
            try:
                common = os.path.commonpath([real_dest, candidate_target])
            except ValueError as exc:
                raise ValueError(f"Ruta tar inválida: {member.name}") from exc
            if common != real_dest:
                raise ValueError(f"Tar-slip detectado en entrada: {member.name}")

            base = os.path.basename(raw_name)
            if not base:
                continue
            ext = os.path.splitext(base)[1].lower()
            if ext not in (".exe", ".dll"):
                continue

            out_path = os.path.realpath(os.path.join(real_dest, base))
            if os.path.commonpath([real_dest, out_path]) != real_dest:
                raise ValueError(f"Destino de extracción no permitido: {base}")

            src = tf.extractfile(member)
            if src is None:
                continue
            with src, open(out_path, "wb") as dst:
                while True:
                    chunk = src.read(65536)
                    if not chunk:
                        break
                    dst.write(chunk)

    server_exe = os.path.join(real_dest, "llama-server.exe")
    if not os.path.isfile(server_exe):
        raise ValueError("El archivo tar.gz de llama.cpp no contiene llama-server.exe.")

    with open(server_exe, "rb") as f:
        magic = f.read(2)
    if magic != b"MZ":
        raise ValueError("llama-server.exe extraído no es un ejecutable Windows válido (MZ).")

    return server_exe


def _safe_extract_llama_archive(archive_path: str, dest_dir: str) -> str:
    low = archive_path.lower()
    if low.endswith(".tar.gz") or low.endswith(".tgz"):
        return _safe_extract_llama_tar_gz(archive_path, dest_dir)
    return _safe_extract_llama_zip(archive_path, dest_dir)


def _safe_extract_model_archive(
    archive_path: str,
    dest_gguf_path: str,
    progress_cb=None,
) -> str:
    """Extrae o copia de forma segura un modelo .gguf desde .zip, .gz o .gguf directo."""
    os.makedirs(os.path.dirname(os.path.abspath(dest_gguf_path)), exist_ok=True)
    part_path = dest_gguf_path + ".part"
    if os.path.exists(part_path):
        try:
            os.remove(part_path)
        except OSError:
            pass

    low = archive_path.lower()
    try:
        if low.endswith(".zip"):
            with zipfile.ZipFile(archive_path, "r") as zf:
                gguf_members = []
                for member in zf.infolist():
                    if member.is_dir():
                        continue
                    raw_name = member.filename.replace("\\", "/")
                    if raw_name.startswith("/") or ":" in raw_name or ".." in raw_name.split("/"):
                        raise ValueError(f"Entrada zip no permitida: {member.filename}")
                    if raw_name.lower().endswith(".gguf"):
                        gguf_members.append(member)
                if not gguf_members:
                    raise ValueError("El archivo ZIP no contiene ningún modelo .gguf válido.")
                target_member = max(gguf_members, key=lambda m: m.file_size)
                total = max(1, int(target_member.file_size or 0))
                copied = 0
                with zf.open(target_member, "r") as src, open(part_path, "wb") as dst:
                    while True:
                        chunk = src.read(262144)
                        if not chunk:
                            break
                        dst.write(chunk)
                        copied += len(chunk)
                        if progress_cb:
                            progress_cb(copied, total)
        elif low.endswith(".gz"):
            total = max(1, os.path.getsize(archive_path) * 2)
            copied = 0
            with gzip.open(archive_path, "rb") as src, open(part_path, "wb") as dst:
                while True:
                    chunk = src.read(262144)
                    if not chunk:
                        break
                    dst.write(chunk)
                    copied += len(chunk)
                    if progress_cb:
                        progress_cb(min(copied, total), total)
        elif low.endswith(".gguf"):
            total = max(1, os.path.getsize(archive_path))
            copied = 0
            with open(archive_path, "rb") as src, open(part_path, "wb") as dst:
                while True:
                    chunk = src.read(262144)
                    if not chunk:
                        break
                    dst.write(chunk)
                    copied += len(chunk)
                    if progress_cb:
                        progress_cb(copied, total)
        else:
            raise ValueError("Formato no compatible. Usa archivos .gguf, .zip o .gguf.gz.")

        with open(part_path, "rb") as mf:
            if mf.read(4) != b"GGUF":
                raise ValueError("El archivo extraído no tiene una cabecera GGUF válida.")

        os.replace(part_path, dest_gguf_path)
        return dest_gguf_path
    except Exception:
        if os.path.exists(part_path):
            try:
                os.remove(part_path)
            except OSError:
                pass
        raise


def _bundle_search_dirs() -> list[str]:
    dirs = [get_ai_bundles_dir(), get_bundled_ai_assets_dir()]
    unique: list[str] = []
    seen: set[str] = set()
    for d in dirs:
        norm = os.path.normcase(os.path.abspath(d))
        if norm not in seen:
            seen.add(norm)
            unique.append(d)
    return unique


def find_runtime_bundle(prefer_gpu: bool = False) -> str | None:
    """Busca un paquete comprimido local de llama.cpp en ai/bundles o ai_bundles."""
    candidates: list[tuple[int, str]] = []
    for d in _bundle_search_dirs():
        if not os.path.isdir(d):
            continue
        try:
            entries = os.listdir(d)
        except OSError:
            continue
        for fname in entries:
            full = os.path.join(d, fname)
            if not os.path.isfile(full):
                continue
            low = fname.lower()
            if not (low.endswith(".zip") or low.endswith(".tar.gz") or low.endswith(".tgz")):
                continue
            if "llama" not in low or "win" not in low:
                continue
            if prefer_gpu and "vulkan" in low:
                prio = 0
            elif not prefer_gpu and "cpu" in low:
                prio = 0
            else:
                prio = 1
            candidates.append((prio, full))
    if not candidates:
        return None
    candidates.sort(key=lambda x: x[0])
    return candidates[0][1]


def find_model_bundle(model_id: str) -> str | None:
    """Busca un paquete comprimido local (.zip, .gz o .gguf) para un modelo del catálogo."""
    meta = LOCAL_MODELS.get(model_id)
    if not meta:
        return None
    names = [n.lower() for n in meta.get("bundle_names", [])]
    base_fn = meta["filename"].lower()
    for d in _bundle_search_dirs():
        if not os.path.isdir(d):
            continue
        try:
            entries = os.listdir(d)
        except OSError:
            continue
        by_low = {f.lower(): os.path.join(d, f) for f in entries if os.path.isfile(os.path.join(d, f))}
        for cand in names:
            if cand in by_low:
                return by_low[cand]
        for low_name, full in by_low.items():
            if base_fn in low_name and low_name.endswith((".zip", ".gz", ".gguf")):
                return full
    return None


def _pick_loopback_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])
    finally:
        try:
            sock.close()
        except OSError:
            pass


def _read_tail_text(path: str, max_bytes: int = 2048) -> str:
    if not path or not os.path.isfile(path):
        return ""
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            if size > max_bytes:
                f.seek(size - max_bytes)
            raw = f.read(max_bytes)
        lines = [ln.strip() for ln in raw.decode("utf-8", errors="replace").splitlines() if ln.strip()]
        return " | ".join(lines[-3:])
    except OSError:
        return ""


class LocalLLMManager:
    """Gestor bajo demanda para llama-server.exe, catálogo oficial y modelos GGUF locales."""

    def __init__(self, logger: logging.Logger | None = None):
        self.logger = logger or logging.getLogger("javier.ai_local")
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._stderr_handle = None
        self._port: int | None = None
        self._running_model: str | None = None
        self._last_used_mono: float = 0.0
        self._idle_timeout_min: int = 5
        self._active_requests: int = 0
        self._shutting_down = False

        self._downloading = False
        self._downloading_model: str | None = None
        self._cancel_event = threading.Event()
        self._download_thread: threading.Thread | None = None
        self._download_pct = 0
        self._download_stage = ""
        self._error = ""
        self._starting = False

        self._custom_meta_cache: dict[str, tuple[int, int, dict]] = {}
        self._watchdog_thread: threading.Thread | None = None
        atexit.register(self.shutdown)

    def clear_error(self) -> None:
        with self._lock:
            self._error = ""

    def _runtime_meta_path(self) -> str:
        return os.path.join(get_ai_bin_dir(), "runtime_meta.json")

    def _read_runtime_meta(self) -> dict:
        meta_path = self._runtime_meta_path()
        if os.path.isfile(meta_path):
            try:
                with open(meta_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    return data
            except (OSError, ValueError):
                pass
        bin_dir = get_ai_bin_dir()
        has_vulkan = os.path.isfile(os.path.join(bin_dir, "ggml-vulkan.dll"))
        return {"backend": "vulkan" if has_vulkan else "cpu", "source_url": "", "from_bundle": False}

    def _write_runtime_meta(self, backend: str, source_url: str = "", from_bundle: bool = False) -> None:
        os.makedirs(get_ai_bin_dir(), exist_ok=True)
        try:
            with open(self._runtime_meta_path(), "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "backend": backend,
                        "source_url": source_url,
                        "from_bundle": bool(from_bundle),
                    },
                    f,
                    indent=2,
                )
        except OSError:
            pass

    def _resolve_model_path(self, model_id: str) -> str:
        models_dir = os.path.realpath(get_ai_models_dir())
        if model_id in LOCAL_MODELS:
            target = os.path.realpath(os.path.join(models_dir, LOCAL_MODELS[model_id]["filename"]))
        elif is_valid_custom_model_id(model_id):
            fname = model_id[len(CUSTOM_MODEL_PREFIX):]
            target = os.path.realpath(os.path.join(models_dir, fname))
        else:
            target = os.path.realpath(os.path.join(models_dir, LOCAL_MODELS[DEFAULT_LOCAL_MODEL_ID]["filename"]))
        if os.path.commonpath([models_dir, target]) != models_dir:
            raise ValueError("Ruta de modelo fuera del directorio permitido.")
        return target

    def _model_path(self, model_id: str) -> str:
        return self._resolve_model_path(model_id)

    def is_runtime_ready(self) -> bool:
        path = get_llama_server_path()
        return os.path.isfile(path) and os.path.getsize(path) > 1024 * 1024

    def is_valid_model_id(self, model_id: str) -> bool:
        return (model_id in LOCAL_MODELS) or is_valid_custom_model_id(model_id)

    def is_model_installed(self, model_id: str) -> bool:
        if not self.is_valid_model_id(model_id):
            return False
        try:
            path = self._resolve_model_path(model_id)
        except ValueError:
            return False
        return os.path.isfile(path) and os.path.getsize(path) > 1024 * 1024

    def scan_custom_models(self) -> list[dict]:
        """Descubre archivos .gguf añadidos manualmente o importados por el usuario en ai/models/."""
        models_dir = get_ai_models_dir()
        if not os.path.isdir(models_dir):
            return []
        known_files = {meta["filename"].lower() for meta in LOCAL_MODELS.values()}
        found: list[dict] = []
        try:
            entries = sorted(os.listdir(models_dir), key=str.lower)
        except OSError:
            return []

        for fname in entries:
            low = fname.lower()
            if not low.endswith(".gguf") or low in known_files:
                continue
            mid = f"{CUSTOM_MODEL_PREFIX}{fname}"
            if not is_valid_custom_model_id(mid):
                continue
            full_path = os.path.join(models_dir, fname)
            if not os.path.isfile(full_path):
                continue
            try:
                st = os.stat(full_path)
            except OSError:
                continue
            if st.st_size < 1024 * 1024:
                continue

            cached = self._custom_meta_cache.get(full_path)
            if cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
                gguf = dict(cached[2])
            else:
                gguf = inspect_gguf_file(full_path)
                self._custom_meta_cache[full_path] = (st.st_mtime_ns, st.st_size, dict(gguf))

            if not gguf.get("valid"):
                continue

            size_gb = gguf.get("file_size_gb") or round(st.st_size / (1024 ** 3), 2)
            display_name = gguf.get("model_name") or os.path.splitext(fname)[0]
            found.append(
                {
                    "id": mid,
                    "name": display_name,
                    "short_name": display_name,
                    "filename": fname,
                    "file_path": full_path,
                    "size_label": f"{size_gb:.2f} GB" if size_gb >= 1.0 else f"{int(st.st_size / (1024 * 1024))} MB",
                    "size_gb": size_gb,
                    "params_b": gguf.get("params_b_est") or 0.0,
                    "quant": gguf.get("quantization") or "GGUF",
                    "architecture": gguf.get("architecture") or "gguf",
                    "context_length_max": gguf.get("context_length_max") or 4096,
                    "block_count": gguf.get("block_count") or 0,
                    "head_count": gguf.get("head_count") or 0,
                    "head_count_kv": gguf.get("head_count_kv") or 0,
                    "head_dim": gguf.get("head_dim") or 0,
                    "source_provider": "Archivo local del usuario",
                    "repo_url": "",
                    "description": "Modelo GGUF añadido manualmente o importado por el usuario.",
                    "recommended": False,
                    "is_custom": True,
                    "installed": True,
                    "bundle_available": False,
                }
            )
        return found

    def get_model_metadata(self, model_id: str) -> dict:
        if model_id in LOCAL_MODELS:
            meta = dict(LOCAL_MODELS[model_id])
            meta["is_custom"] = False
            meta["installed"] = self.is_model_installed(model_id)
            meta["bundle_available"] = bool(find_model_bundle(model_id))
            if meta["installed"]:
                fpath = self._resolve_model_path(model_id)
                meta["file_path"] = fpath
                gguf = inspect_gguf_file(fpath)
                if gguf.get("valid"):
                    meta["size_gb"] = gguf["file_size_gb"] or meta["size_gb"]
                    meta["file_size_gb"] = gguf["file_size_gb"]
                    meta["quant"] = gguf["quantization"] or meta["quant"]
                    if gguf.get("context_length_max", 0) >= 512:
                        meta["context_length_max"] = gguf["context_length_max"]
                    if gguf.get("block_count", 0) > 0:
                        meta["block_count"] = gguf["block_count"]
                        meta["head_count"] = gguf["head_count"]
                        meta["head_count_kv"] = gguf["head_count_kv"]
                        meta["head_dim"] = gguf["head_dim"]
            else:
                meta["file_path"] = self._resolve_model_path(model_id)
            return meta

        if is_valid_custom_model_id(model_id):
            for item in self.scan_custom_models():
                if item["id"] == model_id:
                    return item

        fallback = dict(LOCAL_MODELS[DEFAULT_LOCAL_MODEL_ID])
        fallback["is_custom"] = False
        fallback["installed"] = self.is_model_installed(DEFAULT_LOCAL_MODEL_ID)
        fallback["bundle_available"] = bool(find_model_bundle(DEFAULT_LOCAL_MODEL_ID))
        return fallback

    def list_installed_models(self) -> list[str]:
        installed = [mid for mid in LOCAL_MODELS if self.is_model_installed(mid)]
        installed.extend(item["id"] for item in self.scan_custom_models())
        return installed

    def get_state(
        self,
        selected_model_id: str = DEFAULT_LOCAL_MODEL_ID,
        model_configs: dict | None = None,
        include_local_paths: bool = False,
    ) -> dict:
        sel = selected_model_id if self.is_valid_model_id(selected_model_id) else DEFAULT_LOCAL_MODEL_ID
        runtime_ready = self.is_runtime_ready()
        runtime_meta = self._read_runtime_meta() if runtime_ready else {"backend": "none", "source_url": "", "from_bundle": False}
        installed = self.list_installed_models()
        selected_ready = runtime_ready and (sel in installed)
        custom_models = self.scan_custom_models()
        configs_map = model_configs if isinstance(model_configs, dict) else {}
        hw = get_pc_hardware_profile()

        with self._lock:
            proc_alive = self._proc is not None and self._proc.poll() is None
            if not proc_alive and self._proc is not None:
                self._proc = None
                self._port = None
                self._running_model = None
            running_model = self._running_model if proc_alive else None
            downloading = self._downloading
            downloading_model = self._downloading_model if downloading else None
            pct = self._download_pct
            stage = self._download_stage
            starting = self._starting
            err = self._error

        if downloading:
            status = "downloading"
            detail = stage or f"Descargando... {pct}%"
        elif starting:
            status = "starting"
            detail = "Cargando modelo local en memoria..."
        elif running_model:
            status = "running"
            if running_model in LOCAL_MODELS:
                mname = LOCAL_MODELS[running_model]["name"]
            else:
                mname = next((c["name"] for c in custom_models if c["id"] == running_model), running_model)
            detail = f"Activo en memoria ({mname})"
        elif err:
            status = "error"
            detail = err
        elif selected_ready:
            status = "idle"
            detail = "Listo (en reposo — 0 MB RAM)"
        else:
            status = "not_installed"
            detail = "Modelo local no descargado"

        catalog = []
        for mid in LOCAL_MODELS:
            meta = self.get_model_metadata(mid)
            m_cfg = sanitize_local_model_config(configs_map.get(mid))
            compat = evaluate_model_compatibility(hw, meta, m_cfg)
            entry = {
                "id": mid,
                "name": meta["name"],
                "short_name": meta.get("short_name", meta["name"]),
                "filename": meta["filename"],
                "size_label": meta["size_label"],
                "size_gb": meta["size_gb"],
                "params_b": meta.get("params_b", 0.0),
                "quant": meta.get("quant", "Q4_K_M"),
                "architecture": meta.get("architecture", ""),
                "context_length_max": meta.get("context_length_max", 32768),
                "source_provider": meta.get("source_provider", "Hugging Face"),
                "repo_url": meta.get("repo_url", ""),
                "description": meta.get("description", ""),
                "recommended": bool(meta.get("recommended")),
                "installed": mid in installed,
                "is_custom": False,
                "bundle_available": bool(meta.get("bundle_available")),
                "config": m_cfg,
                "compatibility": {
                    "tier": compat["tier"],
                    "tier_label": compat["tier_label"],
                    "severity": compat["severity"],
                    "recommended_ctx": compat["recommended_ctx"],
                    "recommended_max_ctx": compat["recommended_max_ctx"],
                    "total_required_gb": compat["total_required_gb"],
                },
            }
            if include_local_paths:
                entry["file_path"] = meta.get("file_path", "")
            catalog.append(entry)

        for cmeta in custom_models:
            cid = cmeta["id"]
            m_cfg = sanitize_local_model_config(configs_map.get(cid))
            compat = evaluate_model_compatibility(hw, cmeta, m_cfg)
            entry = {
                "id": cid,
                "name": cmeta["name"],
                "short_name": cmeta["short_name"],
                "filename": cmeta["filename"],
                "size_label": cmeta["size_label"],
                "size_gb": cmeta["size_gb"],
                "params_b": cmeta.get("params_b", 0.0),
                "quant": cmeta.get("quant", "GGUF"),
                "architecture": cmeta.get("architecture", "gguf"),
                "context_length_max": cmeta.get("context_length_max", 4096),
                "source_provider": cmeta["source_provider"],
                "repo_url": "",
                "description": cmeta["description"],
                "recommended": False,
                "installed": True,
                "is_custom": True,
                "bundle_available": False,
                "config": m_cfg,
                "compatibility": {
                    "tier": compat["tier"],
                    "tier_label": compat["tier_label"],
                    "severity": compat["severity"],
                    "recommended_ctx": compat["recommended_ctx"],
                    "recommended_max_ctx": compat["recommended_max_ctx"],
                    "total_required_gb": compat["total_required_gb"],
                },
            }
            if include_local_paths:
                entry["file_path"] = cmeta.get("file_path", "")
            catalog.append(entry)

        state = {
            "status": status,
            "detail": detail,
            "download_pct": pct,
            "download_stage": stage,
            "downloading": downloading,
            "downloading_model": downloading_model,
            "running_model": running_model,
            "selected_ready": selected_ready,
            "runtime_ready": runtime_ready,
            "runtime_backend": runtime_meta.get("backend", "cpu" if runtime_ready else "none"),
            "runtime_source": f"GitHub · {LLAMA_CPP_REPO}",
            "runtime_repo_url": LLAMA_CPP_RELEASES_URL,
            "browse_models_url": HF_BROWSE_GGUF_URL,
            "default_model": DEFAULT_LOCAL_MODEL_ID,
            "runtime_from_bundle": bool(runtime_meta.get("from_bundle")),
            "runtime_bundle_available": bool(find_runtime_bundle(prefer_gpu=hw.get("has_dedicated_gpu", False))),
            "installed_models": installed,
            "catalog": catalog,
        }
        if include_local_paths:
            state["models_dir"] = os.path.abspath(get_ai_models_dir())
            state["runtime_dir"] = os.path.abspath(get_ai_bin_dir())
            state["bundles_dir"] = os.path.abspath(get_ai_bundles_dir())
        return state

    def _download_file_with_cancel(
        self,
        url: str,
        dest_path: str,
        stage_label: str,
        expected_sha256: str | None = None,
        min_bytes: int = 1024,
        headers: dict | None = None,
        allow_resume: bool = True,
    ) -> str:
        os.makedirs(os.path.dirname(dest_path), exist_ok=True)
        part_path = dest_path + ".part"
        if not allow_resume and os.path.exists(part_path):
            try:
                os.remove(part_path)
            except OSError:
                pass

        for range_retry in range(2):
            existing_bytes = os.path.getsize(part_path) if (allow_resume and os.path.isfile(part_path)) else 0
            req_headers = {"User-Agent": f"JAVIER-AI/{APP_VERSION}"}
            if headers:
                req_headers.update(headers)
            if existing_bytes > 0:
                req_headers["Range"] = f"bytes={existing_bytes}-"

            req = urllib.request.Request(url, headers=req_headers)
            try:
                with urllib.request.urlopen(req, timeout=60) as resp:
                    status_code = getattr(resp, "status", 200)
                    ctype = str(resp.headers.get("Content-Type") or "").lower()
                    if "text/html" in ctype:
                        raise ValueError(f"El servidor devolvió una página HTML en lugar del archivo binario ({stage_label}).")

                    is_partial = (status_code == 206) and existing_bytes > 0
                    content_len = int(resp.headers.get("Content-Length") or 0)
                    if is_partial:
                        total = existing_bytes + content_len if content_len > 0 else 0
                        content_range = str(resp.headers.get("Content-Range") or "")
                        m_cr = re.search(r"/(\d+)\s*$", content_range)
                        if m_cr:
                            total = int(m_cr.group(1))
                        open_mode = "ab"
                        downloaded = existing_bytes
                    else:
                        total = content_len
                        open_mode = "wb"
                        downloaded = 0

                    with open(part_path, open_mode) as out:
                        while True:
                            if self._cancel_event.is_set() or self._shutting_down:
                                raise DownloadCancelledError("Descarga cancelada por el usuario.")
                            chunk = resp.read(131072)
                            if not chunk:
                                break
                            out.write(chunk)
                            downloaded += len(chunk)
                            if total > 0:
                                pct = min(100, int(downloaded * 100 / total))
                                mb_d = downloaded / (1024 * 1024)
                                mb_t = total / (1024 * 1024)
                                with self._lock:
                                    self._download_pct = pct
                                    self._download_stage = (
                                        f"{stage_label}: {mb_d:.1f} / {mb_t:.1f} MB ({pct}%)"
                                    )
                            else:
                                mb_d = downloaded / (1024 * 1024)
                                with self._lock:
                                    self._download_stage = f"{stage_label}: {mb_d:.1f} MB"
                break
            except urllib.error.HTTPError as exc:
                if exc.code == 416 and existing_bytes > 0 and range_retry == 0:
                    try:
                        os.remove(part_path)
                    except OSError:
                        pass
                    continue
                raise
            except (DownloadCancelledError, ValueError):
                if os.path.exists(part_path):
                    try:
                        os.remove(part_path)
                    except OSError:
                        pass
                raise

        final_size = os.path.getsize(part_path) if os.path.isfile(part_path) else 0
        if final_size < min_bytes:
            if os.path.exists(part_path):
                try:
                    os.remove(part_path)
                except OSError:
                    pass
            raise ValueError(f"Descarga incompleta de {stage_label}.")

        if expected_sha256:
            hasher = hashlib.sha256()
            with open(part_path, "rb") as hf:
                while True:
                    blk = hf.read(262144)
                    if not blk:
                        break
                    hasher.update(blk)
            actual = hasher.hexdigest().lower()
            if not secrets.compare_digest(actual, expected_sha256.lower()):
                try:
                    os.remove(part_path)
                except OSError:
                    pass
                raise ValueError(f"Error de verificación SHA-256 en {stage_label}.")

        os.replace(part_path, dest_path)
        return dest_path

    def _fetch_llama_release_from_web_redirect(self, prefer_gpu: bool = False) -> tuple[str, str | None]:
        """Fallback sin API de GitHub: resuelve la última tag por redirección web y lee expanded_assets."""
        req = urllib.request.Request(
            LLAMA_CPP_WEB_LATEST,
            headers={"User-Agent": f"JAVIER-AI/{APP_VERSION}"},
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            final_url = str(resp.geturl() or "")
        m_tag = re.search(r"/releases/tag/([^/?#]+)", final_url)
        if not m_tag:
            raise ValueError("No se pudo resolver la etiqueta más reciente de llama.cpp en GitHub.")
        tag = urllib.parse.unquote(m_tag.group(1))
        expanded_url = LLAMA_CPP_EXPANDED_ASSETS_TMPL.format(tag=urllib.parse.quote(tag))
        req_exp = urllib.request.Request(
            expanded_url,
            headers={"User-Agent": f"JAVIER-AI/{APP_VERSION}"},
        )
        with urllib.request.urlopen(req_exp, timeout=20) as resp_exp:
            html_body = resp_exp.read().decode("utf-8", errors="replace")

        hrefs = re.findall(r'href="([^"]*/releases/download/[^"]+)"', html_body)
        assets = []
        seen: set[str] = set()
        for raw_href in hrefs:
            clean_href = html.unescape(raw_href).split("?", 1)[0]
            full_url = (
                f"https://github.com{clean_href}"
                if clean_href.startswith("/")
                else clean_href
            )
            if not full_url.startswith(LLAMA_ALLOWED_PREFIX) or full_url in seen:
                continue
            seen.add(full_url)
            name = os.path.basename(urllib.parse.urlparse(full_url).path)
            if name:
                assets.append({"name": name, "browser_download_url": full_url})

        return _extract_llama_release({"tag_name": tag, "assets": assets}, prefer_gpu=prefer_gpu)

    def _fetch_llama_release_info(self, prefer_gpu: bool = False) -> tuple[str, str | None]:
        headers = {
            "User-Agent": f"JAVIER-AI/{APP_VERSION}",
            "Accept": "application/vnd.github+json",
        }
        last_exc: Exception | None = None
        for url in (LLAMA_CPP_API_LATEST, LLAMA_CPP_API_RELEASES):
            for attempt in range(2):
                try:
                    req = urllib.request.Request(url, headers=headers)
                    with urllib.request.urlopen(req, timeout=20) as api_resp:
                        payload = json.loads(api_resp.read().decode("utf-8", errors="replace"))
                    return _extract_llama_release(payload, prefer_gpu=prefer_gpu)
                except urllib.error.HTTPError as exc:
                    last_exc = exc
                    if exc.code in (403, 429):
                        break
                    if exc.code == 404:
                        break
                    break
                except (urllib.error.URLError, TimeoutError, socket.timeout) as exc:
                    last_exc = exc
                    if attempt == 0:
                        time.sleep(0.8)
                        continue
                except Exception as exc:
                    last_exc = exc
                    break

        try:
            return self._fetch_llama_release_from_web_redirect(prefer_gpu=prefer_gpu)
        except Exception as web_exc:
            if isinstance(last_exc, urllib.error.HTTPError) and last_exc.code in (403, 429):
                raise ValueError(
                    f"GitHub limitó temporalmente las consultas de descarga (HTTP {last_exc.code}). "
                    "Puedes reintentar en unos minutos o colocar el paquete zip en la carpeta de paquetes locales."
                ) from web_exc
            if isinstance(last_exc, ValueError):
                raise last_exc
            raise RuntimeError(f"No se pudo consultar llama.cpp en GitHub: {web_exc}") from web_exc

    def _download_with_retry_urls(
        self,
        urls: list[str],
        dest: str,
        label: str,
        expected_sha256: str | None = None,
        min_bytes: int = 1024,
    ) -> str:
        last_exc: Exception | None = None
        clean_urls = [u for u in urls if isinstance(u, str) and u.strip()]
        for url_idx, target_url in enumerate(clean_urls):
            for attempt in range(4):
                try:
                    return self._download_file_with_cancel(
                        target_url,
                        dest,
                        label,
                        expected_sha256=expected_sha256 if url_idx == 0 else None,
                        min_bytes=min_bytes,
                        allow_resume=True,
                    )
                except DownloadCancelledError:
                    raise
                except urllib.error.HTTPError as exc:
                    last_exc = exc
                    if exc.code in (403, 429):
                        if url_idx + 1 < len(clean_urls):
                            break
                        raise ValueError(
                            f"Límite temporal de descarga alcanzado en {label} (HTTP {exc.code}). "
                            "Intenta de nuevo en unos minutos."
                        ) from exc
                    if exc.code == 404:
                        if url_idx + 1 < len(clean_urls):
                            break
                        raise ValueError(f"No se encontró el archivo de {label} (HTTP 404).") from exc
                    if attempt < 3 and exc.code >= 500:
                        time.sleep(1.0 + attempt * 1.2)
                        continue
                    break
                except (urllib.error.URLError, TimeoutError, socket.timeout, OSError) as exc:
                    last_exc = exc
                    if attempt < 3 and not (self._cancel_event.is_set() or self._shutting_down):
                        with self._lock:
                            self._download_stage = f"Reconectando {label} (intento {attempt + 2}/4)..."
                        time.sleep(1.0 + attempt * 1.2)
                        continue
                    break
                except ValueError as exc:
                    last_exc = exc
                    break
        if isinstance(last_exc, ValueError):
            raise last_exc
        raise RuntimeError(f"No se pudo completar la descarga de {label}: {last_exc}")

    def _ensure_runtime_installed_sync(self, prefer_gpu: bool = False, step_prefix: str = "") -> None:
        bundle_path = find_runtime_bundle(prefer_gpu=prefer_gpu)
        if bundle_path:
            with self._lock:
                self._download_stage = f"{step_prefix}Extrayendo motor local desde paquete..."
                self._download_pct = 50
            _safe_extract_llama_archive(bundle_path, get_ai_bin_dir())
            backend = "vulkan" if "vulkan" in os.path.basename(bundle_path).lower() else "cpu"
            self._write_runtime_meta(backend=backend, source_url="", from_bundle=True)
            return

        with self._lock:
            self._download_stage = f"{step_prefix}Consultando motor llama.cpp en GitHub..."
            self._download_pct = 0
        zip_url, zip_sha = self._fetch_llama_release_info(prefer_gpu=prefer_gpu)
        low_url = zip_url.lower()
        archive_name = (
            "llama-cpp-win.tar.gz"
            if (low_url.endswith(".tar.gz") or low_url.endswith(".tgz"))
            else "llama-cpp-win.zip"
        )
        archive_dest = os.path.join(get_ai_bin_dir(), archive_name)
        step_label = f"{step_prefix}Motor local (llama.cpp)"
        self._download_with_retry_urls(
            [zip_url],
            archive_dest,
            step_label,
            expected_sha256=zip_sha,
            min_bytes=1024 * 1024,
        )
        with self._lock:
            self._download_stage = "Extrayendo motor local..."
        try:
            _safe_extract_llama_archive(archive_dest, get_ai_bin_dir())
            backend = "vulkan" if "vulkan" in low_url else "cpu"
            self._write_runtime_meta(backend=backend, source_url=zip_url, from_bundle=False)
        finally:
            if os.path.exists(archive_dest):
                try:
                    os.remove(archive_dest)
                except OSError:
                    pass

    def start_install_runtime_async(self, prefer_gpu: bool = False) -> dict:
        with self._lock:
            if self._downloading:
                return {"ok": False, "message": "Ya hay una instalación o descarga en curso."}
            self._downloading = True
            self._downloading_model = "__runtime__"
            self._download_pct = 0
            self._download_stage = "Preparando motor local llama.cpp..."
            self._error = ""
            self._cancel_event.clear()

        def worker():
            try:
                self.unload()
                self._ensure_runtime_installed_sync(prefer_gpu=bool(prefer_gpu))
                with self._lock:
                    self._download_pct = 100
                    self._download_stage = "Motor llama.cpp instalado correctamente."
                    self._error = ""
            except DownloadCancelledError:
                with self._lock:
                    self._download_stage = "Instalación cancelada."
                    self._error = ""
            except Exception as exc:
                self.logger.exception("Error instalando motor llama.cpp: %s", exc)
                with self._lock:
                    self._error = str(exc)
            finally:
                with self._lock:
                    self._downloading = False
                    self._downloading_model = None

        t = threading.Thread(target=worker, daemon=True, name="LocalRuntimeInstallThread")
        self._download_thread = t
        t.start()
        return {"ok": True, "message": "Instalación del motor llama.cpp iniciada."}

    def start_prepare_async(self, model_id: str = DEFAULT_LOCAL_MODEL_ID) -> dict:
        if is_valid_custom_model_id(model_id):
            if self.is_model_installed(model_id) and self.is_runtime_ready():
                return {"ok": True, "message": "El modelo personalizado ya está listo."}
            return self.start_install_runtime_async(prefer_gpu=bool(get_pc_hardware_profile().get("has_dedicated_gpu")))

        sel = model_id if model_id in LOCAL_MODELS else DEFAULT_LOCAL_MODEL_ID
        with self._lock:
            if self._downloading:
                return {"ok": False, "message": "Ya hay una descarga en curso."}
            self._downloading = True
            self._downloading_model = sel
            self._download_pct = 0
            self._download_stage = "Preparando descarga..."
            self._error = ""
            self._cancel_event.clear()

        def worker():
            try:
                hw = get_pc_hardware_profile()
                prefer_gpu = bool(hw.get("has_dedicated_gpu") and hw.get("vulkan_available"))
                need_runtime = not self.is_runtime_ready()
                need_model = not self.is_model_installed(sel)

                if need_runtime:
                    prefix = "Paso 1/2 · " if need_model else ""
                    self._ensure_runtime_installed_sync(prefer_gpu=prefer_gpu, step_prefix=prefix)

                if need_model:
                    meta = LOCAL_MODELS[sel]
                    model_dest = self._model_path(sel)
                    model_bundle = find_model_bundle(sel)
                    if model_bundle:
                        with self._lock:
                            self._download_pct = 0
                            self._download_stage = f"Descomprimiendo paquete local de {meta['short_name']}..."

                        def _on_extract(done, total):
                            pct = min(100, int(done * 100 / max(1, total)))
                            with self._lock:
                                self._download_pct = pct
                                self._download_stage = f"Extrayendo {meta['short_name']}: {pct}%"

                        _safe_extract_model_archive(model_bundle, model_dest, progress_cb=_on_extract)
                    else:
                        model_label = f"Paso 2/2 · {meta['name']}" if need_runtime else meta["name"]
                        with self._lock:
                            self._download_pct = 0
                            self._download_stage = f"Descargando {model_label}..."
                        urls = [meta["url"], *meta.get("fallback_urls", [])]
                        self._download_with_retry_urls(
                            urls,
                            model_dest,
                            model_label,
                            expected_sha256=None,
                            min_bytes=meta["min_bytes"],
                        )
                        with open(model_dest, "rb") as mf:
                            header = mf.read(4)
                        if header != b"GGUF":
                            try:
                                os.remove(model_dest)
                            except OSError:
                                pass
                            raise ValueError("El archivo descargado no tiene cabecera GGUF válida.")

                with self._lock:
                    self._download_pct = 100
                    self._download_stage = "Modelo local listo."
                    self._error = ""
            except DownloadCancelledError:
                with self._lock:
                    self._download_stage = "Descarga cancelada."
                    self._error = ""
            except Exception as exc:
                self.logger.exception("Error preparando modelo local '%s': %s", sel, exc)
                with self._lock:
                    self._error = str(exc)
            finally:
                with self._lock:
                    self._downloading = False
                    self._downloading_model = None

        t = threading.Thread(target=worker, daemon=True, name="LocalLLMDownloadThread")
        self._download_thread = t
        t.start()
        return {"ok": True, "message": "Descarga iniciada."}

    def import_local_file(self, src_path: str, progress_cb=None) -> tuple[bool, str, str | None]:
        """Importa de forma síncrona un archivo .gguf o .zip a ai/models/."""
        if not src_path or not os.path.isfile(src_path):
            return False, "El archivo seleccionado no existe.", None

        low = src_path.lower()
        if not (low.endswith(".gguf") or low.endswith(".zip") or low.endswith(".gz")):
            return False, "Formato no compatible. Selecciona un archivo .gguf o .zip.", None

        base_name = os.path.basename(src_path)
        if low.endswith(".zip") or low.endswith(".gz"):
            base_name = re.sub(r"\.(zip|gz)$", "", base_name, flags=re.IGNORECASE)
        safe_name = _sanitize_gguf_filename(base_name)
        dest_path = _unique_dest_path(get_ai_models_dir(), safe_name)

        try:
            _safe_extract_model_archive(src_path, dest_path, progress_cb=progress_cb)
        except Exception as exc:
            return False, f"No se pudo importar el modelo: {exc}", None

        final_name = os.path.basename(dest_path)
        model_id = f"{CUSTOM_MODEL_PREFIX}{final_name}"
        return True, f"Modelo '{final_name}' incorporado correctamente.", model_id

    def import_local_file_async(self, src_path: str) -> dict:
        with self._lock:
            if self._downloading:
                return {"ok": False, "message": "Hay otra operación de descarga o importación en curso."}
            self._downloading = True
            self._downloading_model = "__import__"
            self._download_pct = 0
            self._download_stage = "Validando e importando archivo local..."
            self._error = ""
            self._cancel_event.clear()

        def worker():
            try:
                def _prog(done, total):
                    pct = min(100, int(done * 100 / max(1, total)))
                    with self._lock:
                        self._download_pct = pct
                        self._download_stage = f"Importando modelo local: {pct}%"

                ok, msg, _ = self.import_local_file(src_path, progress_cb=_prog)
                if not ok:
                    raise ValueError(msg)
                with self._lock:
                    self._download_pct = 100
                    self._download_stage = msg
                    self._error = ""
            except Exception as exc:
                self.logger.exception("Error importando modelo local: %s", exc)
                with self._lock:
                    self._error = str(exc)
            finally:
                with self._lock:
                    self._downloading = False
                    self._downloading_model = None

        t = threading.Thread(target=worker, daemon=True, name="LocalModelImportThread")
        self._download_thread = t
        t.start()
        return {"ok": True, "message": "Importando modelo local..."}

    def start_custom_url_download_async(self, url: str, custom_name: str = "") -> dict:
        try:
            clean_url = _validate_custom_download_url(url)
        except ValueError as exc:
            return {"ok": False, "message": str(exc)}

        parsed_path = urllib.parse.urlparse(clean_url).path
        url_filename = os.path.basename(urllib.parse.unquote(parsed_path or ""))
        raw_name = (custom_name or "").strip() or url_filename or "modelo_personalizado.gguf"
        safe_name = _sanitize_gguf_filename(raw_name)
        dest_path = _unique_dest_path(get_ai_models_dir(), safe_name)
        final_model_id = f"{CUSTOM_MODEL_PREFIX}{os.path.basename(dest_path)}"

        with self._lock:
            if self._downloading:
                return {"ok": False, "message": "Ya hay una descarga en curso."}
            self._downloading = True
            self._downloading_model = final_model_id
            self._download_pct = 0
            self._download_stage = f"Preparando descarga de {safe_name}..."
            self._error = ""
            self._cancel_event.clear()

        def worker():
            try:
                hw = get_pc_hardware_profile()
                prefer_gpu = bool(hw.get("has_dedicated_gpu") and hw.get("vulkan_available"))
                need_runtime = not self.is_runtime_ready()
                if need_runtime:
                    self._ensure_runtime_installed_sync(prefer_gpu=prefer_gpu, step_prefix="Paso 1/2 · ")

                label = f"Paso 2/2 · {safe_name}" if need_runtime else safe_name
                with self._lock:
                    self._download_pct = 0
                    self._download_stage = f"Descargando {label}..."
                self._download_with_retry_urls(
                    [clean_url],
                    dest_path,
                    label,
                    expected_sha256=None,
                    min_bytes=10 * 1024 * 1024,
                )
                with open(dest_path, "rb") as mf:
                    if mf.read(4) != b"GGUF":
                        try:
                            os.remove(dest_path)
                        except OSError:
                            pass
                        raise ValueError("El archivo descargado no tiene una cabecera GGUF válida.")

                with self._lock:
                    self._download_pct = 100
                    self._download_stage = f"Modelo {os.path.basename(dest_path)} instalado."
                    self._error = ""
            except DownloadCancelledError:
                with self._lock:
                    self._download_stage = "Descarga cancelada."
                    self._error = ""
            except Exception as exc:
                self.logger.exception("Error descargando modelo personalizado '%s': %s", clean_url, exc)
                with self._lock:
                    self._error = str(exc)
            finally:
                with self._lock:
                    self._downloading = False
                    self._downloading_model = None

        t = threading.Thread(target=worker, daemon=True, name="CustomModelDownloadThread")
        self._download_thread = t
        t.start()
        return {"ok": True, "message": "Descarga de modelo personalizado iniciada.", "model_id": final_model_id}

    def cancel_download(self) -> dict:
        self._cancel_event.set()
        return {"ok": True, "message": "Cancelando descarga..."}

    def delete_model(self, model_id: str) -> tuple[bool, str]:
        if not self.is_valid_model_id(model_id):
            return False, "Modelo local desconocido."
        with self._lock:
            is_running_this = self._running_model == model_id
        if is_running_this:
            self.unload()
        try:
            path = self._resolve_model_path(model_id)
        except ValueError:
            return False, "Ruta de modelo no válida."
        if not os.path.exists(path):
            return False, "Ese modelo no está descargado."
        try:
            os.remove(path)
            label = (
                LOCAL_MODELS[model_id]["name"]
                if model_id in LOCAL_MODELS
                else model_id[len(CUSTOM_MODEL_PREFIX):]
            )
            return True, f"Modelo {label} eliminado del disco."
        except OSError as exc:
            return False, f"No se pudo eliminar el modelo: {exc}"

    def _kill_orphan_llama_server(self, target_bin: str):
        norm_target = os.path.normcase(os.path.abspath(target_bin))
        for proc in psutil.process_iter(["pid", "exe"]):
            try:
                exe = proc.info.get("exe")
                if exe and os.path.normcase(os.path.abspath(exe)) == norm_target:
                    proc.terminate()
                    try:
                        proc.wait(timeout=2.0)
                    except psutil.TimeoutExpired:
                        proc.kill()
            except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
                continue

    def _close_stderr_handle(self, handle=None):
        target = handle if handle is not None else self._stderr_handle
        if target is not None:
            try:
                target.close()
            except OSError:
                pass
        if handle is None or handle is self._stderr_handle:
            self._stderr_handle = None

    def _terminate_proc(self, proc: subprocess.Popen | None):
        if not proc:
            return
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def unload(self) -> tuple[bool, str]:
        with self._lock:
            proc = self._proc
            had_proc = proc is not None
            stderr_handle = self._stderr_handle
            self._stderr_handle = None
            self._proc = None
            self._port = None
            self._running_model = None
            self._starting = False
        if proc:
            self._terminate_proc(proc)
        self._close_stderr_handle(stderr_handle)
        if had_proc:
            self.logger.info("Modelo local descargado de memoria RAM.")
            return True, "Modelo local descargado de memoria (0 MB RAM)."
        return True, "El modelo local ya estaba en reposo."

    def _start_watchdog_if_needed(self):
        with self._lock:
            if self._watchdog_thread and self._watchdog_thread.is_alive():
                return
            t = threading.Thread(target=self._watchdog_loop, daemon=True, name="LocalLLMWatchdog")
            self._watchdog_thread = t
            t.start()

    def _watchdog_loop(self):
        while not self._shutting_down:
            time.sleep(5.0)
            should_unload = False
            with self._lock:
                if self._proc is None or self._proc.poll() is not None:
                    self._proc = None
                    self._port = None
                    self._running_model = None
                    return
                timeout_min = self._idle_timeout_min
                if timeout_min > 0 and self._active_requests == 0:
                    elapsed = time.monotonic() - self._last_used_mono
                    if elapsed >= timeout_min * 60:
                        should_unload = True
            if should_unload:
                self.logger.info("Descargando modelo local por inactividad.")
                self.unload()
                return

    def ensure_running(
        self,
        model_id: str = DEFAULT_LOCAL_MODEL_ID,
        idle_timeout_min: int = 5,
        model_config: dict | None = None,
    ) -> str:
        sel = model_id if self.is_valid_model_id(model_id) else DEFAULT_LOCAL_MODEL_ID
        if not self.is_runtime_ready() or not self.is_model_installed(sel):
            raise RuntimeError(
                "El modelo local aún no está descargado. Descárgalo desde Ajustes → Asistente IA en este panel web (o desde la app de escritorio)."
            )

        with self._lock:
            self._idle_timeout_min = max(0, int(idle_timeout_min or 0))
            if (
                self._proc is not None
                and self._proc.poll() is None
                and self._running_model == sel
                and self._port
            ):
                self._last_used_mono = time.monotonic()
                return f"http://127.0.0.1:{self._port}"

            old_proc = self._proc
            old_stderr = self._stderr_handle
            self._stderr_handle = None
            self._proc = None
            self._port = None
            self._running_model = None
            self._starting = True
            self._error = ""

        if old_proc:
            self._terminate_proc(old_proc)
        self._close_stderr_handle(old_stderr)

        exe_path = get_llama_server_path()
        self._kill_orphan_llama_server(exe_path)
        model_path = self._resolve_model_path(sel)
        cfg = sanitize_local_model_config(model_config)
        hw = get_pc_hardware_profile()
        meta = self.get_model_metadata(sel)
        compat = evaluate_model_compatibility(hw, meta, cfg)

        threads = (
            cfg["threads"]
            if cfg["threads"] > 0
            else compat["recommended_threads"]
        )
        ctx_size = cfg["ctx_size"]
        use_gpu = bool(cfg["use_gpu"] and hw.get("has_dedicated_gpu"))
        if use_gpu:
            ngl = cfg["gpu_layers"] if cfg["gpu_layers"] >= 0 else compat["gpu_layers_assigned"]
        else:
            ngl = 0

        env = os.environ.copy()
        if not use_gpu:
            env["GGML_DISABLE_VULKAN"] = "1"

        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        exe_dir = os.path.dirname(os.path.abspath(exe_path))
        log_dir = get_log_dir()
        os.makedirs(log_dir, exist_ok=True)
        llama_log_path = os.path.join(log_dir, "llama-server.log")

        last_err = ""
        for use_jinja in (True, False):
            port = _pick_loopback_port()
            cmd = [
                exe_path,
                "-m",
                model_path,
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "-c",
                str(ctx_size),
                "-t",
                str(threads),
                "-ngl",
                str(ngl),
            ]
            if use_jinja:
                cmd.append("--jinja")

            stderr_handle = None
            try:
                stderr_handle = open(llama_log_path, "ab")
                proc = subprocess.Popen(
                    cmd,
                    cwd=exe_dir,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=stderr_handle,
                    creationflags=flags,
                )
            except Exception as exc:
                self._close_stderr_handle(stderr_handle)
                with self._lock:
                    self._starting = False
                    self._error = str(exc)
                raise RuntimeError(f"No se pudo iniciar el motor local: {exc}") from exc

            health_url = f"http://127.0.0.1:{port}/health"
            deadline = time.monotonic() + 45.0
            ready = False
            exited_early = False

            while time.monotonic() < deadline:
                if self._shutting_down:
                    self._terminate_proc(proc)
                    self._close_stderr_handle(stderr_handle)
                    with self._lock:
                        self._starting = False
                    raise RuntimeError("Servidor local detenido durante el inicio.")

                if proc.poll() is not None:
                    exited_early = True
                    tail = _read_tail_text(llama_log_path)
                    last_err = (
                        f"código de salida {proc.returncode} ({tail})"
                        if tail
                        else f"código de salida {proc.returncode}"
                    )
                    break

                try:
                    with urllib.request.urlopen(health_url, timeout=1.5) as resp:
                        if resp.status == 200:
                            ready = True
                            break
                except Exception:
                    pass
                time.sleep(0.35)

            if ready:
                with self._lock:
                    self._proc = proc
                    self._stderr_handle = stderr_handle
                    self._port = port
                    self._running_model = sel
                    self._last_used_mono = time.monotonic()
                    self._starting = False
                    self._error = ""
                self._start_watchdog_if_needed()
                self.logger.info(
                    "Motor local llama-server iniciado en 127.0.0.1:%s (%s, ctx=%s, ngl=%s)",
                    port,
                    sel,
                    ctx_size,
                    ngl,
                )
                return f"http://127.0.0.1:{port}"

            self._terminate_proc(proc)
            self._close_stderr_handle(stderr_handle)
            if not exited_early:
                last_err = "Tiempo de espera agotado al cargar el modelo local."
                break

        with self._lock:
            self._starting = False
            self._error = last_err or "No se pudo arrancar llama-server."
        raise RuntimeError(f"El motor local no respondió: {self._error}")

    def chat_completion(
        self,
        model_id: str,
        messages: list[dict],
        tools: list[dict] | None = None,
        idle_timeout_min: int = 5,
        model_config: dict | None = None,
    ) -> dict:
        cfg = sanitize_local_model_config(model_config)
        with self._lock:
            self._active_requests += 1
        try:
            base_url = self.ensure_running(
                model_id,
                idle_timeout_min=idle_timeout_min,
                model_config=cfg,
            )
            endpoint = f"{base_url}/v1/chat/completions"

            def _post(include_tools: bool) -> dict:
                payload: dict = {
                    "model": model_id,
                    "messages": messages,
                    "temperature": 0.2,
                    "max_tokens": cfg["max_tokens"],
                }
                if include_tools and tools:
                    payload["tools"] = tools
                    payload["tool_choice"] = "auto"

                data = json.dumps(payload).encode("utf-8")
                req = urllib.request.Request(
                    endpoint,
                    data=data,
                    method="POST",
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req, timeout=120) as resp:
                    return json.loads(resp.read().decode("utf-8", errors="replace"))

            try:
                res = _post(include_tools=bool(tools))
            except urllib.error.HTTPError as exc:
                if tools and exc.code in (400, 422, 500, 501):
                    res = _post(include_tools=False)
                else:
                    raise
            with self._lock:
                self._last_used_mono = time.monotonic()
            return res
        finally:
            with self._lock:
                self._active_requests = max(0, self._active_requests - 1)
                self._last_used_mono = time.monotonic()

    def shutdown(self):
        self._shutting_down = True
        self._cancel_event.set()
        self.unload()
