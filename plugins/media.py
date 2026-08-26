import ctypes

VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
VK_MEDIA_PLAY_PAUSE = 0xB3
VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002

def _pulsar_tecla(codigo):
    try:
        ctypes.windll.user32.keybd_event(codigo, 0, KEYEVENTF_EXTENDEDKEY, 0)
        ctypes.windll.user32.keybd_event(codigo, 0, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0)
        return True
    except Exception:
        return False

def alternar_reproduccion():
    if _pulsar_tecla(VK_MEDIA_PLAY_PAUSE):
        return True, "Reproducción alternada."
    return False, "Error al emitir comando de medios."

def cambiar_pista(siguiente=True):
    tecla = VK_MEDIA_NEXT_TRACK if siguiente else VK_MEDIA_PREV_TRACK
    if _pulsar_tecla(tecla):
        return True, "Pista modificada."
    return False, "Error al cambiar pista."

def ajustar_volumen(accion="subir"):
    mapa = {
        "subir": VK_VOLUME_UP,
        "bajar": VK_VOLUME_DOWN,
        "mutear": VK_VOLUME_MUTE
    }
    tecla = mapa.get(accion)
    if tecla and _pulsar_tecla(tecla):
        return True, f"Volumen: {accion}."
    return False, "Acción no válida."