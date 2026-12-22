from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from asistente_voz import voice_elevenlabs


class _Response:
    def __init__(self, payload: bytes) -> None:
        self.payload = payload

    def __enter__(self) -> _Response:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def read(self) -> bytes:
        return self.payload


class TestElevenLabsClient(unittest.TestCase):
    def test_test_api_key_gets_models_without_generating_speech(self) -> None:
        with patch.object(
            voice_elevenlabs,
            "urlopen",
            return_value=_Response(b'[{"model_id":"eleven_multilingual_v2"}]'),
        ) as open_url:
            voice_elevenlabs.test_api_key("secret")
        request = open_url.call_args.args[0]
        self.assertEqual(request.method, "GET")
        self.assertIn("/models", request.full_url)
        self.assertEqual(request.get_header("Xi-api-key"), "secret")

    def test_clone_upload_has_audio_name_and_api_key(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            audio = Path(folder) / "sample.wav"
            audio.write_bytes(b"wave bytes")
            with patch.object(
                voice_elevenlabs,
                "urlopen",
                return_value=_Response(b'{"voice_id":"voice-123"}'),
            ) as open_url:
                voice_id = voice_elevenlabs.create_voice_clone(audio, "Valelyk", "secret")

        request = open_url.call_args.args[0]
        self.assertEqual(voice_id, "voice-123")
        self.assertIn("/voices/add", request.full_url)
        self.assertIn("Valelyk", request.data.decode("latin-1"))
        self.assertIn(b'name="files"', request.data)
        self.assertIn(b'name="remove_background_noise"', request.data)
        self.assertEqual(request.get_header("Xi-api-key"), "secret")

    def test_synthesize_posts_text_and_returns_audio(self) -> None:
        audio = b"mock-mp3"
        with patch.object(
            voice_elevenlabs, "urlopen", return_value=_Response(audio)
        ) as open_url:
            result = voice_elevenlabs.synthesize("Hola", "voice-123", "secret")

        request = open_url.call_args.args[0]
        self.assertEqual(result, audio)
        self.assertIn("/text-to-speech/voice-123", request.full_url)
        self.assertNotIn("optimize_streaming_latency", request.full_url)
        payload = json.loads(request.data)
        self.assertEqual(payload["text"], "Hola")
        self.assertEqual(payload["model_id"], "eleven_multilingual_v2")
        self.assertEqual(payload["voice_settings"]["similarity_boost"], 0.85)
        self.assertEqual(payload["voice_settings"]["style"], 0.45)
        self.assertEqual(request.get_header("Xi-api-key"), "secret")

    def test_synthesize_accepts_custom_style_for_energy(self) -> None:
        with patch.object(
            voice_elevenlabs, "urlopen", return_value=_Response(b"mock-mp3")
        ) as open_url:
            voice_elevenlabs.synthesize("Hola", "voice-123", "secret", style=0.65)
        payload = json.loads(open_url.call_args.args[0].data)
        self.assertEqual(payload["voice_settings"]["style"], 0.65)
        self.assertEqual(payload["voice_settings"]["similarity_boost"], 0.85)


if __name__ == "__main__":
    unittest.main()
