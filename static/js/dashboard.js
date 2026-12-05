// ============================================================
// J.A.V.I.E.R. Dashboard — Fluid Motion, Customization & Live Telemetry
// ============================================================

const HAS_ASSISTANT = Boolean(document.getElementById("assistant-widget"));
const DEFAULT_CARDS = ["telemetry", "media", "processes", "system"];
const VALID_THEMES = ["dark", "light", "system"];
const VALID_ACCENTS = ["cyan", "violet", "emerald", "amber", "rose"];
const VALID_DENSITIES = ["compact", "comfortable", "spacious"];
const VALID_GLASS = ["subtle", "balanced", "vivid"];
const VALID_COLUMNS = ["auto", "1", "2", "3"];
const VALID_MOTION = ["smooth", "reduced"];

const STORAGE_KEY_PREFS = "javier_ui_prefs";
const STORAGE_KEY_THEME = "javier_theme";

const DEFAULT_PREFS = {
    theme: "dark",
    accent: "cyan",
    density: "comfortable",
    glass: "balanced",
    columns: "auto",
    motion: "smooth",
    order: [...DEFAULT_CARDS],
    pinned: [],
    collapsed: [],
    hidden: [],
};

let uiPrefs = { ...DEFAULT_PREFS, order: [...DEFAULT_CARDS] };

let saveTimer = null;
let toastTimer = null;
let themeFallbackTimer = null;
let criterioOrden = "ram";
let procesosExpandidos = false;

const systemLightQuery = window.matchMedia
    ? window.matchMedia("(prefers-color-scheme: light)")
    : null;
const reducedMotionQuery = window.matchMedia
    ? window.matchMedia("(prefers-reduced-motion: reduce)")
    : null;

function motionReducidoActivo() {
    return uiPrefs.motion === "reduced" || Boolean(reducedMotionQuery && reducedMotionQuery.matches);
}

function resolverTemaEfectivo(themePref) {
    if (themePref === "system") {
        return systemLightQuery && systemLightQuery.matches ? "light" : "dark";
    }
    return themePref === "light" ? "light" : "dark";
}

function sanitizarPrefs(raw) {
    const obj = raw && typeof raw === "object" ? raw : {};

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

    const pick = (val, allowed, fallback) => (allowed.includes(val) ? val : fallback);

    return {
        theme: pick(obj.theme, VALID_THEMES, "dark"),
        accent: pick(obj.accent, VALID_ACCENTS, "cyan"),
        density: pick(obj.density, VALID_DENSITIES, "comfortable"),
        glass: pick(obj.glass, VALID_GLASS, "balanced"),
        columns: pick(String(obj.columns || "auto"), VALID_COLUMNS, "auto"),
        motion: pick(obj.motion, VALID_MOTION, "smooth"),
        order: cleanList(obj.order, true),
        pinned: cleanList(obj.pinned, false),
        collapsed: cleanList(obj.collapsed, false),
        hidden: cleanList(obj.hidden, false),
    };
}

function obtenerCsrfToken() {
    return document.querySelector('meta[name="csrf-token"]')?.getAttribute("content") || "";
}

function cargarPrefsLocales() {
    try {
        const savedStr = localStorage.getItem(STORAGE_KEY_PREFS);
        const savedTheme = localStorage.getItem(STORAGE_KEY_THEME);
        const parsed = savedStr ? JSON.parse(savedStr) : {};
        if (!parsed.theme && VALID_THEMES.includes(savedTheme)) {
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
            headers: {
                "Content-Type": "application/json",
                "X-CSRF-Token": obtenerCsrfToken(),
            },
            body: JSON.stringify(uiPrefs),
        }).catch(() => {});
    }, 300);
}

// ============================================================
// Toast Feedback
// ============================================================

function mostrarToast(mensaje, esError = false) {
    const toast = document.getElementById("toast");
    const text = document.getElementById("toast-text");
    if (!toast || !text) return;

    text.textContent = mensaje;
    toast.classList.toggle("is-error", Boolean(esError));
    toast.classList.add("is-visible");

    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
        toast.classList.remove("is-visible");
    }, 2400);
}

// ============================================================
// Apariencia & Transición Circular de Tema (View Transitions API)
// ============================================================

function aplicarTema(themePref) {
    const cleanPref = VALID_THEMES.includes(themePref) ? themePref : "dark";
    uiPrefs.theme = cleanPref;
    const resolved = resolverTemaEfectivo(cleanPref);
    document.documentElement.setAttribute("data-theme", resolved);

    const label = document.getElementById("theme-label");
    if (label) {
        label.textContent = resolved === "light" ? "Oscuro" : "Claro";
    }
    sincronizarControlesPersonalizacion();
}

function transicionarTema(nextThemePref, originEvent) {
    const prevResolved = document.documentElement.getAttribute("data-theme") || "dark";
    const nextResolved = resolverTemaEfectivo(nextThemePref);

    // Si el tema visual efectivo no cambia (ej. de "dark" a "system" cuando el sistema es oscuro)
    if (prevResolved === nextResolved) {
        aplicarTema(nextThemePref);
        return;
    }

    const canViewTransition =
        typeof document.startViewTransition === "function" && !motionReducidoActivo();

    if (!canViewTransition) {
        const root = document.documentElement;
        root.classList.add("theme-transitioning");
        aplicarTema(nextThemePref);
        if (themeFallbackTimer) clearTimeout(themeFallbackTimer);
        themeFallbackTimer = setTimeout(() => {
            root.classList.remove("theme-transitioning");
        }, 480);
        return;
    }

    let x = window.innerWidth / 2;
    let y = 0;
    if (originEvent && typeof originEvent.clientX === "number" && (originEvent.clientX || originEvent.clientY)) {
        x = originEvent.clientX;
        y = originEvent.clientY;
    } else if (originEvent && originEvent.currentTarget && originEvent.currentTarget.getBoundingClientRect) {
        const rect = originEvent.currentTarget.getBoundingClientRect();
        x = rect.left + rect.width / 2;
        y = rect.top + rect.height / 2;
    }

    const maxRadius = Math.hypot(
        Math.max(x, window.innerWidth - x),
        Math.max(y, window.innerHeight - y)
    );

    const transition = document.startViewTransition(() => {
        aplicarTema(nextThemePref);
    });

    transition.ready
        .then(() => {
            document.documentElement.animate(
                {
                    clipPath: [
                        `circle(0px at ${x}px ${y}px)`,
                        `circle(${maxRadius}px at ${x}px ${y}px)`,
                    ],
                },
                {
                    duration: 560,
                    easing: "cubic-bezier(0.22, 1, 0.36, 1)",
                    pseudoElement: "::view-transition-new(root)",
                }
            );
        })
        .catch(() => {});
}

function aplicarApariencia() {
    const root = document.documentElement;
    root.setAttribute("data-accent", uiPrefs.accent);
    root.setAttribute("data-density", uiPrefs.density);
    root.setAttribute("data-glass", uiPrefs.glass);
    root.setAttribute("data-columns", uiPrefs.columns);
    root.setAttribute("data-motion", uiPrefs.motion);
    sincronizarControlesPersonalizacion();
}

function sincronizarControlesPersonalizacion() {
    const drawer = document.getElementById("customize-drawer");
    if (!drawer) return;

    drawer.querySelectorAll("[data-pref-group]").forEach((group) => {
        const key = group.dataset.prefGroup;
        const currentVal = uiPrefs[key];
        group.querySelectorAll("[data-pref-value]").forEach((btn) => {
            const active = btn.dataset.prefValue === String(currentVal);
            btn.classList.toggle("is-active", active);
            btn.setAttribute("aria-pressed", String(active));
        });
    });

    drawer.querySelectorAll("[data-card-toggle]").forEach((input) => {
        const cardId = input.dataset.cardToggle;
        input.checked = !uiPrefs.hidden.includes(cardId);
    });
}

// ============================================================
// Layout Interactivo con Animación FLIP
// ============================================================

function obtenerOrdenEfectivo() {
    const pinnedOrdered = uiPrefs.order.filter((id) => uiPrefs.pinned.includes(id));
    const regularOrdered = uiPrefs.order.filter((id) => !uiPrefs.pinned.includes(id));
    return [...pinnedOrdered, ...regularOrdered];
}

function aplicarLayout(opciones = {}) {
    const animate = Boolean(opciones.animate) && !motionReducidoActivo();
    const grid = document.getElementById("dashboard-grid");
    if (!grid) return;

    const cards = Array.from(grid.querySelectorAll(".card"));
    const prevRects = new Map();

    if (animate) {
        cards.forEach((card) => {
            if (!card.classList.contains("is-hidden")) {
                prevRects.set(card, card.getBoundingClientRect());
            }
        });
    }

    const effectiveOrder = obtenerOrdenEfectivo();
    let visibleCount = 0;

    effectiveOrder.forEach((id) => {
        const card = grid.querySelector(`.card[data-card-id="${id}"]`);
        if (!card) return;

        const isPinned = uiPrefs.pinned.includes(id);
        const isCollapsed = uiPrefs.collapsed.includes(id);
        const isHidden = uiPrefs.hidden.includes(id);

        if (!isHidden) visibleCount += 1;

        card.classList.toggle("is-pinned", isPinned);
        card.classList.toggle("is-collapsed", isCollapsed);
        card.classList.toggle("is-hidden", isHidden);

        const pinBtn = card.querySelector('[data-action="pin"]');
        if (pinBtn) {
            pinBtn.classList.toggle("is-active", isPinned);
            pinBtn.setAttribute("aria-pressed", String(isPinned));
            pinBtn.title = isPinned ? "Desfijar tarjeta" : "Fijar arriba";
        }

        const collapseBtn = card.querySelector('[data-action="collapse"]');
        if (collapseBtn) {
            collapseBtn.setAttribute("aria-expanded", String(!isCollapsed));
        }

        grid.appendChild(card);
    });

    const emptyState = document.getElementById("empty-dashboard");
    if (emptyState) {
        grid.appendChild(emptyState);
        emptyState.classList.toggle("is-visible", visibleCount === 0);
    }

    if (animate) {
        cards.forEach((card) => {
            if (card.classList.contains("is-hidden") || card.classList.contains("is-dragging")) {
                return;
            }
            const prev = prevRects.get(card);
            if (!prev) return;
            const next = card.getBoundingClientRect();
            const dx = prev.left - next.left;
            const dy = prev.top - next.top;
            if (Math.abs(dx) < 0.5 && Math.abs(dy) < 0.5) return;

            card.style.transition = "none";
            card.style.transform = `translate3d(${dx}px, ${dy}px, 0)`;

            requestAnimationFrame(() => {
                card.getBoundingClientRect();
                card.style.transition = "transform 0.38s cubic-bezier(0.22, 1, 0.36, 1)";
                card.style.transform = "";

                const cleanup = () => {
                    card.style.transition = "";
                    card.style.transform = "";
                    card.removeEventListener("transitionend", cleanup);
                };
                card.addEventListener("transitionend", cleanup);
                setTimeout(cleanup, 420);
            });
        });
    }
}

function moverTarjeta(cardId, direccion) {
    const effective = obtenerOrdenEfectivo().filter((id) => !uiPrefs.hidden.includes(id));
    const idx = effective.indexOf(cardId);
    if (idx === -1) return;

    const isPinned = uiPrefs.pinned.includes(cardId);
    const targetIdx = idx + direccion;
    if (targetIdx < 0 || targetIdx >= effective.length) return;

    const neighborId = effective[targetIdx];
    const neighborPinned = uiPrefs.pinned.includes(neighborId);

    if (isPinned !== neighborPinned) return;

    const a = uiPrefs.order.indexOf(cardId);
    const b = uiPrefs.order.indexOf(neighborId);
    if (a !== -1 && b !== -1) {
        [uiPrefs.order[a], uiPrefs.order[b]] = [uiPrefs.order[b], uiPrefs.order[a]];
        aplicarLayout({ animate: true });
        guardarPrefs(true);
    }
}

function intercambiarTarjetas(dragId, targetId) {
    if (!dragId || !targetId || dragId === targetId) return;

    const dragPinned = uiPrefs.pinned.includes(dragId);
    const targetPinned = uiPrefs.pinned.includes(targetId);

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
    aplicarLayout({ animate: true });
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
                mostrarToast("Orden guardado");
            }
        };

        handle.addEventListener("pointerup", finalizarArrastre);
        handle.addEventListener("pointercancel", finalizarArrastre);
    });
}

// ============================================================
// Controles de Interfaz, Drawer de Personalización y Modal
// ============================================================

function inicializarControlesInterfaz() {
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
                const pinned = uiPrefs.pinned.includes(id);
                if (pinned) {
                    uiPrefs.pinned = uiPrefs.pinned.filter((x) => x !== id);
                } else {
                    uiPrefs.pinned.push(id);
                }
                aplicarLayout({ animate: true });
                guardarPrefs(true);
                mostrarToast(pinned ? "Tarjeta desfijada" : "Tarjeta fijada arriba");
            } else if (action === "collapse") {
                if (uiPrefs.collapsed.includes(id)) {
                    uiPrefs.collapsed = uiPrefs.collapsed.filter((x) => x !== id);
                } else {
                    uiPrefs.collapsed.push(id);
                }
                aplicarLayout({ animate: false });
                guardarPrefs(true);
            }
        });
    }

    // Botón rápido de tema en la barra superior
    const btnTheme = document.getElementById("btn-theme-toggle");
    if (btnTheme) {
        btnTheme.addEventListener("click", (e) => {
            const currentResolved = document.documentElement.getAttribute("data-theme") || "dark";
            const next = currentResolved === "light" ? "dark" : "light";
            transicionarTema(next, e);
            guardarPrefs(true);
        });
    }

    // Escuchar cambios de tema del SO cuando el modo es "system"
    if (systemLightQuery && systemLightQuery.addEventListener) {
        systemLightQuery.addEventListener("change", () => {
            if (uiPrefs.theme === "system") {
                aplicarTema("system");
            }
        });
    }

    // Drawer de Personalización
    const drawer = document.getElementById("customize-drawer");
    const backdrop = document.getElementById("customize-backdrop");
    const btnCustomize = document.getElementById("btn-customize");
    const btnEmptyCustomize = document.getElementById("btn-empty-customize");
    const btnCloseCustomize = document.getElementById("btn-close-customize");
    const btnDoneCustomize = document.getElementById("btn-done-customize");
    const btnResetAll = document.getElementById("btn-reset-all");

    const abrirDrawer = () => {
        if (!drawer || !backdrop) return;
        sincronizarControlesPersonalizacion();
        drawer.classList.add("is-open");
        backdrop.classList.add("is-open");
        if (btnCustomize) btnCustomize.classList.add("is-active");
    };

    const cerrarDrawer = () => {
        if (!drawer || !backdrop) return;
        drawer.classList.remove("is-open");
        backdrop.classList.remove("is-open");
        if (btnCustomize) btnCustomize.classList.remove("is-active");
    };

    if (btnCustomize) btnCustomize.addEventListener("click", abrirDrawer);
    if (btnEmptyCustomize) btnEmptyCustomize.addEventListener("click", abrirDrawer);
    if (btnCloseCustomize) btnCloseCustomize.addEventListener("click", cerrarDrawer);
    if (btnDoneCustomize) btnDoneCustomize.addEventListener("click", cerrarDrawer);
    if (backdrop) backdrop.addEventListener("click", cerrarDrawer);

    if (drawer) {
        drawer.addEventListener("click", (e) => {
            const btn = e.target.closest("[data-pref-value]");
            if (!btn) return;
            const group = btn.closest("[data-pref-group]");
            if (!group) return;
            const key = group.dataset.prefGroup;
            const val = btn.dataset.prefValue;

            if (key === "theme") {
                transicionarTema(val, e);
                guardarPrefs(true);
            } else if (key in uiPrefs) {
                uiPrefs[key] = val;
                aplicarApariencia();
                if (key === "columns") {
                    aplicarLayout({ animate: true });
                }
                guardarPrefs(true);
            }
        });

        drawer.addEventListener("change", (e) => {
            const toggle = e.target.closest("[data-card-toggle]");
            if (!toggle) return;
            const cardId = toggle.dataset.cardToggle;
            if (toggle.checked) {
                uiPrefs.hidden = uiPrefs.hidden.filter((id) => id !== cardId);
            } else if (!uiPrefs.hidden.includes(cardId)) {
                uiPrefs.hidden.push(cardId);
            }
            aplicarLayout({ animate: true });
            guardarPrefs(true);
        });
    }

    if (btnResetAll) {
        btnResetAll.addEventListener("click", (e) => {
            uiPrefs = sanitizarPrefs(DEFAULT_PREFS);
            transicionarTema(uiPrefs.theme, e);
            aplicarApariencia();
            aplicarLayout({ animate: true });
            guardarPrefs(true);
            mostrarToast("Personalización restablecida");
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
        if (e.key === "Escape") {
            cerrarModal();
            cerrarDrawer();
            cerrarAsistenteWidget();
        }
    });

    // Botón de cerrar sesión (POST con CSRF)
    const btnLogout = document.getElementById("btn-logout");
    if (btnLogout) {
        btnLogout.addEventListener("click", () => {
            fetch("/logout", {
                method: "POST",
                headers: { "X-CSRF-Token": obtenerCsrfToken() },
            }).finally(() => {
                window.location.href = "/login";
            });
        });
    }

    // Elevación sutil de la topbar al hacer scroll
    const topbar = document.getElementById("topbar");
    if (topbar) {
        const onScroll = () => {
            topbar.classList.toggle("is-scrolled", window.scrollY > 8);
        };
        window.addEventListener("scroll", onScroll, { passive: true });
        onScroll();
    }
}

function sincronizarPrefsDesdeServidor() {
    fetch("/api/ui-prefs")
        .then((res) => (res.ok ? res.json() : null))
        .then((data) => {
            if (!data || data.status !== "ok" || !data.prefs) return;
            const localExistia = Boolean(localStorage.getItem(STORAGE_KEY_PREFS));
            if (!localExistia) {
                uiPrefs = sanitizarPrefs(data.prefs);
                aplicarTema(uiPrefs.theme);
                aplicarApariencia();
                aplicarLayout({ animate: false });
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

    fetch(ruta, {
        method: "POST",
        headers: { "X-CSRF-Token": obtenerCsrfToken() },
    })
        .then((res) => {
            if (res.status === 401) {
                window.location.href = "/login";
                return null;
            }
            if (res.status === 403) {
                if (statusDiv) {
                    statusDiv.innerText = "● Sesión CSRF inválida — recarga la página";
                }
                mostrarToast("Token de seguridad expirado. Recarga la página.", true);
                return null;
            }
            return res.json();
        })
        .then((data) => {
            if (!data) return;
            const msg = data.detalle || data.status || "Completado";
            if (statusDiv) statusDiv.innerText = "● " + msg;
            mostrarToast(msg, data.status === "error");
        })
        .catch(() => {
            if (statusDiv) {
                statusDiv.innerText = "● Error de conexión con el host";
            }
            mostrarToast("Error de conexión con el host", true);
        });
}

// ============================================================
// Telemetría en Tiempo Real
// ============================================================

function actualizarBarra(barEl, valEl, pct) {
    const num = Math.max(0, Math.min(100, Number(pct) || 0));
    if (valEl) valEl.textContent = `${num}%`;
    if (barEl) {
        barEl.style.width = `${num}%`;
        barEl.classList.toggle("is-warn", num >= 75 && num < 90);
        barEl.classList.toggle("is-high", num >= 90);
    }
}

function actualizarTelemetria() {
    fetch("/api/telemetria")
        .then((res) => {
            if (res.status === 401) return null;
            return res.json();
        })
        .then((res) => {
            if (res && res.status === "ok") {
                const d = res.datos;

                actualizarBarra(
                    document.getElementById("cpu-bar"),
                    document.getElementById("cpu-val"),
                    d.cpu_percent
                );
                const cpuInfo = document.getElementById("cpu-info");
                if (cpuInfo) cpuInfo.textContent = d.cpu_info ? `(${d.cpu_info})` : "";

                actualizarBarra(
                    document.getElementById("ram-bar"),
                    document.getElementById("ram-val"),
                    d.ram_percent
                );
                const ramInfo = document.getElementById("ram-info");
                if (ramInfo) ramInfo.textContent = d.ram_info || "";

                actualizarBarra(
                    document.getElementById("gpu-bar"),
                    document.getElementById("gpu-val"),
                    d.gpu_percent
                );
                const gpuInfo = document.getElementById("gpu-info");
                if (gpuInfo) gpuInfo.textContent = d.gpu_info || "";
            }
        })
        .catch(() => {});
}

// ============================================================
// Gestor de Procesos (Actualización in-place sin parpadeo)
// ============================================================

function crearElementoProceso(proc) {
    const item = document.createElement("div");
    item.className = "process-item";
    item.dataset.procKey = proc.nombre;

    const info = document.createElement("div");
    info.className = "process-info";

    const nameSpan = document.createElement("span");
    nameSpan.className = "process-name";

    const statsSpan = document.createElement("span");
    statsSpan.className = "process-stats";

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

    return item;
}

function actualizarContenidoProceso(item, proc) {
    const badgeInstancias = proc.instancias > 1 ? ` (${proc.instancias})` : "";
    const nameEl = item.querySelector(".process-name");
    const statsEl = item.querySelector(".process-stats");
    const nextName = `${proc.nombre}${badgeInstancias}`;
    const nextStats = `RAM: ${proc.ram_mb} MB | CPU: ${proc.cpu_pct}%`;

    if (nameEl && nameEl.textContent !== nextName) nameEl.textContent = nextName;
    if (statsEl && statsEl.textContent !== nextStats) statsEl.textContent = nextStats;
}

async function actualizarProcesos() {
    const contenedor = document.getElementById("lista-procesos");
    if (!contenedor) return;

    const limite = procesosExpandidos ? 10 : 3;

    try {
        const respuesta = await fetch(`/api/procesos?ordenar=${criterioOrden}&limite=${limite}`);
        if (respuesta.status === 401) return;
        const data = await respuesta.json();

        if (data.status === "ok" && Array.isArray(data.procesos)) {
            const existingMap = new Map();
            contenedor.querySelectorAll(".process-item[data-proc-key]").forEach((el) => {
                existingMap.set(el.dataset.procKey, el);
            });

            // Limpia el texto inicial "Cargando procesos..."
            const emptyMsg = contenedor.querySelector(".process-empty");
            if (emptyMsg && data.procesos.length > 0) emptyMsg.remove();

            const activeKeys = new Set();
            data.procesos.forEach((proc, idx) => {
                activeKeys.add(proc.nombre);
                let item = existingMap.get(proc.nombre);
                if (!item) {
                    item = crearElementoProceso(proc);
                }
                actualizarContenidoProceso(item, proc);

                const currentAtIdx = contenedor.children[idx];
                if (currentAtIdx !== item) {
                    contenedor.insertBefore(item, currentAtIdx || null);
                }
            });

            existingMap.forEach((el, key) => {
                if (!activeKeys.has(key)) el.remove();
            });
        }
    } catch (e) {
        console.error("Error al obtener procesos:", e);
    }
}

async function matarProceso(nombre) {
    if (!confirm(`¿Deseas cerrar la aplicación ${nombre}?`)) return;

    try {
        const res = await fetch(`/api/procesos/matar/${encodeURIComponent(nombre)}`, {
            method: "POST",
            headers: { "X-CSRF-Token": obtenerCsrfToken() },
        });
        if (res.status === 401) {
            window.location.href = "/login";
            return;
        }
        if (res.status === 403) {
            mostrarToast("Token de seguridad expirado. Recarga la página.", true);
            return;
        }
        const data = await res.json();
        if (data.status === "ok") {
            mostrarToast(`Proceso ${nombre} cerrado`);
            actualizarProcesos();
        } else {
            mostrarToast(data.detalle || "No se pudo finalizar el proceso.", true);
        }
    } catch (e) {
        actualizarProcesos();
    }
}

// ============================================================
// Asistente J.A.V.I.E.R. (Chat, Archivos y Apagado Programado)
// ============================================================

let chatBusy = false;

function actualizarBannerApagado(apagado) {
    const banner = document.getElementById("shutdown-banner");
    const txt = document.getElementById("shutdown-banner-text");
    if (!banner || !txt) return;

    if (!apagado || !apagado.activo) {
        banner.classList.add("is-hidden");
        return;
    }

    const segs = Math.max(0, Number(apagado.segundos_restantes || 0));
    const mins = Math.max(1, Math.ceil(segs / 60));
    const verbo =
        apagado.accion === "reiniciar"
            ? "Reinicio"
            : apagado.accion === "suspender"
            ? "Suspensión"
            : "Apagado";
    txt.textContent = `⏱ ${verbo} programado a las ${apagado.hora_objetivo_texto || "--:--"} (~${mins} min)`;
    banner.classList.remove("is-hidden");
}

function actualizarEstadoAsistente() {
    fetch("/api/asistente/estado")
        .then((res) => {
            if (res.status === 401) return null;
            return res.json();
        })
        .then((data) => {
            if (!data || data.status !== "ok" || !data.asistente) return;
            const a = data.asistente;
            const badge = document.getElementById("assistant-engine-badge");
            if (badge) {
                badge.textContent = a.engine_label || "Asistente";
                badge.classList.toggle("is-ready", Boolean(a.ready));
            }
            const isLocal = a.modo === "local";
            const runningLocal = Boolean(isLocal && a.local && a.local.running_model);

            const fabDot = document.getElementById("assistant-fab-dot");
            if (fabDot) {
                fabDot.classList.toggle("is-awake", runningLocal);
                fabDot.classList.toggle("is-ready", !runningLocal && Boolean(a.ready));
            }

            const ramBar = document.getElementById("assistant-ram-bar");
            const ramDot = document.getElementById("assistant-ram-dot");
            const ramText = document.getElementById("assistant-ram-text");
            if (ramBar) {
                ramBar.classList.toggle("is-hidden", !isLocal);
            }
            if (ramDot) {
                ramDot.classList.toggle("is-loaded", runningLocal);
            }
            if (ramText) {
                ramText.textContent = runningLocal
                    ? `Modelo en RAM (${a.local.running_model})`
                    : "En reposo · 0 MB RAM";
            }

            const sleepBtn = document.getElementById("btn-chat-sleep");
            if (sleepBtn) {
                sleepBtn.disabled = !runningLocal;
                sleepBtn.textContent = runningLocal ? "Liberar RAM" : "RAM libre";
            }

            const topbarRamBtn = document.getElementById("btn-topbar-free-ram");
            if (topbarRamBtn) {
                topbarRamBtn.classList.toggle("is-hidden", !runningLocal);
                topbarRamBtn.disabled = !runningLocal;
            }

            actualizarBannerApagado(a.apagado_programado);
        })
        .catch(() => {});
}

function cancelarApagadoProgramadoUI() {
    fetch("/api/sistema/cancelar-apagado", {
        method: "POST",
        headers: { "X-CSRF-Token": obtenerCsrfToken() },
    })
        .then((res) => {
            if (res.status === 401) {
                window.location.href = "/login";
                return null;
            }
            return res.json();
        })
        .then((data) => {
            if (!data) return;
            mostrarToast(data.detalle || "Apagado cancelado", data.status === "error");
            actualizarBannerApagado(data.apagado_programado);
        })
        .catch(() => mostrarToast("Error al cancelar apagado", true));
}

function agregarMensajeChat(role, texto, attachments = [], actions = []) {
    const container = document.getElementById("chat-messages");
    if (!container) return null;

    const wrap = document.createElement("div");
    wrap.className = `chat-msg ${role === "user" ? "chat-msg-user" : "chat-msg-assistant"}`;

    const bubble = document.createElement("div");
    bubble.className = "chat-bubble";
    bubble.textContent = texto;
    wrap.appendChild(bubble);

    if (Array.isArray(attachments) && attachments.length > 0) {
        const list = document.createElement("div");
        list.className = "chat-attachments";
        attachments.forEach((att) => {
            const card = document.createElement("a");
            card.className = "chat-file-card";
            card.href = att.url;
            card.setAttribute("download", att.nombre || "archivo");

            const metaWrap = document.createElement("div");
            metaWrap.className = "chat-file-meta";

            const nameEl = document.createElement("span");
            nameEl.className = "chat-file-name";
            nameEl.textContent = att.nombre || "Archivo";

            const subEl = document.createElement("span");
            subEl.className = "chat-file-sub";
            const parts = [att.carpeta, att.tamano_texto].filter(Boolean);
            subEl.textContent = parts.join(" · ");

            metaWrap.appendChild(nameEl);
            metaWrap.appendChild(subEl);

            const dlPill = document.createElement("span");
            dlPill.className = "chat-file-dl";
            dlPill.textContent = "Descargar";

            card.appendChild(metaWrap);
            card.appendChild(dlPill);
            list.appendChild(card);
        });
        wrap.appendChild(list);
    }

    if (Array.isArray(actions) && actions.length > 0) {
        const actRow = document.createElement("div");
        actRow.className = "chat-actions";
        actions.forEach((act) => {
            if (act.type === "cancel_shutdown") {
                const btn = document.createElement("button");
                btn.type = "button";
                btn.className = "btn-cancel-shutdown";
                btn.textContent = act.label || "Cancelar apagado";
                btn.addEventListener("click", cancelarApagadoProgramadoUI);
                actRow.appendChild(btn);
            } else if (act.type === "confirm_action" && act.token) {
                const card = document.createElement("div");
                card.className = "chat-confirm-card";

                const titleEl = document.createElement("div");
                titleEl.className = "chat-confirm-title";
                titleEl.textContent = act.title || "¿Confirmar acción?";
                card.appendChild(titleEl);

                if (act.detail) {
                    const detailEl = document.createElement("div");
                    detailEl.className = "chat-confirm-detail";
                    detailEl.textContent = act.detail;
                    card.appendChild(detailEl);
                }

                const btnRow = document.createElement("div");
                btnRow.className = "chat-confirm-buttons";

                const statusEl = document.createElement("span");
                statusEl.className = "chat-confirm-status";

                const btnConfirm = document.createElement("button");
                btnConfirm.type = "button";
                btnConfirm.className = "btn-confirm-yes";
                btnConfirm.textContent = act.confirm_label || "Confirmar";

                const btnCancel = document.createElement("button");
                btnCancel.type = "button";
                btnCancel.className = "btn-confirm-no";
                btnCancel.textContent = act.cancel_label || "Cancelar";

                const resolver = async (decision) => {
                    btnConfirm.disabled = true;
                    btnCancel.disabled = true;
                    try {
                        const res = await fetch("/api/asistente/confirmar", {
                            method: "POST",
                            headers: {
                                "Content-Type": "application/json",
                                "X-CSRF-Token": obtenerCsrfToken(),
                            },
                            body: JSON.stringify({ token: act.token, decision }),
                        });
                        if (res.status === 401) {
                            window.location.href = "/login";
                            return;
                        }
                        const data = await res.json();
                        const msg = data.detalle || (decision === "confirm" ? "Ejecutado" : "Cancelado");
                        statusEl.textContent = (data.status === "ok" ? "✓ " : "✕ ") + msg;
                        statusEl.classList.add(data.status === "ok" ? "is-ok" : "is-err");
                        mostrarToast(msg, data.status !== "ok");
                        if (data.executed && data.kind === "close_app") {
                            actualizarProcesos();
                        }
                    } catch (e) {
                        statusEl.textContent = "✕ Error de conexión";
                        statusEl.classList.add("is-err");
                    }
                };

                btnConfirm.addEventListener("click", () => resolver("confirm"));
                btnCancel.addEventListener("click", () => resolver("cancel"));

                btnRow.appendChild(btnConfirm);
                btnRow.appendChild(btnCancel);
                card.appendChild(btnRow);
                card.appendChild(statusEl);
                actRow.appendChild(card);
            }
        });
        if (actRow.children.length > 0) {
            wrap.appendChild(actRow);
        }
    }

    container.appendChild(wrap);
    container.scrollTop = container.scrollHeight;
    return wrap;
}

function crearIndicadorEscribiendo() {
    const container = document.getElementById("chat-messages");
    if (!container) return null;

    const wrap = document.createElement("div");
    wrap.className = "chat-msg chat-msg-assistant chat-msg-typing";

    const bubble = document.createElement("div");
    bubble.className = "chat-bubble typing-dots";
    for (let i = 0; i < 3; i += 1) {
        const dot = document.createElement("span");
        bubble.appendChild(dot);
    }
    wrap.appendChild(bubble);
    container.appendChild(wrap);
    container.scrollTop = container.scrollHeight;
    return wrap;
}

async function enviarMensajeChat(mensajeTexto) {
    const clean = (mensajeTexto || "").trim();
    if (!clean || chatBusy) return;

    const input = document.getElementById("chat-input");
    const sendBtn = document.getElementById("btn-chat-send");
    chatBusy = true;
    if (sendBtn) sendBtn.disabled = true;
    if (input) input.value = "";

    agregarMensajeChat("user", clean);
    const typingEl = crearIndicadorEscribiendo();

    try {
        const res = await fetch("/api/asistente/chat", {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-CSRF-Token": obtenerCsrfToken(),
            },
            body: JSON.stringify({ mensaje: clean }),
        });

        if (typingEl) typingEl.remove();

        if (res.status === 401) {
            window.location.href = "/login";
            return;
        }
        if (res.status === 403) {
            mostrarToast("Token de seguridad expirado. Recarga la página.", true);
            agregarMensajeChat("assistant", "Tu sesión expiró. Recarga la página para continuar.");
            return;
        }

        const data = await res.json();
        agregarMensajeChat(
            "assistant",
            data.reply || "No obtuve respuesta.",
            data.attachments || [],
            data.actions || []
        );
        if (data.apagado_programado) {
            actualizarBannerApagado(data.apagado_programado);
        }
        if (Array.isArray(data.tools_used) && data.tools_used.includes("cerrar_aplicacion")) {
            actualizarProcesos();
        }
        actualizarEstadoAsistente();
    } catch (e) {
        if (typingEl) typingEl.remove();
        agregarMensajeChat("assistant", "Error de conexión con J.A.V.I.E.R.");
    } finally {
        chatBusy = false;
        if (sendBtn) sendBtn.disabled = false;
        if (input) input.focus();
    }
}

function abrirAsistenteWidget() {
    const widget = document.getElementById("assistant-widget");
    const fab = document.getElementById("assistant-fab");
    if (!widget || !fab) return;
    widget.classList.add("is-open");
    widget.setAttribute("aria-hidden", "false");
    fab.classList.add("is-open");
    fab.setAttribute("aria-expanded", "true");
    const input = document.getElementById("chat-input");
    if (input) setTimeout(() => input.focus(), 80);
}

function cerrarAsistenteWidget() {
    const widget = document.getElementById("assistant-widget");
    const fab = document.getElementById("assistant-fab");
    if (!widget || !fab) return;
    widget.classList.remove("is-open");
    widget.setAttribute("aria-hidden", "true");
    fab.classList.remove("is-open");
    fab.setAttribute("aria-expanded", "false");
}

function alternarAsistenteWidget() {
    const widget = document.getElementById("assistant-widget");
    if (!widget) return;
    if (widget.classList.contains("is-open")) {
        cerrarAsistenteWidget();
    } else {
        abrirAsistenteWidget();
    }
}

function liberarMemoriaModeloIA() {
    fetch("/api/asistente/dormir", {
        method: "POST",
        headers: { "X-CSRF-Token": obtenerCsrfToken() },
    })
        .then((res) => {
            if (res.status === 401) {
                window.location.href = "/login";
                return null;
            }
            return res.json();
        })
        .then((data) => {
            if (!data) return;
            mostrarToast(data.detalle || "Memoria del modelo liberada (0 MB RAM)");
            actualizarEstadoAsistente();
        })
        .catch(() => mostrarToast("No se pudo liberar la memoria del modelo", true));
}

function inicializarAsistenteChat() {
    if (!HAS_ASSISTANT) return;
    const fab = document.getElementById("assistant-fab");
    const closeBtn = document.getElementById("btn-chat-close");
    const form = document.getElementById("chat-form");
    const input = document.getElementById("chat-input");
    const clearBtn = document.getElementById("btn-chat-clear");
    const sleepBtn = document.getElementById("btn-chat-sleep");
    const topbarRamBtn = document.getElementById("btn-topbar-free-ram");
    const cancelShutBtn = document.getElementById("btn-cancel-shutdown");
    const chipsWrap = document.getElementById("chat-suggestions");

    if (fab) {
        fab.addEventListener("click", alternarAsistenteWidget);
    }
    if (closeBtn) {
        closeBtn.addEventListener("click", cerrarAsistenteWidget);
    }

    if (form && input) {
        form.addEventListener("submit", (e) => {
            e.preventDefault();
            enviarMensajeChat(input.value);
        });
    }

    if (chipsWrap) {
        chipsWrap.addEventListener("click", (e) => {
            const chip = e.target.closest(".chat-chip[data-prompt]");
            if (!chip) return;
            enviarMensajeChat(chip.dataset.prompt);
        });
    }

    if (clearBtn) {
        clearBtn.addEventListener("click", () => {
            fetch("/api/asistente/limpiar", {
                method: "POST",
                headers: { "X-CSRF-Token": obtenerCsrfToken() },
            })
                .then(() => {
                    const container = document.getElementById("chat-messages");
                    if (container) {
                        container.innerHTML = "";
                        agregarMensajeChat(
                            "assistant",
                            "Conversación reiniciada. ¿Qué necesitas que haga en tu PC?"
                        );
                    }
                    mostrarToast("Chat limpiado");
                })
                .catch(() => {});
        });
    }

    if (sleepBtn) {
        sleepBtn.addEventListener("click", liberarMemoriaModeloIA);
    }
    if (topbarRamBtn) {
        topbarRamBtn.addEventListener("click", liberarMemoriaModeloIA);
    }

    if (cancelShutBtn) {
        cancelShutBtn.addEventListener("click", cancelarApagadoProgramadoUI);
    }

    actualizarEstadoAsistente();
    setInterval(actualizarEstadoAsistente, 5000);
}

// ============================================================
// Arranque
// ============================================================

document.addEventListener("DOMContentLoaded", () => {
    cargarPrefsLocales();
    aplicarTema(uiPrefs.theme);
    aplicarApariencia();
    aplicarLayout({ animate: false });
    inicializarControlesInterfaz();
    inicializarArrastreTarjetas();
    inicializarAsistenteChat();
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
            btnToggle.textContent = procesosExpandidos ? "Ver menos (Top 3) ▴" : "Ver más (Top 10) ▾";
            actualizarProcesos();
        });
    }

    actualizarTelemetria();
    actualizarProcesos();
    setInterval(actualizarTelemetria, 1000);
    setInterval(actualizarProcesos, 3000);
});
