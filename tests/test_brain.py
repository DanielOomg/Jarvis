from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import MagicMock, patch

from asistente_voz.brain import CommandBrain, normalize_stt_text
from asistente_voz.config import (
    AI_PROVIDERS,
    DEFAULT_CONFIG_PATH,
    DEFAULT_PERMISSIONS,
    AssistantConfig,
    get_ai_provider_info,
    load_config,
    save_config,
)
from asistente_voz.deepseek_client import CloudAIClient, DeepSeekClient
from asistente_voz.memory_store import JarvisMemoryStore
from asistente_voz.models import ActionResult, Intent


class TestModelsAndConfig(unittest.TestCase):
    def test_models_defaults_and_extended_intent_fields(self) -> None:
        res = ActionResult(ok=True, message="¡Listo!", action="open_app")
        self.assertTrue(res.ok)
        self.assertEqual(res.message, "¡Listo!")
        self.assertEqual(res.action, "open_app")
        self.assertEqual(res.details, {})

        intent = Intent(kind="move_item", target="fotos", destination="Documentos")
        self.assertEqual(intent.kind, "move_item")
        self.assertEqual(intent.target, "fotos")
        self.assertEqual(intent.destination, "Documentos")
        self.assertEqual(intent.app_context, "")
        self.assertEqual(intent.index, 0)
        self.assertEqual(intent.amount, "")
        self.assertEqual(intent.extra, {})
        self.assertEqual(intent.engine, "google")
        self.assertEqual(intent.confidence, 1.0)

    def test_default_config_jarvis_and_all_permissions(self) -> None:
        self.assertEqual(DEFAULT_CONFIG_PATH.name, "config.json")
        cfg = AssistantConfig()
        self.assertEqual(cfg.assistant_name, "Jarvis")
        self.assertEqual(cfg.preferred_browser, "opera_gx")
        self.assertEqual(cfg.language, "es-CL")
        self.assertEqual(cfg.tts_voice, "es-MX-JorgeNeural")
        self.assertIn("jarvis", cfg.wake_words)
        self.assertIn("oye jarvis", cfg.wake_words)
        self.assertEqual(cfg.ai_provider, "local")
        self.assertEqual(cfg.ai_api_key, "")
        self.assertEqual(cfg.ai_model, "qwen2.5-1.5b-instruct")
        self.assertEqual(cfg.ai_base_url, "http://127.0.0.1:11434/v1")
        self.assertTrue(cfg.greet_on_startup)
        self.assertEqual(cfg.local_model_path, "")
        self.assertEqual(cfg.deepseek_base_url, "https://api.deepseek.com")
        self.assertEqual(cfg.deepseek_model, "deepseek-chat")
        self.assertTrue(cfg.ai_enabled)
        self.assertEqual(cfg.custom_folder_aliases, {})
        self.assertEqual(
            list(AI_PROVIDERS.keys()),
            ["local", "ollama", "local_server", "groq", "openrouter", "gemini", "deepseek"],
        )
        self.assertTrue(get_ai_provider_info("groq")["free"])
        self.assertTrue(get_ai_provider_info("openrouter")["free"])
        self.assertTrue(get_ai_provider_info("gemini")["free"])
        self.assertFalse(get_ai_provider_info("deepseek")["free"])
        # Fallback seguro a groq si el proveedor no existe
        self.assertEqual(
            get_ai_provider_info("proveedor_inexistente")["base_url"],
            "https://api.groq.com/openai/v1",
        )
        expected_perms = {
            "open_apps",
            "close_apps",
            "files_and_folders",
            "browser_navigation",
            "web_search",
            "chat_and_messaging",
            "camera_control",
            "system_controls",
            "screen_vision",
        }
        self.assertEqual(set(cfg.permissions.keys()), expected_perms)
        self.assertIs(cfg.permissions["screen_vision"], False)
        for perm_key in expected_perms - {"screen_vision"}:
            self.assertIs(cfg.permissions[perm_key], True)
        self.assertEqual(cfg.permissions, DEFAULT_PERMISSIONS)

    def test_save_and_load_config_roundtrip_and_backwards_compat(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = Path(tmpdir) / "nested" / "config.json"
            original = AssistantConfig(
                assistant_name="Jarvis Pro",
                wake_words=["jarvis", "oye jarvis"],
                preferred_browser="opera_gx",
                permissions={
                    **DEFAULT_PERMISSIONS,
                    "close_apps": False,
                    "camera_control": False,
                },
                custom_app_aliases={"mi editor": "code.exe"},
                custom_sites={"panel": "https://ejemplo.com/panel"},
                custom_folder_aliases={"proyectos": r"D:\Proyectos"},
                voice_profile_name="Voz de prueba",
                voice_style="Habla despacio y con calidez.",
                elevenlabs_api_key="xi-test-key",
                elevenlabs_voice_id="voice-test-id",
                deepseek_api_key="sk-test-deepseek",
                deepseek_model="deepseek-chat",
                ai_enabled=True,
            )
            saved_path = save_config(original, cfg_path)
            self.assertEqual(saved_path, cfg_path)
            self.assertTrue(cfg_path.exists())

            loaded = load_config(cfg_path)
            self.assertEqual(loaded.assistant_name, "Jarvis Pro")
            self.assertFalse(loaded.permissions["close_apps"])
            self.assertFalse(loaded.permissions["camera_control"])
            self.assertTrue(loaded.permissions["files_and_folders"])
            self.assertEqual(loaded.custom_folder_aliases, {"proyectos": r"D:\Proyectos"})
            self.assertEqual(loaded.voice_profile_name, "Voz de prueba")
            self.assertEqual(loaded.voice_style, "Habla despacio y con calidez.")
            self.assertEqual(loaded.elevenlabs_api_key, "xi-test-key")
            self.assertEqual(loaded.elevenlabs_voice_id, "voice-test-id")
            self.assertEqual(loaded.deepseek_api_key, "sk-test-deepseek")
            self.assertTrue(loaded.ai_enabled)

            # Retrocompatibilidad y migración de config previo sin ai_provider -> default groq sin perder datos
            legacy = Path(tmpdir) / "legacy.json"
            legacy.write_text(
                json.dumps(
                    {
                        "assistant_name": "Atlas",
                        "wake_words": ["atlas", "oye atlas"],
                        "permissions": {"open_apps": False},
                        "deepseek_api_key": "sk-old-deepseek",
                    }
                ),
                encoding="utf-8",
            )
            cfg_legacy = load_config(legacy)
            self.assertEqual(cfg_legacy.assistant_name, "Atlas")
            self.assertEqual(cfg_legacy.wake_words, ["atlas", "oye atlas"])
            self.assertFalse(cfg_legacy.permissions["open_apps"])
            self.assertTrue(cfg_legacy.permissions["files_and_folders"])
            self.assertTrue(cfg_legacy.permissions["chat_and_messaging"])
            self.assertTrue(cfg_legacy.permissions["camera_control"])
            self.assertEqual(cfg_legacy.ai_provider, "groq")
            self.assertEqual(cfg_legacy.ai_model, "openai/gpt-oss-20b")
            self.assertEqual(cfg_legacy.ai_base_url, "https://api.groq.com/openai/v1")
            self.assertEqual(cfg_legacy.deepseek_api_key, "sk-old-deepseek")
            self.assertEqual(cfg_legacy.deepseek_base_url, "https://api.deepseek.com")
            self.assertTrue(cfg_legacy.ai_enabled)

            # Corrupto -> fallback limpio
            corrupt = Path(tmpdir) / "corrupt.json"
            corrupt.write_text("{json roto", encoding="utf-8")
            self.assertEqual(load_config(corrupt).assistant_name, "Jarvis")

            # UTF-8 con BOM (Bloc de notas / PowerShell Set-Content -Encoding UTF8)
            bom_path = Path(tmpdir) / "bom_config.json"
            bom_payload = {
                "assistant_name": "Jarvis BOM",
                "deepseek_api_key": "sk-bom-secret",
                "permissions": {
                    "open_apps": False,
                    "system_controls": False,
                },
            }
            bom_path.write_text(json.dumps(bom_payload), encoding="utf-8-sig")
            cfg_bom = load_config(bom_path)
            self.assertEqual(cfg_bom.assistant_name, "Jarvis BOM")
            self.assertEqual(cfg_bom.deepseek_api_key, "sk-bom-secret")
            self.assertFalse(cfg_bom.permissions["open_apps"])
            self.assertFalse(cfg_bom.permissions["system_controls"])
            self.assertTrue(cfg_bom.permissions["web_search"])


class TestDeepSeekClient(unittest.TestCase):
    @staticmethod
    def _mock_json_ctx(payload: dict) -> MagicMock:
        fake_resp = MagicMock()
        fake_resp.read.return_value = json.dumps(payload).encode("utf-8")
        fake_ctx = MagicMock()
        fake_ctx.__enter__.return_value = fake_resp
        fake_ctx.__exit__.return_value = False
        return fake_ctx

    def test_returns_none_without_key_or_when_disabled(self) -> None:
        self.assertIs(CloudAIClient, DeepSeekClient)
        clean_env = {
            "GROQ_API_KEY": "",
            "OPENROUTER_API_KEY": "",
            "GEMINI_API_KEY": "",
            "DEEPSEEK_API_KEY": "",
        }
        with patch.dict(os.environ, clean_env, clear=False):
            client = CloudAIClient(
                AssistantConfig(ai_provider="gemini", ai_api_key="", ai_enabled=True)
            )
            self.assertEqual(client.get_active_provider(), "gemini")
            self.assertIn("Gemini", client.provider_label())
            self.assertEqual(client.get_signup_url(), "https://aistudio.google.com/apikey")
            self.assertFalse(client.has_api_key())
            self.assertIsNone(client.interpret_or_reply("hola"))
            ok, msg = client.test_connection()
            self.assertFalse(ok)
            self.assertIn("Gemini", msg)

        disabled = CloudAIClient(AssistantConfig(ai_api_key="gsk-123", ai_enabled=False))
        self.assertIsNone(disabled.interpret_or_reply("abre la cámara"))

    def test_groq_default_multi_action_and_invalid_json_resilience(self) -> None:
        cfg = AssistantConfig(ai_provider="groq", ai_api_key="gsk-fake-key", ai_enabled=True)
        client = CloudAIClient(cfg)

        ai_payload = {
            "reply": "¡Listo! Entro al chat de Valle Lucky y le escribo.",
            "actions": [
                {"kind": "open_chat", "target": "Valle Lucky", "app_context": "whatsapp"},
                {
                    "kind": "send_chat_message",
                    "query": "hola cómo te va",
                    "app_context": "whatsapp",
                },
            ],
        }
        fake_ctx = self._mock_json_ctx(
            {"choices": [{"message": {"content": json.dumps(ai_payload)}}]}
        )

        with patch("urllib.request.urlopen", return_value=fake_ctx) as mock_open:
            parsed = client.interpret_or_reply(
                "mándale un saludo a Valle Lucky",
                history=[{"role": "user", "content": "abre whatsapp"}],
                context_summary={"last_chat_app": "whatsapp"},
            )
            self.assertIsNotNone(parsed)
            self.assertEqual(len(parsed["actions"]), 2)
            self.assertEqual(parsed["actions"][0]["kind"], "open_chat")
            self.assertEqual(parsed["actions"][1]["kind"], "send_chat_message")
            req_obj = mock_open.call_args[0][0]
            self.assertEqual(req_obj.full_url, "https://api.groq.com/openai/v1/chat/completions")
            self.assertEqual(req_obj.headers["Authorization"], "Bearer gsk-fake-key")
            sent_body = json.loads(req_obj.data.decode("utf-8"))
            self.assertEqual(sent_body["model"], "openai/gpt-oss-20b")
            self.assertEqual(sent_body["response_format"], {"type": "json_object"})
            self.assertEqual(sent_body["max_tokens"], 600)
            # Crítico (Gemini/OpenAI): exactamente 1 mensaje system incluso con context_summary
            system_msgs = [m for m in sent_body["messages"] if m.get("role") == "system"]
            self.assertEqual(len(system_msgs), 1)
            self.assertIn("last_chat_app", system_msgs[0]["content"])

        # JSON inválido o contenido vacío nunca lanza excepción y registra last_error
        bad_ctx = self._mock_json_ctx({"choices": [{"message": {"content": ""}}]})
        with patch("urllib.request.urlopen", return_value=bad_ctx):
            self.assertIsNone(client.interpret_or_reply("algo raro"))
            self.assertTrue(client.last_error)

        # Texto natural legible sin JSON se convierte en reply (sin descartarse como None)
        plain_ctx = self._mock_json_ctx(
            {"choices": [{"message": {"content": "¡Claro! La velocidad de la luz es 300 mil km/s."}}]}
        )
        with patch("urllib.request.urlopen", return_value=plain_ctx):
            plain_res = client.interpret_or_reply("¿cuál es la velocidad de la luz?")
            self.assertIsNotNone(plain_res)
            self.assertEqual(plain_res["actions"], [])
            self.assertIn("300 mil", plain_res["reply"])

        # test_connection éxito nombrando Groq
        ok_ctx = self._mock_json_ctx({"choices": [{"message": {"content": "OK"}}]})
        with patch("urllib.request.urlopen", return_value=ok_ctx):
            ok, msg = client.test_connection()
            self.assertTrue(ok)
            self.assertIn("Groq", msg)

    def test_openrouter_headers_and_http_400_retry_without_response_format(self) -> None:
        cfg = AssistantConfig(
            assistant_name="Jarvis",
            ai_provider="openrouter",
            ai_api_key="sk-or-fake",
            ai_enabled=True,
        )
        client = CloudAIClient(cfg)
        self.assertEqual(client.get_active_provider(), "openrouter")
        self.assertEqual(client.get_active_model(), "openrouter/free")
        self.assertEqual(client.get_base_url(), "https://openrouter.ai/api/v1")

        http_400 = urllib.error.HTTPError(
            client.endpoint_url,
            400,
            "Bad Request",
            {},
            io.BytesIO(b'{"error":"json_object not supported"}'),
        )
        retry_ctx = self._mock_json_ctx(
            {
                "choices": [
                    {
                        "message": {
                            "content": '```json\n{"reply": "¡Claro, abro la cámara!", "actions": [{"kind": "camera_action", "target": "open"}]}\n```'
                        }
                    }
                ]
            }
        )

        with patch("urllib.request.urlopen", side_effect=[http_400, retry_ctx]) as mock_open:
            parsed = client.interpret_or_reply("abre la cámara porfa")
            self.assertIsNotNone(parsed)
            self.assertEqual(parsed["actions"][0]["kind"], "camera_action")
            self.assertEqual(mock_open.call_count, 2)

            first_req = mock_open.call_args_list[0][0][0]
            second_req = mock_open.call_args_list[1][0][0]
            self.assertEqual(first_req.full_url, "https://openrouter.ai/api/v1/chat/completions")
            self.assertEqual(first_req.get_header("Http-referer"), "https://jarvis.local")
            self.assertEqual(first_req.get_header("X-title"), "Jarvis")
            self.assertIn("response_format", json.loads(first_req.data.decode("utf-8")))
            self.assertNotIn("response_format", json.loads(second_req.data.decode("utf-8")))

    def test_gemini_and_legacy_deepseek_providers_and_error_messages(self) -> None:
        # Gemini vía endpoint OpenAI compatible + fallback a gemini_api_key
        cfg_gem = AssistantConfig(
            ai_provider="gemini",
            ai_api_key="",
            gemini_api_key="AIza-fake-gemini",
            ai_enabled=True,
        )
        gem_client = CloudAIClient(cfg_gem)
        self.assertEqual(gem_client.get_active_provider(), "gemini")
        self.assertEqual(gem_client.get_active_model(), "gemini-3.5-flash-lite")
        self.assertEqual(
            gem_client.endpoint_url,
            "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        )
        self.assertEqual(gem_client.get_api_key(), "AIza-fake-gemini")

        ok_ctx = self._mock_json_ctx({"choices": [{"message": {"content": "OK"}}]})
        with patch("urllib.request.urlopen", return_value=ok_ctx):
            ok, msg = gem_client.test_connection()
            self.assertTrue(ok)
            self.assertIn("Google Gemini", msg)

        # DeepSeek legacy compatibility + HTTP 402 sugiere Groq/OpenRouter gratis
        cfg_ds = AssistantConfig(
            ai_provider="deepseek",
            ai_api_key="",
            deepseek_api_key="sk-ds-legacy",
            ai_enabled=True,
        )
        ds_client = DeepSeekClient(cfg_ds)
        self.assertEqual(ds_client.get_active_provider(), "deepseek")
        self.assertEqual(ds_client.get_active_model(), "deepseek-chat")
        self.assertEqual(ds_client.endpoint_url, "https://api.deepseek.com/chat/completions")
        self.assertEqual(ds_client.get_api_key(), "sk-ds-legacy")

        http_402 = urllib.error.HTTPError(
            ds_client.endpoint_url, 402, "Payment Required", {}, io.BytesIO(b"")
        )
        with patch("urllib.request.urlopen", side_effect=http_402):
            ok, msg = ds_client.test_connection()
            self.assertFalse(ok)
            self.assertIn("402", msg)
            self.assertIn("Groq", msg)

        http_429 = urllib.error.HTTPError(
            ds_client.endpoint_url, 429, "Too Many Requests", {}, io.BytesIO(b"")
        )
        with patch("urllib.request.urlopen", side_effect=http_429):
            ok, msg = ds_client.test_connection()
            self.assertFalse(ok)
            self.assertIn("429", msg)


class TestPhoneticAndIntentParsing(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.config = AssistantConfig()
        self.brain = CommandBrain(
            self.config, memory_store=JarvisMemoryStore(self._tmpdir.name)
        )

    def test_wake_words_and_jarvis_phonetic_variants(self) -> None:
        for phrase, expected_rest in (
            ("¡Oye Járvis!, abre Opera GX", "abre Opera GX"),
            ("Jarvis abre Minecraft", "abre Minecraft"),
            ("Yarvis, entra a YouTube", "entra a YouTube"),
            ("Oye Charvis abre AppData", "abre AppData"),
            ("Hola Harvis qué hora es", "qué hora es"),
            ("Garvis abre la cámara", "abre la cámara"),
            ("Jarbis baja un poco", "baja un poco"),
            ("Ei Jarvis", ""),
        ):
            with self.subTest(phrase=phrase):
                found, rest = self.brain.strip_wake_word(phrase)
                self.assertTrue(found)
                self.assertEqual(rest, expected_rest)

        # Límite de palabra
        found, rest = self.brain.strip_wake_word("jarvisito abre opera")
        self.assertFalse(found)
        self.assertEqual(rest, "jarvisito abre opera")

    def test_stt_phonetic_corrections(self) -> None:
        self.assertIn("opera", normalize_stt_text("abre operar").lower())
        self.assertIn("opera gx", normalize_stt_text("abre opera ge equis").lower())
        self.assertIn("minecraft", normalize_stt_text("abre maincraft").lower())
        self.assertIn("appdata", normalize_stt_text("abre app data").lower())
        self.assertIn("whatsapp", normalize_stt_text("abre guasap").lower())
        self.assertIn("discord", normalize_stt_text("abre discor").lower())
        self.assertIn("youtube", normalize_stt_text("entra a yo tuve").lower())

        # Integración completa en parse_intent
        op = self.brain.parse_intent("abre operar")
        self.assertEqual(op.kind, "open_browser")
        self.assertEqual(op.browser, "opera")

        op_gx = self.brain.parse_intent("yarvis abre opera ge equis")
        self.assertEqual(op_gx.kind, "open_browser")
        self.assertEqual(op_gx.browser, "opera_gx")

        mc = self.brain.parse_intent("abre maincraft")
        self.assertEqual(mc.kind, "open_app")
        self.assertEqual(mc.target, "Minecraft")

        mc_launcher = self.brain.parse_intent("abre Minecraft Launcher")
        self.assertEqual(mc_launcher.kind, "open_app")
        self.assertEqual(mc_launcher.target, "Minecraft Launcher")

        yt = self.brain.parse_intent("entra a yutub en operagx")
        self.assertEqual(yt.kind, "open_url")
        self.assertEqual(yt.target, "YouTube")
        self.assertEqual(yt.browser, "opera_gx")

    def test_parse_folders_and_move_items(self) -> None:
        folder_cases = [
            ("abre la carpeta AppData", "AppData"),
            ("abre app data", "AppData"),
            ("abre Descargas", "Descargas"),
            ("abre el disco D", "disco D"),
            ("entra a Documentos", "Documentos"),
            (r"abre C:\Users\danie\Desktop", r"C:\Users\danie\Desktop"),
        ]
        for phrase, expected in folder_cases:
            with self.subTest(phrase=phrase):
                intent = self.brain.parse_intent(phrase)
                self.assertEqual(intent.kind, "open_folder")
                self.assertEqual(intent.target, expected)

        m1 = self.brain.parse_intent("mueve la carpeta juegos al escritorio")
        self.assertEqual(m1.kind, "move_item")
        self.assertEqual(m1.target, "juegos")
        self.assertEqual(m1.destination, "escritorio")

        m2 = self.brain.parse_intent("mueve la carpeta fotos de Descargas a Documentos")
        self.assertEqual(m2.kind, "move_item")
        self.assertEqual(m2.target, r"Descargas\fotos")
        self.assertEqual(m2.destination, "Documentos")

        m3 = self.brain.parse_intent("mueve respaldo al disco D")
        self.assertEqual(m3.kind, "move_item")
        self.assertEqual(m3.target, "respaldo")
        self.assertEqual(m3.destination, "disco D")

    def test_parse_sidebar_chats_and_messages(self) -> None:
        s1 = self.brain.parse_intent("abre WhatsApp en el panel lateral de Opera")
        self.assertEqual(s1.kind, "open_sidebar_app")
        self.assertEqual(s1.target, "whatsapp")

        s2 = self.brain.parse_intent("pasa a Discord en Opera")
        self.assertEqual(s2.kind, "open_sidebar_app")
        self.assertEqual(s2.target, "discord")

        s3 = self.brain.parse_intent("abre Instagram desde el panel lateral")
        self.assertEqual(s3.kind, "open_sidebar_app")
        self.assertEqual(s3.target, "instagram")

        c1 = self.brain.parse_intent("anda al chat Valle Lucky")
        self.assertEqual(c1.kind, "open_chat")
        self.assertEqual(c1.target, "Valle Lucky")

        c2 = self.brain.parse_intent("busca el chat Valle Lucky en WhatsApp")
        self.assertEqual(c2.kind, "open_chat")
        self.assertEqual(c2.target, "Valle Lucky")
        self.assertEqual(c2.app_context, "whatsapp")

        c3 = self.brain.parse_intent("entra al chat de Discord General")
        self.assertEqual(c3.kind, "open_chat")
        self.assertEqual(c3.target, "General")
        self.assertEqual(c3.app_context, "discord")

        # Orden compuesta chat + dile
        compound = self.brain.parse_intents("entra al chat Valle Lucky y dile hola cómo te va")
        self.assertEqual(len(compound), 2)
        self.assertEqual(compound[0].kind, "open_chat")
        self.assertEqual(compound[0].target, "Valle Lucky")
        self.assertEqual(compound[1].kind, "send_chat_message")
        self.assertEqual(compound[1].query, "hola cómo te va")

        msg1 = self.brain.parse_intent("dile hola cómo te va")
        self.assertEqual(msg1.kind, "send_chat_message")
        self.assertEqual(msg1.query, "hola cómo te va")

        msg2 = self.brain.parse_intent("escribe nos vemos a las 8 en el chat")
        self.assertEqual(msg2.kind, "send_chat_message")
        self.assertEqual(msg2.query, "nos vemos a las 8")

        msg3 = self.brain.parse_intent("comenta qué buen video en Instagram")
        self.assertEqual(msg3.kind, "send_chat_message")
        self.assertEqual(msg3.query, "qué buen video")
        self.assertEqual(msg3.app_context, "instagram")

        # Preserva signos de cierre ? y ! en mensajes en español
        msg_q = self.brain.parse_intent("dile hola, ¿cómo te va?")
        self.assertEqual(msg_q.kind, "send_chat_message")
        self.assertEqual(msg_q.query, "hola, ¿cómo te va?")

        msg_excl = self.brain.parse_intent("comenta ¡qué buen video! en Instagram")
        self.assertEqual(msg_excl.kind, "send_chat_message")
        self.assertEqual(msg_excl.query, "¡qué buen video!")
        self.assertEqual(msg_excl.app_context, "instagram")

        # Frases naturales para WhatsApp ("la conversación", "busca a ...", "entra a ...", "habla con ...")
        for phrase, expected_target in (
            ("abre la conversación con Mamá en WhatsApp", "Mamá"),
            ("busca a Valle Lucky en wasap", "Valle Lucky"),
            ("entra a Juan en whatsapp", "Juan"),
            ("abre a Pedro en wasap", "Pedro"),
            ("habla con Ana en wasap", "Ana"),
        ):
            intent = self.brain.parse_intent(phrase)
            self.assertEqual(intent.kind, "open_chat", phrase)
            self.assertEqual(intent.target, expected_target, phrase)
            self.assertEqual(intent.app_context, "whatsapp", phrase)

        comp_q = self.brain.parse_intents("entra al chat Valle Lucky y dile ¡hola! ¿todo bien?")
        self.assertEqual(len(comp_q), 2)
        self.assertEqual(comp_q[1].query, "¡hola! ¿todo bien?")

    def test_parse_click_links_scroll_and_camera(self) -> None:
        link_cases = [
            ("pínchale al primer link", 1, ""),
            ("pincha el segundo enlace", 2, ""),
            ("abre el tercer resultado", 3, ""),
            ("anda al cuarto link", 4, ""),
            ("abre el primer video", 1, ""),
            ("abre el segundo resultado", 2, ""),
            ("en el Opera GX en YouTube abre el primer video", 1, "opera_gx"),
            ("en YouTube abre el tercer video", 3, ""),
        ]
        for phrase, expected_idx, expected_browser in link_cases:
            with self.subTest(phrase=phrase):
                intent = self.brain.parse_intent(phrase)
                self.assertEqual(intent.kind, "click_link")
                self.assertEqual(intent.index, expected_idx)
                self.assertEqual(intent.browser, expected_browser)

        scroll_cases = [
            ("baja", "down", "little"),
            ("baja de poquito", "down", "little"),
            ("baja un poco más", "down", "little"),
            ("sube", "up", "little"),
            ("sube un poco", "up", "little"),
            ("baja mucho", "down", "page"),
        ]
        for phrase, direction, amount in scroll_cases:
            with self.subTest(phrase=phrase):
                intent = self.brain.parse_intent(phrase)
                self.assertEqual(intent.kind, "browser_scroll")
                self.assertEqual(intent.target, direction)
                self.assertEqual(intent.amount, amount)

        cam_cases = [
            ("abre la cámara", "open"),
            ("abre la cámara y graba", "video_start"),
            ("graba un video", "video_start"),
            ("toma una foto", "photo"),
            ("detén la grabación", "video_stop"),
        ]
        for phrase, mode in cam_cases:
            with self.subTest(phrase=phrase):
                intent = self.brain.parse_intent(phrase)
                self.assertEqual(intent.kind, "camera_action")
                self.assertEqual(intent.target, mode)

    def test_parse_legacy_commands_still_work(self) -> None:
        self.assertEqual(self.brain.parse_intent("abre Spotify").kind, "open_app")
        self.assertEqual(self.brain.parse_intent("cierra Spotify").kind, "close_app")
        self.assertEqual(self.brain.parse_intent("lista de aplicaciones").kind, "list_apps")
        self.assertEqual(self.brain.parse_intent("busca Python en YouTube").kind, "web_search")
        self.assertEqual(self.brain.parse_intent("nueva pestaña").target, "new_tab")
        self.assertEqual(self.brain.parse_intent("sube el volumen").target, "volume_up")
        self.assertEqual(self.brain.parse_intent("qué hora es").target, "time")
        self.assertEqual(self.brain.parse_intent("ayuda").kind, "help")


class TestCommandBrainExecutionAndMemory(unittest.TestCase):
    def setUp(self) -> None:
        self.config = AssistantConfig(assistant_name="Jarvis")
        self.app_launcher = MagicMock()
        self.browser_controller = MagicMock()
        self.system_controller = MagicMock()
        self.file_manager = MagicMock()
        self.ui_automation = MagicMock()
        self.deepseek_client = MagicMock()
        self.deepseek_client.interpret_or_reply.return_value = None

        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.brain = CommandBrain(
            self.config,
            app_launcher=self.app_launcher,
            browser_controller=self.browser_controller,
            system_controller=self.system_controller,
            file_manager=self.file_manager,
            ui_automation=self.ui_automation,
            deepseek_client=self.deepseek_client,
            memory_store=JarvisMemoryStore(self._tmpdir.name),
        )

    def test_dispatch_new_controllers_and_memory_followup(self) -> None:
        # 1) Carpetas y mover entre discos
        self.file_manager.open_folder.return_value = ActionResult(
            True, "Carpeta AppData abierta", "open_folder", {"path": r"C:\Users\u\AppData\Roaming"}
        )
        res = self.brain.handle("Jarvis abre la carpeta AppData")
        self.assertTrue(res.ok)
        self.file_manager.open_folder.assert_called_once_with("AppData")

        self.file_manager.move_item.return_value = ActionResult(
            True, "Movido al disco D", "move_item"
        )
        res = self.brain.handle("mueve la carpeta fotos de Descargas al disco D")
        self.assertTrue(res.ok)
        self.file_manager.move_item.assert_called_once_with(r"Descargas\fotos", "disco D")

        # 2) Panel lateral Opera -> chat Valle Lucky -> dile hola (hereda app_context="whatsapp")
        self.browser_controller.open_sidebar_app.return_value = ActionResult(
            True, "WhatsApp abierto en panel lateral", "open_sidebar_app"
        )
        self.ui_automation.open_chat.return_value = ActionResult(
            True, "Chat Valle Lucky abierto", "open_chat"
        )
        self.ui_automation.send_chat_message.return_value = ActionResult(
            True, "Mensaje enviado", "send_chat_message"
        )

        self.assertTrue(self.brain.handle("abre WhatsApp en el panel lateral de Opera").ok)
        self.browser_controller.open_sidebar_app.assert_called_once_with("whatsapp")

        self.assertTrue(self.brain.handle("anda al chat Valle Lucky").ok)
        self.ui_automation.open_chat.assert_called_once_with("Valle Lucky", app_name="whatsapp")

        self.assertTrue(self.brain.handle("dile hola cómo te va").ok)
        self.ui_automation.send_chat_message.assert_called_once_with(
            "hola cómo te va", app_name="whatsapp", send=True, chat_name=""
        )

        # 3) Links y scroll
        self.browser_controller.click_result_link.return_value = ActionResult(
            True, "Enlace #2 abierto", "click_link"
        )
        self.assertTrue(self.brain.handle("pincha el segundo enlace").ok)
        self.browser_controller.click_result_link.assert_called_once_with(2, browser_name="opera_gx")

        self.browser_controller.scroll.return_value = ActionResult(
            True, "Bajando un poquito", "browser_scroll"
        )
        self.assertTrue(self.brain.handle("baja de poquito").ok)
        self.browser_controller.scroll.assert_called_once_with(direction="down", amount="little")

        # 4) Cámara
        self.ui_automation.camera_action.return_value = ActionResult(
            True, "Grabando video", "camera_action"
        )
        self.assertTrue(self.brain.handle("abre la cámara y graba").ok)
        self.ui_automation.camera_action.assert_called_once_with(mode="video_start")

    def test_suggestions_and_natural_corrections(self) -> None:
        self.app_launcher.open_app.side_effect = [
            ActionResult(
                False,
                "No encontré operax",
                "open_app",
                {"suggestions": ["Opera GX", "Opera"]},
            ),
            ActionResult(True, "¡Listo! Abriendo Opera GX", "open_app"),
            ActionResult(True, "¡Listo! Abriendo Minecraft", "open_app"),
        ]

        res_miss = self.brain.handle("abre operax")
        self.assertFalse(res_miss.ok)
        self.assertIn("Opera GX", res_miss.message)
        self.assertNotIn("Lo siento", res_miss.message)

        # Seguimiento "pero ábreme esta" usa la sugerencia guardada
        res_pick = self.brain.handle("pero ábreme esta")
        self.assertTrue(res_pick.ok)
        self.assertEqual(self.app_launcher.open_app.call_args_list[1].args, ("Opera GX",))

        # Corrección "en vez de eso abre Minecraft"
        res_corr = self.brain.handle("en vez de eso abre Minecraft")
        self.assertTrue(res_corr.ok)
        self.assertEqual(self.app_launcher.open_app.call_args_list[2].args, ("Minecraft",))

        # Corrección solo con navegador "no, quise decir Opera GX"
        self.browser_controller.open_browser.return_value = ActionResult(
            True, "Opera GX abierto", "open_browser"
        )
        res_br = self.brain.handle("no, quise decir Opera GX")
        self.assertTrue(res_br.ok)
        self.browser_controller.open_browser.assert_called_once_with(browser_name="opera_gx")

    def test_deepseek_ai_fallback_and_permission_enforcement(self) -> None:
        self.deepseek_client.get_active_provider.return_value = "groq"
        self.deepseek_client.interpret_or_reply.return_value = {
            "reply": "¡Claro! Abro tu cámara y empezamos a grabar.",
            "actions": [{"kind": "camera_action", "target": "video_start"}],
        }
        self.ui_automation.camera_action.return_value = ActionResult(
            True, "Cámara grabando", "camera_action"
        )

        # Frase ambigua que cae al fallback de IA en la nube (Groq por defecto)
        res = self.brain.handle("quiero capturar este momento en video ahora")
        self.assertTrue(res.ok)
        self.assertIn("grabar", res.message)
        self.assertEqual(res.details.get("provider"), "groq")
        self.ui_automation.camera_action.assert_called_once_with(mode="video_start")

        # Respuesta conversacional sin acciones también etiqueta el proveedor dinámico
        self.deepseek_client.get_active_provider.return_value = "openrouter"
        self.deepseek_client.interpret_or_reply.return_value = {
            "reply": "La luna orbita la Tierra cada 27 días.",
            "actions": [],
        }
        res_chat = self.brain.handle("cuánto tarda la luna en orbitar")
        self.assertTrue(res_chat.ok)
        self.assertEqual(res_chat.details.get("provider"), "openrouter")

        # Si el permiso de cámara está en False, la IA NO puede saltarse los permisos
        self.deepseek_client.get_active_provider.return_value = "groq"
        self.deepseek_client.interpret_or_reply.return_value = {
            "reply": "¡Claro! Abro tu cámara y empezamos a grabar.",
            "actions": [{"kind": "camera_action", "target": "video_start"}],
        }
        self.config.permissions["camera_control"] = False
        self.ui_automation.camera_action.reset_mock()
        denied = self.brain.handle("quiero capturar este momento en video ahora")
        self.assertFalse(denied.ok)
        self.assertEqual(denied.action, "permission_denied")
        self.ui_automation.camera_action.assert_not_called()

    def test_new_permissions_block_actions(self) -> None:
        self.config.permissions["files_and_folders"] = False
        self.assertEqual(self.brain.handle("abre AppData").action, "permission_denied")
        self.assertEqual(self.brain.handle("mueve fotos al disco D").action, "permission_denied")
        self.file_manager.open_folder.assert_not_called()
        self.file_manager.move_item.assert_not_called()

        self.config.permissions["chat_and_messaging"] = False
        self.assertEqual(
            self.brain.handle("abre WhatsApp en el panel lateral de Opera").action,
            "permission_denied",
        )
        self.assertEqual(self.brain.handle("anda al chat Valle Lucky").action, "permission_denied")
        self.assertEqual(self.brain.handle("dile hola").action, "permission_denied")
        self.ui_automation.open_chat.assert_not_called()
        self.ui_automation.send_chat_message.assert_not_called()

        self.config.permissions["camera_control"] = False
        self.assertEqual(self.brain.handle("toma una foto").action, "permission_denied")
        self.ui_automation.camera_action.assert_not_called()

    def test_friendly_jarvis_personality_no_robotic_phrases(self) -> None:
        with patch.dict(
            os.environ,
            {"GROQ_API_KEY": "", "OPENROUTER_API_KEY": "", "DEEPSEEK_API_KEY": "", "GEMINI_API_KEY": ""},
            clear=False,
        ):
            res_hi = self.brain.handle("hola")
            self.assertTrue(res_hi.ok)
            self.assertIn("Jarvis", res_hi.message)

            # 1) Si ai_client SÍ está habilitado pero devuelve None -> NO dice "no tengo mi API"
            self.deepseek_client.is_enabled.return_value = True
            self.deepseek_client.get_active_provider.return_value = "gemini"
            self.deepseek_client.last_error = "JSON inválido"
            self.deepseek_client.interpret_or_reply.return_value = None
            res_ai_fail = self.brain.handle("cuéntame algo curioso del espacio exterior")
            self.assertTrue(res_ai_fail.ok)
            self.assertNotIn("No tengo mi API", res_ai_fail.message)
            self.assertIn("IA no me respondió bien", res_ai_fail.message)
            self.assertEqual(res_ai_fail.details.get("provider"), "gemini")
            self.assertEqual(res_ai_fail.details.get("error"), "JSON inválido")

            # 2) Si realmente NO hay API conectada (proveedor en la nube sin clave) -> aviso corto sin lista larga de funciones
            cloud_no_key_cfg = AssistantConfig(
                assistant_name="Jarvis",
                ai_provider="groq",
                ai_api_key="",
                ai_enabled=True,
            )
            no_ai_brain = CommandBrain(
                cloud_no_key_cfg,
                app_launcher=self.app_launcher,
                browser_controller=self.browser_controller,
                system_controller=self.system_controller,
                memory_store=JarvisMemoryStore(self._tmpdir.name),
            )
            res_no_ai = no_ai_brain.handle("cuéntame algo curioso del espacio exterior")
            self.assertTrue(res_no_ai.ok)
            self.assertEqual(res_no_ai.message, "No tengo mi API de IA conectada.")
            self.assertNotIn("Opera GX", res_no_ai.message)

            # Historial se guarda para memoria conversacional
            self.assertGreaterEqual(len(self.brain.history), 4)

    def test_power_commands_and_system_permission(self) -> None:
        cases = [
            ("apaga el pc", "shutdown"),
            ("apagar la computadora", "shutdown"),
            ("reinicia el pc", "restart"),
            ("suspende el pc", "sleep"),
            ("pon a dormir el pc", "sleep"),
            ("cancela el apagado", "cancel_shutdown"),
        ]
        for phrase, expected_target in cases:
            with self.subTest(phrase=phrase):
                intent = self.brain.parse_intent(phrase)
                self.assertEqual(intent.kind, "system_control")
                self.assertEqual(intent.target, expected_target)

        self.system_controller.execute.return_value = ActionResult(
            True, "Apagado programado en 15 segundos.", "system_shutdown"
        )
        res = self.brain.handle("apaga el pc")
        self.assertTrue(res.ok)
        self.system_controller.execute.assert_called_once_with("shutdown", "")

        self.config.permissions["system_controls"] = False
        self.system_controller.execute.reset_mock()
        denied = self.brain.handle("apaga el pc")
        self.assertFalse(denied.ok)
        self.assertEqual(denied.action, "permission_denied")
        self.system_controller.execute.assert_not_called()

    def test_compound_chat_execution_and_voice_permissions(self) -> None:
        self.ui_automation.open_chat.return_value = ActionResult(
            True, "Entré al chat Valle Lucky.", "open_chat"
        )
        self.ui_automation.send_chat_message.return_value = ActionResult(
            True, "Mensaje enviado.", "send_chat_message"
        )
        res = self.brain.handle("entra al chat Valle Lucky y dile hola cómo te va")
        self.assertTrue(res.ok)
        self.assertEqual(res.action, "multi_action")
        self.ui_automation.open_chat.assert_called_once_with("Valle Lucky", app_name="")
        self.ui_automation.send_chat_message.assert_called_once_with(
            "hola cómo te va", app_name="", send=True, chat_name=""
        )

        # Permisos nuevos por voz
        self.assertTrue(self.brain.handle("desactiva permisos de cámara").ok)
        self.assertFalse(self.config.permissions["camera_control"])
        self.assertTrue(self.brain.handle("desactiva permisos de carpetas").ok)
        self.assertFalse(self.config.permissions["files_and_folders"])
        self.assertTrue(self.brain.handle("desactiva permisos de chats").ok)
        self.assertFalse(self.config.permissions["chat_and_messaging"])
        self.assertTrue(self.brain.handle("activa permisos de cámara").ok)
        self.assertTrue(self.config.permissions["camera_control"])

        # DeepSeek o un intent con clave de permiso inválida no muta config.permissions
        before_perms = dict(self.config.permissions)
        self.deepseek_client.interpret_or_reply.return_value = {
            "reply": "",
            "actions": [{"kind": "set_permission", "target": "permiso_inventado", "query": "disable"}],
        }
        res_bad_perm = self.brain.handle("cambia ese permiso misterioso inexistente")
        self.assertFalse(res_bad_perm.ok)
        self.assertEqual(res_bad_perm.action, "set_permission")
        self.assertEqual(self.config.permissions, before_perms)

    def test_opera_gx_youtube_first_video_and_low_confidence_ai_fallback(self) -> None:
        # 1) "en el Opera GX en YouTube abre el primer video" sin búsqueda previa -> abre YouTube y pincha #1 en Opera GX
        self.browser_controller.last_search_query = ""
        self.browser_controller.last_search_engine = ""
        self.browser_controller.open_url.return_value = ActionResult(
            True, "Abriendo YouTube", "open_url"
        )
        self.browser_controller.click_result_link.return_value = ActionResult(
            True, "¡Hecho! Abrí el enlace #1.", "click_link"
        )
        res = self.brain.handle("en el Opera GX en YouTube abre el primer video")
        self.assertTrue(res.ok)
        self.browser_controller.open_url.assert_called_once_with("youtube", browser_name="opera_gx")
        self.browser_controller.click_result_link.assert_called_once_with(1, browser_name="opera_gx")

        # 2) Si parse_intent cae en chat con confidence < 0.8 y hay cliente IA, handle usa la IA
        ambiguous = self.brain.parse_intent("haz eso que te comenté hace rato con la ventana")
        self.assertEqual(ambiguous.kind, "chat")
        self.assertLess(ambiguous.confidence, 0.8)

        self.deepseek_client.interpret_or_reply.reset_mock()
        self.deepseek_client.get_active_provider.return_value = "groq"
        self.deepseek_client.interpret_or_reply.return_value = {
            "reply": "¡Claro! Ya te ayudo con esa ventana.",
            "actions": [],
        }
        ai_res = self.brain.handle("haz eso que te comenté hace rato con la ventana")
        self.assertTrue(ai_res.ok)
        self.deepseek_client.interpret_or_reply.assert_called_once()

    def test_controller_exception_returns_friendly_message_without_winerror(self) -> None:
        self.app_launcher.open_app.side_effect = FileNotFoundError(
            "[WinError 2] El sistema no puede encontrar el archivo especificado"
        )
        res = self.brain.handle("abre WhatsApp")
        self.assertFalse(res.ok)
        self.assertNotIn("WinError", res.message)
        self.assertIn("error", res.details)
        self.assertIn("WinError", res.details["error"])


class TestMemoryStoreAndLearning(unittest.TestCase):
    def test_json_and_sqlite_persist_across_brain_instances(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_launcher = MagicMock()
            app_launcher.open_app.return_value = ActionResult(
                True, "¡Listo! Abriendo Minecraft.", "open_app"
            )
            browser = MagicMock()
            browser.open_url.return_value = ActionResult(
                True, "Abriendo YouTube.", "open_url"
            )

            store1 = JarvisMemoryStore(tmpdir)
            brain1 = CommandBrain(
                AssistantConfig(),
                app_launcher=app_launcher,
                browser_controller=browser,
                memory_store=store1,
            )

            # Enseñar frase y recordar hecho
            res_learn = brain1.handle("cuando te diga modo gamer abre Minecraft")
            self.assertTrue(res_learn.ok)
            self.assertEqual(res_learn.action, "learn_phrase")

            res_fact = brain1.handle("recuerda que mi carpeta de mods está en D:\\Mods")
            self.assertTrue(res_fact.ok)
            self.assertEqual(res_fact.action, "remember_fact")

            # Verificar archivos físicos en tmpdir
            self.assertTrue(store1.memory_file.exists())
            self.assertTrue(store1.history_db.exists())

            # Nueva instancia de CommandBrain sobre el mismo directorio
            store2 = JarvisMemoryStore(tmpdir)
            brain2 = CommandBrain(
                AssistantConfig(),
                app_launcher=app_launcher,
                browser_controller=browser,
                memory_store=store2,
            )

            # Historial SQLite precargado en brain2.history
            self.assertGreaterEqual(len(brain2.history), 4)

            # Usar la frase aprendida
            res_use = brain2.handle("Jarvis modo gamer")
            self.assertTrue(res_use.ok)
            app_launcher.open_app.assert_called_with("Minecraft")

            # Consultar memoria
            res_recall = brain2.handle("qué recuerdas")
            self.assertTrue(res_recall.ok)
            self.assertIn("modo gamer", res_recall.message)
            self.assertIn("D:\\Mods", res_recall.message)

            # get_context_summary incluye memoria aprendida
            ctx = brain2.get_context_summary()
            self.assertIn("memory", ctx)
            self.assertIn("modo gamer", ctx["memory"]["learned_phrases"])
            self.assertIn("mi carpeta de mods está en D:\\Mods", ctx["memory"]["remembered_facts"])

            # Olvidar frase y hecho
            res_forget_phrase = brain2.handle("olvida modo gamer")
            self.assertTrue(res_forget_phrase.ok)
            res_forget_fact = brain2.handle("olvida carpeta de mods")
            self.assertTrue(res_forget_fact.ok)
            self.assertEqual(store2.get_summary()["phrases_count"], 0)
            self.assertEqual(store2.get_summary()["facts_count"], 0)

    def test_auto_learn_from_correction(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_launcher = MagicMock()
            app_launcher.open_app.side_effect = [
                ActionResult(False, "No encontré maincra", "open_app", {"suggestions": ["Minecraft"]}),
                ActionResult(True, "¡Listo! Abriendo Minecraft.", "open_app"),
                ActionResult(True, "¡Listo! Abriendo Minecraft.", "open_app"),
            ]
            store = JarvisMemoryStore(tmpdir)
            brain = CommandBrain(
                AssistantConfig(),
                app_launcher=app_launcher,
                memory_store=store,
            )

            # 1) Turno que falla
            res_fail = brain.handle("abre maincra")
            self.assertFalse(res_fail.ok)

            # 2) Usuario corrige -> se aprende automáticamente
            res_corr = brain.handle("no, quise decir abre Minecraft")
            self.assertTrue(res_corr.ok)
            self.assertIn("Aprendí", res_corr.message)
            self.assertEqual(store.get_summary()["phrases_count"], 1)

            # 3) Al volver a decir la frase anterior, ya ejecuta Minecraft directo
            res_repeat = brain.handle("abre maincra")
            self.assertTrue(res_repeat.ok)
            self.assertEqual(app_launcher.open_app.call_count, 3)

    def test_switch_open_tab_does_not_fall_back_to_google_search(self) -> None:
        browser_controller = MagicMock()
        browser_controller.switch_tab.return_value = ActionResult(
            True, "¡Listo! Cambié a la pestaña abierta en Opera GX.", "switch_tab"
        )
        brain = CommandBrain(AssistantConfig(), browser_controller=browser_controller)

        intent_open = brain.parse_intent("Andá a la pestaña que ya está abierta dentro de ópera")
        self.assertEqual(intent_open.kind, "browser_action")
        self.assertEqual(intent_open.target, "switch_tab")
        self.assertEqual(intent_open.browser, "opera")

        intent_title = brain.parse_intent("cambia a la pestaña de YouTube en Opera GX")
        self.assertEqual(intent_title.kind, "browser_action")
        self.assertEqual(intent_title.target, "switch_tab")
        self.assertEqual(intent_title.query, "youtube")
        self.assertEqual(intent_title.browser, "opera_gx")

        intent_num = brain.parse_intent("ve a la pestaña 2")
        self.assertEqual(intent_num.kind, "browser_action")
        self.assertEqual(intent_num.target, "switch_tab")
        self.assertEqual(intent_num.index, 2)

        res = brain.handle("Andá a la pestaña que ya está abierta dentro de ópera")
        self.assertTrue(res.ok)
        browser_controller.open_url.assert_not_called()
        browser_controller.switch_tab.assert_called_once_with(
            tab_query="", browser_name="opera", index=0
        )

        browser_controller.reset_mock()
        intent_yt = brain.parse_intent("Andá a YouTube que ya está abierto en el ópera")
        self.assertEqual(intent_yt.kind, "browser_action")
        self.assertEqual(intent_yt.target, "switch_tab")
        self.assertEqual(intent_yt.query, "youtube")
        self.assertEqual(intent_yt.browser, "opera")
        res_yt = brain.handle("Andá a YouTube que ya está abierto en el ópera")
        self.assertTrue(res_yt.ok)
        browser_controller.open_url.assert_not_called()
        browser_controller.switch_tab.assert_called_once_with(
            tab_query="youtube", browser_name="opera", index=0
        )

    def test_memory_store_closes_sqlite_connection_on_init_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            store = JarvisMemoryStore(tmpdir)
            fake_conn = MagicMock()
            fake_conn.execute.side_effect = RuntimeError("sqlite init error")
            with patch("asistente_voz.memory_store.sqlite3.connect", return_value=fake_conn):
                with self.assertRaises(RuntimeError):
                    store._connect()
            fake_conn.close.assert_called_once()
            self.assertFalse(store._db_initialized)


if __name__ == "__main__":
    unittest.main()
