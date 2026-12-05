import copy
import json
import os
import secrets
import sys
import threading

_REPO_ROOT = os.path.dirname(os.path.abspath(__file__))
VALID_EDITION_VARIANTS = ("standard", "ai")

DEFAULT_SERVER_HOST = "0.0.0.0"
DEFAULT_SERVER_PORT = 5001
DEFAULT_LOCAL_MODEL_ID = "qwen2.5-3b"
DEFAULT_API_PROVIDER = "gemini"
DEFAULT_API_MODEL = "gemini-3.8-flash"
DEFAULT_MAX_FILE_MB = 100


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def get_exe_dir() -> str:
    if is_frozen():
        return os.path.dirname(os.path.abspath(sys.executable))
    return _REPO_ROOT


def get_runtime_mode() -> str:
    if not is_frozen():
        return "dev"
    if os.path.exists(os.path.join(get_exe_dir(), "installed.mode")):
        return "installed"
    return "portable"


def get_bundle_dir() -> str:
    if is_frozen():
        return getattr(sys, "_MEIPASS", get_exe_dir())
    return _REPO_ROOT


def get_data_dir() -> str:
    mode = get_runtime_mode()
    if mode == "dev":
        return _REPO_ROOT
    if mode == "installed":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
        return os.path.join(base, "JAVIER")
    return get_exe_dir()


def get_config_file() -> str:
    return os.path.join(get_data_dir(), "config", "settings.json")


def get_example_config_file() -> str:
    return os.path.join(get_bundle_dir(), "config", "settings.example.json")


def get_log_dir() -> str:
    return os.path.join(get_data_dir(), "logs")


def get_log_file() -> str:
    return os.path.join(get_log_dir(), "javier.log")


def get_icon_path() -> str:
    return os.path.join(get_bundle_dir(), "assets", "javier.ico")


def get_bin_dir() -> str:
    return os.path.join(get_data_dir(), "bin")


def get_cloudflared_path() -> str:
    return os.path.join(get_bin_dir(), "cloudflared.exe")


def get_ai_dir() -> str:
    return os.path.join(get_data_dir(), "ai")


def get_ai_bin_dir() -> str:
    return os.path.join(get_ai_dir(), "bin")


def get_ai_models_dir() -> str:
    return os.path.join(get_ai_dir(), "models")


def get_ai_bundles_dir() -> str:
    return os.path.join(get_ai_dir(), "bundles")


def get_bundled_ai_assets_dir() -> str:
    return os.path.join(get_bundle_dir(), "ai_bundles")


def get_llama_server_path() -> str:
    return os.path.join(get_ai_bin_dir(), "llama-server.exe")


def get_edition_file() -> str:
    return os.path.join(get_bundle_dir(), "edition.json")


def get_edition_variant() -> str:
    if is_frozen():
        edition_file = get_edition_file()
        if os.path.isfile(edition_file):
            try:
                with open(edition_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                variant = str(data.get("variant", "") or "").strip().lower()
                if variant in VALID_EDITION_VARIANTS:
                    return variant
            except (OSError, ValueError, AttributeError):
                pass
        return "standard"

    env_val = (os.environ.get("JAVIER_EDITION") or "").strip().lower()
    if env_val in ("standard", "lite", "no-ai", "sin-ia"):
        return "standard"
    if env_val == "ai":
        return "ai"

    edition_file = get_edition_file()
    if os.path.isfile(edition_file):
        try:
            with open(edition_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            variant = str(data.get("variant", "") or "").strip().lower()
            if variant in VALID_EDITION_VARIANTS:
                return variant
        except (OSError, ValueError, AttributeError):
            pass

    return "ai"


def has_ai_assistant() -> bool:
    return get_edition_variant() == "ai"


DEFAULT_SETTINGS_TEMPLATE: dict = {
    "seguridad": {},
    "servidor": {
        "host": DEFAULT_SERVER_HOST,
        "puerto": DEFAULT_SERVER_PORT,
    },
    "tunel": {
        "activo": True,
        "token": "",
        "dominio_fijo": "",
    },
    "portal": {
        "activo": True,
        "llave": "",
    },
    "asistente": {
        "activo": True,
        "modo": "local",
        "modelo_local": DEFAULT_LOCAL_MODEL_ID,
        "inactividad_min": 5,
        "proveedor_api": DEFAULT_API_PROVIDER,
        "modelo_api": DEFAULT_API_MODEL,
        "api_key": "",
        "max_archivo_mb": DEFAULT_MAX_FILE_MB,
        "local_model_configs": {},
    },
    "ui": {
        "theme": "dark",
        "order": ["assistant", "telemetry", "media", "processes", "system"],
        "pinned": [],
        "collapsed": [],
    },
}


def ensure_settings_file(
    config_path: str | None = None,
    example_path: str | None = None,
    *,
    force: bool = False,
) -> tuple[str, bool]:
    """Crea settings.json desde la plantilla si aún no existe (o si force=True)."""
    target = os.path.abspath(config_path or get_config_file())
    if os.path.isfile(target) and not force:
        return target, False

    source = example_path or get_example_config_file()
    data = None
    if source and os.path.isfile(source):
        try:
            with open(source, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                data = loaded
        except (OSError, ValueError):
            data = None

    if data is None:
        data = copy.deepcopy(DEFAULT_SETTINGS_TEMPLATE)

    seg = data.get("seguridad")
    if not isinstance(seg, dict):
        seg = {}
        data["seguridad"] = seg
    if not seg.get("secret_key"):
        seg["secret_key"] = secrets.token_hex(32)

    portal_cfg = data.get("portal")
    if not isinstance(portal_cfg, dict):
        portal_cfg = {"activo": True}
        data["portal"] = portal_cfg
    if not portal_cfg.get("llave"):
        portal_cfg["llave"] = secrets.token_urlsafe(16)

    parent = os.path.dirname(target)
    if parent:
        os.makedirs(parent, exist_ok=True)

    tmp_path = f"{target}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4, ensure_ascii=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, target)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise

    return target, True
