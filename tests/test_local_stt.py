from __future__ import annotations

import subprocess
import sys
import tempfile
import threading
import types
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from asistente_voz import local_stt
from asistente_voz.config import AssistantConfig, DEFAULT_PERMISSIONS, load_config, save_config
from asistente_voz.local_stt import (
    LocalSTTEngine,
    LocalSTTError,
    find_whisper_cpp_executable,
    find_whisper_cpp_model,
    list_local_whisper_models,
    parse_whisper_cpp_output,
)
from asistente_voz.voice_stt import VoiceListener, pcm16_to_wav_bytes


def _make_sample_pcm(num_samples: int = 3200) -> bytes:
    """Genera PCM int16 mono sintético no vacío (0.2s a 16 kHz)."""
    return b"\x10\x02\xf0\xfd" * (num_samples // 2)


def _write_dummy_wav(path: Path, pcm_bytes: bytes | None = None) -> Path:
    data = pcm_bytes if pcm_bytes is not None else _make_sample_pcm()
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(data)
    return path


class TestDiscoveryAndParsing(unittest.TestCase):
    def test_list_local_whisper_models_filters_and_sorts(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            (root / "ggml-small.bin").write_bytes(b"bin1")
            (root / "GGML-BASE.BIN").write_bytes(b"bin2")
            (root / "notas.txt").write_text("ignorar", encoding="utf-8")
            (root / "modelo.gguf").write_bytes(b"gguf")
            (root / "subcarpeta.bin").mkdir()

            found = list_local_whisper_models(root)
            names = [Path(item).name for item in found]
            self.assertEqual(names, ["GGML-BASE.BIN", "ggml-small.bin"])

    def test_list_local_whisper_models_missing_dir_returns_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            missing = Path(tmpdir) / "no_existe"
            self.assertEqual(list_local_whisper_models(missing), [])

    def test_find_whisper_cpp_executable_explicit_and_runtime(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            runtime_dir = root / "runtime" / "whisper"
            runtime_dir.mkdir(parents=True)
            cli_exe = runtime_dir / "whisper-cli.exe"
            main_exe = runtime_dir / "main.exe"
            cli_exe.write_bytes(b"exe")
            main_exe.write_bytes(b"exe")

            # Ruta explícita de archivo y de directorio
            self.assertEqual(find_whisper_cpp_executable(main_exe), main_exe)
            self.assertEqual(find_whisper_cpp_executable(runtime_dir), cli_exe)
            self.assertIsNone(find_whisper_cpp_executable(root / "inexistente.exe"))

            # Autodescubrimiento en _APP_ROOT/runtime/whisper/
            with patch.object(local_stt, "_APP_ROOT", root), patch(
                "asistente_voz.local_stt.shutil.which", return_value=None
            ):
                self.assertEqual(find_whisper_cpp_executable(), cli_exe)

    def test_find_whisper_cpp_model_matching_priority(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            models_dir = Path(tmpdir)
            tiny = models_dir / "ggml-tiny.bin"
            small_q5 = models_dir / "ggml-small-q5_1.bin"
            small_exact = models_dir / "ggml-small.bin"
            for f in (tiny, small_q5, small_exact):
                f.write_bytes(b"weights")

            self.assertEqual(
                find_whisper_cpp_model(model="small", models_dir=models_dir),
                small_exact,
            )
            small_exact.unlink()
            self.assertEqual(
                find_whisper_cpp_model(model="small", models_dir=models_dir),
                small_q5,
            )
            # Fallback al primer modelo si el nombre pedido no coincide
            self.assertEqual(
                find_whisper_cpp_model(model="medium", models_dir=models_dir),
                small_q5,
            )
            # Ruta explícita de archivo
            self.assertEqual(
                find_whisper_cpp_model(model="small", model_path=tiny),
                tiny,
            )
            # Ruta explícita inexistente
            self.assertIsNone(
                find_whisper_cpp_model(model="small", model_path=models_dir / "missing.bin")
            )

    def test_parse_whisper_cpp_output_cleans_timestamps_logs_and_noise(self) -> None:
        raw = (
            "whisper_init_from_file_with_params_no_state: loading model\n"
            "system_info: n_threads = 4 / 8\n"
            "[00:00:00.000 --> 00:00:01.500]   Hola Jarvis,\n"
            "[00:00:01.500 --> 00:00:03.200]   ¿qué hora es?\n"
            "[BLANK_AUDIO]\n"
            "(silence)\n"
        )
        self.assertEqual(parse_whisper_cpp_output(raw), "Hola Jarvis, ¿qué hora es?")
        self.assertEqual(parse_whisper_cpp_output("[BLANK_AUDIO]\n"), "")
        self.assertEqual(parse_whisper_cpp_output("   \n  (Música) \n"), "")


class TestFasterWhisperBackend(unittest.TestCase):
    def _build_fake_fw_module(
        self,
        segments: list[Any] | None = None,
        transcribe_side_effect: Any = None,
    ) -> tuple[types.ModuleType, MagicMock, MagicMock]:
        fake_mod = types.ModuleType("faster_whisper")
        model_instance = MagicMock()
        if transcribe_side_effect is not None:
            model_instance.transcribe.side_effect = transcribe_side_effect
        else:
            segs = segments if segments is not None else [
                SimpleNamespace(text=" Hola Jarvis "),
                SimpleNamespace(text=" abre el navegador "),
            ]
            model_instance.transcribe.return_value = (iter(segs), SimpleNamespace(language="es"))

        model_cls = MagicMock(return_value=model_instance)
        fake_mod.WhisperModel = model_cls  # type: ignore[attr-defined]
        return fake_mod, model_cls, model_instance

    def test_faster_whisper_transcribe_wav_and_cache_thread_safe(self) -> None:
        fake_mod = types.ModuleType("faster_whisper")
        call_count = 0

        class _FakeModel:
            def __init__(self, target: str, device: str, compute_type: str) -> None:
                nonlocal call_count
                call_count += 1
                self.init_args = (target, device, compute_type)

            def transcribe(self, audio: Any, **kwargs: Any) -> tuple[list[Any], Any]:
                return (
                    [SimpleNamespace(text="abre spotify")],
                    SimpleNamespace(language=kwargs.get("language")),
                )

        fake_mod.WhisperModel = _FakeModel  # type: ignore[attr-defined]

        with tempfile.TemporaryDirectory() as tmpdir, patch.dict(
            sys.modules, {"faster_whisper": fake_mod}
        ):
            wav_file = _write_dummy_wav(Path(tmpdir) / "cmd.wav")
            engine = LocalSTTEngine(
                backend="faster_whisper",
                model="small",
                language="es-ES",
                device="cpu",
                compute_type="int8",
            )
            self.assertTrue(engine.is_available())
            status = engine.get_status()
            self.assertEqual(status["backend"], "faster_whisper")
            self.assertIn("faster_whisper", status["available_backends"])
            self.assertIn("faster-whisper", status["status_text"])

            results: list[str] = []
            errors: list[Exception] = []

            def _worker() -> None:
                try:
                    results.append(engine.transcribe_wav(wav_file))
                except Exception as exc:  # pragma: no cover
                    errors.append(exc)

            threads = [threading.Thread(target=_worker) for _ in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

            self.assertFalse(errors)
            self.assertEqual(results, ["abre spotify"] * 4)
            self.assertEqual(call_count, 1)

            # Al descargar y volver a transcribir, sí debe recargar el modelo.
            engine.unload()
            self.assertEqual(engine.transcribe_wav(wav_file), "abre spotify")
            self.assertEqual(call_count, 2)

    def test_faster_whisper_transcribe_pcm_numpy_and_wav_fallback(self) -> None:
        fake_mod, model_cls, model_instance = self._build_fake_fw_module(
            segments=[SimpleNamespace(text="sube el volumen")]
        )
        pcm = _make_sample_pcm()

        with patch.dict(sys.modules, {"faster_whisper": fake_mod}):
            engine = LocalSTTEngine(backend="faster_whisper", language="es-MX")
            text = engine.transcribe_pcm(pcm, sample_rate=16000, channels=1, sample_width=2)
            self.assertEqual(text, "sube el volumen")
            model_cls.assert_called_once_with("small", device="cpu", compute_type="int8")

            first_audio_arg = model_instance.transcribe.call_args.args[0]
            if local_stt.np is not None:
                self.assertEqual(getattr(first_audio_arg, "dtype", None), local_stt.np.float32)
            self.assertEqual(model_instance.transcribe.call_args.kwargs.get("language"), "es")

            # Fallback a archivo WAV temporal cuando numpy no está o cambia el sample_rate
            model_instance.transcribe.reset_mock()
            model_instance.transcribe.return_value = (
                [SimpleNamespace(text="pon música")],
                SimpleNamespace(language="es"),
            )
            seen_paths: list[Path] = []

            def _capture_wav(audio: Any, **kwargs: Any) -> tuple[list[Any], Any]:
                p = Path(str(audio))
                self.assertTrue(p.is_file())
                seen_paths.append(p)
                return ([SimpleNamespace(text="pon música")], None)

            model_instance.transcribe.side_effect = _capture_wav
            with patch.object(local_stt, "np", None):
                text2 = engine.transcribe_pcm(pcm, sample_rate=16000, channels=1, sample_width=2)
            self.assertEqual(text2, "pon música")
            self.assertEqual(len(seen_paths), 1)
            self.assertFalse(seen_paths[0].exists())  # El WAV temporal fue borrado

    def test_faster_whisper_typeerror_fallback_and_errors(self) -> None:
        calls: list[dict[str, Any]] = []

        def _strict_transcribe(audio: Any, language: str | None = None) -> list[Any]:
            calls.append({"audio": audio, "language": language})
            return [SimpleNamespace(text="hola mundo")]

        fake_mod, _, _ = self._build_fake_fw_module(transcribe_side_effect=_strict_transcribe)
        with tempfile.TemporaryDirectory() as tmpdir, patch.dict(
            sys.modules, {"faster_whisper": fake_mod}
        ):
            wav_file = _write_dummy_wav(Path(tmpdir) / "a.wav")
            engine = LocalSTTEngine(backend="faster_whisper", language="es")
            self.assertEqual(engine.transcribe_wav(wav_file), "hola mundo")
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0]["language"], "es")

        # Error al transcribir devuelve LocalSTTError en español
        fake_mod_err, _, _ = self._build_fake_fw_module(
            transcribe_side_effect=RuntimeError("boom")
        )
        with tempfile.TemporaryDirectory() as tmpdir, patch.dict(
            sys.modules, {"faster_whisper": fake_mod_err}
        ):
            wav_file = _write_dummy_wav(Path(tmpdir) / "b.wav")
            engine = LocalSTTEngine(backend="faster_whisper")
            with self.assertRaises(LocalSTTError) as ctx:
                engine.transcribe_wav(wav_file)
            self.assertIn("faster-whisper", str(ctx.exception))


class TestWhisperCppBackend(unittest.TestCase):
    def test_whisper_cpp_transcribe_pcm_invokes_subprocess_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bin_dir = root / "runtime" / "whisper"
            models_dir = root / "data" / "models" / "whisper"
            bin_dir.mkdir(parents=True)
            models_dir.mkdir(parents=True)

            exe = bin_dir / "whisper-cli.exe"
            model_file = models_dir / "ggml-small.bin"
            exe.write_bytes(b"fake-exe")
            model_file.write_bytes(b"fake-ggml")

            captured_cmd: list[str] = []
            captured_flags: list[int] = []
            wav_seen: list[Path] = []

            def _fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
                captured_cmd.extend(cmd)
                captured_flags.append(int(kwargs.get("creationflags", 0)))
                f_idx = cmd.index("-f")
                wav_path = Path(cmd[f_idx + 1])
                wav_seen.append(wav_path)
                self.assertTrue(wav_path.is_file())
                with wave.open(str(wav_path), "rb") as wf:
                    self.assertEqual(wf.getframerate(), 16000)
                    self.assertEqual(wf.getnchannels(), 1)
                    self.assertEqual(wf.getsampwidth(), 2)
                return subprocess.CompletedProcess(
                    args=cmd,
                    returncode=0,
                    stdout=b"[00:00:00.000 --> 00:00:01.800]  Abre Discord por favor\n",
                    stderr=b"",
                )

            with patch.object(local_stt, "_APP_ROOT", root), patch(
                "asistente_voz.local_stt.is_faster_whisper_available", return_value=False
            ), patch("asistente_voz.local_stt.subprocess.run", side_effect=_fake_run):
                engine = LocalSTTEngine(backend="auto", model="small", language="es-ES")
                self.assertTrue(engine.is_available())
                status = engine.get_status()
                self.assertEqual(status["backend"], "whisper_cpp")
                self.assertEqual(status["whisper_cpp_binary"], str(exe))
                self.assertEqual(status["whisper_cpp_model"], str(model_file))

                result = engine.transcribe_pcm(_make_sample_pcm())
                self.assertEqual(result, "Abre Discord por favor")
                self.assertEqual(captured_cmd[0], str(exe))
                self.assertIn("-m", captured_cmd)
                self.assertIn(str(model_file), captured_cmd)
                self.assertIn("-l", captured_cmd)
                self.assertIn("es", captured_cmd)
                self.assertEqual(
                    captured_flags[0],
                    getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                self.assertEqual(len(wav_seen), 1)
                self.assertFalse(wav_seen[0].exists())

    def test_whisper_cpp_handles_nonzero_exit_and_timeout(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            exe = root / "whisper-cli.exe"
            model_file = root / "ggml-base.bin"
            wav_file = _write_dummy_wav(root / "sample.wav")
            exe.write_bytes(b"exe")
            model_file.write_bytes(b"ggml")

            engine = LocalSTTEngine(
                backend="whisper_cpp",
                binary_path=exe,
                model_path=model_file,
                timeout=10.0,
            )

            fail_proc = subprocess.CompletedProcess(
                args=[str(exe)],
                returncode=2,
                stdout=b"",
                stderr=b"error: failed to load model\n",
            )
            with patch("asistente_voz.local_stt.subprocess.run", return_value=fail_proc):
                with self.assertRaises(LocalSTTError) as ctx:
                    engine.transcribe_wav(wav_file)
                self.assertIn("código 2", str(ctx.exception))
                self.assertIn("failed to load model", str(ctx.exception))

            with patch(
                "asistente_voz.local_stt.subprocess.run",
                side_effect=subprocess.TimeoutExpired(cmd=[str(exe)], timeout=10.0),
            ):
                with self.assertRaises(LocalSTTError) as ctx_timeout:
                    engine.transcribe_wav(wav_file)
                self.assertIn("Tiempo de espera agotado", str(ctx_timeout.exception))


class TestAvailabilityAndEdgeCases(unittest.TestCase):
    def test_unavailable_status_and_clean_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            empty_root = Path(tmpdir)
            with patch.object(local_stt, "_APP_ROOT", empty_root), patch(
                "asistente_voz.local_stt.is_faster_whisper_available", return_value=False
            ), patch("asistente_voz.local_stt.shutil.which", return_value=None):
                engine = LocalSTTEngine(backend="auto", models_dir=empty_root / "models")
                self.assertFalse(engine.is_available())
                status = engine.get_status()
                self.assertFalse(status["available"])
                self.assertEqual(status["backend"], "none")
                self.assertEqual(status["available_backends"], [])
                self.assertTrue(status["error"])
                self.assertIn("no disponible", status["status_text"].lower())

                # Audio vacío devuelve "" incluso sin backend
                self.assertEqual(engine.transcribe_pcm(b""), "")
                self.assertEqual(engine.transcribe_pcm(b"\x00"), "")

                with self.assertRaises(LocalSTTError):
                    engine.transcribe_pcm(_make_sample_pcm())

    def test_auto_prefers_whisper_cpp_when_bin_model_configured(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            exe = root / "whisper-cli.exe"
            model_file = root / "ggml-small.bin"
            exe.write_bytes(b"exe")
            model_file.write_bytes(b"ggml")

            with patch(
                "asistente_voz.local_stt.is_faster_whisper_available", return_value=True
            ):
                engine = LocalSTTEngine(
                    backend="auto",
                    binary_path=exe,
                    model_path=model_file,
                )
                status = engine.get_status()
                self.assertTrue(status["available"])
                self.assertEqual(status["backend"], "whisper_cpp")

    def test_invalid_inputs_raise_clean_spanish_exceptions(self) -> None:
        engine = LocalSTTEngine(backend="invalido")
        self.assertFalse(engine.is_available())
        self.assertIn("desconocido", engine.get_status()["error"].lower())

        with self.assertRaises(ValueError):
            engine.transcribe_pcm(_make_sample_pcm(), sample_rate=0)
        with self.assertRaises(ValueError):
            engine.transcribe_pcm(_make_sample_pcm(), channels=0)
        with self.assertRaises(ValueError):
            engine.transcribe_pcm(_make_sample_pcm(), sample_width=5)
        with self.assertRaises(FileNotFoundError):
            engine.transcribe_wav("C:/ruta/que/no/existe_jarvis.wav")


class TestPhase2ConfigAndVoiceSTTWiring(unittest.TestCase):
    def test_config_defaults_and_roundtrip_for_new_phase2_fields(self) -> None:
        self.assertIn("screen_vision", DEFAULT_PERMISSIONS)
        self.assertFalse(DEFAULT_PERMISSIONS["screen_vision"])

        defaults = AssistantConfig()
        self.assertFalse(defaults.permissions["screen_vision"])
        self.assertEqual(defaults.stt_engine, "google")
        self.assertEqual(defaults.local_stt_backend, "auto")
        self.assertEqual(defaults.local_stt_model, "small")
        self.assertEqual(defaults.local_stt_model_path, "")
        self.assertEqual(defaults.local_stt_binary_path, "")
        self.assertTrue(defaults.streaming_tts_enabled)
        self.assertTrue(defaults.minimize_to_tray)
        self.assertEqual(defaults.global_hotkey, "ctrl+alt+space")
        self.assertTrue(defaults.check_updates_on_startup)
        self.assertEqual(defaults.weather_city, "")

        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = Path(tmpdir) / "config.json"
            custom = AssistantConfig(
                stt_engine="local",
                local_stt_backend="whisper_cpp",
                local_stt_model="base",
                local_stt_model_path="C:/models/ggml-base.bin",
                local_stt_binary_path="C:/whisper/whisper-cli.exe",
                streaming_tts_enabled=False,
                minimize_to_tray=False,
                global_hotkey="ctrl+shift+j",
                check_updates_on_startup=False,
                weather_city="Madrid",
            )
            custom.permissions["screen_vision"] = True
            save_config(custom, cfg_path)

            loaded = load_config(cfg_path)
            self.assertTrue(loaded.permissions["screen_vision"])
            self.assertEqual(loaded.stt_engine, "local")
            self.assertEqual(loaded.local_stt_backend, "whisper_cpp")
            self.assertEqual(loaded.local_stt_model, "base")
            self.assertEqual(loaded.local_stt_model_path, "C:/models/ggml-base.bin")
            self.assertEqual(loaded.local_stt_binary_path, "C:/whisper/whisper-cli.exe")
            self.assertFalse(loaded.streaming_tts_enabled)
            self.assertFalse(loaded.minimize_to_tray)
            self.assertEqual(loaded.global_hotkey, "ctrl+shift+j")
            self.assertFalse(loaded.check_updates_on_startup)
            self.assertEqual(loaded.weather_city, "Madrid")

    def test_legacy_config_json_preserves_existing_and_fills_new_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = Path(tmpdir) / "legacy.json"
            cfg_path.write_text(
                '{"assistant_name": "Viernes", "permissions": {"open_apps": false}}',
                encoding="utf-8",
            )
            loaded = load_config(cfg_path)
            self.assertEqual(loaded.assistant_name, "Viernes")
            self.assertFalse(loaded.permissions["open_apps"])
            self.assertFalse(loaded.permissions["screen_vision"])
            self.assertEqual(loaded.stt_engine, "google")
            self.assertEqual(loaded.local_stt_backend, "auto")
            self.assertEqual(loaded.local_stt_model, "small")
            self.assertTrue(loaded.streaming_tts_enabled)
            self.assertTrue(loaded.minimize_to_tray)
            self.assertEqual(loaded.global_hotkey, "ctrl+alt+space")
            self.assertTrue(loaded.check_updates_on_startup)
            self.assertEqual(loaded.weather_city, "")

    def test_voice_listener_google_mode_skips_local_stt(self) -> None:
        cfg = AssistantConfig(stt_engine="google")
        listener = VoiceListener(cfg)
        wav_bytes = pcm16_to_wav_bytes(_make_sample_pcm())

        with patch.object(
            listener, "_transcribe_wav_bytes_local"
        ) as mock_local, patch.object(
            listener, "_transcribe_wav_bytes_google", return_value=(True, "hola google")
        ) as mock_google:
            ok, text = listener._transcribe_wav_bytes(wav_bytes)

        self.assertTrue(ok)
        self.assertEqual(text, "hola google")
        mock_local.assert_not_called()
        mock_google.assert_called_once_with(wav_bytes)

    def test_voice_listener_local_mode_uses_local_or_returns_spanish_hint(self) -> None:
        cfg = AssistantConfig(stt_engine="local", local_stt_backend="faster_whisper")
        listener = VoiceListener(cfg)
        wav_bytes = pcm16_to_wav_bytes(_make_sample_pcm())

        fake_engine = MagicMock()
        fake_engine.get_status.return_value = {"available": True, "error": ""}
        fake_engine.transcribe_pcm.return_value = "abre el navegador"

        with patch.object(
            listener, "_get_local_stt_engine", return_value=fake_engine
        ), patch.object(listener, "_transcribe_wav_bytes_google") as mock_google:
            ok, text = listener._transcribe_wav_bytes(wav_bytes)

        self.assertTrue(ok)
        self.assertEqual(text, "abre el navegador")
        fake_engine.transcribe_pcm.assert_called_once()
        mock_google.assert_not_called()

        # Cuando local no está disponible en modo 'local', devuelve pista clara sin Google
        unavailable_engine = MagicMock()
        unavailable_engine.get_status.return_value = {
            "available": False,
            "error": "No hay ningún motor STT local disponible.",
        }
        with patch.object(
            listener, "_get_local_stt_engine", return_value=unavailable_engine
        ), patch.object(listener, "_transcribe_wav_bytes_google") as mock_google:
            ok2, msg2 = listener._transcribe_wav_bytes(wav_bytes)

        self.assertFalse(ok2)
        self.assertIn("STT local", msg2)
        mock_google.assert_not_called()

    def test_voice_listener_auto_mode_prefers_local_and_falls_back_to_google(self) -> None:
        cfg = AssistantConfig(stt_engine="auto")
        listener = VoiceListener(cfg)
        wav_bytes = pcm16_to_wav_bytes(_make_sample_pcm())

        # 1) Local disponible y con texto -> no usa Google
        ok_engine = MagicMock()
        ok_engine.get_status.return_value = {"available": True, "error": ""}
        ok_engine.transcribe_pcm.return_value = "pon música"
        with patch.object(
            listener, "_get_local_stt_engine", return_value=ok_engine
        ), patch.object(listener, "_transcribe_wav_bytes_google") as mock_google:
            ok, text = listener._transcribe_wav_bytes(wav_bytes)
        self.assertTrue(ok)
        self.assertEqual(text, "pon música")
        mock_google.assert_not_called()

        # 2) Local no disponible -> fallback a Google
        no_engine = MagicMock()
        no_engine.get_status.return_value = {"available": False, "error": "sin motor"}
        with patch.object(
            listener, "_get_local_stt_engine", return_value=no_engine
        ), patch.object(
            listener, "_transcribe_wav_bytes_google", return_value=(True, "desde google")
        ) as mock_google:
            ok2, text2 = listener._transcribe_wav_bytes(wav_bytes)
        self.assertTrue(ok2)
        self.assertEqual(text2, "desde google")
        mock_google.assert_called_once()

        # 3) Local devuelve vacío o lanza error -> fallback a Google
        err_engine = MagicMock()
        err_engine.get_status.return_value = {"available": True, "error": ""}
        err_engine.transcribe_pcm.side_effect = LocalSTTError("fallo local")
        with patch.object(
            listener, "_get_local_stt_engine", return_value=err_engine
        ), patch.object(
            listener, "_transcribe_wav_bytes_google", return_value=(True, "rescate google")
        ) as mock_google:
            ok3, text3 = listener._transcribe_wav_bytes(wav_bytes)
        self.assertTrue(ok3)
        self.assertEqual(text3, "rescate google")
        mock_google.assert_called_once()


if __name__ == "__main__":
    unittest.main()
