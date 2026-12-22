from __future__ import annotations

import io
import json
import math
import struct
import tempfile
import threading
import time
import types
import unittest
import wave
from pathlib import Path
from unittest.mock import MagicMock, patch

from asistente_voz import config as app_config, voice_stt, voice_tts
from asistente_voz.config import AssistantConfig, load_config, resolve_voice_audio_path
from asistente_voz.voice_stt import (
    VoiceListener,
    extract_wake_command,
    is_echo_of_last_spoken,
    pcm16_to_wav_bytes,
    select_best_transcript,
)
from asistente_voz.voice_tts import POPULAR_SPANISH_VOICES, VoiceSpeaker


class _FakeArray:
    """Arreglo mínimo compatible con el subconjunto de NumPy usado por VoiceListener."""

    def __init__(self, values: list[int | float]) -> None:
        self._values = list(values)
        self.size = len(self._values)

    def astype(self, _dtype: object) -> _FakeArray:
        return _FakeArray([float(v) for v in self._values])

    def reshape(self, *_shape: int) -> _FakeArray:
        return _FakeArray(self._values)

    def mean(self) -> float:
        return sum(self._values) / len(self._values) if self._values else 0.0

    def __sub__(self, other: int | float | _FakeArray) -> _FakeArray:
        if isinstance(other, _FakeArray):
            return _FakeArray([a - b for a, b in zip(self._values, other._values)])
        return _FakeArray([v - other for v in self._values])

    def __mul__(self, other: int | float | _FakeArray) -> _FakeArray:
        if isinstance(other, _FakeArray):
            return _FakeArray([a * b for a, b in zip(self._values, other._values)])
        return _FakeArray([v * other for v in self._values])

    def __rmul__(self, other: int | float) -> _FakeArray:
        return self.__mul__(other)

    def __pow__(self, power: int | float) -> _FakeArray:
        return _FakeArray([v**power for v in self._values])

    def tobytes(self) -> bytes:
        return struct.pack(f"<{len(self._values)}h", *(int(v) for v in self._values))


class _FakeNumpy:
    int16 = "int16"
    float32 = "float32"

    @staticmethod
    def asarray(data: object, dtype: object = None) -> _FakeArray:
        if isinstance(data, _FakeArray):
            return data
        return _FakeArray(list(data))  # type: ignore[arg-type]

    @staticmethod
    def frombuffer(data: bytes, dtype: object = None) -> _FakeArray:
        count = len(data) // 2
        return _FakeArray(list(struct.unpack(f"<{count}h", data)))

    @staticmethod
    def mean(arr: _FakeArray) -> float:
        return sum(arr._values) / len(arr._values) if arr._values else 0.0

    @staticmethod
    def percentile(values: list[float], q: float) -> float:
        if not values:
            return 0.0
        ordered = sorted(values)
        pos = (len(ordered) - 1) * (q / 100.0)
        lo = int(math.floor(pos))
        hi = int(math.ceil(pos))
        if lo == hi:
            return float(ordered[lo])
        return float(ordered[lo] + (ordered[hi] - ordered[lo]) * (pos - lo))

    @staticmethod
    def abs(arr: _FakeArray) -> _FakeArray:
        return _FakeArray([abs(v) for v in arr._values])

    @staticmethod
    def max(arr: _FakeArray) -> float:
        return max(arr._values) if arr._values else 0.0

    @staticmethod
    def clip(arr: _FakeArray, a_min: float, a_max: float) -> _FakeArray:
        return _FakeArray([min(a_max, max(a_min, v)) for v in arr._values])

    @staticmethod
    def sqrt(val: float) -> float:
        return math.sqrt(val)


class TestVoiceTTS(unittest.TestCase):
    def test_off_mode_does_not_speak_and_returns_true(self) -> None:
        cfg = AssistantConfig(tts_engine="off")
        speaker = VoiceSpeaker(cfg)
        with (
            patch.object(speaker, "_speak_edge_tts") as mock_edge,
            patch.object(speaker, "_speak_sapi") as mock_sapi,
        ):
            self.assertTrue(speaker.speak("Hola mundo"))
            self.assertFalse(speaker.is_speaking())
            mock_edge.assert_not_called()
            mock_sapi.assert_not_called()

    def test_empty_text_returns_true_without_calling_engines(self) -> None:
        cfg = AssistantConfig(tts_engine="auto")
        speaker = VoiceSpeaker(cfg)
        with (
            patch.object(speaker, "_speak_edge_tts") as mock_edge,
            patch.object(speaker, "_speak_sapi") as mock_sapi,
        ):
            self.assertTrue(speaker.speak("   \n\t  "))
            mock_edge.assert_not_called()
            mock_sapi.assert_not_called()

    def test_default_neural_voices_prioritize_natural_spanish_male_voice(self) -> None:
        self.assertEqual(POPULAR_SPANISH_VOICES[0], "es-MX-JorgeNeural")
        self.assertIn("es-ES-AlvaroNeural", POPULAR_SPANISH_VOICES)
        self.assertIn("es-MX-DaliaNeural", POPULAR_SPANISH_VOICES)
        self.assertIn("es-ES-ElviraNeural", POPULAR_SPANISH_VOICES)
        self.assertIn("es-AR-TomasNeural", POPULAR_SPANISH_VOICES)
        self.assertEqual(
            voice_tts._resolve_neural_voice("", "es-MX"), "es-MX-JorgeNeural"
        )
        self.assertEqual(
            voice_tts._resolve_neural_voice("", "es-ES"), "es-ES-AlvaroNeural"
        )
        self.assertEqual(
            voice_tts._resolve_neural_voice("es-MX-JorgeNeural", "es-ES"),
            "es-MX-JorgeNeural",
        )

    def test_available_engines_detection(self) -> None:
        cfg = AssistantConfig()
        speaker = VoiceSpeaker(cfg)

        def fake_has_mod(name: str) -> bool:
            return name == "edge_tts"

        with (
            patch.object(voice_tts, "_has_module", side_effect=fake_has_mod),
            patch.object(voice_tts.sys, "platform", "win32"),
            patch.object(speaker, "_is_sapi_available", return_value=True),
        ):
            self.assertEqual(speaker.available_engines(), ["edge_tts", "sapi"])

        with (
            patch.object(voice_tts, "_has_module", return_value=False),
            patch.object(speaker, "_is_sapi_available", return_value=True),
        ):
            self.assertEqual(speaker.available_engines(), ["sapi"])

    def test_auto_mode_prefers_edge_and_falls_back_to_sapi(self) -> None:
        cfg = AssistantConfig(tts_engine="auto")
        speaker = VoiceSpeaker(cfg)

        with (
            patch.object(speaker, "available_engines", return_value=["edge_tts", "sapi"]),
            patch.object(speaker, "_speak_edge_tts", return_value=False) as mock_edge,
            patch.object(speaker, "_speak_sapi", return_value=True) as mock_sapi,
        ):
            self.assertTrue(speaker.speak("Probando fallback"))
            mock_edge.assert_called_once()
            mock_sapi.assert_called_once()

    def test_explicit_sapi_skips_edge_tts(self) -> None:
        cfg = AssistantConfig(tts_engine="sapi")
        speaker = VoiceSpeaker(cfg)

        with (
            patch.object(speaker, "available_engines", return_value=["edge_tts", "sapi"]),
            patch.object(speaker, "_speak_edge_tts") as mock_edge,
            patch.object(speaker, "_speak_sapi", return_value=True) as mock_sapi,
        ):
            self.assertTrue(speaker.speak("Solo SAPI"))
            mock_edge.assert_not_called()
            mock_sapi.assert_called_once()

    def test_local_clone_falls_back_to_standard_voice_if_unavailable(self) -> None:
        speaker = VoiceSpeaker(AssistantConfig(tts_engine="local_clone"))
        with (
            patch.object(speaker, "_speak_local_clone", return_value=False),
            patch.object(speaker, "_speak_edge_tts", return_value=False),
            patch.object(speaker, "_speak_sapi", return_value=True) as mock_sapi,
        ):
            self.assertTrue(speaker.speak("Prueba de perfil"))
        self.assertTrue(speaker.last_local_clone_failed)
        mock_sapi.assert_called_once()

    def test_elevenlabs_falls_back_to_standard_voice_if_api_fails(self) -> None:
        speaker = VoiceSpeaker(AssistantConfig(tts_engine="elevenlabs"))
        with (
            patch.object(speaker, "_speak_elevenlabs", return_value=False),
            patch.object(speaker, "_speak_edge_tts", return_value=False),
            patch.object(speaker, "_speak_sapi", return_value=True) as mock_sapi,
        ):
            self.assertTrue(speaker.speak("Prueba de ElevenLabs"))
        self.assertTrue(speaker.last_elevenlabs_failed)
        mock_sapi.assert_called_once()

    def test_sapi_passes_text_via_env_without_command_injection(self) -> None:
        cfg = AssistantConfig(
            tts_engine="sapi",
            tts_voice="Microsoft Helena Desktop",
            language="es-ES",
        )
        speaker = VoiceSpeaker(cfg)
        payload = 'Hola "; Start-Process calc; $(whoami) `test` ¿Qué tal?\x00'

        fake_proc = MagicMock()
        fake_proc.poll.side_effect = [None, 0]
        fake_proc.returncode = 0

        with (
            patch.object(speaker, "_is_sapi_available", return_value=True),
            patch.object(voice_tts.subprocess, "Popen", return_value=fake_proc) as mock_popen,
        ):
            ok = speaker.speak(payload)

        self.assertTrue(ok)
        mock_popen.assert_called_once()
        cmd_args = mock_popen.call_args.args[0]
        kwargs = mock_popen.call_args.kwargs

        # El texto del usuario nunca debe interpolarse en los argumentos de PowerShell.
        joined_args = " ".join(str(a) for a in cmd_args)
        self.assertNotIn("Start-Process", joined_args)
        self.assertNotIn("whoami", joined_args)
        self.assertEqual(cmd_args[-1], voice_tts._SAPI_SPEAK_SCRIPT)

        # El texto llega limpio y seguro en la variable de entorno Unicode.
        env = kwargs["env"]
        self.assertEqual(
            env["ASISTENTE_TTS_TEXT"],
            'Hola "; Start-Process calc; $(whoami) `test` ¿Qué tal?',
        )
        self.assertNotIn("\x00", env["ASISTENTE_TTS_TEXT"])
        self.assertEqual(env["ASISTENTE_TTS_VOICE"], "Microsoft Helena Desktop")
        self.assertEqual(env["ASISTENTE_TTS_LANG"], "es-ES")
        self.assertEqual(kwargs["creationflags"], voice_tts._CREATE_NO_WINDOW)

    def test_edge_tts_mci_playback_and_temp_file_cleanup(self) -> None:
        cfg = AssistantConfig(tts_engine="edge_tts", tts_voice="es-MX-JorgeNeural")
        speaker = VoiceSpeaker(cfg)
        created_paths: list[Path] = []
        mci_commands: list[str] = []

        class FakeCommunicate:
            def __init__(self, text: str, voice: str) -> None:
                self.text = text
                self.voice = voice

            async def save(self, path: str) -> None:
                p = Path(path)
                created_paths.append(p)
                p.write_bytes(b"ID3-fake-mp3-data")

        fake_edge_mod = types.SimpleNamespace(Communicate=FakeCommunicate)
        status_calls = {"n": 0}

        def fake_mci_send(cmd: str, buffer_size: int = 0) -> tuple[int, str]:
            mci_commands.append(cmd)
            if cmd.startswith("status "):
                status_calls["n"] += 1
                return (0, "playing" if status_calls["n"] == 1 else "stopped")
            return (0, "")

        with (
            patch.object(voice_tts.sys, "platform", "win32"),
            patch.object(speaker, "available_engines", return_value=["edge_tts"]),
            patch.object(voice_tts.importlib, "import_module", return_value=fake_edge_mod),
            patch.object(voice_tts, "_mci_send", side_effect=fake_mci_send),
        ):
            ok = speaker.speak("Hola, soy Jarvis")

        self.assertTrue(ok)
        self.assertFalse(speaker.is_speaking())
        self.assertEqual(len(created_paths), 1)
        self.assertFalse(created_paths[0].exists(), "El MP3 temporal debe borrarse al terminar")
        self.assertTrue(any(cmd.startswith("open ") and "mpegvideo" in cmd for cmd in mci_commands))
        self.assertTrue(any(cmd.startswith("play ") for cmd in mci_commands))
        self.assertTrue(any(cmd.startswith("close ") for cmd in mci_commands))

    def test_stop_cancels_active_sapi_and_reports_is_speaking(self) -> None:
        cfg = AssistantConfig(tts_engine="sapi")
        speaker = VoiceSpeaker(cfg)

        started = threading.Event()
        done_called = threading.Event()
        terminated = threading.Event()

        class FakeLongProcess:
            returncode = -1

            def poll(self) -> int | None:
                started.set()
                return 0 if terminated.is_set() else None

            def terminate(self) -> None:
                terminated.set()

            def wait(self, timeout: float | None = None) -> int:
                terminated.wait(timeout=timeout)
                return 0

            def kill(self) -> None:
                terminated.set()

        fake_proc = FakeLongProcess()

        with (
            patch.object(speaker, "_is_sapi_available", return_value=True),
            patch.object(voice_tts.subprocess, "Popen", return_value=fake_proc),
        ):
            speaker.speak_async("Mensaje largo de prueba", on_done=done_called.set)
            self.assertTrue(started.wait(timeout=2.0))
            self.assertTrue(speaker.is_speaking())
            speaker.stop()
            self.assertTrue(done_called.wait(timeout=2.0))

        self.assertTrue(terminated.is_set())
        self.assertFalse(speaker.is_speaking())
        spoken_text, end_time = speaker.get_last_spoken()
        self.assertEqual(spoken_text, "Mensaje largo de prueba")
        self.assertGreater(end_time, 0.0)

    def test_sapi_updates_last_spoken_and_is_speaking_during_execution(self) -> None:
        cfg = AssistantConfig(tts_engine="sapi")
        speaker = VoiceSpeaker(cfg)
        speaking_during_sapi: list[bool] = []

        class FakeProc:
            returncode = 0

            def __init__(self) -> None:
                self._polls = 0

            def poll(self) -> int | None:
                self._polls += 1
                speaking_during_sapi.append(speaker.is_speaking())
                return 0 if self._polls >= 3 else None

        before = time.monotonic()
        with (
            patch.object(speaker, "_is_sapi_available", return_value=True),
            patch.object(voice_tts.subprocess, "Popen", return_value=FakeProc()),
        ):
            ok = speaker.speak("¡Listo, ya voy abriendo Opera GX!")
        after = time.monotonic()

        self.assertTrue(ok)
        self.assertFalse(speaker.is_speaking())
        self.assertTrue(speaking_during_sapi)
        self.assertTrue(all(speaking_during_sapi))
        self.assertEqual(speaker.last_spoken_text, "¡Listo, ya voy abriendo Opera GX!")
        self.assertGreaterEqual(speaker.last_spoken_end_time, before)
        self.assertLessEqual(speaker.last_spoken_end_time, after)
        self.assertEqual(
            speaker.get_last_spoken(),
            (speaker.last_spoken_text, speaker.last_spoken_end_time),
        )

    def test_stop_cancels_active_mci_playback(self) -> None:
        cfg = AssistantConfig(tts_engine="edge_tts")
        speaker = VoiceSpeaker(cfg)

        playing_started = threading.Event()
        done_called = threading.Event()
        mci_commands: list[str] = []
        created_paths: list[Path] = []

        class FakeCommunicate:
            def __init__(self, text: str, voice: str) -> None:
                pass

            async def save(self, path: str) -> None:
                p = Path(path)
                created_paths.append(p)
                p.write_bytes(b"fake-mp3")

        fake_edge_mod = types.SimpleNamespace(Communicate=FakeCommunicate)

        def fake_mci_send(cmd: str, buffer_size: int = 0) -> tuple[int, str]:
            mci_commands.append(cmd)
            if cmd.startswith("play "):
                playing_started.set()
            if cmd.startswith("status "):
                return (0, "playing")
            return (0, "")

        with (
            patch.object(voice_tts.sys, "platform", "win32"),
            patch.object(speaker, "available_engines", return_value=["edge_tts"]),
            patch.object(voice_tts.importlib, "import_module", return_value=fake_edge_mod),
            patch.object(voice_tts, "_mci_send", side_effect=fake_mci_send),
        ):
            speaker.speak_async("Texto largo en edge tts", on_done=done_called.set)
            self.assertTrue(playing_started.wait(timeout=2.0))
            self.assertTrue(speaker.is_speaking())
            speaker.stop()
            self.assertTrue(done_called.wait(timeout=2.0))

        self.assertTrue(any(cmd.startswith("stop ") for cmd in mci_commands))
        self.assertTrue(any(cmd.startswith("close ") for cmd in mci_commands))
        self.assertEqual(len(created_paths), 1)
        self.assertFalse(created_paths[0].exists())

    def test_list_voices_combines_neural_and_sapi_and_survives_errors(self) -> None:
        cfg = AssistantConfig()
        speaker = VoiceSpeaker(cfg)
        fake_completed = MagicMock(
            returncode=0,
            stdout="Microsoft Helena Desktop\nMicrosoft Sabina Desktop\n",
        )
        with (
            patch.object(speaker, "_is_sapi_available", return_value=True),
            patch.object(voice_tts.subprocess, "run", return_value=fake_completed),
        ):
            voices = speaker.list_voices()

        for neural in POPULAR_SPANISH_VOICES:
            self.assertIn(neural, voices)
        self.assertIn("Microsoft Helena Desktop", voices)
        self.assertIn("Microsoft Sabina Desktop", voices)

        speaker_err = VoiceSpeaker(cfg)
        with (
            patch.object(speaker_err, "_is_sapi_available", return_value=True),
            patch.object(voice_tts.subprocess, "run", side_effect=OSError("fallo powershell")),
        ):
            fallback_voices = speaker_err.list_voices()
        self.assertEqual(fallback_voices, list(POPULAR_SPANISH_VOICES))

    def test_split_tts_sentences_keeps_short_and_splits_long(self) -> None:
        short = "Hola, ¿en qué puedo ayudarte hoy?"
        self.assertEqual(voice_tts._split_tts_sentences(short), [short])

        long_text = (
            "Buenos días, hoy es domingo y tienes una reunión importante a las diez. "
            "También recuerda revisar las notas pendientes antes de mediodía. "
            "¿Quieres que abra tu navegador ahora?"
        )
        chunks = voice_tts._split_tts_sentences(long_text)
        self.assertEqual(len(chunks), 3)
        self.assertLessEqual(len(chunks[0]), 110)

    def test_edge_tts_lru_cache_avoids_second_network_synthesis(self) -> None:
        cfg = AssistantConfig(tts_engine="edge_tts", tts_voice="es-MX-JorgeNeural")
        speaker = VoiceSpeaker(cfg)
        synth_calls: list[str] = []

        class FakeCommunicate:
            def __init__(self, text: str, voice: str) -> None:
                self.text = text
                self.voice = voice

            async def save(self, path: str) -> None:
                synth_calls.append(self.text)
                Path(path).write_bytes(b"ID3-cached-mp3")

        fake_edge_mod = types.SimpleNamespace(Communicate=FakeCommunicate)

        with (
            patch.object(voice_tts.sys, "platform", "win32"),
            patch.object(speaker, "available_engines", return_value=["edge_tts"]),
            patch.object(voice_tts.importlib, "import_module", return_value=fake_edge_mod),
            patch.object(speaker, "_play_mp3_mci", return_value=True) as mock_play,
        ):
            self.assertTrue(speaker.speak("Listo, ya está hecho."))
            self.assertTrue(speaker.speak("Listo, ya está hecho."))

        self.assertEqual(len(synth_calls), 1)
        self.assertEqual(mock_play.call_count, 2)

    def test_edge_tts_pipelining_and_cancellation_stops_remaining_chunks(self) -> None:
        cfg = AssistantConfig(tts_engine="edge_tts", tts_voice="es-MX-JorgeNeural")
        speaker = VoiceSpeaker(cfg)
        played_chunks: list[int] = []

        class FakeCommunicate:
            def __init__(self, text: str, voice: str) -> None:
                self.text = text

            async def save(self, path: str) -> None:
                Path(path).write_bytes(b"ID3-chunk-mp3")

        fake_edge_mod = types.SimpleNamespace(Communicate=FakeCommunicate)
        cancel_ev = threading.Event()

        def fake_play(_mp3_path: Path, cancel_event: threading.Event) -> bool:
            played_chunks.append(1)
            cancel_event.set()
            return False

        long_text = (
            "Primer fragmento de prueba para empezar rápido. "
            "Segundo fragmento que no debe reproducirse tras cancelar. "
            "Tercer fragmento final de prueba."
        )
        with (
            patch.object(voice_tts.sys, "platform", "win32"),
            patch.object(voice_tts.importlib, "import_module", return_value=fake_edge_mod),
            patch.object(speaker, "_play_mp3_mci", side_effect=fake_play),
        ):
            ok = speaker._speak_edge_tts(long_text, cancel_ev)

        self.assertFalse(ok)
        self.assertEqual(len(played_chunks), 1)

    def test_relocated_voice_audio_path_resolved_in_config_and_fish_tts(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            data_dir = root / "data"
            voices_dir = data_dir / "voices"
            voices_dir.mkdir(parents=True)
            vale_wav = voices_dir / "Vale.wav"
            vale_wav.write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt ")

            stale_path = r"C:\Users\other\old_pc\dist\data\voices\Vale.wav"
            cfg_path = data_dir / "config.json"
            cfg_path.write_text(
                json.dumps(
                    {
                        "tts_engine": "fish_free",
                        "local_voice_audio": stale_path,
                        "local_voice_transcript": "Hola prueba.",
                        "fish_api_key": "sk-fish-test",
                        "voice_profiles": [{"name": "Vale", "audio": stale_path}],
                    }
                ),
                encoding="utf-8",
            )

            loaded = load_config(cfg_path)
            self.assertEqual(Path(loaded.local_voice_audio).resolve(), vale_wav.resolve())
            self.assertEqual(Path(loaded.voice_profiles[0]["audio"]).resolve(), vale_wav.resolve())

            with (
                patch.object(app_config, "_APP_ROOT", root),
                patch.object(app_config, "DEFAULT_CONFIG_PATH", cfg_path),
            ):
                self.assertEqual(
                    Path(resolve_voice_audio_path(stale_path)).resolve(),
                    vale_wav.resolve(),
                )
                speaker = VoiceSpeaker(
                    AssistantConfig(
                        tts_engine="fish_free",
                        fish_api_key="sk-fish-test",
                        local_voice_audio=stale_path,
                        local_voice_transcript="Hola prueba.",
                    )
                )
                with patch.object(speaker, "_stream_fish_voice", return_value=True) as mock_stream:
                    self.assertTrue(speaker.speak("Hola desde perfil movido"))
                mock_stream.assert_called_once()
                self.assertEqual(speaker.last_error, "")

    def test_last_error_recorded_for_edge_mci_sapi_and_cleared_on_success(self) -> None:
        # 1. Edge synthesis failure records last_error
        speaker = VoiceSpeaker(AssistantConfig(tts_engine="edge_tts", tts_voice="es-AR-ElenaNeural"))

        class FailingCommunicate:
            def __init__(self, text: str, voice: str) -> None:
                pass

            async def save(self, _path: str) -> None:
                raise RuntimeError("socket timeout")

        fake_edge_mod = types.SimpleNamespace(Communicate=FailingCommunicate)
        with (
            patch.object(voice_tts.sys, "platform", "win32"),
            patch.object(speaker, "available_engines", return_value=["edge_tts"]),
            patch.object(voice_tts.importlib, "import_module", return_value=fake_edge_mod),
        ):
            self.assertFalse(speaker.speak("Hola"))
        self.assertIn("socket timeout", speaker.last_error)

        # 2. MCI open failure records MCI error text
        with (
            patch.object(voice_tts, "_mci_send", return_value=(277, "")),
            patch.object(voice_tts, "_mci_error_text", return_value="MCI 277: codec error"),
        ):
            ok_mci = speaker._play_mp3_mci(Path("fake.mp3"), threading.Event())
        self.assertFalse(ok_mci)
        self.assertIn("MCI 277: codec error", speaker.last_error)

        # 3. SAPI non-zero exit records stderr detail, and later success clears last_error
        sapi_speaker = VoiceSpeaker(AssistantConfig(tts_engine="sapi"))
        failed_proc = MagicMock()
        failed_proc.poll.return_value = 1
        failed_proc.returncode = 1
        failed_proc.stderr = io.StringIO("No audio device installed\n")
        with (
            patch.object(sapi_speaker, "_is_sapi_available", return_value=True),
            patch.object(voice_tts.subprocess, "Popen", return_value=failed_proc),
        ):
            self.assertFalse(sapi_speaker.speak("Prueba SAPI"))
        self.assertIn("No audio device installed", sapi_speaker.last_error)

        ok_proc = MagicMock()
        ok_proc.poll.return_value = 0
        ok_proc.returncode = 0
        ok_proc.stderr = io.StringIO("")
        with (
            patch.object(sapi_speaker, "_is_sapi_available", return_value=True),
            patch.object(voice_tts.subprocess, "Popen", return_value=ok_proc),
        ):
            self.assertTrue(sapi_speaker.speak("Prueba SAPI exitosa"))
        self.assertEqual(sapi_speaker.last_error, "")

    def test_speak_async_catches_unexpected_exception_and_reports_false(self) -> None:
        speaker = VoiceSpeaker(AssistantConfig(tts_engine="auto"))
        results: list[bool] = []
        done_ev = threading.Event()
        with patch.object(speaker, "speak", side_effect=RuntimeError("boom audio")):
            speaker.speak_async(
                "Hola",
                on_result=results.append,
                on_done=done_ev.set,
            )
            self.assertTrue(done_ev.wait(timeout=2.0))
        self.assertEqual(results, [False])
        self.assertIn("RuntimeError", speaker.last_error)
        self.assertIn("boom audio", speaker.last_error)

    def test_engine_chain_filters_fallbacks_and_wav_mci_allows_seeking(self) -> None:
        for eng in ("local_clone", "elevenlabs"):
            sp = VoiceSpeaker(AssistantConfig(tts_engine=eng))
            with patch.object(sp, "available_engines", return_value=["edge_tts", "sapi"]):
                self.assertEqual(sp._resolve_engine_chain(), [eng, "edge_tts", "sapi"])

        sp_wav = VoiceSpeaker(AssistantConfig(tts_engine="local_clone"))
        modes = iter(["seeking", "playing", "stopped"])

        def fake_mci(cmd: str, buffer_size: int = 0) -> tuple[int, str]:
            if cmd.startswith("status ") and cmd.endswith(" mode"):
                return (0, next(modes))
            if cmd.startswith("status "):
                return (0, "100")
            return (0, "")

        with (
            patch.object(voice_tts.sys, "platform", "win32"),
            patch.object(voice_tts, "_mci_send", side_effect=fake_mci),
        ):
            self.assertTrue(sp_wav._play_wav_mci(Path("fake.wav"), threading.Event()))

    def test_fish_free_never_prepends_spanish_voice_style_paragraph(self) -> None:
        long_style = (
            "Habla con un tono cercano, cálido y ligeramente sarcástico, "
            "manteniendo un ritmo pausado pero seguro como en una charla real."
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            wav_path = Path(tmpdir) / "ref.wav"
            wav_path.write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt ")
            cfg = AssistantConfig(
                tts_engine="fish_free",
                fish_api_key="sk-fish-test",
                local_voice_audio=str(wav_path),
                local_voice_transcript="Hola, esto es una prueba.",
                voice_style=long_style,
            )
            speaker = VoiceSpeaker(cfg)
            with patch.object(speaker, "_stream_fish_voice", return_value=True) as mock_stream:
                self.assertTrue(speaker.speak("Hola mundo"))
            sent_text = mock_stream.call_args.args[0]
            self.assertEqual(sent_text, "Hola mundo")
            self.assertNotIn(long_style, sent_text)

            # A valid short tag on the active profile may be prepended.
            cfg_tag = AssistantConfig(
                tts_engine="fish_free",
                fish_api_key="sk-fish-test",
                local_voice_audio=str(wav_path),
                local_voice_transcript="Hola, esto es una prueba.",
                voice_style=long_style,
                voice_profiles=[
                    {
                        "name": "Demo",
                        "audio": str(wav_path),
                        "tts_style_tag": "calm",
                    }
                ],
            )
            speaker_tag = VoiceSpeaker(cfg_tag)
            with patch.object(speaker_tag, "_stream_fish_voice", return_value=True) as mock_stream_tag:
                self.assertTrue(speaker_tag.speak("Hola mundo"))
            self.assertEqual(mock_stream_tag.call_args.args[0], "[calm] Hola mundo")

            # A sentence-like tts_style_tag must be ignored.
            cfg_bad_tag = AssistantConfig(
                tts_engine="fish_free",
                fish_api_key="sk-fish-test",
                local_voice_audio=str(wav_path),
                local_voice_transcript="Hola, esto es una prueba.",
                voice_style=long_style,
                voice_profiles=[
                    {
                        "name": "Demo",
                        "audio": str(wav_path),
                        "tts_style_tag": "Habla muy feliz hoy.",
                    }
                ],
            )
            speaker_bad = VoiceSpeaker(cfg_bad_tag)
            with patch.object(speaker_bad, "_stream_fish_voice", return_value=True) as mock_stream_bad:
                self.assertTrue(speaker_bad.speak("Hola mundo"))
            self.assertEqual(mock_stream_bad.call_args.args[0], "Hola mundo")

    def test_fish_reference_audio_antialias_resamples_trims_and_normalizes(self) -> None:
        import numpy as np

        sr_in = 48000
        dur = 0.5
        t = np.arange(int(sr_in * dur), dtype=np.float64) / sr_in
        # Composite 440 Hz (keep) + 15 kHz (above 12 kHz Nyquist -> must be attenuated)
        signal = 0.2 * np.sin(2.0 * np.pi * 440.0 * t) + 0.2 * np.sin(2.0 * np.pi * 15000.0 * t)
        silence = np.zeros(int(sr_in * 0.4), dtype=np.float64)
        full = np.concatenate([silence, signal, silence])
        pcm = np.clip(np.round(full * 32767.0), -32768, 32767).astype("<i2")

        with tempfile.TemporaryDirectory() as tmpdir:
            wav_path = Path(tmpdir) / "ref_48k.wav"
            with wave.open(str(wav_path), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sr_in)
                wf.writeframes(pcm.tobytes())

            speaker = VoiceSpeaker(AssistantConfig(tts_engine="fish_free"))
            out_bytes = speaker._fish_reference_audio(wav_path)

        with wave.open(io.BytesIO(out_bytes), "rb") as wf:
            self.assertEqual(wf.getnchannels(), 1)
            self.assertEqual(wf.getsampwidth(), 2)
            self.assertEqual(wf.getframerate(), 24000)
            out_samples = np.frombuffer(wf.readframes(wf.getnframes()), dtype="<i2").astype(np.float64)

        # Trimmed: original 1.3s -> ~0.8s (0.5s signal + ~0.15s pad on each side)
        out_dur = len(out_samples) / 24000.0
        self.assertGreater(out_dur, 0.7)
        self.assertLess(out_dur, 0.9)

        # Peak normalized near 0.89 without clipping
        peak = float(np.max(np.abs(out_samples))) / 32767.0
        self.assertAlmostEqual(peak, 0.89, delta=0.02)

        # Anti-aliasing check: 440 Hz tone preserved, aliased 15 kHz (-> 9 kHz) suppressed
        spec = np.abs(np.fft.rfft(out_samples))
        freqs = np.fft.rfftfreq(len(out_samples), d=1.0 / 24000.0)
        amp_440 = float(spec[np.argmin(np.abs(freqs - 440.0))])
        amp_alias_9k = float(spec[np.argmin(np.abs(freqs - 9000.0))])
        self.assertGreater(amp_440, 100.0 * max(amp_alias_9k, 1.0))

    def test_reference_transcript_strips_inaudible_markers_for_fish_and_local_clone(self) -> None:
        dirty = "Hola [inaudible] qué tal [ruido] todo bien [risas]"
        with tempfile.TemporaryDirectory() as tmpdir:
            wav_path = Path(tmpdir) / "ref.wav"
            wav_path.write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt ")
            cfg = AssistantConfig(
                tts_engine="fish_free",
                fish_api_key="sk-fish-test",
                local_voice_audio=str(wav_path),
                local_voice_transcript=dirty,
            )
            speaker = VoiceSpeaker(cfg)
            with patch.object(speaker, "_stream_fish_voice", return_value=True) as mock_stream:
                self.assertTrue(speaker.speak("Prueba"))
            self.assertEqual(mock_stream.call_args.args[3], "Hola qué tal todo bien")

            # Also verify _speak_local_clone passes sanitized ref_text to Qwen
            fake_model = MagicMock()
            fake_model.generate_voice_clone.return_value = ([[0.0]], 24000)
            fake_qwen = types.SimpleNamespace(
                Qwen3TTSModel=types.SimpleNamespace(from_pretrained=lambda *_a, **_k: fake_model)
            )
            fake_sf = types.SimpleNamespace(write=lambda p, _w, _sr: Path(p).write_bytes(b"RIFF"))
            speaker_qwen = VoiceSpeaker(
                AssistantConfig(
                    tts_engine="local_clone",
                    local_voice_audio=str(wav_path),
                    local_voice_transcript=dirty,
                )
            )

            def fake_import(name: str) -> object:
                if name == "qwen_tts":
                    return fake_qwen
                if name == "soundfile":
                    return fake_sf
                raise ImportError(name)

            with (
                patch.object(voice_tts.importlib, "import_module", side_effect=fake_import),
                patch.object(speaker_qwen, "_play_wav_mci", return_value=True),
            ):
                self.assertTrue(speaker_qwen._speak_local_clone("Prueba", threading.Event()))
            self.assertEqual(
                fake_model.generate_voice_clone.call_args.kwargs["ref_text"],
                "Hola qué tal todo bien",
            )

    def test_elevenlabs_maps_profile_energy_to_style(self) -> None:
        cfg = AssistantConfig(
            tts_engine="elevenlabs",
            elevenlabs_api_key="el-key",
            elevenlabs_voice_id="voice-abc",
            voice_profiles=[{"name": "P", "voice_id": "voice-abc", "energy": "alta"}],
        )
        speaker = VoiceSpeaker(cfg)
        with (
            patch.object(voice_tts.voice_elevenlabs, "synthesize", return_value=b"ID3") as mock_synth,
            patch.object(speaker, "_play_mp3_mci", return_value=True),
        ):
            self.assertTrue(speaker._speak_elevenlabs("Hola", threading.Event()))
        self.assertEqual(mock_synth.call_args.kwargs["style"], 0.65)


class TestVoiceSTT(unittest.TestCase):
    def test_graceful_degradation_without_audio_libraries(self) -> None:
        cfg = AssistantConfig()
        listener = VoiceListener(cfg)
        statuses: list[str] = []

        with (
            patch.object(voice_stt, "sd", None),
            patch.object(voice_stt, "np", None),
            patch.object(voice_stt, "sr", None),
            patch.object(voice_stt, "pyaudio", None),
        ):
            status = listener.get_status()
            self.assertFalse(status["available"])
            self.assertEqual(status["backend"], "none")
            self.assertEqual(status["microphones"], [])
            self.assertIn("instalar_y_ejecutar.bat", status["error"])

            ok, msg = listener.listen_once()
            self.assertFalse(ok)
            self.assertIn("instalar_y_ejecutar.bat", msg)

            started = listener.start_wake_loop(
                on_command=lambda _cmd: None,
                on_status=statuses.append,
            )
            self.assertFalse(started)
            self.assertFalse(listener.is_listening())
            self.assertTrue(any("instalar_y_ejecutar.bat" in s for s in statuses))

    def test_graceful_degradation_without_microphones(self) -> None:
        cfg = AssistantConfig()
        listener = VoiceListener(cfg)
        fake_sd = MagicMock()
        fake_sd.query_devices.return_value = [
            {"name": "Altavoces", "max_input_channels": 0, "max_output_channels": 2}
        ]

        with (
            patch.object(voice_stt, "sd", fake_sd),
            patch.object(voice_stt, "np", _FakeNumpy),
            patch.object(voice_stt, "sr", MagicMock()),
            patch.object(voice_stt, "pyaudio", None),
        ):
            status = listener.get_status()
            self.assertFalse(status["available"])
            self.assertEqual(status["backend"], "sounddevice")
            self.assertEqual(status["microphones"], [])
            self.assertIn("micrófono", status["error"].lower())

            ok, msg = listener.listen_once()
            self.assertFalse(ok)
            self.assertIn("micrófono", msg.lower())

    def test_backend_selection_prefers_sounddevice_and_falls_back_to_pyaudio(self) -> None:
        cfg = AssistantConfig(stt_engine="auto")
        listener = VoiceListener(cfg)

        fake_sd = MagicMock()
        fake_sd.query_devices.return_value = [
            {"name": "Mic USB", "max_input_channels": 1}
        ]
        fake_sr = MagicMock()
        fake_sr.Microphone.list_microphone_names.return_value = ["Mic PyAudio"]

        with (
            patch.object(voice_stt, "sd", fake_sd),
            patch.object(voice_stt, "np", _FakeNumpy),
            patch.object(voice_stt, "sr", fake_sr),
            patch.object(voice_stt, "pyaudio", object()),
        ):
            status = listener.get_status()
            self.assertTrue(status["available"])
            self.assertEqual(status["backend"], "sounddevice")
            self.assertEqual(status["microphones"], ["Mic USB"])

        with (
            patch.object(voice_stt, "sd", None),
            patch.object(voice_stt, "np", None),
            patch.object(voice_stt, "sr", fake_sr),
            patch.object(voice_stt, "pyaudio", object()),
        ):
            status = listener.get_status()
            self.assertTrue(status["available"])
            self.assertEqual(status["backend"], "pyaudio")
            self.assertEqual(status["microphones"], ["Mic PyAudio"])

    def test_sounddevice_rms_silence_cutoff_and_show_all_hypothesis_selection(self) -> None:
        cfg = AssistantConfig(language="es-MX", wake_words=["jarvis", "oye jarvis"])
        listener = VoiceListener(cfg)

        quiet_chunk = _FakeArray([20, -20] * 800)
        loud_chunk = _FakeArray([2000, -2000] * 800)
        chunks = [quiet_chunk] * 2 + [loud_chunk] * 4 + [quiet_chunk] * 15
        chunk_iter = iter(chunks)

        class FakeInputStream:
            def __init__(self, **_kwargs: object) -> None:
                self.reads = 0

            def __enter__(self) -> FakeInputStream:
                return self

            def __exit__(self, *_exc: object) -> None:
                pass

            def read(self, _frames: int) -> tuple[_FakeArray, bool]:
                self.reads += 1
                return (next(chunk_iter), False)

        stream_instance = FakeInputStream()
        fake_sd = MagicMock()
        fake_sd.query_devices.return_value = [
            {"name": "Mic Integrado", "max_input_channels": 1}
        ]
        fake_sd.InputStream.return_value = stream_instance

        captured_wav: list[bytes] = []

        class FakeAudioFile:
            def __init__(self, file_obj: io.BytesIO) -> None:
                captured_wav.append(file_obj.getvalue())

            def __enter__(self) -> object:
                return "fake_source"

            def __exit__(self, *_exc: object) -> None:
                pass

        fake_recognizer = MagicMock()
        fake_recognizer.record.return_value = "fake_audio_data"
        fake_recognizer.recognize_google.return_value = {
            "alternative": [
                {"transcript": "abre operar", "confidence": 0.91},
                {"transcript": "abre Opera GX", "confidence": 0.87},
            ],
            "final": True,
        }

        fake_sr = types.SimpleNamespace(
            Recognizer=lambda: fake_recognizer,
            AudioFile=FakeAudioFile,
            WaitTimeoutError=TimeoutError,
            UnknownValueError=ValueError,
            RequestError=RuntimeError,
        )

        with (
            patch.object(voice_stt, "sd", fake_sd),
            patch.object(voice_stt, "np", _FakeNumpy),
            patch.object(voice_stt, "sr", fake_sr),
            patch.object(voice_stt, "pyaudio", None),
        ):
            ok, text = listener.listen_once(timeout=3.0, phrase_time_limit=10.0)

        self.assertTrue(ok)
        self.assertEqual(text, "abre Opera GX")
        fake_recognizer.recognize_google.assert_called_once_with(
            "fake_audio_data", language="es-MX", show_all=True
        )
        # Se cortó por silencio mucho antes de los 10s (100 bloques).
        self.assertLess(stream_instance.reads, 25)
        self.assertEqual(len(captured_wav), 1)

        with wave.open(io.BytesIO(captured_wav[0]), "rb") as wf:
            self.assertEqual(wf.getnchannels(), 1)
            self.assertEqual(wf.getsampwidth(), 2)
            self.assertEqual(wf.getframerate(), 16000)
            self.assertGreater(wf.getnframes(), 0)

    def test_select_best_transcript_supports_dict_str_and_empty(self) -> None:
        wakes = ["jarvis", "oye jarvis"]

        # Compatible con mocks simples que devuelven str directo.
        self.assertEqual(select_best_transcript("  abre minecraft  ", wakes), "abre minecraft")

        # Prioriza la primera hipótesis con wake word (incluyendo variantes fonéticas).
        dict_wake = {
            "alternative": [
                {"transcript": "ya vis abre youtube"},
                {"transcript": "yarvis abre youtube"},
            ]
        }
        self.assertEqual(select_best_transcript(dict_wake, wakes), "yarvis abre youtube")

        # Si no hay wake word, elige la hipótesis con palabra clave de app/comando conocida.
        dict_app = {
            "alternative": [
                {"transcript": "abre operar"},
                {"transcript": "abre opera"},
            ]
        }
        self.assertEqual(select_best_transcript(dict_app, wakes), "abre opera")

        # Si ninguna coincide, usa alternative[0]["transcript"].
        dict_generic = {
            "alternative": [
                {"transcript": "hola cómo estás hoy"},
                {"transcript": "ola como estas hoy"},
            ]
        }
        self.assertEqual(
            select_best_transcript(dict_generic, wakes), "hola cómo estás hoy"
        )

        # Lista vacía (como devuelve show_all=True cuando Google no entiende audio).
        self.assertEqual(select_best_transcript([], wakes), "")

    def test_pyaudio_backend_supports_str_mocks_and_error_mapping(self) -> None:
        cfg = AssistantConfig(stt_engine="pyaudio", language="es-ES")
        listener = VoiceListener(cfg)

        class FakeUnknown(Exception):
            pass

        class FakeRequest(Exception):
            pass

        class FakeMic:
            @staticmethod
            def list_microphone_names() -> list[str]:
                return ["Micrófono Realtek"]

            def __enter__(self) -> object:
                return "mic_source"

            def __exit__(self, *_exc: object) -> None:
                pass

        fake_recognizer = MagicMock()
        fake_recognizer.listen.return_value = "audio_obj"
        fake_recognizer.recognize_google.side_effect = [
            "qué hora es",
            [],
            FakeUnknown(),
            FakeRequest("sin red"),
        ]

        fake_sr = types.SimpleNamespace(
            Recognizer=lambda: fake_recognizer,
            Microphone=FakeMic,
            WaitTimeoutError=TimeoutError,
            UnknownValueError=FakeUnknown,
            RequestError=FakeRequest,
        )

        with (
            patch.object(voice_stt, "sd", None),
            patch.object(voice_stt, "np", None),
            patch.object(voice_stt, "sr", fake_sr),
            patch.object(voice_stt, "pyaudio", object()),
        ):
            ok1, txt1 = listener.listen_once()
            self.assertTrue(ok1)
            self.assertEqual(txt1, "qué hora es")

            ok_empty, txt_empty = listener.listen_once()
            self.assertFalse(ok_empty)
            self.assertIn("entender", txt_empty.lower())

            ok2, txt2 = listener.listen_once()
            self.assertFalse(ok2)
            self.assertIn("entender", txt2.lower())

            ok3, txt3 = listener.listen_once()
            self.assertFalse(ok3)
            self.assertIn("internet", txt3.lower())

    def test_extract_wake_command_jarvis_phonetics_and_positions(self) -> None:
        wakes = ["jarvis", "oye jarvis", "hola jarvis", "ei jarvis"]

        for variant in ("jarvis", "yarvis", "harvis", "charvis", "garvis", "jarbis", "yarbis", "yervis"):
            self.assertEqual(
                extract_wake_command(f"{variant} abre opera gx", wakes),
                (True, "abre opera gx"),
                msg=f"Falló variante fonética: {variant}",
            )

        self.assertEqual(
            extract_wake_command("¡Oye Yarvis, abre WhatsApp!", wakes),
            (True, "abre WhatsApp!"),
        )
        self.assertEqual(
            extract_wake_command("Oye, Harvis, abre Minecraft", wakes),
            (True, "abre Minecraft"),
        )
        # Wake word al final y en medio de la frase.
        self.assertEqual(
            extract_wake_command("abre Opera GX, Jarvis", wakes),
            (True, "abre Opera GX"),
        )
        self.assertEqual(
            extract_wake_command("por favor Jarvis abre AppData", wakes),
            (True, "por favor abre AppData"),
        )
        # Solo wake word (activa on_wake).
        self.assertEqual(extract_wake_command("¡Oye Jarvis!", wakes), (True, ""))
        self.assertEqual(extract_wake_command("Yarvis", wakes), (True, ""))
        # Respeta fronteras de palabra (no dispara dentro de otra palabra).
        self.assertEqual(
            extract_wake_command("renovación del contrato", ["nova"]),
            (False, ""),
        )
        # Mapa fonético extensible.
        self.assertEqual(
            extract_wake_command(
                "viernes abre discord",
                ["friday"],
                phonetic_variants={"friday": ("friday", "viernes")},
            ),
            (True, "abre discord"),
        )

    def test_wake_loop_inline_command_and_two_step_wake(self) -> None:
        cfg = AssistantConfig(wake_words=["jarvis", "oye jarvis"])
        listener = VoiceListener(cfg)

        commands_received: list[str] = []
        wake_events: list[bool] = []
        statuses: list[str] = []
        all_processed = threading.Event()

        scripted_inputs = iter(
            [
                (True, "conversación de fondo sin activación"),
                (True, "Yarvis, abre Spotify"),
                (True, "Oye Jarvis"),
                (True, "busca música en Opera GX"),
            ]
        )

        def fake_listen_once(
            timeout: float = 5.0, phrase_time_limit: float = 10.0
        ) -> tuple[bool, str]:
            try:
                return next(scripted_inputs)
            except StopIteration:
                all_processed.set()
                time.sleep(0.05)
                return (False, "No se detectó voz dentro del tiempo de espera.")

        with (
            patch.object(
                listener,
                "get_status",
                return_value={
                    "available": True,
                    "backend": "sounddevice",
                    "microphones": ["Mic Prueba"],
                    "error": "",
                },
            ),
            patch.object(listener, "listen_once", side_effect=fake_listen_once),
        ):
            started = listener.start_wake_loop(
                on_command=commands_received.append,
                on_status=statuses.append,
                on_wake=lambda: wake_events.append(True),
                followup_window_sec=0.0,
            )
            self.assertTrue(started)
            self.assertTrue(listener.is_listening())
            self.assertTrue(all_processed.wait(timeout=3.0))
            listener.stop_wake_loop()

        self.assertFalse(listener.is_listening())
        self.assertEqual(
            commands_received,
            ["abre Spotify", "busca música en Opera GX"],
        )
        self.assertEqual(len(wake_events), 1)
        self.assertTrue(any("detenida" in s.lower() for s in statuses))

    def test_wake_loop_pauses_while_tts_is_speaking_to_prevent_echo(self) -> None:
        cfg = AssistantConfig(wake_words=["jarvis"])
        speaking_state = {"active": True}
        listen_calls_while_speaking = {"count": 0}
        commands: list[str] = []
        got_command = threading.Event()

        listener = VoiceListener(cfg, is_speaking=lambda: speaking_state["active"])

        def fake_listen_once(
            timeout: float = 5.0, phrase_time_limit: float = 10.0
        ) -> tuple[bool, str]:
            if speaking_state["active"]:
                listen_calls_while_speaking["count"] += 1
                return (True, "Jarvis eco falso")
            if not got_command.is_set():
                return (True, "Jarvis abre Discord")
            time.sleep(0.05)
            return (False, "timeout")

        def handle_cmd(cmd: str) -> None:
            commands.append(cmd)
            got_command.set()

        with (
            patch.object(
                listener,
                "get_status",
                return_value={
                    "available": True,
                    "backend": "sounddevice",
                    "microphones": ["Mic Prueba"],
                    "error": "",
                },
            ),
            patch.object(listener, "listen_once", side_effect=fake_listen_once),
        ):
            self.assertTrue(listener.start_wake_loop(on_command=handle_cmd))
            # Durante 0.2s mientras TTS está hablando no debe llamar listen_once ni disparar comandos.
            time.sleep(0.2)
            self.assertEqual(listen_calls_while_speaking["count"], 0)
            self.assertEqual(commands, [])

            # Al terminar de hablar el TTS, reanuda y procesa el comando real.
            speaking_state["active"] = False
            self.assertTrue(got_command.wait(timeout=2.0))
            listener.stop_wake_loop()

        self.assertEqual(commands, ["abre Discord"])

    def test_wake_loop_followup_window_accepts_continuations_without_wake_word(self) -> None:
        cfg = AssistantConfig(wake_words=["jarvis"])
        listener = VoiceListener(cfg)

        commands: list[str] = []
        finished = threading.Event()

        # 1) Frase inicial sin wake -> ignorada
        # 2) Comando con wake -> activa ventana de seguimiento
        # 3) Continuaciones sin repetir "Jarvis" -> aceptadas directo
        # 4) Tras expirar la ventana corta -> frase sin wake vuelve a ignorarse
        step = {"idx": 0}

        def fake_listen_once(
            timeout: float = 5.0, phrase_time_limit: float = 10.0
        ) -> tuple[bool, str]:
            idx = step["idx"]
            step["idx"] += 1
            if idx == 0:
                return (True, "ruido ambiente inicial")
            if idx == 1:
                return (True, "Jarvis abre WhatsApp")
            if idx == 2:
                return (True, "dile hola")
            if idx == 3:
                return (True, "baja un poco")
            if idx == 4:
                # Deja vencer la ventana de seguimiento de 0.15s.
                time.sleep(0.22)
                return (True, "comentario suelto después de expirar")
            finished.set()
            time.sleep(0.05)
            return (False, "timeout")

        with (
            patch.object(
                listener,
                "get_status",
                return_value={
                    "available": True,
                    "backend": "sounddevice",
                    "microphones": ["Mic Prueba"],
                    "error": "",
                },
            ),
            patch.object(listener, "listen_once", side_effect=fake_listen_once),
        ):
            self.assertTrue(
                listener.start_wake_loop(
                    on_command=commands.append,
                    followup_window_sec=0.15,
                )
            )
            self.assertTrue(finished.wait(timeout=3.0))
            listener.stop_wake_loop()

        self.assertEqual(commands, ["abre WhatsApp", "dile hola", "baja un poco"])

    def test_is_echo_of_last_spoken_similarity_word_overlap_and_expiry(self) -> None:
        now = 100.0
        spoken = "¡Listo, ya voy abriendo Opera GX para ti!"

        # Similitud directa ignorando tildes y puntuación.
        self.assertTrue(
            is_echo_of_last_spoken(
                "Listo ya voy abriendo Opera GX para ti",
                spoken,
                last_spoken_end_time=98.0,
                now=now,
            )
        )
        # Solapamiento >= 60% de palabras con >= 4 palabras.
        self.assertTrue(
            is_echo_of_last_spoken(
                "ya voy abriendo opera gx",
                spoken,
                last_spoken_end_time=97.0,
                now=now,
            )
        )
        # Comando corto distinto no se descarta.
        self.assertFalse(
            is_echo_of_last_spoken(
                "abre YouTube",
                spoken,
                last_spoken_end_time=98.0,
                now=now,
            )
        )
        # Pasada la ventana de ~6s ya no se considera eco.
        self.assertFalse(
            is_echo_of_last_spoken(
                "Listo ya voy abriendo Opera GX para ti",
                spoken,
                last_spoken_end_time=92.0,
                now=now,
            )
        )

    def test_wake_loop_enforces_echo_cooldown_after_tts_end(self) -> None:
        cfg = AssistantConfig(wake_words=["jarvis"])
        last_spoken_end = time.monotonic()
        listener = VoiceListener(
            cfg,
            is_speaking=lambda: False,
            get_last_spoken=lambda: ("Hola", last_spoken_end),
            echo_cooldown_sec=0.25,
        )

        listen_timestamps: list[float] = []
        commands: list[str] = []
        got_cmd = threading.Event()

        def fake_listen_once(
            timeout: float = 5.0, phrase_time_limit: float = 10.0
        ) -> tuple[bool, str]:
            listen_timestamps.append(time.monotonic())
            if not got_cmd.is_set():
                return (True, "Jarvis abre Discord")
            time.sleep(0.05)
            return (False, "timeout")

        def handle_cmd(cmd: str) -> None:
            commands.append(cmd)
            got_cmd.set()

        with (
            patch.object(
                listener,
                "get_status",
                return_value={
                    "available": True,
                    "backend": "sounddevice",
                    "microphones": ["Mic Prueba"],
                    "error": "",
                },
            ),
            patch.object(listener, "listen_once", side_effect=fake_listen_once),
        ):
            self.assertTrue(listener.start_wake_loop(on_command=handle_cmd))
            self.assertTrue(got_cmd.wait(timeout=2.0))
            listener.stop_wake_loop()

        self.assertEqual(commands, ["abre Discord"])
        self.assertTrue(listen_timestamps)
        self.assertGreaterEqual(listen_timestamps[0] - last_spoken_end, 0.22)

    def test_wake_loop_discards_recent_echo_and_accepts_real_command(self) -> None:
        cfg = AssistantConfig(wake_words=["jarvis"])
        spoken_text = "¡Listo! Ya te abrí Opera GX y busqué música."
        spoken_end = time.monotonic() - 0.5
        listener = VoiceListener(
            cfg,
            is_speaking=lambda: False,
            get_last_spoken=lambda: (spoken_text, spoken_end),
            echo_cooldown_sec=0.0,
        )

        commands: list[str] = []
        done_event = threading.Event()
        scripted = iter(
            [
                (True, "Jarvis listo ya te abri Opera GX y busque musica"),
                (True, "Jarvis abre Spotify"),
            ]
        )

        def fake_listen_once(
            timeout: float = 5.0, phrase_time_limit: float = 10.0
        ) -> tuple[bool, str]:
            try:
                return next(scripted)
            except StopIteration:
                done_event.set()
                time.sleep(0.05)
                return (False, "timeout")

        with (
            patch.object(
                listener,
                "get_status",
                return_value={
                    "available": True,
                    "backend": "sounddevice",
                    "microphones": ["Mic Prueba"],
                    "error": "",
                },
            ),
            patch.object(listener, "listen_once", side_effect=fake_listen_once),
        ):
            self.assertTrue(
                listener.start_wake_loop(
                    on_command=commands.append,
                    followup_window_sec=12.0,
                )
            )
            self.assertTrue(done_event.wait(timeout=2.0))
            listener.stop_wake_loop()

        self.assertEqual(commands, ["abre Spotify"])

    def test_pcm16_to_wav_bytes_helper(self) -> None:
        raw = struct.pack("<4h", 0, 1000, -1000, 500)
        wav_data = pcm16_to_wav_bytes(raw, sample_rate=16000, channels=1)
        with wave.open(io.BytesIO(wav_data), "rb") as wf:
            self.assertEqual(wf.getnchannels(), 1)
            self.assertEqual(wf.getsampwidth(), 2)
            self.assertEqual(wf.getframerate(), 16000)
            self.assertEqual(wf.readframes(4), raw)


if __name__ == "__main__":
    unittest.main()
