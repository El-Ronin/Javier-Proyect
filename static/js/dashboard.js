// ============================================================
// J.A.V.I.E.R. Dashboard — Telemetría, Procesos y Layout Interactivo
// ============================================================

const DEFAULT_CARDS = ["telemetry", "media", "processes", "system"];
const STORAGE_KEY_PREFS = "javier_ui_prefs";
const STORAGE_KEY_THEME = "javier_theme";

let uiPrefs = {
    theme: "dark",
    order: [...DEFAULT_CARDS],
    pinned: [],
    collapsed: [],
};

let saveTimer = null;
let criterioOrden = "ram";
let procesosExpandidos = false;

function sanitizarPrefs(raw) {
    const obj = raw && typeof raw === "object" ? raw : {};
    const theme = obj.theme === "light" ? "light" : "dark";

    const cleanList = (arr, fillDefaults) => {
        const out = [];
        if (Array.isArray(arr)) {
            arr.forEach((id) => {
                if (DEFAULT_CARDS.includes(id) && !out.includes(id)) {
                    out.push(id);
                }
            });
        }
        if (fillDefaults) {
            DEFAULT_CARDS.forEach((id) => {
                if (!out.includes(id)) out.push(id);
            });
        }
        return out;
    };

    return {
        theme,
        order: cleanList(obj.order, true),
        pinned: cleanList(obj.pinned, false),
        collapsed: cleanList(obj.collapsed, false),
    };
}

function cargarPrefsLocales() {
    try {
        const savedStr = localStorage.getItem(STORAGE_KEY_PREFS);
        const savedTheme = localStorage.getItem(STORAGE_KEY_THEME);
        const parsed = savedStr ? JSON.parse(savedStr) : {};
        if (!parsed.theme && (savedTheme === "light" || savedTheme === "dark")) {
            parsed.theme = savedTheme;
        }
        uiPrefs = sanitizarPrefs(parsed);
    } catch (e) {
        uiPrefs = sanitizarPrefs({});
    }
}

function guardarPrefs(sincronizarServidor = true) {
    uiPrefs = sanitizarPrefs(uiPrefs);
    try {
        localStorage.setItem(STORAGE_KEY_PREFS, JSON.stringify(uiPrefs));
        localStorage.setItem(STORAGE_KEY_THEME, uiPrefs.theme);
    } catch (e) {}

    if (!sincronizarServidor) return;

    if (saveTimer) clearTimeout(saveTimer);
    saveTimer = setTimeout(() => {
        fetch("/api/ui-prefs", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(uiPrefs),
        }).catch(() => {});
    }, 300);
}

function aplicarTema(theme) {
    const clean = theme === "light" ? "light" : "dark";
    uiPrefs.theme = clean;
    document.documentElement.setAttribute("data-theme", clean);

    const icon = document.getElementById("theme-icon");
    const label = document.getElementById("theme-label");
    if (icon) icon.textContent = clean === "light" ? "🌙" : "☀️";
    if (label) label.textContent = clean === "light" ? "Oscuro" : "Claro";
}

function obtenerOrdenEfectivo() {
    const pinnedOrdered = uiPrefs.order.filter((id) => uiPrefs.pinned.includes(id));
    const regularOrdered = uiPrefs.order.filter((id) => !uiPrefs.pinned.includes(id));
    return [...pinnedOrdered, ...regularOrdered];
}

function aplicarLayout() {
    const grid = document.getElementById("dashboard-grid");
    if (!grid) return;

    const effectiveOrder = obtenerOrdenEfectivo();
    effectiveOrder.forEach((id) => {
        const card = grid.querySelector(`.card[data-card-id="${id}"]`);
        if (!card) return;

        const isPinned = uiPrefs.pinned.includes(id);
        const isCollapsed = uiPrefs.collapsed.includes(id);

        card.classList.toggle("is-pinned", isPinned);
        card.classList.toggle("is-collapsed", isCollapsed);

        const pinBtn = card.querySelector('[data-action="pin"]');
        if (pinBtn) {
            pinBtn.classList.toggle("is-active", isPinned);
            pinBtn.setAttribute("aria-pressed", String(isPinned));
            pinBtn.title = isPinned ? "Desfijar tarjeta" : "Fijar arriba";
        }

        const collapseBtn = card.querySelector('[data-action="collapse"]');
        if (collapseBtn) {
            collapseBtn.textContent = isCollapsed ? "▸" : "▾";
            collapseBtn.setAttribute("aria-expanded", String(!isCollapsed));
        }

        grid.appendChild(card);
    });
}

function moverTarjeta(cardId, direccion) {
    const effective = obtenerOrdenEfectivo();
    const idx = effective.indexOf(cardId);
    if (idx === -1) return;

    const isPinned = uiPrefs.pinned.includes(cardId);
    const targetIdx = idx + direccion;
    if (targetIdx < 0 || targetIdx >= effective.length) return;

    const neighborId = effective[targetIdx];
    const neighborPinned = uiPrefs.pinned.includes(neighborId);

    // Mantiene las fijadas juntas arriba y las no fijadas abajo
    if (isPinned !== neighborPinned) return;

    const a = uiPrefs.order.indexOf(cardId);
    const b = uiPrefs.order.indexOf(neighborId);
    if (a !== -1 && b !== -1) {
        [uiPrefs.order[a], uiPrefs.order[b]] = [uiPrefs.order[b], uiPrefs.order[a]];
        aplicarLayout();
        guardarPrefs(true);
    }
}

function intercambiarTarjetas(dragId, targetId) {
    if (!dragId || !targetId || dragId === targetId) return;

    const dragPinned = uiPrefs.pinned.includes(dragId);
    const targetPinned = uiPrefs.pinned.includes(targetId);

    // Si arrastras una tarjeta sobre una zona fijada/no-fijada, adopta ese grupo
    if (dragPinned !== targetPinned) {
        if (targetPinned) {
            if (!uiPrefs.pinned.includes(dragId)) uiPrefs.pinned.push(dragId);
        } else {
            uiPrefs.pinned = uiPrefs.pinned.filter((id) => id !== dragId);
        }
    }

    const fromIdx = uiPrefs.order.indexOf(dragId);
    const toIdx = uiPrefs.order.indexOf(targetId);
    if (fromIdx === -1 || toIdx === -1) return;

    uiPrefs.order.splice(fromIdx, 1);
    uiPrefs.order.splice(toIdx, 0, dragId);
    aplicarLayout();
}

function inicializarArrastreTarjetas() {
    const grid = document.getElementById("dashboard-grid");
    if (!grid) return;

    let draggingCard = null;
    let currentTarget = null;
    let changed = false;

    const handles = grid.querySelectorAll(".card-drag-handle");
    handles.forEach((handle) => {
        handle.addEventListener("pointerdown", (e) => {
            if (e.button !== undefined && e.button !== 0 && e.pointerType === "mouse") return;
            const card = handle.closest(".card");
            if (!card) return;

            e.preventDefault();
            draggingCard = card;
            changed = false;
            draggingCard.classList.add("is-dragging");
            if (handle.setPointerCapture) {
                try {
                    handle.setPointerCapture(e.pointerId);
                } catch (err) {}
            }
        });

        handle.addEventListener("pointermove", (e) => {
            if (!draggingCard) return;
            const els = document.elementsFromPoint(e.clientX, e.clientY);
            const overCard = els.find(
                (el) => el.classList && el.classList.contains("card") && el !== draggingCard
            );

            if (currentTarget && currentTarget !== overCard) {
                currentTarget.classList.remove("drop-target");
                currentTarget = null;
            }

            if (overCard) {
                currentTarget = overCard;
                currentTarget.classList.add("drop-target");
                const dragId = draggingCard.dataset.cardId;
                const targetId = overCard.dataset.cardId;
                if (dragId && targetId && dragId !== targetId) {
                    intercambiarTarjetas(dragId, targetId);
                    changed = true;
                }
            }
        });

        const finalizarArrastre = () => {
            if (!draggingCard) return;
            draggingCard.classList.remove("is-dragging");
            if (currentTarget) {
                currentTarget.classList.remove("drop-target");
                currentTarget = null;
            }
            draggingCard = null;
            if (changed) {
                guardarPrefs(true);
            }
        };

        handle.addEventListener("pointerup", finalizarArrastre);
        handle.addEventListener("pointercancel", finalizarArrastre);
    });
}

function inicializarControlesInterfaz() {
    // Controles por tarjeta (subir, bajar, fijar, contraer)
    const grid = document.getElementById("dashboard-grid");
    if (grid) {
        grid.addEventListener("click", (e) => {
            const btn = e.target.closest(".btn-card-ctrl");
            if (!btn) return;
            const card = btn.closest(".card");
            if (!card) return;
            const id = card.dataset.cardId;
            const action = btn.dataset.action;

            if (action === "up") {
                moverTarjeta(id, -1);
            } else if (action === "down") {
                moverTarjeta(id, 1);
            } else if (action === "pin") {
                if (uiPrefs.pinned.includes(id)) {
                    uiPrefs.pinned = uiPrefs.pinned.filter((x) => x !== id);
                } else {
                    uiPrefs.pinned.push(id);
                }
                aplicarLayout();
                guardarPrefs(true);
            } else if (action === "collapse") {
                if (uiPrefs.collapsed.includes(id)) {
                    uiPrefs.collapsed = uiPrefs.collapsed.filter((x) => x !== id);
                } else {
                    uiPrefs.collapsed.push(id);
                }
                aplicarLayout();
                guardarPrefs(true);
            }
        });
    }

    // Botón cambiar tema
    const btnTheme = document.getElementById("btn-theme-toggle");
    if (btnTheme) {
        btnTheme.addEventListener("click", () => {
            const next = uiPrefs.theme === "light" ? "dark" : "light";
            aplicarTema(next);
            guardarPrefs(true);
        });
    }

    // Botón restablecer diseño
    const btnReset = document.getElementById("btn-reset-layout");
    if (btnReset) {
        btnReset.addEventListener("click", () => {
            uiPrefs.order = [...DEFAULT_CARDS];
            uiPrefs.pinned = [];
            uiPrefs.collapsed = [];
            aplicarLayout();
            guardarPrefs(true);
            const statusDiv = document.getElementById("status");
            if (statusDiv) statusDiv.innerText = "● Diseño restablecido";
        });
    }

    // Modal de ayuda
    const modal = document.getElementById("help-modal");
    const btnHelp = document.getElementById("btn-help");
    const btnClose1 = document.getElementById("btn-close-help");
    const btnClose2 = document.getElementById("btn-close-help-ok");

    const cerrarModal = () => modal && modal.classList.remove("is-open");
    if (btnHelp && modal) {
        btnHelp.addEventListener("click", () => modal.classList.add("is-open"));
    }
    if (btnClose1) btnClose1.addEventListener("click", cerrarModal);
    if (btnClose2) btnClose2.addEventListener("click", cerrarModal);
    if (modal) {
        modal.addEventListener("click", (e) => {
            if (e.target === modal) cerrarModal();
        });
    }
    document.addEventListener("keydown", (e) => {
        if (e.key === "Escape") cerrarModal();
    });
}

function sincronizarPrefsDesdeServidor() {
    fetch("/api/ui-prefs")
        .then((res) => (res.ok ? res.json() : null))
        .then((data) => {
            if (!data || data.status !== "ok" || !data.prefs) return;
            const localExistia = Boolean(localStorage.getItem(STORAGE_KEY_PREFS));
            // Si este navegador no tenía preferencias propias, hereda las guardadas en el PC
            if (!localExistia) {
                uiPrefs = sanitizarPrefs(data.prefs);
                aplicarTema(uiPrefs.theme);
                aplicarLayout();
                guardarPrefs(false);
            }
        })
        .catch(() => {});
}

// ============================================================
// Acciones de API (Multimedia y Sistema)
// ============================================================

function enviar(ruta) {
    const statusDiv = document.getElementById("status");
    if (statusDiv) {
        statusDiv.innerText = "● Procesando...";
    }

    fetch(ruta)
        .then((res) => {
            if (res.status === 401) {
                window.location.href = "/login";
                return;
            }
            return res.json();
        })
        .then((data) => {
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

// ============================================================
// Telemetría en Tiempo Real
// ============================================================

function actualizarTelemetria() {
    fetch("/api/telemetria")
        .then((res) => {
            if (res.status === 401) return;
            return res.json();
        })
        .then((res) => {
            if (res && res.status === "ok") {
                const d = res.datos;

                const cpuVal = document.getElementById("cpu-val");
                const cpuBar = document.getElementById("cpu-bar");
                const cpuInfo = document.getElementById("cpu-info");
                if (cpuVal) cpuVal.innerText = d.cpu_percent + "%";
                if (cpuBar) cpuBar.style.width = d.cpu_percent + "%";
                if (cpuInfo) cpuInfo.innerText = d.cpu_info ? `(${d.cpu_info})` : "";

                const ramVal = document.getElementById("ram-val");
                const ramBar = document.getElementById("ram-bar");
                const ramInfo = document.getElementById("ram-info");
                if (ramVal) ramVal.innerText = d.ram_percent + "%";
                if (ramBar) ramBar.style.width = d.ram_percent + "%";
                if (ramInfo) ramInfo.innerText = d.ram_info;

                const gpuVal = document.getElementById("gpu-val");
                const gpuBar = document.getElementById("gpu-bar");
                const gpuInfo = document.getElementById("gpu-info");
                if (gpuVal) gpuVal.innerText = d.gpu_percent + "%";
                if (gpuBar) gpuBar.style.width = d.gpu_percent + "%";
                if (gpuInfo) gpuInfo.innerText = d.gpu_info;
            }
        })
        .catch(() => {});
}

// ============================================================
// Gestor de Procesos
// ============================================================

async function actualizarProcesos() {
    const contenedor = document.getElementById("lista-procesos");
    if (!contenedor) return;

    const limite = procesosExpandidos ? 10 : 3;

    try {
        const respuesta = await fetch(`/api/procesos?ordenar=${criterioOrden}&limite=${limite}`);
        if (respuesta.status === 401) return;
        const data = await respuesta.json();

        if (data.status === "ok") {
            contenedor.innerHTML = "";
            data.procesos.forEach((proc) => {
                const item = document.createElement("div");
                item.className = "process-item";

                const badgeInstancias = proc.instancias > 1 ? ` (${proc.instancias})` : "";

                const info = document.createElement("div");
                info.className = "process-info";

                const nameSpan = document.createElement("span");
                nameSpan.className = "process-name";
                nameSpan.textContent = `${proc.nombre}${badgeInstancias}`;

                const statsSpan = document.createElement("span");
                statsSpan.className = "process-stats";
                statsSpan.textContent = `RAM: ${proc.ram_mb} MB | CPU: ${proc.cpu_pct}%`;

                info.appendChild(nameSpan);
                info.appendChild(statsSpan);
                item.appendChild(info);

                if (!proc.protegido) {
                    const killBtn = document.createElement("button");
                    killBtn.type = "button";
                    killBtn.className = "btn-kill";
                    killBtn.textContent = "Cerrar";
                    killBtn.addEventListener("click", () => matarProceso(proc.nombre));
                    item.appendChild(killBtn);
                }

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
        actualizarProcesos();
    }
}

// ============================================================
// Arranque
// ============================================================

document.addEventListener("DOMContentLoaded", () => {
    cargarPrefsLocales();
    aplicarTema(uiPrefs.theme);
    aplicarLayout();
    inicializarControlesInterfaz();
    inicializarArrastreTarjetas();
    sincronizarPrefsDesdeServidor();

    const botonesFiltro = document.querySelectorAll(".btn-filter");
    botonesFiltro.forEach((btn) => {
        btn.addEventListener("click", () => {
            botonesFiltro.forEach((b) => b.classList.remove("active"));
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

    actualizarTelemetria();
    actualizarProcesos();
    setInterval(actualizarTelemetria, 1000);
    setInterval(actualizarProcesos, 3000);
});
