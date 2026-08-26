import subprocess
import os

def ejecutar_comando(comando):
    """
    Ejecuta un comando del sistema, protocolo o aplicación registrada 
    sin depender de rutas absolutas de disco.
    """
    try:
        # Usa 'start' a través de la shell de Windows para resolver protocolos,
        # alias del sistema y programas registrados automáticamente.
        subprocess.Popen(f'start "" {comando}', shell=True)
        return True, f"Ejecutado correctamente: {comando}"
    except Exception as e:
        return False, str(e)