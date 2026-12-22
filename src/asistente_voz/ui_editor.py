"""Modo Editor de interfaz en tiempo real para Jarvis: presets, colores, diseño y bloques."""

from __future__ import annotations

import copy
import tkinter as tk
from tkinter import colorchooser, font as tkfont, ttk
from typing import Any, Callable

from asistente_voz.config import (
    DEFAULT_CHAT_BLOCKS_ORDER,
    DEFAULT_FREE_LAYOUT,
    DEFAULT_UI_COLORS,
    VALID_ORB_STYLES,
)
from asistente_voz.ui_modern import (
    BASE_MODERN_COLORS,
    MODERN_COLORS,
    ChatBubbleCard,
    RoundedButton,
    SmoothNeonToggle,
)

try:
    from asistente_voz.ui_modern import ORB_STYLES as _IMPORTED_ORB_STYLES
except ImportError:
    _IMPORTED_ORB_STYLES = {
        "holo_sphere": "Esfera Holográfica 3D",
        "arc_reactor": "Reactor Arc",
        "quantum_rings": "Anillos Cuánticos",
        "sonic_pulse": "Pulso Sónico",
        "plasma_vortex": "Vórtice de Plasma",
        "hex_matrix": "Núcleo Hexagonal",
    }

ORB_STYLE_LABELS: dict[str, str] = dict(_IMPORTED_ORB_STYLES)

UI_THEME_PRESETS: dict[str, dict[str, Any]] = {
    "cyber_cyan": {
        "label": "Cyber Cyan",
        "colors": {
            "bg_main": "#050811",
            "bg_header": "#090F1D",
            "bg_card": "#0D1526",
            "bg_input": "#121D33",
            "cyan": "#00E5FF",
            "violet": "#8B5CF6",
            "text": "#F1F5F9",
        },
    },
    "iron_hud": {
        "label": "Iron HUD",
        "colors": {
            "bg_main": "#0C0906",
            "bg_header": "#14100A",
            "bg_card": "#1A140D",
            "bg_input": "#251C12",
            "cyan": "#F59E0B",
            "violet": "#EF4444",
            "text": "#FEF3C7",
        },
    },
    "emerald_matrix": {
        "label": "Esmeralda",
        "colors": {
            "bg_main": "#040D0A",
            "bg_header": "#071611",
            "bg_card": "#0B1F18",
            "bg_input": "#102B22",
            "cyan": "#10B981",
            "violet": "#06B6D4",
            "text": "#ECFDF5",
        },
    },
    "neon_violet": {
        "label": "Violeta Neón",
        "colors": {
            "bg_main": "#090612",
            "bg_header": "#110B21",
            "bg_card": "#160F2A",
            "bg_input": "#21163D",
            "cyan": "#C084FC",
            "violet": "#F472B6",
            "text": "#F5F3FF",
        },
    },
    "crimson_ops": {
        "label": "Carmesí",
        "colors": {
            "bg_main": "#0E0507",
            "bg_header": "#17090D",
            "bg_card": "#1F0D12",
            "bg_input": "#2C131A",
            "cyan": "#FF3B6B",
            "violet": "#F97316",
            "text": "#FFF1F2",
        },
    },
    "arctic_light": {
        "label": "Claro Ártico",
        "colors": {
            "bg_main": "#EEF2F7",
            "bg_header": "#FFFFFF",
            "bg_card": "#FFFFFF",
            "bg_input": "#E8EEF5",
            "cyan": "#0284C7",
            "violet": "#7C3AED",
            "text": "#0F172A",
        },
    },
}

EDITABLE_COLOR_META: list[tuple[str, str]] = [
    ("bg_main", "Fondo principal"),
    ("bg_header", "Barra superior y HUD"),
    ("bg_card", "Tarjetas y paneles"),
    ("bg_input", "Campos y botones"),
    ("cyan", "Color acento / neón"),
    ("violet", "Acento secundario"),
    ("text", "Texto principal"),
]

CHAT_BLOCK_LABELS: dict[str, str] = {
    "summary": "Resumen del día",
    "history": "Historial de chat",
    "quick_strip": "Botones rápidos",
    "input": "Barra de entrada",
}

PANEL_LABELS: dict[str, str] = {
    "sidebar": "Panel lateral / Orbe",
    **CHAT_BLOCK_LABELS,
}

# ----------------------------------------------------------------------
# Geometría y controlador de arrastrar / redimensionar paneles en vivo
# ----------------------------------------------------------------------
def clamp_panel_rect(
    rect: dict[str, float],
    *,
    min_w: float = 0.12,
    min_h: float = 0.06,
) -> dict[str, float]:
    w = max(min_w, min(1.0, float(rect.get("w", 0.3))))
    h = max(min_h, min(1.0, float(rect.get("h", 0.2))))
    x = max(0.0, min(1.0 - w, float(rect.get("x", 0.0))))
    y = max(0.0, min(1.0 - h, float(rect.get("y", 0.0))))
    return {
        "x": round(x, 4),
        "y": round(y, 4),
        "w": round(w, 4),
        "h": round(h, 4),
    }


def snap_value(val: float, step: float = 0.02) -> float:
    if step <= 0:
        return val
    return round(val / step) * step


def compute_drag_rect(
    start_rect: dict[str, float],
    dx_rel: float,
    dy_rel: float,
    *,
    mode: str,
    snap: bool = True,
    step: float = 0.02,
    min_w: float = 0.12,
    min_h: float = 0.06,
) -> dict[str, float]:
    """Calcula el nuevo rectángulo normalizado al mover o estirar cualquier borde/esquina."""
    left = float(start_rect["x"])
    top = float(start_rect["y"])
    w = float(start_rect["w"])
    h = float(start_rect["h"])
    right = left + w
    bottom = top + h

    if mode == "move":
        nx = left + dx_rel
        ny = top + dy_rel
        if snap:
            nx = snap_value(nx, step)
            ny = snap_value(ny, step)
        return clamp_panel_rect({"x": nx, "y": ny, "w": w, "h": h}, min_w=min_w, min_h=min_h)

    if "w" in mode:
        nleft = left + dx_rel
        if snap:
            nleft = snap_value(nleft, step)
        left = max(0.0, min(right - min_w, nleft))
    if "e" in mode:
        nright = right + dx_rel
        if snap:
            nright = snap_value(nright, step)
        right = max(left + min_w, min(1.0, nright))
    if "n" in mode:
        ntop = top + dy_rel
        if snap:
            ntop = snap_value(ntop, step)
        top = max(0.0, min(bottom - min_h, ntop))
    if "s" in mode:
        nbottom = bottom + dy_rel
        if snap:
            nbottom = snap_value(nbottom, step)
        bottom = max(top + min_h, min(1.0, nbottom))

    return clamp_panel_rect(
        {"x": left, "y": top, "w": right - left, "h": bottom - top},
        min_w=min_w,
        min_h=min_h,
    )


class FreeformPanelController:
    """Agrega arrastre por barra superior y 8 asas de redimensionado a un panel."""

    _HANDLE_SPECS: tuple[tuple[str, str, dict[str, Any]], ...] = (
        ("n", "size_ns", {"relx": 0.5, "rely": 0.0, "anchor": "n", "width": 44, "height": 5}),
        ("s", "size_ns", {"relx": 0.5, "rely": 1.0, "anchor": "s", "width": 44, "height": 5}),
        ("e", "size_we", {"relx": 1.0, "rely": 0.5, "anchor": "e", "width": 5, "height": 44}),
        ("w", "size_we", {"relx": 0.0, "rely": 0.5, "anchor": "w", "width": 5, "height": 44}),
        ("nw", "size_nw_se", {"relx": 0.0, "rely": 0.0, "anchor": "nw", "width": 10, "height": 10}),
        ("ne", "size_ne_sw", {"relx": 1.0, "rely": 0.0, "anchor": "ne", "width": 10, "height": 10}),
        ("sw", "size_ne_sw", {"relx": 0.0, "rely": 1.0, "anchor": "sw", "width": 10, "height": 10}),
        ("se", "size_nw_se", {"relx": 1.0, "rely": 1.0, "anchor": "se", "width": 10, "height": 10}),
    )

    def __init__(
        self,
        panel_key: str,
        widget: tk.Widget,
        canvas_area: tk.Widget,
        drag_bar: tk.Widget,
        *,
        get_rect: Callable[[str], dict[str, float]],
        get_snap: Callable[[], bool],
        on_interaction_start: Callable[[str], None],
        on_rect_live: Callable[[str, dict[str, float]], None],
        on_rect_commit: Callable[[str, dict[str, float]], None],
    ) -> None:
        self.panel_key = panel_key
        self.widget = widget
        self.canvas_area = canvas_area
        self.drag_bar = drag_bar
        self._get_rect = get_rect
        self._get_snap = get_snap
        self._on_interaction_start = on_interaction_start
        self._on_rect_live = on_rect_live
        self._on_rect_commit = on_rect_commit

        self._active = False
        self._selected = False
        self._drag_state: dict[str, Any] | None = None
        self._handles: list[tuple[str, tk.Frame, dict[str, Any]]] = []

        self._bind_drag_target(drag_bar, "move")
        for child in drag_bar.winfo_children():
            if isinstance(child, tk.Label):
                self._bind_drag_target(child, "move")

        for mode, cursor_name, place_cfg in self._HANDLE_SPECS:
            handle = tk.Frame(
                widget,
                bg=MODERN_COLORS["cyan"],
                cursor=cursor_name,
                bd=0,
            )
            handle._jarvis_skip_theme = True  # type: ignore[attr-defined]
            self._bind_drag_target(handle, mode)
            self._handles.append((mode, handle, place_cfg))

    def _bind_drag_target(self, target: tk.Widget, mode: str) -> None:
        target.bind("<ButtonPress-1>", lambda e, m=mode: self._on_press(e, m), add="+")
        target.bind("<B1-Motion>", self._on_motion, add="+")
        target.bind("<ButtonRelease-1>", self._on_release, add="+")

    def set_active(self, active: bool, *, selected: bool = False) -> None:
        self._active = bool(active)
        self._selected = bool(selected)
        handle_bg = MODERN_COLORS["cyan"] if self._selected else MODERN_COLORS["border_light"]
        for _mode, handle, place_cfg in self._handles:
            if self._active:
                handle.configure(bg=handle_bg)
                handle.place(**place_cfg)
                handle.lift()
            else:
                handle.place_forget()

    def _on_press(self, event: tk.Event, mode: str) -> str | None:
        if not self._active and mode != "move":
            return None
        self._on_interaction_start(self.panel_key)
        try:
            self.widget.lift()
        except tk.TclError:
            pass
        cw = max(1, self.canvas_area.winfo_width())
        ch = max(1, self.canvas_area.winfo_height())
        start_rect = dict(self._get_rect(self.panel_key))
        self._drag_state = {
            "mode": mode,
            "start_x": event.x_root,
            "start_y": event.y_root,
            "canvas_w": cw,
            "canvas_h": ch,
            "start_rect": start_rect,
            "last_rect": start_rect,
        }
        return "break"

    def _on_motion(self, event: tk.Event) -> str | None:
        st = self._drag_state
        if st is None:
            return None
        dx_rel = (event.x_root - st["start_x"]) / float(st["canvas_w"])
        dy_rel = (event.y_root - st["start_y"]) / float(st["canvas_h"])
        new_rect = compute_drag_rect(
            st["start_rect"],
            dx_rel,
            dy_rel,
            mode=st["mode"],
            snap=bool(self._get_snap()),
        )
        st["last_rect"] = new_rect
        try:
            self.widget.pack_forget()
            self.widget.place(
                in_=self.canvas_area,
                relx=new_rect["x"],
                rely=new_rect["y"],
                relwidth=new_rect["w"],
                relheight=new_rect["h"],
            )
            self.widget.lift()
            for _mode, handle, _place_cfg in self._handles:
                handle.lift()
        except tk.TclError:
            pass
        self._on_rect_live(self.panel_key, new_rect)
        return "break"

    def _on_release(self, _event: tk.Event) -> str | None:
        st = self._drag_state
        if st is None:
            return None
        self._drag_state = None
        self._on_rect_commit(self.panel_key, dict(st["last_rect"]))
        return "break"

VISIBILITY_TOGGLES: list[tuple[str, str]] = [
    ("show_header_pills", "Píldoras de estado (cabecera)"),
    ("show_hud_panel", "Panel HUD y Orbe"),
    ("show_hud_metrics", "Métricas de telemetría HUD"),
    ("show_summary_card", 'Tarjeta "Resumen del día"'),
    ("show_quick_strip", "Barra de botones rápidos"),
    ("show_wake_hint", "Texto de palabra clave"),
]


# ----------------------------------------------------------------------
# Utilidades de color y derivación automática de paleta
# ----------------------------------------------------------------------
def _parse_hex(value: str, fallback: str = "#000000") -> tuple[int, int, int]:
    cleaned = (value or "").strip().lstrip("#")
    if len(cleaned) != 6:
        cleaned = fallback.lstrip("#")
    try:
        return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))
    except ValueError:
        return (0, 0, 0)


def _to_hex(rgb: tuple[int, int, int]) -> str:
    r, g, b = (max(0, min(255, int(round(c)))) for c in rgb)
    return f"#{r:02X}{g:02X}{b:02X}"


def _blend_hex(hex_a: str, hex_b: str, t: float) -> str:
    t = max(0.0, min(1.0, float(t)))
    ar, ag, ab = _parse_hex(hex_a)
    br, bg, bb = _parse_hex(hex_b)
    return _to_hex((ar + (br - ar) * t, ag + (bg - ag) * t, ab + (bb - ab) * t))


def _luminance(hex_color: str) -> float:
    r, g, b = _parse_hex(hex_color)
    return (0.299 * r + 0.587 * g + 0.114 * b) / 255.0


def _is_light_hex(hex_color: str) -> bool:
    return _luminance(hex_color) >= 0.55


def derive_palette(ui_cfg: dict[str, Any] | None = None) -> dict[str, str]:
    """Deriva una paleta completa y legible a partir del preset y los colores elegidos."""
    palette = dict(BASE_MODERN_COLORS)
    cfg = ui_cfg if isinstance(ui_cfg, dict) else {}

    preset_key = str(cfg.get("theme_preset") or "").strip().lower()
    preset = UI_THEME_PRESETS.get(preset_key)
    if preset:
        palette.update(preset.get("colors", {}))

    custom_colors = cfg.get("colors")
    if isinstance(custom_colors, dict):
        for key in DEFAULT_UI_COLORS:
            raw = custom_colors.get(key)
            if isinstance(raw, str) and len(raw.strip().lstrip("#")) == 6:
                palette[key] = raw.strip().upper()

    light_mode = _is_light_hex(palette["bg_card"])
    bg_card = palette["bg_card"]
    bg_input = palette["bg_input"]
    cyan = palette["cyan"]
    violet = palette["violet"]
    text = palette["text"]

    if light_mode:
        palette["bg_hover"] = _blend_hex(bg_input, "#0F172A", 0.08)
        palette["border"] = _blend_hex(bg_card, "#64748B", 0.30)
        palette["border_light"] = _blend_hex(bg_card, "#475569", 0.45)
        palette["cyan_hover"] = _blend_hex(cyan, "#000000", 0.14)
        palette["cyan_dim"] = _blend_hex(bg_card, cyan, 0.14)
        palette["violet_hover"] = _blend_hex(violet, "#000000", 0.14)
        palette["violet_dim"] = _blend_hex(bg_card, violet, 0.14)
        palette["text_sec"] = _blend_hex(text, bg_card, 0.34)
        palette["text_muted"] = _blend_hex(text, bg_card, 0.50)
        palette["success_bg"] = _blend_hex(bg_card, palette["success"], 0.15)
        palette["warning_bg"] = _blend_hex(bg_card, palette["warning"], 0.15)
        palette["error_bg"] = _blend_hex(bg_card, palette["error"], 0.14)
        palette["magenta_dim"] = _blend_hex(bg_card, palette["magenta"], 0.14)
    else:
        palette["bg_hover"] = _blend_hex(bg_input, "#FFFFFF", 0.08)
        palette["border"] = _blend_hex(bg_card, "#FFFFFF", 0.11)
        palette["border_light"] = _blend_hex(bg_card, cyan, 0.24)
        palette["cyan_hover"] = _blend_hex(cyan, "#FFFFFF", 0.22)
        palette["cyan_dim"] = _blend_hex(bg_card, cyan, 0.17)
        palette["violet_hover"] = _blend_hex(violet, "#FFFFFF", 0.20)
        palette["violet_dim"] = _blend_hex(bg_card, violet, 0.18)
        palette["text_sec"] = _blend_hex(text, bg_card, 0.36)
        palette["text_muted"] = _blend_hex(text, bg_card, 0.50)
        palette["success_bg"] = _blend_hex(bg_card, palette["success"], 0.17)
        palette["warning_bg"] = _blend_hex(bg_card, palette["warning"], 0.17)
        palette["error_bg"] = _blend_hex(bg_card, palette["error"], 0.17)
        palette["magenta_dim"] = _blend_hex(bg_card, palette["magenta"], 0.18)

    return palette


# ----------------------------------------------------------------------
# Captura de roles y aplicación en vivo sobre el árbol de widgets
# ----------------------------------------------------------------------
_TK_COLOR_OPTIONS = (
    "bg",
    "fg",
    "highlightbackground",
    "insertbackground",
    "activebackground",
    "activeforeground",
    "selectbackground",
    "selectforeground",
)


def _build_hex_to_role(base_palette: dict[str, str]) -> dict[str, str]:
    # Prioridad para los 7 roles principales si comparten hex con algún derivado
    priority = [
        "bg_main",
        "bg_header",
        "bg_card",
        "bg_input",
        "cyan",
        "violet",
        "text",
        "bg_hover",
        "border",
        "border_light",
        "text_sec",
        "text_muted",
    ]
    mapping: dict[str, str] = {}
    for role in priority:
        val = base_palette.get(role)
        if isinstance(val, str):
            mapping.setdefault(val.strip().upper(), role)
    for role, val in base_palette.items():
        if isinstance(val, str):
            mapping.setdefault(val.strip().upper(), role)
    return mapping


def _capture_widget_font(widget: tk.Misc) -> None:
    if hasattr(widget, "_jarvis_base_font"):
        return
    try:
        raw_font = widget.cget("font")
        if not raw_font:
            return
        actual = tkfont.Font(root=widget, font=raw_font).actual()
        family = str(actual.get("family") or "Segoe UI")
        size = int(actual.get("size") or 9)
        if size < 0:
            size = abs(size)
        weight = str(actual.get("weight") or "normal")
        slant = str(actual.get("slant") or "roman")
        widget._jarvis_base_font = (family, size, weight, slant)  # type: ignore[attr-defined]
    except Exception:
        pass


def capture_theme_roles(root: tk.Misc, base_palette: dict[str, str] | None = None) -> None:
    """Memoriza el rol semántico de color y la fuente base de cada widget del árbol."""
    hex_to_role = _build_hex_to_role(base_palette or BASE_MODERN_COLORS)
    stack: list[tk.Misc] = [root]
    while stack:
        w = stack.pop()
        if getattr(w, "_jarvis_skip_theme", False):
            continue
        custom_capture = getattr(w, "capture_theme_roles", None)
        if callable(custom_capture):
            try:
                custom_capture(hex_to_role)
            except Exception:
                pass
        else:
            if not hasattr(w, "_jarvis_theme_roles"):
                roles: dict[str, str] = {}
                for opt in _TK_COLOR_OPTIONS:
                    try:
                        val = str(w.cget(opt)).strip().upper()
                    except tk.TclError:
                        continue
                    role = hex_to_role.get(val)
                    if role:
                        roles[opt] = role
                w._jarvis_theme_roles = roles  # type: ignore[attr-defined]
            if isinstance(w, (tk.Label, tk.Button, tk.Entry, tk.Text, tk.Listbox)):
                _capture_widget_font(w)
        try:
            stack.extend(w.winfo_children())
        except tk.TclError:
            pass


def apply_palette_to_tree(
    root: tk.Misc,
    palette: dict[str, str],
    *,
    radius: int | None = None,
    font_scale: int = 0,
    skip_widgets: set[tk.Misc] | None = None,
) -> None:
    """Aplica la paleta derivada, redondeo y escala de fuente en tiempo real."""
    skip = skip_widgets or set()
    stack: list[tk.Misc] = [root]
    while stack:
        w = stack.pop()
        if w in skip or getattr(w, "_jarvis_skip_theme", False):
            continue

        if isinstance(w, ChatBubbleCard):
            try:
                w.apply_theme(palette, font_scale=font_scale)
            except Exception:
                pass
            continue

        custom_apply = getattr(w, "apply_theme", None)
        if callable(custom_apply):
            try:
                if isinstance(w, RoundedButton):
                    custom_apply(palette, radius=radius, font_scale=font_scale)
                elif hasattr(w, "_inner_bg"):  # RoundedInputBar
                    custom_apply(palette, radius=radius)
                elif hasattr(w, "_dot_color"):  # RoundedPill
                    custom_apply(palette, font_scale=font_scale)
                else:
                    custom_apply(palette)
            except Exception:
                pass
        else:
            roles: dict[str, str] | None = getattr(w, "_jarvis_theme_roles", None)
            if roles:
                updates: dict[str, str] = {}
                for opt, role in roles.items():
                    if role in palette:
                        updates[opt] = palette[role]
                if updates:
                    try:
                        w.configure(**updates)
                    except tk.TclError:
                        for opt, color in updates.items():
                            try:
                                w.configure(**{opt: color})
                            except tk.TclError:
                                pass

            base_font = getattr(w, "_jarvis_base_font", None)
            if isinstance(base_font, tuple) and len(base_font) == 4:
                family, base_size, weight, slant = base_font
                new_size = max(6, int(base_size) + int(font_scale))
                spec: tuple[Any, ...]
                if weight == "bold" and slant == "italic":
                    spec = (family, new_size, "bold", "italic")
                elif weight == "bold":
                    spec = (family, new_size, "bold")
                elif slant == "italic":
                    spec = (family, new_size, "italic")
                else:
                    spec = (family, new_size)
                try:
                    w.configure(font=spec)
                except tk.TclError:
                    pass

        try:
            stack.extend(w.winfo_children())
        except tk.TclError:
            pass


# ----------------------------------------------------------------------
# Panel lateral de edición en vivo (Modo Editor)
# ----------------------------------------------------------------------
class UIEditorPanel(tk.Frame):
    """Panel lateral acoplable para editar tema, diseño, bloques y botones rápidos en vivo."""

    def __init__(
        self,
        parent: tk.Widget,
        ui_cfg: dict[str, Any],
        assistant_name: str,
        *,
        on_change: Callable[[dict[str, Any], str | None], None],
        on_save: Callable[[], None],
        on_reset: Callable[[], None],
        on_discard: Callable[[], None],
        font_ui: str = "Segoe UI",
        font_mono: str = "Consolas",
        width: int = 336,
    ) -> None:
        super().__init__(
            parent,
            bg=MODERN_COLORS["bg_card"],
            width=width,
            highlightbackground=MODERN_COLORS["cyan"],
            highlightthickness=1,
        )
        self.pack_propagate(False)
        self._font_ui = font_ui
        self._font_mono = font_mono
        self._ui_cfg = copy.deepcopy(ui_cfg)
        self._assistant_name = assistant_name
        self._on_change = on_change
        self._on_save = on_save
        self._on_reset = on_reset
        self._on_discard = on_discard
        self._suppress_events = False
        self._active_tab = "tema"
        self._editing_action_idx: int | None = None

        self._tab_buttons: dict[str, tk.Button] = {}
        self._tab_indicators: dict[str, tk.Frame] = {}
        self._tab_frames: dict[str, tk.Frame] = {}
        self._preset_buttons: dict[str, tk.Button] = {}
        self._color_swatches: dict[str, tuple[tk.Frame, tk.Label]] = {}
        self._side_buttons: dict[str, tk.Button] = {}
        self._orb_style_buttons: dict[str, tk.Button] = {}
        self._layout_mode_buttons: dict[str, tk.Button] = {}
        self._visibility_toggles: dict[str, SmoothNeonToggle] = {}
        self._selected_panel_key = "history"

        self.status_var = tk.StringVar(value="Cambios en tiempo real")
        self.font_scale_var = tk.IntVar(value=int(self._ui_cfg.get("font_scale", 0)))
        self.font_scale_lbl_var = tk.StringVar(value="")
        self.corner_radius_var = tk.IntVar(value=int(self._ui_cfg.get("corner_radius", 10)))
        self.corner_radius_lbl_var = tk.StringVar(value="")
        self.sidebar_width_var = tk.IntVar(value=int(self._ui_cfg.get("sidebar_width", 304)))
        self.sidebar_width_lbl_var = tk.StringVar(value="")
        self.orb_size_var = tk.IntVar(value=int(self._ui_cfg.get("orb_size", 142)))
        self.orb_size_lbl_var = tk.StringVar(value="")
        self.selected_panel_lbl_var = tk.StringVar(value=PANEL_LABELS["history"])
        self.rect_x_var = tk.StringVar(value="28")
        self.rect_y_var = tk.StringVar(value="14")
        self.rect_w_var = tk.StringVar(value="72")
        self.rect_h_var = tk.StringVar(value="66")
        self.name_var = tk.StringVar(value=assistant_name)
        self.subtitle_var = tk.StringVar(value=str(self._ui_cfg.get("header_subtitle", "")))
        self.action_label_var = tk.StringVar(value="")
        self.action_cmd_var = tk.StringVar(value="")
        self.action_btn_text_var = tk.StringVar(value="Agregar botón")

        self._build_layout()
        self.refresh_from_state(self._ui_cfg, self._assistant_name)
        self._switch_tab("tema")

    # ------------------------------------------------------------------
    # Construcción de secciones
    # ------------------------------------------------------------------
    def _build_layout(self) -> None:
        # Encabezado fijo con acento HUD superior
        tk.Frame(self, bg=MODERN_COLORS["cyan"], height=2).pack(fill="x", side="top")

        hdr = tk.Frame(self, bg=MODERN_COLORS["bg_header"])
        hdr.pack(fill="x", side="top")

        hdr_inner = tk.Frame(hdr, bg=MODERN_COLORS["bg_header"])
        hdr_inner.pack(fill="x", padx=14, pady=10)

        tk.Label(
            hdr_inner,
            text="MODO EDITOR",
            bg=MODERN_COLORS["bg_header"],
            fg=MODERN_COLORS["cyan"],
            font=(self._font_ui, 10, "bold"),
        ).pack(anchor="w")

        tk.Label(
            hdr_inner,
            textvariable=self.status_var,
            bg=MODERN_COLORS["bg_header"],
            fg=MODERN_COLORS["text_sec"],
            font=(self._font_ui, 8),
        ).pack(anchor="w", pady=(1, 0))

        # Navegación de 4 sub-pestañas con indicador activo HUD
        nav = tk.Frame(self, bg=MODERN_COLORS["bg_header"])
        nav.pack(fill="x", side="top")
        for key, label in (
            ("tema", "Tema"),
            ("diseno", "Diseño"),
            ("bloques", "Bloques"),
            ("botones", "Botones"),
        ):
            tab_wrap = tk.Frame(nav, bg=MODERN_COLORS["bg_header"])
            tab_wrap.pack(side="left", fill="x", expand=True)

            btn = tk.Button(
                tab_wrap,
                text=label,
                command=lambda k=key: self._switch_tab(k),
                bg=MODERN_COLORS["bg_header"],
                fg=MODERN_COLORS["text_sec"],
                activebackground=MODERN_COLORS["bg_hover"],
                activeforeground=MODERN_COLORS["cyan"],
                relief="flat",
                bd=0,
                pady=7,
                font=(self._font_ui, 8, "bold"),
                cursor="hand2",
            )
            btn.pack(side="top", fill="x")

            indicator = tk.Frame(tab_wrap, bg=MODERN_COLORS["bg_header"], height=2)
            indicator.pack(side="bottom", fill="x")

            btn.bind(
                "<Enter>",
                lambda _e, k=key, b=btn, ind=indicator: (
                    b.configure(bg=MODERN_COLORS["bg_hover"], fg=MODERN_COLORS["text"]),
                    ind.configure(bg=MODERN_COLORS["border_light"]),
                )
                if self._active_tab != k
                else None,
            )
            btn.bind(
                "<Leave>",
                lambda _e, k=key, b=btn, ind=indicator: (
                    b.configure(bg=MODERN_COLORS["bg_header"], fg=MODERN_COLORS["text_sec"]),
                    ind.configure(bg=MODERN_COLORS["bg_header"]),
                )
                if self._active_tab != k
                else None,
            )

            self._tab_buttons[key] = btn
            self._tab_indicators[key] = indicator

        tk.Frame(self, bg=MODERN_COLORS["border_light"], height=1).pack(fill="x", side="top")

        # Pie de página fijo (empaquetado antes que el scroll)
        footer = tk.Frame(self, bg=MODERN_COLORS["bg_header"])
        footer.pack(fill="x", side="bottom")
        tk.Frame(footer, bg=MODERN_COLORS["border"], height=1).pack(fill="x")

        btn_row = tk.Frame(footer, bg=MODERN_COLORS["bg_header"])
        btn_row.pack(fill="x", padx=10, pady=10)

        self._save_btn = RoundedButton(
            btn_row,
            text="Guardar",
            command=self._handle_save,
            bg=MODERN_COLORS["cyan"],
            fg=MODERN_COLORS["bg_main"],
            activebackground=MODERN_COLORS["cyan_hover"],
            activeforeground=MODERN_COLORS["bg_main"],
            border_color=MODERN_COLORS["cyan"],
            radius=8,
            padx=12,
            pady=6,
            font=(self._font_ui, 8, "bold"),
            canvas_bg=MODERN_COLORS["bg_header"],
        )
        self._save_btn.pack(side="left", fill="x", expand=True, padx=(0, 4))

        self._reset_btn = RoundedButton(
            btn_row,
            text="Restablecer",
            command=self._on_reset,
            bg=MODERN_COLORS["bg_input"],
            fg=MODERN_COLORS["text_sec"],
            activebackground=MODERN_COLORS["bg_hover"],
            activeforeground=MODERN_COLORS["text"],
            border_color=MODERN_COLORS["border"],
            radius=8,
            padx=9,
            pady=6,
            font=(self._font_ui, 8, "bold"),
            canvas_bg=MODERN_COLORS["bg_header"],
        )
        self._reset_btn.pack(side="left", padx=2)

        self._discard_btn = RoundedButton(
            btn_row,
            text="Descartar",
            command=self._on_discard,
            bg=MODERN_COLORS["bg_input"],
            fg=MODERN_COLORS["error"],
            activebackground=MODERN_COLORS["error_bg"],
            activeforeground=MODERN_COLORS["error"],
            border_color=MODERN_COLORS["border"],
            radius=8,
            padx=9,
            pady=6,
            font=(self._font_ui, 8, "bold"),
            canvas_bg=MODERN_COLORS["bg_header"],
        )
        self._discard_btn.pack(side="left", padx=(4, 0))

        # Cuerpo scrollable
        scroll_host = tk.Frame(self, bg=MODERN_COLORS["bg_card"])
        scroll_host.pack(fill="both", expand=True)

        self.scroll_canvas = tk.Canvas(
            scroll_host,
            bg=MODERN_COLORS["bg_card"],
            highlightthickness=0,
            bd=0,
        )
        scrollbar = ttk.Scrollbar(
            scroll_host,
            orient="vertical",
            command=self.scroll_canvas.yview,
            style="Dark.Vertical.TScrollbar",
        )
        self._scroll_body = tk.Frame(self.scroll_canvas, bg=MODERN_COLORS["bg_card"])
        self._scroll_body.bind(
            "<Configure>",
            lambda _e: self.scroll_canvas.configure(scrollregion=self.scroll_canvas.bbox("all")),
        )
        self._win_id = self.scroll_canvas.create_window((0, 0), window=self._scroll_body, anchor="nw")
        self.scroll_canvas.bind(
            "<Configure>",
            lambda e: self.scroll_canvas.itemconfigure(self._win_id, width=e.width),
        )
        self.scroll_canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.scroll_canvas.pack(side="left", fill="both", expand=True)

        self._build_tema_tab()
        self._build_diseno_tab()
        self._build_bloques_tab()
        self._build_botones_tab()

    def _section_title(self, parent: tk.Widget, text: str, pady: tuple[int, int] = (10, 5)) -> None:
        row = tk.Frame(parent, bg=MODERN_COLORS["bg_card"])
        row.pack(fill="x", pady=pady)
        tk.Frame(row, bg=MODERN_COLORS["cyan"], width=3, height=10).pack(
            side="left", padx=(0, 6)
        )
        tk.Label(
            row,
            text=text.upper(),
            bg=MODERN_COLORS["bg_card"],
            fg=MODERN_COLORS["text_muted"],
            font=(self._font_ui, 7, "bold"),
        ).pack(side="left")
        tk.Frame(row, bg=MODERN_COLORS["border"], height=1).pack(
            side="left", fill="x", expand=True, padx=(8, 0)
        )

    def _build_tema_tab(self) -> None:
        frame = tk.Frame(self._scroll_body, bg=MODERN_COLORS["bg_card"])
        self._tab_frames["tema"] = frame

        inner = tk.Frame(frame, bg=MODERN_COLORS["bg_card"])
        inner.pack(fill="x", padx=12, pady=(4, 14))

        self._section_title(inner, "Temas predefinidos", pady=(6, 6))
        grid = tk.Frame(inner, bg=MODERN_COLORS["bg_card"])
        grid.pack(fill="x")
        grid.columnconfigure(0, weight=1)
        grid.columnconfigure(1, weight=1)

        for idx, (preset_key, meta) in enumerate(UI_THEME_PRESETS.items()):
            r, c = divmod(idx, 2)
            cell = tk.Frame(
                grid,
                bg=MODERN_COLORS["bg_input"],
                highlightbackground=MODERN_COLORS["border"],
                highlightthickness=1,
            )
            cell.grid(row=r, column=c, sticky="ew", padx=2, pady=2)

            sw_row = tk.Frame(cell, bg=MODERN_COLORS["bg_input"])
            sw_row.pack(fill="x", padx=6, pady=(5, 2))
            for col_hex in (
                meta["colors"]["bg_main"],
                meta["colors"]["cyan"],
                meta["colors"]["violet"],
            ):
                tk.Frame(sw_row, bg=col_hex, width=14, height=6).pack(side="left", padx=(0, 2))

            btn = tk.Button(
                cell,
                text=meta["label"],
                command=lambda k=preset_key: self._apply_preset(k),
                bg=MODERN_COLORS["bg_input"],
                fg=MODERN_COLORS["text"],
                activebackground=MODERN_COLORS["bg_hover"],
                activeforeground=MODERN_COLORS["cyan"],
                relief="flat",
                bd=0,
                anchor="w",
                padx=6,
                pady=3,
                font=(self._font_ui, 8, "bold"),
                cursor="hand2",
            )
            btn.pack(fill="x")
            self._preset_buttons[preset_key] = btn

        self._section_title(inner, "Colores personalizados", pady=(14, 4))
        for color_key, label in EDITABLE_COLOR_META:
            row = tk.Frame(inner, bg=MODERN_COLORS["bg_card"])
            row.pack(fill="x", pady=3)

            tk.Label(
                row,
                text=label,
                bg=MODERN_COLORS["bg_card"],
                fg=MODERN_COLORS["text_sec"],
                font=(self._font_ui, 8),
            ).pack(side="left")

            hex_lbl = tk.Label(
                row,
                text="#000000",
                bg=MODERN_COLORS["bg_card"],
                fg=MODERN_COLORS["text_muted"],
                font=(self._font_mono, 8),
                cursor="hand2",
            )
            hex_lbl.pack(side="right", padx=(6, 0))

            swatch = tk.Frame(
                row,
                bg=DEFAULT_UI_COLORS[color_key],
                width=26,
                height=18,
                highlightbackground=MODERN_COLORS["border_light"],
                highlightthickness=1,
                cursor="hand2",
            )
            swatch.pack(side="right")
            swatch.pack_propagate(False)

            swatch.bind("<Button-1>", lambda _e, k=color_key: self._pick_color(k))
            hex_lbl.bind("<Button-1>", lambda _e, k=color_key: self._pick_color(k))
            self._color_swatches[color_key] = (swatch, hex_lbl)

        self._section_title(inner, "Tipografía y bordes", pady=(14, 4))
        self._build_slider_row(
            inner,
            "Tamaño de texto",
            self.font_scale_var,
            self.font_scale_lbl_var,
            -2,
            4,
            self._on_theme_slider_change,
        )
        self._build_slider_row(
            inner,
            "Redondeo de bordes",
            self.corner_radius_var,
            self.corner_radius_lbl_var,
            0,
            18,
            self._on_theme_slider_change,
        )

    def _build_diseno_tab(self) -> None:
        frame = tk.Frame(self._scroll_body, bg=MODERN_COLORS["bg_card"])
        self._tab_frames["diseno"] = frame

        inner = tk.Frame(frame, bg=MODERN_COLORS["bg_card"])
        inner.pack(fill="x", padx=12, pady=(4, 14))

        self._section_title(inner, "Modo de disposición", pady=(6, 6))
        mode_row = tk.Frame(inner, bg=MODERN_COLORS["bg_card"])
        mode_row.pack(fill="x", pady=(0, 6))
        for mode_key, mode_label in (
            ("auto", "Automático"),
            ("free", "Libre (Arrastrar)"),
        ):
            btn = tk.Button(
                mode_row,
                text=mode_label,
                command=lambda k=mode_key: self._set_layout_mode(k),
                bg=MODERN_COLORS["bg_input"],
                fg=MODERN_COLORS["text_sec"],
                activebackground=MODERN_COLORS["bg_hover"],
                activeforeground=MODERN_COLORS["cyan"],
                relief="flat",
                bd=0,
                highlightbackground=MODERN_COLORS["border"],
                highlightthickness=1,
                pady=6,
                font=(self._font_ui, 8, "bold"),
                cursor="hand2",
            )
            btn.pack(side="left", fill="x", expand=True, padx=2)
            self._layout_mode_buttons[mode_key] = btn

        snap_row = tk.Frame(inner, bg=MODERN_COLORS["bg_card"])
        snap_row.pack(fill="x", pady=(4, 6))
        tk.Label(
            snap_row,
            text="Ajustar a rejilla (Snap)",
            bg=MODERN_COLORS["bg_card"],
            fg=MODERN_COLORS["text_sec"],
            font=(self._font_ui, 8),
        ).pack(side="left")
        self._snap_toggle = SmoothNeonToggle(
            snap_row,
            initial=bool(self._ui_cfg.get("snap_to_grid", True)),
            on_change=self._on_snap_toggle,
            bg=MODERN_COLORS["bg_card"],
        )
        self._snap_toggle.pack(side="right")

        # Panel manual X / Y / Ancho / Alto (%)
        rect_box = tk.Frame(
            inner,
            bg=MODERN_COLORS["bg_input"],
            highlightbackground=MODERN_COLORS["border"],
            highlightthickness=1,
        )
        rect_box.pack(fill="x", pady=(4, 8))
        rect_inner = tk.Frame(rect_box, bg=MODERN_COLORS["bg_input"])
        rect_inner.pack(fill="x", padx=8, pady=7)

        tk.Label(
            rect_inner,
            textvariable=self.selected_panel_lbl_var,
            bg=MODERN_COLORS["bg_input"],
            fg=MODERN_COLORS["cyan"],
            font=(self._font_ui, 8, "bold"),
        ).pack(anchor="w", pady=(0, 4))

        coords_grid = tk.Frame(rect_inner, bg=MODERN_COLORS["bg_input"])
        coords_grid.pack(fill="x")
        for col, (lbl_txt, var) in enumerate(
            (
                ("X %", self.rect_x_var),
                ("Y %", self.rect_y_var),
                ("Ancho %", self.rect_w_var),
                ("Alto %", self.rect_h_var),
            )
        ):
            coords_grid.columnconfigure(col, weight=1)
            tk.Label(
                coords_grid,
                text=lbl_txt,
                bg=MODERN_COLORS["bg_input"],
                fg=MODERN_COLORS["text_muted"],
                font=(self._font_ui, 7, "bold"),
            ).grid(row=0, column=col, sticky="w", padx=2)
            entry = tk.Entry(
                coords_grid,
                textvariable=var,
                width=5,
                bg=MODERN_COLORS["bg_card"],
                fg=MODERN_COLORS["text"],
                insertbackground=MODERN_COLORS["cyan"],
                relief="flat",
                bd=2,
                highlightbackground=MODERN_COLORS["border"],
                highlightthickness=1,
                font=(self._font_mono, 8),
                justify="center",
            )
            entry.grid(row=1, column=col, sticky="ew", padx=2, pady=(1, 0))
            entry.bind("<Return>", lambda _e: self._apply_manual_rect())
            entry.bind("<FocusOut>", lambda _e: self._apply_manual_rect())

        rect_btns = tk.Frame(rect_inner, bg=MODERN_COLORS["bg_input"])
        rect_btns.pack(fill="x", pady=(6, 0))
        tk.Button(
            rect_btns,
            text="Aplicar",
            command=self._apply_manual_rect,
            bg=MODERN_COLORS["cyan"],
            fg=MODERN_COLORS["bg_main"],
            relief="flat",
            bd=0,
            padx=8,
            pady=3,
            font=(self._font_ui, 7, "bold"),
            cursor="hand2",
        ).pack(side="left", fill="x", expand=True, padx=(0, 3))
        tk.Button(
            rect_btns,
            text="Restablecer posiciones",
            command=self._reset_free_layout,
            bg=MODERN_COLORS["bg_card"],
            fg=MODERN_COLORS["text_sec"],
            relief="flat",
            bd=0,
            padx=8,
            pady=3,
            font=(self._font_ui, 7, "bold"),
            cursor="hand2",
        ).pack(side="left", fill="x", expand=True, padx=(3, 0))

        self._section_title(inner, "Posición barra lateral (Automático)", pady=(10, 6))
        side_row = tk.Frame(inner, bg=MODERN_COLORS["bg_card"])
        side_row.pack(fill="x", pady=(0, 6))

        for side_key, side_label in (
            ("left", "Izquierda"),
            ("right", "Derecha"),
            ("hidden", "Oculta"),
        ):
            btn = tk.Button(
                side_row,
                text=side_label,
                command=lambda k=side_key: self._set_sidebar_side(k),
                bg=MODERN_COLORS["bg_input"],
                fg=MODERN_COLORS["text_sec"],
                activebackground=MODERN_COLORS["bg_hover"],
                activeforeground=MODERN_COLORS["cyan"],
                relief="flat",
                bd=0,
                highlightbackground=MODERN_COLORS["border"],
                highlightthickness=1,
                pady=6,
                font=(self._font_ui, 8, "bold"),
                cursor="hand2",
            )
            btn.pack(side="left", fill="x", expand=True, padx=2)
            self._side_buttons[side_key] = btn

        self._section_title(inner, "Dimensiones", pady=(12, 4))
        self._build_slider_row(
            inner,
            "Ancho barra lateral",
            self.sidebar_width_var,
            self.sidebar_width_lbl_var,
            240,
            400,
            self._on_layout_slider_change,
        )
        self._build_slider_row(
            inner,
            "Tamaño del Orbe",
            self.orb_size_var,
            self.orb_size_lbl_var,
            96,
            200,
            self._on_layout_slider_change,
        )

        self._section_title(inner, "Estilo del Orbe", pady=(12, 6))
        orb_grid = tk.Frame(inner, bg=MODERN_COLORS["bg_card"])
        orb_grid.pack(fill="x", pady=(0, 4))
        orb_grid.columnconfigure(0, weight=1)
        orb_grid.columnconfigure(1, weight=1)

        for idx, style_key in enumerate(VALID_ORB_STYLES):
            r, c = divmod(idx, 2)
            style_label = ORB_STYLE_LABELS.get(style_key, style_key)
            btn = tk.Button(
                orb_grid,
                text=style_label,
                command=lambda k=style_key: self._set_orb_style(k),
                bg=MODERN_COLORS["bg_input"],
                fg=MODERN_COLORS["text_sec"],
                activebackground=MODERN_COLORS["bg_hover"],
                activeforeground=MODERN_COLORS["cyan"],
                relief="flat",
                bd=0,
                highlightbackground=MODERN_COLORS["border"],
                highlightthickness=1,
                anchor="w",
                padx=7,
                pady=6,
                font=(self._font_ui, 8, "bold"),
                cursor="hand2",
            )
            btn.grid(row=r, column=c, sticky="ew", padx=2, pady=2)
            self._orb_style_buttons[style_key] = btn

        self._section_title(inner, "Textos de cabecera", pady=(14, 4))
        tk.Label(
            inner,
            text="Nombre del asistente",
            bg=MODERN_COLORS["bg_card"],
            fg=MODERN_COLORS["text_sec"],
            font=(self._font_ui, 8),
        ).pack(anchor="w")
        name_entry = tk.Entry(
            inner,
            textvariable=self.name_var,
            bg=MODERN_COLORS["bg_input"],
            fg=MODERN_COLORS["text"],
            insertbackground=MODERN_COLORS["cyan"],
            relief="flat",
            bd=4,
            highlightbackground=MODERN_COLORS["border"],
            highlightthickness=1,
            font=(self._font_ui, 9),
        )
        name_entry.pack(fill="x", pady=(2, 8))
        self.name_var.trace_add("write", lambda *_: self._on_header_text_change())

        tk.Label(
            inner,
            text="Subtítulo de cabecera",
            bg=MODERN_COLORS["bg_card"],
            fg=MODERN_COLORS["text_sec"],
            font=(self._font_ui, 8),
        ).pack(anchor="w")
        sub_entry = tk.Entry(
            inner,
            textvariable=self.subtitle_var,
            bg=MODERN_COLORS["bg_input"],
            fg=MODERN_COLORS["text"],
            insertbackground=MODERN_COLORS["cyan"],
            relief="flat",
            bd=4,
            highlightbackground=MODERN_COLORS["border"],
            highlightthickness=1,
            font=(self._font_ui, 9),
        )
        sub_entry.pack(fill="x", pady=(2, 4))
        self.subtitle_var.trace_add("write", lambda *_: self._on_header_text_change())

    def _build_bloques_tab(self) -> None:
        frame = tk.Frame(self._scroll_body, bg=MODERN_COLORS["bg_card"])
        self._tab_frames["bloques"] = frame

        inner = tk.Frame(frame, bg=MODERN_COLORS["bg_card"])
        inner.pack(fill="x", padx=12, pady=(4, 14))

        self._section_title(inner, "Mostrar / Ocultar bloques", pady=(6, 6))
        for key, label in VISIBILITY_TOGGLES:
            row = tk.Frame(inner, bg=MODERN_COLORS["bg_card"])
            row.pack(fill="x", pady=4)
            tk.Label(
                row,
                text=label,
                bg=MODERN_COLORS["bg_card"],
                fg=MODERN_COLORS["text_sec"],
                font=(self._font_ui, 8),
                wraplength=220,
                justify="left",
            ).pack(side="left", anchor="w")
            toggle = SmoothNeonToggle(
                row,
                initial=bool(self._ui_cfg.get(key, True)),
                on_change=lambda val, k=key: self._on_visibility_toggle(k, val),
                bg=MODERN_COLORS["bg_card"],
            )
            toggle.pack(side="right")
            self._visibility_toggles[key] = toggle

        self._section_title(inner, "Orden en Conversación", pady=(14, 6))
        self._blocks_order_list = tk.Frame(inner, bg=MODERN_COLORS["bg_card"])
        self._blocks_order_list.pack(fill="x")
        self._rebuild_blocks_order_list()

    def _build_botones_tab(self) -> None:
        frame = tk.Frame(self._scroll_body, bg=MODERN_COLORS["bg_card"])
        self._tab_frames["botones"] = frame

        inner = tk.Frame(frame, bg=MODERN_COLORS["bg_card"])
        inner.pack(fill="x", padx=12, pady=(4, 14))

        self._section_title(inner, "Botones rápidos activos", pady=(6, 6))
        self._actions_list = tk.Frame(inner, bg=MODERN_COLORS["bg_card"])
        self._actions_list.pack(fill="x")

        self._section_title(inner, "Agregar o editar botón", pady=(14, 4))
        tk.Label(
            inner,
            text="Etiqueta",
            bg=MODERN_COLORS["bg_card"],
            fg=MODERN_COLORS["text_sec"],
            font=(self._font_ui, 8),
        ).pack(anchor="w")
        tk.Entry(
            inner,
            textvariable=self.action_label_var,
            bg=MODERN_COLORS["bg_input"],
            fg=MODERN_COLORS["text"],
            insertbackground=MODERN_COLORS["cyan"],
            relief="flat",
            bd=4,
            highlightbackground=MODERN_COLORS["border"],
            highlightthickness=1,
            font=(self._font_ui, 9),
        ).pack(fill="x", pady=(2, 6))

        tk.Label(
            inner,
            text="Comando (ej: abre youtube o __tab:apps)",
            bg=MODERN_COLORS["bg_card"],
            fg=MODERN_COLORS["text_sec"],
            font=(self._font_ui, 8),
        ).pack(anchor="w")
        tk.Entry(
            inner,
            textvariable=self.action_cmd_var,
            bg=MODERN_COLORS["bg_input"],
            fg=MODERN_COLORS["text"],
            insertbackground=MODERN_COLORS["cyan"],
            relief="flat",
            bd=4,
            highlightbackground=MODERN_COLORS["border"],
            highlightthickness=1,
            font=(self._font_ui, 9),
        ).pack(fill="x", pady=(2, 8))

        form_btns = tk.Frame(inner, bg=MODERN_COLORS["bg_card"])
        form_btns.pack(fill="x")
        tk.Button(
            form_btns,
            textvariable=self.action_btn_text_var,
            command=self._save_quick_action_form,
            bg=MODERN_COLORS["cyan"],
            fg=MODERN_COLORS["bg_main"],
            activebackground=MODERN_COLORS["cyan_hover"],
            activeforeground=MODERN_COLORS["bg_main"],
            relief="flat",
            bd=0,
            padx=10,
            pady=6,
            font=(self._font_ui, 8, "bold"),
            cursor="hand2",
        ).pack(side="left", fill="x", expand=True)

        tk.Button(
            form_btns,
            text="Limpiar",
            command=self._clear_quick_action_form,
            bg=MODERN_COLORS["bg_input"],
            fg=MODERN_COLORS["text_sec"],
            activebackground=MODERN_COLORS["bg_hover"],
            activeforeground=MODERN_COLORS["text"],
            relief="flat",
            bd=0,
            padx=10,
            pady=6,
            font=(self._font_ui, 8, "bold"),
            cursor="hand2",
        ).pack(side="right", padx=(6, 0))

    def _build_slider_row(
        self,
        parent: tk.Widget,
        label: str,
        var: tk.IntVar,
        lbl_var: tk.StringVar,
        low: int,
        high: int,
        callback: Callable[[], None],
    ) -> None:
        hdr = tk.Frame(parent, bg=MODERN_COLORS["bg_card"])
        hdr.pack(fill="x", pady=(6, 0))
        tk.Label(
            hdr,
            text=label,
            bg=MODERN_COLORS["bg_card"],
            fg=MODERN_COLORS["text_sec"],
            font=(self._font_ui, 8),
        ).pack(side="left")
        tk.Label(
            hdr,
            textvariable=lbl_var,
            bg=MODERN_COLORS["bg_card"],
            fg=MODERN_COLORS["cyan"],
            font=(self._font_mono, 8, "bold"),
        ).pack(side="right")

        scale = tk.Scale(
            parent,
            from_=low,
            to=high,
            orient="horizontal",
            variable=var,
            showvalue=False,
            bg=MODERN_COLORS["bg_card"],
            troughcolor=MODERN_COLORS["bg_input"],
            activebackground=MODERN_COLORS["cyan"],
            highlightthickness=0,
            bd=0,
            command=lambda _v: callback(),
        )
        scale.pack(fill="x", pady=(0, 4))

    # ------------------------------------------------------------------
    # Navegación y sincronización de estado
    # ------------------------------------------------------------------
    def _switch_tab(self, key: str) -> None:
        self._active_tab = key
        for tab_key, frame in self._tab_frames.items():
            if tab_key == key:
                frame.pack(fill="x")
            else:
                frame.pack_forget()
        for tab_key, btn in self._tab_buttons.items():
            active = tab_key == key
            btn.configure(
                fg=MODERN_COLORS["cyan"] if active else MODERN_COLORS["text_sec"],
                bg=MODERN_COLORS["cyan_dim"] if active else MODERN_COLORS["bg_header"],
            )
            indicator = self._tab_indicators.get(tab_key)
            if indicator is not None:
                indicator.configure(
                    bg=MODERN_COLORS["cyan"] if active else MODERN_COLORS["bg_header"]
                )
        self.scroll_canvas.yview_moveto(0)

    def refresh_from_state(self, ui_cfg: dict[str, Any], assistant_name: str) -> None:
        self._suppress_events = True
        try:
            self._ui_cfg = copy.deepcopy(ui_cfg)
            self._assistant_name = assistant_name

            active_preset = str(self._ui_cfg.get("theme_preset") or "")
            for pkey, btn in self._preset_buttons.items():
                is_active = pkey == active_preset
                btn.configure(
                    fg=MODERN_COLORS["cyan"] if is_active else MODERN_COLORS["text"],
                )

            colors = self._ui_cfg.get("colors", {})
            for color_key, (swatch, hex_lbl) in self._color_swatches.items():
                hex_val = str(colors.get(color_key, DEFAULT_UI_COLORS[color_key])).upper()
                swatch.configure(bg=hex_val)
                hex_lbl.configure(text=hex_val)

            fs = int(self._ui_cfg.get("font_scale", 0))
            self.font_scale_var.set(fs)
            self.font_scale_lbl_var.set(f"{fs:+d} px")

            cr = int(self._ui_cfg.get("corner_radius", 10))
            self.corner_radius_var.set(cr)
            self.corner_radius_lbl_var.set(f"{cr} px")

            sw = int(self._ui_cfg.get("sidebar_width", 304))
            self.sidebar_width_var.set(sw)
            self.sidebar_width_lbl_var.set(f"{sw} px")

            osize = int(self._ui_cfg.get("orb_size", 142))
            self.orb_size_var.set(osize)
            self.orb_size_lbl_var.set(f"{osize} px")

            orb_style = str(self._ui_cfg.get("orb_style", "holo_sphere")).strip().lower()
            if orb_style not in VALID_ORB_STYLES:
                orb_style = "holo_sphere"
            for okey, btn in self._orb_style_buttons.items():
                active = okey == orb_style
                btn.configure(
                    bg=MODERN_COLORS["cyan_dim"] if active else MODERN_COLORS["bg_input"],
                    fg=MODERN_COLORS["cyan"] if active else MODERN_COLORS["text_sec"],
                    highlightbackground=MODERN_COLORS["cyan"] if active else MODERN_COLORS["border"],
                )

            side = str(self._ui_cfg.get("sidebar_side", "left"))
            for skey, btn in self._side_buttons.items():
                active = skey == side
                btn.configure(
                    bg=MODERN_COLORS["cyan_dim"] if active else MODERN_COLORS["bg_input"],
                    fg=MODERN_COLORS["cyan"] if active else MODERN_COLORS["text_sec"],
                    highlightbackground=MODERN_COLORS["cyan"] if active else MODERN_COLORS["border"],
                )

            lmode = str(self._ui_cfg.get("layout_mode", "auto"))
            for mkey, btn in self._layout_mode_buttons.items():
                active = mkey == lmode
                btn.configure(
                    bg=MODERN_COLORS["cyan_dim"] if active else MODERN_COLORS["bg_input"],
                    fg=MODERN_COLORS["cyan"] if active else MODERN_COLORS["text_sec"],
                    highlightbackground=MODERN_COLORS["cyan"] if active else MODERN_COLORS["border"],
                )
            if hasattr(self, "_snap_toggle"):
                self._snap_toggle.set(bool(self._ui_cfg.get("snap_to_grid", True)), notify=False)
            free_layout = self._ui_cfg.get("free_layout", DEFAULT_FREE_LAYOUT)
            sel_rect = free_layout.get(self._selected_panel_key, DEFAULT_FREE_LAYOUT["history"])
            self.set_selected_panel(self._selected_panel_key, sel_rect)

            self.name_var.set(assistant_name)
            self.subtitle_var.set(str(self._ui_cfg.get("header_subtitle", "")))

            for key, toggle in self._visibility_toggles.items():
                toggle.set(bool(self._ui_cfg.get(key, True)), notify=False)

            self._rebuild_blocks_order_list()
            self._rebuild_actions_list()
        finally:
            self._suppress_events = False

    def _emit_change(self, new_name: str | None = None) -> None:
        if self._suppress_events:
            return
        self.status_var.set("Cambios sin guardar")
        self._on_change(copy.deepcopy(self._ui_cfg), new_name)

    def _handle_save(self) -> None:
        self._on_save()
        self.status_var.set("Guardado en config.json")

    # ------------------------------------------------------------------
    # Handlers: Tema
    # ------------------------------------------------------------------
    def _apply_preset(self, preset_key: str) -> None:
        preset = UI_THEME_PRESETS.get(preset_key)
        if not preset:
            return
        self._ui_cfg["theme_preset"] = preset_key
        self._ui_cfg["colors"] = dict(preset["colors"])
        self.refresh_from_state(self._ui_cfg, self._assistant_name)
        self._emit_change()

    def _pick_color(self, color_key: str) -> None:
        current = str(self._ui_cfg.get("colors", {}).get(color_key, DEFAULT_UI_COLORS[color_key]))
        chosen = colorchooser.askcolor(
            color=current,
            title=f"Elegir color — {dict(EDITABLE_COLOR_META).get(color_key, color_key)}",
            parent=self.winfo_toplevel(),
        )
        hex_val = chosen[1] if chosen and chosen[1] else None
        if not hex_val:
            return
        colors = dict(self._ui_cfg.get("colors", DEFAULT_UI_COLORS))
        colors[color_key] = hex_val.upper()
        self._ui_cfg["theme_preset"] = "custom"
        self._ui_cfg["colors"] = colors
        self.refresh_from_state(self._ui_cfg, self._assistant_name)
        self._emit_change()

    def _on_theme_slider_change(self) -> None:
        if self._suppress_events:
            return
        fs = int(self.font_scale_var.get())
        cr = int(self.corner_radius_var.get())
        self._ui_cfg["font_scale"] = fs
        self._ui_cfg["corner_radius"] = cr
        self.font_scale_lbl_var.set(f"{fs:+d} px")
        self.corner_radius_lbl_var.set(f"{cr} px")
        self._emit_change()

    # ------------------------------------------------------------------
    # Handlers: Diseño
    # ------------------------------------------------------------------
    def set_selected_panel(self, panel_key: str, rect: dict[str, float]) -> None:
        self._selected_panel_key = panel_key
        self.selected_panel_lbl_var.set(PANEL_LABELS.get(panel_key, panel_key))
        prev = self._suppress_events
        self._suppress_events = True
        try:
            self.rect_x_var.set(str(round(float(rect.get("x", 0.0)) * 100)))
            self.rect_y_var.set(str(round(float(rect.get("y", 0.0)) * 100)))
            self.rect_w_var.set(str(round(float(rect.get("w", 0.3)) * 100)))
            self.rect_h_var.set(str(round(float(rect.get("h", 0.2)) * 100)))
        finally:
            self._suppress_events = prev

    def _set_layout_mode(self, mode: str) -> None:
        if mode not in ("auto", "free"):
            return
        self._ui_cfg["layout_mode"] = mode
        self.refresh_from_state(self._ui_cfg, self._assistant_name)
        self._emit_change()

    def _on_snap_toggle(self, value: bool) -> None:
        if self._suppress_events:
            return
        self._ui_cfg["snap_to_grid"] = bool(value)
        self._emit_change()

    def _apply_manual_rect(self) -> None:
        if self._suppress_events:
            return
        try:
            rect = clamp_panel_rect(
                {
                    "x": float(self.rect_x_var.get()) / 100.0,
                    "y": float(self.rect_y_var.get()) / 100.0,
                    "w": float(self.rect_w_var.get()) / 100.0,
                    "h": float(self.rect_h_var.get()) / 100.0,
                }
            )
        except ValueError:
            self.status_var.set("Ingresa números válidos (0-100)")
            return
        layout = copy.deepcopy(self._ui_cfg.get("free_layout", DEFAULT_FREE_LAYOUT))
        layout[self._selected_panel_key] = rect
        self._ui_cfg["layout_mode"] = "free"
        self._ui_cfg["free_layout"] = layout
        self.set_selected_panel(self._selected_panel_key, rect)
        self._emit_change()

    def _reset_free_layout(self) -> None:
        self._ui_cfg["free_layout"] = copy.deepcopy(DEFAULT_FREE_LAYOUT)
        self._ui_cfg["layout_mode"] = "free"
        self.refresh_from_state(self._ui_cfg, self._assistant_name)
        self._emit_change()

    def _set_sidebar_side(self, side: str) -> None:
        if side not in ("left", "right", "hidden"):
            return
        self._ui_cfg["sidebar_side"] = side
        self.refresh_from_state(self._ui_cfg, self._assistant_name)
        self._emit_change()

    def _set_orb_style(self, style_key: str) -> None:
        cleaned = str(style_key or "").strip().lower()
        if cleaned not in VALID_ORB_STYLES:
            return
        self._ui_cfg["orb_style"] = cleaned
        self.refresh_from_state(self._ui_cfg, self._assistant_name)
        self._emit_change()

    def _on_layout_slider_change(self) -> None:
        if self._suppress_events:
            return
        sw = int(self.sidebar_width_var.get())
        osize = int(self.orb_size_var.get())
        self._ui_cfg["sidebar_width"] = sw
        self._ui_cfg["orb_size"] = osize
        self.sidebar_width_lbl_var.set(f"{sw} px")
        self.orb_size_lbl_var.set(f"{osize} px")
        self._emit_change()

    def _on_header_text_change(self) -> None:
        if self._suppress_events:
            return
        name = self.name_var.get().strip() or self._assistant_name
        self._assistant_name = name
        self._ui_cfg["header_subtitle"] = self.subtitle_var.get().strip()[:48]
        self._emit_change(new_name=name)

    # ------------------------------------------------------------------
    # Handlers: Bloques
    # ------------------------------------------------------------------
    def _on_visibility_toggle(self, key: str, value: bool) -> None:
        if self._suppress_events:
            return
        self._ui_cfg[key] = bool(value)
        self._emit_change()

    def _move_chat_block(self, key: str, delta: int) -> None:
        order = list(self._ui_cfg.get("chat_blocks_order", DEFAULT_CHAT_BLOCKS_ORDER))
        if key not in order:
            return
        idx = order.index(key)
        target = idx + delta
        if not (0 <= target < len(order)):
            return
        order[idx], order[target] = order[target], order[idx]
        self._ui_cfg["chat_blocks_order"] = order
        self._rebuild_blocks_order_list()
        self._emit_change()

    def _rebuild_blocks_order_list(self) -> None:
        for child in self._blocks_order_list.winfo_children():
            child.destroy()
        order = list(self._ui_cfg.get("chat_blocks_order", DEFAULT_CHAT_BLOCKS_ORDER))
        for idx, key in enumerate(order):
            row = tk.Frame(
                self._blocks_order_list,
                bg=MODERN_COLORS["bg_input"],
                highlightbackground=MODERN_COLORS["border"],
                highlightthickness=1,
            )
            row.pack(fill="x", pady=2)
            tk.Label(
                row,
                text=f"{idx + 1}. {CHAT_BLOCK_LABELS.get(key, key)}",
                bg=MODERN_COLORS["bg_input"],
                fg=MODERN_COLORS["text"],
                font=(self._font_ui, 8, "bold"),
                padx=8,
                pady=5,
            ).pack(side="left")

            tk.Button(
                row,
                text="▼",
                command=lambda k=key: self._move_chat_block(k, 1),
                state="normal" if idx < len(order) - 1 else "disabled",
                bg=MODERN_COLORS["bg_input"],
                fg=MODERN_COLORS["cyan"] if idx < len(order) - 1 else MODERN_COLORS["text_muted"],
                relief="flat",
                bd=0,
                padx=6,
                font=(self._font_ui, 8),
                cursor="hand2" if idx < len(order) - 1 else "arrow",
            ).pack(side="right", padx=(0, 4))

            tk.Button(
                row,
                text="▲",
                command=lambda k=key: self._move_chat_block(k, -1),
                state="normal" if idx > 0 else "disabled",
                bg=MODERN_COLORS["bg_input"],
                fg=MODERN_COLORS["cyan"] if idx > 0 else MODERN_COLORS["text_muted"],
                relief="flat",
                bd=0,
                padx=6,
                font=(self._font_ui, 8),
                cursor="hand2" if idx > 0 else "arrow",
            ).pack(side="right")

    # ------------------------------------------------------------------
    # Handlers: Botones rápidos
    # ------------------------------------------------------------------
    def _rebuild_actions_list(self) -> None:
        for child in self._actions_list.winfo_children():
            child.destroy()
        actions: list[dict[str, str]] = list(self._ui_cfg.get("quick_actions", []))
        if not actions:
            tk.Label(
                self._actions_list,
                text="No hay botones rápidos. Agrega uno abajo.",
                bg=MODERN_COLORS["bg_card"],
                fg=MODERN_COLORS["text_muted"],
                font=(self._font_ui, 8),
                pady=4,
            ).pack(anchor="w")
            return

        for idx, action in enumerate(actions):
            label = str(action.get("label", ""))
            command = str(action.get("command", ""))
            row = tk.Frame(
                self._actions_list,
                bg=MODERN_COLORS["bg_input"],
                highlightbackground=MODERN_COLORS["border"],
                highlightthickness=1,
            )
            row.pack(fill="x", pady=2)

            info = tk.Frame(row, bg=MODERN_COLORS["bg_input"])
            info.pack(side="left", fill="x", expand=True, padx=7, pady=4)
            tk.Label(
                info,
                text=label,
                bg=MODERN_COLORS["bg_input"],
                fg=MODERN_COLORS["text"],
                font=(self._font_ui, 8, "bold"),
                anchor="w",
            ).pack(anchor="w")
            tk.Label(
                info,
                text=command,
                bg=MODERN_COLORS["bg_input"],
                fg=MODERN_COLORS["text_muted"],
                font=(self._font_mono, 7),
                anchor="w",
            ).pack(anchor="w")

            tk.Button(
                row,
                text="✕",
                command=lambda i=idx: self._delete_quick_action(i),
                bg=MODERN_COLORS["bg_input"],
                fg=MODERN_COLORS["error"],
                relief="flat",
                bd=0,
                padx=5,
                cursor="hand2",
            ).pack(side="right")

            tk.Button(
                row,
                text="✎",
                command=lambda i=idx: self._load_quick_action_to_form(i),
                bg=MODERN_COLORS["bg_input"],
                fg=MODERN_COLORS["cyan"],
                relief="flat",
                bd=0,
                padx=5,
                cursor="hand2",
            ).pack(side="right")

            tk.Button(
                row,
                text="▼",
                command=lambda i=idx: self._move_quick_action(i, 1),
                state="normal" if idx < len(actions) - 1 else "disabled",
                bg=MODERN_COLORS["bg_input"],
                fg=MODERN_COLORS["text_sec"] if idx < len(actions) - 1 else MODERN_COLORS["text_muted"],
                relief="flat",
                bd=0,
                padx=3,
                cursor="hand2" if idx < len(actions) - 1 else "arrow",
            ).pack(side="right")

            tk.Button(
                row,
                text="▲",
                command=lambda i=idx: self._move_quick_action(i, -1),
                state="normal" if idx > 0 else "disabled",
                bg=MODERN_COLORS["bg_input"],
                fg=MODERN_COLORS["text_sec"] if idx > 0 else MODERN_COLORS["text_muted"],
                relief="flat",
                bd=0,
                padx=3,
                cursor="hand2" if idx > 0 else "arrow",
            ).pack(side="right")

    def _load_quick_action_to_form(self, idx: int) -> None:
        actions = self._ui_cfg.get("quick_actions", [])
        if 0 <= idx < len(actions):
            self._editing_action_idx = idx
            self.action_label_var.set(str(actions[idx].get("label", "")))
            self.action_cmd_var.set(str(actions[idx].get("command", "")))
            self.action_btn_text_var.set("Actualizar botón")

    def _clear_quick_action_form(self) -> None:
        self._editing_action_idx = None
        self.action_label_var.set("")
        self.action_cmd_var.set("")
        self.action_btn_text_var.set("Agregar botón")

    def _save_quick_action_form(self) -> None:
        label = self.action_label_var.get().strip()[:32]
        command = self.action_cmd_var.get().strip()[:240]
        if not label or not command:
            self.status_var.set("Completa etiqueta y comando")
            return
        actions = list(self._ui_cfg.get("quick_actions", []))
        item = {"label": label, "command": command}
        if self._editing_action_idx is not None and 0 <= self._editing_action_idx < len(actions):
            actions[self._editing_action_idx] = item
        else:
            actions.append(item)
        self._ui_cfg["quick_actions"] = actions
        self._clear_quick_action_form()
        self._rebuild_actions_list()
        self._emit_change()

    def _delete_quick_action(self, idx: int) -> None:
        actions = list(self._ui_cfg.get("quick_actions", []))
        if 0 <= idx < len(actions):
            actions.pop(idx)
            self._ui_cfg["quick_actions"] = actions
            if self._editing_action_idx == idx:
                self._clear_quick_action_form()
            self._rebuild_actions_list()
            self._emit_change()

    def _move_quick_action(self, idx: int, delta: int) -> None:
        actions = list(self._ui_cfg.get("quick_actions", []))
        target = idx + delta
        if 0 <= idx < len(actions) and 0 <= target < len(actions):
            actions[idx], actions[target] = actions[target], actions[idx]
            self._ui_cfg["quick_actions"] = actions
            self._rebuild_actions_list()
            self._emit_change()
