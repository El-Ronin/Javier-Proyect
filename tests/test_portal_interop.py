"""Pruebas del Link Permanente Global: cifrado Python <-> portal JS (WebCrypto) y publicador.

Ejecutar:  venv\\Scripts\\python.exe -m unittest discover -s tests -v
"""
import http.server
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["NO_PROXY"] = "127.0.0.1,localhost"  # el relay falso es local; que no pase por proxies

from plugins import portal  # noqa: E402

NODE = shutil.which("node")
HELPER = os.path.join(ROOT, "tests", "portal_decrypt.js")


def js_decrypt(key, wire, targets=None):
    proc = subprocess.run(
        [NODE, HELPER],
        input=json.dumps({"key": key, "wire": wire, "targets": targets or []}),
        capture_output=True,
        text=True,
        timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr)
    return json.loads(proc.stdout)


class CryptoTests(unittest.TestCase):
    def test_key_generation(self):
        key = portal.generate_key()
        self.assertTrue(portal.is_valid_key(key))
        self.assertNotEqual(key, portal.generate_key())
        self.assertFalse(portal.is_valid_key("corta"))
        self.assertFalse(portal.is_valid_key("con espacios y simbolos!!"))

    def test_roundtrip_python(self):
        key = portal.generate_key()
        wire = portal.encrypt_payload(key, "https://abc-def.trycloudflare.com", 1234)
        data = portal.decrypt_payload(key, wire)
        self.assertEqual(data["u"], "https://abc-def.trycloudflare.com")
        self.assertEqual(data["t"], 1234)
        with self.assertRaises(Exception):
            portal.decrypt_payload(portal.generate_key(), wire)

    def test_nonce_is_random(self):
        key = portal.generate_key()
        self.assertNotEqual(portal.encrypt_payload(key, "https://a.b"), portal.encrypt_payload(key, "https://a.b"))

    def test_topic_is_stable_and_not_the_key(self):
        key = "AAAAAAAAAAAAAAAAAAAAAA"
        topic = portal.derive_topic(key)
        self.assertEqual(topic, portal.derive_topic(key))
        self.assertTrue(topic.startswith("jvr-"))
        self.assertNotIn(key, topic)
        self.assertLessEqual(len(topic), 64)

    def test_qr(self):
        uri = portal.make_qr_data_uri(portal.build_portal_link(portal.generate_key()))
        self.assertTrue(uri and uri.startswith("data:image/svg+xml"))


@unittest.skipUnless(NODE, "Node.js no disponible")
class InteropTests(unittest.TestCase):
    def test_js_decrypts_python_message_and_matches_topic(self):
        key = portal.generate_key()
        url = "https://quiet-river-1234.trycloudflare.com"
        res = js_decrypt(key, portal.encrypt_payload(key, url, 1700000000))
        self.assertEqual(res["topic"], portal.derive_topic(key))
        self.assertEqual(res["payload"]["u"], url)
        self.assertEqual(res["payload"]["t"], 1700000000)

    def test_js_offline_message(self):
        key = portal.generate_key()
        res = js_decrypt(key, portal.encrypt_payload(key, None))
        self.assertIsNone(res["payload"]["u"])

    def test_js_rejects_wrong_key_and_tampering(self):
        key = portal.generate_key()
        wire = portal.encrypt_payload(key, "https://a.trycloudflare.com")
        self.assertIn("error", js_decrypt(portal.generate_key(), wire))
        tampered = wire[:-3] + ("AAA" if not wire.endswith("AAA") else "BBB")
        self.assertIn("error", js_decrypt(key, tampered))
        self.assertIn("error", js_decrypt(key, "v9." + wire[3:]))

    def test_js_safe_target(self):
        key = portal.generate_key()
        res = js_decrypt(
            key,
            portal.encrypt_payload(key, None),
            [
                "https://x.trycloudflare.com/path?q=1",
                "http://x.trycloudflare.com",
                "javascript:alert(1)",
                "https://user:pw@x.trycloudflare.com",
                "no es url",
            ],
        )
        self.assertEqual(res["safe"], ["https://x.trycloudflare.com", None, None, None, None])


class _FakeRelay(http.server.BaseHTTPRequestHandler):
    received = []

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode("ascii")
        _FakeRelay.received.append((self.path, body))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *args):
        pass


class PublisherTests(unittest.TestCase):
    def setUp(self):
        _FakeRelay.received = []
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _FakeRelay)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.relay = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.key = portal.generate_key()
        self.pub = portal.PortalPublisher(relay=self.relay)

    def tearDown(self):
        self.pub.stop()
        self.server.shutdown()

    def wait_for(self, n, timeout=5.0):
        end = time.time() + timeout
        while time.time() < end and len(_FakeRelay.received) < n:
            time.sleep(0.05)
        return len(_FakeRelay.received) >= n

    def decode(self, i):
        path, body = _FakeRelay.received[i]
        self.assertEqual(path, "/" + portal.derive_topic(self.key))
        return portal.decrypt_payload(self.key, body)

    def test_publish_url_then_offline_on_stop(self):
        self.pub.configure(self.key, True)
        self.pub.start()
        self.pub.set_url("https://one.trycloudflare.com")
        self.assertTrue(self.wait_for(1))
        self.assertEqual(self.decode(0)["u"], "https://one.trycloudflare.com")

        self.pub.set_url("https://one.trycloudflare.com")  # duplicado: no republica
        time.sleep(0.6)
        self.assertEqual(len(_FakeRelay.received), 1)

        self.pub.set_url("https://two.trycloudflare.com")
        self.assertTrue(self.wait_for(2))
        self.assertEqual(self.decode(1)["u"], "https://two.trycloudflare.com")

        self.pub.stop()
        self.assertTrue(self.wait_for(3))
        self.assertIsNone(self.decode(2)["u"])

    def test_disabled_publishes_nothing_and_non_https_ignored(self):
        self.pub.configure(self.key, False)
        self.pub.start()
        self.pub.set_url("https://one.trycloudflare.com")
        time.sleep(0.8)
        self.assertEqual(_FakeRelay.received, [])

        self.pub.configure(self.key, True)  # al activar publica la URL vigente
        self.assertTrue(self.wait_for(1))
        self.pub.set_url("http://inseguro.example")  # se trata como offline
        self.assertTrue(self.wait_for(2))
        self.assertIsNone(self.decode(1)["u"])

    def test_rotate_key_invalidates_old_and_publishes_new(self):
        self.pub.configure(self.key, True)
        self.pub.start()
        self.pub.set_url("https://one.trycloudflare.com")
        self.assertTrue(self.wait_for(1))
        new_key = portal.generate_key()
        self.pub.rotate_key(new_key)
        self.assertTrue(self.wait_for(3))
        by_topic = {p: b for p, b in _FakeRelay.received[1:]}
        self.assertIsNone(portal.decrypt_payload(self.key, by_topic["/" + portal.derive_topic(self.key)])["u"])
        self.assertEqual(
            portal.decrypt_payload(new_key, by_topic["/" + portal.derive_topic(new_key)])["u"],
            "https://one.trycloudflare.com",
        )

    def test_retries_when_relay_down(self):
        dead = portal.PortalPublisher(relay="http://127.0.0.1:9")
        dead.configure(self.key, True)
        dead.start()
        dead.set_url("https://one.trycloudflare.com")
        end = time.time() + 8
        while time.time() < end and dead.get_state()["status"] != "error":
            time.sleep(0.1)
        self.assertEqual(dead.get_state()["status"], "error")
        dead._stop.set()
        dead._wake.set()


if __name__ == "__main__":
    unittest.main()
