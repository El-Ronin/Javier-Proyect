import os
import subprocess
import psutil

PROCESOS_PROTEGIDOS = {
    "system", "system idle process", "registry", "smss.exe", "csrss.exe",
    "wininit.exe", "services.exe", "lsass.exe", "svchost.exe", "explorer.exe",
    "dwm.exe", "spoolsv.exe", "fontdrvhost.exe"
}

def obtener_top_procesos(ordenar_por="ram", limite=3):
    grupos = {}

    try:
        for proc in psutil.process_iter():
            try:
                nombre = proc.name()
                if not nombre:
                    continue

                nombre_lower = nombre.lower()
                
                # Memoria RAM
                try:
                    ram_mb = proc.memory_info().rss / (1024 * 1024)
                except Exception:
                    ram_mb = 0.0

                # CPU
                try:
                    cpu_pct = proc.cpu_percent(interval=None) or 0.0
                except Exception:
                    cpu_pct = 0.0

                if nombre_lower not in grupos:
                    grupos[nombre_lower] = {
                        "nombre": nombre,
                        "ram_mb": ram_mb,
                        "cpu_pct": cpu_pct,
                        "disco_mb": 0.0,
                        "instancias": 1,
                        "protegido": nombre_lower in PROCESOS_PROTEGIDOS
                    }
                else:
                    grupos[nombre_lower]["ram_mb"] += ram_mb
                    grupos[nombre_lower]["cpu_pct"] += cpu_pct
                    grupos[nombre_lower]["instancias"] += 1

            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue
            except Exception:
                continue

        lista_procesos = []
        for g in grupos.values():
            lista_procesos.append({
                "nombre": g["nombre"],
                "ram_mb": round(g["ram_mb"], 1),
                "cpu_pct": round(g["cpu_pct"], 1),
                "disco_mb": 0.0,
                "instancias": g["instancias"],
                "protegido": g["protegido"]
            })

        criterio = "cpu_pct" if str(ordenar_por).lower() == "cpu" else "ram_mb"
        lista_procesos.sort(key=lambda x: x.get(criterio, 0), reverse=True)

        return True, lista_procesos[:limite]

    except Exception as e:
        return False, str(e)


def terminar_proceso_por_nombre(nombre_proceso):
    if not nombre_proceso or nombre_proceso.lower() in PROCESOS_PROTEGIDOS:
        return False, f"El proceso '{nombre_proceso}' es crítico del sistema y no puede ser terminado."

    try:
        subprocess.run(
            ["taskkill", "/F", "/IM", nombre_proceso, "/T"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
            check=False
        )
        return True, f"Aplicación '{nombre_proceso}' finalizada correctamente."
    except Exception as e:
        return False, f"Error al finalizar '{nombre_proceso}': {str(e)}"