"""Windows UI automation for chat apps (WhatsApp, Discord, Instagram, Opera GX) and Windows Camera."""

from __future__ import annotations

import ctypes
import difflib
import json
import os
import re
import subprocess
import time
import unicodedata
from typing import Any

from asistente_voz.config import AssistantConfig
from asistente_voz.models import ActionResult

CREATE_NO_WINDOW: int = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Windows clipboard constants
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

# Virtual-Key codes
VK_BACK = 0x08
VK_RETURN = 0x0D
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12  # Alt
VK_ESCAPE = 0x1B
VK_SPACE = 0x20
VK_DOWN = 0x28
VK_A = 0x41
VK_F = 0x46
VK_K = 0x4B
VK_V = 0x56
VK_OEM_2 = 0xBF  # '/' key on US/standard layouts

KEYEVENTF_KEYUP = 0x0002
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004

_BROWSER_PROCESS_NAMES: frozenset[str] = frozenset(
    {"opera", "chrome", "msedge", "brave", "firefox"}
)

APP_ALIASES: dict[str, str] = {
    "whatsapp": "whatsapp",
    "guasap": "whatsapp",
    "wasap": "whatsapp",
    "wasa": "whatsapp",
    "what app": "whatsapp",
    "whats app": "whatsapp",
    "discord": "discord",
    "discor": "discord",
    "discort": "discord",
    "instagram": "instagram",
    "istagram": "instagram",
    "intagram": "instagram",
    "insta": "instagram",
    "opera": "opera_gx",
    "opera gx": "opera_gx",
    "operagx": "opera_gx",
    "opera_gx": "opera_gx",
    "telegram": "telegram",
    "messenger": "messenger",
}

APP_DISPLAY_NAMES: dict[str, str] = {
    "whatsapp": "WhatsApp",
    "discord": "Discord",
    "instagram": "Instagram",
    "opera_gx": "Opera GX",
    "telegram": "Telegram",
    "messenger": "Messenger",
}

APP_PROCESS_HINTS: dict[str, tuple[str, ...]] = {
    "whatsapp": ("WhatsApp", "WhatsApp.Root", "opera", "chrome", "msedge"),
    "discord": ("Discord", "opera", "chrome", "msedge"),
    "instagram": ("Instagram", "opera", "chrome", "msedge"),
    "opera_gx": ("opera",),
    "telegram": ("Telegram", "opera", "chrome", "msedge"),
    "messenger": ("Messenger", "opera", "chrome", "msedge"),
    "camera": ("WindowsCamera",),
}

CAMERA_MODES: dict[str, str] = {
    "open": "open",
    "abrir": "open",
    "photo": "photo",
    "foto": "photo",
    "tomar_foto": "photo",
    "take_photo": "photo",
    "captura": "photo",
    "video_start": "video_start",
    "record": "video_start",
    "grabar": "video_start",
    "video": "video_start",
    "grabar_video": "video_start",
    "start_recording": "video_start",
    "video_stop": "video_stop",
    "stop": "video_stop",
    "detener": "video_stop",
    "parar": "video_stop",
    "detener_grabacion": "video_stop",
    "stop_recording": "video_stop",
}


def _normalize(text: str) -> str:
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFKD", text)
    no_accents = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", no_accents.lower()).strip()


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _clean_chat_tokens(text: str) -> tuple[str, str]:
    norm = _normalize(text)
    spaced = re.sub(r"[^a-z0-9\s]", " ", norm)
    spaced = re.sub(r"\s+", " ", spaced).strip()
    compact = re.sub(r"[^a-z0-9]", "", norm)
    return spaced, compact


def _chat_name_match_score(query: str, candidate: str) -> float:
    """Calcula similitud difusa (insensible a acentos, espacios y emojis) entre query y candidate."""
    q_spaced, q_compact = _clean_chat_tokens(query)
    if not q_compact or not candidate:
        return 0.0

    first_line = candidate.splitlines()[0] if "\n" in candidate else candidate
    variants = [first_line, candidate] if first_line != candidate else [candidate]
    best = 0.0
    for variant in variants:
        c_spaced, c_compact = _clean_chat_tokens(variant)
        if not c_compact:
            continue
        if q_spaced == c_spaced or q_compact == c_compact:
            return 1.0
        if len(q_compact) >= 3 and (q_compact in c_compact or c_compact in q_compact):
            best = max(best, 0.95 if c_spaced.startswith(q_spaced) else 0.92)
            continue
        ratio_compact = difflib.SequenceMatcher(None, q_compact, c_compact).ratio()
        ratio_spaced = difflib.SequenceMatcher(None, q_spaced, c_spaced).ratio()
        best = max(best, ratio_compact, ratio_spaced)
    return best


class WindowInteractor:
    """Interacts with Windows chat apps and Windows Camera via ctypes clipboard/keys and UIA."""

    def __init__(self, config: AssistantConfig) -> None:
        self.config = config
        self.last_chat_app: str = ""
        self.last_chat_name: str = ""
        self._last_focused_process: str = ""
        self._last_focused_title: str = ""
        self._last_focused_hwnd: int = 0
        self._step_delay: float = 0.25

    # ------------------------------------------------------------------
    # Safe Unicode clipboard & keyboard primitives
    # ------------------------------------------------------------------

    def copy_to_clipboard(self, text: str) -> None:
        """Copy Unicode text (preserving accents and ñ) to Windows clipboard via CF_UNICODETEXT."""
        user32: Any = ctypes.windll.user32  # type: ignore[attr-defined]
        kernel32: Any = ctypes.windll.kernel32  # type: ignore[attr-defined]

        # Ensure safe 64-bit pointer handling when real ctypes DLL functions are active
        if hasattr(kernel32.GlobalAlloc, "argtypes"):
            kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
            kernel32.GlobalAlloc.restype = ctypes.c_void_p
            kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
            kernel32.GlobalLock.restype = ctypes.c_void_p
            kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
            kernel32.GlobalUnlock.restype = ctypes.c_int
            kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
            kernel32.GlobalFree.restype = ctypes.c_void_p
        if hasattr(user32.SetClipboardData, "argtypes"):
            user32.OpenClipboard.argtypes = [ctypes.c_void_p]
            user32.OpenClipboard.restype = ctypes.c_int
            user32.EmptyClipboard.argtypes = []
            user32.EmptyClipboard.restype = ctypes.c_int
            user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
            user32.SetClipboardData.restype = ctypes.c_void_p
            user32.CloseClipboard.argtypes = []
            user32.CloseClipboard.restype = ctypes.c_int

        encoded = text.encode("utf-16-le") + b"\x00\x00"
        h_global = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(encoded))
        if not h_global:
            raise OSError("GlobalAlloc falló al reservar memoria para el portapapeles.")

        locked = kernel32.GlobalLock(h_global)
        if not locked:
            kernel32.GlobalFree(h_global)
            raise OSError("GlobalLock falló al bloquear el bloque del portapapeles.")

        try:
            ctypes.memmove(locked, encoded, len(encoded))
        finally:
            kernel32.GlobalUnlock(h_global)

        opened = False
        for _ in range(5):
            if user32.OpenClipboard(None):
                opened = True
                break
            time.sleep(0.05)

        if not opened:
            kernel32.GlobalFree(h_global)
            raise OSError("No se pudo abrir el portapapeles de Windows.")

        try:
            user32.EmptyClipboard()
            if not user32.SetClipboardData(CF_UNICODETEXT, h_global):
                kernel32.GlobalFree(h_global)
                raise OSError("SetClipboardData falló al escribir texto Unicode.")
        finally:
            user32.CloseClipboard()

    def send_hotkey(self, keys: tuple[int, ...]) -> None:
        """Press a key combination in order and release in reverse order via keybd_event."""
        user32: Any = ctypes.windll.user32  # type: ignore[attr-defined]
        for vk in keys:
            user32.keybd_event(vk, 0, 0, 0)
        for vk in reversed(keys):
            user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)

    def paste_text(self, text: str) -> None:
        """Copy Unicode text to clipboard and paste it into the active control with Ctrl+V."""
        self.copy_to_clipboard(text)
        self.send_hotkey((VK_CONTROL, VK_V))

    # ------------------------------------------------------------------
    # Chat automation
    # ------------------------------------------------------------------

    def open_chat(self, chat_name: str, app_name: str = "") -> ActionResult:
        """Focus the chat app, search for chat_name, and open the top matching conversation."""
        clean_chat = chat_name.strip()
        if not clean_chat:
            return ActionResult(
                ok=False,
                message="Dime el nombre del chat o contacto al que quieres entrar.",
                action="open_chat",
            )

        app_key = self._normalize_app_key(app_name) or self.last_chat_app or "whatsapp"
        app_display = APP_DISPLAY_NAMES.get(app_key, app_key)

        focused = self._focus_app_window(app_key)
        method = "hotkey"

        try:
            if app_key == "discord":
                self.send_hotkey((VK_CONTROL, VK_K))
                self._wait()
                self.paste_text(clean_chat)
                self._wait()
                self.send_hotkey((VK_RETURN,))
                method = "discord_quick_switcher"
            elif app_key == "whatsapp":
                if self._uia_click_chat_result(app_key, clean_chat):
                    method = "uia_direct_chat"
                elif self._uia_focus_search_box(app_key):
                    method = "uia_search"
                    self._wait(0.12)
                    self.send_hotkey((VK_CONTROL, VK_A))
                    self.send_hotkey((VK_BACK,))
                    self.paste_text(clean_chat)
                    self._wait(0.55)
                    if not self._uia_click_chat_result(app_key, clean_chat):
                        self.send_hotkey((VK_DOWN,))
                        self._wait(0.15)
                        self.send_hotkey((VK_RETURN,))
                elif self._last_focused_process in _BROWSER_PROCESS_NAMES:
                    if self._uia_focus_whatsapp_web_search_rect(app_key):
                        method = "web_document_search"
                        self._wait(0.12)
                        self.send_hotkey((VK_CONTROL, VK_A))
                        self.send_hotkey((VK_BACK,))
                        self.paste_text(clean_chat)
                        self._wait(0.65)
                        if not self._uia_click_chat_result(app_key, clean_chat):
                            self.send_hotkey((VK_RETURN,))
                    else:
                        return ActionResult(
                            ok=False,
                            message=(
                                f"No pude encontrar el chat '{clean_chat}' ni el buscador de WhatsApp "
                                "abierto en el navegador. Abre primero el panel o pestaña de WhatsApp."
                            ),
                            action="open_chat",
                            details={
                                "chat_name": clean_chat,
                                "app": app_key,
                                "focused": focused,
                                "process": self._last_focused_process,
                                "method": "browser_uia_miss",
                            },
                        )
                else:
                    self.send_hotkey((VK_CONTROL, VK_F))
                    method = "whatsapp_shortcut"
                    self._wait(0.12)
                    self.send_hotkey((VK_CONTROL, VK_A))
                    self.send_hotkey((VK_BACK,))
                    self.paste_text(clean_chat)
                    self._wait(0.55)
                    self.send_hotkey((VK_DOWN,))
                    self._wait(0.15)
                    self.send_hotkey((VK_RETURN,))
            else:
                if self._uia_focus_search_box(app_key):
                    method = "uia_search"
                else:
                    self.send_hotkey((VK_CONTROL, VK_F))
                    method = "ctrl_f_search"
                self._wait()
                self.paste_text(clean_chat)
                self._wait()
                self.send_hotkey((VK_RETURN,))
        except Exception as exc:
            return ActionResult(
                ok=False,
                message=f"No pude abrir el chat '{clean_chat}' en {app_display} ahora mismo.",
                action="open_chat",
                details={"chat_name": clean_chat, "app": app_key, "error": str(exc)},
            )

        self.last_chat_app = app_key
        self.last_chat_name = clean_chat
        return ActionResult(
            ok=True,
            message=f"¡Listo! Buscando y abriendo el chat '{clean_chat}' en {app_display}.",
            action="open_chat",
            details={
                "chat_name": clean_chat,
                "app": app_key,
                "focused": focused,
                "method": method,
            },
        )

    def send_chat_message(
        self,
        text: str,
        app_name: str = "",
        send: bool = True,
        chat_name: str = "",
    ) -> ActionResult:
        """Write (and optionally send with Enter) a Unicode message in a chat or comment field."""
        clean_text = text.strip()
        if not clean_text:
            return ActionResult(
                ok=False,
                message="Dime qué mensaje quieres que escriba.",
                action="send_chat_message",
            )

        app_key = self._normalize_app_key(app_name) or self.last_chat_app or "whatsapp"
        app_display = APP_DISPLAY_NAMES.get(app_key, app_key)

        if chat_name.strip():
            open_res = self.open_chat(chat_name.strip(), app_name=app_key)
            if not open_res.ok:
                return open_res
            self._wait()
        else:
            self._focus_app_window(app_key)

        try:
            focused_input = self._uia_focus_message_input(app_key)
            self.paste_text(clean_text)
            if send:
                self._wait(0.1)
                self.send_hotkey((VK_RETURN,))
        except Exception as exc:
            return ActionResult(
                ok=False,
                message=f"No pude escribir el mensaje en {app_display} ahora mismo.",
                action="send_chat_message",
                details={
                    "text": clean_text,
                    "app": app_key,
                    "chat_name": chat_name.strip(),
                    "sent": False,
                    "error": str(exc),
                },
            )

        self.last_chat_app = app_key
        if chat_name.strip():
            self.last_chat_name = chat_name.strip()

        if send:
            msg = f"¡Enviado! Le escribí \"{clean_text}\" en {app_display}."
        else:
            msg = f"¡Listo! Dejé escrito \"{clean_text}\" en {app_display} sin enviarlo."

        return ActionResult(
            ok=True,
            message=msg,
            action="send_chat_message",
            details={
                "text": clean_text,
                "app": app_key,
                "chat_name": chat_name.strip() or self.last_chat_name,
                "sent": bool(send),
                "focused_input": focused_input,
            },
        )

    # ------------------------------------------------------------------
    # Windows Camera control
    # ------------------------------------------------------------------

    def camera_action(self, mode: str = "open") -> ActionResult:
        """Control the native Windows Camera app (open, photo, video_start, video_stop)."""
        canonical = CAMERA_MODES.get(_normalize(mode).replace(" ", "_")) or CAMERA_MODES.get(
            _normalize(mode)
        )
        if canonical is None:
            return ActionResult(
                ok=False,
                message=f"Modo de cámara no reconocido: '{mode}'.",
                action="camera_action",
                details={"mode": mode},
            )

        try:
            if canonical == "open":
                os.startfile("microsoft.windows.camera:")  # type: ignore[attr-defined]
                return ActionResult(
                    ok=True,
                    message="¡Listo! Abriendo la Cámara de Windows.",
                    action="camera_action",
                    details={"mode": "open", "method": "uri"},
                )

            if canonical == "photo":
                self._ensure_camera_open()
                self._uia_click_camera_button(
                    (
                        "Cambiar al modo de foto",
                        "Cambiar a modo foto",
                        "Switch to Photo mode",
                    )
                )
                clicked = self._uia_click_camera_button(
                    ("Tomar foto", "Hacer foto", "Take Photo", "Take photo")
                )
                method = "uia"
                if not clicked:
                    self.send_hotkey((VK_SPACE,))
                    method = "space_fallback"
                return ActionResult(
                    ok=True,
                    message="¡Sonríe! Foto capturada con la cámara.",
                    action="camera_action",
                    details={"mode": "photo", "method": method},
                )

            if canonical == "video_start":
                self._ensure_camera_open()
                self._uia_click_camera_button(
                    (
                        "Cambiar al modo de vídeo",
                        "Cambiar al modo de video",
                        "Cambiar a modo vídeo",
                        "Cambiar a modo video",
                        "Switch to Video mode",
                        "Switch to video mode",
                    )
                )
                self._wait(0.2)
                clicked = self._uia_click_camera_button(
                    (
                        "Tomar vídeo",
                        "Tomar video",
                        "Grabar vídeo",
                        "Grabar video",
                        "Iniciar grabación",
                        "Take Video",
                        "Take video",
                        "Start recording",
                    )
                )
                method = "uia"
                if not clicked:
                    self.send_hotkey((VK_SPACE,))
                    method = "space_fallback"
                return ActionResult(
                    ok=True,
                    message="¡Grabando video en la cámara!",
                    action="camera_action",
                    details={"mode": "video_start", "method": method},
                )

            # video_stop
            self._focus_app_window("camera")
            clicked = self._uia_click_camera_button(
                (
                    "Detener la grabación de vídeo",
                    "Detener la grabación de video",
                    "Detener vídeo",
                    "Detener video",
                    "Detener grabación",
                    "Stop taking Video",
                    "Stop taking video",
                    "Stop recording",
                )
            )
            method = "uia"
            if not clicked:
                self.send_hotkey((VK_SPACE,))
                method = "space_fallback"
            return ActionResult(
                ok=True,
                message="¡Listo! Grabación de video detenida.",
                action="camera_action",
                details={"mode": "video_stop", "method": method},
            )
        except Exception as exc:
            return ActionResult(
                ok=False,
                message="No pude controlar la cámara en este momento.",
                action="camera_action",
                details={"mode": canonical, "error": str(exc)},
            )

    # ------------------------------------------------------------------
    # Internal UIA & focus helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _normalize_app_key(app_name: str) -> str:
        norm = _normalize(app_name)
        if not norm:
            return ""
        return APP_ALIASES.get(norm, norm.replace(" ", "_"))

    def _wait(self, seconds: float | None = None) -> None:
        delay = self._step_delay if seconds is None else seconds
        if delay > 0:
            time.sleep(delay)

    def _ensure_camera_open(self) -> None:
        if not self._focus_app_window("camera"):
            os.startfile("microsoft.windows.camera:")  # type: ignore[attr-defined]
            self._wait(1.0)
            self._focus_app_window("camera")

    def _uia_window_selector_ps(self, app_key: str) -> str:
        proc_names = APP_PROCESS_HINTS.get(app_key, ("opera", "chrome", "msedge"))
        proc_array = ",".join(_ps_quote(p) for p in proc_names)
        title_hint = _ps_quote(app_key.replace("_", " ").lower())
        return f"""
$names = @({proc_array})
$fg = [WinFocusUI]::GetForegroundWindow()
$candidates = @()
foreach ($n in $names) {{
    $list = Get-Process -Name $n -ErrorAction SilentlyContinue | Where-Object {{ $_.MainWindowHandle -ne 0 }}
    foreach ($p in $list) {{ $candidates += $p }}
}}
$proc = $null
# 1) App nativa prioritaria
$proc = $candidates | Where-Object {{ $_.ProcessName.ToLower() -notin @('opera','chrome','msedge','brave','firefox') }} | Select-Object -First 1
# 2) Ventana de navegador cuyo título contenga la app (ej. WhatsApp)
if (-not $proc) {{
    $proc = $candidates | Where-Object {{ ($_.MainWindowTitle + '').ToLower().Contains({title_hint}) }} | Select-Object -First 1
}}
# 3) Ventana ya en primer plano
if (-not $proc) {{
    $proc = $candidates | Where-Object {{ $_.MainWindowHandle -eq $fg }} | Select-Object -First 1
}}
# 4) Primera ventana disponible
if (-not $proc) {{
    $proc = $candidates | Select-Object -First 1
}}
"""

    def _focus_app_window(self, app_key: str) -> bool:
        selector = self._uia_window_selector_ps(app_key)
        ps_script = f"""
Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public static class WinFocusUI {{
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool ShowWindowAsync(IntPtr hWnd, int nCmdShow);
}}
"@ -ErrorAction SilentlyContinue
{selector}
if (-not $proc) {{ exit 1 }}
if ($fg -ne $proc.MainWindowHandle) {{
    if ([WinFocusUI]::IsIconic($proc.MainWindowHandle)) {{
        [WinFocusUI]::ShowWindowAsync($proc.MainWindowHandle, 9) | Out-Null
    }}
    [WinFocusUI]::SetForegroundWindow($proc.MainWindowHandle) | Out-Null
}}
Write-Output ("OK:" + $proc.ProcessName + "|" + $proc.MainWindowTitle + "|" + $proc.MainWindowHandle.ToInt64())
exit 0
"""
        out = self._run_powershell(ps_script, timeout=5)
        for line in out.splitlines():
            if line.startswith("OK:"):
                payload = line.split(":", 1)[1]
                parts = payload.split("|")
                self._last_focused_process = parts[0].strip().lower()
                if len(parts) >= 2:
                    self._last_focused_title = parts[1].strip().lower()
                hwnd = 0
                if len(parts) >= 3:
                    try:
                        hwnd = int(parts[2].strip())
                    except ValueError:
                        hwnd = 0
                self._last_focused_hwnd = hwnd
                if hwnd > 0:
                    try:
                        user32: Any = ctypes.windll.user32  # type: ignore[attr-defined]
                        if user32.GetForegroundWindow() != hwnd:
                            if user32.IsIconic(hwnd):
                                user32.ShowWindow(hwnd, 9)
                            user32.BringWindowToTop(hwnd)
                            user32.SetForegroundWindow(hwnd)
                    except Exception:
                        pass
                return True
        if "OK" in out:
            return True
        return False

    def _uia_focus_search_box(self, app_key: str) -> bool:
        keywords = (
            "cuadro de texto para ingresar la",
            "buscar un chat",
            "buscar o empezar un chat",
            "search input textbox",
            "search or start new chat",
            "searchquerytextbox",
            "chatlistsearch",
            "buscar",
            "search",
            "empezar un chat",
            "start new chat",
            "filtrar",
        )
        exclude_keywords = (
            "direcciones",
            "address",
            "omnibox",
            "url",
            "buscar en la web",
            "search the web",
            "en la pagina",
            "in page",
            "find in page",
        )
        return self._uia_focus_edit(app_key, keywords, exclude_keywords=exclude_keywords)

    def _uia_focus_message_input(self, app_key: str) -> bool:
        keywords = (
            "mensaje",
            "message",
            "escribe un mensaje",
            "type a message",
            "comenta",
            "comment",
            "enviar mensaje",
        )
        return self._uia_focus_edit(app_key, keywords)

    def _uia_focus_edit(
        self,
        app_key: str,
        keywords: tuple[str, ...],
        exclude_keywords: tuple[str, ...] = (),
    ) -> bool:
        selector = self._uia_window_selector_ps(app_key)
        kw_array = ",".join(_ps_quote(k.lower()) for k in keywords)
        ex_array = ",".join(_ps_quote(k.lower()) for k in exclude_keywords)
        ps_script = f"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public static class WinFocusUI {{
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
}}
"@ -ErrorAction SilentlyContinue
{selector}
if (-not $proc) {{ exit 1 }}
$win = [System.Windows.Automation.AutomationElement]::FromHandle($proc.MainWindowHandle)
if (-not $win) {{ exit 1 }}
$cond = New-Object System.Windows.Automation.OrCondition(
    (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Edit)),
    (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Document))
)
$edits = $win.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond)
$kws = @({kw_array})
$excludes = @({ex_array})
foreach ($kw in $kws) {{
    foreach ($el in $edits) {{
        if ($el.Current.IsOffscreen) {{ continue }}
        $label = (($el.Current.Name + " " + $el.Current.HelpText + " " + $el.Current.AutomationId)).Trim().ToLower()
        $skip = $false
        foreach ($ex in $excludes) {{
            if ($ex -and $label.Contains($ex)) {{ $skip = $true; break }}
        }}
        if ($skip) {{ continue }}
        if ($label.Contains($kw)) {{
            try {{
                $el.SetFocus()
                Write-Output "FOCUSED"
                exit 0
            }} catch {{}}
        }}
    }}
}}
exit 1
"""
        if "FOCUSED" in self._run_powershell(ps_script, timeout=6):
            return True
        if self._last_focused_process in _BROWSER_PROCESS_NAMES:
            self._wait(0.3)
            return "FOCUSED" in self._run_powershell(ps_script, timeout=6)
        return False

    def _uia_focus_whatsapp_web_search_rect(self, app_key: str = "whatsapp") -> bool:
        selector = self._uia_window_selector_ps(app_key)
        ps_script = f"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
[StructLayout(LayoutKind.Sequential)]
public struct JARVIS_RECT {{ public int Left; public int Top; public int Right; public int Bottom; }}
public static class WinFocusUI {{
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr hWnd, out JARVIS_RECT lpRect);
}}
"@ -ErrorAction SilentlyContinue
{selector}
if (-not $proc) {{ exit 1 }}
$win = [System.Windows.Automation.AutomationElement]::FromHandle($proc.MainWindowHandle)
if ($win) {{
    $cond = New-Object System.Windows.Automation.PropertyCondition(
        [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
        [System.Windows.Automation.ControlType]::Document
    )
    $docs = $win.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond)
    foreach ($doc in $docs) {{
        if ($doc.Current.IsOffscreen) {{ continue }}
        $r = $doc.Current.BoundingRectangle
        if ($r.Width -ge 320 -and $r.Height -ge 300) {{
            [PSCustomObject]@{{
                mode = "document"
                left = [int]$r.X
                top = [int]$r.Y
                width = [int]$r.Width
                height = [int]$r.Height
            }} | ConvertTo-Json -Compress
            exit 0
        }}
    }}
}}
$wr = New-Object JARVIS_RECT
if ([WinFocusUI]::GetWindowRect($proc.MainWindowHandle, [ref]$wr)) {{
    $w = $wr.Right - $wr.Left
    $h = $wr.Bottom - $wr.Top
    if ($w -ge 400 -and $h -ge 350) {{
        [PSCustomObject]@{{
            mode = "window"
            left = [int]$wr.Left
            top = [int]$wr.Top
            width = [int]$w
            height = [int]$h
        }} | ConvertTo-Json -Compress
        exit 0
    }}
}}
exit 1
"""
        raw = self._run_powershell(ps_script, timeout=6)
        if not raw:
            return False
        try:
            rect = json.loads(raw)
            mode = str(rect.get("mode") or "document").lower()
            left = float(rect["left"])
            top = float(rect["top"])
            width = float(rect["width"])
            height = float(rect["height"])
        except (ValueError, TypeError, KeyError):
            return False

        if mode == "window":
            if width < 400 or height < 350:
                return False
            if self._last_focused_process == "opera":
                click_x = int(left + 200.0)
                click_y = int(top + 150.0)
            else:
                click_x = int(left + 160.0)
                click_y = int(top + 155.0)
        else:
            if width < 320 or height < 300:
                return False
            click_x = int(left + min(160.0, width * 0.25))
            click_y = int(top + 72.0)

        try:
            user32: Any = ctypes.windll.user32  # type: ignore[attr-defined]
            user32.SetCursorPos(click_x, click_y)
            user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
            user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
            self._wait(0.15)
            return True
        except Exception:
            return False

    def _uia_click_chat_result(self, app_key: str, chat_name: str) -> bool:
        if not _clean_chat_tokens(chat_name)[1]:
            return False
        selector = self._uia_window_selector_ps(app_key)
        ps_script = f"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public static class WinFocusUI {{
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
}}
"@ -ErrorAction SilentlyContinue
{selector}
if (-not $proc) {{ exit 1 }}
$win = [System.Windows.Automation.AutomationElement]::FromHandle($proc.MainWindowHandle)
if (-not $win) {{ exit 1 }}
$types = @(
    [System.Windows.Automation.ControlType]::ListItem,
    [System.Windows.Automation.ControlType]::Button,
    [System.Windows.Automation.ControlType]::Text,
    [System.Windows.Automation.ControlType]::Group,
    [System.Windows.Automation.ControlType]::DataItem,
    [System.Windows.Automation.ControlType]::Custom
)
$conds = @()
foreach ($t in $types) {{
    $conds += New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, $t)
}}
$orCond = New-Object System.Windows.Automation.OrCondition($conds)
$items = $win.FindAll([System.Windows.Automation.TreeScope]::Descendants, $orCond)
$out = @()
foreach ($el in $items) {{
    if ($el.Current.IsOffscreen) {{ continue }}
    $aid = ($el.Current.AutomationId + "").ToLower()
    if ($aid -match "search|buscar|chatlistsearch|searchquerytextbox|address|direcciones|omnibox") {{ continue }}
    $nm = ($el.Current.Name + "").Trim()
    if (-not $nm) {{ continue }}
    try {{
        $pt = $el.GetClickablePoint()
        $x = [int]$pt.X; $y = [int]$pt.Y
    }} catch {{
        $r = $el.Current.BoundingRectangle
        if ($r.Width -le 0 -or $r.Height -le 0) {{ continue }}
        $x = [int]($r.X + $r.Width / 2); $y = [int]($r.Y + $r.Height / 2)
    }}
    $out += [PSCustomObject]@{{ name = $nm; x = $x; y = $y }}
}}
if ($out.Count -eq 0) {{ exit 1 }}
$out | ConvertTo-Json -Compress
"""
        raw_json = self._run_powershell(ps_script, timeout=6)
        if not raw_json and self._last_focused_process in _BROWSER_PROCESS_NAMES:
            self._wait(0.3)
            raw_json = self._run_powershell(ps_script, timeout=6)
        if not raw_json:
            return False
        try:
            parsed = json.loads(raw_json)
        except ValueError:
            return False
        candidates = parsed if isinstance(parsed, list) else ([parsed] if isinstance(parsed, dict) else [])
        best_item: dict[str, Any] | None = None
        best_score = 0.0
        for item in candidates:
            if not isinstance(item, dict):
                continue
            score = _chat_name_match_score(chat_name, str(item.get("name", "")))
            if score >= 0.78 and score > best_score:
                best_score = score
                best_item = item
        if best_item is None:
            return False
        try:
            x = int(best_item["x"])
            y = int(best_item["y"])
            user32: Any = ctypes.windll.user32  # type: ignore[attr-defined]
            user32.SetCursorPos(x, y)
            user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
            user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
            return True
        except Exception:
            return False

    def _uia_click_camera_button(self, labels: tuple[str, ...]) -> bool:
        label_array = ",".join(_ps_quote(lbl.lower()) for lbl in labels)
        ps_script = f"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$proc = Get-Process -Name "WindowsCamera" -ErrorAction SilentlyContinue | Where-Object {{ $_.MainWindowHandle -ne 0 }} | Select-Object -First 1
if (-not $proc) {{ exit 1 }}
$win = [System.Windows.Automation.AutomationElement]::FromHandle($proc.MainWindowHandle)
if (-not $win) {{ exit 1 }}
$cond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)
$buttons = $win.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond)
$targets = @({label_array})
foreach ($btn in $buttons) {{
    if ($btn.Current.IsOffscreen) {{ continue }}
    $name = ($btn.Current.Name + "").Trim().ToLower()
    foreach ($t in $targets) {{
        if ($name -eq $t -or $name.Contains($t)) {{
            $pat = $null
            if ($btn.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$pat)) {{
                $pat.Invoke()
                Write-Output "CLICKED"
                exit 0
            }}
        }}
    }}
}}
exit 1
"""
        return "CLICKED" in self._run_powershell(ps_script, timeout=6)

    @staticmethod
    def _run_powershell(script: str, timeout: int = 6) -> str:
        try:
            completed = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    script,
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                creationflags=CREATE_NO_WINDOW,
            )
            if completed.returncode == 0:
                return (completed.stdout or "").strip()
        except Exception:
            pass
        return ""
