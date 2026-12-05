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

    let candidateCard = null;
    let candidateHandle = null;
    let draggingCard = null;
    let activePointerId = null;
    let startX = 0;
    let startY = 0;
    let baseOffsetX = 0;
    let baseOffsetY = 0;
    let currentTarget = null;
    let changed = false;
    let lastSwapAt = 0;

    const applyDragTransform = (clientX, clientY) => {
        if (!draggingCard) return;
        const dx = clientX - startX + baseOffsetX;
        const dy = clientY - startY + baseOffsetY;
        const scale = motionReducidoActivo() ? 1 : 1.02;
        draggingCard.style.transform = `translate3d(${dx}px, ${dy}px, 0) scale(${scale})`;
    };

    const handles = grid.querySelectorAll(".card-drag-handle");
    handles.forEach((handle) => {
        handle.addEventListener("pointerdown", (e) => {
            if (e.button !== undefined && e.button !== 0 && e.pointerType === "mouse") return;
            const card = handle.closest(".card");
            if (!card) return;

            e.preventDefault();
            candidateCard = card;
            candidateHandle = handle;
            activePointerId = e.pointerId;
            startX = e.clientX;
            startY = e.clientY;
            baseOffsetX = 0;
            baseOffsetY = 0;
            changed = false;
            draggingCard = null;

            if (handle.setPointerCapture) {
                try {
                    handle.setPointerCapture(e.pointerId);
                } catch (err) {}
            }
        });

        handle.addEventListener("pointermove", (e) => {
            if (!candidateCard || e.pointerId !== activePointerId) return;

            const dist = Math.hypot(e.clientX - startX, e.clientY - startY);
            if (!draggingCard) {
                if (dist < 4) return;
                draggingCard = candidateCard;
                draggingCard.classList.remove("is-settling");
                draggingCard.classList.add("is-dragging");
            }

            applyDragTransform(e.clientX, e.clientY);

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

                const now = performance.now();
                const dragId = draggingCard.dataset.cardId;
                const targetId = overCard.dataset.cardId;
                if (dragId && targetId && dragId !== targetId && now - lastSwapAt > 140) {
                    const beforeRect = draggingCard.getBoundingClientRect();
                    intercambiarTarjetas(dragId, targetId);
                    const afterRect = draggingCard.getBoundingClientRect();
                    baseOffsetX += beforeRect.left - afterRect.left;
                    baseOffsetY += beforeRect.top - afterRect.top;
                    applyDragTransform(e.clientX, e.clientY);
                    lastSwapAt = now;
                    changed = true;
                    if (navigator.vibrate) {
                        try { navigator.vibrate(10); } catch (err) {}
                    }
                }
            }
        });

        const finalizarArrastre = (e) => {
            if (!candidateCard || (e && activePointerId !== null && e.pointerId !== activePointerId)) return;

            if (candidateHandle && candidateHandle.releasePointerCapture && activePointerId !== null) {
                try {
                    candidateHandle.releasePointerCapture(activePointerId);
                } catch (err) {}
            }

            if (currentTarget) {
                currentTarget.classList.remove("drop-target");
                currentTarget = null;
            }

            if (draggingCard) {
                const settlingCard = draggingCard;
                settlingCard.classList.remove("is-dragging");
                if (!motionReducidoActivo()) {
                    settlingCard.classList.add("is-settling");
                    requestAnimationFrame(() => {
                        settlingCard.style.transform = "";
                    });
                    const cleanupSettle = () => {
                        settlingCard.classList.remove("is-settling");
                        settlingCard.style.transform = "";
                        settlingCard.removeEventListener("transitionend", cleanupSettle);
                    };
                    settlingCard.addEventListener("transitionend", cleanupSettle);
                    setTimeout(cleanupSettle, 400);
                } else {
                    settlingCard.style.transform = "";
                }
            }

            if (changed) {
                guardarPrefs(true);
                mostrarToast("Orden guardado");
            }

            candidateCard = null;
            candidateHandle = null;
            draggingCard = null;
            activePointerId = null;
        };

        handle.addEventListener("pointerup", finalizarArrastre);
        handle.addEventListener("pointercancel", finalizarArrastre);
    });
}

function inicializarGestosSwipe() {
    const setupSwipeDismiss = (panelEl, closeFn, allowStartFn) => {
        if (!panelEl) return;
        let startX = 0;
        let startY = 0;
        let startTime = 0;
        let tracking = false;
        let draggingDown = false;
        let currentDy = 0;

        panelEl.addEventListener("touchstart", (e) => {
            if (e.touches.length !== 1) return;
            const touch = e.touches[0];
            if (!allowStartFn(e.target, touch)) return;
            startX = touch.clientX;
            startY = touch.clientY;
            startTime = performance.now();
            tracking = true;
            draggingDown = false;
            currentDy = 0;
        }, { passive: true });

        panelEl.addEventListener("touchmove", (e) => {
            if (!tracking || e.touches.length !== 1) return;
            const touch = e.touches[0];
            const dx = touch.clientX - startX;
            const dy = touch.clientY - startY;

            if (!draggingDown) {
                if (Math.abs(dx) > 12 && Math.abs(dx) > Math.abs(dy)) {
                    tracking = false;
                    return;
                }
                if (dy > 10 && dy > Math.abs(dx) * 1.2) {
                    draggingDown = true;
                    panelEl.style.transition = "none";
                } else {
                    return;
                }
            }

            if (draggingDown) {
                currentDy = Math.max(0, dy);
                panelEl.style.transform = `translate3d(0, ${currentDy}px, 0)`;
            }
        }, { passive: true });

        const endSwipe = () => {
            if (!tracking) return;
            tracking = false;
            if (!draggingDown) return;
            draggingDown = false;

            const elapsed = Math.max(1, performance.now() - startTime);
            const velocity = currentDy / elapsed;
            panelEl.style.transition = "";
            panelEl.style.transform = "";

            if (currentDy > 85 || (currentDy > 35 && velocity > 0.55)) {
                closeFn();
            }
        };

        panelEl.addEventListener("touchend", endSwipe, { passive: true });
        panelEl.addEventListener("touchcancel", endSwipe, { passive: true });
    };

    const drawer = document.getElementById("customize-drawer");
    const drawerBody = drawer?.querySelector(".drawer-body");
    const closeCustomize = () => {
        document.getElementById("customize-drawer")?.classList.remove("is-open");
        document.getElementById("customize-backdrop")?.classList.remove("is-open");
        document.getElementById("btn-customize")?.classList.remove("is-active");
    };
    setupSwipeDismiss(drawer, closeCustomize, (target) => {
        if (window.innerWidth >= 640) return false;
        if (target.closest(".drawer-grab-pill, .drawer-header")) return true;
        return !drawerBody || drawerBody.scrollTop <= 0;
    });

    const settingsCard = document.querySelector("#web-settings-modal .web-settings-card");
    const settingsBody = settingsCard?.querySelector(".web-settings-body");
    setupSwipeDismiss(settingsCard, cerrarWebSettingsModal, (target) => {
        if (target.closest("input, select, textarea, button")) return false;
        if (target.closest(".modal-grab-pill, .modal-header")) return true;
        return !settingsBody || settingsBody.scrollTop <= 0;
    });

    // Swipe horizontal entre pestañas en el modal de Ajustes
    if (settingsBody && HAS_ASSISTANT) {
        let hStartX = 0;
        let hStartY = 0;
        let hActive = false;

        settingsBody.addEventListener("touchstart", (e) => {
            if (e.touches.length !== 1) return;
            if (e.target.closest("input, select, textarea")) return;
            hStartX = e.touches[0].clientX;
            hStartY = e.touches[0].clientY;
            hActive = true;
        }, { passive: true });

        settingsBody.addEventListener("touchend", (e) => {
            if (!hActive || e.changedTouches.length !== 1) return;
            hActive = false;
            const dx = e.changedTouches[0].clientX - hStartX;
            const dy = e.changedTouches[0].clientY - hStartY;
            if (Math.abs(dx) > 58 && Math.abs(dx) > Math.abs(dy) * 1.4) {
                cambiarTabAjustesWeb(dx < 0 ? "general" : "assistant");
            }
        }, { passive: true });
    }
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
            cerrarWebSettingsModal();
            cerrarChatEngineMenu();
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
// Asistente J.A.V.I.E.R. (Chat Rediseñado + Ajustes Remotos)
// ============================================================

let chatBusy = false;
let latestAssistantState = null;
let assistantPollTimer = null;
let assistantPollMs = 5000;
let webSettingsInitialized = false;
let webCurrentProviders = [];
let webHasSavedApiKey = false;
let webCurrentMode = "local";

function formatearHoraChat() {
    const now = new Date();
    const hh = String(now.getHours()).padStart(2, "0");
    const mm = String(now.getMinutes()).padStart(2, "0");
    return `${hh}:${mm}`;
}

function iconoArchivo(nombre) {
    const low = String(nombre || "").toLowerCase();
    if (low.endsWith(".pdf")) return "📕";
    if (low.endsWith(".doc") || low.endsWith(".docx") || low.endsWith(".txt") || low.endsWith(".md")) return "📄";
    if (low.endsWith(".ppt") || low.endsWith(".pptx")) return "📊";
    if (low.endsWith(".xls") || low.endsWith(".xlsx") || low.endsWith(".csv")) return "📈";
    if (low.endsWith(".png") || low.endsWith(".jpg") || low.endsWith(".jpeg") || low.endsWith(".webp") || low.endsWith(".gif")) return "🖼️";
    if (low.endsWith(".mp4") || low.endsWith(".mkv") || low.endsWith(".mov") || low.endsWith(".avi")) return "🎬";
    if (low.endsWith(".mp3") || low.endsWith(".wav") || low.endsWith(".flac") || low.endsWith(".ogg")) return "🎵";
    if (low.endsWith(".zip") || low.endsWith(".rar") || low.endsWith(".7z")) return "🗜️";
    return "📁";
}

function etiquetaHerramienta(toolName) {
    const mapa = {
        buscar_y_enviar_archivo: "📁 Archivos",
        listar_procesos: "⚙️ Procesos",
        cerrar_aplicacion: "🛑 Cerrar app",
        programar_apagado: "⏱ Energía",
        cancelar_apagado: "⏱ Cancelar energía",
        estado_sistema: "📊 Telemetría",
        control_multimedia: "🔊 Multimedia",
        accion_sistema: "🖥️ Sistema",
    };
    return mapa[toolName] || `🔧 ${toolName}`;
}

function appendInlineMarkdown(parent, text) {
    const tokenRe = /(`[^`\n]+`|\*\*[^*\n]+\*\*|\*[^*\n]+\*)/g;
    let lastIdx = 0;
    let match;
    while ((match = tokenRe.exec(text)) !== null) {
        if (match.index > lastIdx) {
            parent.appendChild(document.createTextNode(text.slice(lastIdx, match.index)));
        }
        const tok = match[0];
        if (tok.startsWith("`") && tok.endsWith("`")) {
            const code = document.createElement("code");
            code.className = "chat-inline-code";
            code.textContent = tok.slice(1, -1);
            parent.appendChild(code);
        } else if (tok.startsWith("**") && tok.endsWith("**")) {
            const strong = document.createElement("strong");
            strong.textContent = tok.slice(2, -2);
            parent.appendChild(strong);
        } else if (tok.startsWith("*") && tok.endsWith("*")) {
            const em = document.createElement("em");
            em.textContent = tok.slice(1, -1);
            parent.appendChild(em);
        }
        lastIdx = tokenRe.lastIndex;
    }
    if (lastIdx < text.length) {
        parent.appendChild(document.createTextNode(text.slice(lastIdx)));
    }
}

function renderizarMarkdownSeguro(container, rawText) {
    const text = String(rawText || "").replace(/\r\n/g, "\n");
    const lines = text.split("\n");
    let i = 0;

    while (i < lines.length) {
        const line = lines[i];

        if (line.trim().startsWith("```")) {
            const codeLines = [];
            i += 1;
            while (i < lines.length && !lines[i].trim().startsWith("```")) {
                codeLines.push(lines[i]);
                i += 1;
            }
            if (i < lines.length) i += 1;
            const pre = document.createElement("pre");
            pre.className = "chat-code-block";
            pre.textContent = codeLines.join("\n");
            container.appendChild(pre);
            continue;
        }

        if (/^\s*[-*•]\s+/.test(line)) {
            const ul = document.createElement("ul");
            while (i < lines.length && /^\s*[-*•]\s+/.test(lines[i])) {
                const li = document.createElement("li");
                appendInlineMarkdown(li, lines[i].replace(/^\s*[-*•]\s+/, ""));
                ul.appendChild(li);
                i += 1;
            }
            container.appendChild(ul);
            continue;
        }

        if (/^\s*\d+[.)]\s+/.test(line)) {
            const ol = document.createElement("ol");
            while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) {
                const li = document.createElement("li");
                appendInlineMarkdown(li, lines[i].replace(/^\s*\d+[.)]\s+/, ""));
                ol.appendChild(li);
                i += 1;
            }
            container.appendChild(ol);
            continue;
        }

        if (!line.trim()) {
            i += 1;
            continue;
        }

        const paraLines = [];
        while (
            i < lines.length &&
            lines[i].trim() &&
            !lines[i].trim().startsWith("```") &&
            !/^\s*[-*•]\s+/.test(lines[i]) &&
            !/^\s*\d+[.)]\s+/.test(lines[i])
        ) {
            paraLines.push(lines[i]);
            i += 1;
        }
        const p = document.createElement("p");
        paraLines.forEach((pl, idx) => {
            if (idx > 0) p.appendChild(document.createElement("br"));
            appendInlineMarkdown(p, pl);
        });
        container.appendChild(p);
    }

    if (!container.hasChildNodes()) {
        container.textContent = text;
    }
}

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

function programarPollingAsistente(downloading) {
    const targetMs = downloading ? 1200 : 5000;
    if (assistantPollTimer && assistantPollMs === targetMs) return;
    if (assistantPollTimer) clearInterval(assistantPollTimer);
    assistantPollMs = targetMs;
    assistantPollTimer = setInterval(actualizarEstadoAsistente, targetMs);
}

function actualizarEstadoAsistente() {
    if (!HAS_ASSISTANT) return;
    fetch("/api/asistente/estado")
        .then((res) => {
            if (res.status === 401) return null;
            return res.json();
        })
        .then((data) => {
            if (!data || data.status !== "ok" || !data.asistente) return;
            const a = data.asistente;
            latestAssistantState = a;

            const badge = document.getElementById("assistant-engine-badge");
            if (badge) {
                badge.textContent = a.engine_label || "Asistente";
                badge.classList.toggle("is-ready", Boolean(a.ready));
            }

            const isLocal = a.modo === "local";
            const loc = a.local || {};
            const runningLocal = Boolean(isLocal && loc.running_model);
            const downloading = Boolean(loc.downloading);

            programarPollingAsistente(downloading);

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
                    ? `Modelo en RAM (${loc.running_model})`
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

            // Banner de configuración rápida dentro del chat
            const setupBanner = document.getElementById("chat-setup-banner");
            const setupText = document.getElementById("chat-setup-banner-text");
            const btnBannerDl = document.getElementById("btn-chat-banner-download");
            if (setupBanner && setupText && btnBannerDl) {
                if (downloading) {
                    setupBanner.classList.add("is-hidden");
                } else if (!a.activo) {
                    setupText.textContent = "El Asistente IA está desactivado.";
                    btnBannerDl.classList.add("is-hidden");
                    setupBanner.classList.remove("is-hidden");
                } else if (isLocal && !loc.selected_ready) {
                    setupText.textContent = loc.status === "error"
                        ? `Error al preparar modelo local: ${loc.detail}`
                        : `Falta descargar el modelo local (${a.modelo_local}) para usarlo sin internet.`;
                    btnBannerDl.classList.remove("is-hidden");
                    setupBanner.classList.remove("is-hidden");
                } else if (!isLocal && !a.has_api_key) {
                    setupText.textContent = `Falta configurar tu API key de ${a.proveedor_api}.`;
                    btnBannerDl.classList.add("is-hidden");
                    setupBanner.classList.remove("is-hidden");
                } else {
                    setupBanner.classList.add("is-hidden");
                }
            }

            // Banner de descarga en vivo dentro del chat
            const chatDlBanner = document.getElementById("chat-dl-banner");
            const chatDlText = document.getElementById("chat-dl-text");
            const chatDlBar = document.getElementById("chat-dl-bar");
            if (chatDlBanner && chatDlText && chatDlBar) {
                if (downloading) {
                    chatDlText.textContent = loc.download_stage || "Descargando modelo local...";
                    chatDlBar.style.width = `${Math.round(loc.download_pct || 0)}%`;
                    chatDlBanner.classList.remove("is-hidden");
                } else {
                    chatDlBanner.classList.add("is-hidden");
                }
            }

            actualizarBannerApagado(a.apagado_programado);
            renderWebAssistantSettings(a);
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

function agregarMensajeChat(role, texto, attachments = [], actions = [], toolsUsed = []) {
    const container = document.getElementById("chat-messages");
    if (!container) return null;

    const chipsWrap = document.getElementById("chat-suggestions");
    if (role === "user" && chipsWrap) {
        chipsWrap.classList.add("is-compact");
    }

    const wrap = document.createElement("div");
    wrap.className = `chat-msg ${role === "user" ? "chat-msg-user" : "chat-msg-assistant"}`;

    if (role !== "user") {
        const avatar = document.createElement("div");
        avatar.className = "chat-msg-avatar";
        avatar.setAttribute("aria-hidden", "true");
        avatar.textContent = "J";
        wrap.appendChild(avatar);
    }

    const col = document.createElement("div");
    col.className = "chat-msg-col";

    if (role !== "user" && Array.isArray(toolsUsed) && toolsUsed.length > 0) {
        const toolsRow = document.createElement("div");
        toolsRow.className = "chat-tools-row";
        const uniqueTools = [...new Set(toolsUsed)];
        uniqueTools.forEach((tname) => {
            const pill = document.createElement("span");
            pill.className = "chat-tool-badge";
            pill.textContent = etiquetaHerramienta(tname);
            toolsRow.appendChild(pill);
        });
        col.appendChild(toolsRow);
    }

    const bubble = document.createElement("div");
    bubble.className = "chat-bubble";
    if (role === "user") {
        bubble.textContent = texto;
    } else {
        renderizarMarkdownSeguro(bubble, texto);
    }
    col.appendChild(bubble);

    if (Array.isArray(attachments) && attachments.length > 0) {
        const list = document.createElement("div");
        list.className = "chat-attachments";
        attachments.forEach((att) => {
            const card = document.createElement("a");
            card.className = "chat-file-card";
            card.href = att.url;
            card.setAttribute("download", att.nombre || "archivo");

            const iconEl = document.createElement("span");
            iconEl.className = "chat-file-icon";
            iconEl.setAttribute("aria-hidden", "true");
            iconEl.textContent = iconoArchivo(att.nombre);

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

            card.appendChild(iconEl);
            card.appendChild(metaWrap);
            card.appendChild(dlPill);
            list.appendChild(card);
        });
        col.appendChild(list);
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
            col.appendChild(actRow);
        }
    }

    const metaRow = document.createElement("div");
    metaRow.className = "chat-msg-meta";
    const timeSpan = document.createElement("span");
    timeSpan.textContent = formatearHoraChat();
    metaRow.appendChild(timeSpan);

    if (role !== "user" && texto) {
        const copyBtn = document.createElement("button");
        copyBtn.type = "button";
        copyBtn.className = "chat-copy-btn";
        copyBtn.textContent = "Copiar";
        copyBtn.addEventListener("click", () => {
            if (navigator.clipboard && navigator.clipboard.writeText) {
                navigator.clipboard.writeText(texto).then(() => {
                    copyBtn.textContent = "✓ Copiado";
                    setTimeout(() => { copyBtn.textContent = "Copiar"; }, 1600);
                }).catch(() => {});
            }
        });
        metaRow.appendChild(copyBtn);
    }

    col.appendChild(metaRow);
    wrap.appendChild(col);
    container.appendChild(wrap);
    container.scrollTop = container.scrollHeight;
    return wrap;
}

function crearIndicadorEscribiendo() {
    const container = document.getElementById("chat-messages");
    if (!container) return null;

    const wrap = document.createElement("div");
    wrap.className = "chat-msg chat-msg-assistant chat-msg-typing";

    const avatar = document.createElement("div");
    avatar.className = "chat-msg-avatar";
    avatar.setAttribute("aria-hidden", "true");
    avatar.textContent = "J";
    wrap.appendChild(avatar);

    const bubble = document.createElement("div");
    bubble.className = "chat-bubble typing-bubble";

    const dots = document.createElement("span");
    dots.className = "typing-dots";
    for (let i = 0; i < 3; i += 1) {
        const dot = document.createElement("span");
        dots.appendChild(dot);
    }

    const label = document.createElement("span");
    label.className = "typing-label";
    const isWarmingLocal =
        latestAssistantState &&
        latestAssistantState.modo === "local" &&
        latestAssistantState.local &&
        latestAssistantState.local.selected_ready &&
        !latestAssistantState.local.running_model;
    label.textContent = isWarmingLocal
        ? "Cargando modelo local en memoria..."
        : "J.A.V.I.E.R. está pensando...";

    bubble.appendChild(dots);
    bubble.appendChild(label);
    wrap.appendChild(bubble);
    container.appendChild(wrap);
    container.scrollTop = container.scrollHeight;
    return wrap;
}

function ajustarAlturaChatInput() {
    const input = document.getElementById("chat-input");
    if (!input) return;
    input.style.height = "auto";
    input.style.height = `${Math.min(112, Math.max(34, input.scrollHeight))}px`;
}

async function enviarMensajeChat(mensajeTexto) {
    const clean = (mensajeTexto || "").trim();
    if (!clean || chatBusy) return;

    const input = document.getElementById("chat-input");
    const sendBtn = document.getElementById("btn-chat-send");
    const headerAvatar = document.getElementById("asst-widget-avatar");
    chatBusy = true;
    if (sendBtn) sendBtn.disabled = true;
    if (headerAvatar) headerAvatar.classList.add("is-thinking");
    if (input) {
        input.value = "";
        ajustarAlturaChatInput();
    }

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
            data.actions || [],
            data.tools_used || []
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
        if (headerAvatar) headerAvatar.classList.remove("is-thinking");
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

// ============================================================
// Modal de Ajustes Remotos desde la Página Web
// ============================================================

function cambiarTabAjustesWeb(tabName) {
    const modal = document.getElementById("web-settings-modal");
    if (!modal) return;
    const isGeneral = tabName === "general" || !HAS_ASSISTANT;

    modal.querySelectorAll(".settings-tab-btn").forEach((btn) => {
        const active = btn.dataset.settingsTab === (isGeneral ? "general" : "assistant");
        btn.classList.toggle("is-active", active);
        btn.setAttribute("aria-selected", String(active));
    });

    const pAsst = document.getElementById("settings-panel-assistant");
    const pGen = document.getElementById("settings-panel-general");
    if (pAsst) pAsst.classList.toggle("is-active", !isGeneral);
    if (pGen) pGen.classList.toggle("is-active", isGeneral);
}

function setWebAssistantModeUI(mode) {
    webCurrentMode = mode === "api" ? "api" : "local";
    document.querySelectorAll("[data-web-asst-mode]").forEach((btn) => {
        const active = btn.dataset.webAsstMode === webCurrentMode;
        btn.classList.toggle("is-active", active);
        btn.setAttribute("aria-pressed", String(active));
    });
    const localPanel = document.getElementById("web-asst-local-panel");
    const apiPanel = document.getElementById("web-asst-api-panel");
    if (localPanel) localPanel.classList.toggle("is-hidden", webCurrentMode !== "local");
    if (apiPanel) apiPanel.classList.toggle("is-hidden", webCurrentMode !== "api");
}

function populateWebApiModels(providerId, selectedModel, customModels = null) {
    const select = document.getElementById("web-asst-api-model");
    if (!select) return;
    const prov = webCurrentProviders.find((p) => p.id === providerId) || webCurrentProviders[0];
    if (!prov && !Array.isArray(customModels)) return;

    const list = Array.isArray(customModels) && customModels.length > 0
        ? [...customModels]
        : [...(prov?.models || [])];
    if (selectedModel && !list.some((m) => m.id === selectedModel)) {
        list.push({ id: selectedModel, name: selectedModel });
    }

    select.innerHTML = "";
    list.forEach((m) => {
        const opt = document.createElement("option");
        opt.value = m.id;
        opt.textContent = m.name;
        select.appendChild(opt);
    });
    const valid = list.some((m) => m.id === selectedModel);
    select.value = valid ? selectedModel : (prov?.default_model || list[0]?.id || "");
}

function updateWebProviderKeyUI(asst) {
    const provSel = document.getElementById("web-asst-api-provider");
    const keyInput = document.getElementById("web-asst-api-key");
    const savedBadge = document.getElementById("web-asst-key-saved-badge");
    const clearBtn = document.getElementById("btn-web-asst-clear-key");
    const keyLink = document.getElementById("web-asst-get-key-link");
    if (!provSel || !keyInput) return;

    const prov = webCurrentProviders.find((p) => p.id === provSel.value);
    if (keyLink && prov?.key_url) {
        keyLink.href = prov.key_url;
    }

    const hasKey = prov && prov.has_key !== undefined
        ? Boolean(prov.has_key)
        : Boolean(asst?.has_api_key);
    const masked = prov && prov.key_masked !== undefined
        ? prov.key_masked
        : (asst?.api_key_masked || "");
    webHasSavedApiKey = hasKey;

    keyInput.placeholder = hasKey
        ? `Guardada (${masked}) — escribe para cambiar`
        : "Pega tu API key aquí";
    if (savedBadge) savedBadge.classList.toggle("is-hidden", !hasKey);
    if (clearBtn) clearBtn.disabled = !hasKey;
}

function collectWebAssistantConfig(extra = {}) {
    return {
        activo: Boolean(document.getElementById("web-sw-assistant-active")?.checked),
        modo: webCurrentMode,
        modelo_local: latestAssistantState?.modelo_local || latestAssistantState?.default_local_model || "",
        inactividad_min: Number(document.getElementById("web-asst-idle-min")?.value ?? 5),
        proveedor_api: document.getElementById("web-asst-api-provider")?.value || latestAssistantState?.default_api_provider || "",
        modelo_api: document.getElementById("web-asst-api-model")?.value || "",
        ...extra,
    };
}

async function guardarConfigAsistenteWeb(extra = {}, toastMsg = "") {
    try {
        const res = await fetch("/api/asistente/config", {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-CSRF-Token": obtenerCsrfToken(),
            },
            body: JSON.stringify(collectWebAssistantConfig(extra)),
        });
        if (res.status === 401) {
            window.location.href = "/login";
            return null;
        }
        const data = await res.json();
        if (data?.asistente) {
            latestAssistantState = data.asistente;
            renderWebAssistantSettings(data.asistente);
        }
        if (toastMsg) mostrarToast(toastMsg, data.status === "error");
        actualizarEstadoAsistente();
        return data;
    } catch (e) {
        mostrarToast("Error guardando ajustes del asistente", true);
        return null;
    }
}

async function iniciarDescargaModeloWeb(modelId) {
    try {
        const res = await fetch("/api/asistente/modelos/descargar", {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-CSRF-Token": obtenerCsrfToken(),
            },
            body: JSON.stringify(modelId ? { modelo_local: modelId } : {}),
        });
        if (res.status === 401) {
            window.location.href = "/login";
            return;
        }
        const data = await res.json();
        mostrarToast(data.detalle || "Iniciando descarga...", data.status === "error");
        programarPollingAsistente(true);
        actualizarEstadoAsistente();
    } catch (e) {
        mostrarToast("No se pudo iniciar la descarga del modelo", true);
    }
}

async function cancelarDescargaModeloWeb() {
    try {
        const res = await fetch("/api/asistente/modelos/cancelar", {
            method: "POST",
            headers: { "X-CSRF-Token": obtenerCsrfToken() },
        });
        if (res.status === 401) {
            window.location.href = "/login";
            return;
        }
        const data = await res.json();
        mostrarToast(data.detalle || "Cancelando descarga...");
        actualizarEstadoAsistente();
    } catch (e) {}
}

async function eliminarModeloLocalWeb(modelId) {
    try {
        const res = await fetch("/api/asistente/modelos/eliminar", {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-CSRF-Token": obtenerCsrfToken(),
            },
            body: JSON.stringify({ modelo_local: modelId }),
        });
        if (res.status === 401) {
            window.location.href = "/login";
            return;
        }
        const data = await res.json();
        mostrarToast(data.detalle || "Modelo eliminado", data.status === "error");
        actualizarEstadoAsistente();
    } catch (e) {
        mostrarToast("Error al eliminar el modelo", true);
    }
}

function renderLocalModelCardsWeb(asst) {
    const listEl = document.getElementById("web-local-models-list");
    if (!listEl) return;
    const loc = asst.local || {};
    const catalog = Array.isArray(loc.catalog) ? loc.catalog : [];
    const selectedId = asst.modelo_local || asst.default_local_model || loc.default_model || "";
    const downloading = Boolean(loc.downloading);
    const runtimeReady = Boolean(loc.runtime_ready);

    listEl.innerHTML = "";
    catalog.forEach((item) => {
        const isSelected = item.id === selectedId;
        const isInstalled = Boolean(item.installed);
        const isReady = runtimeReady && isInstalled;
        const isThisDownloading = downloading && loc.downloading_model === item.id;

        const card = document.createElement("div");
        card.className = `local-model-card${isSelected ? " is-selected" : ""}`;

        const info = document.createElement("div");
        info.className = "local-model-info";
        info.addEventListener("click", () => {
            if (!isSelected) {
                guardarConfigAsistenteWeb({ modelo_local: item.id }, "Modelo local seleccionado");
            }
        });

        const name = document.createElement("div");
        name.className = "local-model-name";
        name.textContent = item.name;
        info.appendChild(name);

        const meta = document.createElement("div");
        meta.className = "local-model-meta";

        const sizeSpan = document.createElement("span");
        sizeSpan.textContent = item.size_label || "";
        meta.appendChild(sizeSpan);

        if (item.is_custom) {
            const bCustom = document.createElement("span");
            bCustom.className = "local-model-badge";
            bCustom.textContent = "Personalizado";
            meta.appendChild(bCustom);
        }

        if (isReady) {
            const b = document.createElement("span");
            b.className = "local-model-badge is-installed";
            b.textContent = "Descargado";
            meta.appendChild(b);
        } else if (isInstalled && !runtimeReady) {
            const b = document.createElement("span");
            b.className = "local-model-badge";
            b.textContent = "Falta motor";
            meta.appendChild(b);
        }

        if (isSelected) {
            const b = document.createElement("span");
            b.className = "local-model-badge is-active";
            b.textContent = "Activo";
            meta.appendChild(b);
        }

        info.appendChild(meta);
        card.appendChild(info);

        const actions = document.createElement("div");
        actions.className = "local-model-actions";

        if (!isReady) {
            const dlBtn = document.createElement("button");
            dlBtn.type = "button";
            dlBtn.className = "btn-submit btn-mini";
            dlBtn.disabled = downloading;
            dlBtn.textContent = isThisDownloading ? "Descargando..." : "Descargar";
            dlBtn.addEventListener("click", (e) => {
                e.stopPropagation();
                iniciarDescargaModeloWeb(item.id);
            });
            actions.appendChild(dlBtn);
        } else if (!isSelected) {
            const useBtn = document.createElement("button");
            useBtn.type = "button";
            useBtn.className = "btn-mini";
            useBtn.textContent = "Usar";
            useBtn.addEventListener("click", (e) => {
                e.stopPropagation();
                guardarConfigAsistenteWeb({ modelo_local: item.id }, "Modelo local seleccionado");
            });
            actions.appendChild(useBtn);
        }

        if (isInstalled) {
            const delBtn = document.createElement("button");
            delBtn.type = "button";
            delBtn.className = "btn-danger btn-mini";
            delBtn.disabled = downloading;
            delBtn.textContent = "Eliminar";
            delBtn.addEventListener("click", (e) => {
                e.stopPropagation();
                eliminarModeloLocalWeb(item.id);
            });
            actions.appendChild(delBtn);
        }

        card.appendChild(actions);
        listEl.appendChild(card);
    });
}

function renderWebSavedApisBar(asst) {
    const wrap = document.getElementById("web-saved-apis-wrap");
    const bar = document.getElementById("web-saved-apis-bar");
    if (!wrap || !bar) return;

    const saved = webCurrentProviders.filter((p) => p.has_key);
    if (saved.length === 0) {
        wrap.classList.add("is-hidden");
        bar.innerHTML = "";
        return;
    }

    const activeProv = document.getElementById("web-asst-api-provider")?.value || asst?.proveedor_api || "";
    bar.innerHTML = "";
    saved.forEach((p) => {
        const pill = document.createElement("button");
        pill.type = "button";
        pill.className = `saved-api-pill${p.id === activeProv ? " is-active" : ""}`;
        pill.title = `${p.short_name || p.id} · ${p.saved_model || p.default_model}`;

        const dot = document.createElement("span");
        dot.className = "saved-api-dot";

        const label = document.createElement("span");
        label.textContent = p.short_name || p.id;

        const mod = document.createElement("span");
        mod.className = "saved-api-model";
        mod.textContent = p.saved_model || p.default_model || "";

        pill.appendChild(dot);
        pill.appendChild(label);
        pill.appendChild(mod);
        pill.addEventListener("click", () => {
            seleccionarApiGuardadaWeb(p);
        });
        bar.appendChild(pill);
    });
    wrap.classList.remove("is-hidden");
}

function seleccionarApiGuardadaWeb(provObj) {
    if (!provObj) return;
    const provSel = document.getElementById("web-asst-api-provider");
    const keyInput = document.getElementById("web-asst-api-key");
    const statusEl = document.getElementById("web-asst-api-status");
    const targetModel = provObj.saved_model || provObj.default_model || "";
    if (provSel) provSel.value = provObj.id;
    if (keyInput) keyInput.value = "";
    if (statusEl) {
        statusEl.className = "web-inline-status";
        statusEl.textContent = "";
    }
    setWebAssistantModeUI("api");
    populateWebApiModels(provObj.id, targetModel);
    updateWebProviderKeyUI(latestAssistantState);
    guardarConfigAsistenteWeb(
        { modo: "api", proveedor_api: provObj.id, modelo_api: targetModel },
        `✓ Cambiado a ${provObj.short_name || provObj.id}`
    );
}

function cerrarChatEngineMenu() {
    const menu = document.getElementById("chat-engine-menu");
    const badge = document.getElementById("assistant-engine-badge");
    if (menu) menu.classList.add("is-hidden");
    if (badge) badge.setAttribute("aria-expanded", "false");
}

function renderChatEngineMenu(asst) {
    const menu = document.getElementById("chat-engine-menu");
    if (!menu || !asst) return;

    menu.innerHTML = "";
    const providers = Array.isArray(asst.providers) ? asst.providers : webCurrentProviders;
    const savedApis = providers.filter((p) => p.has_key);

    if (savedApis.length > 0) {
        const lbl = document.createElement("div");
        lbl.className = "chat-engine-section-label";
        lbl.textContent = "APIs guardadas";
        menu.appendChild(lbl);

        const row = document.createElement("div");
        row.className = "chat-engine-pills";
        savedApis.forEach((p) => {
            const isAct = asst.modo === "api" && asst.proveedor_api === p.id;
            const pill = document.createElement("button");
            pill.type = "button";
            pill.className = `saved-api-pill${isAct ? " is-active" : ""}`;

            const dot = document.createElement("span");
            dot.className = "saved-api-dot";

            const name = document.createElement("span");
            name.textContent = p.short_name || p.id;

            const mod = document.createElement("span");
            mod.className = "saved-api-model";
            mod.textContent = p.saved_model || p.default_model || "";

            pill.appendChild(dot);
            pill.appendChild(name);
            pill.appendChild(mod);
            pill.addEventListener("click", () => {
                cerrarChatEngineMenu();
                seleccionarApiGuardadaWeb(p);
            });
            row.appendChild(pill);
        });
        menu.appendChild(row);
    }

    const loc = asst.local || {};
    const installedLocal = Array.isArray(loc.catalog)
        ? loc.catalog.filter((m) => m.installed && loc.runtime_ready)
        : [];
    if (installedLocal.length > 0) {
        const lblLoc = document.createElement("div");
        lblLoc.className = "chat-engine-section-label";
        lblLoc.textContent = "Modelos locales";
        menu.appendChild(lblLoc);

        const rowLoc = document.createElement("div");
        rowLoc.className = "chat-engine-pills";
        installedLocal.forEach((m) => {
            const isAct = asst.modo === "local" && asst.modelo_local === m.id;
            const pill = document.createElement("button");
            pill.type = "button";
            pill.className = `saved-api-pill${isAct ? " is-active" : ""}`;
            pill.textContent = m.id;
            pill.addEventListener("click", () => {
                cerrarChatEngineMenu();
                setWebAssistantModeUI("local");
                guardarConfigAsistenteWeb(
                    { modo: "local", modelo_local: m.id },
                    `✓ Cambiado a ${m.id}`
                );
            });
            rowLoc.appendChild(pill);
        });
        menu.appendChild(rowLoc);
    }

    const cfgBtn = document.createElement("button");
    cfgBtn.type = "button";
    cfgBtn.className = "web-link-btn chat-engine-footer-btn";
    cfgBtn.textContent = "⚙ Abrir Ajustes de IA...";
    cfgBtn.addEventListener("click", () => {
        cerrarChatEngineMenu();
        abrirWebSettingsModal("assistant");
    });
    menu.appendChild(cfgBtn);
}

function renderWebAssistantSettings(asst) {
    if (!asst || !document.getElementById("settings-panel-assistant")) return;
    if (Array.isArray(asst.providers) && asst.providers.length > 0) {
        webCurrentProviders = asst.providers;
    }

    if (!webSettingsInitialized) {
        const swActive = document.getElementById("web-sw-assistant-active");
        if (swActive) swActive.checked = Boolean(asst.activo);
        setWebAssistantModeUI(asst.modo || "local");

        const idleSel = document.getElementById("web-asst-idle-min");
        if (idleSel) {
            idleSel.value = String(asst.inactividad_min !== undefined ? asst.inactividad_min : 5);
        }

        const provSel = document.getElementById("web-asst-api-provider");
        if (provSel && webCurrentProviders.length > 0) {
            provSel.innerHTML = "";
            webCurrentProviders.forEach((p) => {
                const opt = document.createElement("option");
                opt.value = p.id;
                opt.textContent = p.name;
                provSel.appendChild(opt);
            });
            provSel.value = asst.proveedor_api || asst.default_api_provider || webCurrentProviders[0]?.id || "";
            populateWebApiModels(provSel.value, asst.modelo_api);
        }
        webSettingsInitialized = true;
    }

    const loc = asst.local || {};
    const statusEl = document.getElementById("web-asst-local-status");
    if (statusEl) {
        statusEl.className = "web-status-pill";
        if (loc.status === "running" || loc.status === "idle") {
            statusEl.classList.add("is-online");
        } else if (loc.status === "downloading" || loc.status === "starting") {
            statusEl.classList.add("is-warn");
        } else if (loc.status === "error") {
            statusEl.classList.add("is-err");
        }
        statusEl.textContent = loc.detail || "Modelo local no descargado";
    }

    const dlWrap = document.getElementById("web-asst-dl-wrap");
    const dlBar = document.getElementById("web-asst-dl-bar");
    const dlText = document.getElementById("web-asst-dl-text");
    const dlPct = document.getElementById("web-asst-dl-pct");
    if (dlWrap && dlBar && dlText && dlPct) {
        if (loc.downloading) {
            const pct = Math.round(loc.download_pct || 0);
            dlWrap.classList.remove("is-hidden");
            dlBar.style.width = `${pct}%`;
            dlText.textContent = loc.download_stage || "Descargando...";
            dlPct.textContent = `${pct}%`;
        } else {
            dlWrap.classList.add("is-hidden");
        }
    }

    const unloadBtn = document.getElementById("btn-web-asst-unload");
    if (unloadBtn) {
        unloadBtn.disabled = !loc.running_model;
    }

    renderLocalModelCardsWeb(asst);
    renderWebSavedApisBar(asst);
    updateWebProviderKeyUI(asst);
}

async function cargarAjustesGeneralesWeb() {
    try {
        const res = await fetch("/api/ajustes");
        if (res.status === 401) return;
        const data = await res.json();
        if (!data || data.status !== "ok") return;
        const aj = data.ajustes || {};
        const maxInput = document.getElementById("web-cfg-max-mb");
        if (maxInput && aj.max_archivo_mb !== undefined) {
            maxInput.value = String(aj.max_archivo_mb);
        }
        const edInfo = document.getElementById("web-cfg-edition-info");
        if (edInfo) {
            const edLabel = data.variant === "ai" ? "AI" : "Estándar";
            edInfo.textContent = `J.A.V.I.E.R. v${data.version || ""} · Edición ${edLabel}`;
        }
    } catch (e) {}
}

function abrirWebSettingsModal(initialTab = null) {
    const modal = document.getElementById("web-settings-modal");
    if (!modal) return;
    if (initialTab) {
        cambiarTabAjustesWeb(initialTab);
    } else {
        cambiarTabAjustesWeb(HAS_ASSISTANT ? "assistant" : "general");
    }
    const genStatus = document.getElementById("web-cfg-general-status");
    if (genStatus) {
        genStatus.className = "web-inline-status";
        genStatus.textContent = "";
    }
    cargarAjustesGeneralesWeb();
    if (HAS_ASSISTANT) {
        if (latestAssistantState) renderWebAssistantSettings(latestAssistantState);
        actualizarEstadoAsistente();
    }
    modal.classList.add("is-open");
}

function cerrarWebSettingsModal() {
    const modal = document.getElementById("web-settings-modal");
    if (modal) modal.classList.remove("is-open");
}

function inicializarAjustesWeb() {
    const modal = document.getElementById("web-settings-modal");
    const btnSettings = document.getElementById("btn-settings");
    const btnClose = document.getElementById("btn-close-settings");

    if (btnSettings) {
        btnSettings.addEventListener("click", () => abrirWebSettingsModal());
    }
    if (btnClose) {
        btnClose.addEventListener("click", cerrarWebSettingsModal);
    }
    if (modal) {
        modal.addEventListener("click", (e) => {
            if (e.target === modal) cerrarWebSettingsModal();
        });
        modal.querySelectorAll(".settings-tab-btn").forEach((btn) => {
            btn.addEventListener("click", () => cambiarTabAjustesWeb(btn.dataset.settingsTab));
        });
    }

    const btnSaveGeneral = document.getElementById("btn-web-cfg-save-general");
    if (btnSaveGeneral) {
        btnSaveGeneral.addEventListener("click", async () => {
            const statusEl = document.getElementById("web-cfg-general-status");
            const maxVal = Number(document.getElementById("web-cfg-max-mb")?.value || 100);
            const res = await fetch("/api/ajustes", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRF-Token": obtenerCsrfToken(),
                },
                body: JSON.stringify({ max_archivo_mb: maxVal }),
            });
            const data = await res.json();
            if (statusEl) {
                statusEl.className = `web-inline-status ${res.ok ? "is-ok" : "is-err"}`;
                statusEl.textContent = res.ok
                    ? "✓ Límite de archivo actualizado."
                    : `✕ ${data.detalle || "No se pudo guardar."}`;
            }
            if (res.ok) mostrarToast("✓ Ajustes guardados");
        });
    }

    const btnSavePass = document.getElementById("btn-web-cfg-save-pass");
    if (btnSavePass) {
        btnSavePass.addEventListener("click", async () => {
            const curEl = document.getElementById("web-cfg-cur-pass");
            const newEl = document.getElementById("web-cfg-new-pass");
            const confEl = document.getElementById("web-cfg-confirm-pass");
            const statusEl = document.getElementById("web-cfg-general-status");

            const curPass = (curEl?.value || "").trim();
            const newPass = (newEl?.value || "").trim();
            const confPass = (confEl?.value || "").trim();

            if (!curPass || !newPass) {
                if (statusEl) {
                    statusEl.className = "web-inline-status is-err";
                    statusEl.textContent = "✕ Ingresa tu contraseña actual y la nueva.";
                }
                return;
            }
            if (newPass.length < 4) {
                if (statusEl) {
                    statusEl.className = "web-inline-status is-err";
                    statusEl.textContent = "✕ La nueva contraseña debe tener al menos 4 caracteres.";
                }
                return;
            }
            if (newPass !== confPass) {
                if (statusEl) {
                    statusEl.className = "web-inline-status is-err";
                    statusEl.textContent = "✕ Las contraseñas nuevas no coinciden.";
                }
                return;
            }

            try {
                const res = await fetch("/api/ajustes", {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json",
                        "X-CSRF-Token": obtenerCsrfToken(),
                    },
                    body: JSON.stringify({ current_password: curPass, new_password: newPass }),
                });
                const data = await res.json();
                if (!res.ok) {
                    if (statusEl) {
                        statusEl.className = "web-inline-status is-err";
                        statusEl.textContent = `✕ ${data.detalle || "No se pudo cambiar la contraseña."}`;
                    }
                    return;
                }
                if (curEl) curEl.value = "";
                if (newEl) newEl.value = "";
                if (confEl) confEl.value = "";
                mostrarToast("✓ Contraseña actualizada. Inicia sesión de nuevo.");
                if (data.relogin_required) {
                    setTimeout(() => { window.location.href = "/login"; }, 900);
                }
            } catch (e) {
                if (statusEl) {
                    statusEl.className = "web-inline-status is-err";
                    statusEl.textContent = "✕ Error de conexión.";
                }
            }
        });
    }

    if (!HAS_ASSISTANT) return;

    const swActive = document.getElementById("web-sw-assistant-active");
    if (swActive) {
        swActive.addEventListener("change", () => {
            guardarConfigAsistenteWeb({}, swActive.checked ? "✓ Asistente activado" : "Asistente desactivado");
        });
    }

    document.querySelectorAll("[data-web-asst-mode]").forEach((btn) => {
        btn.addEventListener("click", () => {
            const nextMode = btn.dataset.webAsstMode;
            setWebAssistantModeUI(nextMode);
            guardarConfigAsistenteWeb({}, nextMode === "api" ? "Modo API activado" : "Modo Local activado");
        });
    });

    const idleSel = document.getElementById("web-asst-idle-min");
    if (idleSel) {
        idleSel.addEventListener("change", () => {
            guardarConfigAsistenteWeb({}, "Tiempo de reposo actualizado");
        });
    }

    const cancelDlBtn = document.getElementById("btn-web-asst-cancel-dl");
    if (cancelDlBtn) cancelDlBtn.addEventListener("click", cancelarDescargaModeloWeb);

    const unloadBtn = document.getElementById("btn-web-asst-unload");
    if (unloadBtn) unloadBtn.addEventListener("click", liberarMemoriaModeloIA);

    const provSel = document.getElementById("web-asst-api-provider");
    if (provSel) {
        provSel.addEventListener("change", () => {
            const nextProv = provSel.value;
            const provObj = webCurrentProviders.find((p) => p.id === nextProv);
            const targetModel = provObj?.saved_model || provObj?.default_model || "";
            const apiStatus = document.getElementById("web-asst-api-status");
            if (apiStatus) {
                apiStatus.className = "web-inline-status";
                apiStatus.textContent = "";
            }
            const keyInput = document.getElementById("web-asst-api-key");
            if (keyInput) keyInput.value = "";
            populateWebApiModels(nextProv, targetModel);
            updateWebProviderKeyUI(latestAssistantState);
            guardarConfigAsistenteWeb(
                { proveedor_api: nextProv, modelo_api: targetModel },
                "Proveedor actualizado"
            );
        });
    }

    const modelSel = document.getElementById("web-asst-api-model");
    if (modelSel) {
        modelSel.addEventListener("change", () => {
            const apiStatus = document.getElementById("web-asst-api-status");
            if (apiStatus) {
                apiStatus.className = "web-inline-status";
                apiStatus.textContent = "";
            }
            guardarConfigAsistenteWeb({}, "Modelo actualizado");
        });
    }

    const eyeBtn = document.getElementById("btn-web-asst-eye");
    if (eyeBtn) {
        eyeBtn.addEventListener("click", () => {
            const inp = document.getElementById("web-asst-api-key");
            if (inp) inp.type = inp.type === "password" ? "text" : "password";
        });
    }

    const refreshBtn = document.getElementById("btn-web-asst-refresh-models");
    if (refreshBtn) {
        refreshBtn.addEventListener("click", async () => {
            const prov = document.getElementById("web-asst-api-provider")?.value || latestAssistantState?.default_api_provider || "";
            const currentModel = document.getElementById("web-asst-api-model")?.value || "";
            const typedKey = (document.getElementById("web-asst-api-key")?.value || "").trim();
            const statusEl = document.getElementById("web-asst-api-status");
            if (statusEl) {
                statusEl.className = "web-inline-status";
                statusEl.textContent = "Consultando modelos disponibles...";
            }
            try {
                const res = await fetch("/api/asistente/api/modelos", {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json",
                        "X-CSRF-Token": obtenerCsrfToken(),
                    },
                    body: JSON.stringify({ proveedor_api: prov, api_key: typedKey }),
                });
                const data = await res.json();
                if (Array.isArray(data.models) && data.models.length > 0) {
                    populateWebApiModels(prov, currentModel, data.models);
                }
                if (statusEl) {
                    statusEl.className = `web-inline-status ${data.ok ? "is-ok" : "is-err"}`;
                    statusEl.textContent = (data.ok ? "✓ " : "✕ ") + (data.detalle || "Modelos cargados.");
                }
                if (data.ok) {
                    mostrarToast(data.live ? "✓ Lista de modelos cargada de la API" : "✓ Lista recomendada cargada");
                }
            } catch (e) {
                if (statusEl) {
                    statusEl.className = "web-inline-status is-err";
                    statusEl.textContent = "✕ Error al consultar modelos.";
                }
            }
        });
    }

    const testBtn = document.getElementById("btn-web-asst-test");
    if (testBtn) {
        testBtn.addEventListener("click", async () => {
            const prov = document.getElementById("web-asst-api-provider")?.value || latestAssistantState?.default_api_provider || "";
            const model = document.getElementById("web-asst-api-model")?.value || "";
            const keyInput = document.getElementById("web-asst-api-key");
            const typedKey = (keyInput?.value || "").trim();
            const statusEl = document.getElementById("web-asst-api-status");

            testBtn.disabled = true;
            if (statusEl) {
                statusEl.className = "web-inline-status";
                statusEl.textContent = "Guardando y verificando conexión...";
            }

            try {
                const res = await fetch("/api/asistente/api/probar", {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json",
                        "X-CSRF-Token": obtenerCsrfToken(),
                    },
                    body: JSON.stringify({
                        proveedor_api: prov,
                        modelo_api: model,
                        api_key: typedKey,
                        guardar: true,
                    }),
                });
                const data = await res.json();
                if (typedKey && keyInput && res.ok) keyInput.value = "";
                if (data?.asistente) {
                    latestAssistantState = data.asistente;
                    renderWebAssistantSettings(data.asistente);
                }
                if (statusEl) {
                    statusEl.className = `web-inline-status ${data.ok ? "is-ok" : "is-err"}`;
                    statusEl.textContent = (data.ok ? "✓ " : "✕ ") + (data.detalle || "Verificación completada.");
                }
                if (data.ok) {
                    mostrarToast("✓ API lista para usar");
                    const listRes = await fetch("/api/asistente/api/modelos", {
                        method: "POST",
                        headers: {
                            "Content-Type": "application/json",
                            "X-CSRF-Token": obtenerCsrfToken(),
                        },
                        body: JSON.stringify({ proveedor_api: prov, api_key: typedKey }),
                    });
                    const listData = await listRes.json();
                    if (listData?.ok && Array.isArray(listData.models) && listData.models.length > 0) {
                        populateWebApiModels(prov, model, listData.models);
                    }
                }
                actualizarEstadoAsistente();
            } catch (e) {
                if (statusEl) {
                    statusEl.className = "web-inline-status is-err";
                    statusEl.textContent = "✕ Error de conexión al probar la API.";
                }
            } finally {
                testBtn.disabled = false;
            }
        });
    }

    const clearKeyBtn = document.getElementById("btn-web-asst-clear-key");
    if (clearKeyBtn) {
        clearKeyBtn.addEventListener("click", async () => {
            const keyInput = document.getElementById("web-asst-api-key");
            const statusEl = document.getElementById("web-asst-api-status");
            if (keyInput) keyInput.value = "";
            if (statusEl) {
                statusEl.className = "web-inline-status";
                statusEl.textContent = "";
            }
            await guardarConfigAsistenteWeb({ clear_api_key: true }, "API key eliminada");
        });
    }
}

function inicializarAsistenteChat() {
    if (!HAS_ASSISTANT) return;
    const fab = document.getElementById("assistant-fab");
    const widget = document.getElementById("assistant-widget");
    const closeBtn = document.getElementById("btn-chat-close");
    const expandBtn = document.getElementById("btn-chat-expand");
    const settingsBtn = document.getElementById("btn-chat-settings");
    const engineBadge = document.getElementById("assistant-engine-badge");
    const form = document.getElementById("chat-form");
    const input = document.getElementById("chat-input");
    const clearBtn = document.getElementById("btn-chat-clear");
    const sleepBtn = document.getElementById("btn-chat-sleep");
    const topbarRamBtn = document.getElementById("btn-topbar-free-ram");
    const cancelShutBtn = document.getElementById("btn-cancel-shutdown");
    const chipsWrap = document.getElementById("chat-suggestions");
    const bannerDlBtn = document.getElementById("btn-chat-banner-download");
    const bannerCfgBtn = document.getElementById("btn-chat-banner-config");
    const chatDlCancelBtn = document.getElementById("btn-chat-dl-cancel");

    if (fab) fab.addEventListener("click", alternarAsistenteWidget);
    if (closeBtn) closeBtn.addEventListener("click", cerrarAsistenteWidget);
    if (expandBtn && widget) {
        expandBtn.addEventListener("click", () => {
            widget.classList.toggle("is-expanded");
        });
    }
    if (settingsBtn) {
        settingsBtn.addEventListener("click", () => abrirWebSettingsModal("assistant"));
    }
    if (engineBadge) {
        engineBadge.addEventListener("click", (e) => {
            e.stopPropagation();
            const menu = document.getElementById("chat-engine-menu");
            if (!menu || !latestAssistantState) {
                abrirWebSettingsModal("assistant");
                return;
            }
            const isHidden = menu.classList.contains("is-hidden");
            if (isHidden) {
                renderChatEngineMenu(latestAssistantState);
                menu.classList.remove("is-hidden");
                engineBadge.setAttribute("aria-expanded", "true");
            } else {
                cerrarChatEngineMenu();
            }
        });
    }
    document.addEventListener("click", (e) => {
        const menu = document.getElementById("chat-engine-menu");
        if (menu && !menu.classList.contains("is-hidden") && !e.target.closest("#chat-engine-menu, #assistant-engine-badge")) {
            cerrarChatEngineMenu();
        }
    });
    if (bannerDlBtn) {
        bannerDlBtn.addEventListener("click", () => iniciarDescargaModeloWeb());
    }
    if (bannerCfgBtn) {
        bannerCfgBtn.addEventListener("click", () => abrirWebSettingsModal("assistant"));
    }
    if (chatDlCancelBtn) {
        chatDlCancelBtn.addEventListener("click", cancelarDescargaModeloWeb);
    }

    if (form && input) {
        form.addEventListener("submit", (e) => {
            e.preventDefault();
            enviarMensajeChat(input.value);
        });
        input.addEventListener("input", ajustarAlturaChatInput);
        input.addEventListener("keydown", (e) => {
            if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                enviarMensajeChat(input.value);
            }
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
                    if (chipsWrap) chipsWrap.classList.remove("is-compact");
                    mostrarToast("Chat limpiado");
                })
                .catch(() => {});
        });
    }

    if (sleepBtn) sleepBtn.addEventListener("click", liberarMemoriaModeloIA);
    if (topbarRamBtn) topbarRamBtn.addEventListener("click", liberarMemoriaModeloIA);
    if (cancelShutBtn) cancelShutBtn.addEventListener("click", cancelarApagadoProgramadoUI);

    actualizarEstadoAsistente();
    programarPollingAsistente(false);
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
    inicializarGestosSwipe();
    inicializarAjustesWeb();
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
            btnToggle.textContent = procesosExpandidos ? "Ver menos ▴" : "Ver más ▾";
            actualizarProcesos();
        });
    }

    actualizarTelemetria();
    actualizarProcesos();
    setInterval(actualizarTelemetria, 1000);
    setInterval(actualizarProcesos, 3000);
});
