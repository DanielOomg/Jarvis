"""Unit tests for AppLauncher, FileManager, BrowserController, WindowInteractor, and SystemController.

All external OS interactions (subprocess, os.startfile, webbrowser, ctypes keybd_event/mouse_event/clipboard,
winreg, urllib) are fully mocked and filesystem tests run exclusively inside tempfile.TemporaryDirectory.
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch

from asistente_voz import (
    app_launcher,
    browser_controller,
    file_manager,
    system_controller,
    ui_automation,
)
from asistente_voz.app_launcher import AppLauncher, CREATE_NO_WINDOW
from asistente_voz.browser_controller import (
    BrowserController,
    KEYEVENTF_EXTENDEDKEY,
    KEYEVENTF_KEYUP,
    MOUSEEVENTF_WHEEL,
    VK_CONTROL,
    VK_LEFT,
    VK_MENU,
    VK_R,
    VK_RIGHT,
    VK_SHIFT,
    VK_T,
    VK_TAB,
    VK_W,
    WHEEL_DELTA,
)
from asistente_voz.config import AssistantConfig
from asistente_voz.file_manager import FileManager
from asistente_voz.models import ActionResult
from asistente_voz.system_controller import (
    SystemController,
    VK_MEDIA_NEXT_TRACK,
    VK_MEDIA_PLAY_PAUSE,
    VK_MEDIA_PREV_TRACK,
    VK_VOLUME_DOWN,
    VK_VOLUME_MUTE,
    VK_VOLUME_UP,
)
from asistente_voz.ui_automation import (
    CF_UNICODETEXT,
    VK_A,
    VK_BACK,
    VK_DOWN,
    VK_K,
    VK_RETURN,
    VK_SPACE,
    VK_V,
    WindowInteractor,
    _chat_name_match_score,
)


class _FakeRegKey:
    """Minimal context-manager stand-in for winreg HKEY handles."""

    def __init__(self, path: str) -> None:
        self.path = path

    def __enter__(self) -> _FakeRegKey:
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False


class _FakeUrlResponse:
    """Minimal context-manager stand-in for urllib.request.urlopen responses."""

    def __init__(self, body: str) -> None:
        self._data = body.encode("utf-8")

    def read(self) -> bytes:
        return self._data

    def __enter__(self) -> _FakeUrlResponse:
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False


class TestAppLauncher(unittest.TestCase):
    def setUp(self) -> None:
        self.config = AssistantConfig()
        self.launcher = AppLauncher(self.config)

    def _populate_mock_index(
        self,
        launcher: AppLauncher,
        discovered: list[dict[str, str]],
    ) -> None:
        with (
            patch.object(launcher, "_discover_start_apps", return_value=discovered),
            patch.object(launcher, "_discover_start_menu_shortcuts", return_value=[]),
            patch.object(launcher, "_discover_desktop_shortcuts", return_value=[]),
            patch.object(launcher, "_discover_registry_app_paths", return_value=[]),
            patch.object(launcher, "_discover_known_install_paths", return_value=[]),
        ):
            launcher.refresh_index()

    def test_refresh_index_combines_startapps_lnk_desktop_registry_and_aliases(self) -> None:
        self.config.custom_app_aliases = {"Mi Editor": r"C:\Tools\editor.exe"}
        startapps_payload = json.dumps(
            [
                {
                    "Name": "Spotify",
                    "AppID": "SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify",
                },
                {
                    "Name": "Cámara",
                    "AppID": "Microsoft.WindowsCamera_8wekyb3d8bbwe!App",
                },
            ]
        )
        fake_ps = SimpleNamespace(returncode=0, stdout=startapps_payload, stderr="")

        with tempfile.TemporaryDirectory() as tmpdir:
            prog_data = Path(tmpdir) / "ProgramData"
            app_data = Path(tmpdir) / "AppData"
            user_prof = Path(tmpdir) / "User"
            start_dir_1 = (
                prog_data / "Microsoft" / "Windows" / "Start Menu" / "Programs"
            )
            start_dir_2 = (
                app_data / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Games"
            )
            desktop_dir = user_prof / "Desktop"
            start_dir_1.mkdir(parents=True)
            start_dir_2.mkdir(parents=True)
            desktop_dir.mkdir(parents=True)
            (start_dir_1 / "Opera GX Browser.lnk").write_text("", encoding="utf-8")
            (start_dir_2 / "Steam.lnk").write_text("", encoding="utf-8")
            (desktop_dir / "TLauncher.lnk").write_text("", encoding="utf-8")

            fake_winreg = MagicMock()
            fake_winreg.HKEY_LOCAL_MACHINE = "HKLM"
            fake_winreg.HKEY_CURRENT_USER = "HKCU"

            def fake_open_key(hive, subkey):
                if isinstance(hive, _FakeRegKey):
                    return _FakeRegKey(f"{hive.path}\\{subkey}")
                if hive == "HKLM" and subkey.endswith("App Paths"):
                    return _FakeRegKey("HKLM_APP_PATHS")
                if hive == "HKCU" and subkey.endswith("App Paths"):
                    return _FakeRegKey("HKCU_APP_PATHS")
                raise OSError("missing")

            def fake_enum_key(key, idx):
                if key.path == "HKLM_APP_PATHS" and idx == 0:
                    return "WINWORD.EXE"
                if key.path == "HKCU_APP_PATHS" and idx == 0:
                    return "Code.exe"
                raise OSError("no more")

            def fake_query_value(key, name):
                if key.path.endswith("WINWORD.EXE"):
                    return (r'"C:\Program Files\Microsoft Office\WINWORD.EXE"', 1)
                if key.path.endswith("Code.exe"):
                    return (r"C:\Users\Test\AppData\Local\Programs\VS Code\Code.exe", 1)
                raise OSError("no value")

            fake_winreg.OpenKey.side_effect = fake_open_key
            fake_winreg.EnumKey.side_effect = fake_enum_key
            fake_winreg.QueryValueEx.side_effect = fake_query_value

            with (
                patch.object(app_launcher.subprocess, "run", return_value=fake_ps) as mock_run,
                patch.dict(
                    os.environ,
                    {
                        "ProgramData": str(prog_data),
                        "AppData": str(app_data),
                        "USERPROFILE": str(user_prof),
                        "PUBLIC": str(Path(tmpdir) / "Public"),
                        "OneDrive": "",
                    },
                ),
                patch.object(app_launcher, "winreg", fake_winreg),
                patch.object(self.launcher, "_discover_known_install_paths", return_value=[]),
            ):
                entries = self.launcher.refresh_index()

            mock_run.assert_called_once()
            self.assertEqual(mock_run.call_args.kwargs.get("creationflags"), CREATE_NO_WINDOW)

            names = {entry["name"] for entry in entries}
            self.assertIn("Spotify", names)
            self.assertIn("Cámara", names)
            self.assertIn("Opera GX Browser", names)
            self.assertIn("Steam", names)
            self.assertIn("TLauncher", names)
            self.assertIn("WINWORD", names)
            self.assertIn("Code", names)
            self.assertIn("Mi Editor", names)
            self.assertIn("Calculadora", names)

            limited = self.launcher.list_apps(limit=5)
            self.assertEqual(len(limited), 5)

    def test_minecraft_and_launcher_uwp_and_known_path_detection(self) -> None:
        # 1. UWP Microsoft Store Minecraft Launcher detection
        uwp_discovered = [
            {
                "name": "Minecraft Launcher",
                "target": "Microsoft.4297127D64EC6_8wekyb3d8bbwe!Minecraft",
                "kind": "startapp",
                "source": "startapps",
                "process_name": "",
            }
        ]
        self._populate_mock_index(self.launcher, uwp_discovered)

        for phrase in (
            "minecraft",
            "el maincraft",
            "minecraft launcher",
            "el launcher de minecraft",
            "launcher del minecraft",
        ):
            found = self.launcher.find_app(phrase)
            self.assertIsNotNone(found, msg=f"Should resolve '{phrase}'")
            self.assertEqual(
                found["target"],
                "Microsoft.4297127D64EC6_8wekyb3d8bbwe!Minecraft",
            )
            self.assertEqual(found["kind"], "startapp")

        # 2. Classic Program Files (x86) MinecraftLauncher.exe detection
        with tempfile.TemporaryDirectory() as tmpdir:
            pf86 = Path(tmpdir) / "Program Files (x86)"
            mc_exe = pf86 / "Minecraft Launcher" / "MinecraftLauncher.exe"
            mc_exe.parent.mkdir(parents=True)
            mc_exe.write_text("", encoding="utf-8")

            with patch.dict(
                os.environ,
                {
                    "PROGRAMFILES(X86)": str(pf86),
                    "PROGRAMFILES": str(Path(tmpdir) / "PF"),
                    "LOCALAPPDATA": str(Path(tmpdir) / "Local"),
                    "APPDATA": str(Path(tmpdir) / "Roaming"),
                },
            ):
                known = self.launcher._discover_known_install_paths()

        self.assertTrue(any(e["target"] == str(mc_exe) for e in known))

    def test_phonetic_stt_cleanup_articles_and_suggestions_on_miss(self) -> None:
        discovered = [
            {
                "name": "Opera GX Browser",
                "target": r"C:\StartMenu\Opera GX Browser.lnk",
                "kind": "shortcut",
                "source": "start_menu",
                "process_name": "",
            },
            {
                "name": "Spotify",
                "target": "SpotifyAB.SpotifyMusic!App",
                "kind": "startapp",
                "source": "startapps",
                "process_name": "",
            },
            {
                "name": "Discord",
                "target": r"C:\StartMenu\Discord.lnk",
                "kind": "shortcut",
                "source": "start_menu",
                "process_name": "",
            },
            {
                "name": "WhatsApp",
                "target": "5319275A.WhatsAppDesktop!App",
                "kind": "startapp",
                "source": "startapps",
                "process_name": "",
            },
            {
                "name": "WordPad",
                "target": r"C:\Windows\write.exe",
                "kind": "executable",
                "source": "start_menu",
                "process_name": "write.exe",
            },
        ]
        self._populate_mock_index(self.launcher, discovered)

        # Spanish articles + phonetic corrections
        self.assertEqual(self.launcher.find_app("operar")["name"], "Opera GX Browser")
        self.assertEqual(self.launcher.find_app("el operar gx")["name"], "Opera GX Browser")
        self.assertEqual(self.launcher.find_app("la calculadora")["target"], "calc.exe")
        self.assertEqual(self.launcher.find_app("la cámara")["target"], "microsoft.windows.camera:")
        self.assertEqual(self.launcher.find_app("el discor")["name"], "Discord")
        self.assertEqual(self.launcher.find_app("el guasap")["name"], "WhatsApp")

        # Word must not hijack WordPad
        self.assertEqual(self.launcher.find_app("word")["target"], "winword.exe")

        # Failed open_app includes helpful suggestions list and never launches anything
        with (
            patch.object(app_launcher.subprocess, "Popen") as mock_popen,
            patch.object(app_launcher.os, "startfile", create=True) as mock_start,
        ):
            res_near = self.launcher.open_app("discochat")
            res_spot = self.launcher.open_app("spotimusica")

        mock_popen.assert_not_called()
        mock_start.assert_not_called()
        self.assertFalse(res_near.ok)
        self.assertIn("suggestions", res_near.details)
        self.assertIn("Discord", res_near.details["suggestions"])
        self.assertFalse(res_spot.ok)
        self.assertIn("Spotify", res_spot.details["suggestions"])

    def test_scan_lnk_roots_ignores_permission_error(self) -> None:
        restricted_root = MagicMock(spec=Path)
        restricted_root.is_dir.side_effect = PermissionError(13, "Acceso denegado")
        self.assertEqual(
            AppLauncher._scan_lnk_roots([restricted_root], source="desktop", recursive=False),
            [],
        )

    def test_open_app_and_close_app_with_critical_process_protection(self) -> None:
        self._populate_mock_index(
            self.launcher,
            [
                {
                    "name": "Spotify",
                    "target": "SpotifyAB.SpotifyMusic!App",
                    "kind": "startapp",
                    "source": "startapps",
                    "process_name": "",
                }
            ],
        )

        with patch.object(app_launcher.subprocess, "Popen") as mock_popen:
            res = self.launcher.open_app("Spotify")
        self.assertTrue(res.ok)
        mock_popen.assert_called_once_with(
            ["explorer.exe", r"shell:AppsFolder\SpotifyAB.SpotifyMusic!App"],
            creationflags=CREATE_NO_WINDOW,
        )

        with patch.object(app_launcher.os, "startfile", create=True) as mock_startfile:
            res_cam = self.launcher.open_app("la cámara")
        self.assertTrue(res_cam.ok)
        mock_startfile.assert_called_once_with("microsoft.windows.camera:")

        # Safe closing
        with patch.object(
            app_launcher.subprocess,
            "run",
            return_value=SimpleNamespace(returncode=0, stdout="SUCCESS", stderr=""),
        ) as mock_run:
            res_close = self.launcher.close_app("bloc de notas")
        self.assertTrue(res_close.ok)
        self.assertEqual(mock_run.call_args.args[0], ["taskkill", "/IM", "notepad.exe", "/F"])

        # Critical Windows processes blocked without ever calling taskkill
        with patch.object(app_launcher.subprocess, "run") as mock_run:
            for crit in (
                "explorer.exe",
                "explorador",
                "csrss.exe",
                "lsass.exe",
                "winlogon.exe",
                "system",
                "svchost.exe",
            ):
                blocked = self.launcher.close_app(crit)
                self.assertFalse(blocked.ok)
                self.assertTrue(blocked.details.get("protected"))
            mock_run.assert_not_called()

    def test_missing_exe_prefers_uwp_then_opera_gx_fallback_and_never_exposes_winerror(self) -> None:
        # 1. UWP WhatsApp installed -> launches via explorer.exe shell:AppsFolder\<AppID>
        uwp_launcher = AppLauncher(self.config)
        self._populate_mock_index(
            uwp_launcher,
            [
                {
                    "name": "WhatsApp",
                    "target": "5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App",
                    "kind": "startapp",
                    "source": "startapps",
                    "process_name": "",
                }
            ],
        )
        with patch.object(app_launcher.subprocess, "Popen") as mock_popen:
            res_uwp = uwp_launcher.open_app("WhatsApp")
        self.assertTrue(res_uwp.ok)
        mock_popen.assert_called_once_with(
            ["explorer.exe", r"shell:AppsFolder\5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App"],
            creationflags=CREATE_NO_WINDOW,
        )

        # 2. WhatsApp NOT installed (no UWP, no .lnk, no WhatsApp.exe) -> Opera GX sidebar/web fallback
        mock_browser = MagicMock()
        mock_browser.open_sidebar_app.return_value = ActionResult(
            ok=True,
            message="Abierto en Opera GX",
            action="open_sidebar_app",
            details={"browser": "opera_gx"},
        )
        fallback_launcher = AppLauncher(self.config, browser_controller=mock_browser)
        self._populate_mock_index(fallback_launcher, [])

        with (
            patch.object(fallback_launcher, "_is_launchable_executable", return_value=False),
            patch.object(app_launcher.os, "startfile", create=True) as mock_startfile,
        ):
            res_web = fallback_launcher.open_app("WhatsApp")

        self.assertTrue(res_web.ok)
        self.assertIn("Opera GX", res_web.message)
        self.assertNotIn("WinError", res_web.message)
        mock_browser.open_sidebar_app.assert_called_once_with("whatsapp")
        mock_startfile.assert_not_called()

        # 3. Missing desktop-only app (Steam) -> friendly message without WinError
        with (
            patch.object(fallback_launcher, "_is_launchable_executable", return_value=False),
            patch.object(app_launcher.os, "startfile", create=True) as mock_startfile,
        ):
            res_missing = fallback_launcher.open_app("Steam")

        self.assertFalse(res_missing.ok)
        self.assertTrue(res_missing.details.get("not_installed"))
        self.assertNotIn("WinError", res_missing.message)
        mock_startfile.assert_not_called()

        # 4. Unexpected WinError inside _launch_entry -> sanitized message, technical error in details
        broken_launcher = AppLauncher(self.config)
        self._populate_mock_index(
            broken_launcher,
            [
                {
                    "name": "MiAppRota",
                    "target": r"C:\Rota\app.lnk",
                    "kind": "shortcut",
                    "source": "start_menu",
                    "process_name": "",
                }
            ],
        )
        with patch.object(
            broken_launcher,
            "_launch_entry",
            side_effect=FileNotFoundError("[WinError 2] El sistema no puede encontrar el archivo"),
        ):
            res_err = broken_launcher.open_app("MiAppRota")

        self.assertFalse(res_err.ok)
        self.assertNotIn("WinError", res_err.message)
        self.assertIn("WinError 2", res_err.details.get("error", ""))


class TestFileManager(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmpdir.name)
        self.user_dir = self.root / "User"
        self.appdata = self.user_dir / "AppData" / "Roaming"
        self.local_appdata = self.user_dir / "AppData" / "Local"
        self.desktop = self.user_dir / "Desktop"
        self.downloads = self.user_dir / "Downloads"
        self.documents = self.user_dir / "Documents"
        self.fake_drive_d = self.root / "DriveD"

        for folder in (
            self.appdata,
            self.local_appdata,
            self.desktop,
            self.downloads,
            self.documents,
            self.fake_drive_d,
        ):
            folder.mkdir(parents=True, exist_ok=True)

        self.config = AssistantConfig(
            custom_folder_aliases={"disco d": str(self.fake_drive_d)}
        )
        self.fm = FileManager(self.config)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def _env_patch(self):
        return patch.dict(
            os.environ,
            {
                "USERPROFILE": str(self.user_dir),
                "APPDATA": str(self.appdata),
                "LOCALAPPDATA": str(self.local_appdata),
                "OneDrive": "",
            },
        )

    def test_open_folder_resolves_appdata_special_folders_and_drives(self) -> None:
        with (
            self._env_patch(),
            patch.object(file_manager.os, "startfile", create=True) as mock_start,
            patch.object(self.fm, "list_drives", return_value=[]),
        ):
            r_appdata = self.fm.open_folder("la carpeta App Data")
            r_local = self.fm.open_folder("appdata local")
            r_downloads = self.fm.open_folder("Descargas")

        self.assertTrue(r_appdata.ok)
        self.assertEqual(Path(r_appdata.details["path"]), self.appdata)
        self.assertEqual(self.fm.last_path, str(self.downloads))
        self.assertTrue(r_local.ok)
        self.assertEqual(Path(r_local.details["path"]), self.local_appdata)
        self.assertTrue(r_downloads.ok)
        self.assertEqual(mock_start.call_count, 3)

        # Drive references ("disco E", "unidad E", "E:")
        fm_drives = FileManager(AssistantConfig())
        with (
            self._env_patch(),
            patch.object(FileManager, "_safe_exists", return_value=True),
        ):
            self.assertEqual(fm_drives.resolve_path("disco E"), Path("E:\\"))
            self.assertEqual(fm_drives.resolve_path("unidad E"), Path("E:\\"))
            self.assertEqual(fm_drives.resolve_path("E:"), Path("E:\\"))

    def test_move_item_between_folders_and_simulated_drive(self) -> None:
        fotos_dir = self.downloads / "fotos"
        fotos_dir.mkdir()
        (fotos_dir / "vacaciones.txt").write_text("hola", encoding="utf-8")

        juegos_dir = self.desktop / "juegos"
        juegos_dir.mkdir()
        (juegos_dir / "save.dat").write_text("123", encoding="utf-8")

        with (
            self._env_patch(),
            patch.object(self.fm, "list_drives", return_value=[]),
        ):
            # 1. Source with special folder prefix ("Descargas\\fotos") -> Documentos
            res1 = self.fm.move_item(r"Descargas\fotos", "Documentos")
            self.assertTrue(res1.ok, msg=res1.message)
            self.assertFalse(fotos_dir.exists())
            self.assertTrue((self.documents / "fotos" / "vacaciones.txt").is_file())
            self.assertEqual(self.fm.last_path, str(self.documents / "fotos"))

            # 2. Automatic folder search by name ("juegos") -> simulated drive D
            res2 = self.fm.move_item("la carpeta juegos", "disco D")
            self.assertTrue(res2.ok, msg=res2.message)
            self.assertFalse(juegos_dir.exists())
            self.assertTrue((self.fake_drive_d / "juegos" / "save.dat").is_file())

    def test_move_item_blocks_protected_system_folders_and_conflicts(self) -> None:
        # Conflict protection (must not overwrite existing destination folder)
        src_folder = self.desktop / "proyectos"
        dst_existing = self.documents / "proyectos"
        src_folder.mkdir()
        dst_existing.mkdir()

        with (
            self._env_patch(),
            patch.object(self.fm, "list_drives", return_value=[]),
        ):
            res_conflict = self.fm.move_item("proyectos", "Documentos")
        self.assertFalse(res_conflict.ok)
        self.assertTrue(res_conflict.details.get("conflict"))
        self.assertTrue(src_folder.exists())

        # Protected OS folders blocked without calling shutil.move
        with (
            self._env_patch(),
            patch.object(file_manager.shutil, "move") as mock_move,
        ):
            for protected_target in (r"C:\Windows", r"C:\Windows\System32", str(self.appdata)):
                with patch.object(Path, "exists", return_value=True):
                    res_prot = self.fm.move_item(protected_target, str(self.documents))
                self.assertFalse(res_prot.ok, msg=f"Should block moving {protected_target}")
                self.assertTrue(res_prot.details.get("protected"))
            mock_move.assert_not_called()


class TestBrowserController(unittest.TestCase):
    def setUp(self) -> None:
        self.config = AssistantConfig(preferred_browser="opera_gx")
        self.controller = BrowserController(self.config)
        self.controller._scroll_step_delay = 0.0

    def test_detect_browsers_prioritizes_opera_gx(self) -> None:
        fake_local = r"C:\Users\Test\AppData\Local"
        fake_pf = r"C:\Program Files"
        fake_pf86 = r"C:\Program Files (x86)"
        existing = {
            str(Path(fake_local) / "Programs" / "Opera GX" / "launcher.exe"),
            str(Path(fake_pf) / "Google" / "Chrome" / "Application" / "chrome.exe"),
            str(Path(fake_pf86) / "Microsoft" / "Edge" / "Application" / "msedge.exe"),
            str(Path(fake_pf) / "Mozilla Firefox" / "firefox.exe"),
        }

        with (
            patch.dict(
                os.environ,
                {
                    "LOCALAPPDATA": fake_local,
                    "PROGRAMFILES": fake_pf,
                    "PROGRAMFILES(X86)": fake_pf86,
                },
            ),
            patch.object(browser_controller.os.path, "isfile", side_effect=lambda p: p in existing),
            patch.object(self.controller, "_find_browser_in_registry", return_value=""),
        ):
            browsers = self.controller.detect_browsers()

        self.assertEqual(list(browsers.keys()), ["opera_gx", "chrome", "edge", "firefox"])
        self.assertTrue(browsers["opera_gx"].endswith(r"Opera GX\launcher.exe"))

    def test_open_url_and_search_web_tracks_last_state(self) -> None:
        opera_path = r"C:\Users\Test\AppData\Local\Programs\Opera GX\launcher.exe"
        with (
            patch.object(
                self.controller, "detect_browsers", return_value={"opera_gx": opera_path}
            ),
            patch.object(browser_controller.subprocess, "Popen") as mock_popen,
        ):
            res = self.controller.search_web("recetas paella española", engine="google")

        self.assertTrue(res.ok)
        self.assertEqual(self.controller.last_search_query, "recetas paella española")
        self.assertEqual(self.controller.last_search_engine, "google")
        self.assertEqual(self.controller.last_browser, "opera_gx")
        mock_popen.assert_called_once_with(
            [opera_path, "https://www.google.com/search?q=recetas+paella+espa%C3%B1ola"],
            creationflags=CREATE_NO_WINDOW,
        )

    def test_open_sidebar_app_uia_and_web_fallback(self) -> None:
        opera_path = r"C:\Users\Test\AppData\Local\Programs\Opera GX\launcher.exe"

        # Case 1: UIA successfully clicks WhatsApp on Opera GX sidebar
        with (
            patch.object(self.controller, "_focus_browser_window", return_value=True),
            patch.object(self.controller, "_uia_click_opera_sidebar", return_value=True) as mock_uia,
        ):
            res_uia = self.controller.open_sidebar_app("guasap")
        self.assertTrue(res_uia.ok)
        self.assertEqual(res_uia.details["method"], "opera_sidebar_uia")
        self.assertEqual(res_uia.details["app"], "whatsapp")
        mock_uia.assert_called_once_with(("WhatsApp",))

        # Case 2: Not pinned on sidebar -> opens web version directly in Opera GX
        with (
            patch.object(self.controller, "_focus_browser_window", return_value=True),
            patch.object(self.controller, "_uia_click_opera_sidebar", return_value=False),
            patch.object(self.controller, "detect_browsers", return_value={"opera_gx": opera_path}),
            patch.object(browser_controller.subprocess, "Popen") as mock_popen,
        ):
            res_fb = self.controller.open_sidebar_app("discord")
        self.assertTrue(res_fb.ok)
        self.assertEqual(res_fb.details["method"], "web_fallback")
        mock_popen.assert_called_once_with(
            [opera_path, "https://discord.com/app"],
            creationflags=CREATE_NO_WINDOW,
        )

    def test_click_result_link_uia_and_search_fallback(self) -> None:
        opera_path = r"C:\Users\Test\AppData\Local\Programs\Opera GX\launcher.exe"

        # Case 1: UIA invokes link #1 directly
        with (
            patch.object(self.controller, "_focus_browser_window", return_value=True),
            patch.object(
                self.controller,
                "_uia_invoke_link",
                return_value={"label": "Python Docs", "url": "https://docs.python.org"},
            ),
        ):
            res_uia = self.controller.click_result_link(1, "opera_gx")
        self.assertTrue(res_uia.ok)
        self.assertEqual(res_uia.details["method"], "uia")
        self.assertEqual(res_uia.details["index"], 1)

        # Case 1b: UIA invokes link without label -> clean Spanish phrasing
        with (
            patch.object(self.controller, "_focus_browser_window", return_value=True),
            patch.object(
                self.controller,
                "_uia_invoke_link",
                return_value={"label": "", "url": ""},
            ),
        ):
            res_uia_empty = self.controller.click_result_link(3, "opera_gx")
        self.assertTrue(res_uia_empty.ok)
        self.assertEqual(res_uia_empty.message, "¡Hecho! Abrí el enlace #3.")

        # Case 2: UIA unavailable -> falls back to last_search_query results and opens link #2
        self.controller.last_search_query = "python tutorial"
        self.controller.last_search_engine = "google"
        fake_html = (
            '<a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fpython.org">Python</a>'
            '<a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fdocs.python.org%2F3%2F">Docs</a>'
        )
        with (
            patch.object(self.controller, "_focus_browser_window", return_value=True),
            patch.object(self.controller, "_uia_invoke_link", return_value=None),
            patch.object(
                browser_controller.urllib.request,
                "urlopen",
                return_value=_FakeUrlResponse(fake_html),
            ),
            patch.object(self.controller, "detect_browsers", return_value={"opera_gx": opera_path}),
            patch.object(browser_controller.subprocess, "Popen") as mock_popen,
        ):
            res_fb = self.controller.click_result_link(2)
        self.assertTrue(res_fb.ok)
        self.assertEqual(res_fb.details["method"], "web_fallback")
        self.assertEqual(res_fb.details["url"], "https://docs.python.org/3/")
        mock_popen.assert_called_once_with(
            [opera_path, "https://docs.python.org/3/"],
            creationflags=CREATE_NO_WINDOW,
        )

        # Invalid index
        self.assertFalse(self.controller.click_result_link(0).ok)

    def test_scroll_smooth_wheel_events_via_ctypes_mock(self) -> None:
        fake_user32 = MagicMock()
        fake_windll = SimpleNamespace(user32=fake_user32)

        with patch.object(browser_controller.ctypes, "windll", fake_windll, create=True):
            res_down = self.controller.scroll(direction="down", amount="little")
            self.assertTrue(res_down.ok)
            self.assertEqual(res_down.details["steps"], 3)
            self.assertEqual(
                fake_user32.mouse_event.call_args_list,
                [call(MOUSEEVENTF_WHEEL, 0, 0, -WHEEL_DELTA, 0)] * 3,
            )

            fake_user32.mouse_event.reset_mock()
            res_up = self.controller.scroll(direction="up", amount="medium")
            self.assertTrue(res_up.ok)
            self.assertEqual(res_up.details["steps"], 6)
            self.assertEqual(
                fake_user32.mouse_event.call_args_list,
                [call(MOUSEEVENTF_WHEEL, 0, 0, WHEEL_DELTA, 0)] * 6,
            )

            fake_user32.mouse_event.reset_mock()
            res_page = self.controller.scroll(direction="baja", amount="page")
            self.assertTrue(res_page.ok)
            self.assertEqual(fake_user32.mouse_event.call_count, 12)

            self.assertFalse(self.controller.scroll(direction="diagonal").ok)

    def test_browser_shortcut_uses_ctypes_keybd_event(self) -> None:
        fake_user32 = MagicMock()
        fake_windll = SimpleNamespace(user32=fake_user32)

        expected = {
            "new_tab": [
                call(VK_CONTROL, 0, 0, 0),
                call(VK_T, 0, 0, 0),
                call(VK_T, 0, KEYEVENTF_KEYUP, 0),
                call(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0),
            ],
            "close_tab": [
                call(VK_CONTROL, 0, 0, 0),
                call(VK_W, 0, 0, 0),
                call(VK_W, 0, KEYEVENTF_KEYUP, 0),
                call(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0),
            ],
            "next_tab": [
                call(VK_CONTROL, 0, 0, 0),
                call(VK_TAB, 0, 0, 0),
                call(VK_TAB, 0, KEYEVENTF_KEYUP, 0),
                call(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0),
            ],
            "prev_tab": [
                call(VK_CONTROL, 0, 0, 0),
                call(VK_SHIFT, 0, 0, 0),
                call(VK_TAB, 0, 0, 0),
                call(VK_TAB, 0, KEYEVENTF_KEYUP, 0),
                call(VK_SHIFT, 0, KEYEVENTF_KEYUP, 0),
                call(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0),
            ],
            "reload": [
                call(VK_CONTROL, 0, 0, 0),
                call(VK_R, 0, 0, 0),
                call(VK_R, 0, KEYEVENTF_KEYUP, 0),
                call(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0),
            ],
            "back": [
                call(VK_MENU, 0, 0, 0),
                call(VK_LEFT, 0, KEYEVENTF_EXTENDEDKEY, 0),
                call(VK_LEFT, 0, KEYEVENTF_KEYUP | KEYEVENTF_EXTENDEDKEY, 0),
                call(VK_MENU, 0, KEYEVENTF_KEYUP, 0),
            ],
            "forward": [
                call(VK_MENU, 0, 0, 0),
                call(VK_RIGHT, 0, KEYEVENTF_EXTENDEDKEY, 0),
                call(VK_RIGHT, 0, KEYEVENTF_KEYUP | KEYEVENTF_EXTENDEDKEY, 0),
                call(VK_MENU, 0, KEYEVENTF_KEYUP, 0),
            ],
        }

        with patch.object(browser_controller.ctypes, "windll", fake_windll, create=True):
            for action_name, exp_calls in expected.items():
                fake_user32.keybd_event.reset_mock()
                res = self.controller.browser_shortcut(action_name)
                self.assertTrue(res.ok)
                self.assertEqual(fake_user32.keybd_event.call_args_list, exp_calls)


class TestWindowInteractor(unittest.TestCase):
    def setUp(self) -> None:
        self.config = AssistantConfig()
        self.ui = WindowInteractor(self.config)
        self.ui._step_delay = 0.0

    def test_copy_to_clipboard_preserves_spanish_unicode(self) -> None:
        fake_user32 = MagicMock()
        fake_kernel32 = MagicMock()
        fake_kernel32.GlobalAlloc.return_value = 0x1000
        fake_kernel32.GlobalLock.return_value = 0x2000
        fake_user32.OpenClipboard.return_value = 1
        fake_user32.SetClipboardData.return_value = 0x1000
        fake_windll = SimpleNamespace(user32=fake_user32, kernel32=fake_kernel32)

        sample_text = "¡Hola! ¿Cómo te va? Año nuevo ñandú"
        expected_bytes = sample_text.encode("utf-16-le") + b"\x00\x00"

        with (
            patch.object(ui_automation.ctypes, "windll", fake_windll, create=True),
            patch.object(ui_automation.ctypes, "memmove") as mock_memmove,
        ):
            self.ui.copy_to_clipboard(sample_text)

        mock_memmove.assert_called_once_with(0x2000, expected_bytes, len(expected_bytes))
        fake_user32.SetClipboardData.assert_called_once_with(CF_UNICODETEXT, 0x1000)
        fake_user32.CloseClipboard.assert_called_once()

    def test_open_chat_valle_lucky_whatsapp_and_discord(self) -> None:
        # 1. WhatsApp with direct UIA chat click (no search needed)
        with (
            patch.object(self.ui, "_focus_app_window", return_value=True),
            patch.object(self.ui, "_uia_click_chat_result", return_value=True),
            patch.object(self.ui, "_uia_focus_search_box") as mock_search,
            patch.object(self.ui, "paste_text") as mock_paste,
        ):
            res_direct = self.ui.open_chat("Valle Lucky", app_name="whatsapp")

        self.assertTrue(res_direct.ok)
        self.assertEqual(res_direct.details["method"], "uia_direct_chat")
        mock_search.assert_not_called()
        mock_paste.assert_not_called()

        # 2. WhatsApp with UIA search box + Ctrl+A/Backspace clear + Down+Return fallback
        with (
            patch.object(self.ui, "_focus_app_window", return_value=True),
            patch.object(self.ui, "_uia_click_chat_result", return_value=False),
            patch.object(self.ui, "_uia_focus_search_box", return_value=True),
            patch.object(self.ui, "paste_text") as mock_paste,
            patch.object(self.ui, "send_hotkey") as mock_hotkey,
        ):
            res_wa = self.ui.open_chat("Valle Lucky", app_name="whatsapp")

        self.assertTrue(res_wa.ok)
        self.assertEqual(res_wa.details["chat_name"], "Valle Lucky")
        self.assertEqual(res_wa.details["method"], "uia_search")
        mock_paste.assert_called_once_with("Valle Lucky")
        self.assertEqual(
            mock_hotkey.call_args_list,
            [
                call((VK_CONTROL, VK_A)),
                call((VK_BACK,)),
                call((VK_DOWN,)),
                call((VK_RETURN,)),
            ],
        )

        # 3. _uia_focus_search_box excludes browser address bars and find-in-page
        with patch.object(self.ui, "_uia_focus_edit", return_value=True) as mock_focus_edit:
            self.assertTrue(self.ui._uia_focus_search_box("whatsapp"))
        _, kw_args, kw_kwargs = mock_focus_edit.mock_calls[0]
        self.assertIn("searchquerytextbox", kw_args[1])
        self.assertIn("direcciones", kw_kwargs["exclude_keywords"])
        self.assertIn("address", kw_kwargs["exclude_keywords"])
        self.assertIn("en la pagina", kw_kwargs["exclude_keywords"])

        # 3b. Browser process with Document fallback (Tier 3: web_document_search)
        def fake_focus(_app_key: str) -> bool:
            self.ui._last_focused_process = "opera"
            return True

        with (
            patch.object(self.ui, "_focus_app_window", side_effect=fake_focus),
            patch.object(self.ui, "_uia_click_chat_result", return_value=False),
            patch.object(self.ui, "_uia_focus_search_box", return_value=False),
            patch.object(self.ui, "_uia_focus_whatsapp_web_search_rect", return_value=True),
            patch.object(self.ui, "paste_text") as mock_paste,
            patch.object(self.ui, "send_hotkey") as mock_hotkey,
        ):
            res_web_doc = self.ui.open_chat("Mamá", app_name="whatsapp")

        self.assertTrue(res_web_doc.ok)
        self.assertEqual(res_web_doc.details["method"], "web_document_search")
        mock_paste.assert_called_once_with("Mamá")
        self.assertEqual(
            mock_hotkey.call_args_list,
            [
                call((VK_CONTROL, VK_A)),
                call((VK_BACK,)),
                call((VK_RETURN,)),
            ],
        )

        # 3b-2. Browser process without UIA OR Document NEVER sends Ctrl+F and returns ok=False
        with (
            patch.object(self.ui, "_focus_app_window", side_effect=fake_focus),
            patch.object(self.ui, "_uia_click_chat_result", return_value=False),
            patch.object(self.ui, "_uia_focus_search_box", return_value=False),
            patch.object(self.ui, "_uia_focus_whatsapp_web_search_rect", return_value=False),
            patch.object(self.ui, "send_hotkey") as mock_hotkey,
            patch.object(self.ui, "paste_text") as mock_paste,
        ):
            res_browser_miss = self.ui.open_chat("Vale Lucky", app_name="whatsapp")

        self.assertFalse(res_browser_miss.ok)
        self.assertEqual(res_browser_miss.details["method"], "browser_uia_miss")
        mock_hotkey.assert_not_called()
        mock_paste.assert_not_called()

        # 3b-3. _uia_focus_whatsapp_web_search_rect clicks top-left search coordinates (Document & Window)
        fake_user32 = MagicMock()
        with (
            patch.object(
                self.ui,
                "_run_powershell",
                return_value='{"mode": "document", "left": 100, "top": 80, "width": 1000, "height": 700}',
            ),
            patch.object(ui_automation.ctypes, "windll", SimpleNamespace(user32=fake_user32)),
        ):
            self.assertTrue(self.ui._uia_focus_whatsapp_web_search_rect("whatsapp"))
        fake_user32.SetCursorPos.assert_called_once_with(260, 152)

        fake_user32_win = MagicMock()
        self.ui._last_focused_process = "opera"
        with (
            patch.object(
                self.ui,
                "_run_powershell",
                return_value='{"mode": "window", "left": 0, "top": 0, "width": 1920, "height": 1040}',
            ),
            patch.object(ui_automation.ctypes, "windll", SimpleNamespace(user32=fake_user32_win)),
        ):
            self.assertTrue(self.ui._uia_focus_whatsapp_web_search_rect("whatsapp"))
        fake_user32_win.SetCursorPos.assert_called_once_with(200, 150)

        # 3c. Fuzzy chat name matching handles spacing, typos, and emojis
        self.assertGreaterEqual(
            _chat_name_match_score("Vale Lucky", "Valeluky 💗\n11:57 p.m.\nReaccionó"),
            0.85,
        )
        for unrelated in ("Mamá", "Fabián", "Papá"):
            self.assertLess(_chat_name_match_score("Vale Lucky", unrelated), 0.5)

        # 3d. _focus_app_window uses GetForegroundWindow, IsIconic and ctypes foreground handoff
        fake_focus_user32 = MagicMock()
        fake_focus_user32.GetForegroundWindow.return_value = 999
        fake_focus_user32.IsIconic.return_value = False
        with (
            patch.object(self.ui, "_run_powershell", return_value="OK:opera|WhatsApp|12345") as mock_ps,
            patch.object(ui_automation.ctypes, "windll", SimpleNamespace(user32=fake_focus_user32)),
        ):
            self.assertTrue(self.ui._focus_app_window("whatsapp"))
        self.assertEqual(self.ui._last_focused_process, "opera")
        self.assertEqual(self.ui._last_focused_title, "whatsapp")
        self.assertEqual(self.ui._last_focused_hwnd, 12345)
        fake_focus_user32.BringWindowToTop.assert_called_once_with(12345)
        fake_focus_user32.SetForegroundWindow.assert_called_once_with(12345)
        ps_script = mock_ps.call_args.args[0]
        self.assertIn("GetForegroundWindow", ps_script)
        self.assertIn("IsIconic", ps_script)

        # 4. Discord uses Ctrl+K quick switcher
        with (
            patch.object(self.ui, "_focus_app_window", return_value=True),
            patch.object(self.ui, "paste_text") as mock_paste,
            patch.object(self.ui, "send_hotkey") as mock_hotkey,
        ):
            res_dc = self.ui.open_chat("Valle Lucky", app_name="discord")

        self.assertTrue(res_dc.ok)
        self.assertEqual(res_dc.details["method"], "discord_quick_switcher")
        mock_paste.assert_called_once_with("Valle Lucky")
        self.assertEqual(
            mock_hotkey.call_args_list,
            [call((VK_CONTROL, VK_K)), call((VK_RETURN,))],
        )

    def test_send_chat_message_send_true_and_false(self) -> None:
        with (
            patch.object(self.ui, "_focus_app_window", return_value=True),
            patch.object(self.ui, "_uia_click_chat_result", return_value=False),
            patch.object(self.ui, "_uia_focus_search_box", return_value=True),
            patch.object(self.ui, "_uia_focus_message_input", return_value=True),
            patch.object(self.ui, "copy_to_clipboard") as mock_clip,
            patch.object(self.ui, "send_hotkey") as mock_hotkey,
        ):
            res_send = self.ui.send_chat_message(
                "hola ¿cómo te va?",
                app_name="whatsapp",
                send=True,
                chat_name="Valle Lucky",
            )

        self.assertTrue(res_send.ok)
        self.assertTrue(res_send.details["sent"])
        self.assertEqual(
            mock_clip.call_args_list,
            [call("Valle Lucky"), call("hola ¿cómo te va?")],
        )
        # Clear search + Paste chat name + Down + Enter + Paste message + Enter
        self.assertEqual(
            mock_hotkey.call_args_list,
            [
                call((VK_CONTROL, VK_A)),
                call((VK_BACK,)),
                call((VK_CONTROL, VK_V)),
                call((VK_DOWN,)),
                call((VK_RETURN,)),
                call((VK_CONTROL, VK_V)),
                call((VK_RETURN,)),
            ],
        )

        # send=False should paste without pressing Enter
        with (
            patch.object(self.ui, "_focus_app_window", return_value=True),
            patch.object(self.ui, "_uia_focus_message_input", return_value=True),
            patch.object(self.ui, "paste_text") as mock_paste,
            patch.object(self.ui, "send_hotkey") as mock_hotkey,
        ):
            res_draft = self.ui.send_chat_message("qué buen video", app_name="instagram", send=False)
        self.assertTrue(res_draft.ok)
        self.assertFalse(res_draft.details["sent"])
        mock_paste.assert_called_once_with("qué buen video")
        mock_hotkey.assert_not_called()

    def test_camera_action_open_photo_record_and_stop(self) -> None:
        # open -> URI launch
        with patch.object(ui_automation.os, "startfile", create=True) as mock_start:
            res_open = self.ui.camera_action("open")
        self.assertTrue(res_open.ok)
        mock_start.assert_called_once_with("microsoft.windows.camera:")

        # photo via UIA
        with (
            patch.object(self.ui, "_ensure_camera_open"),
            patch.object(self.ui, "_uia_click_camera_button", side_effect=[False, True]),
            patch.object(self.ui, "send_hotkey") as mock_hk,
        ):
            res_photo = self.ui.camera_action("photo")
        self.assertTrue(res_photo.ok)
        self.assertEqual(res_photo.details["method"], "uia")
        mock_hk.assert_not_called()

        # video_start ("record") with Space fallback
        with (
            patch.object(self.ui, "_ensure_camera_open"),
            patch.object(self.ui, "_uia_click_camera_button", return_value=False),
            patch.object(self.ui, "send_hotkey") as mock_hk,
        ):
            res_rec = self.ui.camera_action("record")
        self.assertTrue(res_rec.ok)
        self.assertEqual(res_rec.details["mode"], "video_start")
        self.assertEqual(res_rec.details["method"], "space_fallback")
        mock_hk.assert_called_once_with((VK_SPACE,))

        # video_stop via UIA
        with (
            patch.object(self.ui, "_focus_app_window", return_value=True),
            patch.object(self.ui, "_uia_click_camera_button", return_value=True),
        ):
            res_stop = self.ui.camera_action("video_stop")
        self.assertTrue(res_stop.ok)
        self.assertEqual(res_stop.details["mode"], "video_stop")

        self.assertFalse(self.ui.camera_action("modo_invalido").ok)


class TestSystemController(unittest.TestCase):
    def setUp(self) -> None:
        self.config = AssistantConfig()

    def test_volume_and_media_controls_mock_ctypes(self) -> None:
        controller = SystemController(self.config)
        fake_user32 = MagicMock()
        fake_windll = SimpleNamespace(user32=fake_user32)

        with patch.object(system_controller.ctypes, "windll", fake_windll, create=True):
            res_up = controller.execute("volume_up")
            self.assertTrue(res_up.ok)
            self.assertEqual(res_up.details["repeat"], 5)
            self.assertEqual(fake_user32.keybd_event.call_count, 10)
            self.assertEqual(
                fake_user32.keybd_event.call_args_list[0],
                call(VK_VOLUME_UP, 0, KEYEVENTF_EXTENDEDKEY, 0),
            )
            self.assertEqual(
                fake_user32.keybd_event.call_args_list[1],
                call(VK_VOLUME_UP, 0, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0),
            )

            fake_user32.keybd_event.reset_mock()
            res_down = controller.execute("volume_down", "3")
            self.assertTrue(res_down.ok)
            self.assertEqual(res_down.details["repeat"], 3)
            self.assertEqual(fake_user32.keybd_event.call_count, 6)
            self.assertEqual(fake_user32.keybd_event.call_args_list[0].args[0], VK_VOLUME_DOWN)

            single_controls = [
                ("volume_mute", VK_VOLUME_MUTE),
                ("media_play_pause", VK_MEDIA_PLAY_PAUSE),
                ("media_next", VK_MEDIA_NEXT_TRACK),
                ("media_prev", VK_MEDIA_PREV_TRACK),
            ]
            for action_name, expected_vk in single_controls:
                fake_user32.keybd_event.reset_mock()
                res = controller.execute(action_name)
                self.assertTrue(res.ok)
                self.assertEqual(
                    fake_user32.keybd_event.call_args_list,
                    [
                        call(expected_vk, 0, KEYEVENTF_EXTENDEDKEY, 0),
                        call(expected_vk, 0, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0),
                    ],
                )

    def test_time_and_date_natural_spanish(self) -> None:
        samples = [
            (datetime(2026, 12, 13, 1, 5), "Es la 1:05 de la madrugada.", "Hoy es domingo 13 de diciembre de 2026."),
            (datetime(2026, 3, 4, 9, 30), "Son las 9:30 de la mañana.", "Hoy es miércoles 4 de marzo de 2026."),
            (datetime(2026, 7, 1, 12, 0), "Son las 12:00 del mediodía.", "Hoy es miércoles 1 de julio de 2026."),
            (datetime(2026, 8, 15, 13, 15), "Es la 1:15 de la tarde.", "Hoy es sábado 15 de agosto de 2026."),
            (datetime(2026, 11, 20, 21, 45), "Son las 9:45 de la noche.", "Hoy es viernes 20 de noviembre de 2026."),
            (datetime(2026, 1, 1, 0, 0), "Son las 12:00 de la madrugada.", "Hoy es jueves 1 de enero de 2026."),
        ]

        for fake_now, expected_time, expected_date in samples:
            controller = SystemController(self.config, now_provider=lambda dt=fake_now: dt)
            res_time = controller.execute("time")
            self.assertIsInstance(res_time, ActionResult)
            self.assertTrue(res_time.ok)
            self.assertEqual(res_time.message, expected_time)

            res_date = controller.execute("date")
            self.assertTrue(res_date.ok)
            self.assertEqual(res_date.message, expected_date)

    def test_power_controls_shutdown_restart_cancel_and_sleep(self) -> None:
        controller = SystemController(self.config)

        with patch.object(
            system_controller.subprocess,
            "run",
            return_value=SimpleNamespace(returncode=0, stdout="", stderr=""),
        ) as mock_run:
            r_shut = controller.execute("shutdown")
            r_rest = controller.execute("restart")
            r_canc = controller.execute("cancel_shutdown")

        self.assertTrue(r_shut.ok)
        self.assertIn("15 segundos", r_shut.message)
        self.assertIn("cancela el apagado", r_shut.message)
        self.assertTrue(r_rest.ok)
        self.assertIn("15 segundos", r_rest.message)
        self.assertTrue(r_canc.ok)

        self.assertEqual(
            [c.args[0] for c in mock_run.call_args_list],
            [
                ["shutdown", "/s", "/t", "15"],
                ["shutdown", "/r", "/t", "15"],
                ["shutdown", "/a"],
            ],
        )
        for c in mock_run.call_args_list:
            self.assertEqual(c.kwargs.get("creationflags"), CREATE_NO_WINDOW)

        # Sleep via ctypes powrprof.SetSuspendState(0, 1, 0)
        fake_powrprof = MagicMock()
        fake_powrprof.SetSuspendState.return_value = 1
        fake_windll = SimpleNamespace(powrprof=fake_powrprof)
        with patch.object(system_controller.ctypes, "windll", fake_windll, create=True):
            r_sleep = controller.execute("sleep")
        self.assertTrue(r_sleep.ok)
        self.assertEqual(r_sleep.details["method"], "powrprof")
        fake_powrprof.SetSuspendState.assert_called_once_with(0, 1, 0)

        # Sleep fallback to rundll32 when powrprof fails
        fake_powrprof.SetSuspendState.return_value = 0
        with (
            patch.object(system_controller.ctypes, "windll", fake_windll, create=True),
            patch.object(
                system_controller.subprocess,
                "run",
                return_value=SimpleNamespace(returncode=0, stdout="", stderr=""),
            ) as mock_run_sleep,
        ):
            r_sleep_fb = controller.execute("sleep")
        self.assertTrue(r_sleep_fb.ok)
        self.assertEqual(r_sleep_fb.details["method"], "rundll32")
        mock_run_sleep.assert_called_once_with(
            ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            creationflags=CREATE_NO_WINDOW,
        )

    def test_unknown_system_action(self) -> None:
        controller = SystemController(self.config)
        res = controller.execute("accion_invalida")
        self.assertFalse(res.ok)
        self.assertEqual(res.action, "system_control")

    def test_switch_tab_hotkey_uia_and_ctrl1_fallback(self) -> None:
        controller = BrowserController(self.config)
        with (
            patch.object(controller, "_focus_browser_window") as mock_focus,
            patch.object(controller, "_send_hotkey") as mock_hotkey,
            patch.object(controller, "_uia_select_tab", return_value="YouTube") as mock_uia,
        ):
            r_idx = controller.switch_tab(browser_name="opera_gx", index=2)
            self.assertTrue(r_idx.ok)
            self.assertEqual(r_idx.details["method"], "hotkey")
            mock_hotkey.assert_called_with((browser_controller.VK_CONTROL, 0x32))

            mock_hotkey.reset_mock()
            r_uia = controller.switch_tab(tab_query="youtube", browser_name="opera_gx")
            self.assertTrue(r_uia.ok)
            self.assertEqual(r_uia.details["method"], "uia")
            self.assertEqual(r_uia.details["tab"], "YouTube")
            mock_uia.assert_called_once_with("opera_gx", "youtube")
            mock_hotkey.assert_not_called()

            mock_uia.return_value = None
            r_fb = controller.switch_tab(tab_query="", browser_name="opera_gx")
            self.assertTrue(r_fb.ok)
            self.assertEqual(r_fb.details["method"], "ctrl_1_fallback")
            mock_hotkey.assert_called_with((browser_controller.VK_CONTROL, 0x31))
            self.assertGreaterEqual(mock_focus.call_count, 3)


if __name__ == "__main__":
    unittest.main()
