/* J.A.V.I.E.R. Portal — pantalla de espera en vivo y redirección al túnel de tu PC. */
(function () {
    "use strict";

    var P = window.JavierPortal;
    var STORE_KEY = "javier_portal_key";
    var PING_TIMEOUT_MS = 6000;
    var RETRY_MS = 5000;
    var POLL_MS = 7000;
    var REDIRECT_DELAY_MS = 900;

    var $ = function (id) { return document.getElementById(id); };
    var els = {
        root: document.documentElement,
        core: $("core"),
        title: $("title"),
        sub: $("sub"),
        dot: $("live-dot"),
        meta: $("meta"),
        seen: $("seen"),
        form: $("key-form"),
        input: $("key-input"),
        keyError: $("key-error"),
        open: $("btn-open"),
        forget: $("btn-forget")
    };

    var key = null;
    var topic = null;
    var stream = null;
    var pollTimer = null;
    var safetyPollTimer = null;
    var evalTimer = null;
    var retryTimer = null;
    var evalSeq = 0;
    var pingFailures = 0;
    var latest = null; // {u, t, v}
    var seenIds = new Set();
    var redirecting = false;
    var generation = 0; // invalida callbacks de sesiones anteriores

    function storage(action, value) {
        try {
            if (action === "get") return window.localStorage.getItem(STORE_KEY);
            if (action === "set") window.localStorage.setItem(STORE_KEY, value);
            if (action === "del") window.localStorage.removeItem(STORE_KEY);
        } catch (e) { /* almacenamiento bloqueado: se ignora */ }
        return null;
    }

    function extractKey(raw) {
        var text = String(raw || "").trim();
        var hash = text.indexOf("#");
        if (hash >= 0) text = text.slice(hash + 1);
        try { text = decodeURIComponent(text); } catch (e) { /* ya estaba limpio */ }
        text = text.trim();
        return P.validKey(text) ? text : null;
    }

    function setView(state, icon, title, sub) {
        els.root.setAttribute("data-state", state);
        els.core.textContent = icon;
        els.title.textContent = title;
        els.sub.textContent = sub;
    }

    function setLive(live, text) {
        els.dot.classList.toggle("live", live);
        els.meta.textContent = text;
    }

    function ago(epochSeconds) {
        var diff = Math.max(0, Math.floor(Date.now() / 1000 - epochSeconds));
        if (diff < 60) return "hace instantes";
        if (diff < 3600) return "hace " + Math.floor(diff / 60) + " min";
        if (diff < 86400) return "hace " + Math.floor(diff / 3600) + " h";
        return "hace " + Math.floor(diff / 86400) + " d";
    }

    function renderSeen() {
        if (!latest) { els.seen.textContent = ""; return; }
        els.seen.textContent = latest.u
            ? "Última señal de tu PC: " + ago(latest.t)
            : "Tu PC se cerró o apagó " + ago(latest.t);
    }

    function showForm(message) {
        stopSession();
        els.form.classList.remove("hidden");
        els.forget.classList.add("hidden");
        els.open.classList.add("hidden");
        els.seen.textContent = "";
        setLive(false, "Sin llave");
        setView("form", "🔑", "Ingresa tu llave", "Abre el link permanente desde la ventana de estado de J.A.V.I.E.R. en tu PC, o pega aquí tu llave.");
        els.keyError.textContent = message || "";
        els.input.focus();
    }

    /* ---------- verificación de que el túnel responde ---------- */

    async function ping(origin) {
        var ctrl = new AbortController();
        var timer = setTimeout(function () { ctrl.abort(); }, PING_TIMEOUT_MS);
        try {
            var res = await fetch(origin + "/api/ping?_=" + Date.now(), {
                mode: "cors", cache: "no-store", credentials: "omit", signal: ctrl.signal
            });
            if (!res.ok) return false;
            var data = await res.json();
            return Boolean(data && data.app === "JAVIER");
        } catch (e) {
            return false;
        } finally {
            clearTimeout(timer);
        }
    }

    function scheduleEvaluate(delay) {
        clearTimeout(evalTimer);
        evalTimer = setTimeout(evaluate, delay);
    }

    async function evaluate() {
        if (redirecting || !key) return;
        clearTimeout(retryTimer);
        var seq = ++evalSeq;
        var gen = generation;
        renderSeen();

        var target = latest && latest.u ? P.safeTarget(latest.u) : null;
        if (!target) {
            setView(
                "waiting", "⏻", "Esperando a tu PC…",
                latest
                    ? "Tu PC está apagada o J.A.V.I.E.R. está cerrado. Esta pantalla se actualiza sola y te llevará al panel en cuanto se conecte."
                    : "Aún no hay señal de tu PC. Enciéndela y abre J.A.V.I.E.R.; esta pantalla se actualiza sola."
            );
            return;
        }

        setView("waiting", "⟳", "Verificando conexión…", "Tu PC publicó su enlace, comprobando que responde.");
        var ok = await ping(target);
        if (seq !== evalSeq || gen !== generation || redirecting) return;

        if (ok) {
            pingFailures = 0;
            redirecting = true;
            setView("found", "✓", "¡Tu PC está en línea!", "Redirigiendo a tu panel…");
            els.open.textContent = "Abrir ahora";
            els.open.href = target + "/";
            els.open.classList.remove("hidden");
            setTimeout(function () { window.location.assign(target + "/"); }, REDIRECT_DELAY_MS);
        } else {
            pingFailures += 1;
            pollOnce(gen);
            if (pingFailures >= 2) {
                els.open.textContent = "Intentar abrir enlace";
                els.open.href = target + "/";
                els.open.classList.remove("hidden");
            }
            setView(
                "waiting", "⏻", "Tu PC se está conectando…",
                "El enlace ya fue publicado pero aún no responde. Reintentando automáticamente."
            );
            retryTimer = setTimeout(evaluate, RETRY_MS);
        }
    }

    /* ---------- mensajes del relay ---------- */

    async function onRelayMessage(raw, gen) {
        var msg;
        try { msg = JSON.parse(raw); } catch (e) { return; }
        if (!msg || msg.event !== "message" || !msg.message) return;
        if (msg.id) {
            if (seenIds.has(msg.id)) return;
            seenIds.add(msg.id);
        }
        try {
            var payload = await P.decryptMessage(key, msg.message);
            if (gen !== generation) return;
            if (!latest || payload.t >= latest.t) {
                if (!latest || latest.u !== payload.u) {
                    pingFailures = 0;
                }
                latest = { u: payload.u, t: payload.t, v: payload.v };
            }
            // Agrupa los mensajes del historial que llegan juntos al conectar.
            scheduleEvaluate(350);
        } catch (e) {
            /* mensaje que no se puede descifrar con esta llave: se ignora */
        }
    }

    async function pollOnce(gen) {
        try {
            var res = await fetch(P.RELAY + "/" + topic + "/json?poll=1&since=all", { cache: "no-store" });
            if (!res.ok) throw new Error("HTTP " + res.status);
            var text = await res.text();
            if (gen !== generation) return;
            setLive(false, "Consultando cada pocos segundos");
            text.split("\n").forEach(function (line) {
                if (line.trim()) onRelayMessage(line, gen);
            });
        } catch (e) {
            if (gen === generation) setLive(false, "Sin conexión con el relay; reintentando…");
        }
    }

    function startPolling(gen) {
        if (pollTimer) return;
        pollOnce(gen);
        pollTimer = setInterval(function () { pollOnce(gen); }, POLL_MS);
    }

    function stopPolling() {
        if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
    }

    function startStream(gen) {
        if (typeof EventSource === "undefined") { startPolling(gen); return; }
        try {
            stream = new EventSource(P.RELAY + "/" + topic + "/sse?since=all");
        } catch (e) {
            startPolling(gen);
            return;
        }
        stream.addEventListener("open", function () {
            if (gen !== generation) return;
            stopPolling();
            setLive(true, "En vivo");
        });
        stream.addEventListener("message", function (ev) { onRelayMessage(ev.data, gen); });
        stream.onerror = function () {
            if (gen !== generation) return;
            setLive(false, "Reconectando…");
            startPolling(gen); // respaldo mientras EventSource reintenta
        };
    }

    function stopSession() {
        generation += 1;
        if (stream) { stream.close(); stream = null; }
        stopPolling();
        if (safetyPollTimer) { clearInterval(safetyPollTimer); safetyPollTimer = null; }
        clearTimeout(evalTimer);
        clearTimeout(retryTimer);
        pingFailures = 0;
        redirecting = false;
    }

    async function startSession(newKey) {
        stopSession();
        key = newKey;
        latest = null;
        seenIds = new Set();
        els.form.classList.add("hidden");
        els.open.classList.add("hidden");
        els.forget.classList.remove("hidden");
        setLive(false, "Conectando con el relay…");
        setView("connecting", "⟳", "Conectando…", "Buscando tu PC.");

        var gen = generation;
        topic = await P.deriveTopic(key);
        if (gen !== generation) return;
        startStream(gen);
        safetyPollTimer = setInterval(function () {
            if (!redirecting && key && !document.hidden) pollOnce(gen);
        }, 20000);
        scheduleEvaluate(1500); // si el historial está vacío, muestra "esperando"
    }

    /* ---------- arranque ---------- */

    function route() {
        var fromHash = extractKey(window.location.hash);
        if (fromHash) {
            storage("set", fromHash);
            startSession(fromHash);
            return;
        }
        if (window.location.hash.length > 1) {
            showForm("La llave del link no es válida. Revisa que esté completa.");
            return;
        }
        var saved = extractKey(storage("get"));
        if (saved) {
            history.replaceState(null, "", window.location.pathname + "#" + saved);
            startSession(saved);
            return;
        }
        showForm("");
    }

    els.form.addEventListener("submit", function (ev) {
        ev.preventDefault();
        var parsed = extractKey(els.input.value);
        if (!parsed) {
            els.keyError.textContent = "Esa llave no parece válida (16 a 64 caracteres: letras, números, - y _).";
            return;
        }
        els.input.value = "";
        window.location.hash = parsed; // dispara hashchange -> route()
    });

    els.forget.addEventListener("click", function () {
        storage("del");
        history.replaceState(null, "", window.location.pathname);
        key = null;
        showForm("Llave olvidada en este dispositivo.");
    });

    window.addEventListener("hashchange", route);
    document.addEventListener("visibilitychange", function () {
        if (!document.hidden && key && !redirecting) {
            pollOnce(generation);
            scheduleEvaluate(250);
        }
    });
    setInterval(renderSeen, 30000);

    route();
})();
