"""System Tray nativo, atajo global y Mini-HUD flotante para Jarvis (Windows).

Provee tres componentes desacoplados sin dependencias externas obligatorias:
1. SystemTrayManager: Icono en la bandeja del sistema de Windows usando ctypes
   (Shell_NotifyIconW) o pystray opcional si está instalado.
2. GlobalHotkeyManager: Atajo global nativo de Windows (RegisterHotKey /
   UnregisterHotKey) en un hilo dedicado con bucle de mensajes Win32.
3. FloatingMiniHUD: Tarjeta flotante compacta, sin bordes, siempre visible y
   arrastrable con estética oscura Opera GX para interacción rápida.
"""

from __future__ import annotations

import ctypes
import os
from pathlib import Path
import sys
import threading
from typing import Any, Callable

try:
    from ctypes import wintypes
except Exception:  # pragma: no cover - plataformas no Windows
    wintypes = None  # type: ignore[assignment]

try:
    import tkinter as tk
except Exception:  # pragma: no cover - entorno sin Tcl/Tk
    tk = None  # type: ignore[assignment]

try:
    from asistente_voz.ui_modern import MODERN_COLORS as _UI_MODERN_COLORS
except Exception:  # pragma: no cover - fallback defensivo
    _UI_MODERN_COLORS = {}

# Paleta oscura estilo Opera GX (coherente con ui_modern.py)
HUD_COLORS: dict[str, str] = {
    "bg_main": _UI_MODERN_COLORS.get("bg_main", "#050811"),
    "bg_header": _UI_MODERN_COLORS.get("bg_header", "#090F1D"),
    "bg_card": _UI_MODERN_COLORS.get("bg_card", "#0D1526"),
    "bg_input": _UI_MODERN_COLORS.get("bg_input", "#121D33"),
    "bg_hover": _UI_MODERN_COLORS.get("bg_hover", "#192744"),
    "border": _UI_MODERN_COLORS.get("border", "#1B2C4A"),
    "border_light": _UI_MODERN_COLORS.get("border_light", "#2A4A75"),
    "cyan": _UI_MODERN_COLORS.get("cyan", "#00E5FF"),
    "cyan_hover": _UI_MODERN_COLORS.get("cyan_hover", "#38ECFF"),
    "cyan_dim": _UI_MODERN_COLORS.get("cyan_dim", "#0A293A"),
    "magenta": _UI_MODERN_COLORS.get("magenta", "#FF2E63"),
    "magenta_hover": _UI_MODERN_COLORS.get("magenta_hover", "#FF527D"),
    "magenta_dim": _UI_MODERN_COLORS.get("magenta_dim", "#3D1224"),
    "violet": _UI_MODERN_COLORS.get("violet", "#8B5CF6"),
    "success": _UI_MODERN_COLORS.get("success", "#10B981"),
    "error": _UI_MODERN_COLORS.get("error", "#EF4444"),
    "text": _UI_MODERN_COLORS.get("text", "#F1F5F9"),
    "text_sec": _UI_MODERN_COLORS.get("text_sec", "#94A3B8"),
    "text_muted": _UI_MODERN_COLORS.get("text_muted", "#7C8EA6"),
}

DEFAULT_HOTKEY = "ctrl+alt+space"

# Constantes Win32 para bandeja y atajos globales
WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_QUIT = 0x0012
WM_COMMAND = 0x0111
WM_HOTKEY = 0x0312
WM_USER = 0x0400
WM_TRAYICON = WM_USER + 20
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_CONTEXTMENU = 0x007B

NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002

NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004

IMAGE_ICON = 1
LR_LOADFROMFILE = 0x00000010
LR_DEFAULTSIZE = 0x00000040
IDI_APPLICATION = 32512

MF_STRING = 0x00000000
MF_SEPARATOR = 0x00000800
TPM_LEFTALIGN = 0x0000
TPM_BOTTOMALIGN = 0x0020
TPM_RIGHTBUTTON = 0x0002

# Modificadores RegisterHotKey
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

# IDs y etiquetas del menú contextual de la bandeja (en español)
MENU_ID_TOGGLE_WINDOW = 1001
MENU_ID_SPEAK_NOW = 1002
MENU_ID_TOGGLE_HUD = 1003
MENU_ID_EXIT = 1004

TRAY_MENU_ITEMS: tuple[tuple[int, str, str], ...] = (
    (MENU_ID_TOGGLE_WINDOW, "Mostrar / Ocultar Jarvis", "toggle_window"),
    (MENU_ID_SPEAK_NOW, "Hablar ahora", "speak_now"),
    (MENU_ID_TOGGLE_HUD, "Mini-HUD", "toggle_hud"),
    (MENU_ID_EXIT, "Salir", "exit"),
)

# Mapa de modificadores y teclas virtuales (Win32 VK_*)
_MODIFIER_MAP: dict[str, int] = {
    "alt": MOD_ALT,
    "menu": MOD_ALT,
    "ctrl": MOD_CONTROL,
    "control": MOD_CONTROL,
    "shift": MOD_SHIFT,
    "mayus": MOD_SHIFT,
    "win": MOD_WIN,
    "windows": MOD_WIN,
    "super": MOD_WIN,
    "meta": MOD_WIN,
    "cmd": MOD_WIN,
}

_SPECIAL_VK_MAP: dict[str, int] = {
    "space": 0x20,
    "espacio": 0x20,
    "enter": 0x0D,
    "return": 0x0D,
    "tab": 0x09,
    "esc": 0x1B,
    "escape": 0x1B,
    "backspace": 0x08,
    "back": 0x08,
    "delete": 0x2E,
    "del": 0x2E,
    "supr": 0x2E,
    "insert": 0x2D,
    "ins": 0x2D,
    "home": 0x24,
    "inicio": 0x24,
    "end": 0x23,
    "fin": 0x23,
    "pageup": 0x21,
    "pgup": 0x21,
    "pagedown": 0x22,
    "pgdn": 0x22,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "printscreen": 0x2C,
    "pause": 0x13,
    "capslock": 0x14,
    "plus": 0xBB,
    "minus": 0xBD,
    "comma": 0xBC,
    "period": 0xBE,
    "slash": 0xBF,
    "semicolon": 0xBA,
    "tilde": 0xC0,
}

# Tipos seguros para 32-bit y 64-bit en Windows
_LRESULT = ctypes.c_ssize_t
_WNDPROC = (
    ctypes.WINFUNCTYPE(
        _LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
    )
    if sys.platform == "win32"
    else ctypes.CFUNCTYPE(
        _LRESULT, ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t
    )
)


if wintypes is not None:
    class _GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    class _WNDCLASSEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.UINT),
            ("style", wintypes.UINT),
            ("lpfnWndProc", _WNDPROC),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HANDLE),
            ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
            ("hIconSm", wintypes.HICON),
        ]

    class _NOTIFYICONDATAW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("hWnd", wintypes.HWND),
            ("uID", wintypes.UINT),
            ("uFlags", wintypes.UINT),
            ("uCallbackMessage", wintypes.UINT),
            ("hIcon", wintypes.HICON),
            ("szTip", wintypes.WCHAR * 128),
            ("dwState", wintypes.DWORD),
            ("dwStateMask", wintypes.DWORD),
            ("szInfo", wintypes.WCHAR * 256),
            ("uVersion", wintypes.UINT),
            ("szInfoTitle", wintypes.WCHAR * 64),
            ("dwInfoFlags", wintypes.DWORD),
            ("guidItem", _GUID),
            ("hBalloonIcon", wintypes.HICON),
        ]
else:  # pragma: no cover - plataformas no Windows
    _GUID = Any  # type: ignore[misc, assignment]
    _WNDCLASSEXW = Any  # type: ignore[misc, assignment]
    _NOTIFYICONDATAW = Any  # type: ignore[misc, assignment]


def resolve_tray_icon_path(icon_path: Path | str | None = None) -> Path | None:
    """Resuelve la ruta al archivo assets/jarvis.ico si existe."""
    candidates: list[Path] = []
    if icon_path is not None:
        candidates.append(Path(icon_path))

    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "assets" / "jarvis.ico")

    module_root = Path(__file__).resolve().parents[2]
    candidates.append(module_root / "assets" / "jarvis.ico")
    candidates.append(Path.cwd() / "assets" / "jarvis.ico")

    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


def _safe_invoke(
    callback: Callable[[], None] | None,
    dispatch: Callable[[Callable[[], None]], Any] | None = None,
) -> None:
    """Ejecuta un callback de forma segura (y opcionalmente en el hilo de UI)."""
    if callback is None:
        return
    if dispatch is not None:
        try:
            dispatch(callback)
            return
        except Exception:
            pass
    try:
        callback()
    except Exception:
        pass


def parse_hotkey(hotkey: str, *, no_repeat: bool = True) -> tuple[int, int]:
    """Convierte una cadena como 'ctrl+alt+space' o 'win+shift+j' a (modifiers, vk).

    Lanza ValueError si la combinación es vacía, desconocida o no incluye tecla principal.
    """
    if not isinstance(hotkey, str) or not hotkey.strip():
        raise ValueError("El atajo de teclado no puede estar vacío.")

    raw_tokens = [tok.strip().lower() for tok in hotkey.replace("-", "+").split("+")]
    tokens = [tok for tok in raw_tokens if tok]
    if not tokens:
        raise ValueError("El atajo de teclado no contiene teclas válidas.")

    modifiers = 0
    vk_code: int | None = None

    for token in tokens:
        if token in _MODIFIER_MAP:
            modifiers |= _MODIFIER_MAP[token]
            continue

        parsed_vk: int | None = None
        if token in _SPECIAL_VK_MAP:
            parsed_vk = _SPECIAL_VK_MAP[token]
        elif len(token) == 1 and "a" <= token <= "z":
            parsed_vk = ord(token.upper())
        elif len(token) == 1 and "0" <= token <= "9":
            parsed_vk = ord(token)
        elif token.startswith("f") and token[1:].isdigit():
            f_num = int(token[1:])
            if 1 <= f_num <= 24:
                parsed_vk = 0x70 + (f_num - 1)

        if parsed_vk is None:
            raise ValueError(f"Tecla no reconocida en el atajo: '{token}'.")
        if vk_code is not None:
            raise ValueError(
                f"El atajo '{hotkey}' solo puede tener una tecla principal."
            )
        vk_code = parsed_vk

    if vk_code is None:
        raise ValueError(
            f"El atajo '{hotkey}' debe incluir una tecla principal además de modificadores."
        )

    if no_repeat:
        modifiers |= MOD_NOREPEAT

    return modifiers, vk_code


def _configure_win32_apis(
    user32: Any,
    shell32: Any | None = None,
    kernel32: Any | None = None,
) -> None:
    """Configura firmas argtypes/restype para llamadas seguras en Windows x64."""
    try:
        user32.DefWindowProcW.argtypes = [
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        user32.DefWindowProcW.restype = _LRESULT
        user32.RegisterClassExW.argtypes = [ctypes.POINTER(_WNDCLASSEXW)]
        user32.RegisterClassExW.restype = wintypes.ATOM
        user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
        user32.UnregisterClassW.restype = wintypes.BOOL
        user32.CreateWindowExW.argtypes = [
            wintypes.DWORD,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.DWORD,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.HWND,
            wintypes.HMENU,
            wintypes.HINSTANCE,
            wintypes.LPVOID,
        ]
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.DestroyWindow.argtypes = [wintypes.HWND]
        user32.DestroyWindow.restype = wintypes.BOOL
        user32.PostMessageW.argtypes = [
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        user32.PostMessageW.restype = wintypes.BOOL
        user32.PostThreadMessageW.argtypes = [
            wintypes.DWORD,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        user32.PostThreadMessageW.restype = wintypes.BOOL
        user32.GetMessageW.argtypes = [
            ctypes.POINTER(wintypes.MSG),
            wintypes.HWND,
            wintypes.UINT,
            wintypes.UINT,
        ]
        user32.GetMessageW.restype = ctypes.c_int
        user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
        user32.TranslateMessage.restype = wintypes.BOOL
        user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
        user32.DispatchMessageW.restype = _LRESULT
        user32.CreatePopupMenu.argtypes = []
        user32.CreatePopupMenu.restype = wintypes.HMENU
        user32.AppendMenuW.argtypes = [
            wintypes.HMENU,
            wintypes.UINT,
            ctypes.c_size_t,
            wintypes.LPCWSTR,
        ]
        user32.AppendMenuW.restype = wintypes.BOOL
        user32.TrackPopupMenu.argtypes = [
            wintypes.HMENU,
            wintypes.UINT,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.HWND,
            ctypes.c_void_p,
        ]
        user32.TrackPopupMenu.restype = wintypes.BOOL
        user32.DestroyMenu.argtypes = [wintypes.HMENU]
        user32.DestroyMenu.restype = wintypes.BOOL
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        user32.SetForegroundWindow.restype = wintypes.BOOL
        user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
        user32.GetCursorPos.restype = wintypes.BOOL
        user32.LoadImageW.argtypes = [
            wintypes.HINSTANCE,
            wintypes.LPCWSTR,
            wintypes.UINT,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        user32.LoadImageW.restype = wintypes.HANDLE
        user32.LoadIconW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
        user32.LoadIconW.restype = wintypes.HICON
        user32.DestroyIcon.argtypes = [wintypes.HICON]
        user32.DestroyIcon.restype = wintypes.BOOL
        user32.RegisterHotKey.argtypes = [
            wintypes.HWND,
            ctypes.c_int,
            wintypes.UINT,
            wintypes.UINT,
        ]
        user32.RegisterHotKey.restype = wintypes.BOOL
        user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.UnregisterHotKey.restype = wintypes.BOOL
        user32.PostQuitMessage.argtypes = [ctypes.c_int]
        user32.PostQuitMessage.restype = None
    except Exception:
        pass

    if shell32 is not None:
        try:
            shell32.Shell_NotifyIconW.argtypes = [
                wintypes.DWORD,
                ctypes.POINTER(_NOTIFYICONDATAW),
            ]
            shell32.Shell_NotifyIconW.restype = wintypes.BOOL
        except Exception:
            pass

    if kernel32 is not None:
        try:
            kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
            kernel32.GetModuleHandleW.restype = wintypes.HMODULE
            kernel32.GetCurrentThreadId.argtypes = []
            kernel32.GetCurrentThreadId.restype = wintypes.DWORD
        except Exception:
            pass


class SystemTrayManager:
    """Gestiona el icono nativo de Jarvis en la bandeja del sistema de Windows.

    Usa Shell_NotifyIconW vía ctypes sin requerir paquetes pip externos.
    En plataformas no Windows o entornos headless (enabled=False), opera como
    un no-op seguro.
    """

    def __init__(
        self,
        *,
        tooltip: str = "Jarvis - Asistente de Voz",
        icon_path: Path | str | None = None,
        on_toggle_window: Callable[[], None] | None = None,
        on_speak_now: Callable[[], None] | None = None,
        on_toggle_hud: Callable[[], None] | None = None,
        on_exit: Callable[[], None] | None = None,
        dispatch: Callable[[Callable[[], None]], Any] | None = None,
        enabled: bool = True,
        user32: Any = None,
        shell32: Any = None,
        kernel32: Any = None,
        platform: str | None = None,
    ) -> None:
        self.tooltip = tooltip[:127]
        self.icon_path = resolve_tray_icon_path(icon_path)
        self._callbacks: dict[int, Callable[[], None] | None] = {
            MENU_ID_TOGGLE_WINDOW: on_toggle_window,
            MENU_ID_SPEAK_NOW: on_speak_now,
            MENU_ID_TOGGLE_HUD: on_toggle_hud,
            MENU_ID_EXIT: on_exit,
        }
        self._action_to_id: dict[str, int] = {
            action: menu_id for menu_id, _label, action in TRAY_MENU_ITEMS
        }
        self._dispatch = dispatch
        self._enabled = enabled
        self._platform = platform if platform is not None else sys.platform

        self._user32 = user32
        self._shell32 = shell32
        self._kernel32 = kernel32

        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._thread_id: int = 0
        self._hwnd: int = 0
        self._hicon: int = 0
        self._owns_icon: bool = False
        self._hinstance: int = 0
        self._class_name: str = ""
        self._wndproc_ref: Any = None
        self._icon_added: bool = False
        self._running: bool = False
        self._ready_event = threading.Event()
        self._started_ok: bool = False

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def menu_items(self) -> list[tuple[int, str]]:
        """Devuelve las entradas del menú contextual como (id, etiqueta)."""
        return [(menu_id, label) for menu_id, label, _action in TRAY_MENU_ITEMS]

    def _ensure_apis(self) -> bool:
        if not self._enabled or self._platform != "win32":
            return False
        if self._user32 is None or self._shell32 is None or self._kernel32 is None:
            try:
                windll = getattr(ctypes, "windll", None)
                if windll is None:
                    return False
                if self._user32 is None:
                    self._user32 = windll.user32
                if self._shell32 is None:
                    self._shell32 = windll.shell32
                if self._kernel32 is None:
                    self._kernel32 = windll.kernel32
            except Exception:
                return False
        _configure_win32_apis(self._user32, self._shell32, self._kernel32)
        return True

    def start(self, timeout: float = 2.0) -> bool:
        """Inicia el icono en la bandeja del sistema en un hilo dedicado."""
        with self._lock:
            if self._running:
                return True
            if not self._ensure_apis():
                return False

            self._ready_event.clear()
            self._started_ok = False
            self._running = True
            self._thread = threading.Thread(
                target=self._run_message_loop,
                name="JarvisSystemTray",
                daemon=True,
            )
            self._thread.start()

        self._ready_event.wait(timeout=timeout)
        return self._started_ok

    def stop(self, timeout: float = 2.0) -> None:
        """Elimina el icono de la bandeja y detiene el hilo de mensajes."""
        with self._lock:
            thread = self._thread
            hwnd = self._hwnd
            thread_id = self._thread_id
            self._running = False

        if self._user32 is not None:
            try:
                if hwnd:
                    self._user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
                elif thread_id:
                    self._user32.PostThreadMessageW(thread_id, WM_QUIT, 0, 0)
            except Exception:
                pass

        if thread is not None and thread.is_alive():
            if threading.current_thread() is not thread:
                thread.join(timeout=timeout)

        with self._lock:
            self._thread = None
            self._thread_id = 0
            self._hwnd = 0
            self._icon_added = False

    def set_tooltip(self, tooltip: str) -> bool:
        """Actualiza el texto emergente del icono en la bandeja."""
        self.tooltip = (tooltip or "Jarvis")[:127]
        if not self._running or not self._hwnd or not self._icon_added:
            return False
        if self._shell32 is None:
            return False
        try:
            nid = self._build_notify_data(flags=NIF_TIP)
            return bool(self._shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid)))
        except Exception:
            return False

    def dispatch_menu_action(self, menu_id: int) -> bool:
        """Ejecuta el callback asociado a un ID de menú (útil para pruebas)."""
        if menu_id not in self._callbacks:
            return False
        callback = self._callbacks.get(menu_id)
        _safe_invoke(callback, self._dispatch)
        return True

    def trigger_action(self, action: str) -> bool:
        """Ejecuta una acción por nombre: toggle_window, speak_now, toggle_hud, exit."""
        menu_id = self._action_to_id.get(action)
        if menu_id is None:
            return False
        return self.dispatch_menu_action(menu_id)

    def _load_icon_handle(self) -> tuple[int, bool]:
        if self.icon_path is not None and self.icon_path.is_file():
            try:
                handle = self._user32.LoadImageW(
                    None,
                    str(self.icon_path),
                    IMAGE_ICON,
                    0,
                    0,
                    LR_LOADFROMFILE | LR_DEFAULTSIZE,
                )
                if handle:
                    return int(handle), True
            except Exception:
                pass
        try:
            default_icon = self._user32.LoadIconW(None, ctypes.c_void_p(IDI_APPLICATION))
            return int(default_icon or 0), False
        except Exception:
            return 0, False

    def _build_notify_data(self, flags: int) -> _NOTIFYICONDATAW:
        nid = _NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(_NOTIFYICONDATAW)
        nid.hWnd = self._hwnd
        nid.uID = 1
        nid.uFlags = flags
        nid.uCallbackMessage = WM_TRAYICON
        nid.hIcon = self._hicon
        nid.szTip = self.tooltip[:127]
        return nid

    def _show_context_menu(self, hwnd: int) -> None:
        hmenu = self._user32.CreatePopupMenu()
        if not hmenu:
            return
        try:
            for menu_id, label, action in TRAY_MENU_ITEMS:
                if action == "exit":
                    self._user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
                self._user32.AppendMenuW(hmenu, MF_STRING, menu_id, label)

            pt = wintypes.POINT()
            self._user32.GetCursorPos(ctypes.byref(pt))
            self._user32.SetForegroundWindow(hwnd)
            self._user32.TrackPopupMenu(
                hmenu,
                TPM_LEFTALIGN | TPM_BOTTOMALIGN | TPM_RIGHTBUTTON,
                pt.x,
                pt.y,
                0,
                hwnd,
                None,
            )
            self._user32.PostMessageW(hwnd, 0, 0, 0)
        finally:
            self._user32.DestroyMenu(hmenu)

    def _wnd_proc(self, hwnd: int, msg: int, wparam: int, lparam: int) -> int:
        if msg == WM_TRAYICON:
            event = lparam & 0xFFFF
            if event in (WM_RBUTTONUP, WM_CONTEXTMENU):
                self._show_context_menu(hwnd)
                return 0
            if event in (WM_LBUTTONDBLCLK, WM_LBUTTONUP):
                self.dispatch_menu_action(MENU_ID_TOGGLE_WINDOW)
                return 0
        elif msg == WM_COMMAND:
            menu_id = wparam & 0xFFFF
            if self.dispatch_menu_action(menu_id):
                return 0
        elif msg == WM_CLOSE:
            self._user32.DestroyWindow(hwnd)
            return 0
        elif msg == WM_DESTROY:
            self._user32.PostQuitMessage(0)
            return 0
        return int(self._user32.DefWindowProcW(hwnd, msg, wparam, lparam))

    def _cleanup_native(self) -> None:
        if self._icon_added and self._hwnd and self._shell32 is not None:
            try:
                nid = self._build_notify_data(flags=0)
                self._shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
            except Exception:
                pass
            self._icon_added = False

        if self._owns_icon and self._hicon and self._user32 is not None:
            try:
                self._user32.DestroyIcon(self._hicon)
            except Exception:
                pass
        self._hicon = 0
        self._owns_icon = False

        if self._class_name and self._hinstance and self._user32 is not None:
            try:
                self._user32.UnregisterClassW(self._class_name, self._hinstance)
            except Exception:
                pass
        self._class_name = ""
        self._hwnd = 0

    def _run_message_loop(self) -> None:
        try:
            self._thread_id = int(self._kernel32.GetCurrentThreadId())
            self._hinstance = int(self._kernel32.GetModuleHandleW(None) or 0)
            self._class_name = f"JarvisTrayWindow_{os.getpid()}_{id(self)}"
            self._wndproc_ref = _WNDPROC(self._wnd_proc)

            wc = _WNDCLASSEXW()
            wc.cbSize = ctypes.sizeof(_WNDCLASSEXW)
            wc.lpfnWndProc = self._wndproc_ref
            wc.hInstance = self._hinstance
            wc.lpszClassName = self._class_name

            if not self._user32.RegisterClassExW(ctypes.byref(wc)):
                self._running = False
                self._ready_event.set()
                return

            hwnd = self._user32.CreateWindowExW(
                0,
                self._class_name,
                "JarvisTrayHidden",
                0,
                0,
                0,
                0,
                0,
                None,
                None,
                self._hinstance,
                None,
            )
            if not hwnd:
                self._running = False
                self._cleanup_native()
                self._ready_event.set()
                return

            self._hwnd = int(hwnd)
            self._hicon, self._owns_icon = self._load_icon_handle()

            flags = NIF_MESSAGE | NIF_TIP
            if self._hicon:
                flags |= NIF_ICON
            nid = self._build_notify_data(flags=flags)
            if not self._shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)):
                self._user32.DestroyWindow(self._hwnd)
                self._running = False
                self._cleanup_native()
                self._ready_event.set()
                return

            self._icon_added = True
            self._started_ok = True
            self._ready_event.set()

            msg = wintypes.MSG()
            while self._running:
                ret = int(self._user32.GetMessageW(ctypes.byref(msg), None, 0, 0))
                if ret <= 0:
                    break
                self._user32.TranslateMessage(ctypes.byref(msg))
                self._user32.DispatchMessageW(ctypes.byref(msg))
        except Exception:
            self._running = False
            self._ready_event.set()
        finally:
            self._running = False
            self._cleanup_native()


class GlobalHotkeyManager:
    """Registra un atajo global de Windows vía RegisterHotKey en un hilo dedicado.

    Ejemplo:
        mgr = GlobalHotkeyManager("ctrl+alt+space", callback=on_hotkey)
        mgr.start()
        ...
        mgr.stop()
    """

    def __init__(
        self,
        hotkey: str = DEFAULT_HOTKEY,
        callback: Callable[[], None] | None = None,
        *,
        dispatch: Callable[[Callable[[], None]], Any] | None = None,
        no_repeat: bool = True,
        hotkey_id: int = 1,
        enabled: bool = True,
        user32: Any = None,
        kernel32: Any = None,
        platform: str | None = None,
    ) -> None:
        self.hotkey = hotkey
        self.no_repeat = no_repeat
        self.hotkey_id = int(hotkey_id)
        self.modifiers, self.vk_code = parse_hotkey(hotkey, no_repeat=no_repeat)
        self._callback = callback
        self._dispatch = dispatch
        self._enabled = enabled
        self._platform = platform if platform is not None else sys.platform
        self._user32 = user32
        self._kernel32 = kernel32

        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._thread_id: int = 0
        self._running: bool = False
        self._registered: bool = False
        self._ready_event = threading.Event()

    @property
    def is_running(self) -> bool:
        return self._running and self._registered

    def _ensure_apis(self) -> bool:
        if not self._enabled or self._platform != "win32":
            return False
        if self._user32 is None or self._kernel32 is None:
            try:
                windll = getattr(ctypes, "windll", None)
                if windll is None:
                    return False
                if self._user32 is None:
                    self._user32 = windll.user32
                if self._kernel32 is None:
                    self._kernel32 = windll.kernel32
            except Exception:
                return False
        _configure_win32_apis(self._user32, None, self._kernel32)
        return True

    def start(self, timeout: float = 2.0) -> bool:
        """Registra el atajo y arranca el hilo de escucha de WM_HOTKEY."""
        with self._lock:
            if self._running and self._registered:
                return True
            if not self._ensure_apis():
                return False

            self._ready_event.clear()
            self._registered = False
            self._running = True
            self._thread = threading.Thread(
                target=self._run_loop,
                name="JarvisGlobalHotkey",
                daemon=True,
            )
            self._thread.start()

        self._ready_event.wait(timeout=timeout)
        return self._registered

    def stop(self, timeout: float = 2.0) -> None:
        """Detiene el hilo de escucha y desregistra el atajo global."""
        with self._lock:
            thread = self._thread
            thread_id = self._thread_id
            self._running = False

        if thread_id and self._user32 is not None:
            try:
                self._user32.PostThreadMessageW(thread_id, WM_QUIT, 0, 0)
            except Exception:
                pass

        if thread is not None and thread.is_alive():
            if threading.current_thread() is not thread:
                thread.join(timeout=timeout)

        with self._lock:
            self._thread = None
            self._thread_id = 0
            self._registered = False

    def trigger(self) -> None:
        """Invoca el callback del atajo de forma segura."""
        _safe_invoke(self._callback, self._dispatch)

    def _run_loop(self) -> None:
        registered = False
        try:
            self._thread_id = int(self._kernel32.GetCurrentThreadId())
            ok = bool(
                self._user32.RegisterHotKey(
                    None, self.hotkey_id, self.modifiers, self.vk_code
                )
            )
            if not ok:
                self._running = False
                self._registered = False
                self._ready_event.set()
                return

            registered = True
            self._registered = True
            self._ready_event.set()

            msg = wintypes.MSG()
            while self._running:
                ret = int(self._user32.GetMessageW(ctypes.byref(msg), None, 0, 0))
                if ret <= 0:
                    break
                if msg.message == WM_HOTKEY and int(msg.wParam) == self.hotkey_id:
                    self.trigger()
        except Exception:
            self._running = False
            self._registered = False
            self._ready_event.set()
        finally:
            if registered and self._user32 is not None:
                try:
                    self._user32.UnregisterHotKey(None, self.hotkey_id)
                except Exception:
                    pass
            self._registered = False
            self._running = False


# Estados normalizados del Mini-HUD: clave -> (etiqueta_es, color_acento)
HUD_STATE_META: dict[str, tuple[str, str]] = {
    "idle": ("Listo", HUD_COLORS["cyan"]),
    "listening": ("Escuchando...", HUD_COLORS["success"]),
    "thinking": ("Pensando...", HUD_COLORS["violet"]),
    "speaking": ("Hablando...", HUD_COLORS["cyan_hover"]),
    "error": ("Error", HUD_COLORS["error"]),
}

_STATE_ALIASES: dict[str, str] = {
    "idle": "idle",
    "ready": "idle",
    "listo": "idle",
    "en espera": "idle",
    "listening": "listening",
    "escuchando": "listening",
    "escuchando...": "listening",
    "thinking": "thinking",
    "processing": "thinking",
    "pensando": "thinking",
    "pensando...": "thinking",
    "procesando": "thinking",
    "procesando...": "thinking",
    "speaking": "speaking",
    "hablando": "speaking",
    "hablando...": "speaking",
    "error": "error",
}


def normalize_hud_state(state: str) -> tuple[str, str, str]:
    """Normaliza un nombre de estado a (clave_canónica, etiqueta_visible, color_hex)."""
    raw = (state or "").strip()
    key = _STATE_ALIASES.get(raw.lower())
    if key is not None:
        label, color = HUD_STATE_META[key]
        return key, label, color
    if raw:
        return "custom", raw, HUD_COLORS["cyan"]
    label, color = HUD_STATE_META["idle"]
    return "idle", label, color


def compute_hud_position(
    screen_w: int,
    screen_h: int,
    width: int,
    height: int,
    position: str = "bottom-center",
    margin: int = 56,
) -> tuple[int, int]:
    """Calcula coordenadas (x, y) centradas arriba o abajo dentro de la pantalla."""
    x = max(8, (screen_w - width) // 2)
    pos = (position or "bottom-center").strip().lower()
    if pos == "top-center":
        y = max(8, margin)
    else:
        y = max(8, screen_h - height - margin)
    return x, y


def truncate_snippet(text: str, max_chars: int = 160) -> str:
    """Compacta espacios y recorta texto largo para el Mini-HUD."""
    cleaned = " ".join((text or "").split())
    if len(cleaned) <= max_chars:
        return cleaned
    return cleaned[: max(1, max_chars - 1)].rstrip() + "…"


class FloatingMiniHUD:
    """Mini-HUD flotante sin bordes, siempre visible y arrastrable para Jarvis.

    Seguro de importar e instanciar sin pantalla; los widgets Tkinter se crean
    de forma diferida al invocar show() (o explícitamente mediante _ensure_window()).
    """

    PLACEHOLDER_TEXT = "Escribe a Jarvis..."

    def __init__(
        self,
        master: Any = None,
        *,
        on_send_text: Callable[[str], None] | None = None,
        on_toggle_mic: Callable[[], None] | None = None,
        on_open_main: Callable[[], None] | None = None,
        on_hide: Callable[[], None] | None = None,
        position: str = "bottom-center",
        colors: dict[str, str] | None = None,
        width: int = 460,
        height: int = 132,
        alpha: float = 0.96,
    ) -> None:
        self.master = master
        self._on_send_text = on_send_text
        self._on_toggle_mic = on_toggle_mic
        self._on_open_main = on_open_main
        self._on_hide = on_hide
        self.position = position if position in ("bottom-center", "top-center") else "bottom-center"
        self.colors: dict[str, str] = dict(HUD_COLORS)
        if colors:
            self.colors.update(colors)
        self.width = max(320, int(width))
        self.height = max(108, int(height))
        self.alpha = max(0.5, min(1.0, float(alpha)))

        self._window: Any = None
        self._visible: bool = False
        self._state_key: str = "idle"
        self._status_label: str = HUD_STATE_META["idle"][0]
        self._status_color: str = self.colors["cyan"]
        self._snippet_text: str = "Listo para ayudarte."
        self._placeholder_active: bool = False

        # Widgets (creados al construir la ventana)
        self._status_dot: Any = None
        self._status_lbl: Any = None
        self._snippet_lbl: Any = None
        self._entry: Any = None
        self._mic_btn: Any = None
        self._send_btn: Any = None
        self._close_btn: Any = None
        self._accent_bar: Any = None

        # Estado de arrastre
        self._drag_origin_x: int = 0
        self._drag_origin_y: int = 0

    @property
    def is_visible(self) -> bool:
        return self._visible

    @property
    def state(self) -> str:
        return self._state_key

    @property
    def status_label(self) -> str:
        return self._status_label

    @property
    def snippet_text(self) -> str:
        return self._snippet_text

    def _ensure_window(self) -> bool:
        if self._window is not None:
            try:
                if self._window.winfo_exists():
                    return True
            except Exception:
                self._window = None

        if tk is None or self.master is None:
            return False

        try:
            win = tk.Toplevel(self.master)
        except Exception:
            return False

        self._window = win
        win.withdraw()
        win.overrideredirect(True)
        try:
            win.attributes("-topmost", True)
        except Exception:
            pass
        try:
            win.attributes("-alpha", self.alpha)
        except Exception:
            pass
        win.configure(bg=self.colors["border_light"])

        # Contenedor principal con borde neón sutil de 1px
        card = tk.Frame(win, bg=self.colors["bg_card"], bd=0, highlightthickness=0)
        card.pack(fill="both", expand=True, padx=1, pady=1)

        # Barra de acento superior (cambia según estado)
        self._accent_bar = tk.Frame(card, bg=self._status_color, height=3)
        self._accent_bar.pack(fill="x", side="top")

        # Cabecera arrastrable: punto de estado + título + controles
        header = tk.Frame(card, bg=self.colors["bg_header"], padx=10, pady=6)
        header.pack(fill="x")

        self._status_dot = tk.Canvas(
            header,
            width=10,
            height=10,
            bg=self.colors["bg_header"],
            highlightthickness=0,
            bd=0,
        )
        self._status_dot.create_oval(
            1, 1, 9, 9, fill=self._status_color, outline="", tags="dot"
        )
        self._status_dot.pack(side="left", padx=(0, 6))

        brand_lbl = tk.Label(
            header,
            text="JARVIS",
            bg=self.colors["bg_header"],
            fg=self.colors["cyan"],
            font=("Segoe UI", 9, "bold"),
        )
        brand_lbl.pack(side="left")

        sep_lbl = tk.Label(
            header,
            text="·",
            bg=self.colors["bg_header"],
            fg=self.colors["text_muted"],
            font=("Segoe UI", 9),
        )
        sep_lbl.pack(side="left", padx=5)

        self._status_lbl = tk.Label(
            header,
            text=self._status_label,
            bg=self.colors["bg_header"],
            fg=self.colors["text"],
            font=("Segoe UI", 9, "bold"),
        )
        self._status_lbl.pack(side="left")

        self._close_btn = tk.Button(
            header,
            text="✕",
            command=self.hide,
            bg=self.colors["bg_header"],
            fg=self.colors["text_sec"],
            activebackground=self.colors["magenta_dim"],
            activeforeground=self.colors["magenta"],
            bd=0,
            relief="flat",
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
            padx=6,
            pady=0,
        )
        self._close_btn.pack(side="right")

        if self._on_open_main is not None:
            open_btn = tk.Button(
                header,
                text="Abrir",
                command=self._handle_open_main,
                bg=self.colors["bg_input"],
                fg=self.colors["text_sec"],
                activebackground=self.colors["bg_hover"],
                activeforeground=self.colors["cyan"],
                bd=0,
                relief="flat",
                font=("Segoe UI", 8),
                cursor="hand2",
                padx=7,
                pady=1,
            )
            open_btn.pack(side="right", padx=(0, 6))

        # Cuerpo: transcripción o respuesta en vivo
        body = tk.Frame(card, bg=self.colors["bg_card"], padx=12, pady=6)
        body.pack(fill="both", expand=True)

        self._snippet_lbl = tk.Label(
            body,
            text=truncate_snippet(self._snippet_text),
            bg=self.colors["bg_card"],
            fg=self.colors["text_sec"],
            font=("Segoe UI", 9),
            anchor="w",
            justify="left",
            wraplength=self.width - 30,
        )
        self._snippet_lbl.pack(fill="x", anchor="w")

        # Fila inferior: entrada rápida + botón enviar + botón micrófono
        footer = tk.Frame(card, bg=self.colors["bg_card"], padx=10, pady=8)
        footer.pack(fill="x", side="bottom")

        self._mic_btn = tk.Button(
            footer,
            text="🎙",
            command=self._handle_toggle_mic,
            bg=self.colors["bg_input"],
            fg=self.colors["cyan"],
            activebackground=self.colors["bg_hover"],
            activeforeground=self.colors["cyan_hover"],
            bd=0,
            relief="flat",
            font=("Segoe UI", 10, "bold"),
            cursor="hand2",
            width=3,
            pady=3,
        )
        self._mic_btn.pack(side="left", padx=(0, 6))

        self._entry = tk.Entry(
            footer,
            bg=self.colors["bg_input"],
            fg=self.colors["text"],
            insertbackground=self.colors["cyan"],
            relief="flat",
            bd=0,
            font=("Segoe UI", 9),
            highlightthickness=1,
            highlightbackground=self.colors["border"],
            highlightcolor=self.colors["cyan"],
        )
        self._entry.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 6))
        self._entry.bind("<Return>", self._handle_send_event)
        self._entry.bind("<FocusIn>", self._on_entry_focus_in)
        self._entry.bind("<FocusOut>", self._on_entry_focus_out)
        self._set_placeholder()

        self._send_btn = tk.Button(
            footer,
            text="Enviar",
            command=self._handle_send_text,
            bg=self.colors["cyan_dim"],
            fg=self.colors["cyan"],
            activebackground=self.colors["cyan"],
            activeforeground=self.colors["bg_main"],
            bd=0,
            relief="flat",
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
            padx=10,
            pady=3,
        )
        self._send_btn.pack(side="right")

        # Atajo Escape para ocultar
        win.bind("<Escape>", lambda _e: self.hide())
        self._entry.bind("<Escape>", lambda _e: self.hide())

        # Arrastrar desde la cabecera o cuerpo
        for drag_widget in (header, brand_lbl, sep_lbl, self._status_lbl, body, self._snippet_lbl):
            drag_widget.bind("<ButtonPress-1>", self._start_drag)
            drag_widget.bind("<B1-Motion>", self._on_drag)

        self._apply_state_to_widgets()
        return True

    def _set_placeholder(self) -> None:
        if self._entry is None:
            return
        self._entry.delete(0, "end")
        self._entry.insert(0, self.PLACEHOLDER_TEXT)
        self._entry.configure(fg=self.colors["text_muted"])
        self._placeholder_active = True

    def _on_entry_focus_in(self, _event: Any = None) -> None:
        if self._placeholder_active and self._entry is not None:
            self._entry.delete(0, "end")
            self._entry.configure(fg=self.colors["text"])
            self._placeholder_active = False

    def _on_entry_focus_out(self, _event: Any = None) -> None:
        if self._entry is not None and not self._entry.get().strip():
            self._set_placeholder()

    def _start_drag(self, event: Any) -> None:
        if self._window is None:
            return
        try:
            self._drag_origin_x = int(event.x_root) - int(self._window.winfo_x())
            self._drag_origin_y = int(event.y_root) - int(self._window.winfo_y())
        except Exception:
            pass

    def _on_drag(self, event: Any) -> None:
        if self._window is None:
            return
        try:
            new_x = int(event.x_root) - self._drag_origin_x
            new_y = int(event.y_root) - self._drag_origin_y
            self._window.geometry(f"{self.width}x{self.height}+{new_x}+{new_y}")
        except Exception:
            pass

    def _position_window(self) -> None:
        if self._window is None:
            return
        try:
            screen_w = int(self._window.winfo_screenwidth())
            screen_h = int(self._window.winfo_screenheight())
            x, y = compute_hud_position(
                screen_w, screen_h, self.width, self.height, self.position
            )
            self._window.geometry(f"{self.width}x{self.height}+{x}+{y}")
        except Exception:
            pass

    def _handle_send_event(self, _event: Any = None) -> str:
        self._handle_send_text()
        return "break"

    def _handle_send_text(self) -> None:
        if self._entry is None or self._placeholder_active:
            return
        text = self._entry.get().strip()
        if not text:
            return
        self._entry.delete(0, "end")
        self._snippet_text = truncate_snippet(text)
        self._apply_state_to_widgets()
        if self._on_send_text is not None:
            try:
                self._on_send_text(text)
            except Exception:
                pass

    def _handle_toggle_mic(self) -> None:
        if self._on_toggle_mic is not None:
            try:
                self._on_toggle_mic()
            except Exception:
                pass

    def _handle_open_main(self) -> None:
        if self._on_open_main is not None:
            try:
                self._on_open_main()
            except Exception:
                pass

    def _apply_state_to_widgets(self) -> None:
        if self._window is None:
            return
        try:
            if not self._window.winfo_exists():
                return
        except Exception:
            return

        color = self._status_color
        try:
            if self._accent_bar is not None:
                self._accent_bar.configure(bg=color)
            if self._status_dot is not None:
                self._status_dot.itemconfigure("dot", fill=color)
            if self._status_lbl is not None:
                self._status_lbl.configure(text=self._status_label, fg=color)
            if self._snippet_lbl is not None:
                self._snippet_lbl.configure(text=truncate_snippet(self._snippet_text))
            if self._mic_btn is not None:
                if self._state_key == "listening":
                    self._mic_btn.configure(
                        bg=self.colors["magenta_dim"],
                        fg=self.colors["magenta"],
                    )
                else:
                    self._mic_btn.configure(
                        bg=self.colors["bg_input"],
                        fg=self.colors["cyan"],
                    )
        except Exception:
            pass

    def show(self) -> bool:
        """Muestra el Mini-HUD flotante en pantalla."""
        if not self._ensure_window():
            self._visible = False
            return False
        self._position_window()
        try:
            self._window.deiconify()
            self._window.lift()
            try:
                self._window.attributes("-topmost", True)
            except Exception:
                pass
            self._visible = True
            self._apply_state_to_widgets()
            return True
        except Exception:
            self._visible = False
            return False

    def hide(self) -> None:
        """Oculta el Mini-HUD flotante sin destruirlo."""
        was_visible = self._visible
        self._visible = False
        if self._window is not None:
            try:
                self._window.withdraw()
            except Exception:
                pass
        if was_visible and self._on_hide is not None:
            try:
                self._on_hide()
            except Exception:
                pass

    def toggle(self) -> bool:
        """Alterna la visibilidad del Mini-HUD y devuelve el nuevo estado."""
        if self._visible:
            self.hide()
            return False
        return self.show()

    def set_state(self, state: str, text: str = "") -> None:
        """Actualiza el estado visual y el texto/transcripción del Mini-HUD."""
        key, label, color = normalize_hud_state(state)
        self._state_key = key
        self._status_label = label
        self._status_color = color
        if text:
            self._snippet_text = truncate_snippet(text)

        if self._window is not None:
            if threading.current_thread() is not threading.main_thread() and self.master is not None:
                try:
                    self.master.after(0, self._apply_state_to_widgets)
                    return
                except Exception:
                    pass
            self._apply_state_to_widgets()

    def destroy(self) -> None:
        """Destruye la ventana del Mini-HUD si fue creada."""
        self._visible = False
        win = self._window
        self._window = None
        if win is not None:
            try:
                win.destroy()
            except Exception:
                pass


__all__ = [
    "DEFAULT_HOTKEY",
    "HUD_COLORS",
    "HUD_STATE_META",
    "MENU_ID_EXIT",
    "MENU_ID_SPEAK_NOW",
    "MENU_ID_TOGGLE_HUD",
    "MENU_ID_TOGGLE_WINDOW",
    "MOD_ALT",
    "MOD_CONTROL",
    "MOD_NOREPEAT",
    "MOD_SHIFT",
    "MOD_WIN",
    "TRAY_MENU_ITEMS",
    "FloatingMiniHUD",
    "GlobalHotkeyManager",
    "SystemTrayManager",
    "compute_hud_position",
    "normalize_hud_state",
    "parse_hotkey",
    "resolve_tray_icon_path",
    "truncate_snippet",
]
