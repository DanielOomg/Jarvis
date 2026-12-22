"""Windows clipboard utilities and AI-assisted clipboard transformations."""

from __future__ import annotations

import ctypes
import re
import subprocess
import time
import unicodedata
from typing import Any, Callable

CREATE_NO_WINDOW: int = getattr(subprocess, "CREATE_NO_WINDOW", 0)

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

_OPEN_CLIPBOARD_RETRIES = 5
_OPEN_CLIPBOARD_DELAY_S = 0.02

_MODE_ALIASES: dict[str, str] = {
    "summarize": "summarize",
    "resumir": "summarize",
    "resumen": "summarize",
    "translate": "translate",
    "traducir": "translate",
    "traduccion": "translate",
    "proofread": "proofread",
    "corregir": "proofread",
    "correccion": "proofread",
    "revisar": "proofread",
    "explain": "explain",
    "explicar": "explain",
    "explicacion": "explain",
}


def _normalize(text: str) -> str:
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFKD", text)
    no_accents = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", no_accents.lower()).strip()


def _configure_win32_clipboard() -> tuple[Any, Any]:
    """Return configured (user32, kernel32) ctypes handles with 64-bit safe types."""
    user32: Any = ctypes.windll.user32  # type: ignore[attr-defined]
    kernel32: Any = ctypes.windll.kernel32  # type: ignore[attr-defined]

    user32.OpenClipboard.argtypes = [ctypes.c_void_p]
    user32.OpenClipboard.restype = ctypes.c_int
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = ctypes.c_int
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = ctypes.c_int
    user32.IsClipboardFormatAvailable.argtypes = [ctypes.c_uint]
    user32.IsClipboardFormatAvailable.restype = ctypes.c_int
    user32.GetClipboardData.argtypes = [ctypes.c_uint]
    user32.GetClipboardData.restype = ctypes.c_void_p
    user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p

    kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.restype = ctypes.c_int
    kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    kernel32.GlobalFree.restype = ctypes.c_void_p

    return user32, kernel32


def _open_clipboard_with_retry(user32: Any) -> bool:
    for attempt in range(_OPEN_CLIPBOARD_RETRIES):
        if user32.OpenClipboard(None):
            return True
        if attempt + 1 < _OPEN_CLIPBOARD_RETRIES:
            time.sleep(_OPEN_CLIPBOARD_DELAY_S)
    return False


def _get_clipboard_powershell() -> str:
    try:
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            creationflags=CREATE_NO_WINDOW,
        )
        if completed.returncode == 0:
            return completed.stdout.rstrip("\r\n")
    except Exception:
        pass
    return ""


def _set_clipboard_powershell(text: str) -> bool:
    try:
        completed = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "$input | Out-String -NoNewline | Set-Clipboard",
            ],
            input=text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            creationflags=CREATE_NO_WINDOW,
        )
        return completed.returncode == 0
    except Exception:
        return False


def get_clipboard_text() -> str:
    """Read plain Unicode text from the Windows clipboard using Win32 ctypes."""
    try:
        user32, kernel32 = _configure_win32_clipboard()
        if not _open_clipboard_with_retry(user32):
            return _get_clipboard_powershell()
        try:
            if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
                return ""
            handle = user32.GetClipboardData(CF_UNICODETEXT)
            if not handle:
                return ""
            ptr = kernel32.GlobalLock(handle)
            if not ptr:
                return ""
            try:
                return ctypes.wstring_at(ptr)
            finally:
                kernel32.GlobalUnlock(handle)
        finally:
            user32.CloseClipboard()
    except Exception:
        return _get_clipboard_powershell()


def set_clipboard_text(text: str) -> bool:
    """Write plain Unicode text to the Windows clipboard using Win32 ctypes."""
    value = "" if text is None else str(text)
    try:
        user32, kernel32 = _configure_win32_clipboard()
        data = (value + "\0").encode("utf-16-le")
        if not _open_clipboard_with_retry(user32):
            return _set_clipboard_powershell(value)
        try:
            if not user32.EmptyClipboard():
                return False
            hglobal = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
            if not hglobal:
                return False
            ptr = kernel32.GlobalLock(hglobal)
            if not ptr:
                kernel32.GlobalFree(hglobal)
                return False
            try:
                ctypes.memmove(ptr, data, len(data))
            finally:
                kernel32.GlobalUnlock(hglobal)

            if not user32.SetClipboardData(CF_UNICODETEXT, hglobal):
                kernel32.GlobalFree(hglobal)
                return False
            return True
        finally:
            user32.CloseClipboard()
    except Exception:
        return _set_clipboard_powershell(value)


class ClipboardAssistant:
    """Reads and transforms clipboard text via an AI callback."""

    def __init__(
        self,
        get_fn: Callable[[], str] | None = None,
        set_fn: Callable[[str], bool] | None = None,
    ) -> None:
        self._get_clipboard = get_fn or get_clipboard_text
        self._set_clipboard = set_fn or set_clipboard_text

    def read_clipboard(self) -> tuple[bool, str]:
        """Return (ok, text_or_error_message) from the clipboard."""
        text = self._get_clipboard()
        if not text or not text.strip():
            return False, "El portapapeles está vacío."
        return True, text

    def transform_clipboard(
        self,
        mode: str,
        ai_callback: Callable[[str], str],
        target_lang: str = "inglés",
        replace: bool = False,
    ) -> tuple[bool, str]:
        """Transform clipboard text using summarize, translate, proofread, or explain."""
        canonical = _MODE_ALIASES.get(_normalize(mode))
        if not canonical:
            return (
                False,
                f"Modo de portapapeles no soportado: '{mode}'. "
                "Usa summarize, translate, proofread o explain.",
            )

        ok, content = self.read_clipboard()
        if not ok:
            return False, content

        lang = (target_lang or "inglés").strip()
        if canonical == "summarize":
            prompt = (
                "Resume el siguiente texto de forma clara y concisa en español:\n\n"
                f"{content}"
            )
        elif canonical == "translate":
            prompt = (
                f"Traduce el siguiente texto al {lang}. "
                f"Devuelve únicamente la traducción:\n\n{content}"
            )
        elif canonical == "proofread":
            prompt = (
                "Corrige la ortografía, gramática y redacción del siguiente texto "
                "manteniendo su significado original. Devuelve únicamente el texto "
                f"corregido:\n\n{content}"
            )
        else:  # explain
            prompt = (
                "Explica de forma clara y sencilla el siguiente texto en español:\n\n"
                f"{content}"
            )

        try:
            response = (ai_callback(prompt) or "").strip()
        except Exception as exc:
            return False, f"No pude procesar el texto del portapapeles: {exc}"

        if not response:
            return False, "No obtuve respuesta al procesar el portapapeles."

        if replace:
            self._set_clipboard(response)

        return True, response
