"""Phase 2 cross-module integration tests (all headless & mocked)."""

from __future__ import annotations

import io
import json
import subprocess
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from asistente_voz.clipboard_tools import ClipboardAssistant
from asistente_voz.config import AssistantConfig
from asistente_voz.dictation_mode import DictationSession
from asistente_voz.intent_extensions import (
    ExtendedCommandRouter,
    parse_extended_intent,
)
from asistente_voz.local_stt import LocalSTTEngine, parse_whisper_cpp_output
from asistente_voz.screen_vision import analyze_screen
from asistente_voz.streaming_bridge import SentenceStreamBuffer, stream_to_tts
from asistente_voz.timers_pomodoro import TimerManager
from asistente_voz.tray_hud import FloatingMiniHUD
from asistente_voz.updater import check_for_updates


class Phase2CrossModuleIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.clip_store = {"text": "Este es un texto de prueba con errores."}
        self.clipboard = ClipboardAssistant(
            get_fn=lambda: self.clip_store["text"],
            set_fn=lambda v: (self.clip_store.__setitem__("text", v) or True),
        )
        self.timer_notifications: list[tuple[str, str]] = []
        self.timer_manager = TimerManager(
            on_notify=lambda t, m: self.timer_notifications.append((t, m)),
            notify_windows=False,
            now_provider=lambda: datetime(2026, 6, 1, 10, 0, 0),
        )
        self.typed_entries: list[tuple[str, bool]] = []
        self.dictation = DictationSession(
            typer=lambda text, enter: (
                self.typed_entries.append((text, enter)) or (True, "Texto escrito.")
            )
        )
        self.hud_events: list[str] = []
        self.config = AssistantConfig()
        self.config.permissions["screen_vision"] = False
        self.config.permissions["system_controls"] = True
        self.config.permissions["web_search"] = True

    def tearDown(self) -> None:
        self.timer_manager.shutdown()

    def _make_router(self, **overrides: object) -> ExtendedCommandRouter:
        kwargs: dict[str, object] = {
            "screen_vision_fn": lambda prompt: analyze_screen(
                self.config, prompt=prompt, image_b64="iVBORw0KGgoAAAANSUhEUg=="
            ),
            "clipboard_assistant": self.clipboard,
            "timer_manager": self.timer_manager,
            "dictation_session": self.dictation,
            "updater_fn": lambda: check_for_updates(current_version="5.0.0"),
            "hud_callback": lambda action: self.hud_events.append(action),
            "ai_text_callback": lambda prompt: f"IA:{prompt.splitlines()[0]}",
            "config": self.config,
            "type_text_fn": lambda text, enter=False: (
                self.typed_entries.append((text, enter)) or (True, "Texto escrito.")
            ),
        }
        kwargs.update(overrides)
        return ExtendedCommandRouter(**kwargs)  # type: ignore[arg-type]

    def test_router_with_clipboard_assistant_end_to_end(self) -> None:
        router = self._make_router()

        read_res = router.handle_text("lee el portapapeles")
        self.assertIsNotNone(read_res)
        assert read_res is not None
        self.assertTrue(read_res.ok)
        self.assertIn("texto de prueba", read_res.message)

        tr_res = router.handle_text("traduce el portapapeles al inglés")
        self.assertIsNotNone(tr_res)
        assert tr_res is not None
        self.assertTrue(tr_res.ok)
        self.assertIn("inglés", tr_res.message)

    def test_router_with_timer_manager_and_pomodoro(self) -> None:
        router = self._make_router()

        t_res = router.handle_text("pon un temporizador de 15 minutos")
        self.assertIsNotNone(t_res)
        assert t_res is not None
        self.assertTrue(t_res.ok)
        self.assertEqual(len(self.timer_manager.list_active()), 1)

        p_res = router.handle_text("inicia pomodoro")
        self.assertIsNotNone(p_res)
        assert p_res is not None
        self.assertTrue(p_res.ok)
        self.assertEqual(len(self.timer_manager.list_active()), 2)

        list_res = router.handle_text("cuánto falta del temporizador")
        self.assertIsNotNone(list_res)
        assert list_res is not None
        self.assertTrue(list_res.ok)
        self.assertIn("Pomodoro", list_res.message)

        cancel_res = router.handle_text("cancela el temporizador")
        self.assertIsNotNone(cancel_res)
        assert cancel_res is not None
        self.assertTrue(cancel_res.ok)

    def test_router_with_dictation_session_flow(self) -> None:
        router = self._make_router()

        start_res = router.handle_text("modo dictado")
        self.assertIsNotNone(start_res)
        assert start_res is not None
        self.assertTrue(start_res.ok)
        self.assertTrue(self.dictation.active)

        ok, _ = self.dictation.handle_utterance("Hola mundo con ñ")
        self.assertTrue(ok)
        self.assertEqual(self.typed_entries[-1], ("Hola mundo con ñ ", False))

        ok, stop_msg = self.dictation.handle_utterance("terminar dictado")
        self.assertTrue(ok)
        self.assertFalse(self.dictation.active)
        self.assertIn("desactivado", stop_msg.lower())

        direct_res = router.handle_text("dicta ¡Buenos días!")
        self.assertIsNotNone(direct_res)
        assert direct_res is not None
        self.assertTrue(direct_res.ok)
        self.assertIn("Buenos días", self.typed_entries[-1][0])

    def test_router_with_screen_vision_permission_gate_and_gemini_response(self) -> None:
        router = self._make_router()

        # Denied when screen_vision permission is False
        denied = router.handle_text("qué ves en mi pantalla")
        self.assertIsNotNone(denied)
        assert denied is not None
        self.assertFalse(denied.ok)

        # Allowed when screen_vision permission is True
        self.config.permissions["screen_vision"] = True
        self.config.ai_provider = "gemini"
        self.config.ai_api_key = "fake-key"
        self.config.ai_model = "gemini-2.5-flash"

        gemini_body = {
            "candidates": [
                {
                    "content": {
                        "parts": [{"text": "Veo un editor de código con Python."}]
                    }
                }
            ]
        }
        fake_resp = mock.MagicMock()
        fake_resp.__enter__.return_value = io.BytesIO(
            json.dumps(gemini_body).encode("utf-8")
        )
        fake_resp.__exit__.return_value = False

        with mock.patch("urllib.request.urlopen", return_value=fake_resp):
            allowed = router.handle_text("mira mi pantalla")

        self.assertIsNotNone(allowed)
        assert allowed is not None
        self.assertTrue(allowed.ok)
        self.assertIn("editor de código", allowed.message)

    def test_router_with_updater_github_release(self) -> None:
        router = self._make_router()
        release_payload = {
            "tag_name": "v5.2.0",
            "html_url": "https://github.com/DanielOomg/Jarvis/releases/tag/v5.2.0",
            "body": "Mejoras de productividad.",
            "assets": [
                {
                    "name": "Jarvis-Setup.exe",
                    "browser_download_url": "https://example.com/Jarvis-Setup.exe",
                }
            ],
        }
        fake_resp = mock.MagicMock()
        fake_resp.__enter__.return_value = io.BytesIO(
            json.dumps(release_payload).encode("utf-8")
        )
        fake_resp.__exit__.return_value = False

        with mock.patch("urllib.request.urlopen", return_value=fake_resp):
            res = router.handle_text("busca actualizaciones")

        self.assertIsNotNone(res)
        assert res is not None
        self.assertTrue(res.ok)
        self.assertIn("5.2.0", res.message)

    def test_router_with_hud_and_headless_mini_hud(self) -> None:
        hud = FloatingMiniHUD(master=None)
        hud.set_state("thinking", "Analizando comando...")
        self.assertEqual(hud.state, "thinking")

        router = self._make_router()
        res = router.handle_text("abre el mini hud")
        self.assertIsNotNone(res)
        assert res is not None
        self.assertTrue(res.ok)
        self.assertEqual(self.hud_events, ["show_hud"])

    def test_sentence_stream_buffer_to_tts_pipeline(self) -> None:
        spoken: list[str] = []
        deltas: list[str] = []
        chunks = [
            "Hola Sr. ",
            "García, todo está listo. ",
            "¿En qué te ayudo hoy? ",
            "Dime cuando quieras.",
        ]
        buf = SentenceStreamBuffer()
        full = stream_to_tts(
            chunks,
            speak_callback=spoken.append,
            on_delta=deltas.append,
            buffer=buf,
        )
        self.assertEqual(len(spoken), 3)
        self.assertEqual(spoken[0], "Hola Sr. García, todo está listo.")
        self.assertEqual(spoken[1], "¿En qué te ayudo hoy?")
        self.assertEqual(spoken[2], "Dime cuando quieras.")
        self.assertIn("Sr. García", full)
        self.assertEqual(len(deltas), len(chunks))

    def test_local_stt_transcription_routes_into_extended_router(self) -> None:
        raw_stdout = (
            "whisper_init_from_file: loading model\n"
            "[00:00:00.000 --> 00:00:02.000] Pon un temporizador de 5 minutos\n"
        )
        parsed_text = parse_whisper_cpp_output(raw_stdout)
        self.assertEqual(parsed_text, "Pon un temporizador de 5 minutos")

        engine = LocalSTTEngine(
            backend="whisper_cpp",
            binary_path="C:\\fake\\whisper-cli.exe",
            model_path="C:\\fake\\ggml-small.bin",
        )
        fake_proc = subprocess.CompletedProcess(
            args=["whisper-cli.exe"], returncode=0, stdout=raw_stdout, stderr=""
        )
        with (
            mock.patch.object(Path, "is_file", return_value=True),
            mock.patch("asistente_voz.local_stt.subprocess.run", return_value=fake_proc),
        ):
            transcript = engine.transcribe_wav(Path("C:\\fake\\audio.wav"))

        intent = parse_extended_intent(transcript)
        self.assertIsNotNone(intent)
        assert intent is not None
        self.assertEqual(intent.kind, "timer_action")

        router = self._make_router()
        res = router.execute(intent)
        self.assertTrue(res.ok)
        self.assertEqual(len(self.timer_manager.list_active()), 1)


if __name__ == "__main__":
    unittest.main()
