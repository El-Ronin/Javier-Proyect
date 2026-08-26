import os

def apagar_equipo():
    try:
        os.system('shutdown /s /t 0')
        return True, "Apagando el sistema..."
    except Exception as e:
        return False, str(e)