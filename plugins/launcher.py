import os
import subprocess

def ejecutar_aplicacion(ruta, argumentos=""):
    if not os.path.exists(ruta):
        return False, "La ruta no existe en el sistema."
    
    try:
        comando = f'"{ruta}" {argumentos}'.strip()
        subprocess.Popen(comando, shell=True)
        return True, "Aplicación iniciada correctamente."
    except Exception as e:
        return False, str(e)