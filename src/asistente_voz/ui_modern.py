"""Componentes gráficos modernos antialias (Pillow 4x + LANCZOS) y soporte DWM oscuro."""

from __future__ import annotations

import ctypes
import math
import os
import time
import tkinter as tk
from ctypes import wintypes
from tkinter import font as tkfont
from typing import Any, Callable

try:
    from PIL import Image, ImageDraw, ImageFilter, ImageTk

    PIL_AVAILABLE = True
    _RESAMPLE_LANCZOS = getattr(
        getattr(Image, "Resampling", Image), "LANCZOS", Image.BICUBIC
    )
except Exception:  # pragma: no cover - fallback si Pillow no está disponible
    Image = None  # type: ignore[assignment]
    ImageDraw = None  # type: ignore[assignment]
    ImageFilter = None  # type: ignore[assignment]
    ImageTk = None  # type: ignore[assignment]
    PIL_AVAILABLE = False
    _RESAMPLE_LANCZOS = None


MODERN_COLORS: dict[str, str] = {
    "bg_main": "#050811",
    "bg_header": "#090F1D",
    "bg_card": "#0D1526",
    "bg_input": "#121D33",
    "bg_hover": "#192744",
    "border": "#1B2C4A",
    "border_light": "#2A4A75",
    "cyan": "#00E5FF",
    "cyan_hover": "#38ECFF",
    "cyan_dim": "#0A293A",
    "electric": "#3B82F6",
    "magenta": "#FF2E63",
    "magenta_hover": "#FF527D",
    "magenta_dim": "#3D1224",
    "violet": "#8B5CF6",
    "violet_hover": "#A78BFA",
    "violet_dim": "#231746",
    "success": "#10B981",
    "success_bg": "#082720",
    "warning": "#F59E0B",
    "warning_bg": "#312008",
    "error": "#EF4444",
    "error_bg": "#351218",
    "text": "#F1F5F9",
    "text_sec": "#94A3B8",
    "text_muted": "#7C8EA6",
}


def enable_windows_dpi_awareness() -> None:
    """Activa DPI awareness Per-Monitor v2 en Windows para texto y lienzos nítidos."""
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _hex_to_colorref(hex_color: str) -> int:
    """Convierte '#RRGGBB' al formato COLORREF (0x00BBGGRR) de Win32."""
    cleaned = hex_color.strip().lstrip("#")
    if len(cleaned) != 6:
        return 0
    r = int(cleaned[0:2], 16)
    g = int(cleaned[2:4], 16)
    b = int(cleaned[4:6], 16)
    return (b << 16) | (g << 8) | r


def _hex_to_rgba(hex_color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    cleaned = hex_color.strip().lstrip("#")
    if len(cleaned) != 6:
        return (255, 255, 255, alpha)
    return (
        int(cleaned[0:2], 16),
        int(cleaned[2:4], 16),
        int(cleaned[4:6], 16),
        alpha,
    )


def apply_windows_dark_chrome(
    root: tk.Misc,
    caption_hex: str = "#0B101B",
    border_hex: str = "#1E293B",
    text_hex: str = "#F1F5F9",
) -> None:
    """Aplica barra de título y bordes oscuros nativos mediante DwmSetWindowAttribute."""
    try:
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        if not hwnd:
            hwnd = root.winfo_id()
        dwmapi = ctypes.windll.dwmapi

        # DWMWA_USE_IMMERSIVE_DARK_MODE = 20
        dark_val = ctypes.c_int(1)
        dwmapi.DwmSetWindowAttribute(
            hwnd, 20, ctypes.byref(dark_val), ctypes.sizeof(dark_val)
        )

        # DWMWA_BORDER_COLOR = 34, DWMWA_CAPTION_COLOR = 35, DWMWA_TEXT_COLOR = 36
        for attr, hex_val in (
            (34, border_hex),
            (35, caption_hex),
            (36, text_hex),
        ):
            cref = ctypes.c_int(_hex_to_colorref(hex_val))
            dwmapi.DwmSetWindowAttribute(
                hwnd, attr, ctypes.byref(cref), ctypes.sizeof(cref)
            )
    except Exception:
        pass


def resolve_ui_font(root: tk.Misc) -> str:
    """Devuelve 'Segoe UI Variable Text' si está instalada; si no, 'Segoe UI'."""
    try:
        families = {f.lower(): f for f in tkfont.families(root)}
        for candidate in ("segoe ui variable text", "segoe ui variable", "segoe ui"):
            if candidate in families:
                return families[candidate]
    except Exception:
        pass
    return "Segoe UI"


def draw_vector_icon(
    icon_name: str,
    size: int,
    color: str,
    scale: int = 4,
) -> "Image.Image | None":
    """Dibuja un icono vectorial antialias a escala 4x y lo reduce con LANCZOS."""
    if not PIL_AVAILABLE or Image is None or ImageDraw is None:
        return None

    s = max(12, int(size))
    w = s * scale
    img = Image.new("RGBA", (w, w), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    fg = _hex_to_rgba(color, 255)
    sw = max(2, round(scale * 1.6))

    if icon_name == "mic":
        # Cápsula del micrófono + arco inferior + base
        cx = w * 0.5
        cap_w = w * 0.28
        cap_top = w * 0.14
        cap_bot = w * 0.58
        draw.rounded_rectangle(
            [cx - cap_w / 2, cap_top, cx + cap_w / 2, cap_bot],
            radius=cap_w / 2,
            outline=fg,
            width=sw,
        )
        arc_r = w * 0.27
        arc_cy = w * 0.44
        draw.arc(
            [cx - arc_r, arc_cy - arc_r, cx + arc_r, arc_cy + arc_r],
            start=15,
            end=165,
            fill=fg,
            width=sw,
        )
        stem_top = arc_cy + arc_r - sw * 0.2
        stem_bot = w * 0.86
        draw.line([(cx, stem_top), (cx, stem_bot)], fill=fg, width=sw)
        draw.line(
            [(cx - w * 0.16, stem_bot), (cx + w * 0.16, stem_bot)],
            fill=fg,
            width=sw,
        )
    elif icon_name == "waves":
        # Ondas concéntricas de escucha continua
        cx, cy = w * 0.5, w * 0.5
        dot_r = w * 0.10
        draw.ellipse([cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r], fill=fg)
        for frac in (0.24, 0.39):
            r = w * frac
            draw.arc([cx - r, cy - r, cx + r, cy + r], start=-45, end=45, fill=fg, width=sw)
            draw.arc([cx - r, cy - r, cx + r, cy + r], start=135, end=225, fill=fg, width=sw)
    elif icon_name in ("speaker", "speaker_off"):
        # Altavoz + ondas o cruz de silencio
        poly = [
            (w * 0.16, w * 0.38),
            (w * 0.32, w * 0.38),
            (w * 0.52, w * 0.20),
            (w * 0.52, w * 0.80),
            (w * 0.32, w * 0.62),
            (w * 0.16, w * 0.62),
        ]
        draw.polygon(poly, outline=fg, width=sw)
        if icon_name == "speaker":
            cx, cy = w * 0.50, w * 0.50
            for frac in (0.20, 0.34):
                r = w * frac
                draw.arc([cx - r, cy - r, cx + r, cy + r], start=-42, end=42, fill=fg, width=sw)
        else:
            draw.line([(w * 0.66, w * 0.36), (w * 0.86, w * 0.64)], fill=fg, width=sw)
            draw.line([(w * 0.86, w * 0.36), (w * 0.66, w * 0.64)], fill=fg, width=sw)
    elif icon_name == "send":
        # Flecha moderna de envío
        pts = [
            (w * 0.16, w * 0.20),
            (w * 0.88, w * 0.50),
            (w * 0.16, w * 0.80),
            (w * 0.32, w * 0.50),
        ]
        draw.polygon(pts, fill=fg)
    elif icon_name == "trash":
        # Papelera minimalista
        draw.line([(w * 0.22, w * 0.28), (w * 0.78, w * 0.28)], fill=fg, width=sw)
        draw.line([(w * 0.38, w * 0.18), (w * 0.62, w * 0.18)], fill=fg, width=sw)
        draw.rounded_rectangle(
            [w * 0.28, w * 0.28, w * 0.72, w * 0.82],
            radius=w * 0.08,
            outline=fg,
            width=sw,
        )
        draw.line([(w * 0.42, w * 0.42), (w * 0.42, w * 0.70)], fill=fg, width=sw)
        draw.line([(w * 0.58, w * 0.42), (w * 0.58, w * 0.70)], fill=fg, width=sw)
    elif icon_name == "jarvis":
        # Emblema Jarvis v4: anillo exterior segmentado + muescas HUD + anillo interior + núcleo
        cx, cy = w * 0.5, w * 0.5
        r_out = w * 0.42
        violet = _hex_to_rgba(MODERN_COLORS["violet"], 255)
        for start, end, col in (
            (-35, 35, fg),
            (55, 125, violet),
            (145, 215, fg),
            (235, 305, violet),
        ):
            draw.arc([cx - r_out, cy - r_out, cx + r_out, cy + r_out], start=start, end=end, fill=col, width=sw)
        r_t1, r_t2 = w * 0.30, w * 0.37
        for deg in (0, 90, 180, 270):
            rad = math.radians(deg)
            draw.line(
                [(cx + math.cos(rad) * r_t1, cy + math.sin(rad) * r_t1),
                 (cx + math.cos(rad) * r_t2, cy + math.sin(rad) * r_t2)],
                fill=fg,
                width=max(2, sw - 1),
            )
        r_mid = w * 0.25
        draw.ellipse([cx - r_mid, cy - r_mid, cx + r_mid, cy + r_mid], outline=fg, width=max(2, sw - 1))
        r_core = w * 0.12
        draw.polygon(
            [(cx, cy - r_core), (cx + r_core, cy), (cx, cy + r_core), (cx - r_core, cy)],
            fill=fg,
        )
    elif icon_name == "bolt":
        pts = [
            (w * 0.56, w * 0.12),
            (w * 0.24, w * 0.54),
            (w * 0.48, w * 0.54),
            (w * 0.42, w * 0.88),
            (w * 0.76, w * 0.46),
            (w * 0.52, w * 0.46),
        ]
        draw.polygon(pts, fill=fg)
    elif icon_name == "play":
        pts = [
            (w * 0.26, w * 0.18),
            (w * 0.82, w * 0.50),
            (w * 0.26, w * 0.82),
        ]
        draw.polygon(pts, fill=fg)

    return img.resize((s, s), _RESAMPLE_LANCZOS)


class RoundedButton(tk.Canvas):
    """Botón redondeado antialias con icono vectorial, estados hover/press/focus y API compatible."""

    def __init__(
        self,
        parent: tk.Widget,
        text: str = "",
        command: Callable[[], None] | None = None,
        bg: str = MODERN_COLORS["bg_input"],
        fg: str = MODERN_COLORS["text"],
        hover_bg: str | None = None,
        activebackground: str | None = None,
        activeforeground: str | None = None,
        border_color: str = MODERN_COLORS["border"],
        highlightbackground: str | None = None,
        radius: int = 10,
        padx: int = 14,
        pady: int = 8,
        font: tuple[Any, ...] = ("Segoe UI", 9, "bold"),
        icon: str | None = None,
        icon_size: int = 14,
        width: int | None = None,
        height: int | None = None,
        canvas_bg: str | None = None,
        **_extra: Any,
    ) -> None:
        parent_bg = canvas_bg or str(parent.cget("bg"))
        self._canvas_bg = parent_bg
        self._text = text
        self._command = command
        self._bg_color = bg
        self._fg_color = fg
        self._hover_bg = hover_bg or activebackground or MODERN_COLORS["bg_hover"]
        self._hover_fg = activeforeground or fg
        self._border_color = highlightbackground or border_color
        self._radius = radius
        self._padx = padx
        self._pady = pady
        self._font_spec = font
        self._icon_name = icon
        self._icon_size = icon_size
        self._state = "normal"
        self._hovered = False
        self._pressed = False
        self._focused = False
        self._explicit_width = width
        self._explicit_height = height
        self._bg_photo: Any = None
        self._icon_photo: Any = None

        req_w, req_h = self._measure_size()
        super().__init__(
            parent,
            width=req_w,
            height=req_h,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
            takefocus=1,
        )
        self.bind("<Configure>", self._on_configure)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Return>", self._on_activate_key)
        self.bind("<space>", self._on_activate_key)
        self.bind("<FocusIn>", self._on_focus_in)
        self.bind("<FocusOut>", self._on_focus_out)
        self._render(req_w, req_h)

    def _measure_size(self) -> tuple[int, int]:
        try:
            fnt = tkfont.Font(font=self._font_spec)
            tw = fnt.measure(self._text) if self._text else 0
            th = fnt.metrics("linespace")
        except Exception:
            tw = len(self._text) * 8
            th = 18
        icon_extra = (self._icon_size + (8 if self._text else 0)) if self._icon_name else 0
        w = self._explicit_width or max(44, tw + icon_extra + self._padx * 2)
        h = self._explicit_height or max(28, max(th, self._icon_size) + self._pady * 2)
        return w, h

    def configure(self, cnf: dict[str, Any] | None = None, **kwargs: Any) -> Any:  # type: ignore[override]
        opts: dict[str, Any] = {}
        if cnf:
            opts.update(cnf)
        opts.update(kwargs)

        custom_keys = (
            "text",
            "command",
            "bg",
            "background",
            "fg",
            "foreground",
            "activebackground",
            "activeforeground",
            "hover_bg",
            "border_color",
            "highlightbackground",
            "icon",
            "state",
            "font",
        )
        redraw = False
        canvas_opts: dict[str, Any] = {}
        for k, v in opts.items():
            if k == "text":
                self._text = str(v)
                redraw = True
            elif k == "command":
                self._command = v
            elif k in ("bg", "background"):
                self._bg_color = str(v)
                redraw = True
            elif k in ("fg", "foreground"):
                self._fg_color = str(v)
                redraw = True
            elif k in ("activebackground", "hover_bg"):
                self._hover_bg = str(v)
                redraw = True
            elif k == "activeforeground":
                self._hover_fg = str(v)
                redraw = True
            elif k in ("border_color", "highlightbackground"):
                self._border_color = str(v)
                redraw = True
            elif k == "icon":
                self._icon_name = v
                redraw = True
            elif k == "state":
                self._state = str(v)
                canvas_opts["cursor"] = "arrow" if self._state == "disabled" else "hand2"
                redraw = True
            elif k == "font":
                self._font_spec = v
                redraw = True
            elif k not in custom_keys:
                canvas_opts[k] = v

        res = super().configure(**canvas_opts) if canvas_opts else None
        if redraw:
            w = self.winfo_width()
            h = self.winfo_height()
            if w <= 1 or h <= 1:
                w, h = self._measure_size()
            self._render(w, h)
        return res

    config = configure  # type: ignore[assignment]

    def cget(self, key: str) -> Any:  # type: ignore[override]
        if key == "state":
            return self._state
        if key == "text":
            return self._text
        if key in ("bg", "background"):
            return self._bg_color
        if key in ("fg", "foreground"):
            return self._fg_color
        return super().cget(key)

    def _on_configure(self, event: tk.Event) -> None:
        if event.width > 4 and event.height > 4:
            self._render(event.width, event.height)

    def _on_enter(self, _event: tk.Event) -> None:
        if self._state == "disabled":
            return
        self._hovered = True
        self._render(self.winfo_width(), self.winfo_height())

    def _on_leave(self, _event: tk.Event) -> None:
        self._hovered = False
        self._pressed = False
        self._render(self.winfo_width(), self.winfo_height())

    def _on_press(self, _event: tk.Event) -> None:
        if self._state == "disabled":
            return
        self._pressed = True
        self._render(self.winfo_width(), self.winfo_height())

    def _on_release(self, event: tk.Event) -> None:
        was_pressed = self._pressed
        self._pressed = False
        if self._state == "disabled":
            return
        inside = 0 <= event.x <= self.winfo_width() and 0 <= event.y <= self.winfo_height()
        self._hovered = inside
        self._render(self.winfo_width(), self.winfo_height())
        if was_pressed and inside and self._command is not None:
            self._command()

    def _on_activate_key(self, _event: tk.Event) -> str:
        if self._state != "disabled" and self._command is not None:
            self._command()
        return "break"

    def _on_focus_in(self, _event: tk.Event) -> None:
        self._focused = True
        self._render(self.winfo_width(), self.winfo_height())

    def _on_focus_out(self, _event: tk.Event) -> None:
        self._focused = False
        self._render(self.winfo_width(), self.winfo_height())

    def _render(self, width: int, height: int) -> None:
        if width <= 2 or height <= 2:
            return
        self.delete("all")

        if self._state == "disabled":
            fill_hex = MODERN_COLORS["bg_input"]
            fg_hex = MODERN_COLORS["text_muted"]
            border_hex = MODERN_COLORS["border"]
        elif self._pressed:
            fill_hex = self._hover_bg
            fg_hex = self._hover_fg
            border_hex = MODERN_COLORS["cyan"]
        elif self._hovered:
            fill_hex = self._hover_bg
            fg_hex = self._hover_fg
            border_hex = (
                MODERN_COLORS["cyan"]
                if self._border_color == MODERN_COLORS["border"]
                else self._border_color
            )
        else:
            fill_hex = self._bg_color
            fg_hex = self._fg_color
            border_hex = self._border_color

        if self._focused and self._state != "disabled":
            border_hex = MODERN_COLORS["cyan"]

        if PIL_AVAILABLE and Image is not None and ImageDraw is not None and ImageTk is not None:
            scale = 4
            sw, sh = width * scale, height * scale
            img = Image.new("RGBA", (sw, sh), _hex_to_rgba(self._canvas_bg, 255))
            draw = ImageDraw.Draw(img)
            pad = scale
            r = min(self._radius * scale, (sh - pad * 2) // 2)
            draw.rounded_rectangle(
                [pad, pad, sw - pad - 1, sh - pad - 1],
                radius=r,
                fill=_hex_to_rgba(fill_hex, 255),
                outline=_hex_to_rgba(border_hex, 255),
                width=scale,
            )
            resized = img.resize((width, height), _RESAMPLE_LANCZOS)
            self._bg_photo = ImageTk.PhotoImage(resized)
            self.create_image(0, 0, image=self._bg_photo, anchor="nw")
        else:
            self.create_rectangle(
                1, 1, width - 2, height - 2, fill=fill_hex, outline=border_hex
            )

        # Contenido centrado (icono vectorial + texto)
        try:
            fnt = tkfont.Font(font=self._font_spec)
            tw = fnt.measure(self._text) if self._text else 0
        except Exception:
            tw = len(self._text) * 8

        gap = 8 if (self._icon_name and self._text) else 0
        icon_w = self._icon_size if self._icon_name else 0
        total_w = icon_w + gap + tw
        start_x = (width - total_w) / 2.0
        cy = height / 2.0

        if self._icon_name and PIL_AVAILABLE and ImageTk is not None:
            icon_img = draw_vector_icon(self._icon_name, self._icon_size, fg_hex)
            if icon_img is not None:
                self._icon_photo = ImageTk.PhotoImage(icon_img)
                self.create_image(
                    round(start_x + icon_w / 2.0),
                    round(cy),
                    image=self._icon_photo,
                    anchor="center",
                )

        if self._text:
            text_x = start_x + icon_w + gap + tw / 2.0
            self.create_text(
                round(text_x),
                round(cy),
                text=self._text,
                fill=fg_hex,
                font=self._font_spec,
                anchor="center",
            )


class RoundedPill(tk.Canvas):
    """Píldora de estado totalmente redondeada antialias con punto luminoso y StringVar."""

    def __init__(
        self,
        parent: tk.Widget,
        textvariable: tk.StringVar | None = None,
        text: str = "",
        bg: str = MODERN_COLORS["bg_card"],
        fg: str = MODERN_COLORS["text_sec"],
        dot_color: str | None = None,
        border_color: str = MODERN_COLORS["border"],
        font: tuple[Any, ...] = ("Segoe UI", 8, "bold"),
        padx: int = 11,
        pady: int = 5,
        canvas_bg: str | None = None,
    ) -> None:
        self._canvas_bg = canvas_bg or str(parent.cget("bg"))
        self._textvariable = textvariable
        self._text = textvariable.get() if textvariable is not None else text
        self._bg_color = bg
        self._fg_color = fg
        self._dot_color = dot_color or fg
        self._border_color = border_color
        self._font_spec = font
        self._padx = padx
        self._pady = pady
        self._bg_photo: Any = None

        w, h = self._measure_size()
        super().__init__(
            parent,
            width=w,
            height=h,
            bg=self._canvas_bg,
            highlightthickness=0,
            bd=0,
        )
        if self._textvariable is not None:
            self._textvariable.trace_add("write", self._on_var_changed)
        self._render(w, h)

    def _measure_size(self) -> tuple[int, int]:
        try:
            fnt = tkfont.Font(font=self._font_spec)
            tw = fnt.measure(self._text) if self._text else 0
            th = fnt.metrics("linespace")
        except Exception:
            tw = len(self._text) * 7
            th = 16
        w = max(60, tw + self._padx * 2 + 12)
        h = max(24, th + self._pady * 2)
        return w, h

    def _on_var_changed(self, *_args: Any) -> None:
        if self._textvariable is not None:
            self._text = self._textvariable.get()
            w, h = self._measure_size()
            super().configure(width=w, height=h)
            self._render(w, h)

    def configure(self, cnf: dict[str, Any] | None = None, **kwargs: Any) -> Any:  # type: ignore[override]
        opts: dict[str, Any] = {}
        if cnf:
            opts.update(cnf)
        opts.update(kwargs)
        redraw = False
        canvas_opts: dict[str, Any] = {}
        for k, v in opts.items():
            if k in ("bg", "background"):
                self._bg_color = str(v)
                redraw = True
            elif k in ("fg", "foreground"):
                self._fg_color = str(v)
                self._dot_color = str(v)
                redraw = True
            elif k == "dot_color":
                self._dot_color = str(v)
                redraw = True
            elif k == "border_color":
                self._border_color = str(v)
                redraw = True
            elif k == "text":
                self._text = str(v)
                redraw = True
            else:
                canvas_opts[k] = v

        res = super().configure(**canvas_opts) if canvas_opts else None
        if redraw:
            w, h = self._measure_size()
            super().configure(width=w, height=h)
            self._render(w, h)
        return res

    config = configure  # type: ignore[assignment]

    def _render(self, width: int, height: int) -> None:
        if width <= 2 or height <= 2:
            return
        self.delete("all")
        if PIL_AVAILABLE and Image is not None and ImageDraw is not None and ImageTk is not None:
            scale = 4
            sw, sh = width * scale, height * scale
            img = Image.new("RGBA", (sw, sh), _hex_to_rgba(self._canvas_bg, 255))
            draw = ImageDraw.Draw(img)
            pad = scale
            r = (sh - pad * 2) // 2
            draw.rounded_rectangle(
                [pad, pad, sw - pad - 1, sh - pad - 1],
                radius=r,
                fill=_hex_to_rgba(self._bg_color, 255),
                outline=_hex_to_rgba(self._border_color, 255),
                width=scale,
            )
            # Punto luminoso izquierdo antialias
            dot_r = 3 * scale
            dot_cx = self._padx * scale + dot_r
            dot_cy = sh // 2
            draw.ellipse(
                [dot_cx - dot_r, dot_cy - dot_r, dot_cx + dot_r, dot_cy + dot_r],
                fill=_hex_to_rgba(self._dot_color, 255),
            )
            resized = img.resize((width, height), _RESAMPLE_LANCZOS)
            self._bg_photo = ImageTk.PhotoImage(resized)
            self.create_image(0, 0, image=self._bg_photo, anchor="nw")
        else:
            self.create_rectangle(
                1, 1, width - 2, height - 2, fill=self._bg_color, outline=self._border_color
            )

        text_x = self._padx + 12
        self.create_text(
            text_x,
            round(height / 2.0),
            text=self._text,
            fill=self._fg_color,
            font=self._font_spec,
            anchor="w",
        )


class RoundedInputBar(tk.Frame):
    """Contenedor redondeado antialias para la barra de entrada inferior con brillo de foco."""

    def __init__(
        self,
        parent: tk.Widget,
        bg: str = MODERN_COLORS["bg_card"],
        inner_bg: str = MODERN_COLORS["bg_input"],
        border_color: str = MODERN_COLORS["border"],
        focus_color: str = MODERN_COLORS["cyan"],
        radius: int = 12,
    ) -> None:
        super().__init__(parent, bg=bg)
        self._outer_bg = bg
        self._inner_bg = inner_bg
        self._border_color = border_color
        self._focus_color = focus_color
        self._radius = radius
        self._focused = False
        self._photo: Any = None

        self._canvas = tk.Canvas(
            self,
            bg=bg,
            highlightthickness=0,
            bd=0,
            height=42,
        )
        self._canvas.pack(fill="both", expand=True)

        self.inner = tk.Frame(self._canvas, bg=inner_bg)
        self._win_id = self._canvas.create_window(12, 6, window=self.inner, anchor="nw")
        self._canvas.bind("<Configure>", self._on_configure)

    def set_focused(self, focused: bool) -> None:
        if self._focused != bool(focused):
            self._focused = bool(focused)
            self._render(self._canvas.winfo_width(), self._canvas.winfo_height())

    def _on_configure(self, event: tk.Event) -> None:
        w, h = event.width, event.height
        if w > 24 and h > 16:
            self._canvas.itemconfigure(self._win_id, width=w - 24, height=h - 12)
            self._render(w, h)

    def _render(self, width: int, height: int) -> None:
        if width <= 4 or height <= 4:
            return
        self._canvas.delete("bg_img")
        b_color = self._focus_color if self._focused else self._border_color
        if PIL_AVAILABLE and Image is not None and ImageDraw is not None and ImageTk is not None:
            scale = 4
            sw, sh = width * scale, height * scale
            img = Image.new("RGBA", (sw, sh), _hex_to_rgba(self._outer_bg, 255))
            draw = ImageDraw.Draw(img)
            pad = scale
            r = min(self._radius * scale, (sh - pad * 2) // 2)
            draw.rounded_rectangle(
                [pad, pad, sw - pad - 1, sh - pad - 1],
                radius=r,
                fill=_hex_to_rgba(self._inner_bg, 255),
                outline=_hex_to_rgba(b_color, 255),
                width=scale,
            )
            resized = img.resize((width, height), _RESAMPLE_LANCZOS)
            self._photo = ImageTk.PhotoImage(resized)
            self._canvas.create_image(0, 0, image=self._photo, anchor="nw", tags="bg_img")
            self._canvas.tag_lower("bg_img")


class SmoothNeonToggle(tk.Canvas):
    """Switch deslizante antialias 4x con pista redondeada, perilla limpia y anillo de foco."""

    def __init__(
        self,
        parent: tk.Widget,
        initial: bool = True,
        on_change: Callable[[bool], None] | None = None,
        bg: str = MODERN_COLORS["bg_card"],
    ) -> None:
        super().__init__(
            parent,
            width=48,
            height=26,
            bg=bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
            takefocus=1,
        )
        self._bg_hex = bg
        self._value = bool(initial)
        self._on_change = on_change
        self._focused = False
        self._hovered = False
        self._photo: Any = None
        self.bind("<Button-1>", self._handle_click)
        self.bind("<Return>", self._handle_click)
        self.bind("<space>", self._handle_click)
        self.bind("<FocusIn>", self._on_focus_in)
        self.bind("<FocusOut>", self._on_focus_out)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self._draw()

    def _on_focus_in(self, _event: tk.Event) -> None:
        self._focused = True
        self._draw()

    def _on_focus_out(self, _event: tk.Event) -> None:
        self._focused = False
        self._draw()

    def _on_enter(self, _event: tk.Event) -> None:
        self._hovered = True
        self._draw()

    def _on_leave(self, _event: tk.Event) -> None:
        self._hovered = False
        self._draw()

    def get(self) -> bool:
        return self._value

    def set(self, value: bool, notify: bool = False) -> None:
        new_val = bool(value)
        changed = new_val != self._value
        self._value = new_val
        self._draw()
        if notify and changed and self._on_change is not None:
            self._on_change(self._value)

    def _handle_click(self, _event: tk.Event) -> str:
        self.set(not self._value, notify=True)
        return "break"

    def _draw(self) -> None:
        self.delete("all")
        if self._value:
            track_color = MODERN_COLORS["cyan_hover"] if self._hovered else MODERN_COLORS["cyan"]
            knob_color = MODERN_COLORS["bg_main"]
        else:
            track_color = MODERN_COLORS["bg_hover"] if self._hovered else MODERN_COLORS["border_light"]
            knob_color = MODERN_COLORS["text"] if self._hovered else MODERN_COLORS["text_sec"]

        if PIL_AVAILABLE and Image is not None and ImageDraw is not None and ImageTk is not None:
            w, h, scale = 48, 26, 4
            sw, sh = w * scale, h * scale
            img = Image.new("RGBA", (sw, sh), _hex_to_rgba(self._bg_hex, 255))
            draw = ImageDraw.Draw(img)
            if self._focused:
                draw.rounded_rectangle(
                    [1, 1, sw - 2, sh - 2],
                    radius=(sh - 2) // 2,
                    outline=_hex_to_rgba(MODERN_COLORS["cyan"], 255),
                    width=scale,
                )
            pad = 3 * scale
            draw.rounded_rectangle(
                [pad, pad, sw - pad - 1, sh - pad - 1],
                radius=(sh - pad * 2) // 2,
                fill=_hex_to_rgba(track_color, 255),
            )
            kr = 8 * scale
            kcx = (36 * scale) if self._value else (12 * scale)
            kcy = sh // 2
            draw.ellipse(
                [kcx - kr, kcy - kr, kcx + kr, kcy + kr],
                fill=_hex_to_rgba(knob_color, 255),
            )
            resized = img.resize((w, h), _RESAMPLE_LANCZOS)
            self._photo = ImageTk.PhotoImage(resized)
            self.create_image(0, 0, image=self._photo, anchor="nw")
        else:
            self.create_oval(2, 3, 22, 23, fill=track_color, outline=track_color)
            self.create_oval(26, 3, 46, 23, fill=track_color, outline=track_color)
            self.create_rectangle(12, 3, 36, 23, fill=track_color, outline=track_color)


class SmoothNeonOrb(tk.Canvas):
    """Orbe animado 4x antialias con glow gaussiano suave y caché de capas estáticas."""

    def __init__(
        self,
        parent: tk.Widget,
        size: int = 164,
        on_click: Callable[[], None] | None = None,
        bg: str = MODERN_COLORS["bg_card"],
    ) -> None:
        super().__init__(
            parent,
            width=size,
            height=size,
            bg=bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._size = size
        self._bg_hex = bg
        self._state = "idle"
        self._phase = 0.0
        self._after_id: str | None = None
        self._running = True
        self._glow_cache: dict[str, Any] = {}
        self._frame_photo: Any = None
        self._fib_points = self._build_fibonacci_sphere(56)
        if on_click is not None:
            self.bind("<Button-1>", lambda _e: on_click())
        self._draw_frame()
        self._schedule_next()

    @staticmethod
    def _build_fibonacci_sphere(n: int) -> list[tuple[float, float, float]]:
        pts: list[tuple[float, float, float]] = []
        golden_angle = math.pi * (3.0 - math.sqrt(5.0))
        for i in range(n):
            y = 1.0 - (i / float(max(1, n - 1))) * 2.0
            r = math.sqrt(max(0.0, 1.0 - y * y))
            theta = golden_angle * i
            pts.append((math.cos(theta) * r, y, math.sin(theta) * r))
        return pts

    def set_state(self, state: str) -> None:
        if state in ("idle", "listening", "processing", "speaking"):
            self._state = state

    def stop(self) -> None:
        self._running = False
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None

    def _schedule_next(self) -> None:
        if not self._running:
            return
        try:
            self._after_id = self.after(45, self._tick)
        except tk.TclError:
            self._running = False

    def _tick(self) -> None:
        if not self._running:
            return
        try:
            if not self.winfo_viewable():
                self._schedule_next()
                return
        except tk.TclError:
            self._running = False
            return
        speed = {
            "idle": 0.08,
            "listening": 0.24,
            "processing": 0.20,
            "speaking": 0.18,
        }.get(self._state, 0.08)
        self._phase = (self._phase + speed) % (math.tau * 4)
        self._draw_frame()
        self._schedule_next()

    def _get_glow_layer(self, state: str) -> "Image.Image | None":
        if not PIL_AVAILABLE or Image is None or ImageDraw is None or ImageFilter is None:
            return None
        if state in self._glow_cache:
            return self._glow_cache[state]

        scale = 3
        s = self._size * scale
        cx = cy = s / 2.0
        palette = {
            "listening": (MODERN_COLORS["success"], MODERN_COLORS["cyan"]),
            "processing": (MODERN_COLORS["violet"], MODERN_COLORS["cyan"]),
            "speaking": (MODERN_COLORS["cyan"], MODERN_COLORS["electric"]),
            "idle": (MODERN_COLORS["cyan"], MODERN_COLORS["electric"]),
        }[state]

        layer = Image.new("RGBA", (s, s), _hex_to_rgba(self._bg_hex, 255))
        glow = Image.new("RGBA", (s, s), (0, 0, 0, 0))
        gdraw = ImageDraw.Draw(glow)
        gr = self._size * 0.36 * scale
        gdraw.ellipse(
            [cx - gr, cy - gr, cx + gr, cy + gr],
            fill=_hex_to_rgba(palette[0], 80),
        )
        gr_in = self._size * 0.22 * scale
        gdraw.ellipse(
            [cx - gr_in, cy - gr_in, cx + gr_in, cy + gr_in],
            fill=_hex_to_rgba(palette[1], 65),
        )
        glow = glow.filter(ImageFilter.GaussianBlur(radius=15 * scale))
        layer.alpha_composite(glow)

        # Anillo de acimut exterior con muescas HUD cacheadas
        ldraw = ImageDraw.Draw(layer)
        hud_r1 = self._size * 0.44 * scale
        hud_r2 = self._size * 0.47 * scale
        tick_color = _hex_to_rgba(palette[0], 130)
        for deg in range(0, 360, 15):
            rad = math.radians(deg)
            is_major = deg % 45 == 0
            r_in = hud_r1 - (3 * scale if is_major else 0)
            x1 = cx + math.cos(rad) * r_in
            y1 = cy + math.sin(rad) * r_in
            x2 = cx + math.cos(rad) * hud_r2
            y2 = cy + math.sin(rad) * hud_r2
            ldraw.line(
                [(x1, y1), (x2, y2)],
                fill=tick_color,
                width=(2 * scale if is_major else scale),
            )

        self._glow_cache[state] = layer
        return layer

    def _draw_frame(self) -> None:
        self.delete("all")
        pulse = (math.sin(self._phase) + 1.0) / 2.0

        if not (
            PIL_AVAILABLE
            and Image is not None
            and ImageDraw is not None
            and ImageTk is not None
        ):
            cx = cy = self._size / 2.0
            r = 44 + pulse * 4
            self.create_oval(
                cx - r, cy - r, cx + r, cy + r, outline=MODERN_COLORS["cyan"], width=3
            )
            return

        scale = 3
        s = self._size * scale
        cx = cy = s / 2.0
        base_layer = self._get_glow_layer(self._state)
        img = (
            base_layer.copy()
            if base_layer is not None
            else Image.new("RGBA", (s, s), _hex_to_rgba(self._bg_hex, 255))
        )
        draw = ImageDraw.Draw(img)

        if self._state == "listening":
            primary = MODERN_COLORS["success"]
            secondary = MODERN_COLORS["cyan"]
            core_fill = "#072324"
            base_r = (35 + pulse * 4) * scale
            rot_speed = 1.6
        elif self._state == "processing":
            primary = MODERN_COLORS["violet"]
            secondary = MODERN_COLORS["cyan"]
            core_fill = "#161130"
            base_r = (34 + pulse * 3) * scale
            rot_speed = 2.4
        elif self._state == "speaking":
            primary = MODERN_COLORS["cyan_hover"]
            secondary = MODERN_COLORS["electric"]
            core_fill = "#092136"
            wave_fast = (math.sin(self._phase * 2.4) + 1.0) / 2.0
            base_r = (35 + wave_fast * 5) * scale
            rot_speed = 1.9
        else:
            primary = MODERN_COLORS["cyan"]
            secondary = MODERN_COLORS["electric"]
            core_fill = "#08172B"
            base_r = (34 + pulse * 2.5) * scale
            rot_speed = 0.85

        # 3 anillos HUD contrarrotatorios
        angle_cw = (self._phase * 58 * rot_speed) % 360
        angle_ccw = (-self._phase * 42 * rot_speed) % 360
        r_outer = self._size * 0.43 * scale
        r_mid = self._size * 0.37 * scale
        r_inner_ring = base_r + 4 * scale

        for st in (angle_cw, angle_cw + 120, angle_cw + 240):
            draw.arc(
                [cx - r_outer, cy - r_outer, cx + r_outer, cy + r_outer],
                start=st,
                end=st + 68,
                fill=_hex_to_rgba(primary, 195),
                width=2 * scale,
            )
        for st in (angle_ccw, angle_ccw + 180):
            draw.arc(
                [cx - r_mid, cy - r_mid, cx + r_mid, cy + r_mid],
                start=st,
                end=st + 105,
                fill=_hex_to_rgba(secondary, 220),
                width=int(2.2 * scale),
            )
        draw.ellipse(
            [cx - r_inner_ring, cy - r_inner_ring, cx + r_inner_ring, cy + r_inner_ring],
            outline=_hex_to_rgba(primary, 120),
            width=scale,
        )

        # Esfera núcleo oscura
        draw.ellipse(
            [cx - base_r, cy - base_r, cx + base_r, cy + base_r],
            fill=_hex_to_rgba(core_fill, 235),
            outline=_hex_to_rgba(primary, 240),
            width=2 * scale,
        )

        # Proyección de esfera Fibonacci 3D rotatoria
        yaw = self._phase * 0.85 * rot_speed
        pitch = 0.38 + 0.15 * math.sin(self._phase * 0.5)
        cos_y, sin_y = math.cos(yaw), math.sin(yaw)
        cos_p, sin_p = math.cos(pitch), math.sin(pitch)
        sphere_r = base_r * 0.84

        projected: list[tuple[float, float, float, float]] = []
        for px, py, pz in self._fib_points:
            # Rotar en Y
            x1 = px * cos_y + pz * sin_y
            z1 = -px * sin_y + pz * cos_y
            # Rotar en X (pitch)
            y2 = py * cos_p - z1 * sin_p
            z2 = py * sin_p + z1 * cos_p
            persp = 2.4 / (2.4 - z2 * 0.75)
            sx = cx + x1 * sphere_r * persp
            sy = cy + y2 * sphere_r * persp
            projected.append((z2, sx, sy, persp))

        projected.sort(key=lambda item: item[0])
        for z2, sx, sy, persp in projected:
            depth = (z2 + 1.0) * 0.5  # 0 (atrás) .. 1 (frente)
            dot_r = (0.9 + depth * 1.9) * scale * (0.85 + 0.15 * persp)
            alpha = int(45 + depth * 210)
            col = primary if depth > 0.48 else secondary
            if self._state == "speaking" and depth > 0.78:
                col = MODERN_COLORS["text"]
            draw.ellipse(
                [sx - dot_r, sy - dot_r, sx + dot_r, sy + dot_r],
                fill=_hex_to_rgba(col, alpha),
            )

        resized = img.resize((self._size, self._size), _RESAMPLE_LANCZOS)
        self._frame_photo = ImageTk.PhotoImage(resized)
        self.create_image(0, 0, image=self._frame_photo, anchor="nw")


def get_process_memory_mb() -> float | None:
    """Devuelve la memoria RSS actual del proceso en MB usando Win32 API (o None)."""
    try:
        class _PROCESS_MEMORY_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = _PROCESS_MEMORY_COUNTERS()
        counters.cb = ctypes.sizeof(counters)
        kernel32 = ctypes.windll.kernel32
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        h_proc = kernel32.GetCurrentProcess()
        ok = False
        for fn in (
            getattr(ctypes.windll.psapi, "GetProcessMemoryInfo", None),
            getattr(kernel32, "K32GetProcessMemoryInfo", None),
        ):
            if fn is None:
                continue
            try:
                fn.argtypes = [
                    wintypes.HANDLE,
                    ctypes.POINTER(_PROCESS_MEMORY_COUNTERS),
                    wintypes.DWORD,
                ]
                fn.restype = wintypes.BOOL
                ok = bool(fn(h_proc, ctypes.byref(counters), counters.cb))
                if ok:
                    break
            except Exception:
                continue
        if ok and counters.WorkingSetSize > 0:
            return counters.WorkingSetSize / (1024.0 * 1024.0)
    except Exception:
        pass
    return None


class AudioWaveBar(tk.Canvas):
    """Barra horizontal de ondas de audio animadas antialias según el estado."""

    def __init__(
        self,
        parent: tk.Widget,
        width: int = 230,
        height: int = 28,
        bg: str = MODERN_COLORS["bg_header"],
        num_bars: int = 24,
    ) -> None:
        super().__init__(
            parent,
            width=width,
            height=height,
            bg=bg,
            highlightthickness=0,
            bd=0,
        )
        self._width = width
        self._height = height
        self._bg_hex = bg
        self._num_bars = num_bars
        self._state = "idle"
        self._phase = 0.0
        self._after_id: str | None = None
        self._running = True
        self._photo: Any = None
        self.bind("<Configure>", self._on_configure)
        self._draw_frame()
        self._schedule_next()

    def _on_configure(self, event: tk.Event) -> None:
        if event.width > 40 and event.height > 10:
            self._width = event.width
            self._height = event.height

    def set_tasks_count(self, count: int) -> None:
        n = max(0, int(count))
        self._tasks_var.set(f"TAREAS   {n}")
        self._tasks_lbl.configure(
            fg=MODERN_COLORS["cyan"] if n > 0 else MODERN_COLORS["text_muted"]
        )

    def set_state(self, state: str) -> None:
        if state in ("idle", "listening", "processing", "speaking"):
            self._state = state

    def stop(self) -> None:
        self._running = False
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None

    def _schedule_next(self) -> None:
        if not self._running:
            return
        try:
            self._after_id = self.after(55, self._tick)
        except tk.TclError:
            self._running = False

    def _tick(self) -> None:
        if not self._running:
            return
        try:
            if not self.winfo_viewable():
                self._schedule_next()
                return
        except tk.TclError:
            self._running = False
            return
        speed = {
            "idle": 0.10,
            "listening": 0.28,
            "processing": 0.22,
            "speaking": 0.30,
        }.get(self._state, 0.10)
        self._phase = (self._phase + speed) % (math.tau * 8)
        self._draw_frame()
        self._schedule_next()

    def _draw_frame(self) -> None:
        w, h = self._width, self._height
        if w <= 10 or h <= 6:
            return
        self.delete("all")

        color = {
            "idle": MODERN_COLORS["cyan"],
            "listening": MODERN_COLORS["magenta"],
            "processing": MODERN_COLORS["violet"],
            "speaking": MODERN_COLORS["cyan"],
        }.get(self._state, MODERN_COLORS["cyan"])

        if not (
            PIL_AVAILABLE
            and Image is not None
            and ImageDraw is not None
            and ImageTk is not None
        ):
            step = w / max(1, self._num_bars)
            cy = h / 2.0
            for i in range(self._num_bars):
                amp = 0.25 + 0.5 * abs(math.sin(self._phase + i * 0.45))
                bh = max(2.0, (h * 0.4) * amp)
                x = (i + 0.5) * step
                self.create_line(x, cy - bh, x, cy + bh, fill=color, width=2)
            return

        scale = 3
        sw, sh = w * scale, h * scale
        img = Image.new("RGBA", (sw, sh), _hex_to_rgba(self._bg_hex, 255))
        draw = ImageDraw.Draw(img)
        cy = sh / 2.0
        pad_x = 6 * scale
        usable_w = max(10, sw - pad_x * 2)
        step = usable_w / self._num_bars
        bar_w = max(2.0 * scale, step * 0.46)
        max_half = (sh * 0.44)
        mid_idx = (self._num_bars - 1) / 2.0

        for i in range(self._num_bars):
            env = 1.0 - 0.55 * (abs(i - mid_idx) / max(1.0, mid_idx))
            if self._state == "listening":
                amp = 0.22 + 0.78 * abs(math.sin(self._phase * 1.4 + i * 0.52))
                alpha = 235
            elif self._state == "speaking":
                amp = 0.20 + 0.80 * abs(math.sin(self._phase * 1.7 + i * 0.65))
                alpha = 245
            elif self._state == "processing":
                wave = (math.sin(self._phase * 1.2 - i * 0.45) + 1.0) / 2.0
                amp = 0.18 + 0.55 * wave
                alpha = 210
            else:
                amp = 0.14 + 0.22 * ((math.sin(self._phase * 0.8 + i * 0.4) + 1.0) / 2.0)
                alpha = 140

            half_h = max(bar_w * 0.5, max_half * amp * env)
            bx = pad_x + (i + 0.5) * step
            draw.rounded_rectangle(
                [bx - bar_w / 2, cy - half_h, bx + bar_w / 2, cy + half_h],
                radius=bar_w / 2,
                fill=_hex_to_rgba(color, alpha),
            )

        resized = img.resize((w, h), _RESAMPLE_LANCZOS)
        self._photo = ImageTk.PhotoImage(resized)
        self.create_image(0, 0, image=self._photo, anchor="nw")


class HudTelemetryPanel(tk.Frame):
    """Panel HUD compacto con orbe, onda de audio y micro-telemetría en 2 columnas."""

    _STATUS_META: dict[str, tuple[str, str, str]] = {
        "idle": ("EN LÍNEA", MODERN_COLORS["success"], MODERN_COLORS["success_bg"]),
        "listening": ("ESCUCHANDO", MODERN_COLORS["magenta"], MODERN_COLORS["magenta_dim"]),
        "processing": ("PROCESANDO", MODERN_COLORS["violet"], MODERN_COLORS["violet_dim"]),
        "speaking": ("HABLANDO", MODERN_COLORS["cyan"], MODERN_COLORS["cyan_dim"]),
    }

    def __init__(
        self,
        parent: tk.Widget,
        state_label_var: tk.StringVar,
        substatus_var: tk.StringVar,
        on_orb_click: Callable[[], None] | None = None,
        font_ui: str = "Segoe UI",
        font_mono: str = "Consolas",
        orb_size: int = 128,
    ) -> None:
        super().__init__(
            parent,
            bg=MODERN_COLORS["bg_header"],
            highlightbackground=MODERN_COLORS["border"],
            highlightthickness=1,
        )
        self._start_time = time.monotonic()
        self._font_ui = font_ui
        self._font_mono = font_mono
        self._flags = {
            "voice": True,
            "ai": True,
            "mic": True,
            "wake": False,
        }

        attach_hud_brackets(self)

        inner = tk.Frame(self, bg=MODERN_COLORS["bg_header"])
        inner.pack(fill="both", expand=True, padx=10, pady=8)

        # Cabecera mini: JARVIS · v4 + píldora viva
        top = tk.Frame(inner, bg=MODERN_COLORS["bg_header"])
        top.pack(fill="x", pady=(0, 2))

        tk.Label(
            top,
            text="JARVIS · v4",
            bg=MODERN_COLORS["bg_header"],
            fg=MODERN_COLORS["text_muted"],
            font=(font_mono, 8, "bold"),
        ).pack(side="left")

        self.live_pill_var = tk.StringVar(value="EN LÍNEA")
        self.live_pill = RoundedPill(
            top,
            textvariable=self.live_pill_var,
            bg=MODERN_COLORS["success_bg"],
            fg=MODERN_COLORS["success"],
            border_color=MODERN_COLORS["border"],
            font=(font_ui, 7, "bold"),
            padx=8,
            pady=2,
            canvas_bg=MODERN_COLORS["bg_header"],
        )
        self.live_pill.pack(side="right")

        # Centro: Orbe + estado + onda de audio
        self.orb = SmoothNeonOrb(
            inner,
            size=orb_size,
            on_click=on_orb_click,
            bg=MODERN_COLORS["bg_header"],
        )
        self.orb.pack(pady=(2, 0))

        self.state_label = tk.Label(
            inner,
            textvariable=state_label_var,
            bg=MODERN_COLORS["bg_header"],
            fg=MODERN_COLORS["cyan"],
            font=(font_ui, 11, "bold"),
        )
        self.state_label.pack()

        tk.Label(
            inner,
            textvariable=substatus_var,
            bg=MODERN_COLORS["bg_header"],
            fg=MODERN_COLORS["text_sec"],
            font=(font_ui, 8),
            wraplength=248,
            justify="center",
        ).pack(pady=(1, 4))

        self.wave_bar = AudioWaveBar(
            inner,
            width=240,
            height=22,
            bg=MODERN_COLORS["bg_header"],
            num_bars=24,
        )
        self.wave_bar.pack(fill="x", pady=(0, 6))

        tk.Frame(inner, bg=MODERN_COLORS["border"], height=1).pack(fill="x", pady=(0, 6))

        # Micro-telemetría en 2 columnas compactas
        grid = tk.Frame(inner, bg=MODERN_COLORS["bg_header"])
        grid.pack(fill="x")
        grid.columnconfigure(0, weight=1)
        grid.columnconfigure(1, weight=1)

        left_col = tk.Frame(grid, bg=MODERN_COLORS["bg_header"])
        left_col.grid(row=0, column=0, sticky="nw")
        right_col = tk.Frame(grid, bg=MODERN_COLORS["bg_header"])
        right_col.grid(row=0, column=1, sticky="ne")

        self._sys_lbl = tk.Label(
            left_col,
            text="SISTEMA  OK",
            bg=MODERN_COLORS["bg_header"],
            fg=MODERN_COLORS["success"],
            font=(font_mono, 7, "bold"),
            anchor="w",
        )
        self._sys_lbl.pack(anchor="w")

        self._mem_var = tk.StringVar(value="MEMORIA  -- MB")
        tk.Label(
            left_col,
            textvariable=self._mem_var,
            bg=MODERN_COLORS["bg_header"],
            fg=MODERN_COLORS["text_sec"],
            font=(font_mono, 7),
            anchor="w",
        ).pack(anchor="w", pady=(1, 0))

        self._uptime_var = tk.StringVar(value="UPTIME   00:00")
        tk.Label(
            left_col,
            textvariable=self._uptime_var,
            bg=MODERN_COLORS["bg_header"],
            fg=MODERN_COLORS["text_sec"],
            font=(font_mono, 7),
            anchor="w",
        ).pack(anchor="w", pady=(1, 0))

        self._tasks_var = tk.StringVar(value="TAREAS   0")
        self._tasks_lbl = tk.Label(
            left_col,
            textvariable=self._tasks_var,
            bg=MODERN_COLORS["bg_header"],
            fg=MODERN_COLORS["text_sec"],
            font=(font_mono, 7, "bold"),
            anchor="w",
        )
        self._tasks_lbl.pack(anchor="w", pady=(1, 0))

        self._flag_labels: dict[str, tk.Label] = {}
        for key, label_text in (
            ("voice", "VOZ      ON"),
            ("ai", "IA       ON"),
            ("mic", "MICRO    ON"),
            ("wake", "ESCUCHA  OFF"),
        ):
            lbl = tk.Label(
                right_col,
                text=label_text,
                bg=MODERN_COLORS["bg_header"],
                fg=MODERN_COLORS["text_sec"],
                font=(font_mono, 7, "bold"),
                anchor="e",
            )
            lbl.pack(anchor="e")
            self._flag_labels[key] = lbl

        self.refresh_metrics()
        self._render_flags()

    def set_tasks_count(self, count: int) -> None:
        n = max(0, int(count))
        self._tasks_var.set(f"TAREAS   {n}")
        self._tasks_lbl.configure(
            fg=MODERN_COLORS["cyan"] if n > 0 else MODERN_COLORS["text_muted"]
        )

    def set_state(self, state: str) -> None:
        self.orb.set_state(state)
        self.wave_bar.set_state(state)
        text, fg, bg = self._STATUS_META.get(
            state, ("EN LÍNEA", MODERN_COLORS["success"], MODERN_COLORS["success_bg"])
        )
        self.live_pill_var.set(text)
        self.live_pill.configure(fg=fg, bg=bg)

    def set_flags(
        self,
        *,
        voice: bool | None = None,
        ai: bool | None = None,
        mic: bool | None = None,
        wake: bool | None = None,
    ) -> None:
        if voice is not None:
            self._flags["voice"] = bool(voice)
        if ai is not None:
            self._flags["ai"] = bool(ai)
        if mic is not None:
            self._flags["mic"] = bool(mic)
        if wake is not None:
            self._flags["wake"] = bool(wake)
        self._render_flags()

    def _render_flags(self) -> None:
        titles = {
            "voice": "VOZ    ",
            "ai": "IA     ",
            "mic": "MICRO  ",
            "wake": "ESCUCHA",
        }
        for key, prefix in titles.items():
            on = self._flags[key]
            lbl = self._flag_labels[key]
            lbl.configure(
                text=f"{prefix}  {'ON' if on else 'OFF'}",
                fg=MODERN_COLORS["cyan"] if on else MODERN_COLORS["text_muted"],
            )

    def refresh_metrics(self) -> None:
        elapsed = max(0, int(time.monotonic() - self._start_time))
        mins, secs = divmod(elapsed, 60)
        hours, mins = divmod(mins, 60)
        if hours > 0:
            self._uptime_var.set(f"UPTIME   {hours:02d}:{mins:02d}")
        else:
            self._uptime_var.set(f"UPTIME   {mins:02d}:{secs:02d}")
        mem_mb = get_process_memory_mb()
        if mem_mb is not None:
            self._mem_var.set(f"MEMORIA  {mem_mb:.0f} MB")
        else:
            self._mem_var.set("MEMORIA  OK")

    def stop(self) -> None:
        self.orb.stop()
        self.wave_bar.stop()


class VoiceCard(tk.Canvas):
    """Tarjeta visual antialias para seleccionar y probar una voz TTS."""

    def __init__(
        self,
        parent: tk.Widget,
        voice_id: str,
        display_name: str,
        subtitle: str,
        avatar_color: str = MODERN_COLORS["cyan"],
        selected: bool = False,
        on_select: Callable[[str], None] | None = None,
        on_test: Callable[[str], None] | None = None,
        font_ui: str = "Segoe UI",
        canvas_bg: str = MODERN_COLORS["bg_card"],
        height: int = 62,
    ) -> None:
        super().__init__(
            parent,
            height=height,
            bg=canvas_bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
            takefocus=1,
        )
        self.voice_id = voice_id
        self.display_name = display_name
        self.subtitle = subtitle
        self._avatar_color = avatar_color
        self._selected = bool(selected)
        self._on_select = on_select
        self._on_test = on_test
        self._font_ui = font_ui
        self._canvas_bg = canvas_bg
        self._height = height
        self._hovered = False
        self._test_hovered = False
        self._pressed = False
        self._focused = False
        self._bg_photo: Any = None
        self._play_photo: Any = None
        self._test_box: tuple[int, int, int, int] = (0, 0, 0, 0)

        self.bind("<Configure>", self._on_configure)
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<FocusIn>", self._on_focus_in)
        self.bind("<FocusOut>", self._on_focus_out)
        self.bind("<Return>", self._on_key_select)
        self.bind("<space>", self._on_key_select)
        self._render(420, height)

    def set_selected(self, selected: bool) -> None:
        val = bool(selected)
        if self._selected != val:
            self._selected = val
            w = self.winfo_width()
            self._render(w if w > 20 else 420, self._height)

    def _in_test_box(self, x: int, y: int) -> bool:
        x1, y1, x2, y2 = self._test_box
        return x1 <= x <= x2 and y1 <= y <= y2

    def _on_configure(self, event: tk.Event) -> None:
        if event.width > 40:
            self._render(event.width, self._height)

    def _on_motion(self, event: tk.Event) -> None:
        in_test = self._in_test_box(event.x, event.y)
        if not self._hovered or self._test_hovered != in_test:
            self._hovered = True
            self._test_hovered = in_test
            self._render(self.winfo_width(), self._height)

    def _on_leave(self, _event: tk.Event) -> None:
        if self._hovered or self._test_hovered or self._pressed:
            self._hovered = False
            self._test_hovered = False
            self._pressed = False
            self._render(self.winfo_width(), self._height)

    def _on_press(self, _event: tk.Event) -> None:
        self._pressed = True
        self._render(self.winfo_width(), self._height)

    def _on_release(self, event: tk.Event) -> None:
        was_pressed = self._pressed
        self._pressed = False
        self._render(self.winfo_width(), self._height)
        if not was_pressed:
            return
        if 0 <= event.x <= self.winfo_width() and 0 <= event.y <= self._height:
            if self._in_test_box(event.x, event.y):
                if self._on_test is not None:
                    self._on_test(self.voice_id)
            elif self._on_select is not None:
                self._on_select(self.voice_id)

    def _on_focus_in(self, _event: tk.Event) -> None:
        self._focused = True
        self._render(self.winfo_width(), self._height)

    def _on_focus_out(self, _event: tk.Event) -> None:
        self._focused = False
        self._render(self.winfo_width(), self._height)

    def _on_key_select(self, _event: tk.Event) -> str:
        if self._on_select is not None:
            self._on_select(self.voice_id)
        return "break"

    @staticmethod
    def _ellipsize(text: str, font_spec: tuple[Any, ...], max_px: int) -> str:
        if not text or max_px <= 20:
            return text
        try:
            fnt = tkfont.Font(font=font_spec)
            if fnt.measure(text) <= max_px:
                return text
            ellipsis = "..."
            lo, hi = 0, len(text)
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if fnt.measure(text[:mid] + ellipsis) <= max_px:
                    lo = mid
                else:
                    hi = mid - 1
            return (text[:lo] + ellipsis) if lo > 0 else ellipsis
        except Exception:
            return text[:32] + "..." if len(text) > 35 else text

    def _render(self, width: int, height: int) -> None:
        if width <= 20 or height <= 10:
            return
        self.delete("all")

        fill_hex = (
            "#112233"
            if self._selected
            else (
                MODERN_COLORS["bg_card"]
                if self._pressed
                else (MODERN_COLORS["bg_hover"] if self._hovered else MODERN_COLORS["bg_input"])
            )
        )
        border_hex = (
            MODERN_COLORS["cyan"]
            if (self._selected or self._focused)
            else (MODERN_COLORS["border_light"] if self._hovered else MODERN_COLORS["border"])
        )
        btn_w, btn_h = 84, 30
        btn_x2 = width - 12
        btn_x1 = btn_x2 - btn_w
        btn_y1 = (height - btn_h) // 2
        btn_y2 = btn_y1 + btn_h
        self._test_box = (btn_x1, btn_y1, btn_x2, btn_y2)

        btn_fill = (
            MODERN_COLORS["violet_hover"] if self._test_hovered else MODERN_COLORS["violet"]
        )

        if PIL_AVAILABLE and Image is not None and ImageDraw is not None and ImageTk is not None:
            scale = 3
            sw, sh = width * scale, height * scale
            img = Image.new("RGBA", (sw, sh), _hex_to_rgba(self._canvas_bg, 255))
            draw = ImageDraw.Draw(img)
            pad = scale
            draw.rounded_rectangle(
                [pad, pad, sw - pad - 1, sh - pad - 1],
                radius=10 * scale,
                fill=_hex_to_rgba(fill_hex, 255),
                outline=_hex_to_rgba(border_hex, 255),
                width=(2 * scale if self._selected else scale),
            )

            # Avatar circular 4x antialias con inicial
            av_r = 17 * scale
            av_cx = 28 * scale
            av_cy = sh // 2
            draw.ellipse(
                [av_cx - av_r, av_cy - av_r, av_cx + av_r, av_cy + av_r],
                fill=_hex_to_rgba(self._avatar_color, 45),
                outline=_hex_to_rgba(self._avatar_color, 210),
                width=int(1.5 * scale),
            )

            # Botón inline "Probar"
            draw.rounded_rectangle(
                [btn_x1 * scale, btn_y1 * scale, btn_x2 * scale, btn_y2 * scale],
                radius=8 * scale,
                fill=_hex_to_rgba(btn_fill, 255),
            )

            resized = img.resize((width, height), _RESAMPLE_LANCZOS)
            self._bg_photo = ImageTk.PhotoImage(resized)
            self.create_image(0, 0, image=self._bg_photo, anchor="nw")
        else:
            self.create_rectangle(
                1, 1, width - 2, height - 2, fill=fill_hex, outline=border_hex
            )

        # Inicial en el avatar
        initial = (self.display_name.strip()[:1] or "V").upper()
        self.create_text(
            28,
            height // 2,
            text=initial,
            fill=self._avatar_color,
            font=(self._font_ui, 11, "bold"),
            anchor="center",
        )

        # Nombre y subtítulo descriptivo (truncados por ancho real en píxeles, sin wrap)
        max_text_w = max(80, btn_x1 - 68)
        title_font = (self._font_ui, 9, "bold")
        sub_font = (self._font_ui, 8)
        title_text = self._ellipsize(self.display_name, title_font, max_text_w)
        sub_text = self._ellipsize(self.subtitle, sub_font, max_text_w)
        self.create_text(
            56,
            height // 2 - 9,
            text=title_text,
            fill=MODERN_COLORS["text"],
            font=title_font,
            anchor="w",
        )
        self.create_text(
            56,
            height // 2 + 10,
            text=sub_text,
            fill=MODERN_COLORS["cyan"] if self._selected else MODERN_COLORS["text_sec"],
            font=sub_font,
            anchor="w",
        )

        # Icono play + texto "Probar"
        if PIL_AVAILABLE and ImageTk is not None:
            play_img = draw_vector_icon("play", 11, MODERN_COLORS["text"])
            if play_img is not None:
                self._play_photo = ImageTk.PhotoImage(play_img)
                self.create_image(
                    btn_x1 + 18,
                    height // 2,
                    image=self._play_photo,
                    anchor="center",
                )
        self.create_text(
            btn_x1 + 52,
            height // 2,
            text="Probar",
            fill=MODERN_COLORS["text"],
            font=(self._font_ui, 8, "bold"),
            anchor="center",
        )


def attach_hud_brackets(
    frame: tk.Frame,
    bracket_color: str = MODERN_COLORS["cyan"],
    top_accent_color: str = MODERN_COLORS["border_light"],
    arm_len: int = 10,
) -> None:
    """Agrega escuadras holográficas en las 4 esquinas y acento superior a un Frame."""
    tk.Frame(frame, bg=top_accent_color, height=1).place(
        relx=0.0, rely=0.0, relwidth=1.0, anchor="nw"
    )
    # Superior izquierda
    tk.Frame(frame, bg=bracket_color, width=arm_len, height=2).place(relx=0.0, rely=0.0, anchor="nw")
    tk.Frame(frame, bg=bracket_color, width=2, height=arm_len).place(relx=0.0, rely=0.0, anchor="nw")
    # Superior derecha
    tk.Frame(frame, bg=bracket_color, width=arm_len, height=2).place(relx=1.0, rely=0.0, anchor="ne")
    tk.Frame(frame, bg=bracket_color, width=2, height=arm_len).place(relx=1.0, rely=0.0, anchor="ne")
    # Inferior izquierda
    tk.Frame(frame, bg=bracket_color, width=arm_len, height=2).place(relx=0.0, rely=1.0, anchor="sw")
    tk.Frame(frame, bg=bracket_color, width=2, height=arm_len).place(relx=0.0, rely=1.0, anchor="sw")
    # Inferior derecha
    tk.Frame(frame, bg=bracket_color, width=arm_len, height=2).place(relx=1.0, rely=1.0, anchor="se")
    tk.Frame(frame, bg=bracket_color, width=2, height=arm_len).place(relx=1.0, rely=1.0, anchor="se")


class HudFrame(tk.Frame):
    """Tarjeta HUD futurista con escuadras holográficas en esquinas y línea superior."""

    def __init__(
        self,
        parent: tk.Widget,
        bg: str = MODERN_COLORS["bg_card"],
        border_color: str = MODERN_COLORS["border"],
        bracket_color: str = MODERN_COLORS["cyan"],
        top_accent_color: str = MODERN_COLORS["border_light"],
        **kwargs: Any,
    ) -> None:
        super().__init__(
            parent,
            bg=bg,
            highlightbackground=border_color,
            highlightthickness=1,
            **kwargs,
        )
        attach_hud_brackets(
            self,
            bracket_color=bracket_color,
            top_accent_color=top_accent_color,
        )


class ChatBubbleCard(tk.Frame):
    """Burbuja de chat futurista para mensajes de Jarvis, Usuario y Sistema."""

    def __init__(
        self,
        parent: tk.Widget,
        *,
        role: str,
        author: str,
        text: str,
        timestamp: str,
        badge: tuple[str, str, str] | None = None,
        font_ui: str = "Segoe UI",
        font_mono: str = "Consolas",
        parent_bg: str = MODERN_COLORS["bg_card"],
    ) -> None:
        super().__init__(parent, bg=parent_bg)
        self._role = role
        self._avatar_photo: Any = None
        self.columnconfigure(0, weight=1)

        if role == "system":
            card_bg = "#0B1220"
            border_col = MODERN_COLORS["border"]
            bar = tk.Frame(
                self,
                bg=card_bg,
                highlightbackground=border_col,
                highlightthickness=1,
            )
            bar.grid(row=0, column=0, sticky="ew", padx=6, pady=3)
            inner = tk.Frame(bar, bg=card_bg)
            inner.pack(fill="x", padx=12, pady=7)

            hdr = tk.Frame(inner, bg=card_bg)
            hdr.pack(fill="x")
            tk.Label(
                hdr,
                text="SISTEMA",
                bg=card_bg,
                fg=MODERN_COLORS["cyan"],
                font=(font_mono, 8, "bold"),
            ).pack(side="left")
            tk.Label(
                hdr,
                text=timestamp,
                bg=card_bg,
                fg=MODERN_COLORS["text_muted"],
                font=(font_mono, 8),
            ).pack(side="right")

            self._msg_label = tk.Label(
                inner,
                text=text,
                bg=card_bg,
                fg=MODERN_COLORS["text_sec"],
                font=(font_ui, 9),
                justify="left",
                anchor="w",
                wraplength=520,
            )
            self._msg_label.pack(fill="x", pady=(3, 0))
            self.bind("<Configure>", self._on_resize, add="+")
            return

        if role == "user":
            card_bg = "#0D2538"
            border_col = "#174E6B"
            sticky_side = "e"
            hdr_fg = MODERN_COLORS["cyan"]
        else:
            card_bg = "#0E1729"
            border_col = MODERN_COLORS["border"]
            sticky_side = "w"
            hdr_fg = MODERN_COLORS["cyan"]

        card = tk.Frame(
            self,
            bg=card_bg,
            highlightbackground=border_col,
            highlightthickness=1,
        )
        card.grid(row=0, column=0, sticky=sticky_side, padx=8, pady=3)

        if role == "assistant":
            tk.Frame(card, bg=MODERN_COLORS["cyan"], width=3).pack(
                side="left", fill="y"
            )

        body = tk.Frame(card, bg=card_bg)
        body.pack(side="left", fill="both", expand=True, padx=12, pady=8)

        hdr = tk.Frame(body, bg=card_bg)
        hdr.pack(fill="x", pady=(0, 3))

        if role == "assistant" and PIL_AVAILABLE and Image is not None and ImageDraw is not None and ImageTk is not None:
            av_s = 22
            scale = 4
            av_img = Image.new("RGBA", (av_s * scale, av_s * scale), _hex_to_rgba(card_bg, 255))
            av_draw = ImageDraw.Draw(av_img)
            av_draw.ellipse(
                [scale, scale, av_s * scale - scale - 1, av_s * scale - scale - 1],
                fill=_hex_to_rgba(MODERN_COLORS["cyan_dim"], 255),
                outline=_hex_to_rgba(MODERN_COLORS["cyan"], 230),
                width=scale,
            )
            self._avatar_photo = ImageTk.PhotoImage(av_img.resize((av_s, av_s), _RESAMPLE_LANCZOS))
            av_lbl = tk.Canvas(hdr, width=av_s, height=av_s, bg=card_bg, highlightthickness=0, bd=0)
            av_lbl.create_image(0, 0, image=self._avatar_photo, anchor="nw")
            av_lbl.create_text(
                av_s // 2,
                av_s // 2,
                text=(author[:1] or "J").upper(),
                fill=MODERN_COLORS["cyan"],
                font=(font_ui, 8, "bold"),
            )
            av_lbl.pack(side="left", padx=(0, 7))

        tk.Label(
            hdr,
            text=author,
            bg=card_bg,
            fg=hdr_fg,
            font=(font_ui, 9, "bold"),
        ).pack(side="left")

        if badge is not None:
            b_text, b_fg, b_bg = badge
            tk.Label(
                hdr,
                text=b_text,
                bg=b_bg,
                fg=b_fg,
                font=(font_ui, 7, "bold"),
                padx=6,
                pady=1,
            ).pack(side="left", padx=(8, 0))

        tk.Label(
            hdr,
            text=timestamp,
            bg=card_bg,
            fg=MODERN_COLORS["text_muted"],
            font=(font_mono, 8),
        ).pack(side="right", padx=(14, 0))

        self._msg_label = tk.Label(
            body,
            text=text,
            bg=card_bg,
            fg=MODERN_COLORS["text"],
            font=(font_ui, 10),
            justify="left",
            anchor="w",
            wraplength=460,
        )
        self._msg_label.pack(fill="x")
        self.bind("<Configure>", self._on_resize, add="+")

    def set_container_width(self, width: int) -> None:
        w = max(240, width - 20)
        self.columnconfigure(0, minsize=w)
        if self._role == "system":
            self._msg_label.configure(wraplength=max(200, w - 44))
        else:
            self._msg_label.configure(wraplength=max(180, int(w * 0.72)))

    def _on_resize(self, event: tk.Event) -> None:
        if event.width > 120:
            if self._role == "system":
                self._msg_label.configure(wraplength=max(200, event.width - 56))
            else:
                self._msg_label.configure(wraplength=max(180, int(event.width * 0.72)))

    def set_text(self, text: str) -> None:
        self._msg_label.configure(text=text)
