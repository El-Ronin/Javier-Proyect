import ctypes
from datetime import datetime, timedelta
import os
import re
import subprocess
import threading
import time

_ACCIONES_PROGRAMABLES = ("apagar", "reiniciar", "suspender")
_MIN_SEGUNDOS = 10
_MAX_SEGUNDOS = 7 * 86400

_shutdown_lock = threading.Lock()
_shutdown_state: dict | None = None
_suspend_timer: threading.Timer | None = None


def _win_no_window_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


def suspender_equipo():
    try:
        ctypes.windll.PowrProf.SetSuspendState(0, 1, 0)
        return True, "Sistema suspendido."
    except Exception as e:
        return False, str(e)


def bloquear_sesion():
    try:
        ctypes.windll.user32.LockWorkStation()
        return True, "Sesión bloqueada."
    except Exception as e:
        return False, str(e)


def mostrar_escritorio():
    try:
        # Emula tecla Windows + D
        VK_LWIN = 0x5B
        VK_D = 0x44
        KEYEVENTF_KEYUP = 0x0002

        ctypes.windll.user32.keybd_event(VK_LWIN, 0, 0, 0)
        ctypes.windll.user32.keybd_event(VK_D, 0, 0, 0)
        ctypes.windll.user32.keybd_event(VK_D, 0, KEYEVENTF_KEYUP, 0)
        ctypes.windll.user32.keybd_event(VK_LWIN, 0, KEYEVENTF_KEYUP, 0)
        return True, "Escritorio alternado."
    except Exception as e:
        return False, str(e)


def reiniciar_equipo():
    try:
        os.system('shutdown /r /t 0')
        return True, "Reiniciando sistema..."
    except Exception as e:
        return False, str(e)


def apagar_equipo():
    try:
        os.system('shutdown /s /t 0')
        return True, "Apagando sistema..."
    except Exception as e:
        return False, str(e)


def calcular_segundos_hasta_hora(hora_str: str, ahora: datetime | None = None) -> int | None:
    """Convierte 'HH:MM' (24h) en segundos positivos desde ahora (mañana si ya pasó hoy)."""
    if not isinstance(hora_str, str):
        return None
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", hora_str)
    if not m:
        return None
    hh = int(m.group(1))
    mm = int(m.group(2))
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        return None

    base = ahora if ahora is not None else datetime.now()
    objetivo = base.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if objetivo <= base:
        objetivo += timedelta(days=1)
    diff = int(round((objetivo - base).total_seconds()))
    return diff if diff > 0 else 86400


def _formatear_duracion(segundos: int) -> str:
    mins, secs = divmod(max(0, int(segundos)), 60)
    horas, mins = divmod(mins, 60)
    partes = []
    if horas:
        partes.append(f"{horas} h")
    if mins:
        partes.append(f"{mins} min")
    if not partes and secs:
        partes.append(f"{secs} s")
    return " ".join(partes) or "0 s"


def _construir_estado_dict(state: dict | None) -> dict:
    if not state:
        return {"activo": False}
    restante = int(round(state["target_monotonic"] - time.monotonic()))
    if restante <= 0:
        return {"activo": False}
    return {
        "activo": True,
        "accion": state["accion"],
        "segundos_restantes": restante,
        "hora_objetivo_texto": state["hora_objetivo_texto"],
        "hora_objetivo_epoch": state["hora_objetivo_epoch"],
    }


def _cancelar_suspend_timer_locked() -> bool:
    global _suspend_timer
    had_timer = _suspend_timer is not None
    if _suspend_timer is not None:
        try:
            _suspend_timer.cancel()
        except Exception:
            pass
        _suspend_timer = None
    return had_timer


def _ejecutar_suspension_programada():
    global _shutdown_state, _suspend_timer
    with _shutdown_lock:
        _suspend_timer = None
        _shutdown_state = None
    suspender_equipo()


def programar_apagado(segundos: int, accion: str = "apagar") -> tuple[bool, str, dict]:
    """Programa apagar, reiniciar o suspender el equipo de forma segura y cancelable."""
    global _shutdown_state, _suspend_timer

    accion_clean = (accion or "apagar").strip().lower()
    if accion_clean not in _ACCIONES_PROGRAMABLES:
        return False, "Acción programable no válida (usa apagar, reiniciar o suspender).", {"activo": False}

    try:
        seg = int(segundos)
    except (TypeError, ValueError):
        return False, "El tiempo indicado no es válido.", {"activo": False}

    if seg < _MIN_SEGUNDOS or seg > _MAX_SEGUNDOS:
        return (
            False,
            "El tiempo debe estar entre 10 segundos y 7 días.",
            {"activo": False},
        )

    # Cancela cualquier programación previa antes de registrar la nueva
    with _shutdown_lock:
        _cancelar_suspend_timer_locked()
        prev_was_shutdown = _shutdown_state is not None and _shutdown_state.get("accion") in ("apagar", "reiniciar")
        _shutdown_state = None

    if prev_was_shutdown or accion_clean in ("apagar", "reiniciar"):
        try:
            subprocess.run(
                ["shutdown", "/a"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=10,
                creationflags=_win_no_window_flags(),
            )
        except Exception:
            pass

    if accion_clean in ("apagar", "reiniciar"):
        flag = "/s" if accion_clean == "apagar" else "/r"
        try:
            proc = subprocess.run(
                ["shutdown", flag, "/t", str(seg)],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=10,
                creationflags=_win_no_window_flags(),
            )
        except Exception as exc:
            return False, f"No se pudo programar la acción: {exc}", {"activo": False}

        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or f"código {proc.returncode}").strip()
            return False, f"Windows rechazó la programación ({err}).", {"activo": False}

    now_epoch = time.time()
    target_epoch = now_epoch + seg
    target_mono = time.monotonic() + seg
    hora_txt = datetime.fromtimestamp(target_epoch).strftime("%H:%M")

    nuevo_estado = {
        "accion": accion_clean,
        "target_epoch": target_epoch,
        "target_monotonic": target_mono,
        "hora_objetivo_epoch": int(target_epoch),
        "hora_objetivo_texto": hora_txt,
    }

    with _shutdown_lock:
        _shutdown_state = nuevo_estado
        if accion_clean == "suspender":
            timer = threading.Timer(seg, _ejecutar_suspension_programada)
            timer.daemon = True
            timer.start()
            _suspend_timer = timer

    verbo = {
        "apagar": "Apagado",
        "reiniciar": "Reinicio",
        "suspender": "Suspensión",
    }[accion_clean]
    duracion_txt = _formatear_duracion(seg)
    msg = f"{verbo} programado en {duracion_txt} (a las {hora_txt})."
    return True, msg, _construir_estado_dict(nuevo_estado)


def cancelar_apagado_programado() -> tuple[bool, str]:
    """Cancela un apagado, reinicio o suspensión programada."""
    global _shutdown_state

    with _shutdown_lock:
        had_timer = _cancelar_suspend_timer_locked()
        had_state = _shutdown_state is not None
        _shutdown_state = None

    shutdown_cancelled = False
    try:
        proc = subprocess.run(
            ["shutdown", "/a"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=_win_no_window_flags(),
        )
        shutdown_cancelled = proc.returncode == 0
    except Exception:
        shutdown_cancelled = False

    if had_timer or had_state or shutdown_cancelled:
        return True, "Programación cancelada correctamente."
    return False, "No hay ningún apagado o reinicio programado en este momento."


def obtener_apagado_programado() -> dict:
    """Devuelve el estado actual de apagado/reinicio/suspensión programada."""
    global _shutdown_state
    with _shutdown_lock:
        estado = _construir_estado_dict(_shutdown_state)
        if not estado.get("activo"):
            _shutdown_state = None
        return estado