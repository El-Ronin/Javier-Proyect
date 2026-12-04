// Helper de tests/test_portal_interop.py: usa el MISMO código del portal (docs/portal-core.js).
const path = require("node:path");
const core = require(path.join(__dirname, "..", "docs", "portal-core.js"));

let input = "";
process.stdin.on("data", (chunk) => (input += chunk));
process.stdin.on("end", async () => {
    const { key, wire, targets } = JSON.parse(input);
    const out = { topic: await core.deriveTopic(key), safe: (targets || []).map(core.safeTarget) };
    try {
        out.payload = await core.decryptMessage(key, wire);
    } catch (e) {
        out.error = String(e && e.message ? e.message : e);
    }
    process.stdout.write(JSON.stringify(out));
});
