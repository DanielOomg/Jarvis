"""Pruebas unitarias headless para SystemTrayManager, GlobalHotkeyManager y FloatingMiniHUD."""

from __future__ import annotations

import queue
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from asistente_voz import tray_hud
from asistente_voz.tray_hud import (
    DEFAULT_HOTKEY,
    HUD_COLORS,
    MENU_ID_EXIT,
    MENU_ID_SPEAK_NOW,
    MENU_ID_TOGGLE_HUD,
    MENU_ID_TOGGLE_WINDOW,
    MOD_ALT,
    MOD_CONTROL,
    MOD_NOREPEAT,
    MOD_SHIFT,
    MOD_WIN,
    NIM_ADD,
    NIM_DELETE,
    NIM_MODIFY,
    TRAY_MENU_ITEMS,
    WM_CLOSE,
    WM_COMMAND,
    WM_HOTKEY,
    WM_LBUTTONDBLCLK,
    WM_QUIT,
    WM_RBUTTONUP,
    WM_TRAYICON,
    FloatingMiniHUD,
    GlobalHotkeyManager,
    SystemTrayManager,
    compute_hud_position,
    normalize_hud_state,
    parse_hotkey,
    resolve_tray_icon_path,
    truncate_snippet,
)


class _FakeWin32Env:
    """Entorno Win32 simulado para probar tray y hotkeys sin APIs del SO."""

    def __init__(self, *, register_hotkey_ok: bool = True, notify_ok: bool = True) -> None:
        self.register_hotkey_ok = register_hotkey_ok
        self.notify_ok = notify_ok
        self.msg_queue: queue.Queue[tuple[int, int, int]] = queue.Queue()
        self.registered_classes: list[str] = []
        self.unregistered_classes: list[str] = []
        self.notify_calls: list[tuple[int, str]] = []
        self.hotkey_registrations: list[tuple[int, int, int]] = []
        self.hotkey_unregistrations: list[int] = []
        self.appended_menu_items: list[tuple[int, int, str | None]] = []
        self.destroyed_icons: list[int] = []
        self.destroyed_menus: list[int] = []
        self.track_popup_called: int = 0
        self.load_image_paths: list[str] = []
        self.load_icon_called: int = 0
        self.posted_thread_messages: list[tuple[int, int]] = []
        self.window_destroyed: bool = False
        self.thread_id = 4242

        self.user32 = SimpleNamespace(
            RegisterClassExW=self._register_class,
            UnregisterClassW=self._unregister_class,
            CreateWindowExW=self._create_window,
            DestroyWindow=self._destroy_window,
            PostMessageW=self._post_message,
            PostThreadMessageW=self._post_thread_message,
            GetMessageW=self._get_message,
            TranslateMessage=lambda _msg: 1,
            DispatchMessageW=lambda _msg: 0,
            DefWindowProcW=lambda _h, _m, _w, _l: 0,
            PostQuitMessage=self._post_quit_message,
            CreatePopupMenu=lambda: 9001,
            AppendMenuW=self._append_menu,
            TrackPopupMenu=self._track_popup_menu,
            DestroyMenu=self._destroy_menu,
            SetForegroundWindow=lambda _h: 1,
            GetCursorPos=lambda _pt: 1,
            LoadImageW=self._load_image,
            LoadIconW=self._load_icon,
            DestroyIcon=self._destroy_icon,
            RegisterHotKey=self._register_hotkey,
            UnregisterHotKey=self._unregister_hotkey,
        )
        self.shell32 = SimpleNamespace(Shell_NotifyIconW=self._shell_notify_icon)
        self.kernel32 = SimpleNamespace(
            GetModuleHandleW=lambda _name: 100,
            GetCurrentThreadId=lambda: self.thread_id,
        )

    def push_message(self, message: int, wparam: int = 0, lparam: int = 0) -> None:
        self.msg_queue.put((message, wparam, lparam))

    def _register_class(self, wc_ptr: object) -> int:
        wc = getattr(wc_ptr, "_obj", wc_ptr)
        self.registered_classes.append(str(wc.lpszClassName))
        return 1

    def _unregister_class(self, class_name: str, _hinst: int) -> int:
        self.unregistered_classes.append(class_name)
        return 1

    def _create_window(self, *_args: object) -> int:
        return 7777

    def _destroy_window(self, _hwnd: int) -> int:
        self.window_destroyed = True
        self.push_message(WM_QUIT, 0, 0)
        return 1

    def _post_message(self, _hwnd: int, msg: int, wparam: int, lparam: int) -> int:
        if msg == WM_CLOSE:
            self.push_message(WM_QUIT, 0, 0)
        else:
            self.push_message(msg, wparam, lparam)
        return 1

    def _post_thread_message(self, tid: int, msg: int, wparam: int, lparam: int) -> int:
        self.posted_thread_messages.append((tid, msg))
        self.push_message(msg, wparam, lparam)
        return 1

    def _post_quit_message(self, _code: int) -> None:
        self.push_message(WM_QUIT, 0, 0)

    def _get_message(self, msg_ptr: object, _hwnd: object, _fmin: int, _fmax: int) -> int:
        msg_code, wparam, lparam = self.msg_queue.get(timeout=3.0)
        msg_obj = getattr(msg_ptr, "_obj", msg_ptr)
        msg_obj.message = msg_code
        msg_obj.wParam = wparam
        msg_obj.lParam = lparam
        if msg_code == WM_QUIT:
            return 0
        return 1

    def _append_menu(self, _hmenu: int, flags: int, item_id: int, label: str | None) -> int:
        self.appended_menu_items.append((flags, item_id, label))
        return 1

    def _track_popup_menu(self, *_args: object) -> int:
        self.track_popup_called += 1
        return 1

    def _destroy_menu(self, hmenu: int) -> int:
        self.destroyed_menus.append(hmenu)
        return 1

    def _load_image(self, _hinst: object, path: str, *_args: object) -> int:
        self.load_image_paths.append(path)
        return 5555

    def _load_icon(self, _hinst: object, _name: object) -> int:
        self.load_icon_called += 1
        return 4444

    def _destroy_icon(self, hicon: int) -> int:
        self.destroyed_icons.append(hicon)
        return 1

    def _shell_notify_icon(self, message: int, nid_ptr: object) -> int:
        nid = getattr(nid_ptr, "_obj", nid_ptr)
        self.notify_calls.append((message, str(nid.szTip)))
        return 1 if self.notify_ok else 0

    def _register_hotkey(self, _hwnd: object, hid: int, mods: int, vk: int) -> int:
        self.hotkey_registrations.append((hid, mods, vk))
        return 1 if self.register_hotkey_ok else 0

    def _unregister_hotkey(self, _hwnd: object, hid: int) -> int:
        self.hotkey_unregistrations.append(hid)
        return 1


class _FakeWidget:
    """Widget Tkinter ligero para probar FloatingMiniHUD completamente headless."""

    def __init__(self, master: object = None, **kwargs: object) -> None:
        self.master = master
        self.config: dict[str, object] = dict(kwargs)
        self.bindings: dict[str, object] = {}
        self.packed = False
        self.exists = True
        self._text_value = ""
        self._canvas_items: dict[str, dict[str, object]] = {}

    def pack(self, **_kwargs: object) -> None:
        self.packed = True

    def configure(self, **kwargs: object) -> None:
        self.config.update(kwargs)

    def bind(self, sequence: str, func: object) -> None:
        self.bindings[sequence] = func

    def winfo_exists(self) -> bool:
        return self.exists

    # Métodos de Canvas
    def create_oval(self, *_coords: object, **kwargs: object) -> int:
        tag = str(kwargs.get("tags", "oval"))
        self._canvas_items[tag] = dict(kwargs)
        return 1

    def itemconfigure(self, tag: str, **kwargs: object) -> None:
        self._canvas_items.setdefault(tag, {}).update(kwargs)

    # Métodos de Entry
    def delete(self, _start: object, _end: object) -> None:
        self._text_value = ""

    def insert(self, _index: object, text: str) -> None:
        self._text_value += text

    def get(self) -> str:
        return self._text_value


class _FakeToplevel(_FakeWidget):
    def __init__(self, master: object = None, **kwargs: object) -> None:
        super().__init__(master, **kwargs)
        self.withdrawn = False
        self.overrideredirect_flag = False
        self.attrs: dict[str, object] = {}
        self.geometry_str = ""
        self.lifted = False
        self._x = 100
        self._y = 200

    def withdraw(self) -> None:
        self.withdrawn = True

    def deiconify(self) -> None:
        self.withdrawn = False

    def lift(self) -> None:
        self.lifted = True

    def overrideredirect(self, flag: bool) -> None:
        self.overrideredirect_flag = flag

    def attributes(self, name: str, value: object) -> None:
        self.attrs[name] = value

    def geometry(self, spec: str) -> None:
        self.geometry_str = spec

    def winfo_screenwidth(self) -> int:
        return 1920

    def winfo_screenheight(self) -> int:
        return 1080

    def winfo_x(self) -> int:
        return self._x

    def winfo_y(self) -> int:
        return self._y

    def destroy(self) -> None:
        self.exists = False


class ParseHotkeyTests(unittest.TestCase):
    def test_parse_default_and_common_hotkeys(self) -> None:
        mods, vk = parse_hotkey(DEFAULT_HOTKEY)
        self.assertEqual(mods, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT)
        self.assertEqual(vk, 0x20)

        mods, vk = parse_hotkey("win+shift+j")
        self.assertEqual(mods, MOD_WIN | MOD_SHIFT | MOD_NOREPEAT)
        self.assertEqual(vk, ord("J"))

        mods, vk = parse_hotkey("Ctrl + Shift + F1")
        self.assertEqual(mods, MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT)
        self.assertEqual(vk, 0x70)

        mods, vk = parse_hotkey("alt+f12", no_repeat=False)
        self.assertEqual(mods, MOD_ALT)
        self.assertEqual(vk, 0x7B)

        mods, vk = parse_hotkey("ctrl+espacio")
        self.assertEqual(mods, MOD_CONTROL | MOD_NOREPEAT)
        self.assertEqual(vk, 0x20)

        mods, vk = parse_hotkey("ctrl+alt+5")
        self.assertEqual(mods, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT)
        self.assertEqual(vk, ord("5"))

    def test_parse_invalid_hotkeys_raise_value_error(self) -> None:
        for bad in ("", "   ", "ctrl+alt", "ctrl+desconocida", "ctrl+a+b", "f25"):
            with self.subTest(hotkey=bad):
                with self.assertRaises(ValueError):
                    parse_hotkey(bad)


class IconResolutionTests(unittest.TestCase):
    def test_resolve_default_workspace_icon(self) -> None:
        resolved = resolve_tray_icon_path()
        self.assertIsNotNone(resolved)
        assert resolved is not None
        self.assertEqual(resolved.name, "jarvis.ico")
        self.assertTrue(resolved.is_file())

    def test_resolve_custom_icon_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            custom = Path(tmpdir) / "custom.ico"
            custom.write_bytes(b"ICO")
            resolved = resolve_tray_icon_path(custom)
            self.assertEqual(resolved, custom)


class SystemTrayManagerTests(unittest.TestCase):
    def test_menu_items_spanish_labels(self) -> None:
        mgr = SystemTrayManager(enabled=False)
        labels = [label for _mid, label in mgr.menu_items]
        self.assertEqual(
            labels,
            [
                "Mostrar / Ocultar Jarvis",
                "Hablar ahora",
                "Mini-HUD",
                "Salir",
            ],
        )
        self.assertEqual(len(TRAY_MENU_ITEMS), 4)

    def test_noop_on_non_windows_and_disabled(self) -> None:
        mgr_linux = SystemTrayManager(platform="linux")
        self.assertFalse(mgr_linux.start())
        self.assertFalse(mgr_linux.is_running)
        mgr_linux.stop()

        mgr_disabled = SystemTrayManager(enabled=False, platform="win32")
        self.assertFalse(mgr_disabled.start())
        self.assertFalse(mgr_disabled.is_running)
        mgr_disabled.stop()

    def test_full_lifecycle_tooltip_menu_and_callbacks(self) -> None:
        env = _FakeWin32Env()
        events: list[str] = []

        mgr = SystemTrayManager(
            tooltip="Jarvis Test",
            on_toggle_window=lambda: events.append("toggle_window"),
            on_speak_now=lambda: events.append("speak_now"),
            on_toggle_hud=lambda: events.append("toggle_hud"),
            on_exit=lambda: events.append("exit"),
            user32=env.user32,
            shell32=env.shell32,
            kernel32=env.kernel32,
            platform="win32",
        )

        self.assertTrue(mgr.start())
        self.assertTrue(mgr.is_running)
        self.assertEqual(len(env.registered_classes), 1)
        self.assertTrue(any(msg == NIM_ADD for msg, _tip in env.notify_calls))
        # Carga assets/jarvis.ico si existe en el repo
        self.assertEqual(len(env.load_image_paths), 1)
        self.assertTrue(env.load_image_paths[0].endswith("jarvis.ico"))

        # Actualizar tooltip
        self.assertTrue(mgr.set_tooltip("Jarvis - Escuchando..."))
        self.assertIn((NIM_MODIFY, "Jarvis - Escuchando..."), env.notify_calls)

        # Clic derecho construye menú contextual con los 4 elementos + separador
        self.assertEqual(mgr._wnd_proc(7777, WM_TRAYICON, 0, WM_RBUTTONUP), 0)
        self.assertEqual(env.track_popup_called, 1)
        self.assertEqual(env.destroyed_menus, [9001])
        menu_labels = [lbl for _flags, _id, lbl in env.appended_menu_items if lbl is not None]
        self.assertEqual(
            menu_labels,
            ["Mostrar / Ocultar Jarvis", "Hablar ahora", "Mini-HUD", "Salir"],
        )

        # Doble clic izquierdo alterna ventana principal
        self.assertEqual(mgr._wnd_proc(7777, WM_TRAYICON, 0, WM_LBUTTONDBLCLK), 0)
        self.assertEqual(events, ["toggle_window"])

        # Comandos del menú contextual
        for menu_id in (
            MENU_ID_TOGGLE_WINDOW,
            MENU_ID_SPEAK_NOW,
            MENU_ID_TOGGLE_HUD,
            MENU_ID_EXIT,
        ):
            self.assertEqual(mgr._wnd_proc(7777, WM_COMMAND, menu_id, 0), 0)

        self.assertEqual(
            events,
            ["toggle_window", "toggle_window", "speak_now", "toggle_hud", "exit"],
        )

        # trigger_action por nombre
        self.assertTrue(mgr.trigger_action("speak_now"))
        self.assertFalse(mgr.trigger_action("accion_inexistente"))
        self.assertEqual(events[-1], "speak_now")

        # Detención limpia
        mgr.stop()
        self.assertFalse(mgr.is_running)
        self.assertTrue(any(msg == NIM_DELETE for msg, _tip in env.notify_calls))
        self.assertEqual(env.destroyed_icons, [5555])
        self.assertEqual(len(env.unregistered_classes), 1)
        # stop() es idempotente
        mgr.stop()

    def test_dispatch_and_exception_safety(self) -> None:
        dispatched: list[str] = []

        def failing_cb() -> None:
            raise RuntimeError("boom")

        mgr = SystemTrayManager(
            enabled=False,
            on_speak_now=lambda: dispatched.append("ran"),
            on_exit=failing_cb,
            dispatch=lambda fn: (dispatched.append("dispatched"), fn()),
        )
        self.assertTrue(mgr.trigger_action("speak_now"))
        self.assertEqual(dispatched, ["dispatched", "ran"])

        # Excepción en callback no debe propagarse
        mgr_no_dispatch = SystemTrayManager(enabled=False, on_exit=failing_cb)
        self.assertTrue(mgr_no_dispatch.trigger_action("exit"))


class GlobalHotkeyManagerTests(unittest.TestCase):
    def test_noop_on_non_windows_and_disabled(self) -> None:
        mgr_mac = GlobalHotkeyManager("ctrl+alt+space", platform="darwin")
        self.assertFalse(mgr_mac.start())
        self.assertFalse(mgr_mac.is_running)
        mgr_mac.stop()

        mgr_off = GlobalHotkeyManager("ctrl+alt+space", enabled=False, platform="win32")
        self.assertFalse(mgr_off.start())
        mgr_off.stop()

    def test_register_trigger_and_unregister_lifecycle(self) -> None:
        env = _FakeWin32Env(register_hotkey_ok=True)
        triggered = threading.Event()
        calls: list[str] = []

        def on_hotkey() -> None:
            calls.append("fired")
            triggered.set()

        mgr = GlobalHotkeyManager(
            "win+shift+j",
            callback=on_hotkey,
            hotkey_id=7,
            user32=env.user32,
            kernel32=env.kernel32,
            platform="win32",
        )

        self.assertTrue(mgr.start())
        self.assertTrue(mgr.is_running)
        self.assertEqual(
            env.hotkey_registrations,
            [(7, MOD_WIN | MOD_SHIFT | MOD_NOREPEAT, ord("J"))],
        )

        # Enviar WM_HOTKEY con ID diferente no dispara
        env.push_message(WM_HOTKEY, wparam=99, lparam=0)
        # Enviar WM_HOTKEY con ID 7 sí dispara
        env.push_message(WM_HOTKEY, wparam=7, lparam=0)
        self.assertTrue(triggered.wait(timeout=2.0))
        self.assertEqual(calls, ["fired"])

        mgr.stop()
        self.assertFalse(mgr.is_running)
        self.assertEqual(env.hotkey_unregistrations, [7])
        self.assertTrue(any(msg == WM_QUIT for _tid, msg in env.posted_thread_messages))

    def test_registration_failure_returns_false(self) -> None:
        env = _FakeWin32Env(register_hotkey_ok=False)
        mgr = GlobalHotkeyManager(
            "ctrl+alt+space",
            user32=env.user32,
            kernel32=env.kernel32,
            platform="win32",
        )
        self.assertFalse(mgr.start())
        self.assertFalse(mgr.is_running)
        self.assertEqual(env.hotkey_unregistrations, [])

    def test_invalid_hotkey_raises(self) -> None:
        with self.assertRaises(ValueError):
            GlobalHotkeyManager("solo_modificador_invalido")


class FloatingMiniHUDTests(unittest.TestCase):
    def test_helpers_state_position_and_truncate(self) -> None:
        self.assertEqual(normalize_hud_state("idle")[:2], ("idle", "Listo"))
        self.assertEqual(normalize_hud_state("listening")[:2], ("listening", "Escuchando..."))
        self.assertEqual(normalize_hud_state("processing")[:2], ("thinking", "Pensando..."))
        self.assertEqual(normalize_hud_state("Pensando...")[:2], ("thinking", "Pensando..."))
        self.assertEqual(normalize_hud_state("speaking")[:2], ("speaking", "Hablando..."))
        self.assertEqual(normalize_hud_state("error")[:2], ("error", "Error"))
        self.assertEqual(normalize_hud_state("Modo turbo")[:2], ("custom", "Modo turbo"))

        x_bot, y_bot = compute_hud_position(1920, 1080, 460, 132, "bottom-center", margin=56)
        self.assertEqual((x_bot, y_bot), (730, 892))

        x_top, y_top = compute_hud_position(1920, 1080, 460, 132, "top-center", margin=40)
        self.assertEqual((x_top, y_top), (730, 40))

        self.assertEqual(truncate_snippet("  hola   jarvis  "), "hola jarvis")
        long_text = "a" * 200
        truncated = truncate_snippet(long_text, max_chars=20)
        self.assertEqual(len(truncated), 20)
        self.assertTrue(truncated.endswith("…"))

    def test_headless_without_master_is_safe(self) -> None:
        hud = FloatingMiniHUD(master=None)
        self.assertFalse(hud.is_visible)
        self.assertFalse(hud.show())
        self.assertFalse(hud.toggle())
        hud.set_state("listening", "Abre Spotify")
        self.assertEqual(hud.state, "listening")
        self.assertEqual(hud.status_label, "Escuchando...")
        self.assertEqual(hud.snippet_text, "Abre Spotify")
        hud.hide()
        hud.destroy()

    def test_mocked_tk_lifecycle_interactions_and_drag(self) -> None:
        fake_tk = SimpleNamespace(
            Toplevel=_FakeToplevel,
            Frame=_FakeWidget,
            Label=_FakeWidget,
            Button=_FakeWidget,
            Entry=_FakeWidget,
            Canvas=_FakeWidget,
        )
        sent: list[str] = []
        mic_clicks: list[int] = []
        hidden_events: list[int] = []

        with mock.patch.object(tray_hud, "tk", fake_tk):
            hud = FloatingMiniHUD(
                master=object(),
                on_send_text=sent.append,
                on_toggle_mic=lambda: mic_clicks.append(1),
                on_hide=lambda: hidden_events.append(1),
                position="bottom-center",
                width=460,
                height=132,
            )

            self.assertTrue(hud.show())
            self.assertTrue(hud.is_visible)
            win = hud._window
            self.assertIsInstance(win, _FakeToplevel)
            self.assertTrue(win.overrideredirect_flag)
            self.assertTrue(win.attrs.get("-topmost"))
            self.assertFalse(win.withdrawn)
            self.assertEqual(win.geometry_str, "460x132+730+892")

            # Cambiar estado actualiza colores y textos
            hud.set_state("listening", "Pon música lo-fi")
            self.assertEqual(hud._status_lbl.config["text"], "Escuchando...")
            self.assertEqual(hud._snippet_lbl.config["text"], "Pon música lo-fi")
            self.assertEqual(hud._mic_btn.config["fg"], HUD_COLORS["magenta"])

            hud.set_state("thinking", "Buscando en YouTube...")
            self.assertEqual(hud._status_lbl.config["text"], "Pensando...")
            self.assertEqual(hud._mic_btn.config["fg"], HUD_COLORS["cyan"])

            # Enviar texto: con placeholder activo no debe enviarse
            hud._handle_send_text()
            self.assertEqual(sent, [])

            # Al enfocar entrada, escribir y enviar sí invoca on_send_text
            hud._on_entry_focus_in()
            hud._entry.insert(0, "abre youtube")
            hud._handle_send_event()
            self.assertEqual(sent, ["abre youtube"])
            self.assertEqual(hud._entry.get(), "")

            # Botón de micrófono
            hud._handle_toggle_mic()
            self.assertEqual(mic_clicks, [1])

            # Arrastre de la tarjeta
            hud._start_drag(SimpleNamespace(x_root=150, y_root=240))
            hud._on_drag(SimpleNamespace(x_root=250, y_root=340))
            self.assertEqual(win.geometry_str, "460x132+200+300")

            # toggle() oculta y dispara on_hide
            self.assertFalse(hud.toggle())
            self.assertFalse(hud.is_visible)
            self.assertTrue(win.withdrawn)
            self.assertEqual(hidden_events, [1])

            # toggle() vuelve a mostrar
            self.assertTrue(hud.toggle())
            self.assertTrue(hud.is_visible)

            hud.destroy()
            self.assertFalse(hud.is_visible)
            self.assertIsNone(hud._window)


class GuiPhase2WiringTests(unittest.TestCase):
    """Pruebas headless del cableado Phase 2 en gui.AssistantApp."""

    def _make_stub_app(self) -> object:
        from asistente_voz import gui

        app = gui.AssistantApp.__new__(gui.AssistantApp)
        app._closing = False
        app._force_quit = False
        app._muted = False
        app._presentation = None
        app._save_done = threading.Event()
        app._save_done.set()
        app._hud_timer_id = None
        app._greeting_timer_id = None
        app._local_download_cancel = None
        app._checking_updates = False
        app._latest_update_info = None
        app._desktop_integrations_enabled = False

        app.config = SimpleNamespace(
            assistant_name="Jarvis",
            minimize_to_tray=True,
            global_hotkey="ctrl+alt+space",
            tts_engine="auto",
            streaming_tts_enabled=True,
            check_updates_on_startup=True,
            stt_engine="google",
            permissions={"screen_vision": False},
        )
        app.root = SimpleNamespace(
            withdrawn=False,
            destroyed=False,
            withdraw=lambda: setattr(app.root, "withdrawn", True),
            deiconify=lambda: setattr(app.root, "withdrawn", False),
            lift=lambda: None,
            focus_force=lambda: None,
            destroy=lambda: setattr(app.root, "destroyed", True),
            after=lambda _ms, fn: fn(),
            after_cancel=lambda _tid: None,
            state=lambda: "withdrawn" if app.root.withdrawn else "normal",
        )
        app.orb = SimpleNamespace(stop=lambda: None)
        app.task_scheduler = SimpleNamespace(stop=lambda: None)
        app.voice_listener = SimpleNamespace(stop_wake_loop=lambda: None)
        app.spoken_messages = []
        app.speaker = SimpleNamespace(
            stop=lambda: None,
            speak_async=lambda text, **_kw: app.spoken_messages.append(text),
        )
        app.system_messages = []
        app._append_system_message = lambda text: app.system_messages.append(text)
        app.speak_clicks = []
        app._on_speak_click = lambda: app.speak_clicks.append(1)

        app.hud_events = []
        app.mini_hud = SimpleNamespace(
            visible=False,
            show=lambda: (setattr(app.mini_hud, "visible", True), app.hud_events.append("show"), True)[2],
            hide=lambda: (setattr(app.mini_hud, "visible", False), app.hud_events.append("hide")),
            toggle=lambda: (
                (app.mini_hud.hide(), False)[1]
                if app.mini_hud.visible
                else app.mini_hud.show()
            ),
            set_state=lambda state, text="": app.hud_events.append(("state", state, text)),
            destroy=lambda: app.hud_events.append("destroy"),
        )
        app.tray_stopped = False
        app.tray_manager = SimpleNamespace(
            is_running=True,
            stop=lambda: setattr(app, "tray_stopped", True),
        )
        app.hotkey_stopped = False
        app.hotkey_manager = SimpleNamespace(
            is_running=True,
            stop=lambda: setattr(app, "hotkey_stopped", True),
        )
        app.timer_shutdown_called = False
        app.brain = SimpleNamespace(
            hud_callback=None,
            on_timer_notify=None,
            timer_manager=SimpleNamespace(
                shutdown=lambda: setattr(app, "timer_shutdown_called", True)
            ),
        )

        class _Var:
            def __init__(self, v: str = "") -> None:
                self._v = v

            def set(self, v: str) -> None:
                self._v = v

            def get(self) -> str:
                return self._v

        app.update_status_var = _Var()
        return app

    def test_permission_meta_and_stt_labels(self) -> None:
        from asistente_voz import gui

        perm_keys = [key for key, _title, _desc in gui.PERMISSION_META]
        self.assertIn("screen_vision", perm_keys)
        self.assertEqual(set(gui.STT_ENGINE_LABELS.keys()), {"google", "local", "auto"})

    def test_brain_callbacks_hud_and_timer_notify(self) -> None:
        app = self._make_stub_app()
        app._attach_brain_callbacks()
        self.assertIsNotNone(app.brain.hud_callback)
        self.assertIsNotNone(app.brain.on_timer_notify)

        app.brain.hud_callback("show")
        app.brain.hud_callback("hide")
        app.brain.hud_callback("minimize_to_tray")
        self.assertIn("show", app.hud_events)
        self.assertIn("hide", app.hud_events)
        self.assertTrue(app.root.withdrawn)

        app.brain.on_timer_notify("Temporizador", "Han pasado 5 minutos.")
        self.assertEqual(len(app.system_messages), 1)
        self.assertIn("Temporizador", app.system_messages[0])
        self.assertEqual(app.spoken_messages, ["Han pasado 5 minutos."])

    def test_global_hotkey_toggles_hud_and_triggers_listen(self) -> None:
        app = self._make_stub_app()
        # Primera pulsación: muestra Mini-HUD y activa escucha
        app._on_global_hotkey()
        self.assertTrue(app.mini_hud.visible)
        self.assertEqual(len(app.speak_clicks), 1)
        # Segunda pulsación: oculta Mini-HUD sin volver a escuchar
        app._on_global_hotkey()
        self.assertFalse(app.mini_hud.visible)
        self.assertEqual(len(app.speak_clicks), 1)

    def test_close_minimizes_to_tray_and_quit_app_cleans_up(self) -> None:
        app = self._make_stub_app()
        # Con minimize_to_tray=True y tray activo, on_close oculta sin destruir
        app.on_close()
        self.assertTrue(app.root.withdrawn)
        self.assertFalse(app.root.destroyed)
        self.assertFalse(app.tray_stopped)

        # quit_app realiza cierre real y limpia tray, hotkey, mini_hud y timer_manager
        app.quit_app()
        self.assertTrue(app.root.destroyed)
        self.assertTrue(app.tray_stopped)
        self.assertTrue(app.hotkey_stopped)
        self.assertTrue(app.timer_shutdown_called)
        self.assertIn("destroy", app.hud_events)

    def test_update_check_result_non_blocking_notice(self) -> None:
        app = self._make_stub_app()
        info = SimpleNamespace(
            has_update=True,
            current_version="5.0.0",
            latest_version="5.1.0",
            release_url="https://github.com/DanielOomg/Jarvis/releases/latest",
        )
        app._apply_update_check_result(info, "", silent=True)
        self.assertIn("5.1.0", app.update_status_var.get())
        self.assertEqual(app._latest_update_info, info)
        self.assertTrue(any("5.1.0" in m for m in app.system_messages))

        no_update = SimpleNamespace(
            has_update=False,
            current_version="5.0.0",
            latest_version="5.0.0",
        )
        app._apply_update_check_result(no_update, "", silent=False)
        self.assertIn("actualizado", app.update_status_var.get().lower())


if __name__ == "__main__":
    unittest.main()
