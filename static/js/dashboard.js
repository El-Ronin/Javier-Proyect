// Función para disparar acciones de API (Multimedia, Sistema, Scripts)
function enviar(ruta) {
    const statusDiv = document.getElementById('status');
    if (statusDiv) {
        statusDiv.innerText = "● Procesando...";
    }

    fetch(ruta)
        .then(res => {
            if (res.status === 401) {
                window.location.href = "/login";
                return;
            }
            return res.json();
        })
        .then(data => {
            if (data && statusDiv) {
                statusDiv.innerText = "● " + (data.detalle || data.status || "Completado");
            }
        })
        .catch(() => {
            if (statusDiv) {
                statusDiv.innerText = "● Error de conexión con el host";
            }
        });
}

// Función de telemetría en tiempo real
function actualizarTelemetria() {
    fetch('/api/telemetria')
        .then(res => {
            if (res.status === 401) return;
            return res.json();
        })
        .then(res => {
            if (res && res.status === "ok") {
                const d = res.datos;

                // CPU
                const cpuVal = document.getElementById('cpu-val');
                const cpuBar = document.getElementById('cpu-bar');
                const cpuInfo = document.getElementById('cpu-info');
                if (cpuVal) cpuVal.innerText = d.cpu_percent + '%';
                if (cpuBar) cpuBar.style.width = d.cpu_percent + '%';
                if (cpuInfo) cpuInfo.innerText = d.cpu_info || '';

                // RAM
                const ramVal = document.getElementById('ram-val');
                const ramBar = document.getElementById('ram-bar');
                const ramInfo = document.getElementById('ram-info');
                if (ramVal) ramVal.innerText = d.ram_percent + '%';
                if (ramBar) ramBar.style.width = d.ram_percent + '%';
                if (ramInfo) ramInfo.innerText = d.ram_info;

                // GPU
                const gpuVal = document.getElementById('gpu-val');
                const gpuBar = document.getElementById('gpu-bar');
                const gpuInfo = document.getElementById('gpu-info');
                if (gpuVal) gpuVal.innerText = d.gpu_percent + '%';
                if (gpuBar) gpuBar.style.width = d.gpu_percent + '%';
                if (gpuInfo) gpuInfo.innerText = d.gpu_info;
            }
        })
        .catch(() => {});
}

// Iniciar monitoreo
actualizarTelemetria();
setInterval(actualizarTelemetria, 1000);