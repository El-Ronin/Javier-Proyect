import ast
import ctypes
from ctypes import wintypes
import datetime
import json
import logging
from logging.handlers import RotatingFileHandler
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import urllib.error
import webbrowser

import psutil

from runtime_paths import DEFAULT_SERVER_HOST, DEFAULT_SERVER_PORT, ensure_settings_file

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
VENV_SCRIPTS = os.path.join(BASE_DIR, "venv", "Scripts")
PYTHON_EXE = os.path.join(VENV_SCRIPTS, "python.exe")
PYTHONW_EXE = os.path.join(VENV_SCRIPTS, "pythonw.exe")
if not os.path.exists(PYTHON_EXE):
    PYTHON_EXE = sys.executable
if not os.path.exists(PYTHONW_EXE):
    PYTHONW_EXE = PYTHON_EXE

MAIN_SCRIPT = os.path.join(BASE_DIR, "main.py")
CONFIG_FILE = os.path.join(BASE_DIR, "config", "settings.json")
CONFIG_EXAMPLE = os.path.join(BASE_DIR, "config", "settings.example.json")

LOG_DIR = os.path.join(BASE_DIR, "logs")
LOG_FILE = os.path.join(LOG_DIR, "javier.log")
STATE_FILE = os.path.join(LOG_DIR, "service_state.json")
STOP_SIGNAL = os.path.join(LOG_DIR, "stop.signal")

STARTUP_DIR = os.path.join(
    os.environ.get("APPDATA", ""),
    "Microsoft",
    "Windows",
    "Start Menu",
    "Programs",
    "Startup",
)
STARTUP_SHORTCUT = os.path.join(STARTUP_DIR, "JAVIER.lnk")

EXCLUDED_DIRS = {"venv", ".venv", ".git", "__pycache__", "logs", ".vscode", "ai", "bin"}
MUTEX_NAME = "Local\\JavierProjectSupervisorMutex"
ERROR_ALREADY_EXISTS = 183

_mutex_handle = None


def configurar_logger():
    os.makedirs(LOG_DIR, exist_ok=True)
    logger = logging.getLogger("javier.supervisor")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        handler = RotatingFileHandler(
            LOG_FILE,
            maxBytes=2 * 1024 * 1024,
            backupCount=2,
            encoding="utf-8",
        )
        formatter = logging.Formatter(
            "%(asctime)s %(message)s", datefmt="[%Y-%m-%d %H:%M:%S]"
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    return logger


def adquirir_mutex_unico():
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


def leer_puerto_configurado():
    ruta = CONFIG_FILE if os.path.exists(CONFIG_FILE) else CONFIG_EXAMPLE
    if os.path.exists(ruta):
        try:
            with open(ruta, "r", encoding="utf-8") as f:
                datos = json.load(f)
            servidor = datos.get("servidor", {})
            return servidor.get("host", DEFAULT_SERVER_HOST), int(servidor.get("puerto", DEFAULT_SERVER_PORT))
        except Exception:
            pass
    return DEFAULT_SERVER_HOST, DEFAULT_SERVER_PORT


def obtener_ip_local():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        try:
            return socket.gethostbyname(socket.gethostname())
        except Exception:
            return "127.0.0.1"


def escribir_estado(**campos):
    os.makedirs(LOG_DIR, exist_ok=True)
    estado = {}
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                estado = json.load(f)
        except Exception:
            estado = {}
    estado.update(campos)
    estado["updated_at"] = datetime.datetime.now().isoformat(timespec="seconds")
    temp_file = STATE_FILE + ".tmp"
    try:
        with open(temp_file, "w", encoding="utf-8") as f:
            json.dump(estado, f, indent=2, ensure_ascii=False)
        os.replace(temp_file, STATE_FILE)
    except Exception:
        pass


def listar_archivos_vigilados():
    archivos = {}
    este_archivo = os.path.normcase(os.path.abspath(__file__))

    for raiz, dirs, files in os.walk(BASE_DIR):
        dirs[:] = [d for d in dirs if d not in EXCLUDED_DIRS]
        for nombre in files:
            if not nombre.endswith(".py"):
                continue
            ruta = os.path.join(raiz, nombre)
            if os.path.normcase(os.path.abspath(ruta)) == este_archivo:
                continue
            try:
                st = os.stat(ruta)
                archivos[ruta] = (st.st_mtime_ns, st.st_size)
            except OSError:
                continue
    return archivos


def validar_sintaxis_proyecto(archivos):
    for ruta in sorted(archivos.keys()):
        try:
            with open(ruta, "r", encoding="utf-8") as f:
                codigo = f.read()
            ast.parse(codigo, filename=ruta)
        except SyntaxError as exc:
            rel = os.path.relpath(ruta, BASE_DIR)
            linea = exc.lineno or "?"
            return False, f"{rel} (línea {linea}): {exc.msg}"
        except Exception as exc:
            rel = os.path.relpath(ruta, BASE_DIR)
            return False, f"{rel}: {exc}"
    return True, None


def terminar_arbol_proceso(pid, timeout=4.0):
    if not pid:
        return
    try:
        padre = psutil.Process(pid)
    except psutil.NoSuchProcess:
        return

    hijos = padre.children(recursive=True)
    for p in hijos:
        try:
            p.terminate()
        except psutil.Error:
            pass
    try:
        padre.terminate()
    except psutil.Error:
        pass

    _, vivos = psutil.wait_procs([padre] + hijos, timeout=timeout)
    for p in vivos:
        try:
            p.kill()
        except psutil.Error:
            pass


def buscar_procesos_proyecto(incluir_supervisor=True, incluir_worker=True):
    encontrados = []
    mi_pid = os.getpid()
    ruta_sup = os.path.normcase(os.path.abspath(__file__))
    ruta_main = os.path.normcase(MAIN_SCRIPT)

    for proc in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            if proc.info["pid"] == mi_pid:
                continue
            nombre = (proc.info.get("name") or "").lower()
            if not nombre.startswith("python"):
                continue
            cmdline = proc.info.get("cmdline") or []
            try:
                proc_cwd = proc.cwd()
            except (psutil.AccessDenied, psutil.NoSuchProcess, OSError):
                proc_cwd = BASE_DIR

            norm_args = []
            for arg in cmdline:
                if not arg or arg.startswith("-"):
                    continue
                ruta_arg = arg if os.path.isabs(arg) else os.path.join(proc_cwd, arg)
                norm_args.append(os.path.normcase(os.path.normpath(ruta_arg)))

            if incluir_supervisor and ruta_sup in norm_args and "run" in [a.lower() for a in cmdline]:
                encontrados.append(("supervisor", proc))
            elif incluir_worker and ruta_main in norm_args:
                encontrados.append(("worker", proc))
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError, ValueError):
            continue
    return encontrados


def bombear_salida_worker(pipe, logger):
    try:
        for linea in iter(pipe.readline, ""):
            texto = linea.rstrip("\r\n")
            if texto:
                logger.info("[SERVIDOR] %s", texto)
    except Exception:
        pass
    finally:
        try:
            pipe.close()
        except Exception:
            pass


def iniciar_worker(logger):
    # Limpia cualquier instancia huérfana previa de main.py antes de levantar la nueva
    for _, proc_huerfano in buscar_procesos_proyecto(incluir_supervisor=False, incluir_worker=True):
        logger.info("[SUPERVISOR] Cerrando instancia previa huérfana de main.py (PID %s).", proc_huerfano.pid)
        terminar_arbol_proceso(proc_huerfano.pid)

    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"

    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    proc = subprocess.Popen(
        [PYTHON_EXE, MAIN_SCRIPT],
        cwd=BASE_DIR,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=flags,
    )

    hilo_log = threading.Thread(
        target=bombear_salida_worker,
        args=(proc.stdout, logger),
        daemon=True,
    )
    hilo_log.start()
    return proc


def ejecutar_supervisor():
    logger = configurar_logger()

    if not adquirir_mutex_unico():
        logger.info("[SUPERVISOR] Ya existe una instancia activa del supervisor. Saliendo.")
        return 0

    if os.path.exists(STOP_SIGNAL):
        try:
            os.remove(STOP_SIGNAL)
        except OSError:
            pass

    logger.info("=" * 60)
    logger.info("[SUPERVISOR] Iniciando J.A.V.I.E.R. en segundo plano (PID %s)", os.getpid())

    worker = None
    try:
        snapshot_actual = listar_archivos_vigilados()
        servidor_cfg_actual = leer_puerto_configurado()
        recargas = 0
        fallos_consecutivos = 0
        esperando_correccion = False
        ultimo_error_sintaxis = None

        valido, err_sintaxis = validar_sintaxis_proyecto(snapshot_actual)
        inicio_worker = 0.0

        if valido:
            worker = iniciar_worker(logger)
            inicio_worker = time.monotonic()
            escribir_estado(
                supervisor_pid=os.getpid(),
                worker_pid=worker.pid,
                status="running",
                started_at=datetime.datetime.now().isoformat(timespec="seconds"),
                reloads=recargas,
                last_event="Servidor iniciado correctamente",
            )
        else:
            esperando_correccion = True
            ultimo_error_sintaxis = err_sintaxis
            logger.error("[AUTO-RELOAD] Error de sintaxis inicial en %s. Esperando corrección...", err_sintaxis)
            escribir_estado(
                supervisor_pid=os.getpid(),
                worker_pid=None,
                status="syntax_error_hold",
                reloads=recargas,
                last_event=f"Error de sintaxis: {err_sintaxis}",
            )

        while True:
            if os.path.exists(STOP_SIGNAL):
                logger.info("[SUPERVISOR] Señal de detención recibida. Cerrando servidor...")
                break

            time.sleep(1.0)

            # 1. Detectar cambios en archivos .py o cambio de host/puerto en settings.json
            nuevo_snapshot = listar_archivos_vigilados()
            nueva_cfg_servidor = leer_puerto_configurado()
            hubo_cambio_py = nuevo_snapshot != snapshot_actual
            hubo_cambio_puerto = nueva_cfg_servidor != servidor_cfg_actual

            if hubo_cambio_py or hubo_cambio_puerto:
                # Pequeño debounce por si el editor guarda varios archivos seguidos
                time.sleep(0.5)
                nuevo_snapshot = listar_archivos_vigilados()
                nueva_cfg_servidor = leer_puerto_configurado()
                snapshot_actual = nuevo_snapshot
                servidor_cfg_actual = nueva_cfg_servidor

                es_valido, detalle_error = validar_sintaxis_proyecto(snapshot_actual)
                if not es_valido:
                    if detalle_error != ultimo_error_sintaxis:
                        logger.warning(
                            "[AUTO-RELOAD] Error de sintaxis en %s. Se mantiene activa la versión anterior.",
                            detalle_error,
                        )
                        ultimo_error_sintaxis = detalle_error
                    escribir_estado(
                        supervisor_pid=os.getpid(),
                        worker_pid=worker.pid if (worker and worker.poll() is None) else None,
                        status="syntax_error_hold",
                        reloads=recargas,
                        last_event=f"Error de sintaxis ignorado: {detalle_error}",
                    )
                    continue

                ultimo_error_sintaxis = None
                esperando_correccion = False
                fallos_consecutivos = 0
                recargas += 1

                motivo = "cambio de puerto/host" if hubo_cambio_puerto and not hubo_cambio_py else "cambios en código Python"
                logger.info("[AUTO-RELOAD] Detectados %s válidos. Reiniciando servidor (#%s)...", motivo, recargas)

                if worker and worker.poll() is None:
                    terminar_arbol_proceso(worker.pid)

                worker = iniciar_worker(logger)
                inicio_worker = time.monotonic()
                escribir_estado(
                    supervisor_pid=os.getpid(),
                    worker_pid=worker.pid,
                    status="running",
                    reloads=recargas,
                    last_event=f"Auto-recarga #{recargas} aplicada ({motivo})",
                )
                continue

            # 2. Vigilar salud del proceso worker
            if esperando_correccion:
                continue

            if worker is not None:
                codigo_salida = worker.poll()
                if codigo_salida is None:
                    if fallos_consecutivos > 0 and (time.monotonic() - inicio_worker) >= 10.0:
                        fallos_consecutivos = 0
                else:
                    tiempo_activo = time.monotonic() - inicio_worker
                    if tiempo_activo >= 10.0:
                        fallos_consecutivos = 1
                    else:
                        fallos_consecutivos += 1

                    logger.error(
                        "[SUPERVISOR] El servidor terminó inesperadamente (código %s, activo %.1fs, intento %s/3).",
                        codigo_salida,
                        tiempo_activo,
                        fallos_consecutivos,
                    )

                    if fallos_consecutivos >= 3:
                        esperando_correccion = True
                        logger.error(
                            "[SUPERVISOR] Fallo repetido al iniciar. El supervisor sigue activo y reintentará en cuanto guardes un cambio en el código."
                        )
                        escribir_estado(
                            supervisor_pid=os.getpid(),
                            worker_pid=None,
                            status="waiting_for_fix",
                            reloads=recargas,
                            last_event="En espera de corrección tras fallo al iniciar (revisa logs/javier.log)",
                        )
                    else:
                        espera = min(2 * fallos_consecutivos, 6)
                        escribir_estado(
                            supervisor_pid=os.getpid(),
                            worker_pid=None,
                            status="restarting",
                            reloads=recargas,
                            last_event=f"Reintentando inicio en {espera}s...",
                        )
                        time.sleep(espera)
                        if os.path.exists(STOP_SIGNAL):
                            break
                        worker = iniciar_worker(logger)
                        inicio_worker = time.monotonic()
                        escribir_estado(
                            supervisor_pid=os.getpid(),
                            worker_pid=worker.pid,
                            status="running",
                            reloads=recargas,
                            last_event="Servidor recuperado automáticamente",
                        )
    except Exception:
        logger.exception("[SUPERVISOR] Error crítico inesperado en el supervisor:")
        return 1
    finally:
        if worker and worker.poll() is None:
            terminar_arbol_proceso(worker.pid)
        for ruta_limpiar in (STOP_SIGNAL, STATE_FILE):
            if os.path.exists(ruta_limpiar):
                try:
                    os.remove(ruta_limpiar)
                except OSError:
                    pass
        logger.info("[SUPERVISOR] J.A.V.I.E.R. detenido correctamente.")

    return 0


def servidor_responde_http(puerto, timeout=1.5):
    url = f"http://127.0.0.1:{puerto}/login"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=timeout) as resp:
            return resp.status in (200, 302)
    except urllib.error.HTTPError as exc:
        return exc.code in (200, 302, 401)
    except Exception:
        return False


def cmd_start():
    try:
        ensure_settings_file(CONFIG_FILE, CONFIG_EXAMPLE)
    except OSError:
        pass
    supervisores = buscar_procesos_proyecto(incluir_supervisor=True, incluir_worker=False)
    _, puerto = leer_puerto_configurado()
    ip_lan = obtener_ip_local()

    if supervisores:
        sup_pid = supervisores[0][1].pid
        print(f"[OK] J.A.V.I.E.R. ya se encuentra en ejecución en segundo plano (Supervisor PID: {sup_pid}).")
        print(f"     Panel local : http://127.0.0.1:{puerto}")
        print(f"     Panel en red: http://{ip_lan}:{puerto}")
        return 0

    os.makedirs(LOG_DIR, exist_ok=True)
    if os.path.exists(STOP_SIGNAL):
        try:
            os.remove(STOP_SIGNAL)
        except OSError:
            pass

    flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0

    subprocess.Popen(
        [PYTHONW_EXE, os.path.abspath(__file__), "run"],
        cwd=BASE_DIR,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
        close_fds=True,
    )

    # Esperar brevemente a que levante y responda en el puerto
    for _ in range(20):
        time.sleep(0.3)
        if servidor_responde_http(puerto, timeout=0.6):
            break

    supervisores = buscar_procesos_proyecto(incluir_supervisor=True, incluir_worker=False)
    if supervisores:
        sup_pid = supervisores[0][1].pid
        http_ok = servidor_responde_http(puerto)
        estado_txt = "ACTIVO y respondiendo" if http_ok else "INICIADO (revisa logs si tarda en responder)"
        print(f"[OK] J.A.V.I.E.R. {estado_txt} (Supervisor PID: {sup_pid}).")
        print(f"     Panel local : http://127.0.0.1:{puerto}")
        print(f"     Panel en red: http://{ip_lan}:{puerto}")
        return 0

    print("[ERROR] No se pudo iniciar el supervisor. Revisa logs/javier.log para más detalles.")
    return 1


def cmd_stop():
    procesos = buscar_procesos_proyecto(incluir_supervisor=True, incluir_worker=True)
    if not procesos:
        for ruta_limpiar in (STOP_SIGNAL, STATE_FILE):
            if os.path.exists(ruta_limpiar):
                try:
                    os.remove(ruta_limpiar)
                except OSError:
                    pass
        print("[INFO] J.A.V.I.E.R. no estaba en ejecución.")
        return 0

    os.makedirs(LOG_DIR, exist_ok=True)
    with open(STOP_SIGNAL, "w", encoding="utf-8") as f:
        f.write("stop\n")

    for _ in range(15):
        time.sleep(0.3)
        if not buscar_procesos_proyecto(incluir_supervisor=True, incluir_worker=True):
            print("[OK] J.A.V.I.E.R. se detuvo correctamente.")
            return 0

    # Forzar limpieza si algún proceso quedó colgado
    for _, proc in buscar_procesos_proyecto(incluir_supervisor=True, incluir_worker=True):
        terminar_arbol_proceso(proc.pid)

    for ruta_limpiar in (STOP_SIGNAL, STATE_FILE):
        if os.path.exists(ruta_limpiar):
            try:
                os.remove(ruta_limpiar)
            except OSError:
                pass

    print("[OK] J.A.V.I.E.R. se detuvo forzadamente.")
    return 0


def cmd_restart():
    cmd_stop()
    time.sleep(0.4)
    return cmd_start()


def inicio_windows_activo():
    return os.path.exists(STARTUP_SHORTCUT)


def cmd_install_startup():
    try:
        ensure_settings_file(CONFIG_FILE, CONFIG_EXAMPLE)
    except OSError:
        pass
    import win32com.client

    os.makedirs(STARTUP_DIR, exist_ok=True)
    shell = win32com.client.Dispatch("WScript.Shell")
    acceso = shell.CreateShortCut(STARTUP_SHORTCUT)
    acceso.Targetpath = PYTHONW_EXE
    acceso.Arguments = f'"{os.path.abspath(__file__)}" run'
    acceso.WorkingDirectory = BASE_DIR
    acceso.Description = "J.A.V.I.E.R. - Sistema de Monitoreo y Control Remoto"
    acceso.WindowStyle = 7
    acceso.save()

    print(f"[OK] Inicio automático activado en Windows:")
    print(f"     {STARTUP_SHORTCUT}")
    return 0


def cmd_uninstall_startup():
    if os.path.exists(STARTUP_SHORTCUT):
        os.remove(STARTUP_SHORTCUT)
        print("[OK] Inicio automático con Windows desactivado.")
    else:
        print("[INFO] El inicio automático con Windows ya estaba desactivado.")
    return 0


def cmd_status():
    _, puerto = leer_puerto_configurado()
    ip_lan = obtener_ip_local()
    procesos = buscar_procesos_proyecto(incluir_supervisor=True, incluir_worker=True)
    def _hijos_seguros(proc):
        try:
            return proc.children()
        except psutil.Error:
            return []

    sup_procs = [p for tipo, p in procesos if tipo == "supervisor"]
    wrk_procs = [p for tipo, p in procesos if tipo == "worker"]
    sup_all = {p.pid for p in sup_procs}
    wrk_all = {p.pid for p in wrk_procs}
    # Oculta procesos lanzadores intermedios de venv si su hijo directo ya está en la lista
    sup_pids = [p.pid for p in sup_procs if not any(h.pid in sup_all for h in _hijos_seguros(p))]
    wrk_pids = [p.pid for p in wrk_procs if not any(h.pid in wrk_all for h in _hijos_seguros(p))]
    http_ok = servidor_responde_http(puerto)

    estado_archivo = {}
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                estado_archivo = json.load(f)
        except Exception:
            pass

    print("=" * 58)
    print(" ESTADO DE J.A.V.I.E.R.")
    print("=" * 58)
    print(f" Supervisor activo : {'SÍ (PID ' + ', '.join(map(str, sup_pids)) + ')' if sup_pids else 'NO'}")
    print(f" Servidor Flask    : {'SÍ (PID ' + ', '.join(map(str, wrk_pids)) + ')' if wrk_pids else 'NO'}")
    print(f" Respuesta HTTP    : {'ONLINE' if http_ok else 'OFFLINE'} (puerto {puerto})")
    print(f" Inicio con Windows: {'ACTIVADO' if inicio_windows_activo() else 'DESACTIVADO'}")
    if estado_archivo:
        print(f" Auto-recargas     : {estado_archivo.get('reloads', 0)}")
        print(f" Último evento     : {estado_archivo.get('last_event', '-')}")
    print("-" * 58)
    print(f" URL en esta PC    : http://127.0.0.1:{puerto}")
    print(f" URL desde tu móvil: http://{ip_lan}:{puerto}")
    print(f" Archivo de logs   : {LOG_FILE}")
    print("=" * 58)
    return 0


def cmd_logs(lineas=30):
    if not os.path.exists(LOG_FILE):
        print("[INFO] Aún no existe el archivo de logs (logs/javier.log).")
        return 0
    with open(LOG_FILE, "r", encoding="utf-8", errors="replace") as f:
        todas = f.readlines()
    print(f"--- Últimas {min(lineas, len(todas))} líneas de {LOG_FILE} ---")
    for linea in todas[-lineas:]:
        print(linea, end="")
    return 0


def cmd_open():
    _, puerto = leer_puerto_configurado()
    url = f"http://127.0.0.1:{puerto}"
    webbrowser.open(url)
    print(f"[INFO] Abriendo panel web en {url}")
    return 0


def main():
    comando = sys.argv[1].lower() if len(sys.argv) > 1 else "status"
    comandos = {
        "run": ejecutar_supervisor,
        "start": cmd_start,
        "stop": cmd_stop,
        "restart": cmd_restart,
        "status": cmd_status,
        "logs": cmd_logs,
        "open": cmd_open,
        "install-startup": cmd_install_startup,
        "uninstall-startup": cmd_uninstall_startup,
    }
    if comando not in comandos:
        print("Uso: python service.py [start|stop|restart|status|logs|install-startup|uninstall-startup]")
        return 1
    return comandos[comando]()


if __name__ == "__main__":
    sys.exit(main())
