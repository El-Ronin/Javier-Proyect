import atexit
import hashlib
import json
import logging
import os
import re
import secrets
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

from runtime_paths import get_ai_bin_dir, get_ai_models_dir, get_llama_server_path, get_log_dir
from version import APP_VERSION

LLAMA_CPP_API_LATEST = "https://api.github.com/repos/ggml-org/llama.cpp/releases/latest"
LLAMA_CPP_API_RELEASES = "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=20"
LLAMA_ALLOWED_PREFIX = "https://github.com/ggml-org/llama.cpp/releases/download/"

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

DEFAULT_LOCAL_MODEL_ID = "qwen2.5-3b"

LOCAL_MODELS: dict[str, dict] = {
    "llama-3.2-1b": {
        "id": "llama-3.2-1b",
        "name": "Llama 3.2 1B (Rápido · ~0.8 GB)",
        "size_label": "~0.8 GB",
        "filename": "Llama-3.2-1B-Instruct-Q4_K_M.gguf",
        "url": "https://huggingface.co/bartowski/Llama-3.2-1B-Instruct-GGUF/resolve/main/Llama-3.2-1B-Instruct-Q4_K_M.gguf",
        "min_bytes": 300 * 1024 * 1024,
        "recommended": False,
    },
    "qwen2.5-1.5b": {
        "id": "qwen2.5-1.5b",
        "name": "Qwen 2.5 1.5B (Ligero · ~1.1 GB)",
        "size_label": "~1.1 GB",
        "filename": "qwen2.5-1.5b-instruct-q4_k_m.gguf",
        "url": "https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/qwen2.5-1.5b-instruct-q4_k_m.gguf",
        "min_bytes": 400 * 1024 * 1024,
        "recommended": False,
    },
    "qwen2.5-3b": {
        "id": "qwen2.5-3b",
        "name": "Qwen 2.5 3B (Recomendado · ~1.9 GB)",
        "size_label": "~1.9 GB",
        "filename": "qwen2.5-3b-instruct-q4_k_m.gguf",
        "url": "https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF/resolve/main/qwen2.5-3b-instruct-q4_k_m.gguf",
        "min_bytes": 800 * 1024 * 1024,
        "recommended": True,
    },
}


class DownloadCancelledError(Exception):
    pass


def _pick_windows_llama_asset(assets: list[dict]) -> dict | None:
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


def _extract_llama_release(payload: dict | list) -> tuple[str, str | None]:
    if isinstance(payload, dict):
        target_asset = _pick_windows_llama_asset(payload.get("assets") or [])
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
        target_asset = _pick_windows_llama_asset(assets)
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


class LocalLLMManager:
    """Gestor bajo demanda para llama-server.exe y modelos locales GGUF 1B-3B."""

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

        self._watchdog_thread: threading.Thread | None = None
        atexit.register(self.shutdown)

    def clear_error(self) -> None:
        with self._lock:
            self._error = ""

    def _model_path(self, model_id: str) -> str:
        meta = LOCAL_MODELS.get(model_id) or LOCAL_MODELS[DEFAULT_LOCAL_MODEL_ID]
        return os.path.join(get_ai_models_dir(), meta["filename"])

    def is_runtime_ready(self) -> bool:
        path = get_llama_server_path()
        return os.path.isfile(path) and os.path.getsize(path) > 1024 * 1024

    def is_model_installed(self, model_id: str) -> bool:
        meta = LOCAL_MODELS.get(model_id)
        if not meta:
            return False
        path = os.path.join(get_ai_models_dir(), meta["filename"])
        return os.path.isfile(path) and os.path.getsize(path) > 1024 * 1024

    def list_installed_models(self) -> list[str]:
        return [mid for mid in LOCAL_MODELS if self.is_model_installed(mid)]

    def get_state(self, selected_model_id: str = DEFAULT_LOCAL_MODEL_ID) -> dict:
        sel = selected_model_id if selected_model_id in LOCAL_MODELS else DEFAULT_LOCAL_MODEL_ID
        runtime_ready = self.is_runtime_ready()
        installed = self.list_installed_models()
        selected_ready = runtime_ready and (sel in installed)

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
            mname = LOCAL_MODELS.get(running_model, {}).get("name", running_model)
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
        for mid, meta in LOCAL_MODELS.items():
            catalog.append(
                {
                    "id": mid,
                    "name": meta["name"],
                    "size_label": meta["size_label"],
                    "recommended": bool(meta.get("recommended")),
                    "installed": mid in installed,
                }
            )

        return {
            "status": status,
            "detail": detail,
            "download_pct": pct,
            "download_stage": stage,
            "downloading": downloading,
            "downloading_model": downloading_model,
            "running_model": running_model,
            "selected_ready": selected_ready,
            "runtime_ready": runtime_ready,
            "installed_models": installed,
            "catalog": catalog,
        }

    def _download_file_with_cancel(
        self,
        url: str,
        dest_path: str,
        stage_label: str,
        expected_sha256: str | None = None,
        min_bytes: int = 1024,
        headers: dict | None = None,
    ) -> str:
        os.makedirs(os.path.dirname(dest_path), exist_ok=True)
        part_path = dest_path + ".part"
        if os.path.exists(part_path):
            try:
                os.remove(part_path)
            except OSError:
                pass

        req_headers = {"User-Agent": f"JAVIER-AI/{APP_VERSION}"}
        if headers:
            req_headers.update(headers)
        req = urllib.request.Request(url, headers=req_headers)
        hasher = hashlib.sha256()
        downloaded = 0

        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                total = int(resp.headers.get("Content-Length") or 0)
                with open(part_path, "wb") as out:
                    while True:
                        if self._cancel_event.is_set() or self._shutting_down:
                            raise DownloadCancelledError("Descarga cancelada por el usuario.")
                        chunk = resp.read(131072)
                        if not chunk:
                            break
                        out.write(chunk)
                        hasher.update(chunk)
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

            if downloaded < min_bytes:
                raise ValueError(f"Descarga incompleta de {stage_label}.")

            if expected_sha256:
                actual = hasher.hexdigest().lower()
                if not secrets.compare_digest(actual, expected_sha256.lower()):
                    raise ValueError(f"Error de verificación SHA-256 en {stage_label}.")

            os.replace(part_path, dest_path)
            return dest_path
        except Exception:
            if os.path.exists(part_path):
                try:
                    os.remove(part_path)
                except OSError:
                    pass
            raise

    def _fetch_llama_release_info(self) -> tuple[str, str | None]:
        headers = {
            "User-Agent": f"JAVIER-AI/{APP_VERSION}",
            "Accept": "application/vnd.github+json",
        }
        last_exc: Exception | None = None
        for url in (LLAMA_CPP_API_RELEASES, LLAMA_CPP_API_LATEST):
            for attempt in range(2):
                try:
                    req = urllib.request.Request(url, headers=headers)
                    with urllib.request.urlopen(req, timeout=20) as api_resp:
                        payload = json.loads(api_resp.read().decode("utf-8", errors="replace"))
                    return _extract_llama_release(payload)
                except urllib.error.HTTPError as exc:
                    last_exc = exc
                    if exc.code in (403, 429):
                        raise ValueError(
                            "GitHub limitó temporalmente las consultas de descarga (HTTP "
                            f"{exc.code}). Espera unos minutos e intenta de nuevo."
                        ) from exc
                    if exc.code == 404:
                        raise ValueError("No se encontró la release de llama.cpp en GitHub (404).") from exc
                    break
                except (urllib.error.URLError, TimeoutError, socket.timeout) as exc:
                    last_exc = exc
                    if attempt == 0:
                        time.sleep(0.8)
                        continue
                except Exception as exc:
                    last_exc = exc
                    break
        if isinstance(last_exc, ValueError):
            raise last_exc
        raise RuntimeError(f"No se pudo consultar llama.cpp en GitHub: {last_exc}")

    def start_prepare_async(self, model_id: str = DEFAULT_LOCAL_MODEL_ID) -> dict:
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

        def _download_with_retry(url: str, dest: str, label: str, expected_sha256: str | None, min_bytes: int):
            for attempt in range(2):
                try:
                    return self._download_file_with_cancel(
                        url,
                        dest,
                        label,
                        expected_sha256=expected_sha256,
                        min_bytes=min_bytes,
                    )
                except urllib.error.HTTPError as exc:
                    if exc.code in (403, 429):
                        raise ValueError(
                            f"Límite temporal de descarga alcanzado en {label} (HTTP {exc.code}). "
                            "Intenta de nuevo en unos minutos."
                        ) from exc
                    if exc.code == 404:
                        raise ValueError(f"No se encontró el archivo de {label} (HTTP 404).") from exc
                    raise
                except (urllib.error.URLError, TimeoutError, socket.timeout):
                    if attempt == 0 and not (self._cancel_event.is_set() or self._shutting_down):
                        time.sleep(1.0)
                        continue
                    raise

        def worker():
            try:
                need_runtime = not self.is_runtime_ready()
                need_model = not self.is_model_installed(sel)

                if need_runtime:
                    with self._lock:
                        self._download_stage = "Paso 1/2 · Consultando motor llama.cpp..."
                        self._download_pct = 0
                    zip_url, zip_sha = self._fetch_llama_release_info()
                    low_url = zip_url.lower()
                    archive_name = (
                        "llama-cpp-win.tar.gz"
                        if (low_url.endswith(".tar.gz") or low_url.endswith(".tgz"))
                        else "llama-cpp-win.zip"
                    )
                    archive_dest = os.path.join(get_ai_bin_dir(), archive_name)
                    step_label = "Paso 1/2 · Motor local (llama.cpp)" if need_model else "Motor local (llama.cpp)"
                    _download_with_retry(
                        zip_url,
                        archive_dest,
                        step_label,
                        expected_sha256=zip_sha,
                        min_bytes=1024 * 1024,
                    )
                    with self._lock:
                        self._download_stage = "Extrayendo motor local..."
                    try:
                        _safe_extract_llama_archive(archive_dest, get_ai_bin_dir())
                    finally:
                        if os.path.exists(archive_dest):
                            try:
                                os.remove(archive_dest)
                            except OSError:
                                pass

                if need_model:
                    meta = LOCAL_MODELS[sel]
                    model_dest = self._model_path(sel)
                    model_label = f"Paso 2/2 · {meta['name']}" if need_runtime else meta["name"]
                    with self._lock:
                        self._download_pct = 0
                        self._download_stage = f"Descargando {model_label}..."
                    _download_with_retry(
                        meta["url"],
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

    def cancel_download(self) -> dict:
        self._cancel_event.set()
        return {"ok": True, "message": "Cancelando descarga..."}

    def delete_model(self, model_id: str) -> tuple[bool, str]:
        if model_id not in LOCAL_MODELS:
            return False, "Modelo local desconocido."
        with self._lock:
            is_running_this = self._running_model == model_id
        if is_running_this:
            self.unload()
        path = self._model_path(model_id)
        if not os.path.exists(path):
            return False, "Ese modelo no está descargado."
        try:
            os.remove(path)
            return True, f"Modelo {LOCAL_MODELS[model_id]['name']} eliminado del disco."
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
        self, model_id: str = DEFAULT_LOCAL_MODEL_ID, idle_timeout_min: int = 5
    ) -> str:
        sel = model_id if model_id in LOCAL_MODELS else DEFAULT_LOCAL_MODEL_ID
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
        model_path = self._model_path(sel)
        threads = max(2, min(8, (os.cpu_count() or 4) // 2))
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
                "4096",
                "-t",
                str(threads),
            ]
            if use_jinja:
                cmd.append("--jinja")

            stderr_handle = None
            try:
                stderr_handle = open(llama_log_path, "ab")
                proc = subprocess.Popen(
                    cmd,
                    cwd=exe_dir,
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
                    last_err = f"código de salida {proc.returncode}"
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
                self.logger.info("Motor local llama-server iniciado en 127.0.0.1:%s (%s)", port, sel)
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
    ) -> dict:
        with self._lock:
            self._active_requests += 1
        try:
            base_url = self.ensure_running(model_id, idle_timeout_min=idle_timeout_min)
            endpoint = f"{base_url}/v1/chat/completions"

            def _post(include_tools: bool) -> dict:
                payload: dict = {
                    "model": model_id,
                    "messages": messages,
                    "temperature": 0.2,
                    "max_tokens": 512,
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
