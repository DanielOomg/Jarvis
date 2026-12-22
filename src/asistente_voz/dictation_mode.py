"""Hands-free voice dictation into the active Windows application."""

from __future__ import annotations

import ctypes
import re
import time
import unicodedata
from typing import Any, Callable

from asistente_voz.clipboard_tools import get_clipboard_text, set_clipboard_text

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002

VK_RETURN = 0x0D
VK_CONTROL = 0x11
VK_V = 0x56

_ULONG_PTR = ctypes.c_size_t

STOP_PHRASES: frozenset[str] = frozenset(
    {
        "terminar dictado",
        "termina el dictado",
        "detener dictado",
        "deten el dictado",
        "detener el dictado",
        "salir del dictado",
        "salir de dictado",
        "parar dictado",
        "parar el dictado",
        "fin del dictado",
        "cancelar dictado",
        "desactivar dictado",
    }
)

NEWLINE_PHRASES: frozenset[str] = frozenset(
    {
        "nueva linea",
        "salto de linea",
        "enter",
    }
)


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", _ULONG_PTR),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_ushort),
        ("wScan", ctypes.c_ushort),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", _ULONG_PTR),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", ctypes.c_ulong),
        ("wParamL", ctypes.c_ushort),
        ("wParamH", ctypes.c_ushort),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", _MOUSEINPUT),
        ("ki", _KEYBDINPUT),
        ("hi", _HARDWAREINPUT),
    ]


class _INPUT(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_ulong),
        ("union", _INPUT_UNION),
    ]


def _normalize(text: str) -> str:
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFKD", text)
    no_accents = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    cleaned = re.sub(r"[^\w\s]", "", no_accents.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def _make_key_input(vk_code: int, key_up: bool = False) -> _INPUT:
    inp = _INPUT()
    inp.type = INPUT_KEYBOARD
    inp.union.ki.wVk = vk_code
    inp.union.ki.wScan = 0
    inp.union.ki.dwFlags = KEYEVENTF_KEYUP if key_up else 0
    inp.union.ki.time = 0
    inp.union.ki.dwExtraInfo = 0
    return inp


def _send_inputs(inputs: list[_INPUT]) -> int:
    user32: Any = ctypes.windll.user32  # type: ignore[attr-defined]
    user32.SendInput.argtypes = [ctypes.c_uint, ctypes.POINTER(_INPUT), ctypes.c_int]
    user32.SendInput.restype = ctypes.c_uint
    array_type = _INPUT * len(inputs)
    arr = array_type(*inputs)
    return int(user32.SendInput(len(inputs), arr, ctypes.sizeof(_INPUT)))


def type_text_into_active_window(
    text: str,
    press_enter: bool = False,
    *,
    restore_delay: float = 0.05,
) -> tuple[bool, str]:
    """Paste Unicode text into the active window via clipboard + Win32 SendInput Ctrl+V."""
    if not text:
        return False, "No hay texto para escribir."

    previous_clipboard = get_clipboard_text()
    if not set_clipboard_text(text):
        return False, "No pude copiar el texto al portapapeles para escribirlo."

    try:
        events: list[_INPUT] = [
            _make_key_input(VK_CONTROL, key_up=False),
            _make_key_input(VK_V, key_up=False),
            _make_key_input(VK_V, key_up=True),
            _make_key_input(VK_CONTROL, key_up=True),
        ]
        if press_enter:
            events.append(_make_key_input(VK_RETURN, key_up=False))
            events.append(_make_key_input(VK_RETURN, key_up=True))

        sent = _send_inputs(events)
        if sent != len(events):
            return False, "No pude enviar las teclas a la ventana activa."
        return True, "Texto escrito."
    except Exception as exc:
        return False, f"No pude escribir en la ventana activa: {exc}"
    finally:
        if restore_delay > 0:
            time.sleep(restore_delay)
        set_clipboard_text(previous_clipboard)


class DictationSession:
    """Manages continuous voice dictation state and utterance routing."""

    def __init__(
        self,
        typer: Callable[[str, bool], tuple[bool, str]] | None = None,
        auto_space: bool = True,
    ) -> None:
        self._typer = typer or type_text_into_active_window
        self._auto_space = auto_space
        self._active = False

    @property
    def active(self) -> bool:
        return self._active

    def start(self) -> str:
        """Activate continuous dictation mode."""
        self._active = True
        return (
            "Modo dictado activado. Habla y escribiré por ti. "
            "Di 'terminar dictado' para salir."
        )

    def stop(self) -> str:
        """Deactivate continuous dictation mode."""
        self._active = False
        return "Modo dictado desactivado."

    def handle_utterance(self, text: str) -> tuple[bool, str]:
        """Process a spoken utterance while dictation is active."""
        if not self._active:
            return False, "El modo dictado no está activo."

        raw = (text or "").strip()
        if not raw:
            return False, ""

        norm = _normalize(raw)
        if norm in STOP_PHRASES:
            return True, self.stop()

        if norm in NEWLINE_PHRASES:
            return self._typer("\n", False)

        payload = f"{raw} " if self._auto_space else raw
        return self._typer(payload, False)
