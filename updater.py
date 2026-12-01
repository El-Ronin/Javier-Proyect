import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

from runtime_paths import get_runtime_mode
from version import (
    APP_VERSION,
    ASSET_INSTALLER_NAME,
    ASSET_PORTABLE_NAME,
    GITHUB_API_LATEST,
    GITHUB_RELEASES_URL,
)


def parse_version(ver_str: str) -> tuple[int, ...]:
    if not ver_str:
        return (0,)
    cleaned = str(ver_str).strip().lstrip("vV")
    nums = re.findall(r"\d+", cleaned)
    if not nums:
        return (0,)
    return tuple(int(n) for n in nums)


def _select_asset(assets: list, mode: str):
    expected_name = (
        ASSET_INSTALLER_NAME if mode == "installed" else ASSET_PORTABLE_NAME
    )
    expected_lower = expected_name.lower()
    for asset in assets or []:
        name = (asset.get("name") or "").strip()
        if name.lower() == expected_lower:
            return asset
    return None


def check_for_updates(
    current_version: str = APP_VERSION,
    mode: str | None = None,
    timeout: int = 10,
) -> dict:
    runtime_mode = mode or get_runtime_mode()
    if runtime_mode == "dev":
        runtime_mode = "portable"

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

    tag_name = payload.get("tag_name") or ""
    latest_version = tag_name.lstrip("vV") or current_version
    is_newer = parse_version(latest_version) > parse_version(current_version)

    asset = _select_asset(payload.get("assets", []), runtime_mode)
    download_url = asset.get("browser_download_url") if asset else None
    asset_name = asset.get("name") if asset else None
    asset_size = int(asset.get("size") or 0) if asset else 0

    return {
        "update_available": bool(is_newer and download_url),
        "is_newer_version": is_newer,
        "reason": "ok" if (not is_newer or download_url) else "asset_missing",
        "mode": runtime_mode,
        "current_version": current_version,
        "latest_version": latest_version,
        "tag_name": tag_name,
        "release_notes": (payload.get("body") or "").strip(),
        "html_url": payload.get("html_url") or GITHUB_RELEASES_URL,
        "asset_name": asset_name,
        "download_url": download_url,
        "asset_size": asset_size,
    }


def download_update(update_info: dict, progress_callback=None, timeout: int = 60) -> str:
    url = update_info.get("download_url")
    asset_name = update_info.get("asset_name") or "JAVIER-Update.exe"
    latest_version = update_info.get("latest_version") or "latest"
    expected_size = int(update_info.get("asset_size") or 0)

    if not url:
        raise ValueError("No hay URL de descarga disponible para esta edición.")

    dest_dir = os.path.join(tempfile.gettempdir(), "JAVIER_Update", latest_version)
    os.makedirs(dest_dir, exist_ok=True)
    final_path = os.path.join(dest_dir, asset_name)
    part_path = final_path + ".part"

    if os.path.exists(part_path):
        os.remove(part_path)

    req = urllib.request.Request(
        url,
        headers={"User-Agent": f"JAVIER-Updater/{APP_VERSION}"},
    )

    downloaded = 0
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        total = expected_size or int(resp.headers.get("Content-Length") or 0)
        with open(part_path, "wb") as out:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                out.write(chunk)
                downloaded += len(chunk)
                if progress_callback:
                    progress_callback(downloaded, total)

    if expected_size > 0 and downloaded != expected_size:
        try:
            os.remove(part_path)
        except OSError:
            pass
        raise IOError(
            f"Descarga incompleta: se esperaban {expected_size} bytes y se recibieron {downloaded}."
        )

    with open(part_path, "rb") as check_f:
        magic = check_f.read(2)
    if magic != b"MZ":
        try:
            os.remove(part_path)
        except OSError:
            pass
        raise ValueError("El archivo descargado no es un ejecutable de Windows válido (cabecera MZ ausente).")

    os.replace(part_path, final_path)
    return final_path


def build_portable_swap_script(
    target_exe: str,
    new_exe: str,
    pid: int,
    cmd_path: str | None = None,
) -> str:
    if not cmd_path:
        cmd_dir = os.path.join(tempfile.gettempdir(), "JAVIER_Update")
        os.makedirs(cmd_dir, exist_ok=True)
        cmd_path = os.path.join(cmd_dir, "apply_portable_update.cmd")

    backup_exe = target_exe + ".old"
    script_content = (
        "@echo off\r\n"
        "setlocal\r\n"
        f'set "TARGET={target_exe}"\r\n'
        f'set "NEW_EXE={new_exe}"\r\n'
        f'set "BACKUP={backup_exe}"\r\n'
        "set /a TRIES=0\r\n"
        ":WAIT_EXIT\r\n"
        "if %TRIES% GEQ 40 goto FAILED\r\n"
        'if exist "%BACKUP%" del /f /q "%BACKUP%" >nul 2>&1\r\n'
        'move /y "%TARGET%" "%BACKUP%" >nul 2>&1\r\n'
        "if errorlevel 1 (\r\n"
        "    set /a TRIES+=1\r\n"
        "    ping -n 2 127.0.0.1 >nul\r\n"
        "    goto WAIT_EXIT\r\n"
        ")\r\n"
        'move /y "%NEW_EXE%" "%TARGET%" >nul 2>&1\r\n'
        "if errorlevel 1 (\r\n"
        '    move /y "%BACKUP%" "%TARGET%" >nul 2>&1\r\n'
        "    goto FAILED\r\n"
        ")\r\n"
        'del /f /q "%BACKUP%" >nul 2>&1\r\n'
        'start "" "%TARGET%" --updated\r\n'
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
    if not cmd_path:
        cmd_dir = os.path.join(tempfile.gettempdir(), "JAVIER_Update")
        os.makedirs(cmd_dir, exist_ok=True)
        cmd_path = os.path.join(cmd_dir, "apply_installed_update.cmd")

    log_path = os.path.join(os.path.dirname(cmd_path), "setup_install.log")
    exe_name = os.path.basename(app_exe) or "JAVIER.exe"
    script_content = (
        "@echo off\r\n"
        "setlocal\r\n"
        f'set "INSTALLER={installer_path}"\r\n'
        f'set "APP_EXE={app_exe}"\r\n'
        f'set "EXE_NAME={exe_name}"\r\n'
        f'set "LOG_FILE={log_path}"\r\n'
        f"set /a OLD_PID={int(pid)}\r\n"
        "set /a TRIES=0\r\n"
        ":WAIT_EXIT\r\n"
        "if %TRIES% GEQ 20 goto RUN_SETUP\r\n"
        'tasklist /FI "PID eq %OLD_PID%" 2>nul | find "%OLD_PID%" >nul\r\n'
        "if errorlevel 1 goto RUN_SETUP\r\n"
        "set /a TRIES+=1\r\n"
        "ping -n 2 127.0.0.1 >nul\r\n"
        "goto WAIT_EXIT\r\n"
        ":RUN_SETUP\r\n"
        'start /wait "" "%INSTALLER%" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS /LOG="%LOG_FILE%"\r\n'
        "ping -n 3 127.0.0.1 >nul\r\n"
        'tasklist /FI "IMAGENAME eq %EXE_NAME%" 2>nul | find /I "%EXE_NAME%" >nul\r\n'
        "if errorlevel 1 (\r\n"
        '    if exist "%APP_EXE%" start "" "%APP_EXE%" --updated --background\r\n'
        ")\r\n"
        '(goto) 2>nul & del "%~f0"\r\n'
    )
    with open(cmd_path, "w", encoding="utf-8") as f:
        f.write(script_content)
    return cmd_path


def apply_installed_update(installer_path: str, shutdown_fn) -> None:
    app_exe = os.path.abspath(sys.executable)
    cmd_path = build_installed_update_script(installer_path, app_exe, os.getpid())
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
        creationflags=flags,
        close_fds=True,
    )
    if shutdown_fn:
        shutdown_fn()


def apply_portable_update(new_exe_path: str, shutdown_fn) -> None:
    target_exe = os.path.abspath(sys.executable)
    cmd_path = build_portable_swap_script(target_exe, new_exe_path, os.getpid())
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
        creationflags=flags,
        close_fds=True,
    )
    if shutdown_fn:
        shutdown_fn()
