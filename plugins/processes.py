import os
import re
import psutil

_NOMBRE_PROCESO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,127}$")

PROCESOS_PROTEGIDOS = {
    "system", "system idle process", "registry", "smss.exe", "csrss.exe",
    "wininit.exe", "services.exe", "lsass.exe", "svchost.exe", "explorer.exe",
    "dwm.exe", "spoolsv.exe", "fontdrvhost.exe", "winlogon.exe", "lsaiso.exe"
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
    nombre_clean = nombre_proceso.strip() if isinstance(nombre_proceso, str) else ""
    if not _NOMBRE_PROCESO_RE.fullmatch(nombre_clean):
        return False, "Nombre de proceso no válido."

    if nombre_clean.lower() in PROCESOS_PROTEGIDOS:
        return False, f"El proceso '{nombre_clean}' es crítico del sistema y no puede ser terminado."

    current_pid = os.getpid()
    target_name_lower = nombre_clean.lower()
    targets_by_pid = {}

    for proc in psutil.process_iter(["pid", "name"]):
        try:
            if proc.pid == current_pid:
                continue
            proc_name = (proc.info.get("name") or "").lower()
            if proc_name != target_name_lower:
                continue

            targets_by_pid[proc.pid] = proc
            try:
                children = proc.children(recursive=True)
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                children = []

            for child in children:
                if child.pid == current_pid:
                    continue
                try:
                    child_name = (child.name() or "").lower()
                except (psutil.NoSuchProcess, psutil.ZombieProcess):
                    continue
                except psutil.AccessDenied:
                    child_name = ""
                if child_name in PROCESOS_PROTEGIDOS:
                    continue
                targets_by_pid[child.pid] = child
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue

    if not targets_by_pid:
        return False, f"No se encontró ningún proceso activo con el nombre '{nombre_clean}'."

    targets = list(targets_by_pid.values())
    terminated_targets = []
    terminated_or_killed = False
    access_denied = False

    for p in targets:
        try:
            p.terminate()
            terminated_targets.append(p)
        except psutil.AccessDenied:
            access_denied = True
        except psutil.NoSuchProcess:
            continue

    if terminated_targets:
        gone, alive = psutil.wait_procs(terminated_targets, timeout=3.0)
        if gone:
            terminated_or_killed = True
        for p in alive:
            try:
                p.kill()
                terminated_or_killed = True
            except psutil.AccessDenied:
                access_denied = True
            except psutil.NoSuchProcess:
                terminated_or_killed = True

    if terminated_or_killed:
        return True, f"Aplicación '{nombre_clean}' finalizada correctamente."
    if access_denied:
        return False, f"Permiso denegado al intentar finalizar '{nombre_clean}'."
    return False, f"No se encontró ningún proceso activo con el nombre '{nombre_clean}'."