from __future__ import annotations

import base64
import io
import json
import os
import threading
import unittest
import urllib.error
from unittest.mock import MagicMock, patch

from PIL import Image

from asistente_voz.config import AssistantConfig
from asistente_voz.deepseek_client import CloudAIClient
from asistente_voz.screen_vision import (
    analyze_screen,
    capture_active_window_base64,
    capture_screen_base64,
)
from asistente_voz.streaming_bridge import (
    SentenceStreamBuffer,
    parse_gemini_sse_lines,
    parse_openai_sse_lines,
    stream_gemini_chat,
    stream_openai_compat_chat,
    stream_to_tts,
)
from asistente_voz.voice_tts import VoiceSpeaker


class _FakeHTTPResponse:
    """Respuesta HTTP mínima compatible con `with urllib.request.urlopen(...)`."""

    def __init__(self, body: bytes | list[bytes]) -> None:
        if isinstance(body, list):
            self._lines = list(body)
            self._raw = b"".join(body)
        else:
            self._raw = body
            self._lines = body.splitlines(keepends=True)

    def read(self) -> bytes:
        return self._raw

    def __iter__(self):
        return iter(self._lines)

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False


class TestScreenCapture(unittest.TestCase):
    def test_capture_full_screen_resizes_and_encodes_jpeg(self) -> None:
        fake_img = Image.new("RGBA", (2560, 1440), color=(10, 20, 30, 255))
        with patch("PIL.ImageGrab.grab", return_value=fake_img) as mock_grab:
            b64 = capture_screen_base64(max_width=1280, fmt="JPEG", quality=80)

        mock_grab.assert_called_once_with()
        raw = base64.b64decode(b64)
        decoded = Image.open(io.BytesIO(raw))
        self.assertEqual(decoded.format, "JPEG")
        self.assertEqual(decoded.size, (1280, 720))

    def test_capture_no_upscale_and_png_format(self) -> None:
        fake_img = Image.new("RGB", (640, 480), color=(255, 0, 0))
        with patch("PIL.ImageGrab.grab", return_value=fake_img):
            b64 = capture_screen_base64(max_width=1280, fmt="PNG")

        raw = base64.b64decode(b64)
        decoded = Image.open(io.BytesIO(raw))
        self.assertEqual(decoded.format, "PNG")
        self.assertEqual(decoded.size, (640, 480))
        self.assertTrue(b64.startswith("iVBORw0KGgo"))

    def test_capture_active_window_uses_bbox(self) -> None:
        fake_img = Image.new("RGB", (800, 600), color=(0, 128, 0))
        with (
            patch("asistente_voz.screen_vision.get_active_window_bbox", return_value=(100, 50, 900, 650)),
            patch("PIL.ImageGrab.grab", return_value=fake_img) as mock_grab,
        ):
            b64 = capture_active_window_base64(max_width=1280, fmt="JPEG")

        mock_grab.assert_called_once_with(bbox=(100, 50, 900, 650))
        self.assertTrue(b64.startswith("/9j/"))

    def test_capture_active_window_falls_back_to_fullscreen_when_bbox_none(self) -> None:
        fake_img = Image.new("RGB", (500, 400), color=(0, 0, 255))
        with (
            patch("asistente_voz.screen_vision.get_active_window_bbox", return_value=None),
            patch("PIL.ImageGrab.grab", return_value=fake_img) as mock_grab,
        ):
            b64 = capture_screen_base64(active_window=True)

        mock_grab.assert_called_once_with()
        self.assertTrue(len(b64) > 20)


class TestAnalyzeScreen(unittest.TestCase):
    def test_permission_denied_by_default(self) -> None:
        cfg = AssistantConfig(ai_provider="gemini", ai_api_key="test-key")
        ok, msg = analyze_screen(cfg, "¿Qué ves?", image_b64="dummy")
        self.assertFalse(ok)
        self.assertIn("screen_vision", msg)
        self.assertIn("desactivado", msg.lower())

    def test_permission_denied_when_explicitly_false(self) -> None:
        cfg = AssistantConfig(
            ai_provider="gemini",
            ai_api_key="test-key",
            permissions={"screen_vision": False},
        )
        ok, msg = analyze_screen(cfg, "¿Qué ves?", image_b64="dummy")
        self.assertFalse(ok)
        self.assertIn("permiso", msg.lower())

    def test_gemini_payload_and_response(self) -> None:
        cfg = AssistantConfig(
            ai_provider="gemini",
            ai_model="gemini-3.5-flash-lite",
            ai_base_url="https://generativelanguage.googleapis.com/v1beta/openai",
            gemini_api_key="gem-secret-key",
            permissions={"screen_vision": True},
        )
        fake_resp = _FakeHTTPResponse(
            json.dumps(
                {
                    "candidates": [
                        {
                            "content": {
                                "parts": [{"text": "Veo un editor de código con Python abierto."}]
                            }
                        }
                    ]
                }
            ).encode("utf-8")
        )
        captured_req: dict[str, object] = {}

        def _fake_urlopen(req, timeout=None):
            captured_req["url"] = req.full_url
            captured_req["headers"] = dict(req.header_items())
            captured_req["body"] = json.loads(req.data.decode("utf-8"))
            captured_req["timeout"] = timeout
            return fake_resp

        png_b64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
        with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
            ok, reply = analyze_screen(cfg, "¿Qué hay en pantalla?", image_b64=png_b64)

        self.assertTrue(ok)
        self.assertEqual(reply, "Veo un editor de código con Python abierto.")
        self.assertEqual(
            captured_req["url"],
            "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent",
        )
        headers_lower = {k.lower(): v for k, v in captured_req["headers"].items()}
        self.assertEqual(headers_lower["x-goog-api-key"], "gem-secret-key")
        body = captured_req["body"]
        parts = body["contents"][0]["parts"]
        self.assertEqual(parts[0]["text"], "¿Qué hay en pantalla?")
        self.assertEqual(parts[1]["inline_data"]["mime_type"], "image/png")
        self.assertEqual(parts[1]["inline_data"]["data"], png_b64)

    def test_openrouter_openai_compat_payload_and_response(self) -> None:
        cfg = AssistantConfig(
            ai_provider="openrouter",
            ai_api_key="or-key-123",
            ai_model="openrouter/free",
            ai_base_url="https://openrouter.ai/api/v1",
            permissions={"screen_vision": True},
        )
        fake_resp = _FakeHTTPResponse(
            json.dumps(
                {
                    "choices": [
                        {"message": {"content": "Aparece el navegador con una búsqueda."}}
                    ]
                }
            ).encode("utf-8")
        )
        captured_req: dict[str, object] = {}

        def _fake_urlopen(req, timeout=None):
            captured_req["url"] = req.full_url
            captured_req["headers"] = {k.lower(): v for k, v in req.header_items()}
            captured_req["body"] = json.loads(req.data.decode("utf-8"))
            return fake_resp

        jpeg_b64 = "/9j/4AAQSkZJRgABAQAAAQABAAD/"
        with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
            ok, reply = analyze_screen(cfg, "Resume la pantalla", image_b64=jpeg_b64)

        self.assertTrue(ok)
        self.assertEqual(reply, "Aparece el navegador con una búsqueda.")
        self.assertEqual(captured_req["url"], "https://openrouter.ai/api/v1/chat/completions")
        self.assertEqual(captured_req["headers"]["authorization"], "Bearer or-key-123")
        self.assertIn("http-referer", captured_req["headers"])
        user_content = captured_req["body"]["messages"][1]["content"]
        self.assertEqual(user_content[0]["text"], "Resume la pantalla")
        self.assertEqual(
            user_content[1]["image_url"]["url"],
            f"data:image/jpeg;base64,{jpeg_b64}",
        )

    def test_local_ollama_does_not_require_api_key(self) -> None:
        cfg = AssistantConfig(
            ai_provider="ollama",
            ai_api_key="",
            ai_model="llava:7b",
            ai_base_url="http://127.0.0.1:11434/v1",
            permissions={"screen_vision": True},
        )
        fake_resp = _FakeHTTPResponse(
            json.dumps({"choices": [{"message": {"content": "Escritorio de Windows."}}]}).encode("utf-8")
        )
        with patch("urllib.request.urlopen", return_value=fake_resp):
            ok, reply = analyze_screen(cfg, "Describe", image_b64="/9j/abc")

        self.assertTrue(ok)
        self.assertEqual(reply, "Escritorio de Windows.")

    def test_missing_api_key_returns_spanish_error(self) -> None:
        cfg = AssistantConfig(
            ai_provider="groq",
            ai_api_key="",
            permissions={"screen_vision": True},
        )
        with patch.dict(os.environ, {"GROQ_API_KEY": ""}, clear=False):
            ok, msg = analyze_screen(cfg, "Describe", image_b64="/9j/abc")

        self.assertFalse(ok)
        self.assertIn("clave API", msg)

    def test_deepseek_provider_reports_no_vision_support(self) -> None:
        cfg = AssistantConfig(
            ai_provider="deepseek",
            ai_api_key="ds-key",
            permissions={"screen_vision": True},
        )
        ok, msg = analyze_screen(cfg, "Describe", image_b64="/9j/abc")
        self.assertFalse(ok)
        self.assertIn("no soporta", msg.lower())

    def test_http_400_unsupported_vision_model_returns_spanish_message(self) -> None:
        cfg = AssistantConfig(
            ai_provider="groq",
            ai_api_key="gsk-test",
            ai_model="openai/gpt-oss-20b",
            permissions={"screen_vision": True},
        )
        http_err = urllib.error.HTTPError(
            url="https://api.groq.com/openai/v1/chat/completions",
            code=400,
            msg="Bad Request",
            hdrs=None,
            fp=io.BytesIO(b'{"error": {"message": "Model does not support image_url / vision inputs"}}'),
        )
        with patch("urllib.request.urlopen", side_effect=http_err):
            ok, msg = analyze_screen(cfg, "Describe", image_b64="/9j/abc")

        self.assertFalse(ok)
        self.assertIn("no soporta visión", msg.lower())

    def test_analyze_screen_triggers_capture_when_image_not_provided(self) -> None:
        cfg = AssistantConfig(
            ai_provider="ollama",
            ai_model="llava",
            permissions={"screen_vision": True},
        )
        fake_resp = _FakeHTTPResponse(
            json.dumps({"choices": [{"message": {"content": "Todo bien."}}]}).encode("utf-8")
        )
        with (
            patch("asistente_voz.screen_vision.capture_screen_base64", return_value="/9j/captured") as mock_cap,
            patch("urllib.request.urlopen", return_value=fake_resp),
        ):
            ok, reply = analyze_screen(cfg, "Mira esto", check_permission=False, active_window=True)

        self.assertTrue(ok)
        self.assertEqual(reply, "Todo bien.")
        mock_cap.assert_called_once_with(active_window=True)


class TestSentenceStreamBuffer(unittest.TestCase):
    def test_basic_spanish_sentence_boundaries(self) -> None:
        buf = SentenceStreamBuffer()
        out: list[str] = []
        for chunk in ["¡Hola! ", "¿Cómo estás? ", "Todo bien; ", "seguimos adelante.\n", "Última línea"]:
            out.extend(buf.feed(chunk))
        out.extend(buf.finish())

        self.assertEqual(
            out,
            [
                "¡Hola!",
                "¿Cómo estás?",
                "Todo bien;",
                "seguimos adelante.",
                "Última línea",
            ],
        )

    def test_no_false_split_on_numbers_and_decimals(self) -> None:
        buf = SentenceStreamBuffer()
        out: list[str] = []
        # Simula streaming justo en el punto decimal "1." + "5"
        for chunk in ["El resultado es 1.", "5 grados y la versión 2.0.", "1 funciona. ", "Listo"]:
            out.extend(buf.feed(chunk))
        out.extend(buf.finish())

        self.assertEqual(
            out,
            [
                "El resultado es 1.5 grados y la versión 2.0.1 funciona.",
                "Listo",
            ],
        )

    def test_no_false_split_on_spanish_abbreviations(self) -> None:
        buf = SentenceStreamBuffer()
        out: list[str] = []
        text = "El Sr. García y la Dra. López trajeron libros, lápices, etc. para el Prof. Ruiz. Luego salieron."
        # Alimentar en pequeños trozos
        for i in range(0, len(text), 5):
            out.extend(buf.feed(text[i : i + 5]))
        out.extend(buf.finish())

        self.assertEqual(
            out,
            [
                "El Sr. García y la Dra. López trajeron libros, lápices, etc. para el Prof. Ruiz.",
                "Luego salieron.",
            ],
        )

    def test_no_false_split_on_initials_and_urls(self) -> None:
        buf = SentenceStreamBuffer()
        out = buf.feed("J. K. Rowling publicó en ejemplo.com hoy. Gracias.")
        out.extend(buf.finish())

        self.assertEqual(
            out,
            [
                "J. K. Rowling publicó en ejemplo.com hoy.",
                "Gracias.",
            ],
        )

    def test_ellipsis_and_closing_quotes(self) -> None:
        buf = SentenceStreamBuffer()
        out = buf.feed('Espera... Dijo "listo." Ahora sí!')
        out.extend(buf.finish())

        self.assertEqual(
            out,
            [
                "Espera...",
                'Dijo "listo."',
                "Ahora sí!",
            ],
        )

    def test_finish_flushes_and_clears_buffer(self) -> None:
        buf = SentenceStreamBuffer()
        self.assertEqual(buf.feed("Sin punto final"), [])
        self.assertEqual(buf.finish(), ["Sin punto final"])
        self.assertEqual(buf.finish(), [])


class TestSSEStreaming(unittest.TestCase):
    def test_parse_openai_sse_lines(self) -> None:
        raw_lines = [
            b": keep-alive\n",
            b"\n",
            b'data: {"choices":[{"delta":{"role":"assistant"}}]}\n',
            b'data: {"choices":[{"delta":{"content":"Hola "}}]}\n',
            b'data: {"choices":[{"delta":{"content":"mundo."}}]}\n',
            b"data: not-valid-json\n",
            b"data: [DONE]\n",
            b'data: {"choices":[{"delta":{"content":"Ignorado tras DONE"}}]}\n',
        ]
        deltas = list(parse_openai_sse_lines(raw_lines))
        self.assertEqual(deltas, ["Hola ", "mundo."])

    def test_stream_openai_compat_chat_sets_stream_true(self) -> None:
        fake_resp = _FakeHTTPResponse(
            [
                b'data: {"choices":[{"delta":{"content":"Uno. "}}]}\n',
                b'data: {"choices":[{"delta":{"content":"Dos."}}]}\n',
                b"data: [DONE]\n",
            ]
        )
        captured: dict[str, object] = {}

        def _fake_urlopen(req, timeout=None):
            captured["url"] = req.full_url
            captured["payload"] = json.loads(req.data.decode("utf-8"))
            captured["headers"] = {k.lower(): v for k, v in req.header_items()}
            return fake_resp

        with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
            chunks = list(
                stream_openai_compat_chat(
                    "https://api.groq.com/openai/v1/chat/completions",
                    {"model": "openai/gpt-oss-20b", "messages": [{"role": "user", "content": "Hola"}]},
                    headers={"Authorization": "Bearer test"},
                )
            )

        self.assertEqual(chunks, ["Uno. ", "Dos."])
        self.assertTrue(captured["payload"]["stream"])
        self.assertEqual(captured["headers"]["accept"], "text/event-stream")

    def test_stream_gemini_chat_normalizes_url_and_parses_sse(self) -> None:
        fake_resp = _FakeHTTPResponse(
            [
                b'data: {"candidates":[{"content":{"parts":[{"text":"Hola "}]}}]}\n',
                b"\n",
                b'data: {"candidates":[{"content":{"parts":[{"text":"desde Gemini."}]}}]}\n',
            ]
        )
        captured: dict[str, object] = {}

        def _fake_urlopen(req, timeout=None):
            captured["url"] = req.full_url
            captured["payload"] = json.loads(req.data.decode("utf-8"))
            captured["headers"] = {k.lower(): v for k, v in req.header_items()}
            return fake_resp

        with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
            chunks = list(
                stream_gemini_chat(
                    model="gemini-3.5-flash-lite",
                    api_key="gem-key",
                    contents=[{"role": "user", "parts": [{"text": "Saluda"}]}],
                    system_instruction="Sé breve.",
                    base_url="https://generativelanguage.googleapis.com/v1beta/openai",
                )
            )

        self.assertEqual(chunks, ["Hola ", "desde Gemini."])
        self.assertEqual(
            captured["url"],
            "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:streamGenerateContent?alt=sse",
        )
        self.assertEqual(captured["headers"]["x-goog-api-key"], "gem-key")
        self.assertEqual(
            captured["payload"]["systemInstruction"],
            {"parts": [{"text": "Sé breve."}]},
        )

    def test_parse_gemini_sse_respects_cancel_event(self) -> None:
        cancel = threading.Event()
        lines = [
            b'data: {"candidates":[{"content":{"parts":[{"text":"Primero"}]}}]}\n',
            b'data: {"candidates":[{"content":{"parts":[{"text":"Segundo"}]}}]}\n',
        ]
        gen = parse_gemini_sse_lines(lines, cancel_event=cancel)
        first = next(gen)
        cancel.set()
        rest = list(gen)
        self.assertEqual(first, "Primero")
        self.assertEqual(rest, [])


class TestStreamToTTS(unittest.TestCase):
    def test_streams_sentences_immediately_and_notifies_deltas(self) -> None:
        events: list[tuple[str, str]] = []
        spoken: list[str] = []
        deltas: list[str] = []

        def on_delta(chunk: str) -> None:
            deltas.append(chunk)
            events.append(("delta", chunk))

        def speak(sentence: str) -> None:
            spoken.append(sentence)
            events.append(("speak", sentence))

        chunks = ["Hola ", "amigo. ", "¿Todo ", "bien? ", "Adiós"]
        full = stream_to_tts(chunks, speak_callback=speak, on_delta=on_delta)

        self.assertEqual(full, "Hola amigo. ¿Todo bien? Adiós")
        self.assertEqual(deltas, chunks)
        self.assertEqual(spoken, ["Hola amigo.", "¿Todo bien?", "Adiós"])
        # Verifica que la primera oración se habló ANTES de recibir el último delta.
        first_speak_idx = events.index(("speak", "Hola amigo."))
        last_delta_idx = events.index(("delta", "Adiós"))
        self.assertLess(first_speak_idx, last_delta_idx)

    def test_cancel_event_stops_stream_and_skips_flush(self) -> None:
        cancel = threading.Event()
        spoken: list[str] = []
        deltas: list[str] = []

        def speak(sentence: str) -> None:
            spoken.append(sentence)
            cancel.set()

        chunks = ["Primera oración. ", "Segunda oración. ", "Tercera sin punto"]
        full = stream_to_tts(
            chunks,
            speak_callback=speak,
            on_delta=deltas.append,
            cancel_event=cancel,
        )

        self.assertEqual(spoken, ["Primera oración."])
        self.assertEqual(deltas, ["Primera oración. "])
        self.assertEqual(full, "Primera oración. ")

    def test_already_cancelled_does_nothing(self) -> None:
        cancel = threading.Event()
        cancel.set()
        speak = MagicMock()
        on_delta = MagicMock()

        full = stream_to_tts(["Hola."], speak_callback=speak, on_delta=on_delta, cancel_event=cancel)
        self.assertEqual(full, "")
        speak.assert_not_called()
        on_delta.assert_not_called()

    def test_on_delta_exception_does_not_break_tts(self) -> None:
        spoken: list[str] = []

        def broken_delta(_chunk: str) -> None:
            raise RuntimeError("UI closed")

        full = stream_to_tts(
            ["Hola mundo. ", "Seguimos."],
            speak_callback=spoken.append,
            on_delta=broken_delta,
        )
        self.assertEqual(full, "Hola mundo. Seguimos.")
        self.assertEqual(spoken, ["Hola mundo.", "Seguimos."])


class TestCloudAIClientPhase2(unittest.TestCase):
    def test_ask_text_simple_openai_compat_success(self) -> None:
        cfg = AssistantConfig(
            ai_enabled=True,
            ai_provider="groq",
            ai_api_key="gsk-test",
            ai_model="openai/gpt-oss-20b",
        )
        client = CloudAIClient(cfg)
        fake_resp = _FakeHTTPResponse(
            json.dumps(
                {"choices": [{"message": {"content": "Resumen breve del texto."}}]}
            ).encode("utf-8")
        )
        captured: dict[str, object] = {}

        def _fake_urlopen(req, timeout=None):
            captured["payload"] = json.loads(req.data.decode("utf-8"))
            return fake_resp

        with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
            ok, text = client.ask_text_simple("Resume esto", system_prompt="Sé conciso.")

        self.assertTrue(ok)
        self.assertEqual(text, "Resumen breve del texto.")
        self.assertEqual(captured["payload"]["messages"][0]["content"], "Sé conciso.")
        self.assertEqual(captured["payload"]["messages"][1]["content"], "Resume esto")

    def test_ask_text_simple_disabled_and_missing_key(self) -> None:
        cfg_disabled = AssistantConfig(ai_enabled=False, ai_provider="groq", ai_api_key="k")
        ok, msg = CloudAIClient(cfg_disabled).ask_text_simple("Hola")
        self.assertFalse(ok)
        self.assertIn("desactivada", msg.lower())

        cfg_no_key = AssistantConfig(ai_enabled=True, ai_provider="groq", ai_api_key="")
        with patch.dict(os.environ, {"GROQ_API_KEY": ""}, clear=False):
            ok2, msg2 = CloudAIClient(cfg_no_key).ask_text_simple("Hola")
        self.assertFalse(ok2)
        self.assertIn("clave api", msg2.lower())

    def test_stream_reply_gemini_sse(self) -> None:
        cfg = AssistantConfig(
            ai_enabled=True,
            ai_provider="gemini",
            ai_model="gemini-3.5-flash-lite",
            gemini_api_key="gem-key",
        )
        client = CloudAIClient(cfg)
        fake_resp = _FakeHTTPResponse(
            [
                b'data: {"candidates":[{"content":{"parts":[{"text":"Hola "}]}}]}\n',
                b'data: {"candidates":[{"content":{"parts":[{"text":"mundo."}]}}]}\n',
            ]
        )
        deltas: list[str] = []
        with patch("urllib.request.urlopen", return_value=fake_resp):
            chunks = list(
                client.stream_reply(
                    "Saluda",
                    history=[{"role": "user", "content": "Ey"}, {"role": "assistant", "content": "Dime"}],
                    on_delta=deltas.append,
                )
            )

        self.assertEqual(chunks, ["Hola ", "mundo."])
        self.assertEqual(deltas, ["Hola ", "mundo."])

    def test_stream_reply_openai_compat_falls_back_to_sync_on_sse_error(self) -> None:
        cfg = AssistantConfig(
            ai_enabled=True,
            ai_provider="openrouter",
            ai_api_key="or-key",
            ai_model="openrouter/free",
        )
        client = CloudAIClient(cfg)
        sync_resp = _FakeHTTPResponse(
            json.dumps(
                {"choices": [{"message": {"content": "Respuesta por respaldo síncrono."}}]}
            ).encode("utf-8")
        )
        with (
            patch(
                "asistente_voz.deepseek_client.stream_openai_compat_chat",
                side_effect=urllib.error.URLError("SSE no soportado"),
            ),
            patch("urllib.request.urlopen", return_value=sync_resp),
        ):
            chunks = list(client.stream_reply("Hola"))

        self.assertEqual(chunks, ["Respuesta por respaldo síncrono."])

    def test_stream_reply_respects_cancel_event(self) -> None:
        cfg = AssistantConfig(
            ai_enabled=True,
            ai_provider="groq",
            ai_api_key="gsk-key",
        )
        client = CloudAIClient(cfg)
        cancel = threading.Event()
        fake_resp = _FakeHTTPResponse(
            [
                b'data: {"choices":[{"delta":{"content":"Uno. "}}]}\n',
                b'data: {"choices":[{"delta":{"content":"Dos."}}]}\n',
            ]
        )
        with patch("urllib.request.urlopen", return_value=fake_resp):
            gen = client.stream_reply("Cuenta", cancel_event=cancel)
            first = next(gen)
            cancel.set()
            rest = list(gen)

        self.assertEqual(first, "Uno. ")
        self.assertEqual(rest, [])


class TestVoiceTTSSentenceStreaming(unittest.TestCase):
    def test_speak_sentences_streaming_queues_sentences_and_records_spoken(self) -> None:
        cfg = AssistantConfig(tts_engine="sapi")
        speaker = VoiceSpeaker(cfg)
        spoken: list[str] = []
        deltas: list[str] = []

        def fake_sync(sentence: str, cancel_event=None) -> bool:
            spoken.append(sentence)
            return True

        with patch.object(speaker, "speak_sentence_sync", side_effect=fake_sync):
            full = speaker.speak_sentences_streaming(
                ["Hola ", "Jarvis. ", "¿Todo ", "listo? ", "Perfecto"],
                on_delta=deltas.append,
            )

        self.assertEqual(full, "Hola Jarvis. ¿Todo listo? Perfecto")
        self.assertEqual(deltas, ["Hola ", "Jarvis. ", "¿Todo ", "listo? ", "Perfecto"])
        self.assertEqual(spoken, ["Hola Jarvis.", "¿Todo listo?", "Perfecto"])
        last_text, last_ts = speaker.get_last_spoken()
        self.assertEqual(last_text, "Hola Jarvis. ¿Todo listo? Perfecto")
        self.assertGreater(last_ts, 0.0)
        self.assertFalse(speaker.is_speaking())

    def test_speak_sentences_streaming_honors_cancel_event(self) -> None:
        cfg = AssistantConfig(tts_engine="sapi")
        speaker = VoiceSpeaker(cfg)
        cancel = threading.Event()
        spoken: list[str] = []

        def chunk_gen():
            yield "Primera frase. "
            cancel.set()
            yield "Segunda frase. "

        def fake_sync(sentence: str, cancel_event=None) -> bool:
            if cancel_event is not None and cancel_event.is_set():
                return False
            spoken.append(sentence)
            return True

        with patch.object(speaker, "speak_sentence_sync", side_effect=fake_sync):
            full = speaker.speak_sentences_streaming(chunk_gen(), cancel_event=cancel)

        self.assertEqual(full, "Primera frase. ")
        self.assertNotIn("Segunda frase.", spoken)

    def test_speak_sentences_streaming_honors_stop(self) -> None:
        cfg = AssistantConfig(tts_engine="sapi")
        speaker = VoiceSpeaker(cfg)
        started_speaking = threading.Event()
        spoken: list[str] = []

        def fake_sync(sentence: str, cancel_event=None) -> bool:
            spoken.append(sentence)
            started_speaking.set()
            if cancel_event is not None:
                cancel_event.wait(0.5)
            return False

        def chunk_gen():
            yield "Oración larga uno. "
            started_speaking.wait(timeout=1.0)
            speaker.stop()
            yield "Oración dos que no debe sonar. "

        with patch.object(speaker, "speak_sentence_sync", side_effect=fake_sync):
            speaker.speak_sentences_streaming(chunk_gen())

        self.assertEqual(spoken, ["Oración larga uno."])
        self.assertFalse(speaker.is_speaking())

    def test_speak_sentences_streaming_off_mode_still_streams_deltas(self) -> None:
        cfg = AssistantConfig(tts_engine="off")
        speaker = VoiceSpeaker(cfg)
        deltas: list[str] = []

        with patch.object(speaker, "speak_sentence_sync") as mock_sync:
            full = speaker.speak_sentences_streaming(
                ["Silencio ", "activo."],
                on_delta=deltas.append,
            )

        self.assertEqual(full, "Silencio activo.")
        self.assertEqual(deltas, ["Silencio ", "activo."])
        mock_sync.assert_not_called()


if __name__ == "__main__":
    unittest.main()
