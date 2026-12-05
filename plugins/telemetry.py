import os
import shutil
import subprocess
import threading
import psutil

_thread_local = threading.local()


def ram_servidor_mb():
    proceso = psutil.Process(os.getpid())
    return round(proceso.memory_info().rss / (1024 * 1024), 2)


def _obtener_wmi_hilo():
    handle = getattr(_thread_local, "wmi_handle", None)
    if handle is None:
        try:
            import pythoncom
            import wmi

            pythoncom.CoInitialize()
            handle = wmi.WMI(namespace="root\\wmi")
        except Exception:
            handle = False
        _thread_local.wmi_handle = handle
    return handle


def _obtener_temp_cpu():
    handle = _obtener_wmi_hilo()
    if handle:
        try:
            zonas = handle.MSAcpi_ThermalZoneTemperature()
            if zonas:
                # WMI devuelve décimas de Kelvin: (K*10 - 2732) / 10 = °C
                temp_c = int((zonas[0].CurrentTemperature - 2732) / 10.0)
                if 0 < temp_c < 115:
                    return f"{temp_c}°C"
        except Exception:
            pass
    return "N/A"


def _obtener_gpu_nvidia():
    nvidia_smi = shutil.which("nvidia-smi")
    if not nvidia_smi and os.name == "nt":
        prog_files = os.environ.get("ProgramFiles") or os.path.join(
            os.environ.get("SystemDrive", "C:") + os.sep, "Program Files"
        )
        candidato = os.path.join(
            prog_files,
            "NVIDIA Corporation",
            "NVSMI",
            "nvidia-smi.exe",
        )
        if os.path.exists(candidato):
            nvidia_smi = candidato

    if not nvidia_smi:
        return 0, 0, "No detectada"

    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        res = subprocess.run(
            [
                nvidia_smi,
                "--query-gpu=utilization.gpu,temperature.gpu",
                "--format=csv,noheader,nounits",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2,
            creationflags=flags,
            check=False,
        )
        if res.returncode == 0 and res.stdout:
            primera_linea = res.stdout.strip().splitlines()[0]
            partes = [p.strip() for p in primera_linea.split(",")]
            if len(partes) >= 2:
                uso_gpu = round(float(partes[0]), 1)
                temp_gpu = int(float(partes[1]))
                return uso_gpu, temp_gpu, f"{temp_gpu}°C"
    except Exception:
        pass
    return 0, 0, "No detectada"


def obtener_estado_sistema():
    try:
        # 1. CPU
        uso_cpu = psutil.cpu_percent(interval=0.1)
        temp_cpu = _obtener_temp_cpu()
        cpu_info = f"{temp_cpu}" if temp_cpu != "N/A" else ""

        # 2. RAM
        memoria = psutil.virtual_memory()
        uso_ram = memoria.percent
        ram_usada_gb = round(memoria.used / (1024 ** 3), 1)
        ram_total_gb = round(memoria.total / (1024 ** 3), 1)

        # 3. GPU
        uso_gpu, temp_gpu, gpu_info = _obtener_gpu_nvidia()

        return True, {
            "cpu_percent": uso_cpu,
            "cpu_info": cpu_info,
            "ram_percent": uso_ram,
            "ram_info": f"{ram_usada_gb} / {ram_total_gb} GB",
            "gpu_percent": uso_gpu,
            "gpu_temp": temp_gpu,
            "gpu_info": gpu_info,
        }
    except Exception as e:
        return False, str(e)
