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
        title: "Acceso Global y Link Permanente",
        body: "J.A.V.I.E.R. combina el túnel cifrado de Cloudflare HTTPS con un Link Permanente y código QR que NUNCA cambian.\n\n• Cómo funciona: al activar el interruptor, Cloudflare crea un túnel seguro y J.A.V.I.E.R. actualiza automáticamente tu dirección cifrada (AES-256-GCM) en el portal.\n• Muy importante: guarda en favoritos el link permanente (el-ronin.github.io/Javier-Proyect/#...), NO la dirección temporal *.trycloudflare.com que aparece tras redirigir.\n• Pulsa el QR para ampliarlo o 'Nuevo Túnel' si deseas rotar la dirección temporal de Cloudflare."
    },
    portal_key: {
        title: "Llave del Link Permanente",
        body: "La llave es el texto que sigue al '#' del link y solo existe en tu PC y en tus dispositivos. Si crees que el link se filtró, regenera la llave: el link anterior deja de funcionar al instante y se crea uno nuevo (tendrás que volver a guardarlo)."
    },
    assistant: {
        title: "Asistente J.A.V.I.E.R. (Local vs API)",
        body: "Elige cómo piensa el chat del panel web:\n\n• Local 1B–3B (Bajo demanda): Se ejecuta 100% en tu PC sin cuentas ni internet. Solo se carga en RAM cuando envías un mensaje y se descarga automáticamente (0 MB RAM) tras unos minutos sin uso.\n\n• API Externa (Gemini / Groq / OpenRouter / Cerebras / Mistral / GitHub / OpenAI / DeepSeek): No ocupa espacio en disco ni RAM en tu PC y responde al instante usando tu propia API key."
    },
    models_hw: {
        title: "Compatibilidad de Hardware y Motor Local",
        body: "J.A.V.I.E.R. analiza la arquitectura, cuantización y capas del modelo GGUF frente a la CPU, RAM disponible y VRAM dedicada de tu equipo.\n\n• Puedes configurar cada modelo individualmente (ventana de tokens y uso de CPU o GPU dedicada) desde el botón 'Configurar'.\n• El motor llama.cpp se descarga desde GitHub Releases (ggml-org/llama.cpp) o se extrae desde paquetes locales si existen en ai/bundles."
    },
    models_custom: {
        title: "Incorporar Modelos Propios (.gguf)",
        body: "Puedes añadir tus propios modelos en formato GGUF de tres formas:\n\n1. Importar un archivo .gguf o .zip desde tu equipo.\n2. Descargar directamente desde un enlace HTTPS de Hugging Face o GitHub Releases.\n3. Copiar manualmente cualquier archivo .gguf en la carpeta ai/models y pulsar 'Actualizar lista'."
    }
};

let currentState = null;
let toastTimer = null;
let assistantFormInitialized = false;
let currentAssistantMode = "local";
let currentProviders = [];
let hasSavedApiKey = false;
let clearTunnelTokenArmed = false;
let lastModelsRenderSig = "";
let mcfgState = {
    modelId: null,
    draft: null,
    evaluation: null,
    hardware: null,
};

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
    const text = document.getElementById("theme-text");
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

async function openSettingsModal() {
    const bridge = api();
    const modal = document.getElementById("settings-modal");
    const statusEl = document.getElementById("cfg-save-status");
    if (!modal || !bridge) return;

    clearTunnelTokenArmed = false;
    statusEl.className = "asst-api-status";
    statusEl.textContent = "";
    document.getElementById("cfg-new-pass").value = "";
    document.getElementById("cfg-confirm-pass").value = "";

    const res = await bridge.get_visual_settings();
    document.getElementById("cfg-host").value = res.host || "0.0.0.0";
    document.getElementById("cfg-port").value = String(res.puerto || currentState?.port || "");
    document.getElementById("cfg-domain").value = res.dominio_fijo || "";

    const tokenInput = document.getElementById("cfg-tunnel-token");
    tokenInput.value = "";
    tokenInput.type = "password";
    tokenInput.placeholder = res.has_tunnel_token
        ? `Guardado (${res.tunnel_token_masked}) — escribe para cambiar`
        : "Vacío para Quick Tunnel automático";
    document.getElementById("btn-cfg-clear-token").disabled = !res.has_tunnel_token;

    const maxMbInput = document.getElementById("cfg-max-mb");
    if (maxMbInput && res.max_archivo_mb !== undefined) {
        maxMbInput.value = String(res.max_archivo_mb);
    }

    const pathInput = document.getElementById("cfg-settings-path");
    if (pathInput) {
        pathInput.value = res.config_path || "";
    }

    modal.classList.add("is-open");
}

function closeSettingsModal() {
    const modal = document.getElementById("settings-modal");
    if (modal) modal.classList.remove("is-open");
}

function switchTab(tabName) {
    const slider = document.getElementById("tab-slider");
    const isModels = tabName === "models" && Boolean(document.getElementById("panel-models"));
    const isAdv = tabName === "advanced";
    if (slider) {
        slider.classList.toggle("at-models", isModels);
        slider.classList.toggle("at-advanced", isAdv);
    }

    document.querySelectorAll(".tab-btn").forEach((btn) => {
        const active = btn.dataset.tab === (isModels ? "models" : (isAdv ? "advanced" : "general"));
        btn.classList.toggle("is-active", active);
        btn.setAttribute("aria-selected", String(active));
    });

    document.getElementById("panel-general")?.classList.toggle("is-active", !isModels && !isAdv);
    document.getElementById("panel-models")?.classList.toggle("is-active", isModels);
    document.getElementById("panel-advanced")?.classList.toggle("is-active", isAdv);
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

    // Acceso Global Unificado (Link Permanente + QR + Cloudflare)
    renderPortal(s);

    // Switches unificados
    document.getElementById("sw-startup").checked = Boolean(s.startup_enabled);
    document.getElementById("sw-global").checked = Boolean(
        s.global_enabled !== undefined ? s.global_enabled : s.tunnel_enabled
    );

    // Pestaña Avanzado
    document.getElementById("adv-local-url").textContent = s.local_url;
    document.getElementById("adv-lan-url").textContent = s.lan_url;
    document.getElementById("adv-port-mode").textContent = s.alt_port
        ? `Alternativo automático (${s.port})`
        : `Predeterminado (${s.port})`;
    document.getElementById("adv-tunnel-mode").textContent = `Modo actual: ${s.tunnel_mode}`;
    const advTunnelUrl = document.getElementById("adv-tunnel-url");
    if (advTunnelUrl) {
        const tun = s.tunnel || {};
        advTunnelUrl.textContent = tun.status === "online" && tun.public_url
            ? tun.public_url
            : (tun.detail || "Inactivo");
    }

    // Asistente J.A.V.I.E.R.
    renderAssistant(s.assistant);
    renderModelsPanel(s);

    // Modal de actualización
    renderUpdateModal(s.update);
}

function setAssistantModeUI(mode) {
    currentAssistantMode = mode === "api" ? "api" : "local";
    const slider = document.getElementById("asst-mode-slider");
    if (slider) slider.classList.toggle("at-api", currentAssistantMode === "api");
    document.querySelectorAll(".asst-mode-pill").forEach((btn) => {
        btn.classList.toggle("is-active", btn.dataset.asstMode === currentAssistantMode);
    });
    document.getElementById("asst-local-panel").classList.toggle("is-hidden", currentAssistantMode !== "local");
    document.getElementById("asst-api-panel").classList.toggle("is-hidden", currentAssistantMode !== "api");
}

function renderSavedApisBar(asst, onSelectProvider) {
    const wrap = document.getElementById("asst-saved-apis-wrap");
    const bar = document.getElementById("asst-saved-apis-bar");
    if (!wrap || !bar) return;

    const saved = currentProviders.filter((p) => p.has_key);
    if (saved.length === 0) {
        wrap.classList.add("is-hidden");
        bar.innerHTML = "";
        return;
    }

    const activeProv = document.getElementById("asst-api-provider")?.value || asst?.proveedor_api || "";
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
            if (typeof onSelectProvider === "function") {
                onSelectProvider(p);
            }
        });
        bar.appendChild(pill);
    });
    wrap.classList.remove("is-hidden");
}

function updateApiModelVisibility() {
    const group = document.getElementById("asst-api-model-group");
    const hint = document.getElementById("asst-api-key-hint");
    const keyInput = document.getElementById("asst-api-key");
    if (!group || !keyInput) return;
    const hasKey = hasSavedApiKey || Boolean(keyInput.value.trim());
    group.classList.toggle("is-hidden", !hasKey);
    if (hint) hint.classList.toggle("is-hidden", hasKey);
}

function populateApiModels(providerId, selectedModel, customModels = null) {
    const select = document.getElementById("asst-api-model");
    if (!select) return;
    const prov = currentProviders.find((p) => p.id === providerId) || currentProviders[0];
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
        const defaultLocal = asst.default_local_model || asst.local?.default_model || asst.local?.catalog?.[0]?.id || "";
        document.getElementById("asst-local-model").value = asst.modelo_local || defaultLocal;
        document.getElementById("asst-idle-min").value = String(
            asst.inactividad_min !== undefined ? asst.inactividad_min : 5
        );
        const provSel = document.getElementById("asst-api-provider");
        if (currentProviders.length > 0) {
            provSel.innerHTML = "";
            currentProviders.forEach((p) => {
                const opt = document.createElement("option");
                opt.value = p.id;
                opt.textContent = p.name;
                provSel.appendChild(opt);
            });
        }
        const defaultProv = asst.default_api_provider || currentProviders[0]?.id || "";
        provSel.value = asst.proveedor_api || defaultProv;
        populateApiModels(provSel.value, asst.modelo_api);
        assistantFormInitialized = true;
    }

    // Actualizaciones en vivo (estado local, descargas y clave guardada)
    const loc = asst.local || {};
    const modelSelect = document.getElementById("asst-local-model");
    if (modelSelect && Array.isArray(loc.catalog) && loc.catalog.length > 0) {
        const sig = loc.catalog.map((c) => `${c.id}:${c.installed}`).join("|");
        if (modelSelect.dataset.sig !== sig) {
            const defaultLocal = asst.default_local_model || loc.default_model || loc.catalog[0]?.id || "";
            const prevVal = asst.modelo_local || modelSelect.value || defaultLocal;
            modelSelect.innerHTML = "";
            loc.catalog.forEach((c) => {
                const opt = document.createElement("option");
                opt.value = c.id;
                opt.textContent = c.is_custom
                    ? `${c.short_name || c.name} · Personalizado`
                    : `${c.name}`;
                modelSelect.appendChild(opt);
            });
            modelSelect.value = loc.catalog.some((c) => c.id === prevVal) ? prevVal : defaultLocal;
            modelSelect.dataset.sig = sig;
        } else if (asst.modelo_local && modelSelect.value !== asst.modelo_local) {
            modelSelect.value = asst.modelo_local;
        }
    }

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
    const provSelVal = document.getElementById("asst-api-provider")?.value || asst.proveedor_api;
    const provObj = currentProviders.find((p) => p.id === provSelVal);
    hasSavedApiKey = provObj && provObj.has_key !== undefined ? Boolean(provObj.has_key) : Boolean(asst.has_api_key);
    const masked = provObj && provObj.key_masked !== undefined ? provObj.key_masked : (asst.api_key_masked || "");
    keyInput.placeholder = hasSavedApiKey
        ? `Guardada (${masked}) — escribe para cambiar`
        : "Pega tu API key aquí";
    document.getElementById("btn-asst-clear-key").disabled = !hasSavedApiKey;
    updateApiModelVisibility();
    renderSavedApisBar(asst, window.__selectSavedApiDesktop);
}

function renderModelsPanel(s) {
    const panel = document.getElementById("panel-models");
    if (!panel || !s || !s.assistant) return;

    const asst = s.assistant;
    const loc = asst.local || {};
    const hw = s.hardware || {};

    // 1. Recursos del equipo y motor
    const cpuEl = document.getElementById("hw-cpu-val");
    const ramEl = document.getElementById("hw-ram-val");
    const gpuEl = document.getElementById("hw-gpu-val");
    const rtEl = document.getElementById("hw-runtime-val");
    const btnRtInstall = document.getElementById("btn-runtime-install");

    if (cpuEl) {
        cpuEl.textContent = hw.cpu_name
            ? `${hw.cpu_name} · ${hw.cpu_physical_cores || "--"}N/${hw.cpu_logical_cores || "--"}H`
            : "Detectando...";
        cpuEl.title = cpuEl.textContent;
    }
    if (ramEl) {
        ramEl.textContent = hw.ram_total_gb
            ? `${hw.ram_available_gb} GB libres / ${hw.ram_total_gb} GB`
            : "-- GB";
    }
    if (gpuEl) {
        if (hw.has_dedicated_gpu) {
            gpuEl.textContent = `${hw.gpu_name} · ${hw.vram_total_gb} GB VRAM`;
            gpuEl.title = gpuEl.textContent;
        } else {
            gpuEl.textContent = hw.gpu_name || "Sin GPU dedicada";
        }
    }
    if (rtEl) {
        if (loc.runtime_ready) {
            const bk = loc.runtime_backend === "vulkan" ? "Vulkan GPU" : "CPU";
            rtEl.textContent = `Instalado · ${bk}`;
        } else {
            rtEl.textContent = loc.runtime_bundle_available
                ? "Paquete offline listo"
                : "No instalado";
        }
    }
    if (btnRtInstall) {
        btnRtInstall.disabled = Boolean(loc.downloading);
        if (!loc.runtime_ready) {
            btnRtInstall.textContent = loc.runtime_bundle_available ? "Instalar paquete motor" : "Instalar motor";
        } else if (hw.has_dedicated_gpu && loc.runtime_backend !== "vulkan") {
            btnRtInstall.textContent = "Cambiar a motor Vulkan";
        } else {
            btnRtInstall.textContent = "Reinstalar motor";
        }
    }

    // 2. Ubicación
    const dirInput = document.getElementById("models-dir-path");
    if (dirInput && loc.models_dir) {
        dirInput.value = loc.models_dir;
    }

    // 3. Progreso global en pestaña Modelos
    const dlBox = document.getElementById("models-dl-global");
    const dlBar = document.getElementById("models-dl-bar");
    const dlText = document.getElementById("models-dl-text");
    if (dlBox) {
        if (loc.downloading) {
            dlBox.classList.remove("is-hidden");
            if (dlBar) dlBar.style.width = `${Math.round(loc.download_pct || 0)}%`;
            if (dlText) dlText.textContent = loc.download_stage || "Procesando...";
        } else {
            dlBox.classList.add("is-hidden");
        }
    }

    const installedCount = Array.isArray(loc.installed_models) ? loc.installed_models.length : 0;
    const countPill = document.getElementById("models-count-pill");
    if (countPill) {
        countPill.textContent = installedCount === 1 ? "1 instalado" : `${installedCount} instalados`;
        countPill.className = `asst-status-badge${installedCount > 0 ? " is-online" : ""}`;
    }

    // 4. Biblioteca de modelos (evitar reconstruir DOM si no cambió nada relevante)
    const catalog = Array.isArray(loc.catalog) ? loc.catalog : [];
    const renderSig = JSON.stringify({
        sel: asst.modelo_local,
        rt: loc.runtime_ready,
        dl: loc.downloading,
        dlm: loc.downloading_model,
        run: loc.running_model,
        items: catalog.map((c) => [
            c.id,
            c.installed,
            c.bundle_available,
            c.compatibility?.tier,
            c.config?.ctx_size,
            c.config?.use_gpu,
        ]),
    });
    if (renderSig === lastModelsRenderSig) return;
    lastModelsRenderSig = renderSig;

    const listEl = document.getElementById("models-library-list");
    if (!listEl) return;
    listEl.innerHTML = "";

    const customItems = catalog.filter((c) => c.is_custom);
    const officialItems = catalog.filter((c) => !c.is_custom);

    const appendGroup = (title, items) => {
        if (!items.length) return;
        const lbl = document.createElement("div");
        lbl.className = "models-group-label";
        lbl.textContent = title;
        listEl.appendChild(lbl);

        items.forEach((item) => {
            const isSelected = item.id === asst.modelo_local;
            const isInstalled = Boolean(item.installed);
            const isReady = Boolean(loc.runtime_ready && isInstalled);
            const isThisDownloading = Boolean(loc.downloading && loc.downloading_model === item.id);
            const compat = item.compatibility || {};
            const cfg = item.config || {};

            const card = document.createElement("div");
            card.className = `model-lib-card${isSelected ? " is-selected" : ""}`;

            const top = document.createElement("div");
            top.className = "model-lib-top";

            const titleEl = document.createElement("div");
            titleEl.className = "model-lib-title";
            titleEl.textContent = item.short_name || item.name;
            top.appendChild(titleEl);

            const badges = document.createElement("div");
            badges.className = "model-lib-badges";

            if (item.is_custom) {
                const bc = document.createElement("span");
                bc.className = "m-pill is-custom";
                bc.textContent = "Personalizado";
                badges.appendChild(bc);
            }
            if (isReady) {
                const bi = document.createElement("span");
                bi.className = "m-pill is-installed";
                bi.textContent = "Instalado";
                badges.appendChild(bi);
            } else if (isInstalled && !loc.runtime_ready) {
                const bm = document.createElement("span");
                bm.className = "m-pill";
                bm.textContent = "Falta motor";
                badges.appendChild(bm);
            }
            if (isSelected) {
                const ba = document.createElement("span");
                ba.className = "m-pill is-active";
                ba.textContent = "Activo";
                badges.appendChild(ba);
            }
            if (compat.tier_label) {
                const bf = document.createElement("span");
                bf.className = `m-pill is-fit-${compat.severity || "info"}`;
                bf.textContent = compat.tier_label.split("·")[0].trim();
                bf.title = compat.tier_label;
                badges.appendChild(bf);
            }
            top.appendChild(badges);
            card.appendChild(top);

            const meta = document.createElement("div");
            meta.className = "model-lib-meta";
            const parts = [
                item.size_label || "",
                item.quant || "",
                item.architecture ? item.architecture.toUpperCase() : "",
                `${cfg.ctx_size || 4096} tokens`,
                cfg.use_gpu ? "GPU" : "CPU",
            ].filter(Boolean);
            meta.textContent = parts.join(" · ");
            card.appendChild(meta);

            if (item.description) {
                const desc = document.createElement("div");
                desc.className = "model-lib-desc";
                desc.textContent = item.description;
                card.appendChild(desc);
            }

            const srcRow = document.createElement("div");
            srcRow.className = "model-lib-source";
            const srcTxt = document.createElement("span");
            srcTxt.textContent = `Origen: ${item.source_provider || "Local"}`;
            srcRow.appendChild(srcTxt);
            if (item.repo_url) {
                const srcBtn = document.createElement("button");
                srcBtn.type = "button";
                srcBtn.className = "asst-link-btn";
                srcBtn.textContent = "Ver origen ↗";
                srcBtn.addEventListener("click", () => api()?.open_url(item.repo_url));
                srcRow.appendChild(srcBtn);
            }
            card.appendChild(srcRow);

            const actions = document.createElement("div");
            actions.className = "model-lib-actions";

            if (!isReady) {
                const dlBtn = document.createElement("button");
                dlBtn.type = "button";
                dlBtn.className = "btn btn-primary btn-xs";
                dlBtn.disabled = Boolean(loc.downloading);
                if (isThisDownloading) {
                    dlBtn.textContent = "Instalando...";
                } else if (isInstalled && !loc.runtime_ready) {
                    dlBtn.textContent = "Instalar motor";
                } else if (item.bundle_available) {
                    dlBtn.textContent = "Instalar paquete";
                } else {
                    dlBtn.textContent = "Descargar";
                }
                dlBtn.addEventListener("click", async () => {
                    const res = await api()?.download_local_model(item.id);
                    showToast(res?.message || "Iniciando instalación...");
                    pollState();
                });
                actions.appendChild(dlBtn);
            } else if (!isSelected) {
                const useBtn = document.createElement("button");
                useBtn.type = "button";
                useBtn.className = "btn btn-primary btn-xs";
                useBtn.textContent = "Seleccionar";
                useBtn.addEventListener("click", async () => {
                    const res = await api()?.save_assistant_config(
                        collectAssistantConfig({ modelo_local: item.id })
                    );
                    if (res?.assistant) renderAssistant(res.assistant);
                    showToast("✓ Modelo local seleccionado");
                    pollState();
                });
                actions.appendChild(useBtn);
            }

            const cfgBtn = document.createElement("button");
            cfgBtn.type = "button";
            cfgBtn.className = "btn btn-secondary btn-xs";
            cfgBtn.textContent = "Configurar";
            cfgBtn.addEventListener("click", () => openModelConfigModal(item.id));
            actions.appendChild(cfgBtn);

            if (isInstalled) {
                const delBtn = document.createElement("button");
                delBtn.type = "button";
                delBtn.className = "btn btn-danger btn-xs";
                delBtn.disabled = Boolean(loc.downloading);
                delBtn.textContent = "Eliminar";
                delBtn.addEventListener("click", async () => {
                    const res = await api()?.delete_local_model(item.id);
                    showToast(res?.message || "Modelo eliminado");
                    pollState();
                });
                actions.appendChild(delBtn);
            }

            card.appendChild(actions);
            listEl.appendChild(card);
        });
    };

    appendGroup("Modelos añadidos por el usuario", customItems);
    appendGroup("Catálogo oficial recomendado", officialItems);
}

function setModelCfgGpuUI(useGpu) {
    const isGpu = Boolean(useGpu);
    const slider = document.getElementById("mcfg-gpu-slider");
    if (slider) slider.classList.toggle("at-api", isGpu);
    document.querySelectorAll(".mcfg-gpu-pill").forEach((btn) => {
        btn.classList.toggle("is-active", (btn.dataset.gpuMode === "gpu") === isGpu);
    });
    const vramGroup = document.getElementById("mcfg-vram-group");
    if (vramGroup) vramGroup.classList.toggle("is-hidden", !isGpu);
}

function updateModelCfgModalFromEval(data) {
    if (!data || !data.evaluation) return;
    const hw = data.hardware || {};
    const ev = data.evaluation;
    const model = data.model || {};
    mcfgState.evaluation = ev;
    mcfgState.hardware = hw;

    const vbox = document.getElementById("mcfg-verdict-box");
    if (vbox) {
        vbox.className = `verdict-box is-${ev.severity || "info"}`;
    }
    document.getElementById("mcfg-verdict-badge").textContent = ev.tier_label || "Evaluado";
    document.getElementById("mcfg-verdict-mem").textContent = `${ev.total_required_gb} GB req.`;
    document.getElementById("mcfg-verdict-summary").textContent = ev.summary || "";

    const risksEl = document.getElementById("mcfg-risks-list");
    if (risksEl) {
        const items = [...(ev.risks || []), ...(ev.recommendations || [])];
        risksEl.innerHTML = "";
        if (items.length > 0) {
            items.forEach((txt) => {
                const li = document.createElement("li");
                li.textContent = txt;
                risksEl.appendChild(li);
            });
            risksEl.classList.remove("is-hidden");
        } else {
            risksEl.classList.add("is-hidden");
        }
    }

    document.getElementById("mcfg-cmp-mem").textContent =
        `${ev.estimated_ram_usage_gb} GB RAM + ${ev.estimated_vram_usage_gb} GB VRAM (de ${hw.ram_available_gb || "--"} GB libres)`;
    document.getElementById("mcfg-cmp-ctx").textContent =
        `${Number(ev.recommended_max_ctx || 4096).toLocaleString()} tokens máx. (sugerido ${Number(ev.recommended_ctx || 4096).toLocaleString()})`;
    document.getElementById("mcfg-cmp-vram").textContent = hw.has_dedicated_gpu
        ? `${ev.max_assignable_vram_mb} MB seguros (${hw.vram_total_mb} MB totales)`
        : "Sin GPU dedicada";
    document.getElementById("mcfg-cmp-layers").textContent =
        `${ev.gpu_layers_assigned} / ${ev.total_layers} capas (${ev.gpu_offload_pct}%)`;

    const memBar = document.getElementById("mcfg-mem-bar");
    if (memBar) {
        const pct = hw.ram_available_gb > 0
            ? Math.min(100, Math.round((ev.estimated_ram_usage_gb / hw.ram_available_gb) * 100))
            : 100;
        memBar.style.width = `${pct}%`;
        memBar.className = `bar-fill ${ev.severity === "danger" ? "bar-gpu" : (ev.severity === "warn" ? "bar-gpu" : "bar-ram")}`;
    }

    const gpuHint = document.getElementById("mcfg-gpu-hint");
    if (gpuHint) {
        if (!hw.has_dedicated_gpu) {
            gpuHint.textContent = "No se detectó GPU dedicada; se recomienda mantener procesamiento en Solo CPU.";
        } else if (!hw.vulkan_available) {
            gpuHint.textContent = "GPU detectada, pero falta vulkan-1.dll en el sistema.";
        } else {
            gpuHint.textContent = `GPU detectada: ${hw.gpu_name} (${hw.vram_total_gb} GB VRAM).`;
        }
    }

    const ctxRange = document.getElementById("mcfg-ctx-range");
    if (ctxRange) {
        const maxCtx = Math.max(2048, Number(model.context_length_max || ev.model_max_ctx || 32768));
        ctxRange.max = String(maxCtx);
    }

    const vramRange = document.getElementById("mcfg-vram-range");
    if (vramRange) {
        const maxVram = Math.max(1024, Number(hw.vram_total_mb || 8192));
        vramRange.max = String(maxVram);
    }

    document.querySelectorAll(".mcfg-ctx-preset").forEach((btn) => {
        btn.classList.toggle("is-active", Number(btn.dataset.ctx) === Number(mcfgState.draft?.ctx_size));
    });
}

async function refreshModelConfigEvaluation() {
    if (!mcfgState.modelId || !mcfgState.draft) return;
    const res = await api()?.evaluate_model_fit(mcfgState.modelId, mcfgState.draft);
    if (res?.ok) {
        updateModelCfgModalFromEval(res);
    }
}

async function openModelConfigModal(modelId) {
    const modal = document.getElementById("model-config-modal");
    const bridge = api();
    if (!modal || !bridge) return;

    const res = await bridge.evaluate_model_fit(modelId, null);
    if (!res?.ok) return;

    const model = res.model || {};
    const eff = res.evaluation?.effective_config || {};
    mcfgState.modelId = modelId;
    mcfgState.draft = {
        ctx_size: eff.ctx_size || 4096,
        use_gpu: Boolean(eff.use_gpu),
        vram_limit_mb: Number(eff.vram_limit_mb || 0),
        gpu_layers: Number(eff.gpu_layers ?? -1),
        threads: Number(eff.threads || 0),
        max_tokens: Number(eff.max_tokens || 512),
    };

    document.getElementById("mcfg-title").textContent = `Configurar: ${model.short_name || model.name || modelId}`;
    document.getElementById("mcfg-subtitle").textContent =
        `${model.filename || ""} · ${model.size_label || ""} · ${model.quant || "GGUF"}`;

    document.getElementById("mcfg-ctx-range").value = String(mcfgState.draft.ctx_size);
    document.getElementById("mcfg-ctx-val").textContent = `${mcfgState.draft.ctx_size.toLocaleString()} tokens`;
    document.getElementById("mcfg-vram-range").value = String(mcfgState.draft.vram_limit_mb);
    document.getElementById("mcfg-vram-val").textContent =
        mcfgState.draft.vram_limit_mb > 0 ? `${mcfgState.draft.vram_limit_mb} MB` : "Automático";
    document.getElementById("mcfg-threads").value = String(mcfgState.draft.threads);
    document.getElementById("mcfg-max-tokens").value = String(mcfgState.draft.max_tokens);
    setModelCfgGpuUI(mcfgState.draft.use_gpu);

    updateModelCfgModalFromEval(res);
    modal.classList.add("is-open");
}

function closeModelConfigModal() {
    const modal = document.getElementById("model-config-modal");
    if (modal) modal.classList.remove("is-open");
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
    const globalEnabled = Boolean(
        s.global_enabled !== undefined ? s.global_enabled : (s.tunnel_enabled && p.enabled)
    );
    const status = document.getElementById("portal-status");
    const urlField = document.getElementById("portal-url");
    const detail = document.getElementById("portal-detail");
    const qrWrap = document.getElementById("portal-qr-wrap");
    const qrImg = document.getElementById("portal-qr");
    const btnCopy = document.getElementById("btn-copy-portal");
    const btnOpen = document.getElementById("btn-open-portal");
    const btnRegen = document.getElementById("btn-regen-global");

    const usable = Boolean(s.configured && globalEnabled && p.link);
    status.className = "";

    if (!s.configured) {
        status.classList.add("status-warn");
        status.textContent = "⚠ ACCESO GLOBAL EN ESPERA";
        urlField.value = "Configura tu contraseña inicial para activarlo";
        detail.textContent = "Se generará tu link permanente y QR al terminar la configuración.";
    } else if (!globalEnabled) {
        status.classList.add("status-muted");
        status.textContent = "○ ACCESO GLOBAL DESACTIVADO";
        urlField.value = "Activa el interruptor inferior para habilitar tu link y QR";
        detail.textContent = "Actualmente J.A.V.I.E.R. funciona solo dentro de tu Wi-Fi local.";
    } else if (st.status === "published" && tun.status === "online") {
        status.classList.add("status-online");
        status.textContent = "● ACCESO GLOBAL ACTIVO (HTTPS + QR)";
        urlField.value = p.link;
        detail.textContent = "Guarda ESTE link en favoritos (no el .trycloudflare.com). Pulsa el QR para ampliarlo.";
    } else if (tun.status === "error" || st.status === "error") {
        status.classList.add("status-err");
        status.textContent = tun.status === "error"
            ? "⟳ REINTENTANDO TÚNEL CLOUDFLARE..."
            : "✕ SIN CONEXIÓN CON EL PORTAL";
        urlField.value = p.link;
        detail.textContent = `${tun.status === "error" ? (tun.detail || "Sin conexión...") : (st.detail || "Reintentando...")} Reintentando automáticamente.`;
    } else {
        status.classList.add("status-warn");
        status.textContent = "⟳ CONECTANDO ACCESO GLOBAL...";
        urlField.value = p.link;
        detail.textContent = tun.status === "online"
            ? (st.detail || "Publicando enlace permanente cifrado...")
            : (tun.detail || "Iniciando túnel Cloudflare HTTPS...");
    }

    btnCopy.disabled = !usable;
    btnOpen.disabled = !usable;
    if (btnRegen) {
        btnRegen.disabled = !Boolean(s.configured && globalEnabled && tun.status !== "downloading");
    }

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
        advState.textContent = !globalEnabled ? "Desactivado" : (st.detail || "--");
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

    // Acceso Global Unificado + QR + Túnel
    document.getElementById("btn-regen-global").addEventListener("click", async () => {
        await api()?.regen_tunnel();
        showToast("⟳ Generando nuevo túnel Cloudflare...");
        pollState();
    });
    document.getElementById("btn-adv-regen").addEventListener("click", async () => {
        await api()?.regen_tunnel();
        showToast("⟳ Regenerando túnel Cloudflare...");
        pollState();
    });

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

    // Switches unificados
    document.getElementById("sw-startup").addEventListener("change", async (e) => {
        await api()?.set_startup(e.target.checked);
        showToast(e.target.checked ? "✓ Inicio con Windows activado" : "Inicio con Windows desactivado");
    });
    document.getElementById("sw-global").addEventListener("change", async (e) => {
        await api()?.set_global_access(e.target.checked);
        showToast(
            e.target.checked
                ? "✓ Acceso Global y Link Permanente activados"
                : "Acceso Global y Link Permanente desactivados"
        );
        pollState();
    });

    // Avanzado
    document.getElementById("btn-open-settings-modal")?.addEventListener("click", openSettingsModal);
    document.getElementById("btn-open-config")?.addEventListener("click", () => api()?.open_config_dir());
    document.getElementById("btn-open-data")?.addEventListener("click", () => api()?.open_data_dir());
    document.getElementById("btn-open-logs")?.addEventListener("click", () => api()?.open_logs());

    document.getElementById("btn-settings-close").addEventListener("click", closeSettingsModal);
    document.getElementById("btn-settings-cancel").addEventListener("click", closeSettingsModal);
    document.getElementById("settings-modal").addEventListener("click", (e) => {
        if (e.target.id === "settings-modal") closeSettingsModal();
    });
    document.getElementById("btn-cfg-token-eye").addEventListener("click", () => {
        const inp = document.getElementById("cfg-tunnel-token");
        inp.type = inp.type === "password" ? "text" : "password";
    });
    document.getElementById("btn-cfg-clear-token").addEventListener("click", () => {
        clearTunnelTokenArmed = true;
        const inp = document.getElementById("cfg-tunnel-token");
        inp.value = "";
        inp.placeholder = "Token se eliminará al guardar";
        document.getElementById("btn-cfg-clear-token").disabled = true;
    });
    document.getElementById("btn-settings-save").addEventListener("click", async () => {
        const statusEl = document.getElementById("cfg-save-status");
        const newPass = document.getElementById("cfg-new-pass").value;
        const confirmPass = document.getElementById("cfg-confirm-pass").value;

        statusEl.className = "asst-api-status";
        if (newPass || confirmPass) {
            if (newPass !== confirmPass) {
                statusEl.classList.add("is-err");
                statusEl.textContent = "✕ Las contraseñas no coinciden.";
                return;
            }
        }

        const payload = {
            host: document.getElementById("cfg-host").value,
            puerto: Number(document.getElementById("cfg-port").value),
            dominio_fijo: document.getElementById("cfg-domain").value.trim(),
            tunnel_token: document.getElementById("cfg-tunnel-token").value.trim(),
            clear_tunnel_token: clearTunnelTokenArmed,
            new_password: newPass.trim(),
        };
        const maxMbInput = document.getElementById("cfg-max-mb");
        if (maxMbInput) {
            payload.max_archivo_mb = Number(maxMbInput.value);
        }

        const res = await api()?.save_visual_settings(payload);
        if (!res?.ok) {
            statusEl.classList.add("is-err");
            statusEl.textContent = `✕ ${res?.message || "No se pudo guardar la configuración."}`;
            return;
        }

        clearTunnelTokenArmed = false;
        closeSettingsModal();
        if (res.restart_required) {
            showToast("✓ Ajustes guardados (reinicia para aplicar red/puerto)");
        } else if (res.tunnel_changed) {
            showToast("✓ Ajustes guardados y reconectando túnel...");
        } else {
            showToast("✓ Configuración guardada");
        }
        pollState();
    });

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

        window.__selectSavedApiDesktop = (provObj) => {
            if (!provObj) return;
            const provSel = document.getElementById("asst-api-provider");
            const keyInput = document.getElementById("asst-api-key");
            const statusEl = document.getElementById("asst-api-status");
            const targetModel = provObj.saved_model || provObj.default_model || "";
            if (provSel) provSel.value = provObj.id;
            if (keyInput) keyInput.value = "";
            if (statusEl) {
                statusEl.className = "asst-api-status";
                statusEl.textContent = "";
            }
            populateApiModels(provObj.id, targetModel);
            saveAssistant(
                { proveedor_api: provObj.id, modelo_api: targetModel },
                `✓ Cambiado a ${provObj.short_name || provObj.id}`
            );
            updateApiModelVisibility();
        };

        document.getElementById("asst-api-provider").addEventListener("change", (e) => {
            const nextProv = e.target.value;
            const provObj = currentProviders.find((p) => p.id === nextProv);
            const targetModel = provObj?.saved_model || provObj?.default_model || "";
            populateApiModels(nextProv, targetModel);
            const statusEl = document.getElementById("asst-api-status");
            statusEl.className = "asst-api-status";
            statusEl.textContent = "";
            saveAssistant({ proveedor_api: nextProv, modelo_api: targetModel }, "Proveedor actualizado");
            updateApiModelVisibility();
        });

        document.getElementById("asst-api-key").addEventListener("input", () => {
            updateApiModelVisibility();
        });

        document.getElementById("btn-asst-refresh-models").addEventListener("click", async () => {
            const prov = document.getElementById("asst-api-provider").value;
            const currentModel = document.getElementById("asst-api-model").value;
            const typedKey = document.getElementById("asst-api-key").value.trim();
            const statusEl = document.getElementById("asst-api-status");

            statusEl.className = "asst-api-status";
            statusEl.textContent = "Consultando modelos en la API...";
            const res = await api()?.fetch_assistant_models(prov, typedKey);
            if (res && Array.isArray(res.models) && res.models.length > 0) {
                populateApiModels(prov, currentModel, res.models);
            }
            if (res?.ok) {
                statusEl.classList.add("is-ok");
                statusEl.textContent = `✓ ${res.message || "Modelos cargados."}`;
                showToast(res.live ? "✓ Lista de modelos actualizada desde la API" : "✓ Lista recomendada cargada");
            } else {
                statusEl.classList.add("is-err");
                statusEl.textContent = `✕ ${res?.message || "Usando lista recomendada."}`;
            }
        });

        document.getElementById("asst-api-model").addEventListener("change", () => {
            const statusEl = document.getElementById("asst-api-status");
            statusEl.className = "asst-api-status";
            statusEl.textContent = "";
            saveAssistant({}, "Modelo de API actualizado");
        });

        document.getElementById("btn-asst-get-key").addEventListener("click", () => {
            const provId = document.getElementById("asst-api-provider").value;
            const prov = currentProviders.find((p) => p.id === provId) || currentProviders[0];
            if (prov?.key_url) api()?.open_url(prov.key_url);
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
                const listRes = await api()?.fetch_assistant_models(prov, typedKey);
                if (listRes?.ok && Array.isArray(listRes.models) && listRes.models.length > 0) {
                    populateApiModels(prov, model, listRes.models);
                }
            } else {
                statusEl.classList.add("is-err");
                statusEl.textContent = `✕ ${res?.message || "No se pudo verificar la API."}`;
            }
            pollState();
        });

        document.getElementById("btn-asst-clear-key").addEventListener("click", async () => {
            document.getElementById("asst-api-key").value = "";
            document.getElementById("asst-api-status").textContent = "";
            hasSavedApiKey = false;
            updateApiModelVisibility();
            await saveAssistant({ clear_api_key: true }, "API key eliminada");
            pollState();
        });
    }

    // Pestaña Modelos IA y Modal de Configuración
    if (document.getElementById("panel-models")) {
        document.getElementById("btn-models-open-dir")?.addEventListener("click", () => api()?.open_models_dir());
        document.getElementById("btn-models-copy-dir")?.addEventListener("click", async () => {
            const p = document.getElementById("models-dir-path")?.value;
            if (!p) return;
            await api()?.copy_text(p);
            showToast("✓ Ruta de modelos copiada");
        });
        document.getElementById("btn-models-rescan")?.addEventListener("click", async () => {
            lastModelsRenderSig = "";
            const res = await api()?.rescan_local_models();
            if (res?.assistant && currentState) {
                currentState.assistant = res.assistant;
                renderAssistant(res.assistant);
                renderModelsPanel(currentState);
            }
            showToast("✓ Lista de modelos actualizada");
        });
        document.getElementById("btn-runtime-open-dir")?.addEventListener("click", () => api()?.open_runtime_dir());
        document.getElementById("btn-runtime-source")?.addEventListener("click", () => {
            const url = currentState?.assistant?.local?.runtime_repo_url;
            if (url) api()?.open_url(url);
        });
        document.getElementById("btn-runtime-install")?.addEventListener("click", async () => {
            const preferGpu = Boolean(currentState?.hardware?.has_dedicated_gpu && currentState?.hardware?.vulkan_available);
            const res = await api()?.install_local_runtime(preferGpu);
            showToast(res?.message || "Instalando motor llama.cpp...");
            pollState();
        });
        document.getElementById("btn-models-cancel-dl")?.addEventListener("click", async () => {
            await api()?.cancel_local_download();
            showToast("Cancelando operación...");
            pollState();
        });

        document.querySelectorAll(".custom-add-pill").forEach((btn) => {
            btn.addEventListener("click", () => {
                const isUrl = btn.dataset.addMode === "url";
                document.getElementById("custom-add-slider")?.classList.toggle("at-api", isUrl);
                document.querySelectorAll(".custom-add-pill").forEach((p) => {
                    p.classList.toggle("is-active", p === btn);
                });
                document.getElementById("custom-import-panel")?.classList.toggle("is-hidden", isUrl);
                document.getElementById("custom-url-panel")?.classList.toggle("is-hidden", !isUrl);
            });
        });

        document.getElementById("btn-import-model-file")?.addEventListener("click", async () => {
            const res = await api()?.import_local_model_dialog();
            if (res && !res.cancelled) {
                showToast(res.message || "Importando modelo...");
                lastModelsRenderSig = "";
                pollState();
            }
        });
        document.getElementById("btn-browse-hf")?.addEventListener("click", () => {
            const url = currentState?.assistant?.local?.browse_models_url;
            if (url) api()?.open_url(url);
        });
        document.getElementById("btn-download-custom-url")?.addEventListener("click", async () => {
            const urlEl = document.getElementById("custom-model-url");
            const nameEl = document.getElementById("custom-model-name");
            const url = (urlEl?.value || "").trim();
            if (!url) {
                showToast("Ingresa un enlace directo al archivo .gguf");
                return;
            }
            const res = await api()?.download_custom_model_url(url, (nameEl?.value || "").trim());
            showToast(res?.message || "Iniciando descarga...");
            if (res?.ok && urlEl) {
                urlEl.value = "";
                if (nameEl) nameEl.value = "";
            }
            pollState();
        });

        document.getElementById("btn-asst-cfg-selected")?.addEventListener("click", () => {
            const modelId = document.getElementById("asst-local-model")?.value;
            if (modelId) openModelConfigModal(modelId);
        });
        document.getElementById("btn-asst-open-models-tab")?.addEventListener("click", () => {
            switchTab("models");
        });
    }

    // Modal Configuración de Modelo Local
    if (document.getElementById("model-config-modal")) {
        document.getElementById("btn-mcfg-close")?.addEventListener("click", closeModelConfigModal);
        document.getElementById("btn-mcfg-cancel")?.addEventListener("click", closeModelConfigModal);
        document.getElementById("model-config-modal")?.addEventListener("click", (e) => {
            if (e.target.id === "model-config-modal") closeModelConfigModal();
        });

        document.querySelectorAll(".mcfg-gpu-pill").forEach((btn) => {
            btn.addEventListener("click", () => {
                if (!mcfgState.draft) return;
                const useGpu = btn.dataset.gpuMode === "gpu";
                mcfgState.draft.use_gpu = useGpu;
                setModelCfgGpuUI(useGpu);
                refreshModelConfigEvaluation();
            });
        });

        document.getElementById("mcfg-ctx-range")?.addEventListener("input", (e) => {
            if (!mcfgState.draft) return;
            const val = Number(e.target.value);
            mcfgState.draft.ctx_size = val;
            document.getElementById("mcfg-ctx-val").textContent = `${val.toLocaleString()} tokens`;
            refreshModelConfigEvaluation();
        });

        document.querySelectorAll(".mcfg-ctx-preset").forEach((btn) => {
            btn.addEventListener("click", () => {
                if (!mcfgState.draft) return;
                const val = Number(btn.dataset.ctx);
                mcfgState.draft.ctx_size = val;
                document.getElementById("mcfg-ctx-range").value = String(val);
                document.getElementById("mcfg-ctx-val").textContent = `${val.toLocaleString()} tokens`;
                refreshModelConfigEvaluation();
            });
        });

        document.getElementById("btn-mcfg-apply-rec-ctx")?.addEventListener("click", () => {
            if (!mcfgState.draft || !mcfgState.evaluation) return;
            const rec = Number(mcfgState.evaluation.recommended_ctx || 4096);
            mcfgState.draft.ctx_size = rec;
            document.getElementById("mcfg-ctx-range").value = String(rec);
            document.getElementById("mcfg-ctx-val").textContent = `${rec.toLocaleString()} tokens`;
            refreshModelConfigEvaluation();
        });

        document.getElementById("mcfg-vram-range")?.addEventListener("input", (e) => {
            if (!mcfgState.draft) return;
            const val = Number(e.target.value);
            mcfgState.draft.vram_limit_mb = val;
            document.getElementById("mcfg-vram-val").textContent = val > 0 ? `${val} MB` : "Automático";
            refreshModelConfigEvaluation();
        });

        document.getElementById("mcfg-threads")?.addEventListener("input", (e) => {
            if (!mcfgState.draft) return;
            mcfgState.draft.threads = Math.max(0, Math.min(64, Number(e.target.value || 0)));
            refreshModelConfigEvaluation();
        });

        document.getElementById("mcfg-max-tokens")?.addEventListener("input", (e) => {
            if (!mcfgState.draft) return;
            mcfgState.draft.max_tokens = Math.max(128, Math.min(4096, Number(e.target.value || 512)));
        });

        document.getElementById("btn-mcfg-reset")?.addEventListener("click", () => {
            if (!mcfgState.evaluation) return;
            const ev = mcfgState.evaluation;
            mcfgState.draft = {
                ctx_size: Number(ev.recommended_ctx || 4096),
                use_gpu: Boolean(ev.recommended_use_gpu),
                vram_limit_mb: 0,
                gpu_layers: -1,
                threads: Number(ev.recommended_threads || 0),
                max_tokens: 512,
            };
            document.getElementById("mcfg-ctx-range").value = String(mcfgState.draft.ctx_size);
            document.getElementById("mcfg-ctx-val").textContent = `${mcfgState.draft.ctx_size.toLocaleString()} tokens`;
            document.getElementById("mcfg-vram-range").value = "0";
            document.getElementById("mcfg-vram-val").textContent = "Automático";
            document.getElementById("mcfg-threads").value = String(mcfgState.draft.threads);
            document.getElementById("mcfg-max-tokens").value = "512";
            setModelCfgGpuUI(mcfgState.draft.use_gpu);
            refreshModelConfigEvaluation();
        });

        document.getElementById("btn-mcfg-save")?.addEventListener("click", async () => {
            if (!mcfgState.modelId || !mcfgState.draft) return;
            const res = await api()?.save_local_model_config(mcfgState.modelId, mcfgState.draft);
            if (res?.ok) {
                lastModelsRenderSig = "";
                closeModelConfigModal();
                showToast("✓ Configuración del modelo guardada");
                pollState();
            } else {
                showToast(res?.message || "No se pudo guardar la configuración");
            }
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
            closeSettingsModal();
            closeModelConfigModal();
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
