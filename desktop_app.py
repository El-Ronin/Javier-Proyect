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
import tkinter as tk
from tkinter import messagebox
import webbrowser

import customtkinter as ctk
import win32api
import win32com.client
import win32con
import win32gui
import winerror
from werkzeug.serving import ThreadedWSGIServer

import main as javier_server
from plugins.telemetry import obtener_estado_sistema
from plugins.tunnel import CloudflareTunnelManager
from runtime_paths import (
    get_data_dir,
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
    if activar:
        os.makedirs(STARTUP_DIR, exist_ok=True)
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
        return True
    else:
        if os.path.exists(STARTUP_SHORTCUT):
            os.remove(STARTUP_SHORTCUT)
        return False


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
            menu, win32con.MF_STRING, CMD_COPY_GLOBAL, "Copiar Link Global (HTTPS)"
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


class JavierDesktopApp:
    # Paleta dual (Light Tech, Dark Tech) coherente con styles.css
    BG = ("#eaf0f7", "#090d14")
    CARD = ("#ffffff", "#141a24")
    CARD_SUBTLE = ("#f3f7fc", "#1c2432")
    CARD_WARN = ("#fff8e6", "#1f1d14")
    BORDER = ("#d4dfec", "#263143")
    TEXT = ("#0f172a", "#e6edf3")
    MUTED = ("#475569", "#8b949e")
    ACCENT = ("#0969da", "#58a6ff")
    ACCENT_HOVER = ("#0550ae", "#79c0ff")
    ACCENT_TEXT = ("#ffffff", "#090d14")
    BTN_SEC = ("#e8eff8", "#212a38")
    BTN_SEC_HOVER = ("#d7e4f5", "#2d394c")
    GREEN = ("#1a7f37", "#3fb950")
    WARN = ("#bf8700", "#d29922")
    RED = ("#cf222e", "#f85149")
    RED_BG = ("#fde8e8", "#35171b")
    RED_HOVER = ("#f9d0d0", "#4a1f25")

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
        self._update_check_running = False
        self._update_dialog = None
        self._status_win = None
        self._telemetry_fetching = False
        self._latest_telemetry = None

        self._theme = javier_server.obtener_tema_ui()
        ctk.set_appearance_mode(self._theme)
        ctk.set_default_color_theme("blue")

        self.root = ctk.CTk()
        self.root.withdraw()
        self._apply_window_icon(self.root)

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
            if not self.background:
                messagebox.showerror(
                    f"{APP_NAME} — Puerto ocupado",
                    f"No se pudo iniciar el servidor porque el puerto {self.puerto} ya está siendo usado por otro proceso.\n\nCierra la otra instancia e inténtalo nuevamente.",
                )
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
        tunel_cfg = javier_server.obtener_config_tunel()
        self._tunnel_var = tk.BooleanVar(value=tunel_cfg.get("activo", True))

        self.tray = TrayIconThread(
            self.ui_queue,
            self.logger,
            is_tunnel_enabled_fn=lambda: bool(self._tunnel_var.get()),
        )
        self.tray.start()

        self._startup_var = tk.BooleanVar(value=inicio_windows_activo())
        if self._tunnel_var.get() and javier_server.sistema_configurado():
            self._start_tunnel()
        self._setup_initial_ui_and_timers()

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

    def _apply_window_icon(self, win: tk.Misc):
        icon_path = get_icon_path()
        if os.path.exists(icon_path):
            try:
                win.iconbitmap(icon_path)
            except Exception:
                pass

    def _edition_label(self) -> str:
        if self.mode == "installed":
            return "Instalada"
        if self.mode == "portable":
            return "Portable"
        return "Desarrollo"

    def _toggle_theme(self, btn_ref=None):
        self._theme = "light" if self._theme == "dark" else "dark"
        ctk.set_appearance_mode(self._theme)
        try:
            javier_server.actualizar_tema_ui(self._theme)
        except Exception:
            pass
        if btn_ref and btn_ref.winfo_exists():
            btn_ref.configure(text="🌙 Oscuro" if self._theme == "light" else "☀️ Claro")

    def _show_info_popup(self, title: str, message: str, parent=None):
        dlg = ctk.CTkToplevel(parent or self.root)
        dlg.title(title)
        dlg.configure(fg_color=self.BG)
        dlg.resizable(False, False)
        dlg.attributes("-topmost", True)
        dlg.after(250, lambda: self._apply_window_icon(dlg))

        frame = ctk.CTkFrame(
            dlg,
            fg_color=self.CARD,
            border_width=1,
            border_color=self.BORDER,
            corner_radius=14,
        )
        frame.pack(fill="both", expand=True, padx=16, pady=16)

        ctk.CTkLabel(
            frame,
            text=title,
            text_color=self.ACCENT,
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            anchor="w",
        ).pack(fill="x", padx=16, pady=(14, 8))

        ctk.CTkLabel(
            frame,
            text=message,
            text_color=self.TEXT,
            font=ctk.CTkFont(family="Segoe UI", size=12),
            justify="left",
            wraplength=370,
            anchor="w",
        ).pack(fill="x", padx=16, pady=(0, 16))

        ctk.CTkButton(
            frame,
            text="Entendido",
            command=dlg.destroy,
            fg_color=self.ACCENT,
            hover_color=self.ACCENT_HOVER,
            text_color=self.ACCENT_TEXT,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            corner_radius=9,
            height=34,
        ).pack(fill="x", padx=16, pady=(0, 14))

        dlg.update_idletasks()
        w, h = dlg.winfo_reqwidth(), dlg.winfo_reqheight()
        x = (dlg.winfo_screenwidth() - w) // 2
        y = (dlg.winfo_screenheight() - h) // 2
        dlg.geometry(f"{w}x{h}+{x}+{y}")

    def _make_help_btn(self, parent, title: str, message: str):
        return ctk.CTkButton(
            parent,
            text="?",
            width=24,
            height=24,
            corner_radius=12,
            fg_color=self.BTN_SEC,
            hover_color=self.BTN_SEC_HOVER,
            text_color=self.ACCENT,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            command=lambda: self._show_info_popup(title, message, parent=parent.winfo_toplevel()),
        )

    def _setup_initial_ui_and_timers(self):
        ip_lan = obtener_ip_local()
        if self.updated:
            self.tray.show_balloon(
                APP_NAME,
                f"Actualizado correctamente a v{APP_VERSION}. Servidor activo en puerto {self.puerto}.",
            )
            self.root.after(300, self.show_status_window)
        elif not javier_server.sistema_configurado():
            self.root.after(200, self.show_status_window)
        elif not self.background:
            self.tray.show_balloon(
                APP_NAME,
                f"Activo en segundo plano. Conecta tu móvil a http://{ip_lan}:{self.puerto}",
            )

        self.root.after(250, self._poll_queue_and_signals)
        self.root.after(8000, lambda: self._start_update_check(silent=True))
        self._schedule_periodic_update_check()

    def _schedule_periodic_update_check(self):
        if not self._shutting_down:
            self.root.after(
                6 * 60 * 60 * 1000,
                lambda: (
                    self._start_update_check(silent=True),
                    self._schedule_periodic_update_check(),
                ),
            )

    def _poll_queue_and_signals(self):
        if self._shutting_down:
            return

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
            self.show_status_window()

        if self._tunnel_var.get() and javier_server.sistema_configurado():
            if self.tunnel.get_state()["status"] == "stopped":
                self._start_tunnel()

        while True:
            try:
                action, payload = self.ui_queue.get_nowait()
            except queue.Empty:
                break

            if action == "show_status":
                self.show_status_window()
            elif action == "open_web":
                webbrowser.open(f"http://127.0.0.1:{self.puerto}")
            elif action == "copy_global":
                st = self.tunnel.get_state()
                url = st.get("public_url")
                if url and url.startswith("http"):
                    self.root.clipboard_clear()
                    self.root.clipboard_append(url)
                    self.tray.show_balloon(APP_NAME, f"Link global copiado:\n{url}")
                else:
                    self.tray.show_balloon(APP_NAME, f"Acceso global: {st.get('detail', 'No disponible')}")
            elif action == "toggle_tunnel":
                self._toggle_tunnel(not self._tunnel_var.get(), notify=True)
            elif action == "manual_update_check":
                self._start_update_check(silent=False)
            elif action == "toggle_startup":
                nuevo = not inicio_windows_activo()
                activar_inicio_windows(nuevo)
                self._startup_var.set(nuevo)
                estado = "activado" if nuevo else "desactivado"
                self.tray.show_balloon(APP_NAME, f"Inicio automático con Windows {estado}.")
            elif action == "open_logs":
                log_file = get_log_file()
                if os.path.exists(log_file):
                    os.startfile(log_file)
                else:
                    messagebox.showinfo(APP_NAME, "Aún no hay registros en logs.")
            elif action == "update_check_done":
                self._handle_update_check_result(payload)
            elif action == "exit":
                self.shutdown()
                return

        self.root.after(300, self._poll_queue_and_signals)

    def _toggle_tunnel(self, activar: bool, notify: bool = False):
        self._tunnel_var.set(bool(activar))
        javier_server.actualizar_config_tunel(bool(activar))
        if activar:
            if javier_server.sistema_configurado():
                self._start_tunnel()
                if notify:
                    self.tray.show_balloon(APP_NAME, "Acceso global Cloudflare activado.")
            else:
                if notify:
                    self.tray.show_balloon(
                        APP_NAME,
                        "Configura tu contraseña inicial para activar el link global.",
                    )
        else:
            self.tunnel.stop()
            if notify:
                self.tray.show_balloon(APP_NAME, "Acceso global Cloudflare desactivado.")

    def _start_update_check(self, silent: bool):
        if self._update_check_running:
            if not silent:
                self.tray.show_balloon(APP_NAME, "Ya hay una comprobación de actualizaciones en curso.")
            return
        self._update_check_running = True

        def worker():
            res = updater.check_for_updates(APP_VERSION, self.mode)
            res["silent"] = silent
            self.ui_queue.put(("update_check_done", res))

        threading.Thread(target=worker, daemon=True, name="UpdateCheckThread").start()

    def _handle_update_check_result(self, info: dict):
        self._update_check_running = False
        silent = info.get("silent", True)

        if info.get("update_available"):
            latest = info.get("latest_version")
            self.logger.info("Nueva versión disponible en GitHub: v%s", latest)
            self.tray.show_balloon(
                f"{APP_NAME} — Actualización disponible",
                f"Nueva versión v{latest} lista para descargar e instalar.",
            )
            self._show_update_dialog(info)
            return

        if silent:
            return

        reason = info.get("reason")
        if reason == "network_error":
            self._show_info_popup(
                f"{APP_NAME} — Error de conexión",
                f"No se pudo conectar con GitHub para comprobar actualizaciones.\n\nDetalle: {info.get('error', '')}",
            )
        elif reason == "asset_missing":
            if messagebox.askyesno(
                f"{APP_NAME} — Nueva versión v{info.get('latest_version')}",
                f"Hay una versión más nueva (v{info.get('latest_version')}), pero aún no tiene el ejecutable '{self._edition_label()}' adjunto.\n\n¿Deseas abrir la página de releases en GitHub?",
            ):
                webbrowser.open(info.get("html_url", ""))
        else:
            self._show_info_popup(
                f"{APP_NAME} — Todo al día",
                f"Ya estás usando la versión más reciente disponible (v{APP_VERSION}).",
            )

    def _show_update_dialog(self, info: dict):
        if self._update_dialog and self._update_dialog.winfo_exists():
            self._update_dialog.lift()
            self._update_dialog.focus_force()
            return

        dlg = ctk.CTkToplevel(self.root)
        self._update_dialog = dlg
        dlg.title(f"{APP_NAME} — Actualización disponible")
        dlg.configure(fg_color=self.BG)
        dlg.resizable(False, False)
        dlg.attributes("-topmost", True)
        dlg.after(250, lambda: self._apply_window_icon(dlg))

        latest = info.get("latest_version", "")
        notes = info.get("release_notes") or "Mejoras generales y correcciones."
        if len(notes) > 420:
            notes = notes[:417] + "..."

        outer = ctk.CTkFrame(dlg, fg_color="transparent")
        outer.pack(fill="both", expand=True, padx=18, pady=16)

        ctk.CTkLabel(
            outer,
            text=f"Nueva versión disponible: v{latest}",
            text_color=self.ACCENT,
            font=ctk.CTkFont(family="Segoe UI", size=16, weight="bold"),
            anchor="w",
        ).pack(fill="x")

        ctk.CTkLabel(
            outer,
            text=f"Versión actual: v{APP_VERSION}  •  Edición {self._edition_label()}",
            text_color=self.MUTED,
            font=ctk.CTkFont(family="Segoe UI", size=11),
            anchor="w",
        ).pack(fill="x", pady=(2, 12))

        card = ctk.CTkFrame(
            outer,
            fg_color=self.CARD,
            border_width=1,
            border_color=self.BORDER,
            corner_radius=12,
        )
        card.pack(fill="x", pady=(0, 12))

        ctk.CTkLabel(
            card,
            text="Novedades",
            text_color=self.TEXT,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            anchor="w",
        ).pack(fill="x", padx=14, pady=(10, 4))

        ctk.CTkLabel(
            card,
            text=notes,
            text_color=self.MUTED,
            font=ctk.CTkFont(family="Segoe UI", size=11),
            justify="left",
            wraplength=370,
            anchor="w",
        ).pack(fill="x", padx=14, pady=(0, 12))

        ctk.CTkLabel(
            outer,
            text="¿Deseas descargar e instalar la actualización ahora?\nTu contraseña y preferencias se conservarán intactas.",
            text_color=self.TEXT,
            font=ctk.CTkFont(family="Segoe UI", size=12),
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(0, 10))

        progress_bar = ctk.CTkProgressBar(outer, height=10, corner_radius=6)
        progress_bar.set(0)
        status_var = tk.StringVar(value="")
        status_lbl = ctk.CTkLabel(
            outer,
            textvariable=status_var,
            text_color=self.MUTED,
            font=ctk.CTkFont(family="Segoe UI", size=11),
            anchor="w",
        )

        btn_row = ctk.CTkFrame(outer, fg_color="transparent")
        btn_row.pack(fill="x", pady=(6, 0))

        btn_later = ctk.CTkButton(
            btn_row,
            text="Más tarde",
            command=dlg.destroy,
            fg_color=self.BTN_SEC,
            hover_color=self.BTN_SEC_HOVER,
            text_color=self.TEXT,
            corner_radius=9,
            height=34,
            width=110,
        )
        btn_later.pack(side="right")

        def start_download():
            btn_now.configure(state="disabled")
            btn_later.configure(state="disabled")
            progress_bar.pack(fill="x", pady=(2, 4))
            status_lbl.pack(fill="x", pady=(0, 6))
            status_var.set("Conectando con GitHub Releases...")

            def on_progress(done, total):
                if total > 0:
                    frac = min(1.0, done / total)
                    mb_done = done / (1024 * 1024)
                    mb_tot = total / (1024 * 1024)
                    dlg.after(
                        0,
                        lambda: (
                            progress_bar.set(frac),
                            status_var.set(f"Descargando... {mb_done:.1f} / {mb_tot:.1f} MB ({frac * 100:.0f}%)"),
                        ),
                    )

            def download_worker():
                try:
                    downloaded_path = updater.download_update(info, progress_callback=on_progress)
                    dlg.after(0, lambda: status_var.set("Aplicando actualización y reiniciando..."))
                    if self.mode == "installed":
                        updater.apply_installed_update(
                            downloaded_path, lambda: self.root.after(150, self.shutdown)
                        )
                    else:
                        updater.apply_portable_update(
                            downloaded_path, lambda: self.root.after(150, self.shutdown)
                        )
                except Exception as exc:
                    self.logger.exception("Error descargando/aplicando actualización: %s", exc)
                    dlg.after(
                        0,
                        lambda: (
                            btn_now.configure(state="normal"),
                            btn_later.configure(state="normal"),
                            status_var.set(""),
                            progress_bar.pack_forget(),
                            messagebox.showerror(
                                f"{APP_NAME} — Error de actualización",
                                f"No se pudo completar la actualización:\n{exc}",
                                parent=dlg,
                            ),
                        ),
                    )

            threading.Thread(
                target=download_worker, daemon=True, name="UpdateDownloadThread"
            ).start()

        btn_now = ctk.CTkButton(
            btn_row,
            text="Actualizar ahora",
            command=start_download,
            fg_color=self.ACCENT,
            hover_color=self.ACCENT_HOVER,
            text_color=self.ACCENT_TEXT,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            corner_radius=9,
            height=34,
            width=150,
        )
        btn_now.pack(side="right", padx=(0, 8))

        dlg.update_idletasks()
        w, h = dlg.winfo_reqwidth(), dlg.winfo_reqheight()
        x = (dlg.winfo_screenwidth() - w) // 2
        y = (dlg.winfo_screenheight() - h) // 2
        dlg.geometry(f"{w}x{h}+{x}+{y}")

    def show_status_window(self):
        if self._status_win and self._status_win.winfo_exists():
            self._status_win.deiconify()
            self._status_win.lift()
            self._status_win.focus_force()
            return

        # Sincronizar tema por si se cambió desde el panel web
        tema_actual = javier_server.obtener_tema_ui()
        if tema_actual != self._theme:
            self._theme = tema_actual
            ctk.set_appearance_mode(self._theme)

        win = ctk.CTkToplevel(self.root)
        self._status_win = win
        win.title(f"{APP_NAME} v{APP_VERSION}")
        win.configure(fg_color=self.BG)
        win.resizable(False, False)
        win.after(250, lambda: self._apply_window_icon(win))

        container = ctk.CTkFrame(win, fg_color="transparent")
        container.pack(fill="both", expand=True, padx=18, pady=16)

        # ---- Cabecera moderna ----
        header = ctk.CTkFrame(container, fg_color="transparent")
        header.pack(fill="x", pady=(0, 10))

        brand_left = ctk.CTkFrame(header, fg_color="transparent")
        brand_left.pack(side="left")

        ctk.CTkLabel(
            brand_left,
            text=APP_NAME,
            text_color=self.ACCENT,
            font=ctk.CTkFont(family="Segoe UI", size=20, weight="bold"),
        ).pack(side="left")

        ctk.CTkLabel(
            brand_left,
            text=f"v{APP_VERSION} • {self._edition_label()}",
            text_color=self.MUTED,
            fg_color=self.CARD,
            corner_radius=999,
            font=ctk.CTkFont(family="Consolas", size=11, weight="bold"),
            padx=10,
            pady=3,
        ).pack(side="left", padx=(10, 0))

        header_right = ctk.CTkFrame(header, fg_color="transparent")
        header_right.pack(side="right")

        btn_theme = ctk.CTkButton(
            header_right,
            text="🌙 Oscuro" if self._theme == "light" else "☀️ Claro",
            width=82,
            height=28,
            corner_radius=8,
            fg_color=self.CARD,
            hover_color=self.BTN_SEC_HOVER,
            text_color=self.TEXT,
            border_width=1,
            border_color=self.BORDER,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
        )
        btn_theme.configure(command=lambda: self._toggle_theme(btn_theme))
        btn_theme.pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            header_right,
            text="? Ayuda",
            width=68,
            height=28,
            corner_radius=8,
            fg_color=self.CARD,
            hover_color=self.BTN_SEC_HOVER,
            text_color=self.ACCENT,
            border_width=1,
            border_color=self.BORDER,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            command=lambda: self._show_info_popup(
                "¿Cómo funciona J.A.V.I.E.R.?",
                "1. J.A.V.I.E.R. corre silenciosamente junto al reloj de Windows para que puedas monitorear y controlar tu PC desde tu celular.\n\n"
                "2. Usa el botón 'Abrir Panel Web' o copia tu 'Link Global' para entrar desde cualquier navegador (incluso usando datos móviles fuera de casa).\n\n"
                "3. Puedes cerrar esta ventana con la X: la app seguirá funcionando en segundo plano en la bandeja del sistema.",
                parent=win,
            ),
        ).pack(side="left")

        # ---- Pestañas: General y Avanzado ----
        tabs = ctk.CTkTabview(
            container,
            width=470,
            height=470,
            corner_radius=14,
            fg_color="transparent",
            segmented_button_fg_color=self.CARD,
            segmented_button_selected_color=self.ACCENT,
            segmented_button_selected_hover_color=self.ACCENT_HOVER,
            segmented_button_unselected_color=self.CARD,
            segmented_button_unselected_hover_color=self.BTN_SEC_HOVER,
            text_color=self.ACCENT_TEXT,
            text_color_disabled=self.MUTED,
        )
        tabs.pack(fill="both", expand=True)
        tab_general = tabs.add("General")
        tab_avanzado = tabs.add("Avanzado")

        ip_lan = obtener_ip_local()
        local_url = f"http://127.0.0.1:{self.puerto}"
        lan_url = f"http://{ip_lan}:{self.puerto}"

        # ==================== PESTAÑA GENERAL ====================

        # 1. Tarjeta de Estado + Telemetría en Vivo
        status_card = ctk.CTkFrame(
            tab_general,
            fg_color=self.CARD,
            border_width=1,
            border_color=self.BORDER,
            corner_radius=12,
        )
        status_card.pack(fill="x", pady=(6, 10))

        st_top = ctk.CTkFrame(status_card, fg_color="transparent")
        st_top.pack(fill="x", padx=14, pady=(12, 8))

        estado_txt = (
            f"●  ONLINE  •  Puerto {self.puerto} (alt.)"
            if self._puerto_alternativo
            else f"●  ONLINE  •  Puerto {self.puerto}"
        )
        ctk.CTkLabel(
            st_top,
            text=estado_txt,
            text_color=self.GREEN,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
        ).pack(side="left")

        # Mini telemetría en vivo (CPU / RAM / GPU)
        metrics_row = ctk.CTkFrame(status_card, fg_color=self.CARD_SUBTLE, corner_radius=9)
        metrics_row.pack(fill="x", padx=14, pady=(0, 10))
        metrics_row.grid_columnconfigure((0, 1, 2), weight=1)

        def _make_mini_metric(col, title, bar_color):
            box = ctk.CTkFrame(metrics_row, fg_color="transparent")
            box.grid(row=0, column=col, sticky="ew", padx=10, pady=8)
            hdr = ctk.CTkFrame(box, fg_color="transparent")
            hdr.pack(fill="x")
            ctk.CTkLabel(
                hdr,
                text=title,
                text_color=self.MUTED,
                font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            ).pack(side="left")
            val_lbl = ctk.CTkLabel(
                hdr,
                text="--%",
                text_color=self.TEXT,
                font=ctk.CTkFont(family="Consolas", size=11, weight="bold"),
            )
            val_lbl.pack(side="right")
            bar = ctk.CTkProgressBar(box, height=6, corner_radius=3, progress_color=bar_color)
            bar.set(0)
            bar.pack(fill="x", pady=(4, 0))
            return val_lbl, bar

        cpu_lbl, cpu_bar = _make_mini_metric(0, "CPU", self.ACCENT)
        ram_lbl, ram_bar = _make_mini_metric(1, "RAM", self.GREEN)
        gpu_lbl, gpu_bar = _make_mini_metric(2, "GPU", self.WARN)

        quick_btns = ctk.CTkFrame(status_card, fg_color="transparent")
        quick_btns.pack(fill="x", padx=14, pady=(0, 12))

        ctk.CTkButton(
            quick_btns,
            text="Abrir Panel Web",
            command=lambda: webbrowser.open(local_url),
            fg_color=self.ACCENT,
            hover_color=self.ACCENT_HOVER,
            text_color=self.ACCENT_TEXT,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            corner_radius=9,
            height=34,
        ).pack(side="left")

        copied_lan_lbl = ctk.CTkLabel(
            quick_btns,
            text="",
            text_color=self.GREEN,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
        )

        def copy_lan():
            win.clipboard_clear()
            win.clipboard_append(lan_url)
            copied_lan_lbl.configure(text="¡Copiada!")
            win.after(1800, lambda: copied_lan_lbl.configure(text="") if win.winfo_exists() else None)

        ctk.CTkButton(
            quick_btns,
            text="Copiar URL Red Local",
            command=copy_lan,
            fg_color=self.BTN_SEC,
            hover_color=self.BTN_SEC_HOVER,
            text_color=self.TEXT,
            font=ctk.CTkFont(family="Segoe UI", size=12),
            corner_radius=9,
            height=34,
        ).pack(side="left", padx=(8, 8))
        copied_lan_lbl.pack(side="left")

        # 2. Tarjeta dinámica de PIN Inicial (oculta una vez configurado)
        pin_card = ctk.CTkFrame(
            tab_general,
            fg_color=self.CARD_WARN,
            border_width=1,
            border_color=self.WARN,
            corner_radius=12,
        )
        ctk.CTkLabel(
            pin_card,
            text="CONFIGURACIÓN INICIAL PENDIENTE",
            text_color=self.WARN,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            anchor="w",
        ).pack(fill="x", padx=14, pady=(10, 2))

        pin_val_lbl = ctk.CTkLabel(
            pin_card,
            text="",
            text_color=self.TEXT,
            font=ctk.CTkFont(family="Consolas", size=22, weight="bold"),
            anchor="w",
        )
        pin_val_lbl.pack(fill="x", padx=14, pady=(0, 6))

        ctk.CTkButton(
            pin_card,
            text="Configurar Contraseña Ahora",
            command=lambda: webbrowser.open(f"{local_url}/setup"),
            fg_color=self.WARN,
            hover_color="#e3a82b",
            text_color="#090d14",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            corner_radius=9,
            height=32,
        ).pack(anchor="w", padx=14, pady=(0, 12))

        # 3. Tarjeta de Acceso Global (Cloudflare HTTPS)
        global_card = ctk.CTkFrame(
            tab_general,
            fg_color=self.CARD,
            border_width=1,
            border_color=self.BORDER,
            corner_radius=12,
        )
        global_card.pack(fill="x", pady=(0, 10))

        g_hdr = ctk.CTkFrame(global_card, fg_color="transparent")
        g_hdr.pack(fill="x", padx=14, pady=(12, 6))

        global_status_lbl = ctk.CTkLabel(
            g_hdr,
            text="●  ACCESO GLOBAL (FUERA DE CASA)",
            text_color=self.MUTED,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
        )
        global_status_lbl.pack(side="left")

        self._make_help_btn(
            g_hdr,
            "Acceso Global (Cloudflare HTTPS)",
            "Crea un túnel cifrado HTTPS automático para que puedas controlar tu PC desde datos móviles o cualquier Wi-Fi sin abrir puertos en el router.\n\n"
            "• Por seguridad, solo se activa cuando ya configuraste tu contraseña personal.\n"
            "• Si pulsas 'Nuevo Link', el enlace anterior deja de funcionar de inmediato.",
        ).pack(side="right")

        global_url_var = tk.StringVar(value="Iniciando...")
        global_url_entry = ctk.CTkEntry(
            global_card,
            textvariable=global_url_var,
            state="readonly",
            fg_color=self.CARD_SUBTLE,
            border_color=self.BORDER,
            text_color=self.ACCENT,
            font=ctk.CTkFont(family="Consolas", size=11),
            height=34,
            corner_radius=8,
        )
        global_url_entry.pack(fill="x", padx=14, pady=(0, 10))

        g_btns = ctk.CTkFrame(global_card, fg_color="transparent")
        g_btns.pack(fill="x", padx=14, pady=(0, 12))

        global_copied_lbl = ctk.CTkLabel(
            g_btns,
            text="",
            text_color=self.GREEN,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
        )

        def copy_global_url():
            url = self.tunnel.get_state().get("public_url")
            if url and url.startswith("http"):
                win.clipboard_clear()
                win.clipboard_append(url)
                global_copied_lbl.configure(text="¡Copiado!")
                win.after(1800, lambda: global_copied_lbl.configure(text="") if win.winfo_exists() else None)

        def open_global_url():
            url = self.tunnel.get_state().get("public_url")
            if url and url.startswith("http"):
                webbrowser.open(url)

        def regen_global_url():
            if not javier_server.sistema_configurado():
                return
            self._tunnel_var.set(True)
            javier_server.actualizar_config_tunel(True)
            threading.Thread(target=self._restart_tunnel, daemon=True).start()

        btn_copy_global = ctk.CTkButton(
            g_btns,
            text="Copiar Link",
            command=copy_global_url,
            fg_color=self.ACCENT,
            hover_color=self.ACCENT_HOVER,
            text_color=self.ACCENT_TEXT,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            corner_radius=9,
            height=32,
            width=110,
        )
        btn_copy_global.pack(side="left")

        btn_open_global = ctk.CTkButton(
            g_btns,
            text="Abrir",
            command=open_global_url,
            fg_color=self.BTN_SEC,
            hover_color=self.BTN_SEC_HOVER,
            text_color=self.TEXT,
            corner_radius=9,
            height=32,
            width=72,
        )
        btn_open_global.pack(side="left", padx=(6, 0))

        btn_regen_global = ctk.CTkButton(
            g_btns,
            text="Nuevo Link",
            command=regen_global_url,
            fg_color=self.BTN_SEC,
            hover_color=self.BTN_SEC_HOVER,
            text_color=self.TEXT,
            corner_radius=9,
            height=32,
            width=96,
        )
        btn_regen_global.pack(side="left", padx=(6, 8))
        global_copied_lbl.pack(side="left")

        # 4. Tarjeta de Interruptores (Switches)
        opts_card = ctk.CTkFrame(
            tab_general,
            fg_color=self.CARD,
            border_width=1,
            border_color=self.BORDER,
            corner_radius=12,
        )
        opts_card.pack(fill="x")

        self._startup_var.set(inicio_windows_activo())

        sw1_row = ctk.CTkFrame(opts_card, fg_color="transparent")
        sw1_row.pack(fill="x", padx=14, pady=(12, 6))

        ctk.CTkSwitch(
            sw1_row,
            text="Iniciar automáticamente al encender Windows",
            variable=self._startup_var,
            command=lambda: activar_inicio_windows(self._startup_var.get()),
            text_color=self.TEXT,
            progress_color=self.ACCENT,
            font=ctk.CTkFont(family="Segoe UI", size=12),
        ).pack(side="left")

        self._make_help_btn(
            sw1_row,
            "Inicio automático con Windows",
            "Registra J.A.V.I.E.R. en el inicio de tu sesión de Windows para que arranque silenciosamente en segundo plano cada vez que enciendas tu PC.",
        ).pack(side="right")

        sw2_row = ctk.CTkFrame(opts_card, fg_color="transparent")
        sw2_row.pack(fill="x", padx=14, pady=(4, 12))

        ctk.CTkSwitch(
            sw2_row,
            text="Activar Acceso Global (Cloudflare HTTPS)",
            variable=self._tunnel_var,
            command=lambda: self._toggle_tunnel(self._tunnel_var.get(), notify=False),
            text_color=self.TEXT,
            progress_color=self.ACCENT,
            font=ctk.CTkFont(family="Segoe UI", size=12),
        ).pack(side="left")

        self._make_help_btn(
            sw2_row,
            "Activar / Desactivar Acceso Global",
            "Si lo desactivas, J.A.V.I.E.R. funcionará únicamente dentro del Wi-Fi de tu casa (red local) sin exponer ningún enlace externo.",
        ).pack(side="right")

        # ==================== PESTAÑA AVANZADO ====================

        # A. Red Local y Puerto
        net_card = ctk.CTkFrame(
            tab_avanzado,
            fg_color=self.CARD,
            border_width=1,
            border_color=self.BORDER,
            corner_radius=12,
        )
        net_card.pack(fill="x", pady=(6, 10))

        net_hdr = ctk.CTkFrame(net_card, fg_color="transparent")
        net_hdr.pack(fill="x", padx=14, pady=(12, 6))
        ctk.CTkLabel(
            net_hdr,
            text="RED LOCAL Y SERVIDOR",
            text_color=self.MUTED,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
        ).pack(side="left")
        self._make_help_btn(
            net_hdr,
            "Red Local y Puerto Exclusivo",
            "J.A.V.I.E.R. usa enlace exclusivo de socket en Windows. Si el puerto 5001 ya está ocupado por otro programa, elige automáticamente un puerto libre (5002–5026).",
        ).pack(side="right")

        for lbl_txt in (
            f"Acceso local (esta PC) :  {local_url}",
            f"Acceso red local (Wi-Fi):  {lan_url}",
            f"Estado del puerto      :  {'Alternativo automático' if self._puerto_alternativo else 'Predeterminado'} ({self.puerto})",
        ):
            ctk.CTkLabel(
                net_card,
                text=lbl_txt,
                text_color=self.TEXT,
                font=ctk.CTkFont(family="Consolas", size=11),
                anchor="w",
            ).pack(fill="x", padx=14, pady=2)
        ctk.CTkFrame(net_card, height=8, fg_color="transparent").pack()

        # B. Configuración de Túnel / Dominio Fijo
        tun_card = ctk.CTkFrame(
            tab_avanzado,
            fg_color=self.CARD,
            border_width=1,
            border_color=self.BORDER,
            corner_radius=12,
        )
        tun_card.pack(fill="x", pady=(0, 10))

        tun_hdr = ctk.CTkFrame(tun_card, fg_color="transparent")
        tun_hdr.pack(fill="x", padx=14, pady=(12, 6))
        ctk.CTkLabel(
            tun_hdr,
            text="TÚNEL Y CONFIGURACIÓN",
            text_color=self.MUTED,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
        ).pack(side="left")
        self._make_help_btn(
            tun_hdr,
            "Túnel Rápido vs Dominio Fijo",
            "Por defecto J.A.V.I.E.R. usa Cloudflare Quick Tunnel (sin cuenta ni registro).\n\n"
            "Usuarios avanzados con dominio propio en Cloudflare Zero Trust pueden pegar su 'token' y 'dominio_fijo' en config/settings.json para mantener una URL fija permanente.",
        ).pack(side="right")

        tun_cfg = javier_server.obtener_config_tunel()
        modo_tunel = "Túnel Fijo por Token" if tun_cfg.get("token") else "Cloudflare Quick Tunnel (automático)"
        ctk.CTkLabel(
            tun_card,
            text=f"Modo actual:  {modo_tunel}",
            text_color=self.TEXT,
            font=ctk.CTkFont(family="Segoe UI", size=12),
            anchor="w",
        ).pack(fill="x", padx=14, pady=(0, 10))

        def abrir_carpeta_datos():
            data_dir = get_data_dir()
            os.makedirs(data_dir, exist_ok=True)
            os.startfile(data_dir)

        ctk.CTkButton(
            tun_card,
            text="Abrir carpeta de datos y configuración",
            command=abrir_carpeta_datos,
            fg_color=self.BTN_SEC,
            hover_color=self.BTN_SEC_HOVER,
            text_color=self.TEXT,
            corner_radius=9,
            height=32,
        ).pack(anchor="w", padx=14, pady=(0, 12))

        # C. Diagnóstico
        diag_card = ctk.CTkFrame(
            tab_avanzado,
            fg_color=self.CARD,
            border_width=1,
            border_color=self.BORDER,
            corner_radius=12,
        )
        diag_card.pack(fill="x")

        ctk.CTkLabel(
            diag_card,
            text="DIAGNÓSTICO",
            text_color=self.MUTED,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            anchor="w",
        ).pack(fill="x", padx=14, pady=(12, 8))

        diag_btns = ctk.CTkFrame(diag_card, fg_color="transparent")
        diag_btns.pack(fill="x", padx=14, pady=(0, 12))

        ctk.CTkButton(
            diag_btns,
            text="Ver archivo de logs",
            command=lambda: self.ui_queue.put(("open_logs", None)),
            fg_color=self.BTN_SEC,
            hover_color=self.BTN_SEC_HOVER,
            text_color=self.TEXT,
            corner_radius=9,
            height=32,
        ).pack(side="left")

        ctk.CTkButton(
            diag_btns,
            text="Regenerar Túnel",
            command=regen_global_url,
            fg_color=self.BTN_SEC,
            hover_color=self.BTN_SEC_HOVER,
            text_color=self.TEXT,
            corner_radius=9,
            height=32,
        ).pack(side="left", padx=(8, 0))

        # ---- Pie de página ----
        footer = ctk.CTkFrame(container, fg_color="transparent")
        footer.pack(fill="x", pady=(12, 0))

        ctk.CTkButton(
            footer,
            text="Buscar actualizaciones",
            command=lambda: self._start_update_check(silent=False),
            fg_color=self.CARD,
            hover_color=self.BTN_SEC_HOVER,
            text_color=self.TEXT,
            border_width=1,
            border_color=self.BORDER,
            corner_radius=9,
            height=34,
        ).pack(side="left")

        ctk.CTkButton(
            footer,
            text="Detener y Salir",
            command=self.shutdown,
            fg_color=self.RED_BG,
            hover_color=self.RED_HOVER,
            text_color=self.RED,
            corner_radius=9,
            height=34,
            width=125,
        ).pack(side="right")

        # ---- Refresco periódico mientras la ventana está abierta ----
        def poll_telemetry_async():
            if self._telemetry_fetching:
                return
            self._telemetry_fetching = True

            def _bg():
                try:
                    ok, datos = obtener_estado_sistema()
                    if ok:
                        self._latest_telemetry = datos
                finally:
                    self._telemetry_fetching = False

            threading.Thread(target=_bg, daemon=True).start()

        tick_count = {"n": 0}

        def refresh_live_state():
            if not win.winfo_exists():
                return

            configurado = javier_server.sistema_configurado()
            pin = javier_server.obtener_pin_setup()
            if not configurado and pin:
                pin_val_lbl.configure(text=f"PIN: {pin}")
                if not pin_card.winfo_ismapped():
                    pin_card.pack(fill="x", pady=(0, 10), before=global_card)
            else:
                if pin_card.winfo_ismapped():
                    pin_card.pack_forget()

            st = self.tunnel.get_state()
            if not configurado:
                global_status_lbl.configure(text="⚠  ACCESO GLOBAL EN ESPERA", text_color=self.WARN)
                global_url_var.set("Configura tu contraseña inicial para activar")
                btn_copy_global.configure(state="disabled")
                btn_open_global.configure(state="disabled")
                btn_regen_global.configure(state="disabled")
            elif st["status"] == "online" and st.get("public_url"):
                global_status_lbl.configure(text="●  ACCESO GLOBAL ACTIVO (HTTPS)", text_color=self.GREEN)
                global_url_var.set(st["public_url"])
                btn_copy_global.configure(state="normal")
                btn_open_global.configure(
                    state="normal" if str(st["public_url"]).startswith("http") else "disabled"
                )
                btn_regen_global.configure(state="normal")
            elif st["status"] in ("downloading", "connecting"):
                global_status_lbl.configure(text="⟳  CONECTANDO ACCESO GLOBAL...", text_color=self.WARN)
                global_url_var.set(st.get("detail") or "Conectando...")
                btn_copy_global.configure(state="disabled")
                btn_open_global.configure(state="disabled")
                btn_regen_global.configure(state="disabled")
            elif st["status"] == "error":
                global_status_lbl.configure(text="✕  ERROR EN TÚNEL GLOBAL", text_color=self.RED)
                global_url_var.set(st.get("detail") or "Error de conexión")
                btn_copy_global.configure(state="disabled")
                btn_open_global.configure(state="disabled")
                btn_regen_global.configure(state="normal")
            else:
                global_status_lbl.configure(text="○  ACCESO GLOBAL DESACTIVADO", text_color=self.MUTED)
                global_url_var.set("Activa el interruptor inferior para generar un link HTTPS")
                btn_copy_global.configure(state="disabled")
                btn_open_global.configure(state="disabled")
                btn_regen_global.configure(state="disabled")

            if self._latest_telemetry:
                d = self._latest_telemetry
                cpu = float(d.get("cpu_percent") or 0)
                ram = float(d.get("ram_percent") or 0)
                gpu = float(d.get("gpu_percent") or 0)
                cpu_lbl.configure(text=f"{cpu:.0f}%")
                cpu_bar.set(min(1.0, max(0.0, cpu / 100.0)))
                ram_lbl.configure(text=f"{ram:.0f}%")
                ram_bar.set(min(1.0, max(0.0, ram / 100.0)))
                gpu_lbl.configure(text=f"{gpu:.0f}%")
                gpu_bar.set(min(1.0, max(0.0, gpu / 100.0)))

            if tick_count["n"] % 2 == 0:
                poll_telemetry_async()
            tick_count["n"] += 1

            win.after(1000, refresh_live_state)

        refresh_live_state()
        win.protocol("WM_DELETE_WINDOW", win.destroy)
        win.update_idletasks()
        w = max(510, win.winfo_reqwidth())
        h = max(600, win.winfo_reqheight())
        x = (win.winfo_screenwidth() - w) // 2
        y = (win.winfo_screenheight() - h) // 2
        win.geometry(f"{w}x{h}+{x}+{y}")

    def shutdown(self):
        if self._shutting_down:
            return
        self._shutting_down = True
        self.logger.info("Deteniendo %s...", APP_NAME)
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
            self.root.quit()
            self.root.destroy()
        except Exception:
            pass
        liberar_mutex_unico()

    def run(self):
        self.root.mainloop()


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
