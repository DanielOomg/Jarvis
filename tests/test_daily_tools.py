"""Headless unit tests for daily productivity modules."""

from __future__ import annotations

import io
import json
import subprocess
import tempfile
import threading
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from asistente_voz import (
    clipboard_tools,
    dictation_mode,
    system_extras,
    timers_pomodoro,
)


class ClipboardToolsTests(unittest.TestCase):
    def test_get_clipboard_text_win32_unicode(self) -> None:
        fake_user32 = mock.MagicMock()
        fake_kernel32 = mock.MagicMock()
        fake_user32.OpenClipboard.return_value = 1
        fake_user32.IsClipboardFormatAvailable.return_value = 1
        fake_user32.GetClipboardData.return_value = 1234
        fake_kernel32.GlobalLock.return_value = 5678

        with (
            mock.patch.object(
                clipboard_tools,
                "_configure_win32_clipboard",
                return_value=(fake_user32, fake_kernel32),
            ),
            mock.patch.object(
                clipboard_tools.ctypes,
                "wstring_at",
                return_value="¡Hola, ñandú!",
            ),
        ):
            result = clipboard_tools.get_clipboard_text()

        self.assertEqual(result, "¡Hola, ñandú!")
        fake_kernel32.GlobalUnlock.assert_called_once_with(1234)
        fake_user32.CloseClipboard.assert_called_once()

    def test_get_clipboard_text_empty_when_format_unavailable(self) -> None:
        fake_user32 = mock.MagicMock()
        fake_kernel32 = mock.MagicMock()
        fake_user32.OpenClipboard.return_value = 1
        fake_user32.IsClipboardFormatAvailable.return_value = 0

        with mock.patch.object(
            clipboard_tools,
            "_configure_win32_clipboard",
            return_value=(fake_user32, fake_kernel32),
        ):
            result = clipboard_tools.get_clipboard_text()

        self.assertEqual(result, "")
        fake_user32.CloseClipboard.assert_called_once()

    def test_get_clipboard_text_falls_back_to_powershell(self) -> None:
        completed = subprocess.CompletedProcess(
            args=["powershell"], returncode=0, stdout="Texto fallback\r\n", stderr=""
        )
        with (
            mock.patch.object(
                clipboard_tools,
                "_configure_win32_clipboard",
                side_effect=OSError("no win32"),
            ),
            mock.patch.object(
                clipboard_tools.subprocess, "run", return_value=completed
            ) as mock_run,
        ):
            result = clipboard_tools.get_clipboard_text()

        self.assertEqual(result, "Texto fallback")
        mock_run.assert_called_once()

    def test_set_clipboard_text_win32_success(self) -> None:
        fake_user32 = mock.MagicMock()
        fake_kernel32 = mock.MagicMock()
        fake_user32.OpenClipboard.return_value = 1
        fake_user32.EmptyClipboard.return_value = 1
        fake_kernel32.GlobalAlloc.return_value = 111
        fake_kernel32.GlobalLock.return_value = 222
        fake_user32.SetClipboardData.return_value = 111

        with (
            mock.patch.object(
                clipboard_tools,
                "_configure_win32_clipboard",
                return_value=(fake_user32, fake_kernel32),
            ),
            mock.patch.object(clipboard_tools.ctypes, "memmove") as mock_memmove,
        ):
            ok = clipboard_tools.set_clipboard_text("Café español")

        self.assertTrue(ok)
        mock_memmove.assert_called_once()
        fake_kernel32.GlobalFree.assert_not_called()
        fake_user32.CloseClipboard.assert_called_once()

    def test_clipboard_assistant_read_and_transform(self) -> None:
        storage = {"text": "Texto largo de prueba."}
        assistant = clipboard_tools.ClipboardAssistant(
            get_fn=lambda: storage["text"],
            set_fn=lambda v: (storage.__setitem__("text", v) or True),
        )

        ok, text = assistant.read_clipboard()
        self.assertTrue(ok)
        self.assertEqual(text, "Texto largo de prueba.")

        seen_prompts: list[str] = []

        def fake_ai(prompt: str) -> str:
            seen_prompts.append(prompt)
            return "Resultado IA"

        for mode in ("summarize", "translate", "proofread", "explain"):
            ok, resp = assistant.transform_clipboard(
                mode, fake_ai, target_lang="francés", replace=False
            )
            self.assertTrue(ok)
            self.assertEqual(resp, "Resultado IA")

        self.assertIn("francés", seen_prompts[1])
        self.assertEqual(storage["text"], "Texto largo de prueba.")

        ok, resp = assistant.transform_clipboard("corregir", fake_ai, replace=True)
        self.assertTrue(ok)
        self.assertEqual(storage["text"], "Resultado IA")

    def test_clipboard_assistant_errors(self) -> None:
        empty_assistant = clipboard_tools.ClipboardAssistant(
            get_fn=lambda: "   ", set_fn=lambda _: True
        )
        ok, msg = empty_assistant.read_clipboard()
        self.assertFalse(ok)
        self.assertIn("vacío", msg.lower())

        ok, msg = empty_assistant.transform_clipboard("summarize", lambda p: p)
        self.assertFalse(ok)

        non_empty = clipboard_tools.ClipboardAssistant(
            get_fn=lambda: "Hola", set_fn=lambda _: True
        )
        ok, msg = non_empty.transform_clipboard("unknown_mode", lambda p: p)
        self.assertFalse(ok)

        def boom(_: str) -> str:
            raise RuntimeError("api down")

        ok, msg = non_empty.transform_clipboard("explain", boom)
        self.assertFalse(ok)
        self.assertIn("api down", msg)


class TimersPomodoroTests(unittest.TestCase):
    def test_parse_spanish_duration_cases(self) -> None:
        cases = [
            ("15 minutos", 900),
            ("30 segundos", 30),
            ("1 hora y media", 5400),
            ("una hora 20 minutos", 4800),
            ("dos minutos", 120),
            ("media hora", 1800),
            ("un cuarto de hora", 900),
            ("tres cuartos de hora", 2700),
            ("veinticinco minutos", 1500),
            ("treinta y cinco segundos", 35),
            ("pon un temporizador de 2 h 10 min 5 seg", 7805),
            ("un minuto y medio", 90),
            ("una hora y cuarto", 4500),
        ]
        for expr, expected in cases:
            with self.subTest(expr=expr):
                self.assertEqual(
                    timers_pomodoro.parse_spanish_duration(expr), expected
                )

        self.assertIsNone(timers_pomodoro.parse_spanish_duration(""))
        self.assertIsNone(timers_pomodoro.parse_spanish_duration("sin duración"))

    def test_send_windows_notification_uses_create_no_window(self) -> None:
        completed = subprocess.CompletedProcess(
            args=["powershell"], returncode=0, stdout="", stderr=""
        )
        with mock.patch.object(
            timers_pomodoro.subprocess, "run", return_value=completed
        ) as mock_run:
            ok = timers_pomodoro.send_windows_notification(
                "Alarma", "Hora de descansar"
            )

        self.assertTrue(ok)
        args, kwargs = mock_run.call_args
        self.assertIn("-EncodedCommand", args[0])
        self.assertEqual(kwargs["creationflags"], timers_pomodoro.CREATE_NO_WINDOW)

    def test_timer_manager_add_fire_and_list(self) -> None:
        fired = threading.Event()
        notifications: list[tuple[str, str]] = []

        def on_notify(title: str, msg: str) -> None:
            notifications.append((title, msg))
            fired.set()

        manager = timers_pomodoro.TimerManager(
            on_notify=on_notify, notify_windows=False
        )
        try:
            msg = manager.add_timer(1, label="té")
            self.assertIn("té", msg)
            active = manager.list_active()
            self.assertEqual(len(active), 1)
            self.assertEqual(active[0]["label"], "té")
            self.assertIn("té", manager.format_active_spanish())

            # Trigger immediately via internal handler to keep tests fast & deterministic.
            entry_id = active[0]["id"]
            manager._entries[entry_id].timer.cancel()
            manager._on_timer_fired(entry_id)

            self.assertTrue(fired.is_set())
            self.assertEqual(len(notifications), 1)
            self.assertIn("té", notifications[0][1])
            self.assertEqual(manager.list_active(), [])
        finally:
            manager.shutdown()

    def test_timer_manager_alarm_today_and_tomorrow(self) -> None:
        fixed_now = datetime(2026, 5, 10, 14, 0, 0)
        manager = timers_pomodoro.TimerManager(
            notify_windows=False, now_provider=lambda: fixed_now
        )
        try:
            msg_today = manager.add_alarm("15:30", label="reunión")
            self.assertIn("15:30", msg_today)
            self.assertNotIn("mañana", msg_today)

            msg_tomorrow = manager.add_alarm("07:00", label="despertar")
            self.assertIn("07:00", msg_tomorrow)
            self.assertIn("mañana", msg_tomorrow)

            msg_bad = manager.add_alarm("25:99")
            self.assertIn("No entendí", msg_bad)

            active = manager.list_active()
            self.assertEqual(len(active), 2)

            cancel_msg = manager.cancel_timer("reunión")
            self.assertIn("cancelado", cancel_msg.lower())
            self.assertEqual(len(manager.list_active()), 1)

            cancel_all_msg = manager.cancel_timer("todos")
            self.assertIn("cancelados", cancel_all_msg.lower())
            self.assertEqual(manager.list_active(), [])
        finally:
            manager.shutdown()

    def test_timer_manager_pomodoro_lifecycle(self) -> None:
        notifications: list[tuple[str, str]] = []
        manager = timers_pomodoro.TimerManager(
            on_notify=lambda t, m: notifications.append((t, m)),
            notify_windows=False,
        )
        try:
            start_msg = manager.start_pomodoro(work_min=25, break_min=5, cycles=2)
            self.assertIn("Pomodoro iniciado", start_msg)
            active = manager.list_active()
            self.assertEqual(len(active), 1)
            self.assertEqual(active[0]["kind"], "pomodoro")
            self.assertEqual(active[0]["phase"], "work")
            self.assertEqual(active[0]["current_cycle"], 1)

            # Simulate phase 1 work complete -> break 1
            assert manager._pomodoro is not None
            manager._pomodoro.timer.cancel()
            manager._on_pomodoro_phase_complete()
            self.assertEqual(manager.list_active()[0]["phase"], "break")

            # Simulate break 1 complete -> work 2
            assert manager._pomodoro is not None
            manager._pomodoro.timer.cancel()
            manager._on_pomodoro_phase_complete()
            self.assertEqual(manager.list_active()[0]["phase"], "work")
            self.assertEqual(manager.list_active()[0]["current_cycle"], 2)

            # Simulate work 2 complete -> all cycles done
            assert manager._pomodoro is not None
            manager._pomodoro.timer.cancel()
            manager._on_pomodoro_phase_complete()
            self.assertEqual(manager.list_active(), [])
            self.assertEqual(len(notifications), 3)
            self.assertIn("Completaste", notifications[-1][1])

            self.assertIn("No hay", manager.stop_pomodoro())
        finally:
            manager.shutdown()


class SystemExtrasTests(unittest.TestCase):
    def test_brightness_get_set_adjust(self) -> None:
        get_proc = subprocess.CompletedProcess(
            args=["powershell"], returncode=0, stdout="60\n", stderr=""
        )
        set_proc = subprocess.CompletedProcess(
            args=["powershell"], returncode=0, stdout="", stderr=""
        )
        with mock.patch.object(
            system_extras.subprocess, "run", side_effect=[get_proc, set_proc]
        ) as mock_run:
            ok, msg = system_extras.adjust_brightness(25)

        self.assertTrue(ok)
        self.assertIn("85%", msg)
        self.assertEqual(mock_run.call_count, 2)
        for call in mock_run.call_args_list:
            self.assertEqual(
                call.kwargs["creationflags"], system_extras.CREATE_NO_WINDOW
            )

    def test_set_brightness_clamps_values(self) -> None:
        set_proc = subprocess.CompletedProcess(
            args=["powershell"], returncode=0, stdout="", stderr=""
        )
        with mock.patch.object(
            system_extras.subprocess, "run", return_value=set_proc
        ):
            ok_hi, msg_hi = system_extras.set_brightness(150)
            ok_lo, msg_lo = system_extras.set_brightness(-10)

        self.assertTrue(ok_hi)
        self.assertIn("100%", msg_hi)
        self.assertTrue(ok_lo)
        self.assertIn("0%", msg_lo)

    def test_take_screenshot_saves_png(self) -> None:
        fake_image = mock.MagicMock()

        def fake_save(path: Path, format: str = "PNG") -> None:
            Path(path).write_bytes(b"\x89PNG\r\n\x1a\n")

        fake_image.save.side_effect = fake_save

        with tempfile.TemporaryDirectory() as tmpdir:
            with mock.patch("PIL.ImageGrab.grab", return_value=fake_image):
                ok, msg, saved_path = system_extras.take_screenshot(Path(tmpdir))

            self.assertTrue(ok)
            self.assertIsNotNone(saved_path)
            assert saved_path is not None
            self.assertTrue(saved_path.exists())
            self.assertEqual(saved_path.suffix, ".png")
            self.assertIn(saved_path.name, msg)

    def test_pc_status_and_spanish_format(self) -> None:
        with (
            mock.patch.object(system_extras, "_sample_cpu_percent", return_value=32.4),
            mock.patch.object(
                system_extras,
                "_get_memory_status",
                return_value={
                    "ram_percent": 55,
                    "ram_used_gb": 8.8,
                    "ram_total_gb": 16.0,
                },
            ),
            mock.patch.object(
                system_extras,
                "_get_disk_status",
                return_value={
                    "disk_free_gb": 120.5,
                    "disk_total_gb": 500.0,
                    "disk_used_percent": 75.9,
                },
            ),
            mock.patch.object(
                system_extras,
                "_get_battery_status",
                return_value={
                    "has_battery": True,
                    "battery_percent": 82,
                    "battery_charging": True,
                },
            ),
        ):
            status = system_extras.get_pc_status()
            summary = system_extras.format_pc_status_spanish(status)

        self.assertEqual(status["cpu_percent"], 32.4)
        self.assertEqual(status["ram_percent"], 55)
        self.assertIn("CPU al 32%", summary)
        self.assertIn("RAM al 55%", summary)
        self.assertIn("120.5 GB libres", summary)
        self.assertIn("batería al 82% (cargando)", summary)

    def test_get_weather_success_and_error(self) -> None:
        sample_payload = {
            "current_condition": [
                {
                    "temp_C": "22",
                    "FeelsLikeC": "21",
                    "humidity": "58",
                    "lang_es": [{"value": "Parcialmente nublado"}],
                }
            ],
            "nearest_area": [{"areaName": [{"value": "Madrid"}]}],
        }
        fake_resp = mock.MagicMock()
        fake_resp.__enter__.return_value = io.BytesIO(
            json.dumps(sample_payload).encode("utf-8")
        )
        fake_resp.__exit__.return_value = False

        with mock.patch.object(
            system_extras.urllib.request, "urlopen", return_value=fake_resp
        ):
            ok, summary = system_extras.get_weather("")

        self.assertTrue(ok)
        self.assertIn("Madrid", summary)
        self.assertIn("22°C", summary)
        self.assertIn("parcialmente nublado", summary)
        self.assertIn("58%", summary)

        with mock.patch.object(
            system_extras.urllib.request,
            "urlopen",
            side_effect=OSError("network down"),
        ):
            ok_err, msg_err = system_extras.get_weather("Bogotá")

        self.assertFalse(ok_err)
        self.assertIn("No pude obtener el clima", msg_err)


class DictationModeTests(unittest.TestCase):
    def test_type_text_preserves_and_restores_clipboard(self) -> None:
        clip_state = {"value": "Contenido previo"}
        set_history: list[str] = []

        def fake_get() -> str:
            return clip_state["value"]

        def fake_set(val: str) -> bool:
            set_history.append(val)
            clip_state["value"] = val
            return True

        with (
            mock.patch.object(
                dictation_mode, "get_clipboard_text", side_effect=fake_get
            ),
            mock.patch.object(
                dictation_mode, "set_clipboard_text", side_effect=fake_set
            ),
            mock.patch.object(
                dictation_mode, "_send_inputs", side_effect=lambda evs: len(evs)
            ) as mock_send,
        ):
            ok, msg = dictation_mode.type_text_into_active_window(
                "¡Hola, niño! ¿Cómo estás?",
                press_enter=True,
                restore_delay=0.0,
            )

        self.assertTrue(ok)
        self.assertEqual(msg, "Texto escrito.")
        self.assertEqual(
            set_history, ["¡Hola, niño! ¿Cómo estás?", "Contenido previo"]
        )
        self.assertEqual(clip_state["value"], "Contenido previo")
        sent_events = mock_send.call_args[0][0]
        self.assertEqual(len(sent_events), 6)  # Ctrl+V (4) + Enter (2)

    def test_dictation_session_flow_and_stop_phrases(self) -> None:
        typed: list[tuple[str, bool]] = []

        def fake_typer(text: str, press_enter: bool) -> tuple[bool, str]:
            typed.append((text, press_enter))
            return True, "Texto escrito."

        session = dictation_mode.DictationSession(typer=fake_typer)
        self.assertFalse(session.active)

        ok, _ = session.handle_utterance("hola")
        self.assertFalse(ok)

        start_msg = session.start()
        self.assertTrue(session.active)
        self.assertIn("activado", start_msg.lower())

        ok, _ = session.handle_utterance("Buenos días, señor")
        self.assertTrue(ok)
        self.assertEqual(typed[-1], ("Buenos días, señor ", False))

        ok, _ = session.handle_utterance("nueva línea")
        self.assertTrue(ok)
        self.assertEqual(typed[-1], ("\n", False))

        for phrase in ("terminar dictado", "Detener dictado.", "salir del dictado"):
            session.start()
            ok, stop_msg = session.handle_utterance(phrase)
            self.assertTrue(ok)
            self.assertFalse(session.active)
            self.assertIn("desactivado", stop_msg.lower())


if __name__ == "__main__":
    unittest.main()
