import os
import ctypes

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