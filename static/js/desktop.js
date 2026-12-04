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
        body: "Este link NO cambia nunca, aunque el túnel de Cloudflare genere una dirección nueva cada vez que enciendes tu PC.\n\nAl arrancar, J.A.V.I.E.R. publica la dirección actual del túnel CIFRADA (AES-256-GCM). El portal la descifra en tu navegador con la llave que va después del '#', espera en vivo si tu PC aún no está lista y te redirige al panel.\n\nEscanea el QR con tu celular o guárdalo en favoritos. Quien tenga el link podrá llegar a la pantalla de login, así que compártelo solo con quien confíes."
    },
    portal_key: {
        title: "Llave del Link Permanente",
        body: "La llave es el texto que sigue al '#' del link y solo existe en tu PC y en tus dispositivos. Si crees que el link se filtró, regenera la llave: el link anterior deja de funcionar al instante y se crea uno nuevo (tendrás que volver a guardarlo)."
    }
};

let currentState = null;
let toastTimer = null;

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

    // Modal de actualización
    renderUpdateModal(s.update);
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
    } else if (st.status === "published" && tun.status === "online") {
        status.classList.add("status-online");
        status.textContent = "● LINK PERMANENTE ACTIVO";
        urlField.value = p.link;
        detail.textContent = "Siempre lleva a tu PC. Guárdalo o escanea el QR con tu celular.";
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
        await api()?.set_portal(e.target.checked);
        showToast(e.target.checked ? "✓ Link permanente activado" : "Link permanente desactivado");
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
        showToast(e.target.checked ? "✓ Acceso global activado" : "Acceso global desactivado");
    });

    // Avanzado
    document.getElementById("btn-open-data").addEventListener("click", () => api()?.open_data_dir());
    document.getElementById("btn-open-logs").addEventListener("click", () => api()?.open_logs());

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
        if (e.key === "Escape") closeInfoModal();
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
