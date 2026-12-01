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
from tkinter import messagebox, ttk
import webbrowser

import win32api
import win32com.client
import win32con
import win32gui
import winerror
from werkzeug.serving import ThreadedWSGIServer

import main as javier_server
from plugins.tunnel import CloudflareTunnelManager
from runtime_paths import (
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
    BG = "#0d1117"
    CARD = "#161b22"
    BORDER = "#30363d"
    TEXT = "#e6edf3"
    MUTED = "#8b949e"
    ACCENT = "#58a6ff"
    GREEN = "#3fb950"
    WARN = "#d29922"
    RED = "#f85149"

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

        self.root = tk.Tk()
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
            return "Edición Instalada"
        if self.mode == "portable":
            return "Edición Portable"
        return "Modo Desarrollo"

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
        # Comprobación inicial de actualizaciones 8 segundos tras arrancar
        self.root.after(8000, lambda: self._start_update_check(silent=True))
        # Comprobación periódica cada 6 horas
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

        # Si el usuario acaba de completar /setup y el acceso global está activado, arranca el túnel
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
            messagebox.showwarning(
                f"{APP_NAME} — Actualizaciones",
                f"No se pudo conectar con GitHub para comprobar actualizaciones.\n\nDetalle: {info.get('error', '')}",
            )
        elif reason == "asset_missing":
            if messagebox.askyesno(
                f"{APP_NAME} — Nueva versión v{info.get('latest_version')}",
                f"Hay una versión más nueva (v{info.get('latest_version')}), pero aún no tiene el ejecutable '{self._edition_label()}' adjunto.\n\n¿Deseas abrir la página de releases en GitHub?",
            ):
                webbrowser.open(info.get("html_url", ""))
        else:
            messagebox.showinfo(
                f"{APP_NAME} — Actualizaciones",
                f"Ya estás usando la versión más reciente (v{APP_VERSION}).",
            )

    def _show_update_dialog(self, info: dict):
        if self._update_dialog and self._update_dialog.winfo_exists():
            self._update_dialog.lift()
            self._update_dialog.focus_force()
            return

        dlg = tk.Toplevel(self.root)
        self._update_dialog = dlg
        dlg.title(f"{APP_NAME} — Actualización disponible")
        dlg.configure(bg=self.BG)
        dlg.resizable(False, False)
        dlg.attributes("-topmost", True)
        self._apply_window_icon(dlg)

        latest = info.get("latest_version", "")
        notes = info.get("release_notes") or "Mejoras generales y correcciones."
        if len(notes) > 420:
            notes = notes[:417] + "..."

        frame = tk.Frame(dlg, bg=self.BG, padx=18, pady=16)
        frame.pack(fill="both", expand=True)

        tk.Label(
            frame,
            text=f"Nueva versión disponible: v{latest}",
            bg=self.BG,
            fg=self.ACCENT,
            font=("Segoe UI", 12, "bold"),
        ).pack(anchor="w")

        tk.Label(
            frame,
            text=f"Versión actual: v{APP_VERSION}  •  {self._edition_label()}",
            bg=self.BG,
            fg=self.MUTED,
            font=("Segoe UI", 9),
        ).pack(anchor="w", pady=(2, 10))

        card = tk.Frame(
            frame,
            bg=self.CARD,
            highlightbackground=self.BORDER,
            highlightthickness=1,
            padx=12,
            pady=10,
        )
        card.pack(fill="x", pady=(0, 12))

        tk.Label(
            card,
            text="Novedades:",
            bg=self.CARD,
            fg=self.TEXT,
            font=("Segoe UI", 9, "bold"),
        ).pack(anchor="w")

        tk.Label(
            card,
            text=notes,
            bg=self.CARD,
            fg=self.MUTED,
            font=("Segoe UI", 9),
            justify="left",
            wraplength=360,
        ).pack(anchor="w", pady=(4, 0))

        tk.Label(
            frame,
            text="¿Deseas descargar e instalar la actualización ahora?\nTu configuración y contraseña actual se conservarán intactas.",
            bg=self.BG,
            fg=self.TEXT,
            font=("Segoe UI", 9),
            justify="left",
        ).pack(anchor="w", pady=(0, 10))

        progress_var = tk.DoubleVar(value=0.0)
        status_var = tk.StringVar(value="")
        progress_bar = ttk.Progressbar(
            frame, variable=progress_var, maximum=100, length=380
        )
        status_lbl = tk.Label(
            frame,
            textvariable=status_var,
            bg=self.BG,
            fg=self.MUTED,
            font=("Segoe UI", 8),
        )

        btn_row = tk.Frame(frame, bg=self.BG)
        btn_row.pack(fill="x", pady=(4, 0))

        btn_later = tk.Button(
            btn_row,
            text="Más tarde",
            command=dlg.destroy,
            bg=self.CARD,
            fg=self.TEXT,
            activebackground="#21262d",
            activeforeground=self.TEXT,
            relief="flat",
            padx=14,
            pady=6,
            cursor="hand2",
        )
        btn_later.pack(side="right")

        def start_download():
            btn_now.config(state="disabled")
            btn_later.config(state="disabled")
            progress_bar.pack(fill="x", pady=(2, 4))
            status_lbl.pack(anchor="w", pady=(0, 6))
            status_var.set("Conectando con GitHub Releases...")

            def on_progress(done, total):
                if total > 0:
                    pct = min(100.0, done * 100.0 / total)
                    mb_done = done / (1024 * 1024)
                    mb_tot = total / (1024 * 1024)
                    dlg.after(
                        0,
                        lambda: (
                            progress_var.set(pct),
                            status_var.set(f"Descargando... {mb_done:.1f} / {mb_tot:.1f} MB ({pct:.0f}%)"),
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
                            btn_now.config(state="normal"),
                            btn_later.config(state="normal"),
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

        btn_now = tk.Button(
            btn_row,
            text="Actualizar ahora",
            command=start_download,
            bg=self.ACCENT,
            fg="#0d1117",
            activebackground="#79c0ff",
            activeforeground="#0d1117",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=14,
            pady=6,
            cursor="hand2",
        )
        btn_now.pack(side="right", padx=(0, 8))

        dlg.update_idletasks()
        w, h = dlg.winfo_width(), dlg.winfo_height()
        x = (dlg.winfo_screenwidth() - w) // 2
        y = (dlg.winfo_screenheight() - h) // 2
        dlg.geometry(f"+{x}+{y}")

    def show_status_window(self):
        if self._status_win and self._status_win.winfo_exists():
            self._status_win.deiconify()
            self._status_win.lift()
            self._status_win.focus_force()
            return

        win = tk.Toplevel(self.root)
        self._status_win = win
        win.title(f"{APP_NAME} v{APP_VERSION} — Estado")
        win.configure(bg=self.BG)
        win.resizable(False, False)
        self._apply_window_icon(win)

        container = tk.Frame(win, bg=self.BG, padx=20, pady=18)
        container.pack(fill="both", expand=True)

        header = tk.Frame(container, bg=self.BG)
        header.pack(fill="x", pady=(0, 12))
        tk.Label(
            header,
            text=APP_NAME,
            bg=self.BG,
            fg=self.ACCENT,
            font=("Segoe UI", 16, "bold"),
        ).pack(side="left")
        tk.Label(
            header,
            text=f"v{APP_VERSION}  •  {self._edition_label()}",
            bg=self.BG,
            fg=self.MUTED,
            font=("Segoe UI", 9),
        ).pack(side="right", pady=(6, 0))

        # Tarjeta de estado y URLs
        info_card = tk.Frame(
            container,
            bg=self.CARD,
            highlightbackground=self.BORDER,
            highlightthickness=1,
            padx=14,
            pady=12,
        )
        info_card.pack(fill="x", pady=(0, 10))

        ip_lan = obtener_ip_local()
        local_url = f"http://127.0.0.1:{self.puerto}"
        lan_url = f"http://{ip_lan}:{self.puerto}"

        estado_puerto = (
            f"●  ONLINE en puerto {self.puerto} (puerto alternativo)"
            if self._puerto_alternativo
            else f"●  ONLINE en puerto {self.puerto}"
        )
        tk.Label(
            info_card,
            text=estado_puerto,
            bg=self.CARD,
            fg=self.GREEN,
            font=("Segoe UI", 10, "bold"),
        ).pack(anchor="w", pady=(0, 6))

        tk.Label(
            info_card,
            text=f"Acceso en esta PC :  {local_url}",
            bg=self.CARD,
            fg=self.TEXT,
            font=("Consolas", 9),
        ).pack(anchor="w")

        tk.Label(
            info_card,
            text=f"Acceso desde móvil:  {lan_url}",
            bg=self.CARD,
            fg=self.TEXT,
            font=("Consolas", 9),
        ).pack(anchor="w", pady=(2, 10))

        url_btns = tk.Frame(info_card, bg=self.CARD)
        url_btns.pack(fill="x")

        tk.Button(
            url_btns,
            text="Abrir Panel Web",
            command=lambda: webbrowser.open(local_url),
            bg=self.ACCENT,
            fg="#0d1117",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=12,
            pady=5,
            cursor="hand2",
        ).pack(side="left")

        copied_lbl = tk.Label(url_btns, text="", bg=self.CARD, fg=self.GREEN, font=("Segoe UI", 8))

        def copy_lan():
            win.clipboard_clear()
            win.clipboard_append(lan_url)
            copied_lbl.config(text="¡Copiada!")
            win.after(1800, lambda: copied_lbl.config(text="") if win.winfo_exists() else None)

        tk.Button(
            url_btns,
            text="Copiar URL para Móvil",
            command=copy_lan,
            bg="#21262d",
            fg=self.TEXT,
            font=("Segoe UI", 9),
            relief="flat",
            padx=12,
            pady=5,
            cursor="hand2",
        ).pack(side="left", padx=(8, 6))
        copied_lbl.pack(side="left")

        # Tarjeta de Acceso Global (Cloudflare Tunnel HTTPS)
        global_card = tk.Frame(
            container,
            bg=self.CARD,
            highlightbackground=self.BORDER,
            highlightthickness=1,
            padx=14,
            pady=12,
        )
        global_card.pack(fill="x", pady=(0, 10))

        global_status_lbl = tk.Label(
            global_card,
            text="●  ACCESO GLOBAL (FUERA DE RED LOCAL)",
            bg=self.CARD,
            fg=self.MUTED,
            font=("Segoe UI", 9, "bold"),
        )
        global_status_lbl.pack(anchor="w", pady=(0, 6))

        global_url_var = tk.StringVar(value="Iniciando...")
        global_url_entry = tk.Entry(
            global_card,
            textvariable=global_url_var,
            state="readonly",
            readonlybackground=self.BG,
            fg=self.ACCENT,
            relief="flat",
            font=("Consolas", 9),
            width=46,
            takefocus=0,
        )
        global_url_entry.pack(fill="x", ipady=4, pady=(0, 8))

        global_btns = tk.Frame(global_card, bg=self.CARD)
        global_btns.pack(fill="x")

        global_copied_lbl = tk.Label(
            global_btns, text="", bg=self.CARD, fg=self.GREEN, font=("Segoe UI", 8)
        )

        def copy_global_url():
            url = self.tunnel.get_state().get("public_url")
            if url and url.startswith("http"):
                win.clipboard_clear()
                win.clipboard_append(url)
                global_copied_lbl.config(text="¡Copiado!")
                win.after(1800, lambda: global_copied_lbl.config(text="") if win.winfo_exists() else None)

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

        btn_copy_global = tk.Button(
            global_btns,
            text="Copiar Link Global",
            command=copy_global_url,
            bg=self.ACCENT,
            fg="#0d1117",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=10,
            pady=5,
            cursor="hand2",
        )
        btn_copy_global.pack(side="left")

        btn_open_global = tk.Button(
            global_btns,
            text="Abrir",
            command=open_global_url,
            bg="#21262d",
            fg=self.TEXT,
            font=("Segoe UI", 9),
            relief="flat",
            padx=10,
            pady=5,
            cursor="hand2",
        )
        btn_open_global.pack(side="left", padx=(6, 0))

        btn_regen_global = tk.Button(
            global_btns,
            text="Nuevo Link",
            command=regen_global_url,
            bg="#21262d",
            fg=self.TEXT,
            font=("Segoe UI", 9),
            relief="flat",
            padx=10,
            pady=5,
            cursor="hand2",
        )
        btn_regen_global.pack(side="left", padx=(6, 6))
        global_copied_lbl.pack(side="left")

        # Tarjeta dinámica de PIN inicial (solo si aún no está configurado)
        pin_card = tk.Frame(
            container,
            bg="#1c2128",
            highlightbackground=self.WARN,
            highlightthickness=1,
            padx=14,
            pady=12,
        )
        tk.Label(
            pin_card,
            text="CONFIGURACIÓN INICIAL PENDIENTE",
            bg="#1c2128",
            fg=self.WARN,
            font=("Segoe UI", 9, "bold"),
        ).pack(anchor="w")

        pin_val_lbl = tk.Label(
            pin_card,
            text="",
            bg="#1c2128",
            fg="#ffffff",
            font=("Consolas", 18, "bold"),
        )
        pin_val_lbl.pack(anchor="w", pady=(4, 4))

        tk.Label(
            pin_card,
            text="Ingresa este PIN al abrir el panel web para definir tu contraseña.",
            bg="#1c2128",
            fg=self.MUTED,
            font=("Segoe UI", 8),
        ).pack(anchor="w", pady=(0, 8))

        tk.Button(
            pin_card,
            text="Ir a Configuración Inicial",
            command=lambda: webbrowser.open(f"{local_url}/setup"),
            bg=self.WARN,
            fg="#0d1117",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=12,
            pady=5,
            cursor="hand2",
        ).pack(anchor="w")

        def refresh_pin_and_tunnel():
            if not win.winfo_exists():
                return
            configurado = javier_server.sistema_configurado()
            pin = javier_server.obtener_pin_setup()
            if not configurado and pin:
                pin_val_lbl.config(text=f"PIN: {pin}")
                if not pin_card.winfo_ismapped():
                    pin_card.pack(fill="x", pady=(0, 10), before=opts_card)
            else:
                if pin_card.winfo_ismapped():
                    pin_card.pack_forget()

            st = self.tunnel.get_state()
            if not configurado:
                global_status_lbl.config(
                    text="⚠  ACCESO GLOBAL EN ESPERA", fg=self.WARN
                )
                global_url_var.set("Configura tu contraseña inicial para activar")
                btn_copy_global.config(state="disabled")
                btn_open_global.config(state="disabled")
                btn_regen_global.config(state="disabled")
            elif st["status"] == "online" and st.get("public_url"):
                global_status_lbl.config(
                    text="●  ACCESO GLOBAL ACTIVO (HTTPS)", fg=self.GREEN
                )
                global_url_var.set(st["public_url"])
                btn_copy_global.config(state="normal")
                btn_open_global.config(state="normal" if str(st["public_url"]).startswith("http") else "disabled")
                btn_regen_global.config(state="normal")
            elif st["status"] in ("downloading", "connecting"):
                global_status_lbl.config(
                    text="⟳  CONECTANDO ACCESO GLOBAL...", fg=self.WARN
                )
                global_url_var.set(st.get("detail") or "Conectando...")
                btn_copy_global.config(state="disabled")
                btn_open_global.config(state="disabled")
                btn_regen_global.config(state="disabled")
            elif st["status"] == "error":
                global_status_lbl.config(
                    text="✕  ERROR EN TÚNEL GLOBAL", fg=self.RED
                )
                global_url_var.set(st.get("detail") or "Error de conexión")
                btn_copy_global.config(state="disabled")
                btn_open_global.config(state="disabled")
                btn_regen_global.config(state="normal")
            else:
                global_status_lbl.config(
                    text="○  ACCESO GLOBAL DESACTIVADO", fg=self.MUTED
                )
                global_url_var.set("Activa la casilla inferior para generar un link público HTTPS")
                btn_copy_global.config(state="disabled")
                btn_open_global.config(state="disabled")
                btn_regen_global.config(state="disabled")

            win.after(1000, refresh_pin_and_tunnel)

        # Tarjeta de opciones
        opts_card = tk.Frame(
            container,
            bg=self.CARD,
            highlightbackground=self.BORDER,
            highlightthickness=1,
            padx=14,
            pady=10,
        )
        opts_card.pack(fill="x", pady=(0, 12))

        self._startup_var.set(inicio_windows_activo())

        def on_toggle_startup():
            activar_inicio_windows(self._startup_var.get())

        tk.Checkbutton(
            opts_card,
            text="Iniciar automáticamente al encender Windows",
            variable=self._startup_var,
            command=on_toggle_startup,
            bg=self.CARD,
            fg=self.TEXT,
            selectcolor=self.BG,
            activebackground=self.CARD,
            activeforeground=self.TEXT,
            font=("Segoe UI", 9),
            cursor="hand2",
        ).pack(anchor="w")

        tk.Checkbutton(
            opts_card,
            text="Activar Acceso Global (Cloudflare HTTPS fuera de la red local)",
            variable=self._tunnel_var,
            command=lambda: self._toggle_tunnel(self._tunnel_var.get(), notify=False),
            bg=self.CARD,
            fg=self.TEXT,
            selectcolor=self.BG,
            activebackground=self.CARD,
            activeforeground=self.TEXT,
            font=("Segoe UI", 9),
            cursor="hand2",
        ).pack(anchor="w", pady=(4, 0))

        footer = tk.Frame(container, bg=self.BG)
        footer.pack(fill="x")

        tk.Button(
            footer,
            text="Buscar actualizaciones",
            command=lambda: self._start_update_check(silent=False),
            bg=self.CARD,
            fg=self.TEXT,
            relief="flat",
            padx=10,
            pady=6,
            cursor="hand2",
        ).pack(side="left")

        tk.Button(
            footer,
            text="Ver Logs",
            command=lambda: self.ui_queue.put(("open_logs", None)),
            bg=self.CARD,
            fg=self.TEXT,
            relief="flat",
            padx=10,
            pady=6,
            cursor="hand2",
        ).pack(side="left", padx=(8, 0))

        tk.Button(
            footer,
            text="Detener y Salir",
            command=self.shutdown,
            bg="#3b181c",
            fg=self.RED,
            relief="flat",
            padx=10,
            pady=6,
            cursor="hand2",
        ).pack(side="right")

        refresh_pin_and_tunnel()
        win.protocol("WM_DELETE_WINDOW", win.destroy)
        win.update_idletasks()
        w, h = win.winfo_width(), win.winfo_height()
        x = (win.winfo_screenwidth() - w) // 2
        y = (win.winfo_screenheight() - h) // 2
        win.geometry(f"+{x}+{y}")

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
