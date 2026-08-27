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

let criterioOrden = 'ram';
let procesosExpandidos = false;

document.addEventListener("DOMContentLoaded", () => {
    const botonesFiltro = document.querySelectorAll(".btn-filter");
    botonesFiltro.forEach(btn => {
        btn.addEventListener("click", () => {
            botonesFiltro.forEach(b => b.classList.remove("active"));
            btn.classList.add("active");
            criterioOrden = btn.dataset.criterio;
            actualizarProcesos();
        });
    });

    const btnToggle = document.getElementById("btn-toggle-procesos");
    if (btnToggle) {
        btnToggle.addEventListener("click", () => {
            procesosExpandidos = !procesosExpandidos;
            btnToggle.innerText = procesosExpandidos ? "Ver menos (Top 3) ▲" : "Ver más (Top 10) ▼";
            actualizarProcesos();
        });
    }

    actualizarProcesos();
    setInterval(actualizarProcesos, 3000);
});

async function actualizarProcesos() {
    const contenedor = document.getElementById("lista-procesos");
    if (!contenedor) return;

    const limite = procesosExpandidos ? 10 : 3;

    try {
        const respuesta = await fetch(`/api/procesos?ordenar=${criterioOrden}&limite=${limite}`);
        const data = await respuesta.json();

        if (data.status === "ok") {
            contenedor.innerHTML = "";
            data.procesos.forEach(proc => {
                const item = document.createElement("div");
                item.className = "process-item";

                const badgeInstancias = proc.instancias > 1 ? ` (${proc.instancias})` : '';

                item.innerHTML = `
                    <div class="process-info">
                        <span class="process-name">${proc.nombre}${badgeInstancias}</span>
                        <span class="process-stats">
                            RAM: ${proc.ram_mb} MB | CPU: ${proc.cpu_pct}% | I/O: ${proc.disco_mb} MB
                        </span>
                    </div>
                    ${!proc.protegido ? `<button class="btn-kill" onclick="matarProceso('${proc.nombre}')">Cerrar</button>` : ''}
                `;
                contenedor.appendChild(item);
            });
        }
    } catch (e) {
        console.error("Error al obtener procesos:", e);
    }
}

async function matarProceso(nombre) {
    if (!confirm(`¿Deseas cerrar la aplicación ${nombre}?`)) return;

    try {
        const res = await fetch(`/api/procesos/matar/${encodeURIComponent(nombre)}`, { method: "POST" });
        if (res.status === 401) {
            window.location.href = "/login";
            return;
        }
        const data = await res.json();
        if (data.status === "ok") {
            actualizarProcesos();
        } else {
            alert(data.detalle || "No se pudo finalizar el proceso.");
        }
    } catch (e) {
        // En caso de corte momentáneo por cierre de proceso web
        actualizarProcesos();
    }
}

// Iniciar monitoreo
actualizarTelemetria();
setInterval(actualizarTelemetria, 1000);