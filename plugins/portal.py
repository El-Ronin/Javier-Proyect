"""Link Permanente Global (Opción A).

Flujo:
  1. J.A.V.I.E.R. genera una llave aleatoria (128 bits) que solo vive en tu PC y en tu link
     permanente: https://el-ronin.github.io/Javier-Proyect/#<llave>
  2. Cada vez que el túnel de Cloudflare obtiene una URL nueva, se cifra con AES-256-GCM
     (clave derivada de la llave) y se publica en un tema anónimo del relay (ntfy.sh) cuyo
     nombre también se deriva de la llave.
  3. El portal estático de GitHub Pages lee el fragmento '#<llave>' (nunca se envía a ningún
     servidor), descifra la URL en tu navegador y te redirige cuando tu PC responde.

El relay solo ve texto cifrado: sin la llave no puede leer ni falsificar la URL.
"""

import base64
import hashlib
import json
import logging
import re
import secrets
import threading
import time
import urllib.error
import urllib.request

from version import APP_VERSION, PORTAL_RELAY, PORTAL_URL

KEY_REGEX = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
WIRE_PREFIX = "v1."
AAD = b"javier-portal-v1"
HEARTBEAT_SECONDS = 20 * 60  # el relay conserva 12 h; se republica mucho antes
HTTP_TIMEOUT = 10


# ---------------------------------------------------------------------------
# Criptografía (debe coincidir exactamente con docs/portal-core.js)
# ---------------------------------------------------------------------------

def generate_key() -> str:
    return secrets.token_urlsafe(16)  # 22 caracteres, 128 bits de entropía


def is_valid_key(key) -> bool:
    return isinstance(key, str) and bool(KEY_REGEX.match(key))


def derive_topic(key: str) -> str:
    digest = hashlib.sha256(b"javier-portal-topic:" + key.encode("utf-8")).hexdigest()
    return "jvr-" + digest[:40]


def derive_aes_key(key: str) -> bytes:
    return hashlib.sha256(b"javier-portal-aes:" + key.encode("utf-8")).digest()


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64url_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def encrypt_payload(key: str, url: str | None, timestamp: int | None = None) -> str:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    payload = {
        "u": url,
        "t": int(timestamp if timestamp is not None else time.time()),
        "v": APP_VERSION,
    }
    plaintext = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    nonce = secrets.token_bytes(12)
    ciphertext = AESGCM(derive_aes_key(key)).encrypt(nonce, plaintext, AAD)
    return WIRE_PREFIX + _b64url_encode(nonce + ciphertext)


def decrypt_payload(key: str, wire: str) -> dict:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if not wire.startswith(WIRE_PREFIX):
        raise ValueError("Formato de mensaje desconocido")
    raw = _b64url_decode(wire[len(WIRE_PREFIX):])
    nonce, ciphertext = raw[:12], raw[12:]
    plaintext = AESGCM(derive_aes_key(key)).decrypt(nonce, ciphertext, AAD)
    return json.loads(plaintext.decode("utf-8"))


def build_portal_link(key: str) -> str:
    return f"{PORTAL_URL}#{key}"


def make_qr_data_uri(text: str) -> str | None:
    try:
        import segno

        qr = segno.make(text, error="m")
        return qr.svg_data_uri(scale=8, border=4, dark="#0b1220", light="#ffffff")
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Publicador en segundo plano
# ---------------------------------------------------------------------------

class PortalPublisher:
    def __init__(self, logger: logging.Logger | None = None, relay: str = PORTAL_RELAY):
        self.logger = logger or logging.getLogger("javier.portal")
        self.relay = relay.rstrip("/")
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

        self._enabled = False
        self._key: str | None = None
        self._url: str | None = None
        self._dirty = False
        self._pending_offline_keys: list[str] = []

        self._published_key: str | None = None
        self._published_url: str | None = None
        self._last_publish = 0.0
        self._last_publish_epoch = 0.0
        self._retry_at = 0.0
        self._failures = 0

        self._status = "idle"
        self._detail = "Esperando al túnel global..."

    # -- API pública -------------------------------------------------------

    def configure(self, key: str, enabled: bool):
        with self._lock:
            changed = key != self._key
            was_enabled = self._enabled
            new_key = key if is_valid_key(key) else None
            if was_enabled and not (bool(enabled) and new_key) and self._published_url and self._key:
                # Se desactiva: el portal debe dejar de ver un link vigente.
                self._pending_offline_keys.append(self._key)
                self._published_url = None
            self._key = new_key
            self._enabled = bool(enabled) and self._key is not None
            if not self._enabled:
                self._status = "disabled"
                self._detail = "Link permanente desactivado"
            elif changed or not was_enabled:
                self._dirty = True
                self._retry_at = 0.0
                self._status = "idle"
                self._detail = "Esperando al túnel global..."
        self._wake.set()

    def rotate_key(self, new_key: str):
        with self._lock:
            old = self._key
            if old and old != new_key and self._published_url:
                self._pending_offline_keys.append(old)
            self._key = new_key if is_valid_key(new_key) else None
            self._published_key = None
            self._published_url = None
            self._dirty = True
            self._failures = 0
            self._retry_at = 0.0
        self._wake.set()

    def set_url(self, url: str | None):
        """Callback del túnel: URL pública nueva, o None si se apagó."""
        clean = url if (url and str(url).startswith("https://")) else None
        with self._lock:
            if clean == self._url and not (clean is None and self._published_url):
                return
            self._url = clean
            if clean is None and not self._published_url:
                return  # nada que invalidar en el portal
            self._dirty = True
            self._failures = 0
            self._retry_at = 0.0
            if clean is None and self._enabled:
                self._detail = "Túnel apagado; avisando al portal..."
        self._wake.set()

    def start(self):
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._run, daemon=True, name="PortalPublisherThread"
            )
            self._thread.start()

    def stop(self):
        """Detiene el hilo y avisa al portal (cifrado) de que la PC quedó offline."""
        with self._lock:
            enabled = self._enabled
            key = self._key
            announce = enabled and key and self._published_url
            self._published_url = None  # stop() es idempotente
        self._stop.set()
        self._wake.set()
        thread = self._thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        if announce:
            try:
                self._publish(key, None, timeout=4)
                self.logger.info("Portal notificado: PC offline.")
            except Exception as exc:
                self.logger.warning("No se pudo avisar al portal del cierre: %s", exc)

    def get_state(self) -> dict:
        with self._lock:
            return {
                "enabled": self._enabled,
                "status": self._status,
                "detail": self._detail,
                "last_publish": int(self._last_publish_epoch) if self._last_publish_epoch else None,
            }

    def get_key(self) -> str | None:
        with self._lock:
            return self._key

    # -- Internos ----------------------------------------------------------

    def _publish(self, key: str, url: str | None, timeout: float = HTTP_TIMEOUT):
        wire = encrypt_payload(key, url)
        request = urllib.request.Request(
            f"{self.relay}/{derive_topic(key)}",
            data=wire.encode("ascii"),
            method="POST",
            headers={
                "User-Agent": f"JAVIER-Portal/{APP_VERSION}",
                "Content-Type": "text/plain; charset=utf-8",
                "Cache": "yes",
            },
        )
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            resp.read()

    def _next_timeout(self) -> float:
        now = time.monotonic()
        with self._lock:
            if not self._enabled:
                return 30.0
            if self._dirty:
                return max(0.2, self._retry_at - now) if self._retry_at else 0.2
            if self._published_url:
                return max(1.0, self._last_publish + HEARTBEAT_SECONDS - now)
            return 30.0

    def _run(self):
        while not self._stop.is_set():
            self._wake.wait(timeout=self._next_timeout())
            self._wake.clear()
            if self._stop.is_set():
                break

            with self._lock:
                offline_keys = self._pending_offline_keys[:]
                self._pending_offline_keys.clear()
            for old_key in offline_keys:
                try:
                    self._publish(old_key, None)
                except Exception as exc:
                    self.logger.warning("No se pudo invalidar la llave anterior del portal: %s", exc)

            now = time.monotonic()
            with self._lock:
                enabled, key, url = self._enabled, self._key, self._url
                heartbeat_due = bool(
                    self._published_url
                    and url
                    and now - self._last_publish >= HEARTBEAT_SECONDS
                )
                due = enabled and key and (
                    (self._dirty and now >= self._retry_at) or heartbeat_due
                )
                if due and url is None and self._published_url is None:
                    self._dirty = False  # ya está offline para el portal
                    due = False
            if not due:
                continue

            try:
                with self._lock:
                    self._status = "publishing"
                    self._detail = "Actualizando link permanente (cifrado)..."
                self._publish(key, url)
            except Exception as exc:
                with self._lock:
                    self._failures += 1
                    delay = min(5 * (2 ** (self._failures - 1)), 30)
                    self._retry_at = time.monotonic() + delay
                    self._status = "error"
                    self._detail = f"Sin conexión con el relay; reintentando en {delay}s"
                self.logger.warning("Fallo publicando en el portal (%s): %s", type(exc).__name__, exc)
                continue

            with self._lock:
                if key != self._key or url != self._url:
                    # Cambió mientras publicábamos: se vuelve a evaluar.
                    self._dirty = True
                else:
                    self._dirty = False
                self._published_key = key
                self._published_url = url
                self._last_publish = time.monotonic()
                self._last_publish_epoch = time.time()
                self._failures = 0
                self._retry_at = 0.0
                if url:
                    self._status = "published"
                    self._detail = "Link permanente actualizado"
                else:
                    self._status = "idle"
                    self._detail = "PC marcada como offline en el portal"
            if url:
                self.logger.info("Portal actualizado con la URL actual del túnel (cifrada).")
