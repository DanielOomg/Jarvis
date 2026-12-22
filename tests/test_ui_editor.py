from __future__ import annotations

import json
import re
import tempfile
import tkinter as tk
import unittest
from pathlib import Path

from asistente_voz.config import (
    DEFAULT_CHAT_BLOCKS_ORDER,
    DEFAULT_FREE_LAYOUT,
    DEFAULT_QUICK_ACTIONS,
    VALID_ORB_STYLES,
    AssistantConfig,
    _coerce_ui_customization,
    default_ui_customization,
    load_config,
    save_config,
)
from asistente_voz.ui_editor import (
    ORB_STYLE_LABELS,
    UI_THEME_PRESETS,
    FreeformPanelController,
    UIEditorPanel,
    apply_palette_to_tree,
    capture_theme_roles,
    clamp_panel_rect,
    compute_drag_rect,
    derive_palette,
    snap_value,
)
from asistente_voz.ui_modern import (
    BASE_MODERN_COLORS,
    MODERN_COLORS,
    ORB_STYLES,
    ChatBubbleCard,
    HudTelemetryPanel,
    SmoothNeonOrb,
)

HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


class UICustomizationConfigTests(unittest.TestCase):
    def test_defaults_and_roundtrip(self) -> None:
        cfg = AssistantConfig()
        self.assertEqual(cfg.ui_customization["theme_preset"], "cyber_cyan")
        self.assertEqual(cfg.ui_customization["chat_blocks_order"], DEFAULT_CHAT_BLOCKS_ORDER)
        self.assertEqual(len(cfg.ui_customization["quick_actions"]), len(DEFAULT_QUICK_ACTIONS))

        cfg.ui_customization["theme_preset"] = "iron_hud"
        cfg.ui_customization["sidebar_side"] = "right"
        cfg.ui_customization["sidebar_width"] = 340
        cfg.ui_customization["orb_size"] = 160
        cfg.ui_customization["font_scale"] = 2
        cfg.ui_customization["corner_radius"] = 14
        cfg.ui_customization["show_hud_metrics"] = False
        cfg.ui_customization["chat_blocks_order"] = ["input", "summary", "history", "quick_strip"]
        cfg.ui_customization["quick_actions"] = [
            {"label": "YouTube", "command": "abre youtube"},
            {"label": "Ajustes", "command": "__tab:settings"},
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "config.json"
            save_config(cfg, path)
            loaded = load_config(path)

        self.assertEqual(loaded.ui_customization["theme_preset"], "iron_hud")
        self.assertEqual(loaded.ui_customization["sidebar_side"], "right")
        self.assertEqual(loaded.ui_customization["sidebar_width"], 340)
        self.assertEqual(loaded.ui_customization["orb_size"], 160)
        self.assertEqual(loaded.ui_customization["font_scale"], 2)
        self.assertEqual(loaded.ui_customization["corner_radius"], 14)
        self.assertFalse(loaded.ui_customization["show_hud_metrics"])
        self.assertEqual(
            loaded.ui_customization["chat_blocks_order"],
            ["input", "summary", "history", "quick_strip"],
        )
        self.assertEqual(len(loaded.ui_customization["quick_actions"]), 2)

    def test_legacy_config_without_ui_customization(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "config.json"
            path.write_text(json.dumps({"assistant_name": "Jarvis"}), encoding="utf-8")
            loaded = load_config(path)
        self.assertEqual(loaded.ui_customization, default_ui_customization())

    def test_coerce_sanitizes_invalid_values(self) -> None:
        sanitized = _coerce_ui_customization(
            {
                "theme_preset": "custom",
                "colors": {"bg_main": "not-a-color", "cyan": "#ff00aa"},
                "font_scale": 99,
                "corner_radius": -10,
                "sidebar_side": "top",
                "sidebar_width": 50,
                "orb_size": 999,
                "show_summary_card": "yes",
                "chat_blocks_order": ["input", "invalid", "input"],
                "quick_actions": [
                    {"label": "OK", "command": "hola"},
                    {"label": "", "command": "nada"},
                    "bad",
                ],
            }
        )
        self.assertEqual(sanitized["colors"]["bg_main"], "#050811")
        self.assertEqual(sanitized["colors"]["cyan"], "#FF00AA")
        self.assertEqual(sanitized["font_scale"], 4)
        self.assertEqual(sanitized["corner_radius"], 0)
        self.assertEqual(sanitized["sidebar_side"], "left")
        self.assertEqual(sanitized["sidebar_width"], 240)
        self.assertEqual(sanitized["orb_size"], 200)
        self.assertTrue(sanitized["show_summary_card"])
        self.assertEqual(sanitized["chat_blocks_order"], ["input", "summary", "history", "quick_strip"])
        self.assertEqual(sanitized["quick_actions"], [{"label": "OK", "command": "hola"}])

    def test_free_layout_roundtrip_and_sanitization(self) -> None:
        cfg = AssistantConfig()
        self.assertEqual(cfg.ui_customization["layout_mode"], "auto")
        self.assertTrue(cfg.ui_customization["snap_to_grid"])
        self.assertEqual(cfg.ui_customization["free_layout"], DEFAULT_FREE_LAYOUT)

        cfg.ui_customization["layout_mode"] = "free"
        cfg.ui_customization["snap_to_grid"] = False
        cfg.ui_customization["free_layout"]["history"] = {"x": 0.1, "y": 0.2, "w": 0.6, "h": 0.5}

        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "config.json"
            save_config(cfg, path)
            loaded = load_config(path)

        self.assertEqual(loaded.ui_customization["layout_mode"], "free")
        self.assertFalse(loaded.ui_customization["snap_to_grid"])
        self.assertEqual(
            loaded.ui_customization["free_layout"]["history"],
            {"x": 0.1, "y": 0.2, "w": 0.6, "h": 0.5},
        )

        sanitized = _coerce_ui_customization(
            {
                "layout_mode": "invalid",
                "free_layout": {
                    "sidebar": {"x": 0.9, "y": -0.2, "w": 0.5, "h": 2.0},
                    "summary": "bad",
                },
            }
        )
        self.assertEqual(sanitized["layout_mode"], "auto")
        self.assertEqual(sanitized["free_layout"]["sidebar"], {"x": 0.5, "y": 0.0, "w": 0.5, "h": 1.0})
        self.assertEqual(sanitized["free_layout"]["summary"], DEFAULT_FREE_LAYOUT["summary"])

    def test_orb_style_default_roundtrip_and_sanitization(self) -> None:
        cfg = AssistantConfig()
        self.assertEqual(cfg.ui_customization["orb_style"], "holo_sphere")
        self.assertEqual(tuple(ORB_STYLES.keys()), VALID_ORB_STYLES)
        self.assertEqual(set(ORB_STYLE_LABELS.keys()), set(VALID_ORB_STYLES))

        for style_key in VALID_ORB_STYLES:
            cfg.ui_customization["orb_style"] = style_key
            with tempfile.TemporaryDirectory() as tmpdir:
                path = Path(tmpdir) / "config.json"
                save_config(cfg, path)
                loaded = load_config(path)
            self.assertEqual(loaded.ui_customization["orb_style"], style_key)

        # Normalización de mayúsculas/espacios y saneamiento de valores inválidos
        self.assertEqual(
            _coerce_ui_customization({"orb_style": "  ARC_REACTOR  "})["orb_style"],
            "arc_reactor",
        )
        for bad_value in ("invalid_orb", "", "   ", None, 123, ["holo_sphere"]):
            sanitized = _coerce_ui_customization({"orb_style": bad_value})
            self.assertEqual(sanitized["orb_style"], "holo_sphere")


class FreeformGeometryTests(unittest.TestCase):
    def test_clamp_and_snap(self) -> None:
        self.assertAlmostEqual(snap_value(0.23, 0.02), 0.24, places=4)
        clamped = clamp_panel_rect({"x": 0.9, "y": 0.95, "w": 0.3, "h": 0.2})
        self.assertEqual(clamped, {"x": 0.7, "y": 0.8, "w": 0.3, "h": 0.2})

    def test_compute_drag_rect_move_and_resize_directions(self) -> None:
        start = {"x": 0.2, "y": 0.2, "w": 0.4, "h": 0.3}
        moved = compute_drag_rect(start, 0.1, -0.05, mode="move", snap=False)
        self.assertEqual(moved, {"x": 0.3, "y": 0.15, "w": 0.4, "h": 0.3})

        resized_se = compute_drag_rect(start, 0.1, 0.2, mode="se", snap=False)
        self.assertEqual(resized_se, {"x": 0.2, "y": 0.2, "w": 0.5, "h": 0.5})

        resized_nw = compute_drag_rect(start, -0.1, -0.1, mode="nw", snap=False)
        self.assertEqual(resized_nw, {"x": 0.1, "y": 0.1, "w": 0.5, "h": 0.4})

        resized_n = compute_drag_rect(start, 0.0, 0.5, mode="n", snap=False)
        self.assertAlmostEqual(resized_n["h"], 0.06, places=4)

        resized_w = compute_drag_rect(start, 0.5, 0.0, mode="w", snap=False)
        self.assertAlmostEqual(resized_w["w"], 0.12, places=4)

        resized_e = compute_drag_rect(start, 0.8, 0.0, mode="e", snap=False)
        self.assertEqual(resized_e["x"] + resized_e["w"], 1.0)

        resized_s = compute_drag_rect(start, 0.0, 0.9, mode="s", snap=False)
        self.assertEqual(resized_s["y"] + resized_s["h"], 1.0)

        snapped = compute_drag_rect(start, 0.031, 0.029, mode="move", snap=True, step=0.02)
        self.assertAlmostEqual(snapped["x"], 0.24, places=4)
        self.assertAlmostEqual(snapped["y"], 0.22, places=4)


class UIEditorPaletteTests(unittest.TestCase):
    def test_all_presets_derive_valid_hex_palettes(self) -> None:
        for preset_key in UI_THEME_PRESETS:
            palette = derive_palette({"theme_preset": preset_key})
            for role, value in palette.items():
                self.assertRegex(value, HEX_RE, f"{preset_key}.{role}={value!r}")

    def test_light_and_dark_derivation_distinction(self) -> None:
        light = derive_palette({"theme_preset": "arctic_light"})
        dark = derive_palette({"theme_preset": "cyber_cyan"})
        self.assertNotEqual(light["bg_hover"], dark["bg_hover"])
        self.assertNotEqual(light["border"], dark["border"])
        self.assertEqual(light["bg_main"], "#EEF2F7")
        self.assertEqual(dark["cyan"], "#00E5FF")


class UIEditorWidgetIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        try:
            self.root = tk.Tk()
            self.root.withdraw()
        except tk.TclError as exc:
            self.skipTest(f"Tkinter display unavailable: {exc}")

        MODERN_COLORS.clear()
        MODERN_COLORS.update(BASE_MODERN_COLORS)

    def tearDown(self) -> None:
        MODERN_COLORS.clear()
        MODERN_COLORS.update(BASE_MODERN_COLORS)
        if hasattr(self, "root"):
            self.root.destroy()

    def test_capture_and_apply_palette_and_editor_panel(self) -> None:
        container = tk.Frame(self.root, bg=BASE_MODERN_COLORS["bg_main"])
        container.pack()
        lbl = tk.Label(
            container,
            text="Hola Jarvis",
            bg=BASE_MODERN_COLORS["bg_main"],
            fg=BASE_MODERN_COLORS["text"],
            font=("Segoe UI", 10, "bold"),
        )
        lbl.pack()

        capture_theme_roles(container, BASE_MODERN_COLORS)
        new_palette = derive_palette({"theme_preset": "iron_hud"})
        apply_palette_to_tree(container, new_palette, radius=14, font_scale=2)

        self.assertEqual(str(container.cget("bg")).upper(), new_palette["bg_main"])
        self.assertEqual(str(lbl.cget("fg")).upper(), new_palette["text"])

        changes: list[tuple[dict, str | None]] = []
        panel = UIEditorPanel(
            self.root,
            default_ui_customization(),
            "Jarvis",
            on_change=lambda cfg, name: changes.append((cfg, name)),
            on_save=lambda: None,
            on_reset=lambda: None,
            on_discard=lambda: None,
        )
        panel.pack()
        panel._apply_preset("emerald_matrix")
        self.assertTrue(changes)
        self.assertEqual(changes[-1][0]["theme_preset"], "emerald_matrix")

        panel._set_sidebar_side("right")
        self.assertEqual(changes[-1][0]["sidebar_side"], "right")

        panel._move_chat_block("summary", 1)
        self.assertEqual(changes[-1][0]["chat_blocks_order"][:2], ["history", "summary"])

        panel.action_label_var.set("YT")
        panel.action_cmd_var.set("abre youtube")
        panel._save_quick_action_form()
        self.assertEqual(changes[-1][0]["quick_actions"][-1]["label"], "YT")

        # Verificar controles manuales de lienzo libre
        panel._set_layout_mode("free")
        self.assertEqual(changes[-1][0]["layout_mode"], "free")
        panel.set_selected_panel("sidebar", {"x": 0.0, "y": 0.0, "w": 0.3, "h": 0.8})
        panel.rect_x_var.set("10")
        panel.rect_y_var.set("12")
        panel.rect_w_var.set("35")
        panel.rect_h_var.set("70")
        panel._apply_manual_rect()
        self.assertEqual(
            changes[-1][0]["free_layout"]["sidebar"],
            {"x": 0.1, "y": 0.12, "w": 0.35, "h": 0.7},
        )

    def test_chat_bubble_card_live_theme_switch(self) -> None:
        crimson = derive_palette({"theme_preset": "crimson_ops"})
        cyber = derive_palette({"theme_preset": "cyber_cyan"})
        light = derive_palette({"theme_preset": "arctic_light"})

        MODERN_COLORS.clear()
        MODERN_COLORS.update(crimson)

        host = tk.Frame(self.root, bg=crimson["bg_card"])
        host.pack()
        b_sys = ChatBubbleCard(
            host,
            role="system",
            author="Sistema",
            text="Listo",
            timestamp="14:00:00",
        )
        b_bot = ChatBubbleCard(
            host,
            role="assistant",
            author="Jarvis",
            text="¡Buenas tardes!",
            timestamp="14:00:00",
            badge=("HOLA", crimson["cyan"], crimson["cyan_dim"]),
        )
        b_user = ChatBubbleCard(
            host,
            role="user",
            author="TÚ",
            text="Hola",
            timestamp="14:00:01",
        )
        for b in (b_sys, b_bot, b_user):
            b.pack(fill="x")

        for target_palette in (cyber, light):
            MODERN_COLORS.clear()
            MODERN_COLORS.update(target_palette)
            apply_palette_to_tree(host, target_palette, font_scale=1)

            self.assertEqual(str(b_sys.cget("bg")).upper(), target_palette["bg_card"])
            self.assertEqual(str(b_sys._card.cget("bg")).upper(), target_palette["bg_header"])
            self.assertEqual(str(b_sys._msg_label.cget("fg")).upper(), target_palette["text_sec"])

            self.assertEqual(str(b_bot.cget("bg")).upper(), target_palette["bg_card"])
            self.assertEqual(str(b_bot._card.cget("bg")).upper(), target_palette["bg_input"])
            self.assertEqual(str(b_bot._accent_bar.cget("bg")).upper(), target_palette["cyan"])
            self.assertEqual(str(b_bot._author_lbl.cget("fg")).upper(), target_palette["cyan"])
            self.assertEqual(str(b_bot._badge_lbl.cget("fg")).upper(), target_palette["cyan"])
            self.assertEqual(str(b_bot._badge_lbl.cget("bg")).upper(), target_palette["cyan_dim"])
            self.assertEqual(str(b_bot._msg_label.cget("fg")).upper(), target_palette["text"])

            self.assertEqual(str(b_user.cget("bg")).upper(), target_palette["bg_card"])
            self.assertEqual(str(b_user._card.cget("bg")).upper(), target_palette["cyan_dim"])
            self.assertEqual(str(b_user._msg_label.cget("fg")).upper(), target_palette["text"])

        # Verificar FreeformPanelController activar/desactivar asas sin TclError
        canvas = tk.Frame(self.root, width=600, height=400)
        canvas.pack()
        box = tk.Frame(canvas, width=200, height=120)
        bar = tk.Frame(box, height=20)
        bar.pack(fill="x")
        ctrl = FreeformPanelController(
            "history",
            box,
            canvas,
            bar,
            get_rect=lambda _k: {"x": 0.1, "y": 0.1, "w": 0.4, "h": 0.4},
            get_snap=lambda: True,
            on_interaction_start=lambda _k: None,
            on_rect_live=lambda _k, _r: None,
            on_rect_commit=lambda _k, _r: None,
        )
        ctrl.set_active(True, selected=True)
        ctrl.set_active(False, selected=False)

    def test_orb_styles_render_across_states_and_hud_panel(self) -> None:
        states = ("idle", "listening", "processing", "speaking")
        orb = SmoothNeonOrb(self.root, size=120, orb_style="invalid_style")
        try:
            self.assertEqual(orb._style, "holo_sphere")
            for style_key in ORB_STYLES:
                orb.set_style(style_key)
                self.assertEqual(orb._style, style_key)
                for state in states:
                    orb.set_state(state)
                    orb._phase += 0.35
                    orb._draw_frame()
            orb.set_style("nonexistent_style")
            self.assertEqual(orb._style, "holo_sphere")
        finally:
            orb.stop()

        state_var = tk.StringVar(value="En espera")
        sub_var = tk.StringVar(value="Listo")
        hud = HudTelemetryPanel(
            self.root,
            state_label_var=state_var,
            substatus_var=sub_var,
            orb_size=120,
            orb_style="quantum_rings",
        )
        try:
            self.assertEqual(hud.orb._style, "quantum_rings")
            for style_key in ORB_STYLES:
                hud.set_orb_style(style_key)
                self.assertEqual(hud.orb._style, style_key)
                hud.set_state("speaking")
                hud.orb._draw_frame()
            hud.set_orb_style("bad_style")
            self.assertEqual(hud.orb._style, "holo_sphere")
        finally:
            hud.stop()

    def test_ui_editor_panel_set_orb_style_updates_state_and_emits_change(self) -> None:
        changes: list[tuple[dict, str | None]] = []
        panel = UIEditorPanel(
            self.root,
            default_ui_customization(),
            "Jarvis",
            on_change=lambda cfg, name: changes.append((cfg, name)),
            on_save=lambda: None,
            on_reset=lambda: None,
            on_discard=lambda: None,
        )
        panel.pack()

        self.assertEqual(set(panel._orb_style_buttons.keys()), set(VALID_ORB_STYLES))

        for style_key in VALID_ORB_STYLES:
            before_count = len(changes)
            panel._set_orb_style(style_key)
            self.assertEqual(len(changes), before_count + 1)
            self.assertEqual(changes[-1][0]["orb_style"], style_key)
            self.assertEqual(panel._ui_cfg["orb_style"], style_key)
            active_btn = panel._orb_style_buttons[style_key]
            self.assertEqual(str(active_btn.cget("fg")).upper(), MODERN_COLORS["cyan"].upper())
            self.assertEqual(str(active_btn.cget("bg")).upper(), MODERN_COLORS["cyan_dim"].upper())

        before_invalid = len(changes)
        panel._set_orb_style("not_a_valid_orb")
        self.assertEqual(len(changes), before_invalid)
        self.assertEqual(panel._ui_cfg["orb_style"], VALID_ORB_STYLES[-1])
