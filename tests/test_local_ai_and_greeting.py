from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from asistente_voz.brain import CommandBrain, build_startup_greeting
from asistente_voz.config import (
    AI_PROVIDERS,
    AssistantConfig,
    get_ai_provider_info,
    load_config,
    save_config,
)
from asistente_voz.deepseek_client import CloudAIClient, DeepSeekClient
from asistente_voz.gui import AI_PROVIDER_SHORT_NAMES, AssistantApp
from asistente_voz.local_llm import (
    RECOMMENDED_GGUF_MODELS,
    LocalGGUFEngine,
    ManagedLlamaServer,
    detect_ollama_models,
    detect_openai_server_models,
    download_gguf_model,
    get_default_models_dir,
    list_gguf_models,
)
from asistente_voz.memory_store import JarvisMemoryStore
from asistente_voz.models import ActionResult


def _mock_http_json(payload: dict) -> MagicMock:
    resp = MagicMock()
    resp.read.return_value = json.dumps(payload).encode("utf-8")
    ctx = MagicMock()
    ctx.__enter__.return_value = resp
    ctx.__exit__.return_value = False
    return ctx


class TestLocalAIProvidersAndConfig(unittest.TestCase):
    def test_ai_providers_local_and_cloud_flags(self) -> None:
        local_keys = ("local", "ollama", "local_server")
        cloud_keys = ("groq", "openrouter", "gemini", "deepseek")

        for key in local_keys:
            with self.subTest(provider=key):
                self.assertIn(key, AI_PROVIDERS)
                info = get_ai_provider_info(key)
                self.assertTrue(info["local"])
                self.assertFalse(info["requires_api_key"])
                self.assertTrue(info["free"])
                self.assertIn(key, AI_PROVIDER_SHORT_NAMES)

        for key in cloud_keys:
            with self.subTest(provider=key):
                self.assertIn(key, AI_PROVIDERS)
                info = get_ai_provider_info(key)
                self.assertFalse(info["local"])
                self.assertTrue(info["requires_api_key"])

    def test_config_roundtrip_greet_on_startup_and_local_model_path(self) -> None:
        default_cfg = AssistantConfig()
        self.assertTrue(default_cfg.greet_on_startup)
        self.assertEqual(default_cfg.local_model_path, "")
        self.assertEqual(default_cfg.ai_provider, "local")

        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = Path(tmpdir) / "config.json"
            custom = AssistantConfig(
                ai_provider="local",
                ai_model="qwen2.5-1.5b-instruct",
                ai_base_url="http://127.0.0.1:11434/v1",
                greet_on_startup=False,
                local_model_path=r"C:\models\qwen2.5-1.5b-instruct-q4_k_m.gguf",
            )
            save_config(custom, cfg_path)
            loaded = load_config(cfg_path)
            self.assertEqual(loaded.ai_provider, "local")
            self.assertFalse(loaded.greet_on_startup)
            self.assertEqual(
                loaded.local_model_path,
                r"C:\models\qwen2.5-1.5b-instruct-q4_k_m.gguf",
            )

            # Missing fields in JSON default cleanly
            minimal_path = Path(tmpdir) / "minimal.json"
            minimal_path.write_text(
                json.dumps({"ai_provider": "ollama"}), encoding="utf-8"
            )
            loaded_min = load_config(minimal_path)
            self.assertEqual(loaded_min.ai_provider, "ollama")
            self.assertTrue(loaded_min.greet_on_startup)
            self.assertEqual(loaded_min.local_model_path, "")


class TestLocalLLMHelpers(unittest.TestCase):
    def test_list_gguf_models_and_default_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            base = Path(tmpdir)
            models_dir = get_default_models_dir(base)
            self.assertEqual(models_dir, base / "models")
            self.assertEqual(list_gguf_models(models_dir), [])

            models_dir.mkdir(parents=True, exist_ok=True)
            (models_dir / "b_model.GGUF").write_bytes(b"gguf")
            (models_dir / "a_model.gguf").write_bytes(b"gguf")
            (models_dir / "ignore.txt").write_text("nope", encoding="utf-8")

            found = list_gguf_models(models_dir)
            self.assertEqual([p.name for p in found], ["a_model.gguf", "b_model.GGUF"])

    def test_detect_ollama_and_openai_server_models(self) -> None:
        ollama_ctx = _mock_http_json(
            {"models": [{"name": "qwen2.5:3b"}, {"model": "llama3.2:1b"}, {"name": "qwen2.5:3b"}]}
        )
        with patch("urllib.request.urlopen", return_value=ollama_ctx) as mock_open:
            models = detect_ollama_models("http://127.0.0.1:11434/v1")
            self.assertEqual(models, ["qwen2.5:3b", "llama3.2:1b"])
            req = mock_open.call_args[0][0]
            self.assertEqual(req.full_url, "http://127.0.0.1:11434/api/tags")

        with patch("urllib.request.urlopen", side_effect=OSError("connection refused")):
            self.assertEqual(detect_ollama_models("http://127.0.0.1:11434/v1"), [])

        openai_ctx = _mock_http_json(
            {"data": [{"id": "local-qwen"}, {"id": "local-llama"}]}
        )
        with patch("urllib.request.urlopen", return_value=openai_ctx) as mock_open:
            models = detect_openai_server_models("http://127.0.0.1:1234/v1")
            self.assertEqual(models, ["local-qwen", "local-llama"])
            req = mock_open.call_args[0][0]
            self.assertEqual(req.full_url, "http://127.0.0.1:1234/v1/models")

        with patch("urllib.request.urlopen", side_effect=OSError("refused")):
            self.assertEqual(detect_openai_server_models("http://127.0.0.1:1234/v1"), [])

    def test_download_gguf_model_atomic_and_cancel(self) -> None:
        self.assertTrue(len(RECOMMENDED_GGUF_MODELS) >= 2)
        model_id = RECOMMENDED_GGUF_MODELS[0]["id"]
        expected_name = RECOMMENDED_GGUF_MODELS[0]["filename"]

        with tempfile.TemporaryDirectory() as tmpdir:
            dest = Path(tmpdir)
            chunks = [b"chunk1-", b"chunk2", b""]
            fake_resp = MagicMock()
            fake_resp.headers = {"Content-Length": "13"}
            fake_resp.read.side_effect = chunks
            fake_ctx = MagicMock()
            fake_ctx.__enter__.return_value = fake_resp
            fake_ctx.__exit__.return_value = False

            progress_calls: list[tuple[int, int]] = []
            with patch("urllib.request.urlopen", return_value=fake_ctx):
                out_path = download_gguf_model(
                    model_id,
                    dest_dir=dest,
                    on_progress=lambda d, t: progress_calls.append((d, t)),
                )

            self.assertEqual(out_path, dest / expected_name)
            self.assertEqual(out_path.read_bytes(), b"chunk1-chunk2")
            self.assertEqual(progress_calls[0], (0, 13))
            self.assertEqual(progress_calls[-1], (13, 13))
            self.assertEqual(list(dest.glob("*.tmp")), [])

            # Cancelación limpia sin dejar archivos temporales
            cancel_event = threading.Event()
            cancel_event.set()
            fake_resp2 = MagicMock()
            fake_resp2.headers = {"Content-Length": "10"}
            fake_ctx2 = MagicMock()
            fake_ctx2.__enter__.return_value = fake_resp2
            fake_ctx2.__exit__.return_value = False
            with patch("urllib.request.urlopen", return_value=fake_ctx2):
                with self.assertRaises(InterruptedError):
                    download_gguf_model(model_id, dest_dir=dest, cancel_event=cancel_event)
            self.assertEqual(list(dest.glob("*.tmp")), [])

    def test_local_gguf_engine_caches_and_unloads(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            model_a = Path(tmpdir) / "a.gguf"
            model_b = Path(tmpdir) / "b.gguf"
            model_a.write_bytes(b"gguf-a")
            model_b.write_bytes(b"gguf-b")

            created_instances: list[MagicMock] = []

            def fake_llama_factory(**kwargs):
                inst = MagicMock()
                inst.model_path = kwargs["model_path"]
                inst.create_chat_completion.return_value = {
                    "choices": [{"message": {"content": '{"reply":"Hola local","actions":[]}'}}]
                }
                created_instances.append(inst)
                return inst

            fake_module = SimpleNamespace(Llama=fake_llama_factory)
            engine = LocalGGUFEngine()
            with patch.dict(sys.modules, {"llama_cpp": fake_module}):
                out1 = engine.chat_completion(
                    [{"role": "user", "content": "hola"}], model_path=model_a
                )
                out2 = engine.chat_completion(
                    [{"role": "user", "content": "otra vez"}], model_path=model_a
                )
                self.assertEqual(out1, '{"reply":"Hola local","actions":[]}')
                self.assertEqual(out2, out1)
                self.assertEqual(len(created_instances), 1)

                # Changing model path unloads previous instance and loads the new one
                engine.chat_completion(
                    [{"role": "user", "content": "hola b"}], model_path=model_b
                )
                self.assertEqual(len(created_instances), 2)
                created_instances[0].close.assert_called_once()

                engine.unload()
                created_instances[1].close.assert_called_once()

    def test_managed_llama_server_lifecycle_reuse_restart_and_unload(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            base = Path(tmpdir)
            fake_exe = base / "llama-server.exe"
            fake_exe.write_bytes(b"exe")
            model_a = base / "a.gguf"
            model_b = base / "b.gguf"
            model_a.write_bytes(b"gguf-a")
            model_b.write_bytes(b"gguf-b")

            spawned_procs: list[MagicMock] = []
            spawned_cmds: list[list[str]] = []

            def fake_popen(cmd, **kwargs):
                spawned_cmds.append(list(cmd))
                proc = MagicMock()
                proc.poll.return_value = None
                proc.wait.return_value = 0
                proc.stderr = io.BytesIO(b"")
                spawned_procs.append(proc)
                return proc

            health_attempts = [0]
            chat_requests: list[tuple[str, dict]] = []

            def fake_urlopen(req, timeout=None):
                url = req.full_url
                if url.endswith("/health"):
                    health_attempts[0] += 1
                    # Primer intento de cada arranque devuelve 503 (cargando modelo)
                    if health_attempts[0] in (1, 3):
                        raise urllib.error.HTTPError(
                            url, 503, "Loading", {}, io.BytesIO(b"loading")
                        )
                    resp = MagicMock()
                    resp.status = 200
                    resp.read.return_value = b'{"status":"ok"}'
                    ctx = MagicMock()
                    ctx.__enter__.return_value = resp
                    ctx.__exit__.return_value = False
                    return ctx

                if url.endswith("/v1/chat/completions"):
                    body = json.loads(req.data.decode("utf-8"))
                    chat_requests.append((url, body))
                    return _mock_http_json(
                        {
                            "choices": [
                                {
                                    "message": {
                                        "content": '  {"reply": "Hola desde servidor", "actions": []}  '
                                    }
                                }
                            ]
                        }
                    )
                raise AssertionError(f"URL inesperada en test: {url}")

            server = ManagedLlamaServer(n_ctx=2048, n_threads=4, startup_timeout=5.0)
            with patch(
                "asistente_voz.local_llm.find_llama_server_executable",
                return_value=fake_exe,
            ), patch(
                "asistente_voz.local_llm.subprocess.Popen",
                side_effect=fake_popen,
            ), patch(
                "asistente_voz.local_llm.urllib.request.urlopen",
                side_effect=fake_urlopen,
            ), patch(
                "asistente_voz.local_llm.time.sleep",
                return_value=None,
            ):
                # 1) Arranque + /health polling (503 -> 200) + POST /v1/chat/completions
                out1 = server.chat_completion(
                    [{"role": "user", "content": "hola"}],
                    max_tokens=120,
                    temperature=0.25,
                    model_path=model_a,
                )
                self.assertEqual(out1, '{"reply": "Hola desde servidor", "actions": []}')
                self.assertEqual(len(spawned_procs), 1)
                self.assertEqual(health_attempts[0], 2)
                self.assertIn("--model", spawned_cmds[0])
                self.assertIn(str(model_a.resolve()), spawned_cmds[0])
                self.assertEqual(len(chat_requests), 1)
                self.assertEqual(chat_requests[0][1]["max_tokens"], 120)
                self.assertEqual(chat_requests[0][1]["temperature"], 0.25)

                # 2) Reutilización del mismo subproceso para el mismo modelo
                out2 = server.chat_completion(
                    [{"role": "user", "content": "segunda pregunta"}],
                    model_path=model_a,
                )
                self.assertEqual(out2, out1)
                self.assertEqual(len(spawned_procs), 1)
                self.assertEqual(health_attempts[0], 2)
                self.assertEqual(len(chat_requests), 2)

                # 3) Cambio de modelo -> termina el proceso previo y arranca uno nuevo
                out3 = server.chat_completion(
                    [{"role": "user", "content": "ahora modelo b"}],
                    model_path=model_b,
                )
                self.assertEqual(out3, out1)
                self.assertEqual(len(spawned_procs), 2)
                spawned_procs[0].terminate.assert_called_once()
                self.assertIn(str(model_b.resolve()), spawned_cmds[1])
                self.assertEqual(health_attempts[0], 4)

                # 4) unload() termina limpiamente el proceso activo
                server.unload()
                spawned_procs[1].terminate.assert_called_once()
                spawned_procs[1].wait.assert_called()


class TestDeepSeekClientLocalAI(unittest.TestCase):
    def test_local_vs_cloud_readiness_and_headers(self) -> None:
        clean_env = {
            "GROQ_API_KEY": "",
            "OPENROUTER_API_KEY": "",
            "GEMINI_API_KEY": "",
            "DEEPSEEK_API_KEY": "",
            "OLLAMA_API_KEY": "",
        }
        with patch.dict(os.environ, clean_env, clear=False):
            for provider in ("local", "ollama", "local_server"):
                with self.subTest(provider=provider):
                    client = DeepSeekClient(
                        AssistantConfig(ai_provider=provider, ai_api_key="", ai_enabled=True)
                    )
                    self.assertTrue(client.is_local_provider())
                    self.assertFalse(client.requires_api_key())
                    self.assertFalse(client.has_api_key())
                    self.assertTrue(client.is_ready())
                    self.assertTrue(client.is_enabled())
                    self.assertGreaterEqual(client._effective_timeout(), 60.0)

                    headers_no_key = client._build_headers("")
                    self.assertNotIn("Authorization", headers_no_key)
                    headers_with_key = client._build_headers("secret-token")
                    self.assertEqual(headers_with_key["Authorization"], "Bearer secret-token")

                    disabled = CloudAIClient(
                        AssistantConfig(ai_provider=provider, ai_api_key="", ai_enabled=False)
                    )
                    self.assertFalse(disabled.is_enabled())

            for provider in ("groq", "openrouter", "gemini", "deepseek"):
                with self.subTest(cloud_provider=provider):
                    client = DeepSeekClient(
                        AssistantConfig(ai_provider=provider, ai_api_key="", ai_enabled=True)
                    )
                    self.assertFalse(client.is_local_provider())
                    self.assertTrue(client.requires_api_key())
                    self.assertFalse(client.is_ready())
                    self.assertFalse(client.is_enabled())

    def test_ollama_and_local_server_http_calls_and_diagnostics(self) -> None:
        ollama_client = DeepSeekClient(
            AssistantConfig(
                ai_provider="ollama",
                ai_model="qwen2.5:3b",
                ai_base_url="http://127.0.0.1:11434/v1",
                ai_api_key="",
                ai_enabled=True,
            )
        )
        ok_ctx = _mock_http_json(
            {"choices": [{"message": {"content": '{"reply":"Hola desde Ollama","actions":[]}'}}]}
        )
        with patch("urllib.request.urlopen", return_value=ok_ctx) as mock_open:
            parsed = ollama_client.interpret_or_reply("¿qué tal?")
            self.assertIsNotNone(parsed)
            self.assertEqual(parsed["reply"], "Hola desde Ollama")
            req = mock_open.call_args[0][0]
            self.assertEqual(req.full_url, "http://127.0.0.1:11434/v1/chat/completions")
            self.assertNotIn("Authorization", req.headers)

        # Ollama 404 with detected models suggests them
        http_404 = urllib.error.HTTPError(
            ollama_client.endpoint_url, 404, "Not Found", {}, io.BytesIO(b"")
        )
        with patch("urllib.request.urlopen", side_effect=http_404), patch(
            "asistente_voz.deepseek_client.detect_ollama_models",
            return_value=["qwen2.5:1.5b", "llama3.2:1b"],
        ):
            ok, msg = ollama_client.test_connection()
            self.assertFalse(ok)
            self.assertIn("404", msg)
            self.assertIn("qwen2.5:1.5b", msg)

        # Ollama URLError gives Ollama guidance
        with patch(
            "urllib.request.urlopen", side_effect=urllib.error.URLError("refused")
        ):
            ok, msg = ollama_client.test_connection()
            self.assertFalse(ok)
            self.assertIn("Ollama", msg)

        # local_server HTTP call without API key + URLError guidance
        srv_client = DeepSeekClient(
            AssistantConfig(
                ai_provider="local_server",
                ai_model="local-model",
                ai_base_url="http://127.0.0.1:1234/v1",
                ai_api_key="",
                ai_enabled=True,
            )
        )
        srv_ok_ctx = _mock_http_json({"choices": [{"message": {"content": "OK"}}]})
        with patch("urllib.request.urlopen", return_value=srv_ok_ctx) as mock_open:
            ok, msg = srv_client.test_connection()
            self.assertTrue(ok)
            req = mock_open.call_args[0][0]
            self.assertEqual(req.full_url, "http://127.0.0.1:1234/v1/chat/completions")
            self.assertNotIn("Authorization", req.headers)

        with patch(
            "urllib.request.urlopen", side_effect=urllib.error.URLError("refused")
        ):
            ok, msg = srv_client.test_connection()
            self.assertFalse(ok)
            self.assertIn("LM Studio", msg)

    def test_local_provider_routes_to_gguf_engine_or_ollama_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            gguf_file = Path(tmpdir) / "qwen2.5-1.5b-instruct-q4_k_m.gguf"
            gguf_file.write_bytes(b"fake-gguf")

            cfg = AssistantConfig(
                ai_provider="local",
                ai_api_key="",
                local_model_path=str(gguf_file),
                ai_enabled=True,
            )
            client = DeepSeekClient(cfg)

            # 1) GGUF file present + llama_cpp available -> uses LocalGGUFEngine
            fake_engine = MagicMock()
            fake_engine.chat_completion.return_value = json.dumps(
                {"reply": "¡Listo desde GGUF!", "actions": []}
            )
            with patch(
                "asistente_voz.deepseek_client.is_llama_cpp_available", return_value=True
            ), patch(
                "asistente_voz.deepseek_client.get_shared_gguf_engine",
                return_value=fake_engine,
            ):
                parsed = client.interpret_or_reply("cuéntame algo")
                self.assertEqual(parsed, {"reply": "¡Listo desde GGUF!", "actions": []})
                fake_engine.chat_completion.assert_called_once()
                _, kwargs = fake_engine.chat_completion.call_args
                self.assertEqual(kwargs["model_path"], gguf_file)

                ok, msg = client.test_connection()
                self.assertTrue(ok)
                self.assertIn("GGUF", msg)
                self.assertIn(gguf_file.name, msg)

            # 2) llama_cpp unavailable -> falls back to auto-detected Ollama
            ollama_ctx = _mock_http_json(
                {"choices": [{"message": {"content": '{"reply":"Desde Ollama fallback","actions":[]}'}}]}
            )
            with patch(
                "asistente_voz.deepseek_client.is_llama_cpp_available", return_value=False
            ), patch(
                "asistente_voz.deepseek_client.find_llama_server_executable",
                return_value=None,
            ), patch(
                "asistente_voz.deepseek_client.detect_ollama_models",
                return_value=["qwen2.5:1.5b"],
            ), patch("urllib.request.urlopen", return_value=ollama_ctx) as mock_open:
                parsed = client.interpret_or_reply("hola local")
                self.assertEqual(
                    parsed, {"reply": "Desde Ollama fallback", "actions": []}
                )
                sent = json.loads(mock_open.call_args[0][0].data.decode("utf-8"))
                self.assertEqual(sent["model"], "qwen2.5:1.5b")

                ok, msg = client.test_connection()
                self.assertTrue(ok)
                self.assertIn("Ollama", msg)

            # 3) Neither GGUF runtime nor Ollama available -> clear diagnostic & last_error
            cfg_empty = AssistantConfig(
                ai_provider="local", ai_api_key="", local_model_path="", ai_enabled=True
            )
            client_empty = DeepSeekClient(cfg_empty)
            with patch(
                "asistente_voz.deepseek_client.find_llama_server_executable",
                return_value=None,
            ), patch(
                "asistente_voz.deepseek_client.list_gguf_models", return_value=[]
            ), patch(
                "asistente_voz.deepseek_client.detect_ollama_models", return_value=[]
            ):
                res = client_empty.interpret_or_reply("hola")
                self.assertIsNone(res)
                self.assertTrue(client_empty.last_error)

                ok, msg = client_empty.test_connection()
                self.assertFalse(ok)
                self.assertIn("sin API key", msg)
                self.assertIn("Ollama", msg)

    def test_local_provider_routes_through_managed_llama_server(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            base = Path(tmpdir)
            gguf_file = base / "qwen2.5-1.5b-instruct-q4_k_m.gguf"
            gguf_file.write_bytes(b"fake-gguf")
            fake_exe = base / "llama-server.exe"
            fake_exe.write_bytes(b"fake-exe")

            cfg = AssistantConfig(
                ai_provider="local",
                ai_api_key="",
                local_model_path=str(gguf_file),
                ai_enabled=True,
            )
            client = DeepSeekClient(cfg)

            fake_server = MagicMock()
            fake_server.chat_completion.return_value = json.dumps(
                {"reply": "¡Hola desde llama-server!", "actions": []}
            )
            long_history = [
                {"role": "user" if i % 2 == 0 else "assistant", "content": f"turno {i}"}
                for i in range(8)
            ]

            with patch(
                "asistente_voz.deepseek_client.is_llama_cpp_available",
                return_value=False,
            ), patch(
                "asistente_voz.deepseek_client.find_llama_server_executable",
                return_value=fake_exe,
            ), patch(
                "asistente_voz.deepseek_client.get_shared_llama_server",
                return_value=fake_server,
            ):
                parsed = client.interpret_or_reply("¿cómo estás?", history=long_history)
                self.assertEqual(
                    parsed, {"reply": "¡Hola desde llama-server!", "actions": []}
                )
                self.assertEqual(fake_server.chat_completion.call_count, 1)
                args, kwargs = fake_server.chat_completion.call_args
                self.assertEqual(kwargs["model_path"], gguf_file)
                # 1 system + últimos 4 de historial + 1 user = 6 mensajes
                self.assertEqual(len(args[0]), 6)

                ok, msg = client.test_connection()
                self.assertTrue(ok)
                self.assertIn("GGUF", msg)
                self.assertIn(gguf_file.name, msg)
                self.assertEqual(fake_server.chat_completion.call_count, 2)
                _, test_kwargs = fake_server.chat_completion.call_args
                self.assertEqual(test_kwargs["model_path"], gguf_file)

    def test_parse_ai_response_text_rescues_reply_from_truncated_json(self) -> None:
        client = DeepSeekClient(AssistantConfig(ai_provider="local", ai_enabled=True))

        rescued = client._parse_ai_response_text(
            '{"reply": "Hola, ¿cómo estás?", "actions": ['
        )
        self.assertEqual(rescued, {"reply": "Hola, ¿cómo estás?", "actions": []})

        rescued_escaped = client._parse_ai_response_text(
            '{"reply": "Dijo \\"todo bien\\" hoy", "actions": [{"kind": "open'
        )
        self.assertEqual(
            rescued_escaped, {"reply": 'Dijo "todo bien" hoy', "actions": []}
        )

        unrecoverable = client._parse_ai_response_text('{"actions": [')
        self.assertIsNone(unrecoverable)
        self.assertTrue(client.last_error)


class TestStartupGreetingAndBrainLocalAI(unittest.TestCase):
    def test_build_startup_greeting_morning_afternoon_night_and_names(self) -> None:
        morning = build_startup_greeting("Jarvis", now=datetime(2026, 6, 1, 8, 30))
        self.assertIn("Buenos días", morning)
        self.assertIn("Jarvis", morning)

        afternoon = build_startup_greeting(
            "Jarvis", user_name="Daniel", now=datetime(2026, 6, 1, 15, 0)
        )
        self.assertIn("Buenas tardes", afternoon)
        self.assertIn("Daniel", afternoon)
        self.assertIn("Jarvis", afternoon)

        night_late = build_startup_greeting(
            "Atlas", user_name="Sofía", now=datetime(2026, 6, 1, 22, 15)
        )
        self.assertIn("Buenas noches", night_late)
        self.assertIn("Sofía", night_late)
        self.assertIn("Atlas", night_late)

        night_early = build_startup_greeting("", now=datetime(2026, 6, 1, 2, 0))
        self.assertIn("Buenas noches", night_early)
        self.assertIn("Jarvis", night_early)

    def test_brain_handle_chat_local_ai_success_and_failure_message(self) -> None:
        clean_env = {
            "GROQ_API_KEY": "",
            "OPENROUTER_API_KEY": "",
            "GEMINI_API_KEY": "",
            "DEEPSEEK_API_KEY": "",
        }
        with tempfile.TemporaryDirectory() as tmpdir, patch.dict(
            os.environ, clean_env, clear=False
        ):
            cfg = AssistantConfig(
                assistant_name="Jarvis",
                ai_provider="local",
                ai_api_key="",
                ai_enabled=True,
            )
            brain = CommandBrain(cfg, memory_store=JarvisMemoryStore(tmpdir))

            # 1) Local AI succeeds without any API key
            with patch.object(
                CloudAIClient,
                "interpret_or_reply",
                return_value={"reply": "La capital de Chile es Santiago.", "actions": []},
            ):
                res = brain.handle("¿cuál es la capital de Chile?")
                self.assertTrue(res.ok)
                self.assertEqual(res.message, "La capital de Chile es Santiago.")
                self.assertEqual(res.details.get("provider"), "local")

            # 2) Local AI fails -> MUST NOT say "No tengo mi API de IA conectada."
            with patch(
                "asistente_voz.deepseek_client.list_gguf_models", return_value=[]
            ), patch(
                "asistente_voz.deepseek_client.detect_ollama_models", return_value=[]
            ):
                res_fail = brain.handle("explícame la relatividad general")
                self.assertTrue(res_fail.ok)
                self.assertNotIn("No tengo mi API de IA conectada.", res_fail.message)
                self.assertIn("IA local", res_fail.message)
                self.assertIn("no necesitas clave api", res_fail.message.lower())
                self.assertEqual(res_fail.details.get("provider"), "local")

    def test_brain_handle_chat_local_failure_never_calls_gemini_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir, patch.dict(
            os.environ, {"GEMINI_API_KEY": "env-gemini-secret"}, clear=False
        ):
            cfg = AssistantConfig(
                assistant_name="Jarvis",
                ai_provider="local",
                ai_api_key="",
                gemini_api_key="config-gemini-secret",
                local_model_path="",
                ai_enabled=True,
            )
            brain = CommandBrain(cfg, memory_store=JarvisMemoryStore(tmpdir))

            with patch(
                "asistente_voz.deepseek_client.find_llama_server_executable",
                return_value=None,
            ), patch(
                "asistente_voz.deepseek_client.list_gguf_models", return_value=[]
            ), patch(
                "asistente_voz.deepseek_client.detect_ollama_models", return_value=[]
            ), patch.object(
                brain, "_call_gemini", return_value="Respuesta Gemini indebida"
            ) as mock_gemini:
                res = brain.handle("explícame qué es un agujero negro")
                mock_gemini.assert_not_called()
                self.assertTrue(res.ok)
                self.assertIn("IA local", res.message)
                self.assertEqual(res.details.get("provider"), "local")


class TestAssistantAppGreetingAndStartupChecks(unittest.TestCase):
    def _make_stub_app(self, **config_overrides) -> AssistantApp:
        app = AssistantApp.__new__(AssistantApp)
        cfg_defaults = {
            "assistant_name": "Jarvis",
            "ai_enabled": True,
            "ai_provider": "local",
            "gemini_api_key": "",
            "greet_on_startup": True,
            "tts_engine": "auto",
        }
        cfg_defaults.update(config_overrides)
        app.config = SimpleNamespace(**cfg_defaults)
        app.root = MagicMock()
        app.root.after.return_value = "timer-1"
        app.speaker = MagicMock()
        app.ai_client = MagicMock()
        app.ai_client.has_api_key.return_value = False
        app.elevenlabs_api_key_var = Mock()
        app.elevenlabs_api_key_var.get.return_value = ""
        app.fish_api_key_var = Mock()
        app.fish_api_key_var.get.return_value = ""
        app.ai_status_var = Mock()
        app.elevenlabs_status_var = Mock()
        app.fish_status_var = Mock()
        app.gemini_voice_status_var = Mock()
        app._on_test_ai = Mock()
        app._test_elevenlabs_connection = Mock()
        app._test_fish_connection = Mock()
        app._refresh_browsers_async = Mock()
        app._refresh_voice_info_async = Mock()
        app._refresh_apps_async = Mock()
        app._set_state = Mock()
        app._ui_call = lambda fn, *args, **kwargs: fn(*args, **kwargs)
        app._append_assistant_greeting = Mock()
        app._append_system_message = Mock()
        app._closing = False
        app._muted = app.config.tts_engine == "off"
        app._response_active = False
        app._listening_once = False
        app._startup_greeting_text = ""
        app._greeting_timer_id = None
        app.automation_hub = SimpleNamespace(profile=None)
        return app

    def test_startup_greeting_visual_and_voice_when_enabled(self) -> None:
        app = self._make_stub_app(greet_on_startup=True, tts_engine="auto")
        app.automation_hub = SimpleNamespace(
            profile=SimpleNamespace(
                file_path=None,
                load=lambda: "# Perfil\n- Nombre: Daniel\n",
            )
        )

        # Visual welcome renders Jarvis greeting bubble with user name
        app._append_system_welcome()
        app._append_assistant_greeting.assert_called_once()
        greet_text = app._append_assistant_greeting.call_args[0][0]
        self.assertIn("Jarvis", greet_text)
        self.assertIn("Daniel", greet_text)
        self.assertEqual(app._startup_greeting_text, greet_text)

        # Bootstrap schedules voice greeting at 450ms
        app._bootstrap_async()
        app.root.after.assert_called_once_with(450, app._speak_startup_greeting)

        # Executing scheduled callback speaks greeting and restores idle on result
        def fake_speak_async(text, on_result=None, **_kwargs):
            if on_result:
                on_result(True)

        app.speaker.speak_async.side_effect = fake_speak_async
        app._speak_startup_greeting()
        app.speaker.speak_async.assert_called_once()
        self.assertEqual(app.speaker.speak_async.call_args[0][0], greet_text)
        app._set_state.assert_any_call("speaking", "Saludando...")
        app._set_state.assert_any_call("idle")

    def test_startup_greeting_skips_when_disabled_muted_tts_off_or_busy(self) -> None:
        # 1) greet_on_startup=False -> no assistant greeting bubble, no after() timer, no speech
        app_off = self._make_stub_app(greet_on_startup=False)
        app_off._append_system_welcome()
        app_off._append_assistant_greeting.assert_not_called()
        app_off._append_system_message.assert_called_once()
        app_off._bootstrap_async()
        app_off.root.after.assert_not_called()
        app_off._speak_startup_greeting()
        app_off.speaker.speak_async.assert_not_called()

        # 2) Muted -> skips speaking
        app_muted = self._make_stub_app(greet_on_startup=True)
        app_muted._muted = True
        app_muted._startup_greeting_text = "¡Buenos días!"
        app_muted._speak_startup_greeting()
        app_muted.speaker.speak_async.assert_not_called()

        # 3) tts_engine == "off" -> skips speaking
        app_tts_off = self._make_stub_app(greet_on_startup=True, tts_engine="off")
        app_tts_off._startup_greeting_text = "¡Buenos días!"
        app_tts_off._speak_startup_greeting()
        app_tts_off.speaker.speak_async.assert_not_called()

        # 4) Already interacting (_response_active or _listening_once) -> skips speaking
        app_busy = self._make_stub_app(greet_on_startup=True)
        app_busy._response_active = True
        app_busy._startup_greeting_text = "¡Buenos días!"
        app_busy._speak_startup_greeting()
        app_busy.speaker.speak_async.assert_not_called()

        app_listening = self._make_stub_app(greet_on_startup=True)
        app_listening._listening_once = True
        app_listening._startup_greeting_text = "¡Buenos días!"
        app_listening._speak_startup_greeting()
        app_listening.speaker.speak_async.assert_not_called()

    def test_auto_bootstrap_false_does_not_schedule_or_speak_greeting(self) -> None:
        import tkinter as tk

        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError:
            self.skipTest("Tkinter display no disponible en este entorno")

        with tempfile.TemporaryDirectory() as tmpdir:
            cfg = AssistantConfig(
                assistant_name="Jarvis",
                greet_on_startup=True,
                tts_engine="auto",
                ai_provider="local",
            )
            speaker = MagicMock()
            speaker.is_speaking.return_value = False
            listener = MagicMock()
            app = None
            try:
                app = AssistantApp(
                    root,
                    config=cfg,
                    config_path=Path(tmpdir) / "config.json",
                    voice_speaker=speaker,
                    voice_listener=listener,
                    auto_bootstrap=False,
                )
                self.assertTrue(bool(app._startup_greeting_text))
                self.assertIsNone(app._greeting_timer_id)
                speaker.speak_async.assert_not_called()
            finally:
                if app is not None:
                    app.on_close()
                else:
                    try:
                        root.destroy()
                    except tk.TclError:
                        pass

    def test_extract_user_display_name_ignores_placeholders(self) -> None:
        app = self._make_stub_app()
        app.automation_hub = SimpleNamespace(
            profile=SimpleNamespace(
                file_path=None,
                load=lambda: "# Usuario\n- Nombre: (sin definir)\n",
            )
        )
        self.assertEqual(app._extract_user_display_name(), "")

        app.automation_hub = SimpleNamespace(
            profile=SimpleNamespace(
                file_path=None,
                load=lambda: "# Usuario\n- **Nombre**: María José (Chile)\n",
            )
        )
        self.assertEqual(app._extract_user_display_name(), "María José")

    def test_startup_api_checks_runs_local_without_key_and_skips_unconfigured_cloud(
        self,
    ) -> None:
        for local_provider in ("local", "ollama", "local_server"):
            with self.subTest(local_provider=local_provider):
                app = self._make_stub_app(ai_enabled=True, ai_provider=local_provider)
                app.ai_client.has_api_key.return_value = False
                app._check_configured_apis_on_startup()
                app._on_test_ai.assert_called_once()

        # Disabled AI skips check even for local provider
        app_disabled = self._make_stub_app(ai_enabled=False, ai_provider="local")
        app_disabled._check_configured_apis_on_startup()
        app_disabled._on_test_ai.assert_not_called()

        # Cloud provider without API key skips check
        app_cloud = self._make_stub_app(ai_enabled=True, ai_provider="groq")
        app_cloud.ai_client.has_api_key.return_value = False
        app_cloud._check_configured_apis_on_startup()
        app_cloud._on_test_ai.assert_not_called()

    def test_on_close_invokes_shutdown_local_llm_runtime(self) -> None:
        app = self._make_stub_app()
        app._presentation = None
        app._save_done = threading.Event()
        app._save_done.set()
        app._hud_timer_id = None
        app.orb = MagicMock()
        app.task_scheduler = MagicMock()
        app.voice_listener = MagicMock()

        with patch(
            "asistente_voz.local_llm.shutdown_local_llm_runtime"
        ) as mock_shutdown:
            app.on_close()
            mock_shutdown.assert_called_once()
            self.assertTrue(app._closing)
            app.root.destroy.assert_called_once()

        # Aunque shutdown_local_llm_runtime falle, on_close sigue destruyendo la ventana limpiamente
        app2 = self._make_stub_app()
        app2._presentation = None
        app2._save_done = threading.Event()
        app2._save_done.set()
        app2._hud_timer_id = None
        app2.orb = MagicMock()
        app2.task_scheduler = MagicMock()
        app2.voice_listener = MagicMock()

        with patch(
            "asistente_voz.local_llm.shutdown_local_llm_runtime",
            side_effect=RuntimeError("boom"),
        ) as mock_shutdown_err:
            app2.on_close()
            mock_shutdown_err.assert_called_once()
            app2.root.destroy.assert_called_once()


class TestHardwareAdaptabilityAndPortability(unittest.TestCase):
    def test_detect_hardware_profile_tiers_and_recommended_model(self) -> None:
        from asistente_voz.local_llm import (
            detect_hardware_profile,
            get_recommended_gguf_model,
        )

        low = detect_hardware_profile(
            cpu_threads=2, ram_gb=4.0, has_vulkan_driver=False, has_vulkan_backend=False
        )
        self.assertEqual(low["tier"], "low")
        self.assertEqual(low["recommended_model_id"], "qwen2.5-0.5b-instruct")
        self.assertEqual(low["n_ctx"], 1536)
        self.assertEqual(low["gpu_layers"], 0)
        self.assertEqual(get_recommended_gguf_model(profile=low)["id"], "qwen2.5-0.5b-instruct")

        mid = detect_hardware_profile(
            cpu_threads=4, ram_gb=8.0, has_vulkan_driver=False, has_vulkan_backend=False
        )
        self.assertEqual(mid["tier"], "mid")
        self.assertEqual(mid["recommended_model_id"], "qwen2.5-1.5b-instruct")
        self.assertEqual(mid["n_ctx"], 2048)
        self.assertEqual(mid["gpu_layers"], 0)
        self.assertEqual(get_recommended_gguf_model(profile=mid)["id"], "qwen2.5-1.5b-instruct")

        high = detect_hardware_profile(
            cpu_threads=8, ram_gb=16.0, has_vulkan_driver=True, has_vulkan_backend=True
        )
        self.assertEqual(high["tier"], "high")
        self.assertEqual(high["recommended_model_id"], "qwen2.5-3b-instruct")
        self.assertEqual(high["n_ctx"], 4096)
        self.assertEqual(high["gpu_layers"], 99)
        self.assertEqual(get_recommended_gguf_model(profile=high)["id"], "qwen2.5-3b-instruct")

        # Preferencia explícita del usuario prevalece sobre la recomendación
        self.assertEqual(
            get_recommended_gguf_model("qwen2.5-0.5b-instruct", profile=high)["id"],
            "qwen2.5-0.5b-instruct",
        )

    def test_managed_llama_server_falls_back_from_vulkan_to_cpu(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            base = Path(tmpdir)
            fake_exe = base / "llama-server.exe"
            fake_exe.write_bytes(b"exe")
            model = base / "m.gguf"
            model.write_bytes(b"gguf")

            spawned_cmds: list[list[str]] = []

            def fake_popen(cmd, **kwargs):
                spawned_cmds.append(list(cmd))
                proc = MagicMock()
                if len(spawned_cmds) == 1:
                    # Primer intento con Vulkan falla de inmediato
                    proc.poll.return_value = 1
                else:
                    proc.poll.return_value = None
                proc.wait.return_value = 0
                proc.stderr = io.BytesIO(b"vulkan init error\n")
                return proc

            def fake_urlopen(req, timeout=None):
                if req.full_url.endswith("/health"):
                    resp = MagicMock()
                    resp.status = 200
                    resp.read.return_value = b'{"status":"ok"}'
                    ctx = MagicMock()
                    ctx.__enter__.return_value = resp
                    ctx.__exit__.return_value = False
                    return ctx
                return _mock_http_json(
                    {"choices": [{"message": {"content": "Hola desde CPU"}}]}
                )

            high_vulkan_profile = {
                "cpu_threads": 8,
                "ram_gb": 16.0,
                "has_vulkan_driver": True,
                "has_vulkan_backend": True,
                "vulkan_available": True,
                "tier": "high",
                "recommended_model_id": "qwen2.5-3b-instruct",
                "n_ctx": 4096,
                "batch_size": 512,
                "threads": 4,
                "gpu_layers": 99,
                "summary": "8 hilos · 16.0 GB RAM · GPU Vulkan + CPU",
            }
            server = ManagedLlamaServer(startup_timeout=5.0)
            with patch(
                "asistente_voz.local_llm.find_llama_server_executable",
                return_value=fake_exe,
            ), patch(
                "asistente_voz.local_llm.detect_hardware_profile",
                return_value=high_vulkan_profile,
            ), patch(
                "asistente_voz.local_llm.subprocess.Popen",
                side_effect=fake_popen,
            ), patch(
                "asistente_voz.local_llm.urllib.request.urlopen",
                side_effect=fake_urlopen,
            ), patch(
                "asistente_voz.local_llm.time.sleep", return_value=None
            ):
                out = server.chat_completion(
                    [{"role": "user", "content": "hola"}], model_path=model
                )
                self.assertEqual(out, "Hola desde CPU")
                self.assertEqual(len(spawned_cmds), 2)
                self.assertIn("99", spawned_cmds[0])
                self.assertIn("--device", spawned_cmds[1])
                self.assertIn("none", spawned_cmds[1])
                self.assertIn("0", spawned_cmds[1])
                self.assertTrue(server._force_cpu)
                server.unload()

    def test_resolve_local_model_path_relocates_stale_path(self) -> None:
        from asistente_voz.config import resolve_local_model_path

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            models_dir = root / "models"
            models_dir.mkdir()
            relocated = models_dir / "qwen2.5-1.5b-instruct-q4_k_m.gguf"
            relocated.write_bytes(b"gguf")

            stale = r"D:\OtroPC\Jarvis\dist\data\models\qwen2.5-1.5b-instruct-q4_k_m.gguf"
            resolved = resolve_local_model_path(stale, config_dir=root)
            self.assertEqual(resolved, str(relocated.resolve()))

            cfg_path = root / "config.json"
            cfg_path.write_text(
                json.dumps({"ai_provider": "local", "local_model_path": stale}),
                encoding="utf-8",
            )
            loaded = load_config(cfg_path)
            self.assertEqual(loaded.local_model_path, str(relocated.resolve()))


if __name__ == "__main__":
    unittest.main()
