const HELP_CONTENT = {
    main: {
        title: "¿Cómo funciona J.A.V.I.E.R.?",
        body: "1. J.A.V.I.E.R. corre silenciosamente junto al reloj de Windows para que puedas monitorear y controlar tu PC desde tu celular.\n\n2. Usa 'Abrir Panel Web' o copia tu 'Link Global' para entrar desde cualquier navegador (incluso usando datos móviles fuera de casa).\n\n3. Si cierras esta ventana con la X, la app sigue funcionando en segundo plano en la bandeja del sistema."
    },
    global: {
        title: "Acceso Global (Cloudflare HTTPS)",
        body: "Crea un túnel cifrado HTTPS automático para controlar tu PC desde datos móviles o cualquier Wi-Fi sin abrir puertos en el router.\n\n• Por seguridad, solo se activa cuando ya definiste tu contraseña personal.\n• Si pulsas 'Nuevo Link', el enlace anterior deja de funcionar al instante."
    },
    startup: {
        title: "Inicio automático con Windows",
        body: "Registra J.A.V.I.E.R. en el inicio de tu sesión de Windows para que arranque silenciosamente en segundo plano cada vez que enciendas tu PC."
    },
    tunnel_toggle: {
        title: "Activar / Desactivar Acceso Global",
        body: "Si desactivas este interruptor, J.A.V.I.E.R. funcionará únicamente dentro del Wi-Fi de tu casa (red local) sin exponer ningún enlace externo."
    },
    network: {
        title: "Red Local y Puerto Exclusivo",
        body: "J.A.V.I.E.R. usa enlace exclusivo de socket en Windows. Si el puerto 5001 ya está ocupado por otro programa, elige automáticamente un puerto libre (5002–5026)."
    },
    custom_tunnel: {
        title: "Túnel Rápido vs Dominio Fijo",
        body: "Por defecto J.A.V.I.E.R. usa Cloudflare Quick Tunnel (sin cuenta ni registro).\n\nUsuarios avanzados con dominio propio en Cloudflare Zero Trust pueden pegar su 'token' y 'dominio_fijo' en config/settings.json para mantener una URL fija permanente."
    },
    portal: {
        title: "Link Permanente Global",
        body: "Este link NO cambia nunca, aunque el túnel de Cloudflare genere una dirección nueva cada vez que reinicias tu PC.\n\n• Cómo funciona: el Link Permanente usa el Acceso Global (Cloudflare HTTPS) por debajo para llegar a tu PC y actualiza tu dirección cifrada en el portal.\n• Muy importante: guarda en favoritos el link del portal (el-ronin.github.io/Javier-Proyect/#...), NO la dirección temporal *.trycloudflare.com que aparece en el navegador después de redirigir (esa cambia al reiniciar).\n• Puedes pulsar el código QR para ampliarlo y escanearlo mejor."
    },
    portal_key: {
        title: "Llave del Link Permanente",
        body: "La llave es el texto que sigue al '#' del link y solo existe en tu PC y en tus dispositivos. Si crees que el link se filtró, regenera la llave: el link anterior deja de funcionar al instante y se crea uno nuevo (tendrás que volver a guardarlo)."
    },
    assistant: {
        title: "Asistente J.A.V.I.E.R. (Local vs API)",
        body: "Elige cómo piensa el chat del panel web:\n\n• Local 1B–3B (Bajo demanda): Se ejecuta 100% en tu PC sin cuentas ni internet. Solo se carga en RAM cuando envías un mensaje y se descarga automáticamente (0 MB RAM) tras unos minutos sin uso.\n\n• API Gratuita (Gemini / Groq / OpenRouter): No ocupa espacio en disco ni RAM en tu PC y responde al instante usando tu propia API key gratuita."
    }
};

let currentState = null;
let toastTimer = null;
let assistantFormInitialized = false;
let currentAssistantMode = "local";
let currentProviders = [];

function api() {
    return window.pywebview && window.pywebview.api ? window.pywebview.api : null;
}

function showToast(msg) {
    const el = document.getElementById("toast");
    if (!el) return;
    el.textContent = msg;
    el.classList.add("is-visible");
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("is-visible"), 2200);
}

function applyTheme(theme) {
    const clean = theme === "light" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", clean);
    const icon = document.getElementById("theme-icon");
    const text = document.getElementById("theme-text");
    if (icon) icon.textContent = clean === "light" ? "🌙" : "☀️";
    if (text) text.textContent = clean === "light" ? "Oscuro" : "Claro";
}

function openInfoModal(title, body) {
    document.getElementById("info-modal-title").textContent = title;
    document.getElementById("info-modal-body").textContent = body;
    document.getElementById("info-modal").classList.add("is-open");
}

function closeInfoModal() {
    document.getElementById("info-modal").classList.remove("is-open");
}

function openQrModal() {
    if (!currentState?.portal?.qr || !currentState?.portal?.enabled || !currentState?.configured) return;
    document.getElementById("qr-modal-img").src = currentState.portal.qr;
    document.getElementById("qr-modal-url").value = currentState.portal.link || "";
    document.getElementById("qr-modal").classList.add("is-open");
}

function closeQrModal() {
    document.getElementById("qr-modal").classList.remove("is-open");
}

function switchTab(tabName) {
    const slider = document.getElementById("tab-slider");
    const isAdv = tabName === "advanced";
    if (slider) slider.classList.toggle("at-advanced", isAdv);

    document.querySelectorAll(".tab-btn").forEach((btn) => {
        const active = btn.dataset.tab === tabName;
        btn.classList.toggle("is-active", active);
        btn.setAttribute("aria-selected", String(active));
    });

    document.getElementById("panel-general").classList.toggle("is-active", !isAdv);
    document.getElementById("panel-advanced").classList.toggle("is-active", isAdv);
}

function renderState(s) {
    if (!s) return;
    currentState = s;

    document.getElementById("edition-pill").textContent = `v${s.version} • ${s.edition}`;
    applyTheme(s.theme);

    const statusTxt = s.alt_port
        ? `● ONLINE • Puerto ${s.port} (alt.)`
        : `● ONLINE • Puerto ${s.port}`;
    document.getElementById("server-status").textContent = statusTxt;

    // Telemetría en vivo
    const t = s.telemetry || {};
    const cpu = Math.round(Number(t.cpu_percent || 0));
    const ram = Math.round(Number(t.ram_percent || 0));
    const gpu = Math.round(Number(t.gpu_percent || 0));
    document.getElementById("m-cpu-val").textContent = `${cpu}%`;
    document.getElementById("m-cpu-bar").style.width = `${Math.min(100, Math.max(0, cpu))}%`;
    document.getElementById("m-ram-val").textContent = `${ram}%`;
    document.getElementById("m-ram-bar").style.width = `${Math.min(100, Math.max(0, ram))}%`;
    document.getElementById("m-gpu-val").textContent = `${gpu}%`;
    document.getElementById("m-gpu-bar").style.width = `${Math.min(100, Math.max(0, gpu))}%`;

    // PIN inicial
    const pinCard = document.getElementById("pin-card");
    if (!s.configured && s.setup_pin) {
        document.getElementById("pin-value").textContent = `PIN: ${s.setup_pin}`;
        pinCard.classList.remove("is-hidden");
    } else {
        pinCard.classList.add("is-hidden");
    }

    // Acceso global
    const gStatus = document.getElementById("global-status");
    const gUrl = document.getElementById("global-url");
    const btnCopy = document.getElementById("btn-copy-global");
    const btnOpen = document.getElementById("btn-open-global");
    const btnRegen = document.getElementById("btn-regen-global");
    const tun = s.tunnel || {};

    gStatus.className = "";
    if (!s.configured) {
        gStatus.classList.add("status-warn");
        gStatus.textContent = "⚠ ACCESO GLOBAL EN ESPERA";
        gUrl.value = "Configura tu contraseña inicial para activar";
        btnCopy.disabled = true;
        btnOpen.disabled = true;
        btnRegen.disabled = true;
    } else if (tun.status === "online" && tun.public_url) {
        gStatus.classList.add("status-online");
        gStatus.textContent = "● ACCESO GLOBAL ACTIVO (HTTPS)";
        gUrl.value = tun.public_url;
        const isHttp = String(tun.public_url).startsWith("http");
        btnCopy.disabled = !isHttp;
        btnOpen.disabled = !isHttp;
        btnRegen.disabled = false;
    } else if (tun.status === "downloading" || tun.status === "connecting") {
        gStatus.classList.add("status-warn");
        gStatus.textContent = "⟳ CONECTANDO ACCESO GLOBAL...";
        gUrl.value = tun.detail || "Conectando...";
        btnCopy.disabled = true;
        btnOpen.disabled = true;
        btnRegen.disabled = true;
    } else if (tun.status === "error") {
        gStatus.classList.add("status-err");
        gStatus.textContent = "✕ ERROR EN TÚNEL GLOBAL";
        gUrl.value = tun.detail || "Error de conexión";
        btnCopy.disabled = true;
        btnOpen.disabled = true;
        btnRegen.disabled = false;
    } else {
        gStatus.classList.add("status-muted");
        gStatus.textContent = "○ ACCESO GLOBAL DESACTIVADO";
        gUrl.value = "Activa el interruptor inferior para generar un link HTTPS";
        btnCopy.disabled = true;
        btnOpen.disabled = true;
        btnRegen.disabled = true;
    }

    // Link permanente (portal)
    renderPortal(s);

    // Switches
    document.getElementById("sw-startup").checked = Boolean(s.startup_enabled);
    document.getElementById("sw-tunnel").checked = Boolean(s.tunnel_enabled);
    document.getElementById("sw-portal").checked = Boolean(s.portal && s.portal.enabled);

    // Pestaña Avanzado
    document.getElementById("adv-local-url").textContent = s.local_url;
    document.getElementById("adv-lan-url").textContent = s.lan_url;
    document.getElementById("adv-port-mode").textContent = s.alt_port
        ? `Alternativo automático (${s.port})`
        : `Predeterminado (${s.port})`;
    document.getElementById("adv-tunnel-mode").textContent = `Modo actual: ${s.tunnel_mode}`;

    // Asistente J.A.V.I.E.R.
    renderAssistant(s.assistant);

    // Modal de actualización
    renderUpdateModal(s.update);
}

function setAssistantModeUI(mode) {
    currentAssistantMode = mode === "api" ? "api" : "local";
    document.querySelectorAll(".asst-mode-pill").forEach((btn) => {
        btn.classList.toggle("is-active", btn.dataset.asstMode === currentAssistantMode);
    });
    document.getElementById("asst-local-panel").classList.toggle("is-hidden", currentAssistantMode !== "local");
    document.getElementById("asst-api-panel").classList.toggle("is-hidden", currentAssistantMode !== "api");
}

function populateApiModels(providerId, selectedModel) {
    const select = document.getElementById("asst-api-model");
    if (!select) return;
    const prov = currentProviders.find((p) => p.id === providerId) || currentProviders[0];
    if (!prov) return;

    select.innerHTML = "";
    (prov.models || []).forEach((m) => {
        const opt = document.createElement("option");
        opt.value = m.id;
        opt.textContent = m.name;
        select.appendChild(opt);
    });
    const valid = (prov.models || []).some((m) => m.id === selectedModel);
    select.value = valid ? selectedModel : prov.default_model;
}

function collectAssistantConfig(extra = {}) {
    return {
        activo: document.getElementById("sw-assistant-active").checked,
        modo: currentAssistantMode,
        modelo_local: document.getElementById("asst-local-model").value,
        inactividad_min: Number(document.getElementById("asst-idle-min").value),
        proveedor_api: document.getElementById("asst-api-provider").value,
        modelo_api: document.getElementById("asst-api-model").value,
        ...extra,
    };
}

function renderAssistant(asst) {
    if (!asst || !document.getElementById("asst-card")) return;
    if (Array.isArray(asst.providers) && asst.providers.length > 0) {
        currentProviders = asst.providers;
    }

    if (!assistantFormInitialized) {
        document.getElementById("sw-assistant-active").checked = Boolean(asst.activo);
        setAssistantModeUI(asst.modo || "local");
        document.getElementById("asst-local-model").value = asst.modelo_local || "qwen2.5-3b";
        document.getElementById("asst-idle-min").value = String(
            asst.inactividad_min !== undefined ? asst.inactividad_min : 5
        );
        const provSel = document.getElementById("asst-api-provider");
        provSel.value = asst.proveedor_api || "gemini";
        populateApiModels(provSel.value, asst.modelo_api);
        assistantFormInitialized = true;
    }

    // Actualizaciones en vivo (estado local, descargas y clave guardada)
    const loc = asst.local || {};
    const statusBadge = document.getElementById("asst-local-status");
    const dlWrap = document.getElementById("asst-dl-wrap");
    const dlBar = document.getElementById("asst-dl-bar");
    const dlText = document.getElementById("asst-dl-text");
    const btnDl = document.getElementById("btn-asst-download");
    const btnUnload = document.getElementById("btn-asst-unload");
    const btnDel = document.getElementById("btn-asst-delete");

    statusBadge.className = "asst-status-badge";
    if (loc.status === "running") {
        statusBadge.classList.add("is-online");
    } else if (loc.status === "downloading" || loc.status === "starting") {
        statusBadge.classList.add("is-warn");
    } else if (loc.status === "error") {
        statusBadge.classList.add("is-err");
    } else if (loc.status === "idle") {
        statusBadge.classList.add("is-online");
    } else {
        statusBadge.classList.add("is-muted");
    }
    statusBadge.textContent = loc.detail || "Modelo local no descargado";

    if (loc.downloading) {
        dlWrap.classList.remove("is-hidden");
        dlBar.style.width = `${Math.round(loc.download_pct || 0)}%`;
        dlText.textContent = loc.download_stage || "Descargando...";
    } else {
        dlWrap.classList.add("is-hidden");
    }

    const selectedModel = document.getElementById("asst-local-model").value;
    const isInstalled = Array.isArray(loc.installed_models) && loc.installed_models.includes(selectedModel);
    const isThisReady = Boolean(loc.runtime_ready && isInstalled);

    btnDl.disabled = Boolean(loc.downloading) || isThisReady;
    btnDl.textContent = isThisReady ? "Modelo descargado" : "Descargar modelo";
    btnUnload.disabled = !loc.running_model;
    btnDel.disabled = Boolean(loc.downloading) || !isInstalled;

    const keyInput = document.getElementById("asst-api-key");
    keyInput.placeholder = asst.has_api_key
        ? `Guardada (${asst.api_key_masked}) — escribe para cambiar`
        : "Pega tu API key aquí";
    document.getElementById("btn-asst-clear-key").disabled = !asst.has_api_key;
}

function formatAgo(epochSeconds) {
    if (!epochSeconds) return "Aún no publicado";
    const diff = Math.max(0, Math.floor(Date.now() / 1000 - epochSeconds));
    if (diff < 60) return "hace instantes";
    if (diff < 3600) return `hace ${Math.floor(diff / 60)} min`;
    return `hace ${Math.floor(diff / 3600)} h`;
}

function renderPortal(s) {
    const p = s.portal || {};
    const st = p.state || {};
    const tun = s.tunnel || {};
    const status = document.getElementById("portal-status");
    const urlField = document.getElementById("portal-url");
    const detail = document.getElementById("portal-detail");
    const qrWrap = document.getElementById("portal-qr-wrap");
    const qrImg = document.getElementById("portal-qr");
    const btnCopy = document.getElementById("btn-copy-portal");
    const btnOpen = document.getElementById("btn-open-portal");

    const usable = Boolean(s.configured && p.enabled && p.link);
    status.className = "";

    if (!s.configured) {
        status.classList.add("status-warn");
        status.textContent = "⚠ LINK PERMANENTE EN ESPERA";
        urlField.value = "Configura tu contraseña inicial para activarlo";
        detail.textContent = "Se generará tu link y código QR al terminar la configuración.";
    } else if (!p.enabled) {
        status.classList.add("status-muted");
        status.textContent = "○ LINK PERMANENTE DESACTIVADO";
        urlField.value = "Actívalo con el interruptor inferior";
        detail.textContent = "Mientras esté desactivado, el portal no recibe la dirección de tu PC.";
    } else if (!s.tunnel_enabled) {
        status.classList.add("status-warn");
        status.textContent = "○ PAUSADO (REQUIERE ACCESO GLOBAL)";
        urlField.value = p.link;
        detail.textContent = "Activa 'Acceso Global (Cloudflare HTTPS)' para que el Link Permanente conecte con tu PC.";
    } else if (st.status === "published" && tun.status === "online") {
        status.classList.add("status-online");
        status.textContent = "● LINK PERMANENTE ACTIVO";
        urlField.value = p.link;
        detail.textContent = "Guarda ESTE link en favoritos (no el .trycloudflare.com). Pulsa el QR para ampliarlo.";
    } else if (st.status === "error") {
        status.classList.add("status-err");
        status.textContent = "✕ SIN CONEXIÓN CON EL PORTAL";
        urlField.value = p.link;
        detail.textContent = `${st.detail || "Reintentando..."} El link funciona, pero mostrará "esperando" hasta que se actualice.`;
    } else {
        status.classList.add("status-warn");
        status.textContent = "⟳ ACTUALIZANDO LINK PERMANENTE...";
        urlField.value = p.link;
        detail.textContent = tun.status === "online"
            ? (st.detail || "Publicando la dirección cifrada...")
            : "El portal mostrará la pantalla de espera hasta que el túnel esté listo.";
    }

    btnCopy.disabled = !usable;
    btnOpen.disabled = !usable;

    const qr = usable ? p.qr : null;
    qrWrap.classList.toggle("is-empty", !qr);
    if (qr && qrImg.dataset.src !== qr) {
        qrImg.dataset.src = qr;
        qrImg.src = qr;
    }
    const qrModal = document.getElementById("qr-modal");
    if (qrModal && qrModal.classList.contains("is-open") && qr) {
        document.getElementById("qr-modal-img").src = qr;
        document.getElementById("qr-modal-url").value = p.link || "";
    }

    // Pestaña Avanzado
    const advState = document.getElementById("adv-portal-state");
    if (advState) {
        advState.textContent = !p.enabled ? "Desactivado" : (st.detail || "--");
        document.getElementById("adv-portal-last").textContent = formatAgo(st.last_publish);
    }
}

function renderUpdateModal(upd) {
    const modal = document.getElementById("update-modal");
    if (!upd || !upd.visible) {
        modal.classList.remove("is-open");
        return;
    }
    document.getElementById("upd-title").textContent = `Nueva versión disponible: v${upd.latest_version}`;
    document.getElementById("upd-sub").textContent = `Versión actual: v${upd.current_version} • Edición ${currentState ? currentState.edition : ""}`;
    document.getElementById("upd-notes").textContent = upd.release_notes || "Mejoras generales y correcciones.";

    const progWrap = document.getElementById("upd-progress-wrap");
    const btnNow = document.getElementById("btn-upd-now");
    const btnLater = document.getElementById("btn-upd-later");

    if (upd.downloading) {
        progWrap.classList.remove("is-hidden");
        document.getElementById("upd-bar").style.width = `${Math.round(upd.progress || 0)}%`;
        document.getElementById("upd-status").textContent = upd.status_text || "Descargando...";
        btnNow.disabled = true;
        btnLater.disabled = true;
    } else {
        progWrap.classList.add("is-hidden");
        btnNow.disabled = false;
        btnLater.disabled = false;
        if (upd.error) {
            showToast(`Error: ${upd.error}`);
        }
    }
    modal.classList.add("is-open");
}

async function pollState() {
    const bridge = api();
    if (!bridge) return;
    try {
        const s = await bridge.get_state();
        renderState(s);
    } catch (e) {}
}

function bindEvents() {
    // Pestañas
    document.querySelectorAll(".tab-btn").forEach((btn) => {
        btn.addEventListener("click", () => switchTab(btn.dataset.tab));
    });

    // Tema suave sin parpadeo
    document.getElementById("btn-theme").addEventListener("click", async () => {
        const next = document.documentElement.getAttribute("data-theme") === "light" ? "dark" : "light";
        applyTheme(next);
        const bridge = api();
        if (bridge) await bridge.set_theme(next);
    });

    // Controles de ventana
    document.getElementById("btn-minimize").addEventListener("click", () => api()?.minimize_window());
    document.getElementById("btn-hide").addEventListener("click", () => api()?.hide_window());
    document.getElementById("btn-quit").addEventListener("click", () => api()?.quit_app());

    // Acciones principales
    document.getElementById("btn-open-local").addEventListener("click", () => {
        if (currentState) api()?.open_url(currentState.local_url);
    });
    document.getElementById("btn-open-setup").addEventListener("click", () => {
        if (currentState) api()?.open_url(`${currentState.local_url}/setup`);
    });
    document.getElementById("btn-copy-lan").addEventListener("click", async () => {
        if (!currentState) return;
        await api()?.copy_text(currentState.lan_url);
        showToast("✓ URL de red local copiada");
    });

    // Acceso global
    document.getElementById("btn-copy-global").addEventListener("click", async () => {
        const url = currentState?.tunnel?.public_url;
        if (!url) return;
        await api()?.copy_text(url);
        showToast("✓ Link global HTTPS copiado");
    });
    document.getElementById("btn-open-global").addEventListener("click", () => {
        const url = currentState?.tunnel?.public_url;
        if (url && url.startsWith("http")) api()?.open_url(url);
    });
    document.getElementById("btn-regen-global").addEventListener("click", async () => {
        await api()?.regen_tunnel();
        showToast("⟳ Generando nuevo link global...");
    });
    document.getElementById("btn-adv-regen").addEventListener("click", async () => {
        await api()?.regen_tunnel();
        showToast("⟳ Regenerando túnel Cloudflare...");
    });

    // Link permanente
    document.getElementById("btn-copy-portal").addEventListener("click", async () => {
        const link = currentState?.portal?.link;
        if (!link) return;
        await api()?.copy_text(link);
        showToast("✓ Link permanente copiado");
    });
    document.getElementById("btn-open-portal").addEventListener("click", () => {
        const link = currentState?.portal?.link;
        if (link) api()?.open_url(link);
    });
    document.getElementById("sw-portal").addEventListener("change", async (e) => {
        const wasTunnelOff = !currentState?.tunnel_enabled;
        const res = await api()?.set_portal(e.target.checked);
        if (e.target.checked && (wasTunnelOff || res?.tunnel_enabled)) {
            showToast(wasTunnelOff
                ? "✓ Link permanente y Acceso Global (Cloudflare) activados"
                : "✓ Link permanente activado");
        } else {
            showToast(e.target.checked ? "✓ Link permanente activado" : "Link permanente desactivado");
        }
        pollState();
    });

    const qrWrap = document.getElementById("portal-qr-wrap");
    qrWrap.addEventListener("click", openQrModal);
    qrWrap.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            openQrModal();
        }
    });
    document.getElementById("btn-qr-close").addEventListener("click", closeQrModal);
    document.getElementById("btn-qr-done").addEventListener("click", closeQrModal);
    document.getElementById("btn-qr-copy").addEventListener("click", async () => {
        const link = currentState?.portal?.link;
        if (!link) return;
        await api()?.copy_text(link);
        showToast("✓ Link permanente copiado");
    });
    document.getElementById("qr-modal").addEventListener("click", (e) => {
        if (e.target.id === "qr-modal") closeQrModal();
    });

    const btnRegenKey = document.getElementById("btn-regen-portal-key");
    const regenLabel = btnRegenKey.textContent;
    let regenArmed = null;
    btnRegenKey.addEventListener("click", async () => {
        if (!regenArmed) {
            btnRegenKey.textContent = "¿Seguro? Pulsa otra vez para confirmar";
            regenArmed = setTimeout(() => {
                regenArmed = null;
                btnRegenKey.textContent = regenLabel;
            }, 4000);
            return;
        }
        clearTimeout(regenArmed);
        regenArmed = null;
        btnRegenKey.textContent = regenLabel;
        await api()?.regen_portal_key();
        showToast("⟳ Llave regenerada: el link anterior ya no funciona");
    });

    // Switches
    document.getElementById("sw-startup").addEventListener("change", async (e) => {
        await api()?.set_startup(e.target.checked);
        showToast(e.target.checked ? "✓ Inicio con Windows activado" : "Inicio con Windows desactivado");
    });
    document.getElementById("sw-tunnel").addEventListener("change", async (e) => {
        await api()?.set_tunnel(e.target.checked);
        if (!e.target.checked && currentState?.portal?.enabled) {
            showToast("Acceso global desactivado (Link Permanente en pausa)");
        } else {
            showToast(e.target.checked ? "✓ Acceso global activado" : "Acceso global desactivado");
        }
        pollState();
    });

    // Avanzado
    document.getElementById("btn-open-data").addEventListener("click", () => api()?.open_data_dir());
    document.getElementById("btn-open-logs").addEventListener("click", () => api()?.open_logs());

    // Asistente J.A.V.I.E.R. (Avanzado)
    if (document.getElementById("asst-card")) {
        const saveAssistant = async (extra = {}, toastMsg = "") => {
            const res = await api()?.save_assistant_config(collectAssistantConfig(extra));
            if (res && res.assistant) {
                renderAssistant(res.assistant);
            }
            if (toastMsg) showToast(toastMsg);
        };

        document.getElementById("sw-assistant-active").addEventListener("change", (e) => {
            saveAssistant({}, e.target.checked ? "✓ Asistente activado" : "Asistente desactivado");
        });

        document.querySelectorAll(".asst-mode-pill").forEach((btn) => {
            btn.addEventListener("click", () => {
                setAssistantModeUI(btn.dataset.asstMode);
                saveAssistant({}, btn.dataset.asstMode === "api" ? "Modo API seleccionado" : "Modo Local seleccionado");
            });
        });

        document.getElementById("asst-local-model").addEventListener("change", () => {
            saveAssistant({}, "Modelo local actualizado");
            pollState();
        });

        document.getElementById("asst-idle-min").addEventListener("change", () => {
            saveAssistant({}, "Tiempo de reposo actualizado");
        });

        document.getElementById("btn-asst-download").addEventListener("click", async () => {
            const modelId = document.getElementById("asst-local-model").value;
            await saveAssistant({});
            const res = await api()?.download_local_model(modelId);
            showToast(res?.message || "Iniciando descarga...");
            pollState();
        });

        document.getElementById("btn-asst-cancel-dl").addEventListener("click", async () => {
            await api()?.cancel_local_download();
            showToast("Cancelando descarga...");
            pollState();
        });

        document.getElementById("btn-asst-unload").addEventListener("click", async () => {
            const res = await api()?.unload_local_model();
            showToast(res?.message || "Modelo en reposo");
            pollState();
        });

        document.getElementById("btn-asst-delete").addEventListener("click", async () => {
            const modelId = document.getElementById("asst-local-model").value;
            const res = await api()?.delete_local_model(modelId);
            showToast(res?.message || "Modelo eliminado");
            pollState();
        });

        document.getElementById("asst-api-provider").addEventListener("change", (e) => {
            populateApiModels(e.target.value, "");
            document.getElementById("asst-api-status").textContent = "";
            saveAssistant({}, "Proveedor actualizado");
        });

        document.getElementById("asst-api-model").addEventListener("change", () => {
            saveAssistant({}, "Modelo de API actualizado");
        });

        document.getElementById("btn-asst-get-key").addEventListener("click", () => {
            const provId = document.getElementById("asst-api-provider").value;
            const prov = currentProviders.find((p) => p.id === provId);
            const url = prov?.key_url || "https://aistudio.google.com/apikey";
            api()?.open_url(url);
        });

        document.getElementById("btn-asst-eye").addEventListener("click", () => {
            const inp = document.getElementById("asst-api-key");
            inp.type = inp.type === "password" ? "text" : "password";
        });

        document.getElementById("btn-asst-test").addEventListener("click", async () => {
            const prov = document.getElementById("asst-api-provider").value;
            const model = document.getElementById("asst-api-model").value;
            const keyInput = document.getElementById("asst-api-key");
            const typedKey = keyInput.value.trim();
            const statusEl = document.getElementById("asst-api-status");

            statusEl.className = "asst-api-status";
            statusEl.textContent = "Guardando y verificando conexión...";

            const extra = typedKey ? { api_key: typedKey } : {};
            await saveAssistant(extra);
            if (typedKey) keyInput.value = "";

            const res = await api()?.test_assistant_api(prov, typedKey, model);
            if (res?.ok) {
                statusEl.classList.add("is-ok");
                statusEl.textContent = `✓ ${res.message}`;
                showToast("✓ API lista para usar");
            } else {
                statusEl.classList.add("is-err");
                statusEl.textContent = `✕ ${res?.message || "No se pudo verificar la API."}`;
            }
            pollState();
        });

        document.getElementById("btn-asst-clear-key").addEventListener("click", async () => {
            document.getElementById("asst-api-key").value = "";
            document.getElementById("asst-api-status").textContent = "";
            await saveAssistant({ clear_api_key: true }, "API key eliminada");
            pollState();
        });
    }

    // Actualizaciones
    document.getElementById("btn-check-updates").addEventListener("click", async () => {
        showToast("Buscando actualizaciones en GitHub...");
        const res = await api()?.check_updates();
        if (res && res.message) {
            openInfoModal("Actualizaciones", res.message);
        }
    });
    document.getElementById("btn-upd-now").addEventListener("click", () => api()?.start_update());
    document.getElementById("btn-upd-later").addEventListener("click", () => api()?.dismiss_update());

    // Ayuda (?)
    document.getElementById("btn-help-main").addEventListener("click", () => {
        openInfoModal(HELP_CONTENT.main.title, HELP_CONTENT.main.body);
    });
    document.querySelectorAll(".help-dot").forEach((btn) => {
        btn.addEventListener("click", (e) => {
            e.preventDefault();
            e.stopPropagation();
            const item = HELP_CONTENT[btn.dataset.help];
            if (item) openInfoModal(item.title, item.body);
        });
    });

    document.getElementById("btn-info-close").addEventListener("click", closeInfoModal);
    document.getElementById("btn-info-ok").addEventListener("click", closeInfoModal);
    document.getElementById("info-modal").addEventListener("click", (e) => {
        if (e.target.id === "info-modal") closeInfoModal();
    });
    document.addEventListener("keydown", (e) => {
        if (e.key === "Escape") {
            closeInfoModal();
            closeQrModal();
        }
    });
}

window.addEventListener("pywebviewready", () => {
    pollState();
    setInterval(pollState, 1000);
});

document.addEventListener("DOMContentLoaded", () => {
    applyTheme(document.documentElement.getAttribute("data-theme") || "dark");
    bindEvents();
    if (api()) {
        pollState();
        setInterval(pollState, 1000);
    }
});
