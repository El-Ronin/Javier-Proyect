import json
import os
import sys

_REPO_ROOT = os.path.dirname(os.path.abspath(__file__))
VALID_EDITION_VARIANTS = ("standard", "ai")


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
