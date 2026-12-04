/*
 * J.A.V.I.E.R. Portal — núcleo criptográfico.
 * Debe coincidir exactamente con plugins/portal.py:
 *   topic   = "jvr-" + hex(sha256("javier-portal-topic:" + llave))[0:40]
 *   aesKey  = sha256("javier-portal-aes:" + llave)                    (AES-256-GCM)
 *   mensaje = "v1." + base64url(nonce[12] || ciphertext || tag)       (AAD = "javier-portal-v1")
 *   payload = JSON {"u": url | null, "t": epoch_s, "v": version}
 */
(function (root, factory) {
    if (typeof module === "object" && module.exports) {
        module.exports = factory();
    } else {
        root.JavierPortal = factory();
    }
})(typeof self !== "undefined" ? self : this, function () {
    "use strict";

    var RELAY = "https://ntfy.sh";
    var KEY_REGEX = /^[A-Za-z0-9_-]{16,64}$/;
    var PREFIX = "v1.";
    var enc = new TextEncoder();
    var dec = new TextDecoder();

    function subtle() {
        return globalThis.crypto.subtle;
    }

    function validKey(key) {
        return typeof key === "string" && KEY_REGEX.test(key);
    }

    async function sha256(text) {
        return new Uint8Array(await subtle().digest("SHA-256", enc.encode(text)));
    }

    function toHex(bytes) {
        return Array.prototype.map
            .call(bytes, function (b) { return b.toString(16).padStart(2, "0"); })
            .join("");
    }

    async function deriveTopic(key) {
        return "jvr-" + toHex(await sha256("javier-portal-topic:" + key)).slice(0, 40);
    }

    async function deriveAesKey(key) {
        var raw = await sha256("javier-portal-aes:" + key);
        return subtle().importKey("raw", raw, { name: "AES-GCM" }, false, ["decrypt"]);
    }

    function b64urlToBytes(text) {
        var b64 = text.replace(/-/g, "+").replace(/_/g, "/");
        b64 += "=".repeat((4 - (b64.length % 4)) % 4);
        var bin = atob(b64);
        var out = new Uint8Array(bin.length);
        for (var i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
        return out;
    }

    async function decryptMessage(key, wire) {
        if (typeof wire !== "string" || wire.indexOf(PREFIX) !== 0) {
            throw new Error("Formato de mensaje desconocido");
        }
        var raw = b64urlToBytes(wire.slice(PREFIX.length).trim());
        if (raw.length < 13 + 16) throw new Error("Mensaje truncado");
        var aes = await deriveAesKey(key);
        var plain = await subtle().decrypt(
            { name: "AES-GCM", iv: raw.slice(0, 12), additionalData: enc.encode("javier-portal-v1") },
            aes,
            raw.slice(12)
        );
        return JSON.parse(dec.decode(plain));
    }

    /** Solo se aceptan destinos https:// sin credenciales (evita javascript:, data:, etc.). */
    function safeTarget(url) {
        if (typeof url !== "string") return null;
        try {
            var u = new URL(url);
            if (u.protocol !== "https:" || u.username || u.password) return null;
            return u.origin;
        } catch (e) {
            return null;
        }
    }

    return {
        RELAY: RELAY,
        validKey: validKey,
        deriveTopic: deriveTopic,
        decryptMessage: decryptMessage,
        safeTarget: safeTarget
    };
});
