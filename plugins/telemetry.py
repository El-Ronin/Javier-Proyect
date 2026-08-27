import psutil
import GPUtil
import wmi
import os
import psutil

_wmi_handle = None

def ram_servidor_mb():
    proceso = psutil.Process(os.getpid())
    return round(proceso.memory_info().rss / (1024 * 1024), 2)

def _obtener_temp_cpu():
    global _wmi_handle
    if _wmi_handle is None:
        try:
            _wmi_handle = wmi.WMI(namespace="root\\wmi")
        except Exception:
            _wmi_handle = False
            
    if _wmi_handle:
        try:
            zonas = _wmi_handle.MSAcpi_ThermalZoneTemperature()
            if zonas:
                # WMI devuelve décimas de Kelvin: (K*10 - 2732) / 10 = °C
                temp_c = int((zonas[0].CurrentTemperature - 2732) / 10.0)
                if 0 < temp_c < 115:
                    return f"{temp_c}°C"
        except Exception:
            pass
    return "N/A"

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
        uso_gpu = 0
        temp_gpu = 0
        gpu_info = "N/A"
        try:
            gpus = GPUtil.getGPUs()
            if gpus:
                gpu = gpus[0]
                uso_gpu = round(gpu.load * 100, 1)
                temp_gpu = int(gpu.temperature)
                gpu_info = f"{temp_gpu}°C"
        except Exception:
            gpu_info = "No detectada"

        return True, {
            "cpu_percent": uso_cpu,
            "cpu_info": cpu_info,
            "ram_percent": uso_ram,
            "ram_info": f"{ram_usada_gb} / {ram_total_gb} GB",
            "gpu_percent": uso_gpu,
            "gpu_temp": temp_gpu,
            "gpu_info": gpu_info
        }
    except Exception as e:
        return False, str(e)