import ctypes
from ctypes import wintypes
import logging
from logging.handlers import RotatingFileHandler
import os
import queue
import socket
import sys
import threading
import time
import webbrowser

import webview
import win32api
import win32clipboard
import win32com.client
import win32con
import win32gui
import winerror
from werkzeug.serving import ThreadedWSGIServer

import main as javier_server
from plugins.portal import PortalPublisher, build_portal_link, make_qr_data_uri
from plugins.telemetry import obtener_estado_sistema
from plugins.tunnel import CloudflareTunnelManager
from runtime_paths import (
    get_ai_bin_dir,
    get_ai_models_dir,
    get_config_file,
    get_data_dir,
    get_edition_variant,
    get_exe_dir,
    get_icon_path,
    get_log_dir,
    get_log_file,
    get_runtime_mode,
)
import updater
from version import APP_NAME, APP_VERSION

MUTEX_NAME = "Local\\JavierDesktopAppMutex"
ERROR_ALREADY_EXISTS = 183

CMD_STATUS = 1001
CMD_OPEN_WEB = 1002
CMD_CHECK_UPDATES = 1003
CMD_TOGGLE_STARTUP = 1004
CMD_OPEN_LOGS = 1005
CMD_EXIT = 1006
CMD_COPY_GLOBAL = 1007
CMD_TOGGLE_TUNNEL = 1008
CMD_COPY_PERMANENT = 1009

WM_TRAY_CALLBACK = win32con.WM_USER + 20
WM_TRAY_BALLOON = win32con.WM_USER + 21

STARTUP_DIR = os.path.join(
    os.environ.get("APPDATA", ""),
    "Microsoft",
    "Windows",
    "Start Menu",
    "Programs",
    "Startup",
)
STARTUP_SHORTCUT = os.path.join(STARTUP_DIR, "JAVIER-App.lnk")

_mutex_handle = None


class _StreamToLogger:
    def __init__(self, logger: logging.Logger, level: int):
        self.logger = logger
        self.level = level
        self._buf = ""

    def write(self, message: str):
        if not message:
            return
        self._buf += message
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            line = line.rstrip("\r")
            if line:
                self.logger.log(self.level, line)

    def flush(self):
        if self._buf.strip():
            self.logger.log(self.level, self._buf.strip())
            self._buf = ""

    def isatty(self):
        return False


def configurar_logging() -> logging.Logger:
    log_dir = get_log_dir()
    os.makedirs(log_dir, exist_ok=True)
    log_file = get_log_file()

    logger = logging.getLogger("javier.desktop")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        handler = RotatingFileHandler(
            log_file,
            maxBytes=2 * 1024 * 1024,
            backupCount=2,
            encoding="utf-8",
        )
        formatter = logging.Formatter(
            "%(asctime)s [%(levelname)s] %(message)s",
            datefmt="[%Y-%m-%d %H:%M:%S]",
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)

    if sys.stdout is None:
        sys.stdout = _StreamToLogger(logger, logging.INFO)
    if sys.stderr is None:
        sys.stderr = _StreamToLogger(logger, logging.ERROR)

    werkzeug_log = logging.getLogger("werkzeug")
    for h in logger.handlers:
        if h not in werkzeug_log.handlers:
            werkzeug_log.addHandler(h)
    werkzeug_log.setLevel(logging.INFO)
    return logger


def adquirir_mutex_unico() -> bool:
    global _mutex_handle
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE

    handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if not handle:
        return False
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle(handle)
        return False
    _mutex_handle = handle
    return True


def liberar_mutex_unico():
    global _mutex_handle
    if _mutex_handle:
        try:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
            kernel32.CloseHandle(_mutex_handle)
        except Exception:
            pass
        _mutex_handle = None


def copiar_portapapeles(texto: str) -> bool:
    try:
        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardText(str(texto), win32clipboard.CF_UNICODETEXT)
        finally:
            win32clipboard.CloseClipboard()
        return True
    except Exception:
        return False


def obtener_ip_local() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        try:
            return socket.gethostbyname(socket.gethostname())
        except Exception:
            return "127.0.0.1"


def inicio_windows_activo() -> bool:
    return bool(STARTUP_DIR and os.path.exists(STARTUP_SHORTCUT))


def activar_inicio_windows(activar: bool) -> bool:
    if not STARTUP_DIR:
        return False
    legacy_ai_shortcut = os.path.join(STARTUP_DIR, "JAVIER-AI-App.lnk")
    if os.path.exists(legacy_ai_shortcut):
        try:
            os.remove(legacy_ai_shortcut)
        except OSError:
            pass
    if activar:
        os.makedirs(STARTUP_DIR, exist_ok=True)
        import pythoncom

        pythoncom.CoInitialize()
        try:
            shell = win32com.client.Dispatch("WScript.Shell")
            acceso = shell.CreateShortCut(STARTUP_SHORTCUT)
            if getattr(sys, "frozen", False):
                acceso.Targetpath = os.path.abspath(sys.executable)
                acceso.Arguments = "--background"
            else:
                pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
                acceso.Targetpath = pythonw if os.path.exists(pythonw) else sys.executable
                acceso.Arguments = f'"{os.path.abspath(__file__)}" --background'
            acceso.WorkingDirectory = get_exe_dir()
            acceso.Description = f"{APP_NAME} - Monitor y Control Remoto"
            acceso.WindowStyle = 7
            icon_path = get_icon_path()
            if os.path.exists(icon_path):
                acceso.IconLocation = icon_path
            acceso.save()
        finally:
            pythoncom.CoUninitialize()
        return True
    else:
        if os.path.exists(STARTUP_SHORTCUT):
            os.remove(STARTUP_SHORTCUT)
        return False


def _aplicar_estilo_ventana_win11(title: str):
    try:
        hwnd = win32gui.FindWindow(None, title)
        if not hwnd:
            return
        # Esquinas redondeadas nativas en Windows 11 (DWMWA_WINDOW_CORNER_PREFERENCE = 33, DWMWCP_ROUND = 2)
        preference = ctypes.c_int(2)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            wintypes.HWND(hwnd),
            wintypes.DWORD(33),
            ctypes.byref(preference),
            ctypes.sizeof(preference),
        )
        icon_path = get_icon_path()
        if os.path.isfile(icon_path):
            hicon_big = win32gui.LoadImage(
                0, icon_path, win32con.IMAGE_ICON, 32, 32, win32con.LR_LOADFROMFILE
            )
            hicon_small = win32gui.LoadImage(
                0, icon_path, win32con.IMAGE_ICON, 16, 16, win32con.LR_LOADFROMFILE
            )
            win32gui.SendMessage(hwnd, win32con.WM_SETICON, win32con.ICON_BIG, hicon_big)
            win32gui.SendMessage(hwnd, win32con.WM_SETICON, win32con.ICON_SMALL, hicon_small)
    except Exception:
        pass


class TrayIconThread(threading.Thread):
    def __init__(
        self,
        ui_queue: queue.Queue,
        logger: logging.Logger,
        is_tunnel_enabled_fn=None,
    ):
        super().__init__(daemon=True, name="TrayIconThread")
        self.ui_queue = ui_queue
        self.logger = logger
        self.is_tunnel_enabled_fn = is_tunnel_enabled_fn or (lambda: False)
        self.hwnd = None
        self.hicon = None
        self._ready = threading.Event()
        self._pending_balloon = None
        self._lock = threading.Lock()

    def run(self):
        try:
            msg_taskbar_restart = win32gui.RegisterWindowMessage("TaskbarCreated")
            message_map = {
                msg_taskbar_restart: self._on_restart,
                win32con.WM_DESTROY: self._on_destroy,
                win32con.WM_COMMAND: self._on_command,
                WM_TRAY_CALLBACK: self._on_tray_notify,
                WM_TRAY_BALLOON: self._on_balloon_msg,
                getattr(win32con, "WM_QUERYENDSESSION", 0x0011): self._on_query_endsession,
                getattr(win32con, "WM_ENDSESSION", 0x0016): self._on_endsession,
            }

            wc = win32gui.WNDCLASS()
            hinst = wc.hInstance = win32api.GetModuleHandle(None)
            wc.lpszClassName = "JavierTrayWindowClass"
            wc.style = win32con.CS_VREDRAW | win32con.CS_HREDRAW
            wc.hCursor = win32api.LoadCursor(0, win32con.IDC_ARROW)
            wc.hbrBackground = win32con.COLOR_WINDOW
            wc.lpfnWndProc = message_map

            try:
                win32gui.RegisterClass(wc)
            except win32gui.error as err:
                if err.winerror != winerror.ERROR_CLASS_ALREADY_EXISTS:
                    raise

            self.hwnd = win32gui.CreateWindow(
                wc.lpszClassName,
                "J.A.V.I.E.R. Tray",
                win32con.WS_OVERLAPPED | win32con.WS_SYSMENU,
                0,
                0,
                win32con.CW_USEDEFAULT,
                win32con.CW_USEDEFAULT,
                0,
                0,
                hinst,
                None,
            )
            win32gui.UpdateWindow(self.hwnd)
            self._create_icon()
            self._ready.set()
            win32gui.PumpMessages()
        except Exception as exc:
            self.logger.exception("Error en hilo de bandeja del sistema: %s", exc)
            self._ready.set()

    def _create_icon(self):
        hinst = win32api.GetModuleHandle(None)
        icon_path = get_icon_path()
        if os.path.isfile(icon_path):
            flags = win32con.LR_LOADFROMFILE | win32con.LR_DEFAULTSIZE
            self.hicon = win32gui.LoadImage(
                hinst, icon_path, win32con.IMAGE_ICON, 0, 0, flags
            )
        else:
            self.hicon = win32gui.LoadIcon(0, win32con.IDI_APPLICATION)

        nid_flags = win32gui.NIF_ICON | win32gui.NIF_MESSAGE | win32gui.NIF_TIP
        nid = (
            self.hwnd,
            0,
            nid_flags,
            WM_TRAY_CALLBACK,
            self.hicon,
            f"{APP_NAME} v{APP_VERSION}",
        )
        try:
            win32gui.Shell_NotifyIcon(win32gui.NIM_ADD, nid)
        except win32gui.error:
            pass

    def show_balloon(self, title: str, msg: str):
        self._ready.wait(timeout=3.0)
        if not self.hwnd:
            return
        with self._lock:
            self._pending_balloon = (title[:63], msg[:255])
        try:
            win32gui.PostMessage(self.hwnd, WM_TRAY_BALLOON, 0, 0)
        except win32gui.error:
            pass

    def stop(self):
        if self.hwnd:
            try:
                win32gui.PostMessage(self.hwnd, win32con.WM_CLOSE, 0, 0)
            except win32gui.error:
                pass

    def _on_restart(self, hwnd, msg, wparam, lparam):
        self._create_icon()
        return 0

    def _on_destroy(self, hwnd, msg, wparam, lparam):
        try:
            win32gui.Shell_NotifyIcon(win32gui.NIM_DELETE, (self.hwnd, 0))
        except win32gui.error:
            pass
        win32gui.PostQuitMessage(0)
        return 0

    def _on_query_endsession(self, hwnd, msg, wparam, lparam):
        return 1

    def _on_endsession(self, hwnd, msg, wparam, lparam):
        if wparam:
            self.ui_queue.put(("exit", None))
        return 0

    def _on_balloon_msg(self, hwnd, msg, wparam, lparam):
        with self._lock:
            payload = self._pending_balloon
            self._pending_balloon = None
        if not payload:
            return 0
        title, text = payload
        nid = (
            self.hwnd,
            0,
            win32gui.NIF_INFO,
            WM_TRAY_CALLBACK,
            self.hicon,
            f"{APP_NAME} v{APP_VERSION}",
            text,
            200,
            title,
            win32gui.NIIF_INFO,
        )
        try:
            win32gui.Shell_NotifyIcon(win32gui.NIM_MODIFY, nid)
        except win32gui.error:
            pass
        return 0

    def _on_tray_notify(self, hwnd, msg, wparam, lparam):
        if lparam in (win32con.WM_LBUTTONUP, win32con.WM_LBUTTONDBLCLK):
            self.ui_queue.put(("show_status", None))
        elif lparam == win32con.WM_RBUTTONUP:
            self._show_context_menu()
        return 1

    def _show_context_menu(self):
        menu = win32gui.CreatePopupMenu()
        win32gui.AppendMenu(
            menu, win32con.MF_STRING, CMD_STATUS, f"Panel de Estado (v{APP_VERSION})"
        )
        win32gui.AppendMenu(
            menu, win32con.MF_STRING, CMD_OPEN_WEB, "Abrir Panel Web"
        )
        win32gui.AppendMenu(
            menu, win32con.MF_STRING, CMD_COPY_PERMANENT, "Copiar Link Permanente"
        )
        win32gui.AppendMenu(
            menu, win32con.MF_STRING, CMD_COPY_GLOBAL, "Copiar Link Temporal (HTTPS)"
        )
        tunnel_flag = win32con.MF_STRING | (
            win32con.MF_CHECKED if self.is_tunnel_enabled_fn() else win32con.MF_UNCHECKED
        )
        win32gui.AppendMenu(
            menu, tunnel_flag, CMD_TOGGLE_TUNNEL, "Acceso Global (Cloudflare)"
        )
        win32gui.AppendMenu(menu, win32con.MF_SEPARATOR, 0, "")
        win32gui.AppendMenu(
            menu, win32con.MF_STRING, CMD_CHECK_UPDATES, "Buscar actualizaciones..."
        )
        startup_flag = win32con.MF_STRING | (
            win32con.MF_CHECKED if inicio_windows_activo() else win32con.MF_UNCHECKED
        )
        win32gui.AppendMenu(
            menu, startup_flag, CMD_TOGGLE_STARTUP, "Iniciar con Windows"
        )
        win32gui.AppendMenu(
            menu, win32con.MF_STRING, CMD_OPEN_LOGS, "Ver archivo de logs"
        )
        win32gui.AppendMenu(menu, win32con.MF_SEPARATOR, 0, "")
        win32gui.AppendMenu(menu, win32con.MF_STRING, CMD_EXIT, "Salir")

        pos = win32gui.GetCursorPos()
        win32gui.SetForegroundWindow(self.hwnd)
        win32gui.TrackPopupMenu(
            menu, win32con.TPM_LEFTALIGN, pos[0], pos[1], 0, self.hwnd, None
        )
        win32gui.PostMessage(self.hwnd, win32con.WM_NULL, 0, 0)
        win32gui.DestroyMenu(menu)

    def _on_command(self, hwnd, msg, wparam, lparam):
        cmd_id = win32api.LOWORD(wparam)
        if cmd_id == CMD_STATUS:
            self.ui_queue.put(("show_status", None))
        elif cmd_id == CMD_OPEN_WEB:
            self.ui_queue.put(("open_web", None))
        elif cmd_id == CMD_COPY_GLOBAL:
            self.ui_queue.put(("copy_global", None))
        elif cmd_id == CMD_COPY_PERMANENT:
            self.ui_queue.put(("copy_permanent", None))
        elif cmd_id == CMD_TOGGLE_TUNNEL:
            self.ui_queue.put(("toggle_tunnel", None))
        elif cmd_id == CMD_CHECK_UPDATES:
            self.ui_queue.put(("manual_update_check", None))
        elif cmd_id == CMD_TOGGLE_STARTUP:
            self.ui_queue.put(("toggle_startup", None))
        elif cmd_id == CMD_OPEN_LOGS:
            self.ui_queue.put(("open_logs", None))
        elif cmd_id == CMD_EXIT:
            self.ui_queue.put(("exit", None))
        return 0


class _ExclusiveWSGIServer(ThreadedWSGIServer):
    allow_reuse_address = False

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def puerto_disponible(puerto: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", puerto), timeout=0.25):
            return False
    except OSError:
        pass

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind(("0.0.0.0", puerto))
        return True
    except OSError:
        return False
    finally:
        try:
            sock.close()
        except OSError:
            pass


def seleccionar_puerto_libre(puerto_preferido: int) -> int:
    for candidato in range(puerto_preferido, puerto_preferido + 26):
        if puerto_disponible(candidato):
            return candidato
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("0.0.0.0", 0))
        return int(sock.getsockname()[1])
    finally:
        try:
            sock.close()
        except OSError:
            pass


class DesktopJSAPI:
    def __init__(self, app: "JavierDesktopApp"):
        self._app = app

    def get_state(self) -> dict:
        return self._app.build_state_snapshot()

    def set_theme(self, theme: str) -> dict:
        self._app.set_theme(theme)
        return {"ok": True}

    def set_startup(self, enabled: bool) -> dict:
        activar_inicio_windows(bool(enabled))
        return {"ok": True, "enabled": inicio_windows_activo()}

    def set_global_access(self, enabled: bool) -> dict:
        self._app.set_global_access(bool(enabled), notify=False)
        return {
            "ok": True,
            "global_enabled": bool(self._app._tunnel_enabled),
            "portal_enabled": bool(self._app._portal_enabled),
            "tunnel_enabled": bool(self._app._tunnel_enabled),
        }

    def set_tunnel(self, enabled: bool) -> dict:
        return self.set_global_access(enabled)

    def regen_tunnel(self) -> dict:
        self._app.regen_tunnel()
        return {"ok": True}

    def set_portal(self, enabled: bool) -> dict:
        return self.set_global_access(enabled)

    def regen_portal_key(self) -> dict:
        self._app.regen_portal_key()
        return {"ok": True}

    def open_url(self, url: str) -> dict:
        if url and str(url).startswith(("http://", "https://")):
            webbrowser.open(str(url))
        return {"ok": True}

    def copy_text(self, text: str) -> dict:
        return {"ok": copiar_portapapeles(str(text or ""))}

    def open_logs(self) -> dict:
        log_file = get_log_file()
        if os.path.exists(log_file):
            os.startfile(log_file)
        return {"ok": True}

    def open_data_dir(self) -> dict:
        data_dir = get_data_dir()
        os.makedirs(data_dir, exist_ok=True)
        os.startfile(data_dir)
        return {"ok": True}

    def open_config_dir(self) -> dict:
        config_dir = os.path.dirname(os.path.abspath(get_config_file()))
        os.makedirs(config_dir, exist_ok=True)
        os.startfile(config_dir)
        return {"ok": True, "path": config_dir}

    def check_updates(self) -> dict:
        return self._app.check_updates_sync()

    def start_update(self) -> dict:
        self._app.start_update_download()
        return {"ok": True}

    def dismiss_update(self) -> dict:
        self._app.dismiss_update()
        return {"ok": True}

    def minimize_window(self) -> dict:
        self._app.minimize_window()
        return {"ok": True}

    def hide_window(self) -> dict:
        self._app.hide_window()
        return {"ok": True}

    def quit_app(self) -> dict:
        threading.Thread(target=self._app.shutdown, daemon=True).start()
        return {"ok": True}

    def save_assistant_config(self, cfg: dict) -> dict:
        if not javier_server.asistente_disponible():
            return {"ok": False, "message": "Asistente IA no incluido en esta edición."}
        saved = javier_server._aplicar_cambio_config_asistente(cfg if isinstance(cfg, dict) else {})
        return {
            "ok": True,
            "assistant": javier_server.assistant_manager.get_public_status(saved),
        }

    def download_local_model(self, model_id: str | None = None) -> dict:
        if not javier_server.asistente_disponible():
            return {"ok": False, "message": "Asistente IA no incluido en esta edición."}
        target = model_id or javier_server.obtener_config_asistente().get("modelo_local")
        return javier_server.assistant_manager.local_llm.start_prepare_async(target)

    def cancel_local_download(self) -> dict:
        if not javier_server.asistente_disponible():
            return {"ok": False, "message": "Asistente IA no incluido en esta edición."}
        return javier_server.assistant_manager.local_llm.cancel_download()

    def unload_local_model(self) -> dict:
        if not javier_server.asistente_disponible():
            return {"ok": False, "message": "Asistente IA no incluido en esta edición."}
        ok, msg = javier_server.assistant_manager.local_llm.unload()
        return {"ok": ok, "message": msg}

    def delete_local_model(self, model_id: str | None = None) -> dict:
        if not javier_server.asistente_disponible():
            return {"ok": False, "message": "Asistente IA no incluido en esta edición."}
        target = model_id or javier_server.obtener_config_asistente().get("modelo_local")
        ok, msg = javier_server.assistant_manager.local_llm.delete_model(target)
        return {"ok": ok, "message": msg}

    def open_models_dir(self) -> dict:
        if not javier_server.asistente_disponible():
            return {"ok": False, "message": "Asistente IA no incluido en esta edición."}
        models_dir = os.path.abspath(get_ai_models_dir())
        os.makedirs(models_dir, exist_ok=True)
        os.startfile(models_dir)
        return {"ok": True, "path": models_dir}

    def open_runtime_dir(self) -> dict:
        if not javier_server.asistente_disponible():
            return {"ok": False, "message": "Asistente IA no incluido en esta edición."}
        bin_dir = os.path.abspath(get_ai_bin_dir())
        os.makedirs(bin_dir, exist_ok=True)
        os.startfile(bin_dir)
        return {"ok": True, "path": bin_dir}

    def rescan_local_models(self) -> dict:
        if not javier_server.asistente_disponible():
            return {"ok": False, "message": "Asistente IA no incluido en esta edición."}
        cfg = javier_server.obtener_config_asistente()
        return {
            "ok": True,
            "assistant": javier_server.assistant_manager.get_public_status(
                cfg, include_local_paths=True
            ),
        }

    def import_local_model_dialog(self) -> dict:
        if not javier_server.asistente_disponible():
            return {"ok": False, "message": "Asistente IA no incluido en esta edición."}
        win = self._app._window
        if not win:
            return {"ok": False, "message": "Ventana de escritorio no disponible."}
        dialog_type = getattr(getattr(webview, "FileDialog", None), "OPEN", None) or getattr(
            webview, "OPEN_DIALOG", 10
        )
        selection = win.create_file_dialog(
            dialog_type,
            allow_multiple=False,
            file_types=("Modelos GGUF o ZIP (*.gguf;*.zip;*.gz)", "Todos los archivos (*.*)"),
        )
        if not selection:
            return {"ok": False, "cancelled": True, "message": "Selección cancelada."}
        src_path = selection[0] if isinstance(selection, (list, tuple)) else str(selection)
        return javier_server.assistant_manager.local_llm.import_local_file_async(src_path)

    def download_custom_model_url(self, url: str, custom_name: str = "") -> dict:
        if not javier_server.asistente_disponible():
            return {"ok": False, "message": "Asistente IA no incluido en esta edición."}
        return javier_server.assistant_manager.local_llm.start_custom_url_download_async(
            url, custom_name=custom_name
        )

    def install_local_runtime(self, prefer_gpu: bool = False) -> dict:
        if not javier_server.asistente_disponible():
            return {"ok": False, "message": "Asistente IA no incluido en esta edición."}
        return javier_server.assistant_manager.local_llm.start_install_runtime_async(
            prefer_gpu=bool(prefer_gpu)
        )

    def get_hardware_profile(self) -> dict:
        if not javier_server.asistente_disponible():
            return {"ok": False, "message": "Asistente IA no incluido en esta edición."}
        from plugins.local_hardware import get_pc_hardware_profile

        return {"ok": True, "hardware": get_pc_hardware_profile(force_refresh=True)}

    def evaluate_model_fit(self, model_id: str, cfg: dict | None = None) -> dict:
        if not javier_server.asistente_disponible():
            return {"ok": False, "message": "Asistente IA no incluido en esta edición."}
        from plugins.local_hardware import (
            evaluate_model_compatibility,
            get_pc_hardware_profile,
        )

        hw = get_pc_hardware_profile()
        meta = javier_server.assistant_manager.local_llm.get_model_metadata(model_id)
        if cfg is None:
            saved_cfgs = javier_server.obtener_config_asistente().get("local_model_configs") or {}
            cfg = saved_cfgs.get(model_id)
        evaluation = evaluate_model_compatibility(hw, meta, cfg)
        return {"ok": True, "hardware": hw, "model": meta, "evaluation": evaluation}

    def save_local_model_config(self, model_id: str, cfg: dict) -> dict:
        if not javier_server.asistente_disponible():
            return {"ok": False, "message": "Asistente IA no incluido en esta edición."}
        from plugins.local_hardware import sanitize_local_model_config

        llm = javier_server.assistant_manager.local_llm
        if not llm.is_valid_model_id(model_id):
            return {"ok": False, "message": "Modelo local no válido."}
        current = javier_server.obtener_config_asistente()
        all_cfgs = dict(current.get("local_model_configs") or {})
        all_cfgs[model_id] = sanitize_local_model_config(cfg if isinstance(cfg, dict) else {})
        saved = javier_server._aplicar_cambio_config_asistente({"local_model_configs": all_cfgs})
        return {
            "ok": True,
            "assistant": javier_server.assistant_manager.get_public_status(
                saved, include_local_paths=True
            ),
        }

    def test_assistant_api(self, provider: str, api_key: str, model: str) -> dict:
        if not javier_server.asistente_disponible():
            return {"ok": False, "message": "Asistente IA no incluido en esta edición."}
        key = (api_key or "").strip()
        if not key:
            cfg = javier_server.obtener_config_asistente()
            prov_eff = (provider or cfg.get("proveedor_api") or "gemini").strip().lower()
            key = (cfg.get("api_keys") or {}).get(prov_eff, "") or (
                cfg.get("api_key", "") if prov_eff == cfg.get("proveedor_api") else ""
            )
        return javier_server.assistant_manager.test_api_connection(provider, key, model)

    def fetch_assistant_models(self, provider: str, api_key: str = "") -> dict:
        if not javier_server.asistente_disponible():
            return {"ok": False, "models": [], "message": "Asistente IA no incluido en esta edición."}
        key = (api_key or "").strip()
        if not key:
            cfg = javier_server.obtener_config_asistente()
            prov_eff = (provider or cfg.get("proveedor_api") or "gemini").strip().lower()
            key = (cfg.get("api_keys") or {}).get(prov_eff, "") or (
                cfg.get("api_key", "") if prov_eff == cfg.get("proveedor_api") else ""
            )
        return javier_server.assistant_manager.fetch_provider_models(provider, key)

    def get_visual_settings(self) -> dict:
        res = dict(javier_server.obtener_ajustes_visuales())
        res["config_path"] = os.path.abspath(get_config_file())
        return res

    def save_visual_settings(self, payload: dict) -> dict:
        res = javier_server.actualizar_ajustes_visuales(
            payload if isinstance(payload, dict) else {}
        )
        if (
            res.get("ok")
            and res.get("tunnel_changed")
            and self._app._tunnel_enabled
            and javier_server.sistema_configurado()
        ):
            threading.Thread(target=self._app._restart_tunnel, daemon=True).start()
        return res


class JavierDesktopApp:
    def __init__(self, logger: logging.Logger, background: bool, updated: bool):
        self.logger = logger
        self.background = background
        self.updated = updated
        self.mode = get_runtime_mode()
        self.ui_queue: queue.Queue = queue.Queue()
        self.log_dir = get_log_dir()
        self.quit_signal = os.path.join(self.log_dir, "quit.signal")
        self.show_signal = os.path.join(self.log_dir, "show_ui.signal")
        self._shutting_down = False
        self._window = None
        self._window_visible = False
        variant_prefix = " AI" if get_edition_variant() == "ai" else ""
        self._window_title = f"{APP_NAME}{variant_prefix} v{APP_VERSION}"
        self._lock = threading.Lock()
        self._latest_telemetry = {}
        self._update_check_running = False
        self._update_info = None
        self._update_ui = {"visible": False}

        self._theme = javier_server.obtener_tema_ui()

        self.host, puerto_preferido = javier_server.obtener_host_puerto()
        self.puerto = seleccionar_puerto_libre(puerto_preferido)
        self._puerto_alternativo = self.puerto != puerto_preferido
        if self._puerto_alternativo:
            self.logger.warning(
                "Puerto %s ocupado por otro programa; usando automáticamente el puerto %s.",
                puerto_preferido,
                self.puerto,
            )

        try:
            self.server = _ExclusiveWSGIServer(self.host, self.puerto, javier_server.app)
        except (OSError, SystemExit) as exc:
            self.logger.error("No se pudo iniciar en puerto %s: %s", self.puerto, exc)
            raise SystemExit(1)

        self.server_thread = threading.Thread(
            target=self.server.serve_forever,
            daemon=True,
            name="FlaskServerThread",
        )
        self.server_thread.start()
        self.logger.info(
            "Servidor %s v%s iniciado en modo '%s' (%s:%s)",
            APP_NAME,
            APP_VERSION,
            self.mode,
            self.host,
            self.puerto,
        )

        self.tunnel = CloudflareTunnelManager(self.logger)
        self._tunnel_enabled = bool(javier_server.obtener_config_tunel().get("activo", True))

        # Link Permanente Global unificado con Acceso Global (Cloudflare HTTPS).
        self.portal = PortalPublisher(self.logger)
        portal_cfg = javier_server.obtener_config_portal()
        self._portal_enabled = self._tunnel_enabled
        if bool(portal_cfg.get("activo")) != self._tunnel_enabled:
            javier_server.actualizar_config_portal(self._tunnel_enabled)
        self.portal.configure(portal_cfg["llave"], self._portal_enabled)
        self.tunnel.on_url_change = self.portal.set_url
        self.portal.start()
        self._qr_cache = (None, None)

        self.tray = TrayIconThread(
            self.ui_queue,
            self.logger,
            is_tunnel_enabled_fn=lambda: bool(self._tunnel_enabled),
        )
        self.tray.start()

        if self._tunnel_enabled and javier_server.sistema_configurado():
            self._start_tunnel()

        self.js_api = DesktopJSAPI(self)

    def _edition_label(self) -> str:
        variant_label = "AI" if get_edition_variant() == "ai" else "Estándar"
        if self.mode == "installed":
            return f"{variant_label} • Instalada"
        if self.mode == "portable":
            return f"{variant_label} • Portable"
        return f"{variant_label} • Desarrollo"

    def _start_tunnel(self):
        cfg = javier_server.obtener_config_tunel()
        self.tunnel.start(
            self.puerto,
            token=cfg.get("token"),
            custom_hostname=cfg.get("dominio_fijo"),
        )

    def _restart_tunnel(self):
        cfg = javier_server.obtener_config_tunel()
        self.tunnel.restart(
            self.puerto,
            token=cfg.get("token"),
            custom_hostname=cfg.get("dominio_fijo"),
        )

    def set_theme(self, theme: str):
        clean = "light" if theme == "light" else "dark"
        self._theme = clean
        try:
            javier_server.actualizar_tema_ui(clean)
        except Exception:
            pass

    def set_global_access(self, activar: bool, notify: bool = False):
        enabled = bool(activar)
        self._tunnel_enabled = enabled
        self._portal_enabled = enabled
        javier_server.actualizar_config_tunel(enabled)
        javier_server.actualizar_config_portal(enabled)
        cfg = javier_server.obtener_config_portal()

        if enabled:
            self.portal.configure(cfg["llave"], True)
            if javier_server.sistema_configurado():
                self._start_tunnel()
                st = self.tunnel.get_state()
                if st.get("status") == "online":
                    self.portal.set_url(st.get("public_url"))
                if notify:
                    self.tray.show_balloon(
                        APP_NAME, "Acceso Global y Link Permanente activados."
                    )
            elif notify:
                self.tray.show_balloon(
                    APP_NAME,
                    "Configura tu contraseña inicial para activar el acceso global.",
                )
        else:
            self.portal.configure(cfg["llave"], False)
            self.tunnel.stop()
            if notify:
                self.tray.show_balloon(
                    APP_NAME, "Acceso Global y Link Permanente desactivados."
                )

    def toggle_tunnel(self, activar: bool, notify: bool = False):
        self.set_global_access(activar, notify=notify)

    def regen_tunnel(self):
        if not javier_server.sistema_configurado():
            return
        self._tunnel_enabled = True
        self._portal_enabled = True
        javier_server.actualizar_config_tunel(True)
        javier_server.actualizar_config_portal(True)
        cfg = javier_server.obtener_config_portal()
        self.portal.configure(cfg["llave"], True)
        threading.Thread(target=self._restart_tunnel, daemon=True).start()

    def set_portal_enabled(self, activar: bool):
        self.set_global_access(activar, notify=False)

    def regen_portal_key(self):
        nueva = javier_server.regenerar_llave_portal()
        self.portal.rotate_key(nueva)
        self._portal_enabled = bool(javier_server.obtener_config_portal()["activo"])
        self.portal.configure(nueva, self._portal_enabled)
        st = self.tunnel.get_state()
        if self._portal_enabled and st.get("status") == "online":
            self.portal.set_url(st.get("public_url"))

    def _portal_link(self) -> str:
        return build_portal_link(javier_server.obtener_config_portal()["llave"])

    def _portal_qr(self, link: str):
        cached_link, cached_qr = self._qr_cache
        if cached_link != link:
            cached_qr = make_qr_data_uri(link)
            self._qr_cache = (link, cached_qr)
        return cached_qr

    def build_state_snapshot(self) -> dict:
        ip_lan = obtener_ip_local()
        tun_cfg = javier_server.obtener_config_tunel()
        modo_tunel = (
            "Túnel Fijo por Token"
            if tun_cfg.get("token")
            else "Cloudflare Quick Tunnel (automático)"
        )
        with self._lock:
            telemetry = dict(self._latest_telemetry)
            upd = dict(self._update_ui)

        portal_link = self._portal_link()
        portal = {
            "enabled": bool(self._portal_enabled),
            "link": portal_link,
            "qr": self._portal_qr(portal_link),
            "state": self.portal.get_state(),
        }

        has_asst = javier_server.asistente_disponible()
        hw_profile = None
        if has_asst:
            try:
                from plugins.local_hardware import get_pc_hardware_profile

                hw_profile = get_pc_hardware_profile()
            except Exception:
                hw_profile = None

        return {
            "version": APP_VERSION,
            "edition": self._edition_label(),
            "port": self.puerto,
            "alt_port": self._puerto_alternativo,
            "local_url": f"http://127.0.0.1:{self.puerto}",
            "lan_url": f"http://{ip_lan}:{self.puerto}",
            "configured": javier_server.sistema_configurado(),
            "setup_pin": javier_server.obtener_pin_setup(),
            "theme": javier_server.obtener_tema_ui(),
            "startup_enabled": inicio_windows_activo(),
            "global_enabled": bool(self._tunnel_enabled),
            "tunnel_enabled": bool(self._tunnel_enabled),
            "tunnel_mode": modo_tunel,
            "tunnel": self.tunnel.get_state(),
            "portal": portal,
            "config_dir": os.path.dirname(os.path.abspath(get_config_file())),
            "telemetry": telemetry,
            "update": upd,
            "variant": get_edition_variant(),
            "has_assistant": has_asst,
            "hardware": hw_profile,
            "assistant": (
                javier_server.assistant_manager.get_public_status(
                    javier_server.obtener_config_asistente(),
                    include_local_paths=True,
                )
                if has_asst
                else None
            ),
        }

    def show_window(self):
        if not self._window:
            return
        self._window_visible = True
        try:
            self._window.show()
            self._window.restore()
            _aplicar_estilo_ventana_win11(self._window_title)
        except Exception:
            pass

    def hide_window(self):
        self._window_visible = False
        if self._window:
            try:
                self._window.hide()
            except Exception:
                pass

    def minimize_window(self):
        if self._window:
            try:
                self._window.minimize()
            except Exception:
                pass

    def check_updates_sync(self) -> dict:
        res = updater.check_for_updates(APP_VERSION, self.mode, variant=get_edition_variant())
        if res.get("update_available"):
            self._set_update_available(res, show_ui=True)
            return {"update_available": True}
        reason = res.get("reason")
        if reason == "network_error":
            return {"update_available": False, "message": f"No se pudo conectar con GitHub:\n{res.get('error', '')}"}
        if reason == "asset_missing":
            return {
                "update_available": False,
                "message": f"Existe la versión v{res.get('latest_version')}, pero aún no tiene el ejecutable de esta edición publicado.",
            }
        return {"update_available": False, "message": f"Ya estás usando la versión más reciente (v{APP_VERSION})."}

    def _start_update_check_bg(self, silent: bool):
        if self._update_check_running:
            return
        self._update_check_running = True

        def worker():
            try:
                res = updater.check_for_updates(APP_VERSION, self.mode, variant=get_edition_variant())
                if res.get("update_available"):
                    self._set_update_available(res, show_ui=True)
                elif not silent:
                    self.tray.show_balloon(
                        APP_NAME, f"Ya estás en la versión más reciente (v{APP_VERSION})."
                    )
            finally:
                self._update_check_running = False

        threading.Thread(target=worker, daemon=True, name="UpdateCheckThread").start()

    def _set_update_available(self, info: dict, show_ui: bool = True):
        latest = info.get("latest_version", "")
        notes = info.get("release_notes") or "Mejoras generales y correcciones."
        if len(notes) > 450:
            notes = notes[:447] + "..."
        self.logger.info("Nueva versión disponible en GitHub: v%s", latest)
        with self._lock:
            self._update_info = info
            self._update_ui = {
                "visible": True,
                "current_version": APP_VERSION,
                "latest_version": latest,
                "release_notes": notes,
                "downloading": False,
                "progress": 0,
                "status_text": "",
                "error": "",
            }
        self.tray.show_balloon(
            f"{APP_NAME} — Actualización disponible",
            f"Nueva versión v{latest} lista para descargar e instalar.",
        )
        if show_ui:
            self.show_window()

    def dismiss_update(self):
        with self._lock:
            self._update_ui["visible"] = False

    def start_update_download(self):
        with self._lock:
            info = self._update_info
            if not info or self._update_ui.get("downloading"):
                return
            self._update_ui["downloading"] = True
            self._update_ui["progress"] = 0
            self._update_ui["status_text"] = "Conectando con GitHub Releases..."
            self._update_ui["error"] = ""

        def on_progress(done, total):
            if total > 0:
                pct = min(100.0, done * 100.0 / total)
                mb_d = done / (1024 * 1024)
                mb_t = total / (1024 * 1024)
                with self._lock:
                    self._update_ui["progress"] = pct
                    self._update_ui["status_text"] = f"Descargando... {mb_d:.1f} / {mb_t:.1f} MB ({pct:.0f}%)"

        def worker():
            try:
                path = updater.download_update(info, progress_callback=on_progress)
                with self._lock:
                    self._update_ui["progress"] = 100
                    self._update_ui["status_text"] = "Aplicando actualización y reiniciando..."
                if self.mode == "installed":
                    updater.apply_installed_update(path, self.shutdown)
                else:
                    updater.apply_portable_update(path, self.shutdown)
            except Exception as exc:
                self.logger.exception("Error descargando/aplicando actualización: %s", exc)
                with self._lock:
                    self._update_ui["downloading"] = False
                    self._update_ui["error"] = str(exc)

        threading.Thread(target=worker, daemon=True, name="UpdateDownloadThread").start()

    def _control_loop(self):
        start_time = time.monotonic()
        initial_upd_done = False
        last_periodic_upd = start_time
        last_telemetry = 0.0

        while not self._shutting_down:
            if os.path.exists(self.quit_signal):
                try:
                    os.remove(self.quit_signal)
                except OSError:
                    pass
                self.shutdown()
                return

            if os.path.exists(self.show_signal):
                try:
                    os.remove(self.show_signal)
                except OSError:
                    pass
                self.show_window()

            if self._tunnel_enabled and javier_server.sistema_configurado():
                tun_st = self.tunnel.get_state()["status"]
                tun_thread = self.tunnel._thread
                if tun_st in ("stopped", "error") and (not tun_thread or not tun_thread.is_alive()):
                    self._start_tunnel()

            while True:
                try:
                    action, _ = self.ui_queue.get_nowait()
                except queue.Empty:
                    break

                if action == "show_status":
                    self.show_window()
                elif action == "open_web":
                    webbrowser.open(f"http://127.0.0.1:{self.puerto}")
                elif action == "copy_global":
                    st = self.tunnel.get_state()
                    url = st.get("public_url")
                    if url and str(url).startswith("http"):
                        copiar_portapapeles(url)
                        self.tray.show_balloon(APP_NAME, f"Link global copiado:\n{url}")
                    else:
                        self.tray.show_balloon(APP_NAME, f"Acceso global: {st.get('detail', 'No disponible')}")
                elif action == "copy_permanent":
                    if javier_server.sistema_configurado():
                        link = self._portal_link()
                        copiar_portapapeles(link)
                        self.tray.show_balloon(APP_NAME, f"Link permanente copiado:\n{link}")
                    else:
                        self.tray.show_balloon(
                            APP_NAME,
                            "Configura tu contraseña inicial para usar el link permanente.",
                        )
                elif action == "toggle_tunnel":
                    self.toggle_tunnel(not self._tunnel_enabled, notify=True)
                elif action == "manual_update_check":
                    self._start_update_check_bg(silent=False)
                elif action == "toggle_startup":
                    nuevo = not inicio_windows_activo()
                    activar_inicio_windows(nuevo)
                    estado = "activado" if nuevo else "desactivado"
                    self.tray.show_balloon(APP_NAME, f"Inicio automático con Windows {estado}.")
                elif action == "open_logs":
                    log_file = get_log_file()
                    if os.path.exists(log_file):
                        os.startfile(log_file)
                elif action == "exit":
                    self.shutdown()
                    return

            now = time.monotonic()
            if self._window_visible and (now - last_telemetry) >= 2.0:
                last_telemetry = now
                ok, datos = obtener_estado_sistema()
                if ok:
                    with self._lock:
                        self._latest_telemetry = datos

            if not initial_upd_done and (now - start_time) >= 8.0:
                initial_upd_done = True
                self._start_update_check_bg(silent=True)
            elif (now - last_periodic_upd) >= 6 * 3600:
                last_periodic_upd = now
                self._start_update_check_bg(silent=True)

            time.sleep(0.3)

    def shutdown(self):
        if self._shutting_down:
            return
        self._shutting_down = True
        self.logger.info("Deteniendo %s...", APP_NAME)
        try:
            if javier_server.assistant_manager is not None:
                javier_server.assistant_manager.shutdown()
        except Exception:
            pass
        try:
            self.portal.stop()  # avisa (cifrado) que la PC quedó offline
        except Exception:
            pass
        try:
            self.tunnel.stop()
        except Exception:
            pass
        try:
            self.tray.stop()
        except Exception:
            pass
        try:
            self.server.shutdown()
        except Exception:
            pass
        try:
            if self._window:
                self._window.destroy()
        except Exception:
            pass
        liberar_mutex_unico()

    def run(self):
        start_hidden = self.background and javier_server.sistema_configurado() and not self.updated
        self._window_visible = not start_hidden

        bg_hex = "#eaf0f7" if self._theme == "light" else "#090d14"
        desktop_url = f"http://127.0.0.1:{self.puerto}/desktop?k={javier_server.DESKTOP_UI_TOKEN}"

        self._window = webview.create_window(
            title=self._window_title,
            url=desktop_url,
            js_api=self.js_api,
            width=540,
            height=680,
            min_size=(480, 580),
            resizable=True,
            frameless=True,
            easy_drag=False,
            hidden=start_hidden,
            background_color=bg_hex,
        )

        def on_closing():
            if self._shutting_down:
                return True
            self.hide_window()
            return False

        def on_loaded():
            if not start_hidden:
                _aplicar_estilo_ventana_win11(self._window_title)
            if self.updated:
                self.tray.show_balloon(
                    APP_NAME,
                    f"Actualizado correctamente a v{APP_VERSION}. Servidor activo en puerto {self.puerto}.",
                )
            elif not self.background and javier_server.sistema_configurado():
                ip_lan = obtener_ip_local()
                self.tray.show_balloon(
                    APP_NAME,
                    f"Activo en segundo plano. Red local: http://{ip_lan}:{self.puerto}",
                )

        self._window.events.closing += on_closing
        self._window.events.loaded += on_loaded

        threading.Thread(
            target=self._control_loop, daemon=True, name="ControlLoopThread"
        ).start()

        cache_dir = os.path.join(get_data_dir(), "webview_cache")
        os.makedirs(cache_dir, exist_ok=True)
        webview.start(
            gui="edgechromium",
            private_mode=False,
            storage_path=cache_dir,
        )


def main():
    args = {a.lower() for a in sys.argv[1:]}
    background = "--background" in args
    updated = "--updated" in args
    logger = configurar_logging()

    if not adquirir_mutex_unico():
        if not background:
            try:
                log_dir = get_log_dir()
                os.makedirs(log_dir, exist_ok=True)
                with open(os.path.join(log_dir, "show_ui.signal"), "w", encoding="utf-8") as f:
                    f.write("show\n")
            except OSError:
                pass
        return 0

    for sig in ("quit.signal", "show_ui.signal"):
        ruta_sig = os.path.join(get_log_dir(), sig)
        if os.path.exists(ruta_sig):
            try:
                os.remove(ruta_sig)
            except OSError:
                pass

    app = JavierDesktopApp(logger=logger, background=background, updated=updated)
    app.run()
    return 0


if __name__ == "__main__":
    os._exit(main())
