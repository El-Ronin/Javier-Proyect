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
                document.getElementById('cpu-val').innerText = d.cpu_percent + '%';
                document.getElementById('cpu-bar').style.width = d.cpu_percent + '%';
                if (document.getElementById('cpu-info')) {
                    document.getElementById('cpu-info').innerText = d.cpu_info || '';
                }

                // RAM
                document.getElementById('ram-val').innerText = d.ram_percent + '%';
                document.getElementById('ram-bar').style.width = d.ram_percent + '%';
                document.getElementById('ram-info').innerText = d.ram_info;

                // GPU
                document.getElementById('gpu-val').innerText = d.gpu_percent + '%';
                document.getElementById('gpu-bar').style.width = d.gpu_percent + '%';
                document.getElementById('gpu-info').innerText = d.gpu_info;
            }
        })
        .catch(() => {});
}

actualizarTelemetria();
setInterval(actualizarTelemetria, 1000);