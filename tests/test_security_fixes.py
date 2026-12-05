"""Pruebas de regresión y verificación de las correcciones de seguridad.

Ejecutar: python -m unittest discover -s tests -v
"""
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from werkzeug.security import generate_password_hash  # noqa: E402

import main  # noqa: E402
import updater  # noqa: E402
from plugins import processes, tunnel  # noqa: E402


class _FakeHTTPResponse:
    def __init__(self, body: bytes, headers: dict | None = None):
        self._buf = io.BytesIO(body)
        self.headers = headers or {"Content-Length": str(len(body))}

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()

    def close(self):
        self._buf.close()


class SecurityCsrfAndVerbsTests(unittest.TestCase):
    def setUp(self):
        self._tmp_dir = tempfile.mkdtemp(prefix="javier_sec_test_")
        self._tmp_cfg = os.path.join(self._tmp_dir, "settings.json")
        self._password = "clave-segura-de-prueba"
        self._cfg_data = {
            "seguridad": {
                "token_hash": generate_password_hash(self._password, method="scrypt"),
                "secret_key": "test-secret-key-deterministica-para-pruebas",
            },
            "servidor": {"host": "127.0.0.1", "puerto": 5001},
            "ui": {"theme": "dark"},
        }
        with open(self._tmp_cfg, "w", encoding="utf-8") as f:
            json.dump(self._cfg_data, f)

        self._orig_ruta_config = main.RUTA_CONFIG
        self._orig_ruta_ejemplo = main.RUTA_EJEMPLO
        self._orig_config = main.config
        self._orig_mtime = main._config_mtime
        self._orig_secret_key = main.app.secret_key
        self._orig_pin = main.PIN_SETUP_TEMPORAL
        self._orig_testing = main.app.config.get("TESTING", False)

        main.RUTA_CONFIG = self._tmp_cfg
        main.RUTA_EJEMPLO = self._tmp_cfg
        main.config = json.loads(json.dumps(self._cfg_data))
        main._config_mtime = os.path.getmtime(self._tmp_cfg)
        main.app.secret_key = self._cfg_data["seguridad"]["secret_key"]
        main.app.config["TESTING"] = True

        with main._login_lock:
            main._login_fallos.clear()

        self.client = main.app.test_client()

    def tearDown(self):
        main.RUTA_CONFIG = self._orig_ruta_config
        main.RUTA_EJEMPLO = self._orig_ruta_ejemplo
        main.config = self._orig_config
        main._config_mtime = self._orig_mtime
        main.app.secret_key = self._orig_secret_key
        main.PIN_SETUP_TEMPORAL = self._orig_pin
        main.app.config["TESTING"] = self._orig_testing
        with main._login_lock:
            main._login_fallos.clear()
        shutil.rmtree(self._tmp_dir, ignore_errors=True)

    @staticmethod
    def _extract_input_csrf(html: str) -> str:
        match = re.search(
            r'<input[^>]*name=["\']csrf_token["\'][^>]*value=["\']([^"\']+)["\']',
            html,
            re.IGNORECASE,
        )
        if not match:
            match = re.search(
                r'<input[^>]*value=["\']([^"\']+)["\'][^>]*name=["\']csrf_token["\']',
                html,
                re.IGNORECASE,
            )
        return match.group(1) if match else ""

    @staticmethod
    def _extract_meta_csrf(html: str) -> str:
        match = re.search(
            r'<meta[^>]*name=["\']csrf-token["\'][^>]*content=["\']([^"\']+)["\']',
            html,
            re.IGNORECASE,
        )
        return match.group(1) if match else ""

    def _authenticate_and_get_csrf(self) -> str:
        resp_login = self.client.get("/login")
        self.assertEqual(resp_login.status_code, 200)
        login_csrf = self._extract_input_csrf(resp_login.get_data(as_text=True))
        self.assertTrue(login_csrf)

        resp_post = self.client.post(
            "/login",
            data={"password": self._password, "csrf_token": login_csrf},
            follow_redirects=False,
        )
        self.assertEqual(resp_post.status_code, 302)

        resp_index = self.client.get("/")
        self.assertEqual(resp_index.status_code, 200)
        meta_csrf = self._extract_meta_csrf(resp_index.get_data(as_text=True))
        self.assertTrue(meta_csrf)
        return meta_csrf

    def test_get_returns_405_on_post_only_endpoints(self):
        self._authenticate_and_get_csrf()
        for path in ("/api/sistema/apagar", "/api/media/mutear", "/logout"):
            with self.subTest(path=path):
                resp = self.client.get(path)
                self.assertEqual(resp.status_code, 405)

    def test_authenticated_post_without_or_invalid_csrf_or_cross_origin_returns_403(self):
        csrf_token = self._authenticate_and_get_csrf()

        post_cases = [
            ("/api/sistema/escritorio", None),
            ("/api/media/mutear", None),
            ("/api/ui-prefs", {"theme": "light"}),
            ("/api/procesos/matar/inexistente.exe", None),
            ("/logout", None),
        ]

        with (
            patch.object(main, "apagar_equipo", return_value=(True, "mock")) as mock_apagar,
            patch.object(main, "reiniciar_equipo", return_value=(True, "mock")),
            patch.object(main, "suspender_equipo", return_value=(True, "mock")),
            patch.object(main, "bloquear_sesion", return_value=(True, "mock")),
            patch.object(main, "mostrar_escritorio", return_value=(True, "mock")) as mock_esc,
            patch.object(main, "ajustar_volumen", return_value=(True, "mock")) as mock_vol,
            patch.object(main, "alternar_reproduccion", return_value=(True, "mock")),
            patch.object(main, "cambiar_pista", return_value=(True, "mock")),
            patch.object(main, "terminar_proceso_por_nombre", return_value=(False, "mock")) as mock_kill,
            patch("plugins.system.apagar_equipo", return_value=(True, "mock")),
            patch("plugins.system.mostrar_escritorio", return_value=(True, "mock")),
            patch("plugins.media.ajustar_volumen", return_value=(True, "mock")),
        ):
            for path, json_body in post_cases:
                with self.subTest(path=path, case="missing_csrf"):
                    kwargs = {"json": json_body} if json_body is not None else {}
                    resp = self.client.post(path, **kwargs)
                    self.assertEqual(resp.status_code, 403)

                with self.subTest(path=path, case="wrong_csrf"):
                    kwargs = {"headers": {"X-CSRF-Token": "wrong-token"}}
                    if json_body is not None:
                        kwargs["json"] = json_body
                    resp = self.client.post(path, **kwargs)
                    self.assertEqual(resp.status_code, 403)

                with self.subTest(path=path, case="external_origin"):
                    kwargs = {
                        "headers": {
                            "X-CSRF-Token": csrf_token,
                            "Origin": "https://evil.example",
                        }
                    }
                    if json_body is not None:
                        kwargs["json"] = json_body
                    resp = self.client.post(path, **kwargs)
                    self.assertEqual(resp.status_code, 403)

                with self.subTest(path=path, case="cross_site_fetch"):
                    kwargs = {
                        "headers": {
                            "X-CSRF-Token": csrf_token,
                            "Sec-Fetch-Site": "cross-site",
                        }
                    }
                    if json_body is not None:
                        kwargs["json"] = json_body
                    resp = self.client.post(path, **kwargs)
                    self.assertEqual(resp.status_code, 403)

            mock_apagar.assert_not_called()
            mock_esc.assert_not_called()
            mock_vol.assert_not_called()
            mock_kill.assert_not_called()

    def test_valid_csrf_succeeds_and_templates_contain_csrf_tokens(self):
        # 1) GET /setup en modo no configurado debe incluir input oculto csrf_token
        main.config["seguridad"].pop("token_hash", None)
        with open(self._tmp_cfg, "w", encoding="utf-8") as f:
            json.dump(main.config, f)
        main._config_mtime = os.path.getmtime(self._tmp_cfg)
        main.PIN_SETUP_TEMPORAL = "ABC123"

        resp_setup = self.client.get("/setup")
        self.assertEqual(resp_setup.status_code, 200)
        setup_html = resp_setup.get_data(as_text=True)
        self.assertIn('<input type="hidden" name="csrf_token"', setup_html)
        self.assertTrue(self._extract_input_csrf(setup_html))

        # Restaurar estado configurado para probar /login, /, /api/ui-prefs y /logout
        main.config["seguridad"]["token_hash"] = self._cfg_data["seguridad"]["token_hash"]
        with open(self._tmp_cfg, "w", encoding="utf-8") as f:
            json.dump(main.config, f)
        main._config_mtime = os.path.getmtime(self._tmp_cfg)

        resp_login = self.client.get("/login")
        self.assertEqual(resp_login.status_code, 200)
        login_html = resp_login.get_data(as_text=True)
        self.assertIn('<input type="hidden" name="csrf_token"', login_html)
        login_csrf = self._extract_input_csrf(login_html)
        self.assertTrue(login_csrf)

        resp_do_login = self.client.post(
            "/login",
            data={"password": self._password, "csrf_token": login_csrf},
            follow_redirects=False,
        )
        self.assertEqual(resp_do_login.status_code, 302)

        resp_index = self.client.get("/")
        self.assertEqual(resp_index.status_code, 200)
        index_html = resp_index.get_data(as_text=True)
        self.assertIn('<meta name="csrf-token"', index_html)
        meta_csrf = self._extract_meta_csrf(index_html)
        self.assertTrue(meta_csrf)
        self.assertNotEqual(meta_csrf, login_csrf)

        # POST válido a /api/ui-prefs
        resp_prefs = self.client.post(
            "/api/ui-prefs",
            json={"theme": "light", "accent": "emerald"},
            headers={"X-CSRF-Token": meta_csrf},
        )
        self.assertEqual(resp_prefs.status_code, 200)
        self.assertEqual(resp_prefs.get_json()["prefs"]["theme"], "light")

        # POST válido a /logout con X-CSRF-Token (200 JSON)
        resp_logout = self.client.post(
            "/logout",
            headers={"X-CSRF-Token": meta_csrf},
        )
        self.assertEqual(resp_logout.status_code, 200)
        self.assertEqual(resp_logout.get_json()["status"], "ok")

        # Verificar también /logout con formulario (302)
        meta_csrf_2 = self._authenticate_and_get_csrf()
        resp_logout_form = self.client.post(
            "/logout",
            data={"csrf_token": meta_csrf_2},
            follow_redirects=False,
        )
        self.assertEqual(resp_logout_form.status_code, 302)

    def test_authenticated_api_actions_use_mocked_handlers_safely(self):
        csrf_token = self._authenticate_and_get_csrf()
        with (
            patch.object(main, "mostrar_escritorio", return_value=(True, "Escritorio")) as mock_esc,
            patch.object(main, "ajustar_volumen", return_value=(True, "Mutear")) as mock_vol,
        ):
            r1 = self.client.post("/api/sistema/escritorio", headers={"X-CSRF-Token": csrf_token})
            r2 = self.client.post("/api/media/mutear", headers={"X-CSRF-Token": csrf_token})
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(r2.status_code, 200)
            mock_esc.assert_called_once()
            mock_vol.assert_called_once_with("mutear")

    def test_dashboard_js_sends_post_and_csrf_token_header(self):
        js_path = os.path.join(ROOT, "static", "js", "dashboard.js")
        with open(js_path, "r", encoding="utf-8") as f:
            js_src = f.read()

        self.assertIn("obtenerCsrfToken", js_src)
        self.assertIn('meta[name="csrf-token"]', js_src)
        self.assertGreaterEqual(js_src.count('"X-CSRF-Token": obtenerCsrfToken()'), 4)
        for endpoint in ("/api/ui-prefs", "/logout", "fetch(ruta,", "/api/procesos/matar/"):
            idx = js_src.find(endpoint)
            self.assertNotEqual(idx, -1, f"No se encontró {endpoint} en dashboard.js")
            snippet = js_src[idx : idx + 220]
            self.assertIn('method: "POST"', snippet)
            self.assertIn("X-CSRF-Token", snippet)


class UpdaterSecurityTests(unittest.TestCase):
    def _valid_base_info(self) -> dict:
        return {
            "download_url": "https://github.com/El-Ronin/Javier-Proyect/releases/download/v0.9.0/JAVIER-Portable.exe",
            "checksums_url": "https://github.com/El-Ronin/Javier-Proyect/releases/download/v0.9.0/SHA256SUMS.txt",
            "asset_name": "JAVIER-Portable.exe",
            "latest_version": "0.9.0",
            "asset_size": 1024,
        }

    def test_rejects_unauthorized_download_and_checksums_domains(self):
        bad_urls = [
            "https://evil.example/JAVIER-Portable.exe",
            "http://github.com/El-Ronin/Javier-Proyect/releases/download/v0.9.0/JAVIER-Portable.exe",
            "https://github.com/otro/repo/releases/download/v0.9.0/JAVIER-Portable.exe",
            "https://github.com/El-Ronin/Javier-Proyect/releases/download/v0.9.0/../evil.exe",
        ]
        for bad_url in bad_urls:
            info = self._valid_base_info()
            info["download_url"] = bad_url
            with self.assertRaises(ValueError):
                updater.download_update(info)

            info_cs = self._valid_base_info()
            info_cs["checksums_url"] = bad_url
            with self.assertRaises(ValueError):
                updater.download_update(info_cs)

        # check_for_updates también debe rechazar URLs no autorizadas en el payload
        payload = {
            "tag_name": "v0.9.0",
            "assets": [
                {
                    "name": "JAVIER-Portable.exe",
                    "browser_download_url": "https://evil.example/JAVIER-Portable.exe",
                    "size": 1024,
                },
                {
                    "name": "SHA256SUMS.txt",
                    "browser_download_url": "https://evil.example/SHA256SUMS.txt",
                },
            ],
        }
        with patch.object(
            updater.urllib.request,
            "urlopen",
            return_value=_FakeHTTPResponse(json.dumps(payload).encode("utf-8")),
        ):
            res = updater.check_for_updates(current_version="0.8.7", mode="portable")
            self.assertFalse(res["update_available"])
            self.assertIsNone(res["download_url"])
            self.assertIsNone(res["checksums_url"])

    def test_rejects_malicious_version_strings(self):
        bad_versions = [
            "1.0..0",
            "1.0.0&calc",
            "1.0.0|dir",
            "1.0.0%PATH%",
            "../1.0.0",
        ]
        for ver in bad_versions:
            info = self._valid_base_info()
            info["latest_version"] = ver
            with self.subTest(version=ver):
                with self.assertRaises(ValueError):
                    updater.download_update(info)

            payload = {"tag_name": f"v{ver}", "assets": []}
            with patch.object(
                updater.urllib.request,
                "urlopen",
                return_value=_FakeHTTPResponse(json.dumps(payload).encode("utf-8")),
            ):
                res = updater.check_for_updates(current_version="0.8.7", mode="portable")
                self.assertFalse(res["update_available"])
                self.assertEqual(res["reason"], "invalid_version")

    def test_rejects_asset_name_outside_allowlist(self):
        for bad_asset in ("evil.exe", "../JAVIER-Portable.exe", "JAVIER-Portable.exe.bat", "cmd.exe"):
            info = self._valid_base_info()
            info["asset_name"] = bad_asset
            with self.subTest(asset_name=bad_asset):
                with self.assertRaises(ValueError):
                    updater.download_update(info)

    def test_download_update_verifies_sha256_and_cleans_part_file(self):
        valid_binary = b"MZ" + (b"\x90" * 1022)
        valid_sha = hashlib.sha256(valid_binary).hexdigest()
        altered_binary = b"MZ" + (b"\x41" * 1022)
        checksums_body = f"{valid_sha}  JAVIER-Portable.exe\n".encode("utf-8")

        tmp_upd_dir = tempfile.mkdtemp(prefix="javier_upd_test_")
        self.addCleanup(lambda: shutil.rmtree(tmp_upd_dir, ignore_errors=True))

        info = self._valid_base_info()
        info["asset_size"] = len(valid_binary)

        # Caso 1: binario alterado -> falla SHA-256 y borra .part
        def fake_urlopen_bad(req, timeout=0):
            url = req.full_url if hasattr(req, "full_url") else str(req)
            if url.endswith("SHA256SUMS.txt"):
                return _FakeHTTPResponse(checksums_body)
            return _FakeHTTPResponse(altered_binary)

        with (
            patch.object(updater.tempfile, "mkdtemp", return_value=tmp_upd_dir),
            patch.object(updater.urllib.request, "urlopen", side_effect=fake_urlopen_bad),
        ):
            with self.assertRaises(ValueError):
                updater.download_update(info)

        part_path = os.path.join(tmp_upd_dir, "JAVIER-Portable.exe.part")
        final_path = os.path.join(tmp_upd_dir, "JAVIER-Portable.exe")
        self.assertFalse(os.path.exists(part_path))
        self.assertFalse(os.path.exists(final_path))

        # Caso 2: SHA-256 + MZ + tamaño coinciden -> éxito
        def fake_urlopen_ok(req, timeout=0):
            url = req.full_url if hasattr(req, "full_url") else str(req)
            if url.endswith("SHA256SUMS.txt"):
                return _FakeHTTPResponse(checksums_body)
            return _FakeHTTPResponse(valid_binary)

        with (
            patch.object(updater.tempfile, "mkdtemp", return_value=tmp_upd_dir),
            patch.object(updater.urllib.request, "urlopen", side_effect=fake_urlopen_ok),
        ):
            result_path = updater.download_update(info)

        self.assertEqual(result_path, final_path)
        self.assertTrue(os.path.isfile(final_path))
        self.assertFalse(os.path.exists(part_path))

    def test_update_scripts_do_not_interpolate_paths_or_pid_and_reject_bad_chars(self):
        tmp_cmd_dir = tempfile.mkdtemp(prefix="javier_cmd_test_")
        self.addCleanup(lambda: shutil.rmtree(tmp_cmd_dir, ignore_errors=True))

        portable_target = r"C:\Users\tester\App&Dir\JAVIER-Portable.exe"
        portable_new = r"C:\Users\tester\Temp\JAVIER-New.exe"
        portable_pid = 987654
        portable_cmd = os.path.join(tmp_cmd_dir, "portable.cmd")

        out_p = updater.build_portable_swap_script(
            portable_target, portable_new, portable_pid, cmd_path=portable_cmd
        )
        with open(out_p, "r", encoding="utf-8") as f:
            p_content = f.read()

        self.assertNotIn(portable_target, p_content)
        self.assertNotIn(portable_new, p_content)
        self.assertNotIn(str(portable_pid), p_content)
        self.assertIn("!JAVIER_TARGET!", p_content)
        self.assertIn("!JAVIER_NEW_EXE!", p_content)

        installer_path = r"C:\Users\tester\Temp\JAVIER-Setup.exe"
        app_exe = r"C:\Program Files\JAVIER\JAVIER.exe"
        installed_pid = 543210
        installed_cmd = os.path.join(tmp_cmd_dir, "installed.cmd")

        out_i = updater.build_installed_update_script(
            installer_path, app_exe, installed_pid, cmd_path=installed_cmd
        )
        with open(out_i, "r", encoding="utf-8") as f:
            i_content = f.read()

        self.assertNotIn(installer_path, i_content)
        self.assertNotIn(app_exe, i_content)
        self.assertNotIn(str(installed_pid), i_content)
        self.assertIn("!JAVIER_INSTALLER!", i_content)
        self.assertIn("!JAVIER_APP_EXE!", i_content)
        self.assertIn("!JAVIER_OLD_PID!", i_content)

        # Rechaza rutas con " o \n
        for bad_path in (r'C:\bad"path\app.exe', "C:\\bad\npath\\app.exe"):
            with self.subTest(bad_path=bad_path):
                with self.assertRaises(ValueError):
                    updater.build_portable_swap_script(bad_path, portable_new, 1234, cmd_path=portable_cmd)
                with self.assertRaises(ValueError):
                    updater.build_portable_swap_script(portable_target, bad_path, 1234, cmd_path=portable_cmd)
                with self.assertRaises(ValueError):
                    updater.build_installed_update_script(bad_path, app_exe, 1234, cmd_path=installed_cmd)
                with self.assertRaises(ValueError):
                    updater.build_installed_update_script(installer_path, bad_path, 1234, cmd_path=installed_cmd)


class TunnelSecurityTests(unittest.TestCase):
    def test_extract_cloudflared_release_from_digest_and_body_and_fail_closed(self):
        valid_url = (
            "https://github.com/cloudflare/cloudflared/releases/download/2025.2.0/"
            "cloudflared-windows-amd64.exe"
        )
        digest_hex = "a" * 64
        body_hex = "b" * 64

        # Extrae desde asset["digest"]
        url1, sha1 = tunnel._extract_cloudflared_release(
            {
                "assets": [
                    {
                        "name": "cloudflared-windows-amd64.exe",
                        "browser_download_url": valid_url,
                        "digest": f"sha256:{digest_hex.upper()}",
                    }
                ],
                "body": "",
            }
        )
        self.assertEqual(url1, valid_url)
        self.assertEqual(sha1, digest_hex)

        # Extrae desde body cuando digest no está
        url2, sha2 = tunnel._extract_cloudflared_release(
            {
                "assets": [
                    {
                        "name": "cloudflared-windows-amd64.exe",
                        "browser_download_url": valid_url,
                    }
                ],
                "body": f"cloudflared-windows-amd64.exe: {body_hex}",
            }
        )
        self.assertEqual(url2, valid_url)
        self.assertEqual(sha2, body_hex)

        # Rechaza URL fuera del prefijo oficial
        with self.assertRaises(ValueError):
            tunnel._extract_cloudflared_release(
                {
                    "assets": [
                        {
                            "name": "cloudflared-windows-amd64.exe",
                            "browser_download_url": "https://evil.example/cloudflared-windows-amd64.exe",
                            "digest": f"sha256:{digest_hex}",
                        }
                    ]
                }
            )

        # Fail closed si falta SHA-256
        with self.assertRaises(ValueError):
            tunnel._extract_cloudflared_release(
                {
                    "assets": [
                        {
                            "name": "cloudflared-windows-amd64.exe",
                            "browser_download_url": valid_url,
                        }
                    ],
                    "body": "Sin checksums aquí",
                }
            )

    def test_ensure_binary_rejects_bad_hash_and_authenticode_failure(self):
        tmp_bin_dir = tempfile.mkdtemp(prefix="javier_cf_test_")
        self.addCleanup(lambda: shutil.rmtree(tmp_bin_dir, ignore_errors=True))
        local_bin = os.path.join(tmp_bin_dir, "cloudflared.exe")
        part_bin = local_bin + ".part"

        payload_bytes = b"MZ" + (b"\x00" * tunnel.MIN_BINARY_BYTES)
        good_sha = hashlib.sha256(payload_bytes).hexdigest()
        wrong_sha = "f" * 64
        cf_url = (
            "https://github.com/cloudflare/cloudflared/releases/download/2025.2.0/"
            "cloudflared-windows-amd64.exe"
        )

        def make_urlopen(expected_sha: str):
            release_json = json.dumps(
                {
                    "assets": [
                        {
                            "name": "cloudflared-windows-amd64.exe",
                            "browser_download_url": cf_url,
                            "digest": f"sha256:{expected_sha}",
                        }
                    ]
                }
            ).encode("utf-8")

            def _open(req, timeout=0):
                url = req.full_url if hasattr(req, "full_url") else str(req)
                if url == tunnel.CLOUDFLARED_API_LATEST:
                    return _FakeHTTPResponse(release_json)
                return _FakeHTTPResponse(payload_bytes)

            return _open

        mgr = tunnel.CloudflareTunnelManager()

        # Caso 1: Hash inválido
        with (
            patch.object(tunnel, "get_cloudflared_path", return_value=local_bin),
            patch.object(tunnel, "get_bin_dir", return_value=tmp_bin_dir),
            patch.object(tunnel.shutil, "which", return_value=None),
            patch.object(tunnel.urllib.request, "urlopen", side_effect=make_urlopen(wrong_sha)),
            patch.object(tunnel, "_verify_authenticode_signature") as mock_auth,
        ):
            with self.assertRaises(ValueError):
                mgr.ensure_binary()
            mock_auth.assert_not_called()
            self.assertFalse(os.path.exists(part_bin))
            self.assertFalse(os.path.exists(local_bin))

        # Caso 2: Hash válido, pero falla verificación Authenticode
        with (
            patch.object(tunnel, "get_cloudflared_path", return_value=local_bin),
            patch.object(tunnel, "get_bin_dir", return_value=tmp_bin_dir),
            patch.object(tunnel.shutil, "which", return_value=None),
            patch.object(tunnel.urllib.request, "urlopen", side_effect=make_urlopen(good_sha)),
            patch.object(
                tunnel,
                "_verify_authenticode_signature",
                side_effect=ValueError("Firma inválida"),
            ) as mock_auth,
        ):
            with self.assertRaises(ValueError):
                mgr.ensure_binary()
            mock_auth.assert_called_once_with(part_bin)
            self.assertFalse(os.path.exists(part_bin))
            self.assertFalse(os.path.exists(local_bin))


class ProcessesSecurityTests(unittest.TestCase):
    def test_rejects_wildcards_flags_paths_and_protected_processes(self):
        invalid_names = [
            "*.exe",
            "svch*",
            "/F",
            "-im",
            r"..\cmd.exe",
            "lsass.exe",
            "winlogon.exe",
            "lsaiso.exe",
            "LSASS.EXE",
        ]
        with patch.object(processes.psutil, "process_iter") as mock_iter:
            for name in invalid_names:
                with self.subTest(name=name):
                    ok, msg = processes.terminar_proceso_por_nombre(name)
                    self.assertFalse(ok)
                    self.assertTrue(msg)
            mock_iter.assert_not_called()

    def test_exact_termination_via_psutil_without_taskkill(self):
        self.assertFalse(hasattr(processes, "subprocess"))

        target_proc = MagicMock()
        target_proc.pid = 4242
        target_proc.info = {"pid": 4242, "name": "notepad.exe"}
        target_proc.children.return_value = []

        other_proc = MagicMock()
        other_proc.pid = 4343
        other_proc.info = {"pid": 4343, "name": "notepad++.exe"}

        with (
            patch.object(processes.psutil, "process_iter", return_value=[target_proc, other_proc]),
            patch.object(processes.psutil, "wait_procs", return_value=([target_proc], [])) as mock_wait,
        ):
            ok, msg = processes.terminar_proceso_por_nombre("notepad.exe")

        self.assertTrue(ok)
        self.assertIn("notepad.exe", msg)
        target_proc.terminate.assert_called_once()
        other_proc.terminate.assert_not_called()
        mock_wait.assert_called_once_with([target_proc], timeout=3.0)


class GitAndWorkflowSecurityTests(unittest.TestCase):
    def test_settings_json_is_untracked_but_exists_on_disk(self):
        settings_path = os.path.join(ROOT, "config", "settings.json")
        self.assertTrue(os.path.isfile(settings_path))

        proc = subprocess.run(
            ["git", "ls-files", "config/settings.json"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout.strip(), "")

    def test_release_workflow_has_no_expression_interpolation_in_run_blocks(self):
        wf_path = os.path.join(ROOT, ".github", "workflows", "release.yml")
        with open(wf_path, "r", encoding="utf-8") as f:
            lines = f.read().splitlines()

        in_run_block = False
        run_indent = 0
        for lineno, line in enumerate(lines, start=1):
            stripped = line.lstrip(" ")
            indent = len(line) - len(stripped)

            if in_run_block:
                if stripped == "" or indent > run_indent:
                    self.assertNotIn(
                        "${{",
                        line,
                        f"Expresión ${{{{ }}}} prohibida dentro de run: en línea {lineno}",
                    )
                    continue
                in_run_block = False

            if re.match(r"^(?:-\s*)?run:\s*", stripped):
                after_colon = stripped.split(":", 1)[1].strip()
                if after_colon.startswith("|") or after_colon.startswith(">"):
                    in_run_block = True
                    run_indent = indent
                else:
                    self.assertNotIn(
                        "${{",
                        after_colon,
                        f"Expresión ${{{{ }}}} prohibida en run: línea {lineno}",
                    )

    def test_gitignore_ignores_settings_json_but_allows_example(self):
        ignored_proc = subprocess.run(
            ["git", "check-ignore", "config/settings.json", "sub/settings.json"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(ignored_proc.returncode, 0)
        self.assertIn("config/settings.json", ignored_proc.stdout)
        self.assertIn("sub/settings.json", ignored_proc.stdout)

        example_proc = subprocess.run(
            ["git", "check-ignore", "config/settings.example.json"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(example_proc.returncode, 1)

    def test_init_settings_script_creates_without_overwriting(self):
        script_path = os.path.join(ROOT, "scripts", "init_settings.py")
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "config", "settings.json")
            first = subprocess.run(
                [sys.executable, script_path, "--target", target],
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertTrue(os.path.isfile(target))

            with open(target, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.assertEqual(len(data["seguridad"]["secret_key"]), 64)
            self.assertNotIn("token_hash", data["seguridad"])
            self.assertGreaterEqual(len(data["portal"]["llave"]), 16)

            data["custom_marker"] = "conservar"
            with open(target, "w", encoding="utf-8") as f:
                json.dump(data, f)

            second = subprocess.run(
                [sys.executable, script_path, "--target", target],
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(second.returncode, 0, second.stderr)
            with open(target, "r", encoding="utf-8") as f:
                preserved = json.load(f)
            self.assertEqual(preserved.get("custom_marker"), "conservar")
            self.assertEqual(preserved["seguridad"]["secret_key"], data["seguridad"]["secret_key"])

            forced = subprocess.run(
                [sys.executable, script_path, "--target", target, "--force"],
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(forced.returncode, 0, forced.stderr)
            with open(target, "r", encoding="utf-8") as f:
                recreated = json.load(f)
            self.assertNotIn("custom_marker", recreated)
            self.assertNotEqual(recreated["seguridad"]["secret_key"], data["seguridad"]["secret_key"])

    def test_installer_creates_settings_json_only_if_absent(self):
        iss_path = os.path.join(ROOT, "installer", "javier.iss")
        with open(iss_path, "r", encoding="utf-8") as f:
            iss_text = f.read()
        self.assertIn("settings.example.json", iss_text)
        self.assertIn('DestName: "settings.json"', iss_text)
        self.assertIn("onlyifdoesntexist", iss_text)
        self.assertIn("uninsneveruninstall", iss_text)


class SecretStoreTests(unittest.TestCase):
    def test_dpapi_roundtrip_idempotence_and_main_config_migration(self):
        from plugins import secret_store

        if not secret_store.disponible():
            self.skipTest("DPAPI solo aplica en Windows")

        plain = "AIzaSySuperSecretKey_12345"
        enc = secret_store.cifrar(plain)
        self.assertTrue(enc.startswith(secret_store.PREFIX))
        self.assertNotIn(plain, enc)
        self.assertEqual(secret_store.cifrar(enc), enc)
        self.assertEqual(secret_store.descifrar(enc), plain)
        self.assertEqual(secret_store.descifrar("texto-plano"), "texto-plano")

        tmp_dir = tempfile.mkdtemp(prefix="javier_dpapi_test_")
        self.addCleanup(lambda: shutil.rmtree(tmp_dir, ignore_errors=True))
        cfg_path = os.path.join(tmp_dir, "settings.json")

        legacy_cfg = {
            "seguridad": {"secret_key": "test-secret"},
            "tunel": {"activo": True, "token": "cf-tunnel-secret-999"},
            "asistente": {
                "api_key": "AIzaLegacyKey_1",
                "api_keys": {"gemini": "AIzaLegacyKey_1", "groq": "gsk_LegacyGroq_2"},
            },
        }
        with open(cfg_path, "w", encoding="utf-8") as f:
            json.dump(legacy_cfg, f)

        orig = (main.RUTA_CONFIG, main.RUTA_EJEMPLO, main.config, main._config_mtime)
        try:
            main.RUTA_CONFIG = cfg_path
            main.RUTA_EJEMPLO = cfg_path
            loaded = main.cargar_configuracion()

            # En memoria se devuelven descifrados
            self.assertEqual(loaded["tunel"]["token"], "cf-tunnel-secret-999")
            self.assertEqual(loaded["asistente"]["api_key"], "AIzaLegacyKey_1")
            self.assertEqual(loaded["asistente"]["api_keys"]["groq"], "gsk_LegacyGroq_2")

            # En disco quedó migrado automáticamente a DPAPI sin texto plano
            with open(cfg_path, "r", encoding="utf-8") as f:
                raw_disk = f.read()
            self.assertNotIn("cf-tunnel-secret-999", raw_disk)
            self.assertNotIn("AIzaLegacyKey_1", raw_disk)
            self.assertNotIn("gsk_LegacyGroq_2", raw_disk)
            disk_json = json.loads(raw_disk)
            self.assertTrue(disk_json["tunel"]["token"].startswith(secret_store.PREFIX))
            self.assertTrue(disk_json["asistente"]["api_key"].startswith(secret_store.PREFIX))
            self.assertTrue(disk_json["asistente"]["api_keys"]["groq"].startswith(secret_store.PREFIX))

            # Guardar de nuevo no muta el diccionario en memoria ni deja texto plano en disco
            main.guardar_configuracion(loaded)
            self.assertEqual(loaded["tunel"]["token"], "cf-tunnel-secret-999")
            with open(cfg_path, "r", encoding="utf-8") as f:
                raw_disk2 = f.read()
            self.assertNotIn("cf-tunnel-secret-999", raw_disk2)
        finally:
            main.RUTA_CONFIG, main.RUTA_EJEMPLO, main.config, main._config_mtime = orig


if __name__ == "__main__":
    unittest.main()
