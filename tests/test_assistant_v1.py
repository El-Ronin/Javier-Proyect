"""Pruebas unitarias y de integración para J.A.V.I.E.R. v1.0.0 (Asistente IA, archivos y apagado).

Ejecutar: python -m unittest discover -s tests -v
"""
from datetime import datetime
import io
import json
import os
import re
import shutil
import sys
import tarfile
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch
import urllib.error
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from werkzeug.security import generate_password_hash  # noqa: E402

import main  # noqa: E402
import runtime_paths  # noqa: E402
import updater  # noqa: E402
from plugins import ai_local, assistant, files, processes, system  # noqa: E402
from scripts import build_packages  # noqa: E402


class _FakeHTTPResponse:
    def __init__(self, payload: bytes | dict, status: int = 200, headers: dict | None = None):
        raw = json.dumps(payload).encode("utf-8") if isinstance(payload, dict) else payload
        self._buf = io.BytesIO(raw)
        self.status = status
        self.headers = headers or {"Content-Length": str(len(raw))}

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()

    def close(self):
        self._buf.close()


class FilesPluginTests(unittest.TestCase):
    def setUp(self):
        self._tmp_dir = tempfile.mkdtemp(prefix="javier_files_test_")
        self._desktop = os.path.join(self._tmp_dir, "Desktop")
        self._docs = os.path.join(self._tmp_dir, "Documents")
        os.makedirs(self._desktop, exist_ok=True)
        os.makedirs(self._docs, exist_ok=True)
        self._roots = {"desktop": self._desktop, "documents": self._docs}

        self._ppt_juan = os.path.join(self._desktop, "Presentación Juan Q4.pptx")
        self._pdf_notas = os.path.join(self._desktop, "Notas clase.pdf")
        self._doc_juan = os.path.join(self._docs, "Contrato Juan.docx")
        self._env_file = os.path.join(self._desktop, ".env")
        self._key_file = os.path.join(self._desktop, "privada.key")
        self._settings_file = os.path.join(self._desktop, "settings.json")
        os.makedirs(os.path.join(self._desktop, ".ssh"), exist_ok=True)
        self._ssh_file = os.path.join(self._desktop, ".ssh", "id_rsa")
        self._outside_file = os.path.join(self._tmp_dir, "secreto_fuera.txt")

        for path, data in (
            (self._ppt_juan, b"PPTX-DEMO-DATA"),
            (self._pdf_notas, b"PDF-DEMO-DATA"),
            (self._doc_juan, b"DOCX-DEMO-DATA"),
            (self._env_file, b"SECRET=123"),
            (self._key_file, b"PRIVATE-KEY"),
            (self._settings_file, b'{"seguridad": {}}'),
            (self._ssh_file, b"SSH-KEY"),
            (self._outside_file, b"OUTSIDE"),
        ):
            with open(path, "wb") as f:
                f.write(data)

    def tearDown(self):
        shutil.rmtree(self._tmp_dir, ignore_errors=True)

    def test_buscar_archivos_encuentra_ppt_juan_en_escritorio(self):
        res = files.buscar_archivos(
            consulta="ppt Juan",
            carpeta="escritorio",
            limite=5,
            allowed_roots=self._roots,
        )
        self.assertGreaterEqual(len(res), 1)
        self.assertEqual(res[0]["nombre"], "Presentación Juan Q4.pptx")
        self.assertEqual(res[0]["carpeta"], "Escritorio")

    def test_bloquea_archivos_sensibles_y_fuera_de_raiz(self):
        for blocked in (
            self._env_file,
            self._key_file,
            self._settings_file,
            self._ssh_file,
            self._outside_file,
            os.path.join(self._desktop, "..", "secreto_fuera.txt"),
        ):
            with self.subTest(path=blocked):
                self.assertFalse(files.es_ruta_permitida(blocked, allowed_roots=self._roots))

        res = files.buscar_archivos(consulta="settings key env", allowed_roots=self._roots)
        names = {r["nombre"] for r in res}
        self.assertNotIn(".env", names)
        self.assertNotIn("privada.key", names)
        self.assertNotIn("settings.json", names)
        self.assertNotIn("id_rsa", names)

    def test_file_share_store_oculta_ruta_y_respeta_ttl(self):
        store = files.FileShareStore(ttl_seconds=60)
        res = files.buscar_archivos(consulta="Juan", carpeta="escritorio", allowed_roots=self._roots)
        shared = store.register(res[0])

        self.assertNotIn("ruta_absoluta", shared)
        self.assertNotIn(self._tmp_dir, json.dumps(shared))
        self.assertTrue(shared["url"].startswith("/api/asistente/archivo/"))

        path, nombre = store.resolve(shared["token"], allowed_roots=self._roots)
        self.assertEqual(os.path.realpath(path), os.path.realpath(self._ppt_juan))
        self.assertEqual(nombre, "Presentación Juan Q4.pptx")

        # Token expirado
        store._entries[shared["token"]]["expires_at"] = time.monotonic() - 1
        expired_path, expired_name = store.resolve(shared["token"], allowed_roots=self._roots)
        self.assertIsNone(expired_path)
        self.assertIsNone(expired_name)


class SystemShutdownTests(unittest.TestCase):
    def tearDown(self):
        with patch.object(system.subprocess, "run", return_value=MagicMock(returncode=0)):
            system.cancelar_apagado_programado()

    def test_calcular_segundos_hasta_hora(self):
        base = datetime(2026, 12, 4, 22, 0, 0)
        self.assertEqual(system.calcular_segundos_hasta_hora("23:30", ahora=base), 5400)
        self.assertEqual(system.calcular_segundos_hasta_hora("21:00", ahora=base), 23 * 3600)
        self.assertIsNone(system.calcular_segundos_hasta_hora("25:99", ahora=base))
        self.assertIsNone(system.calcular_segundos_hasta_hora("hola", ahora=base))

    def test_programar_y_cancelar_apagado_mockeado(self):
        ok_bad, _, _ = system.programar_apagado(5, accion="apagar")
        self.assertFalse(ok_bad)

        with patch.object(system.subprocess, "run", return_value=MagicMock(returncode=0, stdout="", stderr="")) as mock_run:
            ok, msg, estado = system.programar_apagado(1800, accion="apagar")
            self.assertTrue(ok)
            self.assertIn("30 min", msg)
            self.assertTrue(estado["activo"])
            self.assertEqual(estado["accion"], "apagar")

            called_cmds = [call.args[0] for call in mock_run.call_args_list]
            self.assertIn(["shutdown", "/s", "/t", "1800"], called_cmds)

            st_actual = system.obtener_apagado_programado()
            self.assertTrue(st_actual["activo"])

            ok_c, msg_c = system.cancelar_apagado_programado()
            self.assertTrue(ok_c)
            self.assertIn("cancelada", msg_c.lower())
            self.assertFalse(system.obtener_apagado_programado()["activo"])


class ProcessesSearchTests(unittest.TestCase):
    def test_subprocess_still_absent_and_alias_search_excludes_protected(self):
        self.assertFalse(hasattr(processes, "subprocess"))

        p_chrome = MagicMock()
        p_chrome.info = {"pid": 1001, "name": "chrome.exe"}
        p_chrome.memory_info.return_value = MagicMock(rss=200 * 1024 * 1024)

        p_lsass = MagicMock()
        p_lsass.info = {"pid": 500, "name": "lsass.exe"}
        p_lsass.memory_info.return_value = MagicMock(rss=50 * 1024 * 1024)

        with patch.object(processes.psutil, "process_iter", return_value=[p_chrome, p_lsass]):
            res_chrome = processes.buscar_procesos_por_nombre("Google Chrome")
            self.assertEqual(len(res_chrome), 1)
            self.assertEqual(res_chrome[0]["nombre"], "chrome.exe")

            res_lsass = processes.buscar_procesos_por_nombre("lsass.exe")
            self.assertEqual(res_lsass, [])


class LocalEngineTests(unittest.TestCase):
    def test_extract_llama_release_valid_and_rejects_untrusted(self):
        good_url = "https://github.com/ggml-org/llama.cpp/releases/download/b5000/llama-b5000-bin-win-cpu-x64.zip"
        url, sha = ai_local._extract_llama_release(
            {
                "assets": [
                    {
                        "name": "llama-b5000-bin-win-cpu-x64.zip",
                        "browser_download_url": good_url,
                        "digest": "sha256:" + ("a" * 64),
                    }
                ]
            }
        )
        self.assertEqual(url, good_url)
        self.assertEqual(sha, "a" * 64)

        with self.assertRaises(ValueError):
            ai_local._extract_llama_release(
                {
                    "assets": [
                        {
                            "name": "llama-b5000-bin-win-cpu-x64.zip",
                            "browser_download_url": "https://evil.example/llama.zip",
                        }
                    ]
                }
            )

    def test_safe_extract_rejects_zip_slip_and_extracts_valid_exe(self):
        tmp_dir = tempfile.mkdtemp(prefix="javier_zip_test_")
        self.addCleanup(lambda: shutil.rmtree(tmp_dir, ignore_errors=True))

        bad_zip = os.path.join(tmp_dir, "bad.zip")
        with zipfile.ZipFile(bad_zip, "w") as zf:
            zf.writestr("../evil.exe", b"MZevil")

        with self.assertRaises(ValueError):
            ai_local._safe_extract_llama_zip(bad_zip, os.path.join(tmp_dir, "out_bad"))

        good_zip = os.path.join(tmp_dir, "good.zip")
        with zipfile.ZipFile(good_zip, "w") as zf:
            zf.writestr("bin/llama-server.exe", b"MZ" + b"\x00" * 64)
            zf.writestr("bin/ggml.dll", b"MZ" + b"\x00" * 32)

        out_dir = os.path.join(tmp_dir, "out_good")
        exe_path = ai_local._safe_extract_llama_zip(good_zip, out_dir)
        self.assertTrue(os.path.isfile(exe_path))
        self.assertTrue(os.path.isfile(os.path.join(out_dir, "ggml.dll")))

    def test_extract_llama_release_list_skips_missing_and_supports_tar_gz_and_vulkan(self):
        releases_payload = [
            {
                "tag_name": "b7002",
                "draft": False,
                "prerelease": False,
                "assets": [
                    {
                        "name": "llama-b7002-bin-ubuntu-x64.tar.gz",
                        "browser_download_url": "https://github.com/ggml-org/llama.cpp/releases/download/b7002/llama-b7002-bin-ubuntu-x64.tar.gz",
                    },
                    {
                        "name": "cudart-llama-bin-win-cuda-12.4-x64.zip",
                        "browser_download_url": "https://github.com/ggml-org/llama.cpp/releases/download/b7002/cudart-llama-bin-win-cuda-12.4-x64.zip",
                    },
                ],
            },
            {
                "tag_name": "b7001",
                "draft": False,
                "prerelease": False,
                "assets": [
                    {
                        "name": "llama-b7001-bin-win-vulkan-x64.tar.gz",
                        "browser_download_url": "https://github.com/ggml-org/llama.cpp/releases/download/b7001/llama-b7001-bin-win-vulkan-x64.tar.gz",
                    }
                ],
            },
        ]
        url, _ = ai_local._extract_llama_release(releases_payload)
        self.assertTrue(url.endswith("llama-b7001-bin-win-vulkan-x64.tar.gz"))

        priority_payload = {
            "assets": [
                {
                    "name": "llama-b7003-bin-win-vulkan-x64.zip",
                    "browser_download_url": "https://github.com/ggml-org/llama.cpp/releases/download/b7003/llama-b7003-bin-win-vulkan-x64.zip",
                },
                {
                    "name": "llama-b7003-bin-win-cpu-x64.zip",
                    "browser_download_url": "https://github.com/ggml-org/llama.cpp/releases/download/b7003/llama-b7003-bin-win-cpu-x64.zip",
                },
            ]
        }
        prio_url, _ = ai_local._extract_llama_release(priority_payload)
        self.assertTrue(prio_url.endswith("llama-b7003-bin-win-cpu-x64.zip"))

    def test_safe_extract_llama_archive_tar_gz_and_rejects_tar_slip(self):
        tmp_dir = tempfile.mkdtemp(prefix="javier_tar_test_")
        self.addCleanup(lambda: shutil.rmtree(tmp_dir, ignore_errors=True))

        bad_tar = os.path.join(tmp_dir, "bad.tar.gz")
        with tarfile.open(bad_tar, "w:gz") as tf:
            info = tarfile.TarInfo("../evil.exe")
            data = b"MZevil"
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))

        with self.assertRaises(ValueError):
            ai_local._safe_extract_llama_archive(bad_tar, os.path.join(tmp_dir, "out_bad"))

        good_tar = os.path.join(tmp_dir, "good.tar.gz")
        with tarfile.open(good_tar, "w:gz") as tf:
            for arc_name, payload in (
                ("build/llama-server.exe", b"MZ" + b"\x00" * 64),
                ("build/ggml.dll", b"MZ" + b"\x00" * 32),
            ):
                ti = tarfile.TarInfo(arc_name)
                ti.size = len(payload)
                tf.addfile(ti, io.BytesIO(payload))

        out_dir = os.path.join(tmp_dir, "out_good")
        exe_path = ai_local._safe_extract_llama_archive(good_tar, out_dir)
        self.assertTrue(os.path.isfile(exe_path))
        self.assertTrue(os.path.isfile(os.path.join(out_dir, "ggml.dll")))

    def test_local_manager_starts_on_demand_and_unloads(self):
        tmp_dir = tempfile.mkdtemp(prefix="javier_llm_test_")
        self.addCleanup(lambda: shutil.rmtree(tmp_dir, ignore_errors=True))

        fake_bin = os.path.join(tmp_dir, "llama-server.exe")
        fake_models = os.path.join(tmp_dir, "models")
        os.makedirs(fake_models, exist_ok=True)
        fake_gguf = os.path.join(fake_models, ai_local.LOCAL_MODELS["qwen2.5-3b"]["filename"])
        with open(fake_bin, "wb") as f:
            f.write(b"MZ" + b"\x00" * (2 * 1024 * 1024))
        with open(fake_gguf, "wb") as f:
            f.write(b"GGUF" + b"\x00" * (2 * 1024 * 1024))

        fake_proc = MagicMock()
        fake_proc.poll.return_value = None

        mgr = ai_local.LocalLLMManager()
        with (
            patch.object(ai_local, "get_llama_server_path", return_value=fake_bin),
            patch.object(ai_local, "get_ai_models_dir", return_value=fake_models),
            patch.object(ai_local, "get_log_dir", return_value=tmp_dir),
            patch.object(ai_local.subprocess, "Popen", return_value=fake_proc) as mock_popen,
            patch.object(ai_local.urllib.request, "urlopen", return_value=_FakeHTTPResponse(b"ok", status=200)),
        ):
            st_before = mgr.get_state("qwen2.5-3b")
            self.assertEqual(st_before["status"], "idle")

            base_url = mgr.ensure_running("qwen2.5-3b", idle_timeout_min=5)
            self.assertTrue(base_url.startswith("http://127.0.0.1:"))
            mock_popen.assert_called_once()
            self.assertEqual(mock_popen.call_args.kwargs.get("cwd"), tmp_dir)

            st_run = mgr.get_state("qwen2.5-3b")
            self.assertEqual(st_run["status"], "running")

            ok_u, _ = mgr.unload()
            self.assertTrue(ok_u)
            fake_proc.terminate.assert_called_once()
            self.assertEqual(mgr.get_state("qwen2.5-3b")["status"], "idle")


class AssistantOrchestratorTests(unittest.TestCase):
    def test_gemini_interactions_function_call_sends_file_attachment(self):
        tmp_dir = tempfile.mkdtemp(prefix="javier_asst_test_")
        self.addCleanup(lambda: shutil.rmtree(tmp_dir, ignore_errors=True))
        desktop = os.path.join(tmp_dir, "Desktop")
        os.makedirs(desktop, exist_ok=True)
        ppt = os.path.join(desktop, "Juan.pptx")
        with open(ppt, "wb") as f:
            f.write(b"PPTX")

        turn1 = {
            "id": "int_1",
            "status": "requires_action",
            "steps": [
                {
                    "type": "function_call",
                    "id": "call_1",
                    "name": "buscar_y_enviar_archivo",
                    "arguments": {"consulta": "Juan", "carpeta": "escritorio", "tipo": "ppt"},
                }
            ],
        }
        turn2 = {
            "id": "int_2",
            "status": "completed",
            "steps": [
                {
                    "type": "model_output",
                    "content": [{"type": "text", "text": "Aquí tienes la presentación Juan.pptx."}],
                }
            ],
        }

        posted_bodies = []

        def fake_gemini_post(api_key, body, timeout=45):
            posted_bodies.append(json.loads(json.dumps(body)))
            return turn1 if len(posted_bodies) == 1 else turn2

        mgr = assistant.AssistantManager()
        cfg = {
            "activo": True,
            "modo": "api",
            "proveedor_api": "gemini",
            "modelo_api": "gemini-4-hydrogen",
            "api_key": "AIzaFakeTestKey123456",
        }

        with (
            patch.object(files, "obtener_carpetas_permitidas", return_value={"desktop": desktop}),
            patch.object(assistant, "_gemini_post", side_effect=fake_gemini_post),
        ):
            res = mgr.chat("sid_1", "envíame el ppt Juan del escritorio", cfg)

        self.assertEqual(res["status"], "ok")
        self.assertIn("Juan.pptx", res["reply"])
        self.assertEqual(len(res["attachments"]), 1)
        self.assertEqual(res["attachments"][0]["nombre"], "Juan.pptx")
        self.assertEqual(posted_bodies[0]["model"], "gemini-4-hydrogen")
        self.assertEqual(posted_bodies[1]["input"][-1]["type"], "function_result")
        self.assertEqual(posted_bodies[1]["input"][-1]["call_id"], "call_1")

    def test_local_inline_json_tool_fallback_schedules_shutdown(self):
        mgr = assistant.AssistantManager()
        cfg = {
            "activo": True,
            "modo": "local",
            "modelo_local": "qwen2.5-3b",
            "inactividad_min": 5,
        }

        responses = [
            {"choices": [{"message": {"content": '{"tool": "programar_apagado", "arguments": {"minutos": 20, "accion": "apagar"}}'}}]},
            {"choices": [{"message": {"content": "Apagado programado en 20 minutos."}}]},
        ]

        with (
            patch.object(mgr.local_llm, "get_state", return_value={"selected_ready": True}),
            patch.object(mgr.local_llm, "chat_completion", side_effect=responses),
            patch.object(assistant, "programar_apagado", return_value=(True, "Apagado programado en 20 min.", {"activo": True})) as mock_prog,
            patch.object(assistant, "obtener_apagado_programado", return_value={"activo": True, "accion": "apagar", "segundos_restantes": 1200, "hora_objetivo_texto": "22:20"}),
        ):
            res = mgr.chat("sid_local", "apaga la pc en 20 minutos", cfg)

        self.assertEqual(res["status"], "ok")
        mock_prog.assert_called_once_with(1200, accion="apagar")
        self.assertEqual(res["actions"][0]["type"], "cancel_shutdown")

    def test_key_masking_and_sanitization(self):
        self.assertEqual(assistant.mask_api_key("AIzaSyABC12345XYZ"), "AIza••••5XYZ")
        cfg = assistant.sanitizar_config_asistente(
            {"modo": "api", "proveedor_api": "gemini", "api_key": ""},
            existing_key="AIzaPreservedKey",
        )
        self.assertEqual(cfg["api_key"], "AIzaPreservedKey")
        cfg_cleared = assistant.sanitizar_config_asistente(
            {"modo": "api", "clear_api_key": True},
            existing_key="AIzaPreservedKey",
        )
        self.assertEqual(cfg_cleared["api_key"], "")

    def test_gemini_fallback_to_generate_content_and_retry_503(self):
        mgr = assistant.AssistantManager()
        cfg = {
            "activo": True,
            "modo": "api",
            "proveedor_api": "gemini",
            "modelo_api": "gemini-2.5-flash",
            "api_key": "AIzaFakeFallbackKey",
        }

        http_404 = urllib.error.HTTPError(
            assistant.GEMINI_INTERACTIONS_URL,
            404,
            "Not Found",
            {},
            io.BytesIO(b'{"error": {"message": "Model not supported on interactions"}}'),
        )
        gc_responses = [
            {
                "candidates": [
                    {
                        "content": {
                            "role": "model",
                            "parts": [
                                {"functionCall": {"name": "estado_sistema", "args": {}}},
                            ],
                        }
                    }
                ]
            },
            {
                "candidates": [
                    {
                        "content": {
                            "role": "model",
                            "parts": [{"text": "CPU al 15% y RAM al 40%."}],
                        }
                    }
                ]
            },
        ]

        with (
            patch.object(assistant, "_gemini_post", side_effect=http_404),
            patch.object(assistant, "_gemini_generate_content_post", side_effect=gc_responses) as mock_gc,
            patch.object(assistant, "obtener_estado_sistema", return_value=(True, {"cpu_percent": 15, "ram_percent": 40})),
        ):
            res = mgr.chat("sid_fb", "estado del sistema", cfg)

        self.assertEqual(res["status"], "ok")
        self.assertIn("CPU al 15%", res["reply"])
        self.assertEqual(mock_gc.call_count, 2)

        # Gemma sin systemInstruction/tools: 400 en primer intento y éxito al incrustar prompt
        http_400_tools = urllib.error.HTTPError(
            "https://generativelanguage.googleapis.com/v1beta/models/gemma-3-27b-it:generateContent",
            400,
            "Bad Request",
            {},
            io.BytesIO(b'{"error": {"message": "Developer instruction is not enabled"}}'),
        )
        gemma_calls = []

        def fake_gc_gemma(api_key, model, body, timeout=45):
            gemma_calls.append(body)
            if len(gemma_calls) == 1:
                raise http_400_tools
            return {"candidates": [{"content": {"parts": [{"text": "Hola desde Gemma."}]}}]}

        with (
            patch.object(assistant, "_gemini_post", side_effect=urllib.error.HTTPError(
                assistant.GEMINI_INTERACTIONS_URL, 400, "Bad", {}, io.BytesIO(b"{}")
            )),
            patch.object(assistant, "_gemini_generate_content_post", side_effect=fake_gc_gemma),
        ):
            res_gemma = mgr.chat(
                "sid_gemma",
                "hola",
                {**cfg, "modelo_api": "gemma-3-27b-it"},
            )
        self.assertEqual(res_gemma["status"], "ok")
        self.assertIn("Gemma", res_gemma["reply"])
        self.assertNotIn("systemInstruction", gemma_calls[1])

        # Reintento automático ante 503 en Interactions API
        http_503 = urllib.error.HTTPError(
            assistant.GEMINI_INTERACTIONS_URL,
            503,
            "Unavailable",
            {},
            io.BytesIO(b'{"error": {"message": "high demand"}}'),
        )
        ok_resp = {
            "id": "int_ok",
            "steps": [{"type": "model_output", "content": [{"type": "text", "text": "Todo bien"}]}],
        }
        with (
            patch.object(assistant.time, "sleep"),
            patch.object(assistant, "_gemini_post", side_effect=[http_503, ok_resp]) as mock_gp,
        ):
            res_retry = mgr.chat("sid_503", "hola", cfg)
        self.assertEqual(res_retry["status"], "ok")
        self.assertEqual(res_retry["reply"], "Todo bien")
        self.assertEqual(mock_gp.call_count, 2)

    def test_gemini_fetch_models_filters_non_chat_and_sorts_newest(self):
        mgr = assistant.AssistantManager()
        payload = {
            "models": [
                {"name": "models/gemini-2.0-flash", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-3.1-flash-image", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-3.8-live", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-robotics-er", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-3.8-flash", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemma-4-31b-it", "supportedGenerationMethods": ["generateContent"]},
            ]
        }
        with patch.object(assistant.urllib.request, "urlopen", return_value=_FakeHTTPResponse(payload)):
            res = mgr.fetch_provider_models("gemini", "AIzaTestFetch")
        self.assertTrue(res["ok"])
        ids = [m["id"] for m in res["models"]]
        self.assertIn("gemini-3.8-flash", ids)
        self.assertIn("gemma-4-31b-it", ids)
        self.assertIn("gemini-2.0-flash", ids)
        self.assertNotIn("gemini-3.1-flash-image", ids)
        self.assertNotIn("gemini-3.8-live", ids)
        self.assertNotIn("gemini-robotics-er", ids)
        self.assertLess(ids.index("gemini-2.0-flash"), ids.index("gemma-4-31b-it"))


class FlaskAssistantRoutesTests(unittest.TestCase):
    def setUp(self):
        self._tmp_dir = tempfile.mkdtemp(prefix="javier_flask_asst_")
        self._tmp_cfg = os.path.join(self._tmp_dir, "settings.json")
        self._password = "clave-segura-v1"
        self._cfg_data = {
            "seguridad": {
                "token_hash": generate_password_hash(self._password, method="scrypt"),
                "secret_key": "test-secret-key-v1-assistant",
            },
            "servidor": {"host": "127.0.0.1", "puerto": 5001},
            "asistente": {
                "activo": True,
                "modo": "api",
                "modelo_local": "qwen2.5-3b",
                "inactividad_min": 5,
                "proveedor_api": "gemini",
                "modelo_api": "gemini-4-hydrogen",
                "api_key": "SECRET-API-KEY-DO-NOT-LEAK",
            },
            "ui": {"theme": "dark"},
        }
        with open(self._tmp_cfg, "w", encoding="utf-8") as f:
            json.dump(self._cfg_data, f)

        self._orig_ruta_config = main.RUTA_CONFIG
        self._orig_ruta_ejemplo = main.RUTA_EJEMPLO
        self._orig_config = main.config
        self._orig_mtime = main._config_mtime
        self._orig_secret_key = main.app.secret_key
        self._orig_testing = main.app.config.get("TESTING", False)

        main.RUTA_CONFIG = self._tmp_cfg
        main.RUTA_EJEMPLO = self._tmp_cfg
        main.config = json.loads(json.dumps(self._cfg_data))
        main._config_mtime = os.path.getmtime(self._tmp_cfg)
        main.app.secret_key = self._cfg_data["seguridad"]["secret_key"]
        main.app.config["TESTING"] = True

        self.client = main.app.test_client()

    def tearDown(self):
        main.RUTA_CONFIG = self._orig_ruta_config
        main.RUTA_EJEMPLO = self._orig_ruta_ejemplo
        main.config = self._orig_config
        main._config_mtime = self._orig_mtime
        main.app.secret_key = self._orig_secret_key
        main.app.config["TESTING"] = self._orig_testing
        shutil.rmtree(self._tmp_dir, ignore_errors=True)

    def _auth_csrf(self) -> str:
        r_get = self.client.get("/login")
        m = re.search(r'name=["\']csrf_token["\'][^>]*value=["\']([^"\']+)["\']', r_get.get_data(as_text=True))
        csrf_login = m.group(1)
        self.client.post("/login", data={"password": self._password, "csrf_token": csrf_login})
        r_idx = self.client.get("/")
        m2 = re.search(r'<meta[^>]*name=["\']csrf-token["\'][^>]*content=["\']([^"\']+)["\']', r_idx.get_data(as_text=True))
        return m2.group(1)

    def test_requires_login_and_csrf_and_never_leaks_api_key(self):
        self.assertEqual(self.client.get("/api/asistente/estado").status_code, 401)
        self.assertEqual(self.client.post("/api/asistente/chat", json={"mensaje": "hola"}).status_code, 401)

        csrf = self._auth_csrf()

        # Sin CSRF -> 403 en todos los POST nuevos
        for ep, payload in (
            ("/api/asistente/chat", {"mensaje": "hola"}),
            ("/api/asistente/limpiar", None),
            ("/api/asistente/dormir", None),
            ("/api/sistema/programar-apagado", {"minutos": 10}),
            ("/api/sistema/cancelar-apagado", None),
        ):
            with self.subTest(endpoint=ep):
                r = self.client.post(ep, json=payload) if payload else self.client.post(ep)
                self.assertEqual(r.status_code, 403)

        # Estado público nunca expone api_key en texto plano
        r_state = self.client.get("/api/asistente/estado")
        self.assertEqual(r_state.status_code, 200)
        body_text = r_state.get_data(as_text=True)
        self.assertNotIn("SECRET-API-KEY-DO-NOT-LEAK", body_text)
        self.assertTrue(r_state.get_json()["asistente"]["has_api_key"])

    def test_chat_and_file_download_endpoint(self):
        csrf = self._auth_csrf()
        desktop = os.path.join(self._tmp_dir, "Desktop")
        os.makedirs(desktop, exist_ok=True)
        ppt = os.path.join(desktop, "Demo.pptx")
        with open(ppt, "wb") as f:
            f.write(b"PPTX-CONTENT-OK")

        shared = main.assistant_manager.file_store.register(
            {
                "ruta_absoluta": ppt,
                "nombre": "Demo.pptx",
                "carpeta": "Escritorio",
                "tamano_texto": "15 B",
                "extension": ".pptx",
            }
        )

        with patch.object(files, "obtener_carpetas_permitidas", return_value={"desktop": desktop}):
            r_bad = self.client.get("/api/asistente/archivo/token-inexistente")
            self.assertEqual(r_bad.status_code, 404)

            r_ok = self.client.get(shared["url"])
            self.assertEqual(r_ok.status_code, 200)
            self.assertEqual(r_ok.data, b"PPTX-CONTENT-OK")
            self.assertEqual(r_ok.headers.get("X-Content-Type-Options"), "nosniff")
            self.assertIn("attachment", r_ok.headers.get("Content-Disposition", ""))
            r_ok.close()

        with patch.object(
            main.assistant_manager,
            "chat",
            return_value={
                "status": "ok",
                "reply": "Listo",
                "attachments": [shared],
                "actions": [],
                "tools_used": ["buscar_y_enviar_archivo"],
                "engine": "api:gemini",
                "apagado_programado": {"activo": False},
            },
        ):
            r_chat = self.client.post(
                "/api/asistente/chat",
                json={"mensaje": "envíame Demo.pptx"},
                headers={"X-CSRF-Token": csrf},
            )
            self.assertEqual(r_chat.status_code, 200)
            self.assertEqual(r_chat.get_json()["reply"], "Listo")


class EditionDifferentiationTests(unittest.TestCase):
    def setUp(self):
        self._tmp_dir = tempfile.mkdtemp(prefix="javier_edition_test_")
        self._tmp_cfg = os.path.join(self._tmp_dir, "settings.json")
        self._password = "clave-edicion-test"
        self._cfg_data = {
            "seguridad": {
                "token_hash": generate_password_hash(self._password, method="scrypt"),
                "secret_key": "test-secret-key-edition-diff",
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
        self._orig_testing = main.app.config.get("TESTING", False)

        main.RUTA_CONFIG = self._tmp_cfg
        main.RUTA_EJEMPLO = self._tmp_cfg
        main.config = json.loads(json.dumps(self._cfg_data))
        main._config_mtime = os.path.getmtime(self._tmp_cfg)
        main.app.secret_key = self._cfg_data["seguridad"]["secret_key"]
        main.app.config["TESTING"] = True
        self.client = main.app.test_client()

    def tearDown(self):
        main.RUTA_CONFIG = self._orig_ruta_config
        main.RUTA_EJEMPLO = self._orig_ruta_ejemplo
        main.config = self._orig_config
        main._config_mtime = self._orig_mtime
        main.app.secret_key = self._orig_secret_key
        main.app.config["TESTING"] = self._orig_testing
        shutil.rmtree(self._tmp_dir, ignore_errors=True)

    def _auth_csrf(self) -> str:
        r_get = self.client.get("/login")
        m = re.search(r'name=["\']csrf_token["\'][^>]*value=["\']([^"\']+)["\']', r_get.get_data(as_text=True))
        csrf_login = m.group(1)
        self.client.post("/login", data={"password": self._password, "csrf_token": csrf_login})
        r_idx = self.client.get("/")
        m2 = re.search(r'<meta[^>]*name=["\']csrf-token["\'][^>]*content=["\']([^"\']+)["\']', r_idx.get_data(as_text=True))
        return m2.group(1)

    def test_runtime_paths_detects_env_and_edition_json(self):
        edition_file = os.path.join(self._tmp_dir, "edition.json")
        with open(edition_file, "w", encoding="utf-8") as f:
            json.dump({"variant": "standard", "has_assistant": False}, f)

        with (
            patch.dict(os.environ, {}, clear=False),
            patch.object(runtime_paths, "get_edition_file", return_value=edition_file),
            patch.object(runtime_paths, "get_exe_dir", return_value=self._tmp_dir),
        ):
            os.environ.pop("JAVIER_EDITION", None)
            self.assertEqual(runtime_paths.get_edition_variant(), "standard")
            self.assertFalse(runtime_paths.has_ai_assistant())

        with patch.dict(os.environ, {"JAVIER_EDITION": "standard"}):
            self.assertEqual(runtime_paths.get_edition_variant(), "standard")
            self.assertFalse(runtime_paths.has_ai_assistant())

        with patch.dict(os.environ, {"JAVIER_EDITION": "ai"}):
            self.assertEqual(runtime_paths.get_edition_variant(), "ai")
            self.assertTrue(runtime_paths.has_ai_assistant())

        # En modo congelado (exe) solo se lee get_edition_file() (_MEIPASS), nunca env var ni carpeta externa
        meipass_dir = os.path.join(self._tmp_dir, "meipass")
        exe_dir = os.path.join(self._tmp_dir, "exe_dir")
        os.makedirs(meipass_dir, exist_ok=True)
        os.makedirs(exe_dir, exist_ok=True)
        meipass_edition = os.path.join(meipass_dir, "edition.json")
        exe_edition = os.path.join(exe_dir, "edition.json")
        with open(meipass_edition, "w", encoding="utf-8") as f:
            json.dump({"variant": "standard"}, f)
        with open(exe_edition, "w", encoding="utf-8") as f:
            json.dump({"variant": "ai"}, f)

        with (
            patch.object(runtime_paths, "is_frozen", return_value=True),
            patch.object(runtime_paths, "get_edition_file", return_value=meipass_edition),
            patch.object(runtime_paths, "get_exe_dir", return_value=exe_dir),
            patch.dict(os.environ, {"JAVIER_EDITION": "ai"}),
        ):
            self.assertEqual(runtime_paths.get_edition_variant(), "standard")
            self.assertFalse(runtime_paths.has_ai_assistant())

        # Si falta edition.json en binario congelado, falla cerrado a "standard"
        with (
            patch.object(runtime_paths, "is_frozen", return_value=True),
            patch.object(runtime_paths, "get_edition_file", return_value=os.path.join(self._tmp_dir, "missing.json")),
            patch.object(runtime_paths, "get_exe_dir", return_value=exe_dir),
            patch.dict(os.environ, {"JAVIER_EDITION": "ai"}),
        ):
            self.assertEqual(runtime_paths.get_edition_variant(), "standard")

    def test_standard_edition_hides_ui_and_blocks_assistant_endpoints(self):
        with patch.dict(os.environ, {"JAVIER_EDITION": "standard"}):
            ping = self.client.get("/api/ping").get_json()
            self.assertEqual(ping["variant"], "standard")
            self.assertFalse(ping["has_assistant"])

            # Sin sesión sigue siendo 401
            self.assertEqual(self.client.get("/api/asistente/estado").status_code, 401)

            csrf = self._auth_csrf()

            # Panel web y escritorio omiten la tarjeta/burbuja del asistente IA
            idx_html = self.client.get("/").get_data(as_text=True)
            self.assertNotIn('data-card-id="assistant"', idx_html)
            self.assertNotIn('data-card-toggle="assistant"', idx_html)
            self.assertNotIn('id="assistant-fab"', idx_html)
            self.assertNotIn('id="assistant-widget"', idx_html)

            desk_html = self.client.get(f"/desktop?k={main.DESKTOP_UI_TOKEN}").get_data(as_text=True)
            self.assertNotIn('id="asst-card"', desk_html)
            self.assertIn("EDICIÓN ESTÁNDAR (SIN IA)", desk_html)

            # POST sin CSRF sigue devolviendo 403; con CSRF devuelve 404 en edición estándar
            self.assertEqual(self.client.post("/api/asistente/chat", json={"mensaje": "hola"}).status_code, 403)
            self.assertEqual(self.client.get("/api/asistente/estado").status_code, 404)
            self.assertEqual(
                self.client.post(
                    "/api/asistente/chat",
                    json={"mensaje": "hola"},
                    headers={"X-CSRF-Token": csrf},
                ).status_code,
                404,
            )

    def test_updater_selects_matching_edition_assets(self):
        payload = {
            "tag_name": "v1.1.0",
            "assets": [
                {
                    "name": "JAVIER-Setup.exe",
                    "browser_download_url": "https://github.com/El-Ronin/Javier-Proyect/releases/download/v1.1.0/JAVIER-Setup.exe",
                    "size": 1000,
                },
                {
                    "name": "JAVIER-Portable.exe",
                    "browser_download_url": "https://github.com/El-Ronin/Javier-Proyect/releases/download/v1.1.0/JAVIER-Portable.exe",
                    "size": 1000,
                },
                {
                    "name": "JAVIER-AI-Setup.exe",
                    "browser_download_url": "https://github.com/El-Ronin/Javier-Proyect/releases/download/v1.1.0/JAVIER-AI-Setup.exe",
                    "size": 2000,
                },
                {
                    "name": "JAVIER-AI-Portable.exe",
                    "browser_download_url": "https://github.com/El-Ronin/Javier-Proyect/releases/download/v1.1.0/JAVIER-AI-Portable.exe",
                    "size": 2000,
                },
                {
                    "name": "SHA256SUMS.txt",
                    "browser_download_url": "https://github.com/El-Ronin/Javier-Proyect/releases/download/v1.1.0/SHA256SUMS.txt",
                },
            ],
        }

        cases = [
            ("standard", "installed", "JAVIER-Setup.exe"),
            ("standard", "portable", "JAVIER-Portable.exe"),
            ("ai", "installed", "JAVIER-AI-Setup.exe"),
            ("ai", "portable", "JAVIER-AI-Portable.exe"),
        ]
        for variant, mode, expected_asset in cases:
            with self.subTest(variant=variant, mode=mode):
                with patch.object(
                    updater.urllib.request,
                    "urlopen",
                    return_value=_FakeHTTPResponse(payload),
                ):
                    res = updater.check_for_updates("1.0.0", mode=mode, variant=variant)
                self.assertTrue(res["update_available"])
                self.assertEqual(res["variant"], variant)
                self.assertEqual(res["asset_name"], expected_asset)

    def test_build_packages_specs_differentiate_standard_and_ai(self):
        std = build_packages.VARIANT_SPECS["standard"]
        ai = build_packages.VARIANT_SPECS["ai"]
        self.assertFalse(std["include_ai"])
        self.assertTrue(ai["include_ai"])
        self.assertEqual(std["installer_base"], "JAVIER-Setup")
        self.assertEqual(ai["installer_base"], "JAVIER-AI-Setup")
        self.assertNotEqual(std["app_guid"], ai["app_guid"])
        self.assertEqual(std["other_app_guid"], ai["app_guid"])
        self.assertEqual(ai["other_app_guid"], std["app_guid"])
        self.assertEqual(std["startup_name"], "JAVIER-App")
        self.assertEqual(ai["startup_name"], "JAVIER-App")
        self.assertIn("plugins.assistant", std["exclude_modules"])
        self.assertIn("plugins.assistant", ai["hidden_imports"])


class PreReleaseHardeningTests(unittest.TestCase):
    def setUp(self):
        self._tmp_dir = tempfile.mkdtemp(prefix="javier_harden_test_")
        self._tmp_cfg = os.path.join(self._tmp_dir, "settings.json")
        self._password = "clave-hardening-v1"
        self._cfg_data = {
            "seguridad": {
                "token_hash": generate_password_hash(self._password, method="scrypt"),
                "secret_key": "test-secret-key-hardening",
            },
            "servidor": {"host": "127.0.0.1", "puerto": 5001},
            "asistente": {
                "activo": True,
                "modo": "api",
                "proveedor_api": "gemini",
                "modelo_api": "gemini-4-hydrogen",
                "api_key": "AIzaHardeningTest",
                "max_archivo_mb": 100,
            },
            "ui": {"theme": "dark"},
        }
        with open(self._tmp_cfg, "w", encoding="utf-8") as f:
            json.dump(self._cfg_data, f)

        self._orig_ruta_config = main.RUTA_CONFIG
        self._orig_ruta_ejemplo = main.RUTA_EJEMPLO
        self._orig_config = main.config
        self._orig_mtime = main._config_mtime
        self._orig_secret_key = main.app.secret_key
        self._orig_testing = main.app.config.get("TESTING", False)

        main.RUTA_CONFIG = self._tmp_cfg
        main.RUTA_EJEMPLO = self._tmp_cfg
        main.config = json.loads(json.dumps(self._cfg_data))
        main._config_mtime = os.path.getmtime(self._tmp_cfg)
        main.app.secret_key = self._cfg_data["seguridad"]["secret_key"]
        main.app.config["TESTING"] = True
        self.client = main.app.test_client()

    def tearDown(self):
        main.RUTA_CONFIG = self._orig_ruta_config
        main.RUTA_EJEMPLO = self._orig_ruta_ejemplo
        main.config = self._orig_config
        main._config_mtime = self._orig_mtime
        main.app.secret_key = self._orig_secret_key
        main.app.config["TESTING"] = self._orig_testing
        shutil.rmtree(self._tmp_dir, ignore_errors=True)

    def _auth_csrf(self) -> str:
        r_get = self.client.get("/login")
        m = re.search(r'name=["\']csrf_token["\'][^>]*value=["\']([^"\']+)["\']', r_get.get_data(as_text=True))
        csrf_login = m.group(1)
        self.client.post("/login", data={"password": self._password, "csrf_token": csrf_login})
        r_idx = self.client.get("/")
        m2 = re.search(r'<meta[^>]*name=["\']csrf-token["\'][^>]*content=["\']([^"\']+)["\']', r_idx.get_data(as_text=True))
        return m2.group(1)

    def test_destructive_tools_require_explicit_ui_confirmation(self):
        csrf = self._auth_csrf()

        # Simula que cerrar_aplicacion y accion_sistema(suspender) devuelven confirm_action
        with (
            patch.object(
                assistant,
                "buscar_procesos_por_nombre",
                return_value=[{"nombre": "chrome.exe", "instancias": 3, "ram_mb": 420.0, "puntaje": 100.0}],
            ),
            patch.object(assistant, "terminar_proceso_por_nombre", return_value=(True, "Chrome cerrado.")) as mock_kill,
            patch.object(assistant, "suspender_equipo", return_value=(True, "Suspendido")) as mock_susp,
        ):
            res_tool, _, actions_close = assistant._execute_tool(
                "cerrar_aplicacion",
                {"nombre": "chrome"},
                main.assistant_manager.file_store,
                pending_actions=main.assistant_manager.pending_actions,
                session_id="sid_confirm_test",
            )
            mock_kill.assert_not_called()
            self.assertTrue(res_tool["requiere_confirmacion"])
            self.assertEqual(actions_close[0]["type"], "confirm_action")

            res_susp, _, actions_susp = assistant._execute_tool(
                "accion_sistema",
                {"accion": "suspender"},
                main.assistant_manager.file_store,
                pending_actions=main.assistant_manager.pending_actions,
                session_id="sid_confirm_test",
            )
            mock_susp.assert_not_called()
            self.assertTrue(res_susp["requiere_confirmacion"])
            self.assertEqual(actions_susp[0]["type"], "confirm_action")

            # Verificar endpoint /api/asistente/confirmar con sesión real + CSRF
            with self.client.session_transaction() as sess:
                sess["chat_sid"] = "sid_flask_confirm"

            # Sin CSRF -> 403
            r_no_csrf = self.client.post(
                "/api/asistente/confirmar",
                json={"token": "x", "decision": "confirm"},
            )
            self.assertEqual(r_no_csrf.status_code, 403)

            # Cancelar no ejecuta kill
            act_cancel = main.assistant_manager.pending_actions.register(
                "sid_flask_confirm", "close_app", {"nombre": "chrome.exe"}, "¿Cerrar?"
            )
            r_cancel = self.client.post(
                "/api/asistente/confirmar",
                json={"token": act_cancel["token"], "decision": "cancel"},
                headers={"X-CSRF-Token": csrf},
            )
            self.assertEqual(r_cancel.status_code, 200)
            self.assertTrue(r_cancel.get_json()["cancelled"])
            mock_kill.assert_not_called()

            # Confirmar ejecuta una vez y el token queda invalidado (un solo uso)
            act_ok = main.assistant_manager.pending_actions.register(
                "sid_flask_confirm", "close_app", {"nombre": "chrome.exe"}, "¿Cerrar?"
            )
            r_ok = self.client.post(
                "/api/asistente/confirmar",
                json={"token": act_ok["token"], "decision": "confirm"},
                headers={"X-CSRF-Token": csrf},
            )
            self.assertEqual(r_ok.status_code, 200)
            self.assertTrue(r_ok.get_json()["executed"])
            mock_kill.assert_called_once_with("chrome.exe")

            r_reuse = self.client.post(
                "/api/asistente/confirmar",
                json={"token": act_ok["token"], "decision": "confirm"},
                headers={"X-CSRF-Token": csrf},
            )
            self.assertEqual(r_reuse.status_code, 400)

    def test_oversized_file_rejected_and_store_prunes_expired(self):
        desktop = os.path.join(self._tmp_dir, "Desktop")
        os.makedirs(desktop, exist_ok=True)
        big_video = os.path.join(desktop, "pelicula_grande.mp4")
        with open(big_video, "wb") as f:
            f.write(b"0" * 2048)

        roots = {"desktop": desktop}
        self.assertFalse(files.es_ruta_permitida(big_video, allowed_roots=roots, max_bytes=1024))

        found = files.buscar_archivos(
            consulta="pelicula_grande",
            carpeta="escritorio",
            allowed_roots=roots,
            max_bytes=1024,
        )
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0]["demasiado_grande"])

        store = files.FileShareStore(ttl_seconds=10)
        with patch.object(files, "obtener_carpetas_permitidas", return_value=roots):
            tool_res, atts, _ = assistant._execute_tool(
                "buscar_y_enviar_archivo",
                {"consulta": "pelicula_grande", "carpeta": "escritorio"},
                store,
                max_file_bytes=1024,
            )
        self.assertEqual(atts, [])
        self.assertEqual(tool_res["encontrados"], 0)
        self.assertEqual(len(tool_res["omitidos_por_tamano"]), 1)

        # Limpieza periódica de tokens expirados
        shared = store.register(
            {
                "ruta_absoluta": big_video,
                "nombre": "pelicula_grande.mp4",
                "carpeta": "Escritorio",
                "tamano_texto": "2.0 KB",
                "extension": ".mp4",
            }
        )
        store._entries[shared["token"]]["expires_at"] = time.monotonic() - 5
        self.assertEqual(store.prune(), 1)
        self.assertEqual(len(store._entries), 0)

    def test_unexpanded_env_vars_rejected_in_registry_reader(self):
        if os.name != "nt":
            self.skipTest("Solo aplica a Windows")
        with patch("winreg.OpenKey") as mock_open, patch("winreg.QueryValueEx", return_value=(r"%UnsetCustomEnv%\Desktop", 1)):
            mock_open.return_value.__enter__.return_value = MagicMock()
            self.assertIsNone(files._read_windows_shell_folder("Desktop"))

    def test_expanded_api_providers_and_professional_examples(self):
        expected = ("gemini", "groq", "openrouter", "cerebras", "mistral", "github", "openai", "deepseek")
        for pid in expected:
            self.assertIn(pid, assistant.API_PROVIDERS)
            prov = assistant.API_PROVIDERS[pid]
            self.assertTrue(prov["models"])
            if pid != "gemini":
                self.assertTrue(str(prov.get("endpoint", "")).startswith("https://"))
            san = assistant.sanitizar_config_asistente({"modo": "api", "proveedor_api": pid})
            self.assertEqual(san["proveedor_api"], pid)
            self.assertEqual(san["modelo_api"], prov["default_model"])

        self.assertNotIn("ppt Juan", assistant.SYSTEM_PROMPT)
        self.assertNotIn("ppt Juan", json.dumps(assistant.TOOL_SCHEMAS))
        for rel in ("templates/index.html", "README.md"):
            with open(os.path.join(ROOT, rel), "r", encoding="utf-8") as f:
                self.assertNotIn("ppt Juan", f.read())

    def test_floating_assistant_widget_and_unified_desktop_ui(self):
        with patch.dict(os.environ, {"JAVIER_EDITION": "ai"}):
            self._auth_csrf()
            idx_html = self.client.get("/").get_data(as_text=True)
            self.assertNotIn('data-card-id="assistant"', idx_html)
            self.assertIn('id="assistant-fab"', idx_html)
            self.assertIn('id="assistant-widget"', idx_html)
            self.assertIn('id="btn-chat-sleep"', idx_html)
            self.assertIn('id="btn-topbar-free-ram"', idx_html)
            self.assertIn("envíame el documento del escritorio", idx_html)

            desk_html = self.client.get(f"/desktop?k={main.DESKTOP_UI_TOKEN}").get_data(as_text=True)
            self.assertIn('id="sw-global"', desk_html)
            self.assertIn('id="btn-open-config"', desk_html)
            self.assertIn('id="portal-qr-wrap"', desk_html)
            self.assertNotIn('id="sw-portal"', desk_html)
            self.assertNotIn('id="sw-tunnel"', desk_html)
            self.assertNotIn('id="global-url"', desk_html)

    def test_desktop_open_config_dir_uses_dynamic_path(self):
        import desktop_app

        fake_cfg = os.path.join(self._tmp_dir, "custom_appdata", "config", "settings.json")
        expected_dir = os.path.dirname(os.path.abspath(fake_cfg))
        api = desktop_app.DesktopJSAPI(MagicMock())
        with (
            patch.object(desktop_app, "get_config_file", return_value=fake_cfg),
            patch.object(desktop_app.os, "startfile", create=True) as mock_startfile,
        ):
            res = api.open_config_dir()

        self.assertTrue(res["ok"])
        self.assertEqual(res["path"], expected_dir)
        self.assertTrue(os.path.isdir(expected_dir))
        mock_startfile.assert_called_once_with(expected_dir)

    def test_progressive_model_reveal_and_live_model_fetch(self):
        import io

        with patch.dict(os.environ, {"JAVIER_EDITION": "ai"}):
            desk_html = self.client.get(f"/desktop?k={main.DESKTOP_UI_TOKEN}").get_data(as_text=True)
            pos_key = desk_html.find('id="asst-api-key"')
            pos_model_group = desk_html.find('id="asst-api-model-group"')
            self.assertGreater(pos_key, 0)
            self.assertGreater(pos_model_group, pos_key)
            self.assertIn('class="asst-field-group asst-model-reveal is-hidden"', desk_html)
            self.assertIn('id="btn-asst-refresh-models"', desk_html)

        mgr = assistant.AssistantManager()

        class FakeResp:
            def __init__(self, obj):
                self._raw = json.dumps(obj).encode("utf-8")

            def read(self):
                return self._raw

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

        mock_payload = {
            "data": [
                {"id": "gpt-5-mini"},
                {"id": "whisper-1"},
                {"id": "text-embedding-3-small"},
            ]
        }
        with patch.object(assistant.urllib.request, "urlopen", return_value=FakeResp(mock_payload)):
            live_res = mgr.fetch_provider_models("openai", "sk-test-12345")
        self.assertTrue(live_res["ok"])
        self.assertTrue(live_res["live"])
        ids = [m["id"] for m in live_res["models"]]
        self.assertIn("gpt-5-mini", ids)
        self.assertNotIn("whisper-1", ids)
        self.assertNotIn("text-embedding-3-small", ids)

        with patch.object(assistant.urllib.request, "urlopen", side_effect=OSError("offline")):
            fb_res = mgr.fetch_provider_models("openai", "sk-test-12345")
        self.assertFalse(fb_res["ok"])
        self.assertFalse(fb_res["live"])
        self.assertTrue(len(fb_res["models"]) >= 3)

        san_live = assistant.sanitizar_config_asistente(
            {"modo": "api", "proveedor_api": "openai", "modelo_api": "gpt-5-mini"}
        )
        self.assertEqual(san_live["modelo_api"], "gpt-5-mini")

        san_cross = assistant.sanitizar_config_asistente(
            {"modo": "api", "proveedor_api": "groq", "modelo_api": "gemini-4-hydrogen"}
        )
        self.assertEqual(san_cross["modelo_api"], assistant.API_PROVIDERS["groq"]["default_model"])

    def test_visual_settings_modal_and_secret_safe_persistence(self):
        with patch.dict(os.environ, {"JAVIER_EDITION": "ai"}):
            desk_ai = self.client.get(f"/desktop?k={main.DESKTOP_UI_TOKEN}").get_data(as_text=True)
            for marker in (
                'id="btn-open-settings-modal"',
                'id="settings-modal"',
                'id="cfg-host"',
                'id="cfg-port"',
                'id="cfg-domain"',
                'id="cfg-tunnel-token"',
                'id="cfg-new-pass"',
                'id="cfg-max-mb"',
            ):
                self.assertIn(marker, desk_ai)

        with patch.dict(os.environ, {"JAVIER_EDITION": "standard"}):
            desk_std = self.client.get(f"/desktop?k={main.DESKTOP_UI_TOKEN}").get_data(as_text=True)
            self.assertIn('id="settings-modal"', desk_std)
            self.assertNotIn('id="cfg-max-mb"', desk_std)

        with patch.dict(os.environ, {"JAVIER_EDITION": "ai"}):
            # Rechaza puerto o contraseña inválidos
            bad_port = main.actualizar_ajustes_visuales({"puerto": 80})
            self.assertFalse(bad_port["ok"])
            bad_pwd = main.actualizar_ajustes_visuales({"new_password": "123"})
            self.assertFalse(bad_pwd["ok"])

            # Guarda ajustes válidos y enmascara el token
            old_secret = main.app.secret_key
            res = main.actualizar_ajustes_visuales(
                {
                    "host": "127.0.0.1",
                    "puerto": 5055,
                    "dominio_fijo": "https://pc.ejemplo.com/",
                    "tunnel_token": "cf-secret-token-9999",
                    "max_archivo_mb": 250,
                    "new_password": "nueva-clave-segura",
                }
            )
            self.assertTrue(res["ok"])
            self.assertTrue(res["restart_required"])
            self.assertTrue(res["tunnel_changed"])
            self.assertTrue(res["password_changed"])
            self.assertNotEqual(main.app.secret_key, old_secret)

            vis = main.obtener_ajustes_visuales()
            self.assertEqual(vis["host"], "127.0.0.1")
            self.assertEqual(vis["puerto"], 5055)
            self.assertEqual(vis["dominio_fijo"], "pc.ejemplo.com")
            self.assertTrue(vis["has_tunnel_token"])
            self.assertEqual(vis["tunnel_token_masked"], "cf-s••••9999")
            self.assertNotIn("cf-secret-token-9999", json.dumps(vis))
            self.assertNotIn("token_hash", vis)
            self.assertEqual(vis["max_archivo_mb"], 250)

            # Preserva token si viene vacío y limpia si clear_tunnel_token=True
            res2 = main.actualizar_ajustes_visuales({"puerto": 5055, "tunnel_token": ""})
            self.assertTrue(res2["ok"])
            self.assertTrue(res2["settings"]["has_tunnel_token"])

            res3 = main.actualizar_ajustes_visuales({"clear_tunnel_token": True})
            self.assertTrue(res3["ok"])
            self.assertFalse(res3["settings"]["has_tunnel_token"])

    def test_web_settings_and_remote_assistant_endpoints(self):
        with patch.dict(os.environ, {"JAVIER_EDITION": "ai"}):
            self.assertEqual(self.client.get("/api/ajustes").status_code, 401)
            self.assertEqual(self.client.post("/api/asistente/config", json={"modo": "api"}).status_code, 401)
            self.assertEqual(self.client.post("/api/asistente/modelos/descargar").status_code, 401)

            csrf = self._auth_csrf()

            # UI web rediseñada e ingreso a ajustes desde la página
            idx_html = self.client.get("/").get_data(as_text=True)
            for marker in (
                'id="btn-settings"',
                'id="web-settings-modal"',
                'id="settings-panel-assistant"',
                'id="btn-chat-settings"',
                'id="btn-chat-expand"',
                'id="chat-setup-banner"',
            ):
                self.assertIn(marker, idx_html)

            # Sin CSRF -> 403 en nuevos POST
            for ep in (
                "/api/asistente/config",
                "/api/asistente/modelos/descargar",
                "/api/asistente/modelos/cancelar",
                "/api/asistente/modelos/eliminar",
                "/api/asistente/api/probar",
                "/api/asistente/api/modelos",
                "/api/ajustes",
            ):
                r_no_csrf = self.client.post(ep, json={})
                self.assertEqual(r_no_csrf.status_code, 403)

            # Guardar clave separada para Groq sin borrar clave de Gemini
            r_groq = self.client.post(
                "/api/asistente/config",
                json={"proveedor_api": "groq", "api_key": "gsk_SecretGroq123"},
                headers={"X-CSRF-Token": csrf},
            )
            self.assertEqual(r_groq.status_code, 200)
            self.assertNotIn("gsk_SecretGroq123", r_groq.get_data(as_text=True))

            # Cambiar a Gemini preserva su clave original y no arrastra la de Groq
            r_gem = self.client.post(
                "/api/asistente/config",
                json={"proveedor_api": "gemini"},
                headers={"X-CSRF-Token": csrf},
            )
            self.assertEqual(r_gem.status_code, 200)
            asst_pub = r_gem.get_json()["asistente"]
            prov_map = {p["id"]: p for p in asst_pub["providers"]}
            self.assertTrue(prov_map["gemini"]["has_key"])
            self.assertTrue(prov_map["groq"]["has_key"])
            self.assertNotIn("AIzaHardeningTest", json.dumps(asst_pub))
            self.assertNotIn("gsk_SecretGroq123", json.dumps(asst_pub))

            # Probar y listar modelos vía API web
            with patch.object(
                main.assistant_manager,
                "test_api_connection",
                return_value={"ok": True, "message": "Conexión verificada"},
            ):
                r_test = self.client.post(
                    "/api/asistente/api/probar",
                    json={"proveedor_api": "gemini", "modelo_api": "gemini-3.8-flash"},
                    headers={"X-CSRF-Token": csrf},
                )
                self.assertEqual(r_test.status_code, 200)
                self.assertTrue(r_test.get_json()["ok"])

            with patch.object(
                main.assistant_manager,
                "fetch_provider_models",
                return_value={"ok": True, "live": True, "models": [{"id": "gemini-3.8-flash", "name": "Gemini 3.8 Flash"}], "default_model": "gemini-3.8-flash", "message": "OK"},
            ):
                r_mods = self.client.post(
                    "/api/asistente/api/modelos",
                    json={"proveedor_api": "gemini"},
                    headers={"X-CSRF-Token": csrf},
                )
                self.assertEqual(r_mods.status_code, 200)
                self.assertTrue(r_mods.get_json()["live"])

            # Descarga, cancelación y eliminación remota de modelo local
            with (
                patch.object(main.assistant_manager.local_llm, "start_prepare_async", return_value={"ok": True, "message": "Iniciada"}) as mock_dl,
                patch.object(main.assistant_manager.local_llm, "cancel_download", return_value={"ok": True, "message": "Cancelada"}) as mock_can,
                patch.object(main.assistant_manager.local_llm, "delete_model", return_value=(True, "Eliminado")) as mock_del,
            ):
                self.assertEqual(
                    self.client.post(
                        "/api/asistente/modelos/descargar",
                        json={"modelo_local": "llama-3.2-1b"},
                        headers={"X-CSRF-Token": csrf},
                    ).status_code,
                    200,
                )
                mock_dl.assert_called_once_with("llama-3.2-1b")
                self.assertEqual(
                    self.client.post("/api/asistente/modelos/cancelar", headers={"X-CSRF-Token": csrf}).status_code,
                    200,
                )
                mock_can.assert_called_once()
                self.assertEqual(
                    self.client.post(
                        "/api/asistente/modelos/eliminar",
                        json={"modelo_local": "llama-3.2-1b"},
                        headers={"X-CSRF-Token": csrf},
                    ).status_code,
                    200,
                )
                mock_del.assert_called_once_with("llama-3.2-1b")

            # Ajustes generales y validación de contraseña actual
            r_aj = self.client.get("/api/ajustes")
            self.assertEqual(r_aj.status_code, 200)
            self.assertNotIn("token_hash", r_aj.get_data(as_text=True))

            r_bad_pwd = self.client.post(
                "/api/ajustes",
                json={"current_password": "incorrecta", "new_password": "nueva-clave-123"},
                headers={"X-CSRF-Token": csrf},
            )
            self.assertEqual(r_bad_pwd.status_code, 400)

            r_ok_pwd = self.client.post(
                "/api/ajustes",
                json={"current_password": self._password, "new_password": "nueva-clave-123"},
                headers={"X-CSRF-Token": csrf},
            )
            self.assertEqual(r_ok_pwd.status_code, 200)
            self.assertTrue(r_ok_pwd.get_json()["relogin_required"])

        # Edición estándar mantiene oculto el panel de IA y devuelve 404 en rutas IA
        with patch.dict(os.environ, {"JAVIER_EDITION": "standard"}):
            self._password = "nueva-clave-123"
            csrf_std = self._auth_csrf()
            std_html = self.client.get("/").get_data(as_text=True)
            self.assertIn('id="btn-settings"', std_html)
            self.assertIn('id="web-settings-modal"', std_html)
            self.assertNotIn('id="settings-panel-assistant"', std_html)
            self.assertEqual(
                self.client.post(
                    "/api/asistente/config",
                    json={"activo": True},
                    headers={"X-CSRF-Token": csrf_std},
                ).status_code,
                404,
            )

    def test_persistent_api_memory_and_clean_redesigned_ui(self):
        with patch.dict(os.environ, {"JAVIER_EDITION": "ai"}):
            csrf = self._auth_csrf()

            # Guardar modelo y clave para Gemini, luego para Groq, luego para OpenRouter
            r1 = self.client.post(
                "/api/asistente/config",
                json={
                    "modo": "api",
                    "proveedor_api": "gemini",
                    "modelo_api": "gemini-3.5-flash-lite",
                    "api_key": "AIzaMemoryTest",
                },
                headers={"X-CSRF-Token": csrf},
            )
            self.assertEqual(r1.status_code, 200)

            r2 = self.client.post(
                "/api/asistente/config",
                json={
                    "modo": "api",
                    "proveedor_api": "groq",
                    "modelo_api": "llama-3.1-8b-instant",
                    "api_key": "gsk_MemoryGroq",
                },
                headers={"X-CSRF-Token": csrf},
            )
            self.assertEqual(r2.status_code, 200)

            r3 = self.client.post(
                "/api/asistente/config",
                json={
                    "modo": "api",
                    "proveedor_api": "openrouter",
                    "modelo_api": "qwen/qwen3-4b:free",
                    "api_key": "sk-or-MemoryOR",
                },
                headers={"X-CSRF-Token": csrf},
            )
            self.assertEqual(r3.status_code, 200)

            # Cambiar de vuelta a Gemini sin enviar key ni modelo restaura ambos automáticamente
            r_back_gem = self.client.post(
                "/api/asistente/config",
                json={"proveedor_api": "gemini"},
                headers={"X-CSRF-Token": csrf},
            )
            self.assertEqual(r_back_gem.status_code, 200)
            asst_gem = r_back_gem.get_json()["asistente"]
            self.assertEqual(asst_gem["proveedor_api"], "gemini")
            self.assertEqual(asst_gem["modelo_api"], "gemini-3.5-flash-lite")
            self.assertTrue(asst_gem["has_api_key"])
            self.assertEqual(set(asst_gem["saved_providers"]), {"gemini", "groq", "openrouter"})
            prov_map = {p["id"]: p for p in asst_gem["providers"]}
            self.assertEqual(prov_map["gemini"]["saved_model"], "gemini-3.5-flash-lite")
            self.assertEqual(prov_map["groq"]["saved_model"], "llama-3.1-8b-instant")
            self.assertEqual(prov_map["openrouter"]["saved_model"], "qwen/qwen3-4b:free")
            self.assertNotIn("AIzaMemoryTest", json.dumps(asst_gem))
            self.assertNotIn("gsk_MemoryGroq", json.dumps(asst_gem))
            self.assertNotIn("sk-or-MemoryOR", json.dumps(asst_gem))

            # Verificar HTML de escritorio: sin #btn-open-data, único botón Ajustes, settings path dentro del modal
            desk_html = self.client.get(f"/desktop?k={main.DESKTOP_UI_TOKEN}").get_data(as_text=True)
            self.assertNotIn('id="btn-open-data"', desk_html)
            self.assertIn('id="btn-open-settings-modal"', desk_html)
            self.assertIn('id="cfg-settings-path"', desk_html)
            self.assertIn('id="asst-saved-apis-bar"', desk_html)
            pos_modal = desk_html.find('id="settings-modal"')
            pos_open_cfg = desk_html.find('id="btn-open-config"')
            self.assertGreater(pos_open_cfg, pos_modal)

            # Ningún <button> en desktop.html ni index.html tiene texto entre paréntesis
            idx_html = self.client.get("/").get_data(as_text=True)
            self.assertIn('id="web-saved-apis-bar"', idx_html)
            self.assertIn('id="chat-engine-menu"', idx_html)
            for label_html in (desk_html, idx_html):
                for btn_inner in re.findall(r"<button\b[^>]*>(.*?)</button>", label_html, re.S):
                    plain = re.sub(r"<[^>]+>", " ", btn_inner).strip()
                    self.assertNotRegex(plain, r"\([^)]+\)", msg=f"Botón con paréntesis: {plain}")

            # En /api/ajustes (web remota) NO se filtra ruta local del disco; en desktop JSAPI sí
            aj_web = self.client.get("/api/ajustes").get_json()["ajustes"]
            self.assertNotIn("config_path", aj_web)
            import desktop_app
            api = desktop_app.DesktopJSAPI(MagicMock())
            self.assertIn("config_path", api.get_visual_settings())

        with patch.dict(os.environ, {"JAVIER_EDITION": "standard"}):
            std_html = self.client.get("/").get_data(as_text=True)
            self.assertNotIn('id="web-saved-apis-bar"', std_html)
            self.assertNotIn('id="chat-engine-menu"', std_html)


class LocalModelsManagerAndHardwareTests(unittest.TestCase):
    @staticmethod
    def _build_synthetic_gguf_v3(path: str, arch: str = "qwen2", name: str = "TestModel", ctx: int = 32768, blocks: int = 36) -> None:
        import struct

        def _pack_str(s: str) -> bytes:
            b = s.encode("utf-8")
            return struct.pack("<Q", len(b)) + b

        entries: list[tuple[str, int, bytes]] = [
            ("general.architecture", 8, _pack_str(arch)),
            ("general.name", 8, _pack_str(name)),
            ("general.file_type", 4, struct.pack("<I", 15)),  # Q4_K_M
            (f"{arch}.context_length", 4, struct.pack("<I", ctx)),
            (f"{arch}.block_count", 4, struct.pack("<I", blocks)),
            (f"{arch}.embedding_length", 4, struct.pack("<I", 2048)),
            (f"{arch}.attention.head_count", 4, struct.pack("<I", 16)),
            (f"{arch}.attention.head_count_kv", 4, struct.pack("<I", 2)),
            (f"{arch}.attention.key_length", 4, struct.pack("<I", 128)),
        ]
        with open(path, "wb") as f:
            f.write(struct.pack("<4sIQQ", b"GGUF", 3, 0, len(entries)))
            for k, t, val in entries:
                f.write(_pack_str(k))
                f.write(struct.pack("<I", t))
                f.write(val)
            f.write(b"\x00" * (2 * 1024 * 1024))

    def test_gguf_inspector_valid_and_invalid(self):
        from plugins import local_hardware

        tmp_dir = tempfile.mkdtemp(prefix="javier_gguf_test_")
        self.addCleanup(lambda: shutil.rmtree(tmp_dir, ignore_errors=True))

        good_path = os.path.join(tmp_dir, "mi_modelo.gguf")
        self._build_synthetic_gguf_v3(good_path, arch="qwen2", name="MiQwenTest", ctx=16384, blocks=28)
        info = local_hardware.inspect_gguf_file(good_path)
        self.assertTrue(info["valid"])
        self.assertEqual(info["version"], 3)
        self.assertEqual(info["architecture"], "qwen2")
        self.assertEqual(info["model_name"], "MiQwenTest")
        self.assertEqual(info["quantization"], "Q4_K_M")
        self.assertEqual(info["context_length_max"], 16384)
        self.assertEqual(info["block_count"], 28)
        self.assertEqual(info["head_count_kv"], 2)

        bad_path = os.path.join(tmp_dir, "invalido.gguf")
        with open(bad_path, "wb") as f:
            f.write(b"NOT_GGUF_DATA_1234567890")
        bad_info = local_hardware.inspect_gguf_file(bad_path)
        self.assertFalse(bad_info["valid"])

    def test_compatibility_evaluator_all_four_tiers(self):
        from plugins import local_hardware

        model_3b = {
            "file_size_gb": 1.93,
            "context_length_max": 32768,
            "block_count": 36,
            "head_count_kv": 2,
            "head_dim": 128,
        }
        hw_strong_gpu = {
            "cpu_physical_cores": 6,
            "cpu_logical_cores": 12,
            "ram_available_gb": 14.0,
            "usable_ram_for_ai_gb": 12.5,
            "has_dedicated_gpu": True,
            "vram_total_mb": 8192,
            "safe_vram_assignable_mb": 6144,
            "vulkan_available": True,
        }
        ev_sobrado = local_hardware.evaluate_model_compatibility(
            hw_strong_gpu, model_3b, {"ctx_size": 4096, "use_gpu": True}
        )
        self.assertEqual(ev_sobrado["tier"], "sobrado")
        self.assertGreaterEqual(ev_sobrado["recommended_max_ctx"], 16384)
        self.assertEqual(ev_sobrado["max_assignable_vram_mb"], 6144)

        hw_justo_cpu = {
            "cpu_physical_cores": 4,
            "cpu_logical_cores": 8,
            "ram_available_gb": 5.5,
            "usable_ram_for_ai_gb": 4.0,
            "has_dedicated_gpu": False,
            "vram_total_mb": 0,
            "safe_vram_assignable_mb": 0,
            "vulkan_available": False,
        }
        ev_justo = local_hardware.evaluate_model_compatibility(
            hw_justo_cpu, model_3b, {"ctx_size": 4096, "use_gpu": False}
        )
        self.assertEqual(ev_justo["tier"], "justo")

        ev_problemas = local_hardware.evaluate_model_compatibility(
            hw_justo_cpu, model_3b, {"ctx_size": 32768, "use_gpu": True}
        )
        self.assertEqual(ev_problemas["tier"], "problemas")
        self.assertTrue(len(ev_problemas["risks"]) >= 1)

        hw_low_ram = {
            "cpu_physical_cores": 2,
            "cpu_logical_cores": 4,
            "ram_available_gb": 2.2,
            "usable_ram_for_ai_gb": 0.7,
            "has_dedicated_gpu": False,
            "vram_total_mb": 0,
            "safe_vram_assignable_mb": 0,
            "vulkan_available": False,
        }
        ev_def = local_hardware.evaluate_model_compatibility(
            hw_low_ram, model_3b, {"ctx_size": 4096, "use_gpu": False}
        )
        self.assertEqual(ev_def["tier"], "deficiente")
        self.assertEqual(ev_def["severity"], "danger")

    def test_offline_bundle_extraction_and_resumable_range_download(self):
        tmp_dir = tempfile.mkdtemp(prefix="javier_bundle_test_")
        self.addCleanup(lambda: shutil.rmtree(tmp_dir, ignore_errors=True))

        bundles_dir = os.path.join(tmp_dir, "bundles")
        bin_dir = os.path.join(tmp_dir, "bin")
        models_dir = os.path.join(tmp_dir, "models")
        os.makedirs(bundles_dir, exist_ok=True)
        os.makedirs(bin_dir, exist_ok=True)
        os.makedirs(models_dir, exist_ok=True)

        # Paquete offline de motor y modelo
        rt_zip = os.path.join(bundles_dir, "llama-b9000-bin-win-cpu-x64.zip")
        with zipfile.ZipFile(rt_zip, "w") as zf:
            zf.writestr("llama-server.exe", b"MZ" + b"\x00" * (2 * 1024 * 1024))

        mdl_zip = os.path.join(bundles_dir, "qwen2.5-3b-instruct-q4_k_m.gguf.zip")
        gguf_src = os.path.join(tmp_dir, "src.gguf")
        self._build_synthetic_gguf_v3(gguf_src)
        with zipfile.ZipFile(mdl_zip, "w") as zf:
            zf.write(gguf_src, arcname="qwen2.5-3b-instruct-q4_k_m.gguf")

        mgr = ai_local.LocalLLMManager()
        with (
            patch.object(ai_local, "get_ai_bundles_dir", return_value=bundles_dir),
            patch.object(ai_local, "get_bundled_ai_assets_dir", return_value=bundles_dir),
            patch.object(ai_local, "get_ai_bin_dir", return_value=bin_dir),
            patch.object(ai_local, "get_ai_models_dir", return_value=models_dir),
            patch.object(ai_local, "get_llama_server_path", return_value=os.path.join(bin_dir, "llama-server.exe")),
            patch.object(ai_local.urllib.request, "urlopen", side_effect=AssertionError("No debe usar red con bundles")),
        ):
            res = mgr.start_prepare_async("qwen2.5-3b")
            self.assertTrue(res["ok"])
            mgr._download_thread.join(timeout=5.0)

        self.assertTrue(os.path.isfile(os.path.join(bin_dir, "llama-server.exe")))
        self.assertTrue(os.path.isfile(os.path.join(models_dir, "qwen2.5-3b-instruct-q4_k_m.gguf")))

        # Descarga reanudable HTTP Range 206
        dest_range = os.path.join(tmp_dir, "range_test.gguf")
        with open(dest_range + ".part", "wb") as f:
            f.write(b"GGUF")

        captured_headers = []

        def fake_urlopen_range(req, timeout=60):
            captured_headers.append(dict(req.header_items()))
            return _FakeHTTPResponse(
                b"REST_OF_MODEL",
                status=206,
                headers={"Content-Length": "13", "Content-Range": "bytes 4-16/17"},
            )

        with patch.object(ai_local.urllib.request, "urlopen", side_effect=fake_urlopen_range):
            mgr._download_file_with_cancel(
                "https://huggingface.co/test/resolve/main/m.gguf",
                dest_range,
                "Test Range",
                min_bytes=10,
                allow_resume=True,
            )
        self.assertTrue(any(k.lower() == "range" and v == "bytes=4-" for k, v in captured_headers[0].items()))
        with open(dest_range, "rb") as f:
            self.assertEqual(f.read(), b"GGUFREST_OF_MODEL")

    def test_custom_models_import_url_validation_and_runtime_flags(self):
        tmp_dir = tempfile.mkdtemp(prefix="javier_custom_mdl_")
        self.addCleanup(lambda: shutil.rmtree(tmp_dir, ignore_errors=True))
        models_dir = os.path.join(tmp_dir, "models")
        bin_dir = os.path.join(tmp_dir, "bin")
        os.makedirs(models_dir, exist_ok=True)
        os.makedirs(bin_dir, exist_ok=True)

        fake_bin = os.path.join(bin_dir, "llama-server.exe")
        with open(fake_bin, "wb") as f:
            f.write(b"MZ" + b"\x00" * (2 * 1024 * 1024))

        src_gguf = os.path.join(tmp_dir, "Mi_Modelo_Propio.gguf")
        self._build_synthetic_gguf_v3(src_gguf, arch="llama", name="CustomLlama", ctx=8192, blocks=24)

        mgr = ai_local.LocalLLMManager()
        with (
            patch.object(ai_local, "get_ai_models_dir", return_value=models_dir),
            patch.object(ai_local, "get_ai_bin_dir", return_value=bin_dir),
            patch.object(ai_local, "get_llama_server_path", return_value=fake_bin),
            patch.object(ai_local, "get_log_dir", return_value=tmp_dir),
        ):
            ok_imp, _, custom_id = mgr.import_local_file(src_gguf)
            self.assertTrue(ok_imp)
            self.assertTrue(custom_id.startswith("custom:"))
            self.assertTrue(mgr.is_model_installed(custom_id))

            # Rechaza URL de origen no permitido o HTTP inseguro
            bad_url_res = mgr.start_custom_url_download_async("http://evil.example/model.gguf")
            self.assertFalse(bad_url_res["ok"])
            bad_host_res = mgr.start_custom_url_download_async("https://evil.example/model.gguf")
            self.assertFalse(bad_host_res["ok"])

            # Verifica flags de contexto, hilos y modo Solo CPU (GGML_DISABLE_VULKAN=1)
            fake_proc = MagicMock()
            fake_proc.poll.return_value = None
            with (
                patch.object(ai_local.subprocess, "Popen", return_value=fake_proc) as mock_popen,
                patch.object(ai_local.urllib.request, "urlopen", return_value=_FakeHTTPResponse(b"ok", status=200)),
            ):
                mgr.ensure_running(
                    custom_id,
                    idle_timeout_min=5,
                    model_config={"ctx_size": 8192, "use_gpu": False, "threads": 4},
                )
            cmd = mock_popen.call_args.args[0]
            env = mock_popen.call_args.kwargs.get("env", {})
            self.assertIn("-c", cmd)
            self.assertEqual(cmd[cmd.index("-c") + 1], "8192")
            self.assertEqual(cmd[cmd.index("-t") + 1], "4")
            self.assertEqual(cmd[cmd.index("-ngl") + 1], "0")
            self.assertEqual(env.get("GGML_DISABLE_VULKAN"), "1")
            mgr.unload()

            # Eliminación limpia de modelo personalizado
            ok_del, _ = mgr.delete_model(custom_id)
            self.assertTrue(ok_del)
            self.assertFalse(mgr.is_model_installed(custom_id))

        # Selección de Vulkan cuando prefer_gpu=True y fallback web sin API GitHub
        vulkan_payload = {
            "assets": [
                {
                    "name": "llama-b8000-bin-win-cpu-x64.zip",
                    "browser_download_url": "https://github.com/ggml-org/llama.cpp/releases/download/b8000/llama-b8000-bin-win-cpu-x64.zip",
                },
                {
                    "name": "llama-b8000-bin-win-vulkan-x64.zip",
                    "browser_download_url": "https://github.com/ggml-org/llama.cpp/releases/download/b8000/llama-b8000-bin-win-vulkan-x64.zip",
                },
            ]
        }
        vk_url, _ = ai_local._extract_llama_release(vulkan_payload, prefer_gpu=True)
        self.assertTrue(vk_url.endswith("llama-b8000-bin-win-vulkan-x64.zip"))

    def test_desktop_models_ui_and_no_local_paths_leaked_in_web_api(self):
        tmp_dir = tempfile.mkdtemp(prefix="javier_ui_models_")
        self.addCleanup(lambda: shutil.rmtree(tmp_dir, ignore_errors=True))
        tmp_cfg = os.path.join(tmp_dir, "settings.json")
        password = "clave-ui-models-v1"
        cfg_data = {
            "seguridad": {
                "token_hash": generate_password_hash(password, method="scrypt"),
                "secret_key": "secret-ui-models-test",
            },
            "servidor": {"host": "127.0.0.1", "puerto": 5001},
            "asistente": {"activo": True, "modo": "local", "modelo_local": "qwen2.5-3b"},
            "ui": {"theme": "dark"},
        }
        with open(tmp_cfg, "w", encoding="utf-8") as f:
            json.dump(cfg_data, f)

        orig = (main.RUTA_CONFIG, main.RUTA_EJEMPLO, main.config, main._config_mtime, main.app.secret_key, main.app.config.get("TESTING", False))
        try:
            main.RUTA_CONFIG = tmp_cfg
            main.RUTA_EJEMPLO = tmp_cfg
            main.config = json.loads(json.dumps(cfg_data))
            main._config_mtime = os.path.getmtime(tmp_cfg)
            main.app.secret_key = cfg_data["seguridad"]["secret_key"]
            main.app.config["TESTING"] = True
            client = main.app.test_client()

            with patch.dict(os.environ, {"JAVIER_EDITION": "ai"}):
                r_login = client.get("/login")
                m = re.search(r'name=["\']csrf_token["\'][^>]*value=["\']([^"\']+)["\']', r_login.get_data(as_text=True))
                client.post("/login", data={"password": password, "csrf_token": m.group(1)})

                # Web API nunca expone rutas locales del disco
                st_web = client.get("/api/asistente/estado").get_json()["asistente"]
                self.assertNotIn("models_dir", st_web["local"])
                self.assertNotIn("runtime_dir", st_web["local"])
                for item in st_web["local"]["catalog"]:
                    self.assertNotIn("file_path", item)

                # Desktop HTML incluye pestaña Modelos IA y modal de configuración sin paréntesis en botones
                desk_ai = client.get(f"/desktop?k={main.DESKTOP_UI_TOKEN}").get_data(as_text=True)
                self.assertIn('id="panel-models"', desk_ai)
                self.assertIn('id="model-config-modal"', desk_ai)
                for btn_inner in re.findall(r"<button\b[^>]*>(.*?)</button>", desk_ai, re.S):
                    plain = re.sub(r"<[^>]+>", " ", btn_inner).strip()
                    self.assertNotRegex(plain, r"\([^)]+\)", msg=f"Botón con paréntesis: {plain}")

            with patch.dict(os.environ, {"JAVIER_EDITION": "standard"}):
                desk_std = client.get(f"/desktop?k={main.DESKTOP_UI_TOKEN}").get_data(as_text=True)
                self.assertNotIn('id="panel-models"', desk_std)
                self.assertNotIn('id="model-config-modal"', desk_std)
        finally:
            main.RUTA_CONFIG, main.RUTA_EJEMPLO, main.config, main._config_mtime, main.app.secret_key, main.app.config["TESTING"] = orig


if __name__ == "__main__":
    unittest.main()
