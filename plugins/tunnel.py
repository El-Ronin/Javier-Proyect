import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
import urllib.parse
import urllib.request

import psutil

from runtime_paths import DEFAULT_SERVER_PORT, get_bin_dir, get_cloudflared_path
from version import APP_VERSION

CLOUDFLARED_API_LATEST = (
    "https://api.github.com/repos/cloudflare/cloudflared/releases/latest"
)
CLOUDFLARED_ASSET_NAME = "cloudflared-windows-amd64.exe"
CLOUDFLARED_ALLOWED_PREFIX = (
    "https://github.com/cloudflare/cloudflared/releases/download/"
)
TRYCLOUDFLARE_REGEX = re.compile(r"https://([a-zA-Z0-9-]+)\.trycloudflare\.com")
MIN_BINARY_BYTES = 5 * 1024 * 1024


def _extract_cloudflared_release(payload: dict) -> tuple[str, str]:
    if not isinstance(payload, dict):
        raise ValueError("Respuesta de release de cloudflared inválida.")

    target_asset = None
    for asset in payload.get("assets") or []:
        name = (asset.get("name") or "").strip()
        if name.lower() == CLOUDFLARED_ASSET_NAME:
            target_asset = asset
            break

    if not target_asset:
        raise ValueError(
            f"No se encontró el asset {CLOUDFLARED_ASSET_NAME} en la release de cloudflared."
        )

    download_url = target_asset.get("browser_download_url")
    if (
        not isinstance(download_url, str)
        or not download_url.startswith(CLOUDFLARED_ALLOWED_PREFIX)
        or "\r" in download_url
        or "\n" in download_url
        or ".." in urllib.parse.unquote(urllib.parse.urlparse(download_url).path)
    ):
        raise ValueError("URL de descarga de cloudflared no permitida.")

    digest_field = target_asset.get("digest")
    if isinstance(digest_field, str):
        m = re.fullmatch(r"sha256:([0-9a-fA-F]{64})", digest_field.strip())
        if m:
            return download_url, m.group(1).lower()

    body = payload.get("body") or ""
    if isinstance(body, str):
        m = re.search(
            rf"{re.escape(CLOUDFLARED_ASSET_NAME)}[^\n\r]*?\b([0-9a-fA-F]{{64}})\b",
            body,
            re.IGNORECASE,
        )
        if m:
            return download_url, m.group(1).lower()

    raise ValueError(
        f"No se encontró un hash SHA-256 válido para {CLOUDFLARED_ASSET_NAME}."
    )


def _verify_authenticode_signature(
    exe_path: str, expected_signer: str = "Cloudflare, Inc."
) -> None:
    if os.name != "nt":
        return
    if not exe_path or not os.path.isfile(exe_path):
        raise ValueError("El binario de cloudflared a verificar no existe.")

    powershell_exe = os.path.join(
        os.environ.get("SystemRoot", r"C:\Windows"),
        "System32",
        "WindowsPowerShell",
        "v1.0",
        "powershell.exe",
    )
    ps_command = (
        "$s = Get-AuthenticodeSignature -LiteralPath $env:JAVIER_VERIFY_PATH; "
        "if ($s.Status -eq 'Valid' -and $s.SignerCertificate -and "
        "$s.SignerCertificate.Subject -like ('*' + $env:JAVIER_VERIFY_SIGNER + '*')) "
        "{ exit 0 }; exit 1"
    )
    env = os.environ.copy()
    env["JAVIER_VERIFY_PATH"] = os.path.abspath(exe_path)
    env["JAVIER_VERIFY_SIGNER"] = expected_signer

    proc = subprocess.run(
        [powershell_exe, "-NoProfile", "-NonInteractive", "-Command", ps_command],
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise ValueError(
            f"Verificación de firma Authenticode fallida para cloudflared ({detail or proc.returncode})."
        )


def extract_tunnel_url(line: str) -> str | None:
    if not line:
        return None
    for m in TRYCLOUDFLARE_REGEX.finditer(line):
        sub = m.group(1)
        if sub.lower() == "api":
            continue
        return m.group(0)
    return None


class CloudflareTunnelManager:
    def __init__(self, logger: logging.Logger | None = None):
        self.logger = logger or logging.getLogger("javier.tunnel")
        self._lock = threading.Lock()
        self._enabled = False
        self._status = "stopped"
        self._public_url: str | None = None
        self._detail = "Desactivado"
        self._download_pct = 0
        self._proc: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None
        self._local_port = DEFAULT_SERVER_PORT
        self._token: str | None = None
        self._custom_hostname: str | None = None
        # Callback opcional: se invoca con la URL pública nueva (o None al apagar el túnel).
        self.on_url_change = None

    def _notify_url(self, url: str | None):
        cb = self.on_url_change
        if not cb:
            return
        try:
            cb(url)
        except Exception:
            self.logger.exception("Error en callback de cambio de URL del túnel")

    def get_state(self) -> dict:
        with self._lock:
            return {
                "status": self._status,
                "public_url": self._public_url,
                "detail": self._detail,
                "download_pct": self._download_pct,
                "enabled": self._enabled,
            }

    def _set_state(
        self,
        *,
        status: str | None = None,
        public_url: str | None = ...,
        detail: str | None = None,
        download_pct: int | None = None,
    ):
        with self._lock:
            if status is not None:
                self._status = status
            if public_url is not ...:
                self._public_url = public_url
            if detail is not None:
                self._detail = detail
            if download_pct is not None:
                self._download_pct = download_pct

    def ensure_binary(self, progress_cb=None) -> str:
        local_bin = get_cloudflared_path()
        if os.path.isfile(local_bin) and os.path.getsize(local_bin) > MIN_BINARY_BYTES:
            return local_bin

        system_bin = shutil.which("cloudflared")
        if system_bin and os.path.isfile(system_bin):
            return system_bin

        os.makedirs(get_bin_dir(), exist_ok=True)
        part_path = local_bin + ".part"
        if os.path.exists(part_path):
            try:
                os.remove(part_path)
            except OSError:
                pass

        self._set_state(
            status="downloading",
            public_url=None,
            detail="Descargando motor Cloudflare Tunnel...",
            download_pct=0,
        )

        api_req = urllib.request.Request(
            CLOUDFLARED_API_LATEST,
            headers={
                "User-Agent": f"JAVIER-Tunnel/{APP_VERSION}",
                "Accept": "application/vnd.github+json",
            },
        )
        with urllib.request.urlopen(api_req, timeout=20) as api_resp:
            release_payload = json.loads(
                api_resp.read().decode("utf-8", errors="replace")
            )

        download_url, expected_sha256 = _extract_cloudflared_release(release_payload)
        self.logger.info("Descargando cloudflared desde %s", download_url)

        req = urllib.request.Request(
            download_url,
            headers={"User-Agent": f"JAVIER-Tunnel/{APP_VERSION}"},
        )
        downloaded = 0
        hasher = hashlib.sha256()
        try:
            with urllib.request.urlopen(req, timeout=90) as resp:
                total = int(resp.headers.get("Content-Length") or 0)
                with open(part_path, "wb") as out:
                    while True:
                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        out.write(chunk)
                        hasher.update(chunk)
                        downloaded += len(chunk)
                        if total > 0:
                            pct = min(100, int(downloaded * 100 / total))
                            self._set_state(
                                detail=f"Descargando Cloudflare Tunnel... {pct}%",
                                download_pct=pct,
                            )
                            if progress_cb:
                                progress_cb(pct)

            if downloaded <= MIN_BINARY_BYTES:
                raise IOError(
                    "El binario descargado de cloudflared es demasiado pequeño o incompleto."
                )

            with open(part_path, "rb") as check_f:
                magic = check_f.read(2)
            if magic != b"MZ":
                raise ValueError(
                    "El archivo descargado de cloudflared no es un ejecutable válido (MZ)."
                )

            actual_sha256 = hasher.hexdigest().lower()
            if not secrets.compare_digest(actual_sha256, expected_sha256):
                raise ValueError(
                    "Error de integridad SHA-256 al descargar cloudflared."
                )

            _verify_authenticode_signature(part_path)
            os.replace(part_path, local_bin)
        except Exception:
            if os.path.exists(part_path):
                try:
                    os.remove(part_path)
                except OSError:
                    pass
            raise

        self.logger.info("cloudflared descargado en %s", local_bin)
        return local_bin

    def _kill_orphan_cloudflared(self, target_bin: str):
        norm_target = os.path.normcase(os.path.abspath(target_bin))
        for proc in psutil.process_iter(["pid", "exe"]):
            try:
                exe = proc.info.get("exe")
                if exe and os.path.normcase(os.path.abspath(exe)) == norm_target:
                    proc.terminate()
                    try:
                        proc.wait(timeout=2)
                    except psutil.TimeoutExpired:
                        proc.kill()
            except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
                continue

    def _terminate_proc(self):
        with self._lock:
            proc = self._proc
            self._proc = None
        if proc and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def start(
        self,
        local_port: int,
        token: str | None = None,
        custom_hostname: str | None = None,
    ):
        with self._lock:
            self._local_port = int(local_port)
            self._token = (token or "").strip() or None
            self._custom_hostname = (custom_hostname or "").strip() or None
            if self._enabled and self._thread and self._thread.is_alive():
                return
            self._enabled = True
            self._status = "connecting"
            self._public_url = None
            self._detail = "Iniciando acceso global..."
            self._thread = threading.Thread(
                target=self._run_supervisor,
                daemon=True,
                name="CloudflareTunnelThread",
            )
            self._thread.start()

    def stop(self):
        with self._lock:
            self._enabled = False
        self._terminate_proc()
        self._set_state(
            status="stopped",
            public_url=None,
            detail="Desactivado",
            download_pct=0,
        )
        self._notify_url(None)

    def restart(
        self,
        local_port: int,
        token: str | None = None,
        custom_hostname: str | None = None,
    ):
        self.stop()
        time.sleep(0.3)
        self.start(local_port, token=token, custom_hostname=custom_hostname)

    def _sleep_while_enabled(self, seconds: float) -> bool:
        deadline = time.monotonic() + max(0.0, seconds)
        while time.monotonic() < deadline:
            with self._lock:
                if not self._enabled:
                    return False
            time.sleep(min(0.25, max(0.0, deadline - time.monotonic())))
        with self._lock:
            return self._enabled

    def _run_supervisor(self):
        exe = None
        ensure_failures = 0
        while True:
            with self._lock:
                if not self._enabled:
                    return
            try:
                exe = self.ensure_binary()
                break
            except Exception as exc:
                ensure_failures += 1
                delay = min(5 * (2 ** (ensure_failures - 1)), 30)
                self.logger.warning(
                    "No se pudo preparar cloudflared (reintento en %ss): %s",
                    delay,
                    exc,
                )
                self._set_state(
                    status="error",
                    public_url=None,
                    detail=f"Sin conexión para iniciar túnel; reintentando en {delay}s...",
                )
                if not self._sleep_while_enabled(delay):
                    return

        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

        while True:
            with self._lock:
                if not self._enabled:
                    break
                port = self._local_port
                token = self._token
                custom_host = self._custom_hostname

            self._kill_orphan_cloudflared(exe)

            if token:
                cmd = [
                    exe,
                    "tunnel",
                    "--no-autoupdate",
                    "--protocol",
                    "http2",
                    "run",
                    "--token",
                    token,
                ]
            else:
                cmd = [
                    exe,
                    "tunnel",
                    "--url",
                    f"http://127.0.0.1:{port}",
                    "--no-autoupdate",
                    "--protocol",
                    "http2",
                ]

            self._set_state(
                status="connecting",
                public_url=None,
                detail="Conectando túnel HTTPS global...",
            )

            try:
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=flags,
                )
            except Exception as exc:
                self.logger.exception("Error iniciando cloudflared: %s", exc)
                self._set_state(status="error", detail=f"Error al iniciar túnel: {exc}")
                time.sleep(5)
                continue

            with self._lock:
                self._proc = proc

            pub_lock = threading.Lock()
            pending_url: str | None = None
            published_url: str | None = None
            fallback_timer: threading.Timer | None = None

            def publish_quick_url(url_to_publish: str):
                nonlocal published_url, fallback_timer
                with pub_lock:
                    with self._lock:
                        still_enabled = self._enabled and self._proc is proc
                    if not still_enabled or proc.poll() is not None:
                        return
                    if published_url == url_to_publish:
                        return
                    published_url = url_to_publish
                    if fallback_timer is not None:
                        fallback_timer.cancel()
                        fallback_timer = None
                self._set_state(
                    status="online",
                    public_url=url_to_publish,
                    detail="Túnel HTTPS activo",
                )
                self.logger.info("Acceso global Cloudflare HTTPS activo: %s", url_to_publish)
                self._notify_url(url_to_publish)

            try:
                if proc.stdout:
                    for raw_line in iter(proc.stdout.readline, ""):
                        with self._lock:
                            still_enabled = self._enabled
                        if not still_enabled:
                            break
                        line = raw_line.strip()
                        if not line:
                            continue
                        if token:
                            if "registered tunnel connection" in line.lower():
                                url_val = custom_host
                                if url_val and not url_val.startswith("http"):
                                    url_val = f"https://{url_val}"
                                self._set_state(
                                    status="online",
                                    public_url=url_val or "Túnel nombrado activo",
                                    detail="Túnel HTTPS activo",
                                )
                                self.logger.info("Túnel Cloudflare con token conectado (%s)", url_val)
                                self._notify_url(url_val)
                        else:
                            found = extract_tunnel_url(line)
                            if found:
                                with pub_lock:
                                    pending_url = found
                                    already_published = published_url == found
                                    if not already_published:
                                        if fallback_timer is not None:
                                            fallback_timer.cancel()
                                        fallback_timer = threading.Timer(
                                            6.0, publish_quick_url, args=(found,)
                                        )
                                        fallback_timer.daemon = True
                                        fallback_timer.start()
                                if not already_published:
                                    self._set_state(
                                        status="connecting",
                                        public_url=None,
                                        detail="Registrando túnel HTTPS en Cloudflare...",
                                    )
                            elif "registered tunnel connection" in line.lower():
                                target_url = None
                                with pub_lock:
                                    if pending_url and published_url != pending_url:
                                        target_url = pending_url
                                if target_url:
                                    publish_quick_url(target_url)
            except Exception as exc:
                self.logger.warning("Lectura de salida de cloudflared interrumpida: %s", exc)
            finally:
                with pub_lock:
                    if fallback_timer is not None:
                        fallback_timer.cancel()
                        fallback_timer = None
                try:
                    if proc.stdout:
                        proc.stdout.close()
                except Exception:
                    pass
                self._terminate_proc()

            with self._lock:
                if not self._enabled:
                    break

            self._set_state(
                status="connecting",
                public_url=None,
                detail="Reconectando túnel...",
            )
            if not self._sleep_while_enabled(4.0):
                break
