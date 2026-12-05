import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

from runtime_paths import get_edition_variant, get_runtime_mode
from version import (
    APP_VERSION,
    ASSET_AI_INSTALLER_NAME,
    ASSET_AI_PORTABLE_NAME,
    ASSET_INSTALLER_NAME,
    ASSET_PORTABLE_NAME,
    GITHUB_API_LATEST,
    GITHUB_RELEASES_URL,
    GITHUB_REPO,
)

ALLOWED_ASSET_NAMES = {
    ASSET_INSTALLER_NAME,
    ASSET_PORTABLE_NAME,
    ASSET_AI_INSTALLER_NAME,
    ASSET_AI_PORTABLE_NAME,
}
ALLOWED_DOWNLOAD_PREFIX = f"https://github.com/{GITHUB_REPO}/releases/download/"
CHECKSUMS_ASSET_NAME = "SHA256SUMS.txt"
_VERSION_RE = re.compile(r"^\d+(?:\.\d+){1,3}(?:-[A-Za-z0-9.]+)?$")
_SHA256_LINE_RE = re.compile(r"^([0-9a-fA-F]{64})\s+\*?([^\s/\\]+)$")


def _is_allowed_release_url(url: str | None) -> bool:
    if not isinstance(url, str):
        return False
    if "\r" in url or "\n" in url:
        return False
    if not url.startswith(ALLOWED_DOWNLOAD_PREFIX) or len(url) <= len(ALLOWED_DOWNLOAD_PREFIX):
        return False
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or parsed.netloc.lower() != "github.com":
        return False
    unquoted_path = urllib.parse.unquote(parsed.path)
    if ".." in parsed.path or ".." in unquoted_path:
        return False
    return True


def _validate_version_str(ver: str) -> str:
    cleaned = str(ver or "").strip()
    if not _VERSION_RE.fullmatch(cleaned):
        raise ValueError(f"Versión de actualización inválida: {ver!r}")
    return cleaned


def _validate_asset_name(name: str | None) -> str:
    if not isinstance(name, str) or name not in ALLOWED_ASSET_NAMES:
        raise ValueError(f"Nombre de asset no permitido: {name!r}")
    for allowed in ALLOWED_ASSET_NAMES:
        if name == allowed:
            return allowed
    raise ValueError(f"Nombre de asset no permitido: {name!r}")


def _validate_windows_path(path_str: str) -> str:
    if not isinstance(path_str, str) or not path_str.strip():
        raise ValueError("Ruta de archivo vacía o inválida.")
    for bad in ("\x00", "\r", "\n", '"'):
        if bad in path_str:
            raise ValueError("La ruta contiene caracteres no permitidos.")
    return path_str


def _parse_sha256sums(text: str, asset_name: str) -> str | None:
    target_lower = (asset_name or "").strip().lower()
    if not target_lower:
        return None
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        match = _SHA256_LINE_RE.match(line)
        if match and match.group(2).lower() == target_lower:
            return match.group(1).lower()
    return None


def _fetch_expected_sha256(
    checksums_url: str, asset_name: str, timeout: int = 15
) -> str:
    if not _is_allowed_release_url(checksums_url):
        raise ValueError("URL de archivo de checksums no permitida.")
    req = urllib.request.Request(
        checksums_url,
        headers={"User-Agent": f"JAVIER-Updater/{APP_VERSION}"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(65536)
    text = raw.decode("utf-8", errors="replace")
    digest = _parse_sha256sums(text, asset_name)
    if not digest:
        raise ValueError(
            f"No se encontró un hash SHA-256 válido para {asset_name} en {CHECKSUMS_ASSET_NAME}."
        )
    return digest


def parse_version(ver_str: str) -> tuple[int, ...]:
    if not ver_str:
        return (0,)
    cleaned = str(ver_str).strip().lstrip("vV")
    nums = re.findall(r"\d+", cleaned)
    if not nums:
        return (0,)
    return tuple(int(n) for n in nums)


def _find_asset_by_name(assets: list, expected_name: str):
    expected_lower = expected_name.lower()
    for asset in assets or []:
        name = (asset.get("name") or "").strip()
        if name.lower() == expected_lower:
            return asset
    return None


def _select_asset(assets: list, mode: str, variant: str | None = None):
    resolved_variant = (variant or get_edition_variant()).strip().lower()
    if resolved_variant == "ai":
        expected_name = (
            ASSET_AI_INSTALLER_NAME if mode == "installed" else ASSET_AI_PORTABLE_NAME
        )
    else:
        expected_name = (
            ASSET_INSTALLER_NAME if mode == "installed" else ASSET_PORTABLE_NAME
        )
    return _find_asset_by_name(assets, expected_name)


def check_for_updates(
    current_version: str = APP_VERSION,
    mode: str | None = None,
    timeout: int = 10,
    variant: str | None = None,
) -> dict:
    runtime_mode = mode or get_runtime_mode()
    if runtime_mode == "dev":
        runtime_mode = "portable"
    resolved_variant = (variant or get_edition_variant()).strip().lower()
    if resolved_variant not in ("standard", "ai"):
        resolved_variant = "ai"

    req = urllib.request.Request(
        GITHUB_API_LATEST,
        headers={
            "User-Agent": f"JAVIER-Updater/{current_version}",
            "Accept": "application/vnd.github+json",
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return {
                "update_available": False,
                "reason": "no_releases",
                "current_version": current_version,
                "latest_version": current_version,
                "html_url": GITHUB_RELEASES_URL,
            }
        return {
            "update_available": False,
            "reason": f"http_error_{exc.code}",
            "error": str(exc),
            "current_version": current_version,
            "latest_version": current_version,
            "html_url": GITHUB_RELEASES_URL,
        }
    except Exception as exc:
        return {
            "update_available": False,
            "reason": "network_error",
            "error": str(exc),
            "current_version": current_version,
            "latest_version": current_version,
            "html_url": GITHUB_RELEASES_URL,
        }

    tag_name = str(payload.get("tag_name") or "").strip()
    raw_version = tag_name.lstrip("vV")
    if not _VERSION_RE.fullmatch(raw_version):
        return {
            "update_available": False,
            "is_newer_version": False,
            "reason": "invalid_version",
            "mode": runtime_mode,
            "current_version": current_version,
            "latest_version": current_version,
            "tag_name": tag_name,
            "html_url": payload.get("html_url") or GITHUB_RELEASES_URL,
        }

    latest_version = raw_version
    is_newer = parse_version(latest_version) > parse_version(current_version)

    assets = payload.get("assets", [])
    asset = _select_asset(assets, runtime_mode, variant=resolved_variant)
    checksums_asset = _find_asset_by_name(assets, CHECKSUMS_ASSET_NAME)

    raw_download_url = asset.get("browser_download_url") if asset else None
    download_url = (
        raw_download_url if _is_allowed_release_url(raw_download_url) else None
    )

    raw_checksums_url = (
        checksums_asset.get("browser_download_url") if checksums_asset else None
    )
    checksums_url = (
        raw_checksums_url if _is_allowed_release_url(raw_checksums_url) else None
    )

    asset_name = (asset.get("name") or "").strip() if asset else None
    asset_size = int(asset.get("size") or 0) if asset else 0

    update_available = bool(is_newer and download_url and checksums_url)
    if not is_newer:
        reason = "ok"
    elif not download_url:
        reason = "asset_missing"
    elif not checksums_url:
        reason = "checksums_missing"
    else:
        reason = "ok"

    return {
        "update_available": update_available,
        "is_newer_version": is_newer,
        "reason": reason,
        "mode": runtime_mode,
        "variant": resolved_variant,
        "current_version": current_version,
        "latest_version": latest_version,
        "tag_name": tag_name,
        "release_notes": (payload.get("body") or "").strip(),
        "html_url": payload.get("html_url") or GITHUB_RELEASES_URL,
        "asset_name": asset_name,
        "download_url": download_url,
        "checksums_url": checksums_url,
        "asset_size": asset_size,
    }


def download_update(update_info: dict, progress_callback=None, timeout: int = 60) -> str:
    url = update_info.get("download_url")
    checksums_url = update_info.get("checksums_url")
    if not _is_allowed_release_url(url):
        raise ValueError("No hay URL de descarga válida disponible para esta edición.")
    if not _is_allowed_release_url(checksums_url):
        raise ValueError("Falta la URL de verificación SHA-256 (SHA256SUMS.txt).")

    asset_name = _validate_asset_name(update_info.get("asset_name"))
    _validate_version_str(update_info.get("latest_version") or "")
    expected_size = int(update_info.get("asset_size") or 0)

    expected_sha256 = _fetch_expected_sha256(
        checksums_url, asset_name, timeout=min(timeout, 20)
    )

    dest_dir = tempfile.mkdtemp(prefix="javier_upd_")
    final_path = os.path.join(dest_dir, asset_name)
    part_path = final_path + ".part"

    if os.path.exists(part_path):
        os.remove(part_path)

    req = urllib.request.Request(
        url,
        headers={"User-Agent": f"JAVIER-Updater/{APP_VERSION}"},
    )

    downloaded = 0
    hasher = hashlib.sha256()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            total = expected_size or int(resp.headers.get("Content-Length") or 0)
            with open(part_path, "wb") as out:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    out.write(chunk)
                    hasher.update(chunk)
                    downloaded += len(chunk)
                    if progress_callback:
                        progress_callback(downloaded, total)

        if expected_size > 0 and downloaded != expected_size:
            raise IOError(
                f"Descarga incompleta: se esperaban {expected_size} bytes y se recibieron {downloaded}."
            )

        with open(part_path, "rb") as check_f:
            magic = check_f.read(2)
        if magic != b"MZ":
            raise ValueError(
                "El archivo descargado no es un ejecutable de Windows válido (cabecera MZ ausente)."
            )

        actual_sha256 = hasher.hexdigest().lower()
        if not secrets.compare_digest(actual_sha256, expected_sha256):
            raise ValueError(
                "Error de verificación SHA-256: el archivo descargado no coincide con SHA256SUMS.txt."
            )

        os.replace(part_path, final_path)
        return final_path
    except Exception:
        if os.path.exists(part_path):
            try:
                os.remove(part_path)
            except OSError:
                pass
        raise


def build_portable_swap_script(
    target_exe: str,
    new_exe: str,
    pid: int,
    cmd_path: str | None = None,
) -> str:
    _validate_windows_path(target_exe)
    _validate_windows_path(new_exe)
    _validate_windows_path(target_exe + ".old")
    int(pid)
    if cmd_path is None:
        cmd_dir = tempfile.mkdtemp(prefix="javier_cmd_")
        cmd_path = os.path.join(cmd_dir, "apply_portable_update.cmd")
    else:
        _validate_windows_path(cmd_path)

    script_content = (
        "@echo off\r\n"
        "setlocal EnableDelayedExpansion\r\n"
        "set /a TRIES=0\r\n"
        ":WAIT_EXIT\r\n"
        "if %TRIES% GEQ 40 goto FAILED\r\n"
        'if exist "!JAVIER_BACKUP!" del /f /q "!JAVIER_BACKUP!" >nul 2>&1\r\n'
        'move /y "!JAVIER_TARGET!" "!JAVIER_BACKUP!" >nul 2>&1\r\n'
        "if errorlevel 1 (\r\n"
        "    set /a TRIES+=1\r\n"
        "    ping -n 2 127.0.0.1 >nul\r\n"
        "    goto WAIT_EXIT\r\n"
        ")\r\n"
        'move /y "!JAVIER_NEW_EXE!" "!JAVIER_TARGET!" >nul 2>&1\r\n'
        "if errorlevel 1 (\r\n"
        '    move /y "!JAVIER_BACKUP!" "!JAVIER_TARGET!" >nul 2>&1\r\n'
        "    goto FAILED\r\n"
        ")\r\n"
        'del /f /q "!JAVIER_BACKUP!" >nul 2>&1\r\n'
        'start "" "!JAVIER_TARGET!" --updated\r\n'
        ":FAILED\r\n"
        '(goto) 2>nul & del "%~f0"\r\n'
    )
    with open(cmd_path, "w", encoding="utf-8") as f:
        f.write(script_content)
    return cmd_path


def build_installed_update_script(
    installer_path: str,
    app_exe: str,
    pid: int,
    cmd_path: str | None = None,
) -> str:
    _validate_windows_path(installer_path)
    _validate_windows_path(app_exe)
    _validate_windows_path(os.path.basename(app_exe) or "JAVIER.exe")
    if int(pid) <= 0:
        raise ValueError("PID de proceso inválido.")
    if cmd_path is None:
        cmd_dir = tempfile.mkdtemp(prefix="javier_cmd_")
        cmd_path = os.path.join(cmd_dir, "apply_installed_update.cmd")
    else:
        _validate_windows_path(cmd_path)
    _validate_windows_path(os.path.join(os.path.dirname(cmd_path), "setup_install.log"))

    script_content = (
        "@echo off\r\n"
        "setlocal EnableDelayedExpansion\r\n"
        "set /a TRIES=0\r\n"
        ":WAIT_EXIT\r\n"
        "if %TRIES% GEQ 20 goto RUN_SETUP\r\n"
        'tasklist /FI "PID eq !JAVIER_OLD_PID!" 2>nul | find "!JAVIER_OLD_PID!" >nul\r\n'
        "if errorlevel 1 goto RUN_SETUP\r\n"
        "set /a TRIES+=1\r\n"
        "ping -n 2 127.0.0.1 >nul\r\n"
        "goto WAIT_EXIT\r\n"
        ":RUN_SETUP\r\n"
        'start /wait "" "!JAVIER_INSTALLER!" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS /LOG="!JAVIER_LOG_FILE!"\r\n'
        "ping -n 3 127.0.0.1 >nul\r\n"
        'tasklist /FI "IMAGENAME eq !JAVIER_EXE_NAME!" 2>nul | find /I "!JAVIER_EXE_NAME!" >nul\r\n'
        "if errorlevel 1 (\r\n"
        '    if exist "!JAVIER_APP_EXE!" start "" "!JAVIER_APP_EXE!" --updated --background\r\n'
        ")\r\n"
        '(goto) 2>nul & del "%~f0"\r\n'
    )
    with open(cmd_path, "w", encoding="utf-8") as f:
        f.write(script_content)
    return cmd_path


def apply_installed_update(installer_path: str, shutdown_fn) -> None:
    app_exe = _validate_windows_path(os.path.abspath(sys.executable))
    validated_installer = _validate_windows_path(os.path.abspath(installer_path))
    pid = int(os.getpid())
    cmd_path = build_installed_update_script(validated_installer, app_exe, pid)
    log_path = _validate_windows_path(
        os.path.join(os.path.dirname(cmd_path), "setup_install.log")
    )
    exe_name = _validate_windows_path(os.path.basename(app_exe) or "JAVIER.exe")

    env = os.environ.copy()
    env["JAVIER_INSTALLER"] = validated_installer
    env["JAVIER_APP_EXE"] = app_exe
    env["JAVIER_EXE_NAME"] = exe_name
    env["JAVIER_LOG_FILE"] = log_path
    env["JAVIER_OLD_PID"] = str(pid)

    flags = (
        (subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
        if os.name == "nt"
        else 0
    )
    subprocess.Popen(
        ["cmd.exe", "/c", cmd_path],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=env,
        creationflags=flags,
        close_fds=True,
    )
    if shutdown_fn:
        shutdown_fn()


def apply_portable_update(new_exe_path: str, shutdown_fn) -> None:
    target_exe = _validate_windows_path(os.path.abspath(sys.executable))
    validated_new_exe = _validate_windows_path(os.path.abspath(new_exe_path))
    backup_exe = _validate_windows_path(target_exe + ".old")
    cmd_path = build_portable_swap_script(target_exe, validated_new_exe, os.getpid())

    env = os.environ.copy()
    env["JAVIER_TARGET"] = target_exe
    env["JAVIER_NEW_EXE"] = validated_new_exe
    env["JAVIER_BACKUP"] = backup_exe

    flags = (
        (subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
        if os.name == "nt"
        else 0
    )
    subprocess.Popen(
        ["cmd.exe", "/c", cmd_path],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=env,
        creationflags=flags,
        close_fds=True,
    )
    if shutdown_fn:
        shutdown_fn()
