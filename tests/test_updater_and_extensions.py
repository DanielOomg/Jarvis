from __future__ import annotations

import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from asistente_voz.brain import PERMISSION_LABELS, CommandBrain
from asistente_voz.config import AssistantConfig
from asistente_voz.intent_extensions import ExtendedCommandRouter, parse_extended_intent
from asistente_voz.models import Intent
from asistente_voz.updater import (
    APP_VERSION,
    GITHUB_REPO,
    UpdateInfo,
    check_for_updates,
    download_update,
    is_newer_version,
    launch_installer,
    parse_version,
)


class _FakeHTTPResponse:
    def __init__(self, body: bytes, headers: dict[str, str] | None = None) -> None:
        self._stream = io.BytesIO(body)
        self.headers = headers or {}

    def read(self, size: int = -1) -> bytes:
        return self._stream.read(size)

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False


class TestUpdater(unittest.TestCase):
    def test_constants_match_project(self) -> None:
        self.assertEqual(APP_VERSION, "5.5.0")
        self.assertEqual(GITHUB_REPO, "DanielOomg/Jarvis")

    def test_parse_version_variants(self) -> None:
        self.assertEqual(parse_version("5.0.0"), (5, 0, 0))
        self.assertEqual(parse_version("v5.1.2"), (5, 1, 2))
        self.assertEqual(parse_version("V6.0"), (6, 0))
        self.assertEqual(parse_version("v5.2.3-beta.1"), (5, 2, 3))
        self.assertEqual(parse_version("5.0.1+build.42"), (5, 0, 1))
        self.assertEqual(parse_version(""), (0,))
        self.assertEqual(parse_version("invalid"), (0,))

    def test_is_newer_version(self) -> None:
        self.assertTrue(is_newer_version("5.0.1", "5.0.0"))
        self.assertTrue(is_newer_version("v5.1.0", "5.0.9"))
        self.assertTrue(is_newer_version("6.0", "5.9.9"))
        self.assertTrue(is_newer_version("5.1", "5.0.9"))
        self.assertFalse(is_newer_version("5.0.0", "5.0.0"))
        self.assertFalse(is_newer_version("v5.0", "5.0.0"))
        self.assertFalse(is_newer_version("4.9.9", "5.0.0"))

    @patch("asistente_voz.updater.urllib.request.urlopen")
    def test_check_for_updates_finds_new_release_and_installer(self, mock_urlopen: MagicMock) -> None:
        payload = {
            "tag_name": "v5.2.0",
            "html_url": "https://github.com/DanielOomg/Jarvis/releases/tag/v5.2.0",
            "body": "Mejoras de voz y Mini-HUD.",
            "assets": [
                {
                    "name": "checksums.txt",
                    "browser_download_url": "https://example.com/checksums.txt",
                },
                {
                    "name": "Jarvis-Setup.exe",
                    "browser_download_url": "https://example.com/Jarvis-Setup.exe",
                },
            ],
        }
        mock_urlopen.return_value = _FakeHTTPResponse(json.dumps(payload).encode("utf-8"))

        info = check_for_updates(current_version="5.0.0")
        self.assertTrue(info.has_update)
        self.assertEqual(info.current_version, "5.0.0")
        self.assertEqual(info.latest_version, "5.2.0")
        self.assertEqual(info.asset_name, "Jarvis-Setup.exe")
        self.assertEqual(info.download_url, "https://example.com/Jarvis-Setup.exe")
        self.assertEqual(info.release_url, "https://github.com/DanielOomg/Jarvis/releases/tag/v5.2.0")
        self.assertIn("Mini-HUD", info.release_notes)
        self.assertEqual(info.error, "")

    @patch("asistente_voz.updater.urllib.request.urlopen")
    def test_check_for_updates_up_to_date(self, mock_urlopen: MagicMock) -> None:
        payload = {
            "tag_name": "v5.0.0",
            "html_url": "https://github.com/DanielOomg/Jarvis/releases/tag/v5.0.0",
            "body": "",
            "assets": [],
        }
        mock_urlopen.return_value = _FakeHTTPResponse(json.dumps(payload).encode("utf-8"))

        info = check_for_updates(current_version="5.0.0")
        self.assertFalse(info.has_update)
        self.assertEqual(info.latest_version, "5.0.0")
        self.assertEqual(info.error, "")

    @patch("asistente_voz.updater.urllib.request.urlopen")
    def test_check_for_updates_handles_http_and_network_errors(self, mock_urlopen: MagicMock) -> None:
        mock_urlopen.side_effect = urllib.error.HTTPError(
            url="https://api.github.com/repos/DanielOomg/Jarvis/releases/latest",
            code=404,
            msg="Not Found",
            hdrs=None,
            fp=None,
        )
        info_http = check_for_updates(current_version="5.0.0")
        self.assertFalse(info_http.has_update)
        self.assertIn("404", info_http.error)

        mock_urlopen.side_effect = urllib.error.URLError("offline")
        info_net = check_for_updates(current_version="5.0.0")
        self.assertFalse(info_net.has_update)
        self.assertIn("GitHub", info_net.error)

    @patch("asistente_voz.updater.urllib.request.urlopen")
    def test_download_update_streams_and_reports_progress(self, mock_urlopen: MagicMock) -> None:
        content = b"MZ" + b"J" * 1024
        mock_urlopen.return_value = _FakeHTTPResponse(
            content,
            headers={"Content-Length": str(len(content))},
        )
        info = UpdateInfo(
            current_version="5.0.0",
            latest_version="5.1.0",
            has_update=True,
            download_url="https://example.com/Jarvis-Setup.exe",
            asset_name="Jarvis-Setup.exe",
        )
        progress_events: list[tuple[int, int]] = []

        with tempfile.TemporaryDirectory() as tmp:
            path = download_update(
                info,
                dest_dir=Path(tmp),
                progress_callback=lambda done, total: progress_events.append((done, total)),
            )
            self.assertTrue(path.is_file())
            self.assertEqual(path.name, "Jarvis-Setup.exe")
            self.assertEqual(path.read_bytes(), content)
            self.assertFalse((Path(tmp) / "Jarvis-Setup.exe.part").exists())
            self.assertTrue(progress_events)
            self.assertEqual(progress_events[-1], (len(content), len(content)))

    def test_download_update_raises_without_url(self) -> None:
        info = UpdateInfo(current_version="5.0.0", latest_version="5.1.0", has_update=True)
        with self.assertRaises(ValueError):
            download_update(info)

    @patch("asistente_voz.updater.subprocess.Popen")
    def test_launch_installer(self, mock_popen: MagicMock) -> None:
        self.assertFalse(launch_installer(Path("C:/nonexistent/Jarvis-Setup.exe")))
        mock_popen.assert_not_called()

        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "Jarvis-Setup.exe"
            exe.write_bytes(b"MZ")
            self.assertTrue(launch_installer(exe))
            mock_popen.assert_called_once()
            self.assertEqual(mock_popen.call_args[0][0], [str(exe)])

            mock_popen.side_effect = OSError("cannot launch")
            self.assertFalse(launch_installer(exe))


class TestParseExtendedIntent(unittest.TestCase):
    def test_screen_vision_phrases(self) -> None:
        phrases = [
            ("mira mi pantalla", "analyze"),
            ("qué ves en mi pantalla", "analyze"),
            ("qué es este error en pantalla", "error"),
            ("analiza mi pantalla", "analyze"),
            ("resume lo que estoy viendo", "summarize"),
        ]
        for phrase, expected_mode in phrases:
            with self.subTest(phrase=phrase):
                intent = parse_extended_intent(phrase)
                self.assertIsNotNone(intent)
                self.assertEqual(intent.kind, "screen_vision")
                self.assertEqual(intent.extra.get("mode"), expected_mode)

    def test_clipboard_phrases(self) -> None:
        cases = [
            ("lee el portapapeles", "read", ""),
            ("qué tengo copiado", "read", ""),
            ("resume lo que copié", "summarize", ""),
            ("traduce el portapapeles al inglés", "translate", "inglés"),
            ("traduce lo que tengo copiado al francés", "translate", "francés"),
            ("corrige lo que tengo copiado", "proofread", ""),
            ("explica el portapapeles", "explain", ""),
        ]
        for phrase, expected_target, expected_query in cases:
            with self.subTest(phrase=phrase):
                intent = parse_extended_intent(phrase)
                self.assertIsNotNone(intent)
                self.assertEqual(intent.kind, "clipboard_action")
                self.assertEqual(intent.target, expected_target)
                if expected_query:
                    self.assertEqual(intent.query, expected_query)

    def test_timer_and_pomodoro_phrases(self) -> None:
        intent = parse_extended_intent("pon un temporizador de 15 minutos")
        self.assertIsNotNone(intent)
        self.assertEqual(intent.kind, "timer_action")
        self.assertEqual(intent.target, "add_timer")
        self.assertEqual(intent.amount, "15 minutos")

        intent = parse_extended_intent("avísame en 10 minutos que apague el horno")
        self.assertIsNotNone(intent)
        self.assertEqual(intent.kind, "timer_action")
        self.assertEqual(intent.target, "add_timer")
        self.assertEqual(intent.amount, "10 minutos")
        self.assertEqual(intent.query, "apague el horno")

        intent = parse_extended_intent("alarma a las 18:30")
        self.assertIsNotNone(intent)
        self.assertEqual(intent.kind, "timer_action")
        self.assertEqual(intent.target, "add_alarm")
        self.assertEqual(intent.amount, "18:30")

        intent = parse_extended_intent("inicia pomodoro")
        self.assertIsNotNone(intent)
        self.assertEqual(intent.kind, "timer_action")
        self.assertEqual(intent.target, "start_pomodoro")

        intent = parse_extended_intent("detén el pomodoro")
        self.assertIsNotNone(intent)
        self.assertEqual(intent.kind, "timer_action")
        self.assertEqual(intent.target, "stop_pomodoro")

        intent = parse_extended_intent("cuánto falta del temporizador")
        self.assertIsNotNone(intent)
        self.assertEqual(intent.kind, "timer_action")
        self.assertEqual(intent.target, "list_timers")

        intent = parse_extended_intent("cancela el temporizador")
        self.assertIsNotNone(intent)
        self.assertEqual(intent.kind, "timer_action")
        self.assertEqual(intent.target, "cancel_timer")

    def test_system_extra_phrases(self) -> None:
        intent = parse_extended_intent("sube el brillo")
        self.assertIsNotNone(intent)
        self.assertEqual(intent.kind, "system_extra")
        self.assertEqual(intent.target, "brightness_up")

        intent = parse_extended_intent("baja el brillo")
        self.assertIsNotNone(intent)
        self.assertEqual(intent.kind, "system_extra")
        self.assertEqual(intent.target, "brightness_down")

        intent = parse_extended_intent("pon el brillo al 50%")
        self.assertIsNotNone(intent)
        self.assertEqual(intent.kind, "system_extra")
        self.assertEqual(intent.target, "brightness_set")
        self.assertEqual(intent.extra.get("level"), 50)

        intent = parse_extended_intent("toma una captura de pantalla")
        self.assertIsNotNone(intent)
        self.assertEqual(intent.kind, "system_extra")
        self.assertEqual(intent.target, "screenshot")

        for phrase in ("estado del pc", "cuánta ram tengo", "cuánta batería queda"):
            with self.subTest(phrase=phrase):
                intent = parse_extended_intent(phrase)
                self.assertIsNotNone(intent)
                self.assertEqual(intent.kind, "system_extra")
                self.assertEqual(intent.target, "pc_status")

        intent = parse_extended_intent("qué clima hace")
        self.assertIsNotNone(intent)
        self.assertEqual(intent.kind, "system_extra")
        self.assertEqual(intent.target, "weather")
        self.assertEqual(intent.query, "")

        intent = parse_extended_intent("clima en Madrid")
        self.assertIsNotNone(intent)
        self.assertEqual(intent.kind, "system_extra")
        self.assertEqual(intent.target, "weather")
        self.assertEqual(intent.query, "Madrid")

    def test_dictation_phrases(self) -> None:
        intent = parse_extended_intent("dicta hola cómo estás")
        self.assertIsNotNone(intent)
        self.assertEqual(intent.kind, "dictation_action")
        self.assertEqual(intent.target, "dictate_once")
        self.assertEqual(intent.query, "hola cómo estás")

        intent = parse_extended_intent("modo dictado")
        self.assertIsNotNone(intent)
        self.assertEqual(intent.kind, "dictation_action")
        self.assertEqual(intent.target, "start_dictation")

        intent = parse_extended_intent("terminar dictado")
        self.assertIsNotNone(intent)
        self.assertEqual(intent.kind, "dictation_action")
        self.assertEqual(intent.target, "stop_dictation")

    def test_app_update_phrases(self) -> None:
        for phrase in ("busca actualizaciones", "hay una versión nueva de jarvis"):
            with self.subTest(phrase=phrase):
                intent = parse_extended_intent(phrase)
                self.assertIsNotNone(intent)
                self.assertEqual(intent.kind, "app_update")
                self.assertEqual(intent.target, "check")

    def test_hud_toggle_phrases(self) -> None:
        self.assertEqual(parse_extended_intent("abre el mini hud").target, "show_hud")
        self.assertEqual(parse_extended_intent("oculta el mini hud").target, "hide_hud")
        self.assertEqual(parse_extended_intent("minimiza a la bandeja").target, "minimize_to_tray")

    def test_non_extended_commands_return_none(self) -> None:
        for phrase in ("", "   ", "abre Google Chrome", "qué hora es", "hola buenas tardes"):
            with self.subTest(phrase=phrase):
                self.assertIsNone(parse_extended_intent(phrase))

    def test_politeness_prefix_is_stripped(self) -> None:
        intent = parse_extended_intent("oye jarvis por favor sube el brillo")
        self.assertIsNotNone(intent)
        self.assertEqual(intent.kind, "system_extra")
        self.assertEqual(intent.target, "brightness_up")


class TestExtendedCommandRouter(unittest.TestCase):
    def _make_config(self, **perms: bool) -> SimpleNamespace:
        return SimpleNamespace(permissions=perms)

    def test_screen_vision_permission_and_dispatch(self) -> None:
        vision_fn = MagicMock(return_value=(True, "Veo una terminal con un error de sintaxis."))

        # Denegado si screen_vision no está habilitado en config
        router_denied = ExtendedCommandRouter(
            screen_vision_fn=vision_fn,
            config=self._make_config(screen_vision=False),
        )
        res_denied = router_denied.handle_text("mira mi pantalla")
        self.assertIsNotNone(res_denied)
        self.assertFalse(res_denied.ok)
        self.assertEqual(res_denied.details.get("permission_denied"), "screen_vision")
        vision_fn.assert_not_called()

        # Permitido cuando screen_vision=True
        router_allowed = ExtendedCommandRouter(
            screen_vision_fn=vision_fn,
            config=self._make_config(screen_vision=True),
        )
        res_ok = router_allowed.handle_text("qué es este error en pantalla")
        self.assertIsNotNone(res_ok)
        self.assertTrue(res_ok.ok)
        self.assertIn("terminal", res_ok.message)
        vision_fn.assert_called_once()

    def test_clipboard_dispatch(self) -> None:
        clip = MagicMock()
        clip.read_clipboard.return_value = "Texto copiado de prueba"
        clip.transform_clipboard.return_value = (True, "Translated text")
        ai_cb = MagicMock(return_value="Translated text")

        router = ExtendedCommandRouter(clipboard_assistant=clip, ai_text_callback=ai_cb)

        res_read = router.handle_text("lee el portapapeles")
        self.assertTrue(res_read.ok)
        self.assertEqual(res_read.message, "Texto copiado de prueba")

        res_tr = router.handle_text("traduce el portapapeles al inglés")
        self.assertTrue(res_tr.ok)
        self.assertEqual(res_tr.message, "Translated text")
        clip.transform_clipboard.assert_called_once_with(
            "translate",
            ai_cb,
            target_lang="inglés",
            replace=False,
        )

    def test_timer_dispatch(self) -> None:
        tm = MagicMock()
        tm.add_timer.return_value = "Temporizador de 10 minutos creado."
        tm.add_alarm.return_value = "Alarma programada para las 18:30."
        tm.start_pomodoro.return_value = "Pomodoro iniciado (25/5)."
        tm.stop_pomodoro.return_value = "Pomodoro detenido."
        tm.format_active_spanish.return_value = "Quedan 9 minutos."
        tm.cancel_timer.return_value = "Temporizador cancelado."

        router = ExtendedCommandRouter(timer_manager=tm)

        r1 = router.handle_text("avísame en 10 minutos que apague el horno")
        self.assertTrue(r1.ok)
        tm.add_timer.assert_called_once_with(600, label="apague el horno")

        r2 = router.handle_text("alarma a las 18:30")
        self.assertTrue(r2.ok)
        tm.add_alarm.assert_called_once_with("18:30", label="")

        r3 = router.handle_text("inicia pomodoro")
        self.assertTrue(r3.ok)
        tm.start_pomodoro.assert_called_once_with(work_min=25, break_min=5, cycles=4)

        self.assertTrue(router.handle_text("detén el pomodoro").ok)
        self.assertTrue(router.handle_text("cuánto falta del temporizador").ok)
        self.assertTrue(router.handle_text("cancela el temporizador").ok)

    def test_system_extra_dispatch_and_permissions(self) -> None:
        extras = MagicMock()
        extras.adjust_brightness.return_value = (True, "Brillo ajustado.")
        extras.set_brightness.return_value = (True, "Brillo al 50%.")
        extras.take_screenshot.return_value = (True, "Captura guardada.", Path("C:/img.png"))
        extras.format_pc_status_spanish.return_value = "CPU 12%, RAM 45%."
        extras.get_weather.return_value = (True, "En Madrid hay 22°C y sol.")

        router = ExtendedCommandRouter(
            config=self._make_config(system_controls=True, web_search=True),
            system_extras_module=extras,
        )
        self.assertTrue(router.handle_text("sube el brillo").ok)
        extras.adjust_brightness.assert_called_with(15)

        self.assertTrue(router.handle_text("baja el brillo").ok)
        extras.adjust_brightness.assert_called_with(-15)

        self.assertTrue(router.handle_text("pon el brillo al 50%").ok)
        extras.set_brightness.assert_called_with(50)

        shot = router.handle_text("toma una captura de pantalla")
        self.assertTrue(shot.ok)
        self.assertEqual(shot.details.get("path"), str(Path("C:/img.png")))

        status = router.handle_text("estado del pc")
        self.assertTrue(status.ok)
        self.assertIn("CPU", status.message)

        weather = router.handle_text("clima en Madrid")
        self.assertTrue(weather.ok)
        extras.get_weather.assert_called_with("Madrid")

        # Permisos denegados
        router_locked = ExtendedCommandRouter(
            config=self._make_config(system_controls=False, web_search=False),
            system_extras_module=extras,
        )
        denied_sys = router_locked.handle_text("pon el brillo al 50%")
        self.assertFalse(denied_sys.ok)
        self.assertEqual(denied_sys.details.get("permission_denied"), "system_controls")

        denied_web = router_locked.handle_text("clima en Madrid")
        self.assertFalse(denied_web.ok)
        self.assertEqual(denied_web.details.get("permission_denied"), "web_search")

    def test_dictation_dispatch_and_permission(self) -> None:
        session = MagicMock()
        session.start.return_value = "Dictado iniciado."
        session.stop.return_value = "Dictado terminado."
        type_fn = MagicMock(return_value=(True, "Texto dictado."))

        router = ExtendedCommandRouter(
            dictation_session=session,
            config=self._make_config(system_controls=True),
            type_text_fn=type_fn,
        )
        self.assertTrue(router.handle_text("modo dictado").ok)
        session.start.assert_called_once()

        self.assertTrue(router.handle_text("terminar dictado").ok)
        session.stop.assert_called_once()

        res_once = router.handle_text("dicta hola cómo estás")
        self.assertTrue(res_once.ok)
        type_fn.assert_called_once_with("hola cómo estás")

        router_denied = ExtendedCommandRouter(
            dictation_session=session,
            config=self._make_config(system_controls=False),
            type_text_fn=type_fn,
        )
        res_denied = router_denied.handle_text("modo dictado")
        self.assertFalse(res_denied.ok)
        self.assertEqual(res_denied.details.get("permission_denied"), "system_controls")

    def test_app_update_dispatch_and_permission(self) -> None:
        new_info = UpdateInfo(
            current_version="5.0.0",
            latest_version="5.3.0",
            has_update=True,
            release_url="https://github.com/DanielOomg/Jarvis/releases/tag/v5.3.0",
            download_url="https://example.com/Jarvis-Setup.exe",
            asset_name="Jarvis-Setup.exe",
        )
        router = ExtendedCommandRouter(
            updater_fn=lambda: new_info,
            config=self._make_config(web_search=True),
        )
        res = router.handle_text("busca actualizaciones")
        self.assertTrue(res.ok)
        self.assertTrue(res.details.get("has_update"))
        self.assertIn("5.3.0", res.message)

        router_denied = ExtendedCommandRouter(
            updater_fn=lambda: new_info,
            config=self._make_config(web_search=False),
        )
        res_denied = router_denied.handle_text("hay una versión nueva de jarvis")
        self.assertFalse(res_denied.ok)
        self.assertEqual(res_denied.details.get("permission_denied"), "web_search")

    def test_hud_toggle_dispatch(self) -> None:
        hud_cb = MagicMock(return_value=None)
        router = ExtendedCommandRouter(hud_callback=hud_cb)

        r1 = router.handle_text("abre el mini hud")
        self.assertTrue(r1.ok)
        hud_cb.assert_called_with("show_hud")

        r2 = router.handle_text("oculta el mini hud")
        self.assertTrue(r2.ok)
        hud_cb.assert_called_with("hide_hud")

        r3 = router.handle_text("minimiza a la bandeja")
        self.assertTrue(r3.ok)
        hud_cb.assert_called_with("minimize_to_tray")

    def test_can_handle_helper(self) -> None:
        router = ExtendedCommandRouter()
        self.assertTrue(router.can_handle(Intent(kind="screen_vision")))
        self.assertFalse(router.can_handle(Intent(kind="open_app")))
        self.assertFalse(router.can_handle(None))


class TestCommandBrainExtendedIntegration(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._cfg_path = Path(self._tmp.name) / "config.json"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _make_brain(self, **kwargs) -> CommandBrain:
        cfg = kwargs.pop("config", None) or AssistantConfig()
        brain = CommandBrain(config=cfg, config_path=self._cfg_path, **kwargs)
        self.addCleanup(brain.shutdown)
        return brain

    def test_permission_labels_includes_screen_vision(self) -> None:
        self.assertIn("screen_vision", PERMISSION_LABELS)

    def test_brain_timers_and_pomodoro_end_to_end(self) -> None:
        brain = self._make_brain()
        res_add = brain.handle("pon un temporizador de 15 minutos")
        self.assertTrue(res_add.ok)
        self.assertEqual(res_add.action, "timer_add")

        res_list = brain.handle("cuánto falta del temporizador")
        self.assertTrue(res_list.ok)
        self.assertEqual(res_list.action, "timer_list")

        res_cancel = brain.handle("cancela el temporizador")
        self.assertTrue(res_cancel.ok)
        self.assertEqual(res_cancel.action, "timer_cancel")

        res_pom = brain.handle("inicia pomodoro")
        self.assertTrue(res_pom.ok)
        self.assertEqual(res_pom.action, "pomodoro_start")

        res_stop = brain.handle("detén el pomodoro")
        self.assertTrue(res_stop.ok)
        self.assertEqual(res_stop.action, "pomodoro_stop")

    def test_brain_clipboard_end_to_end(self) -> None:
        ai_client = MagicMock()
        ai_client.is_enabled.return_value = True
        ai_client.ask_text_simple.return_value = (True, "Hello world")
        brain = self._make_brain(deepseek_client=ai_client)
        brain.clipboard_assistant._get_clipboard = lambda: "Hola mundo"

        res_read = brain.handle("lee el portapapeles")
        self.assertTrue(res_read.ok)
        self.assertEqual(res_read.message, "Hola mundo")

        res_tr = brain.handle("traduce el portapapeles al inglés")
        self.assertTrue(res_tr.ok)
        self.assertEqual(res_tr.message, "Hello world")
        ai_client.ask_text_simple.assert_called_once()

    def test_brain_screen_vision_permission_gate(self) -> None:
        cfg = AssistantConfig()
        cfg.permissions["screen_vision"] = False
        brain = self._make_brain(config=cfg)
        vision_mock = MagicMock(return_value=(True, "Veo tu editor de código."))
        brain.extended_router.screen_vision_fn = vision_mock

        denied = brain.handle("mira mi pantalla")
        self.assertFalse(denied.ok)
        self.assertEqual(denied.details.get("permission_denied"), "screen_vision")
        vision_mock.assert_not_called()

        cfg.permissions["screen_vision"] = True
        allowed = brain.handle("mira mi pantalla")
        self.assertTrue(allowed.ok)
        self.assertIn("editor", allowed.message)
        vision_mock.assert_called_once()

    def test_brain_continuous_dictation_mode(self) -> None:
        typed: list[str] = []
        brain = self._make_brain()
        brain.dictation_session._typer = lambda text, press_enter=False: (typed.append(text) or True, "Texto escrito.")

        start_res = brain.handle("modo dictado")
        self.assertTrue(start_res.ok)
        self.assertTrue(brain.dictation_session.active)

        utter_res = brain.handle("hola cómo estás")
        self.assertTrue(utter_res.ok)
        self.assertEqual(utter_res.action, "dictation_type")
        self.assertEqual(typed, ["hola cómo estás "])

        stop_res = brain.handle("terminar dictado")
        self.assertTrue(stop_res.ok)
        self.assertFalse(brain.dictation_session.active)
        self.assertEqual(stop_res.action, "dictation_stop")

    def test_brain_weather_system_extras_update_and_hud(self) -> None:
        cfg = AssistantConfig()
        setattr(cfg, "weather_city", "Bogotá")
        brain = self._make_brain(config=cfg)

        extras = MagicMock()
        extras.get_weather.return_value = (True, "En Bogotá hay 16°C.")
        extras.set_brightness.return_value = (True, "Brillo al 50%.")
        brain.extended_router._system_extras_module = extras

        res_weather = brain.handle("qué clima hace")
        self.assertTrue(res_weather.ok)
        extras.get_weather.assert_called_once_with("Bogotá")

        res_bright = brain.handle("pon el brillo al 50%")
        self.assertTrue(res_bright.ok)
        extras.set_brightness.assert_called_once_with(50)

        brain.extended_router.updater_fn = lambda: UpdateInfo(
            current_version="5.0.0",
            latest_version="5.1.0",
            has_update=True,
        )
        res_upd = brain.handle("busca actualizaciones")
        self.assertTrue(res_upd.ok)
        self.assertIn("5.1.0", res_upd.message)

        hud_calls: list[str] = []
        brain.hud_callback = lambda action: hud_calls.append(action)
        self.assertTrue(brain.handle("abre el mini hud").ok)
        self.assertTrue(brain.handle("oculta el mini hud").ok)
        self.assertTrue(brain.handle("minimiza a la bandeja").ok)
        self.assertEqual(hud_calls, ["show", "hide", "minimize_to_tray"])

    def test_brain_preserves_existing_intents(self) -> None:
        brain = self._make_brain()
        self.assertEqual(brain.parse_intent("abre Google Chrome").kind, "open_browser")
        self.assertEqual(brain.parse_intent("recuerda que me gusta el café").kind, "remember_fact")
        time_res = brain.handle("qué hora es")
        self.assertTrue(time_res.ok)


if __name__ == "__main__":
    unittest.main()
