from __future__ import annotations

import copy
import json
import os
import re
import sys
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

_APP_ROOT = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parents[2]
)
DEFAULT_CONFIG_PATH = _APP_ROOT / "data" / "config.json"

DEFAULT_WAKE_WORDS: list[str] = [
    "jarvis",
    "oye jarvis",
    "hola jarvis",
    "ei jarvis",
]

DEFAULT_PERMISSIONS: dict[str, bool] = {
    "open_apps": True,
    "close_apps": True,
    "files_and_folders": True,
    "browser_navigation": True,
    "web_search": True,
    "chat_and_messaging": True,
    "camera_control": True,
    "system_controls": True,
    "screen_vision": False,
}

DEFAULT_QUICK_ACTIONS: list[dict[str, str]] = [
    {"label": "Opera GX", "command": "abre Opera GX"},
    {"label": "AppData", "command": "abre la carpeta AppData"},
    {"label": "Cámara", "command": "abre la cámara"},
    {"label": "Apps", "command": "__tab:apps"},
    {"label": "Hora", "command": "qué hora es"},
    {"label": "Ayuda", "command": "ayuda"},
]

DEFAULT_CHAT_BLOCKS_ORDER: list[str] = [
    "summary",
    "history",
    "quick_strip",
    "input",
]

DEFAULT_FREE_LAYOUT: dict[str, dict[str, float]] = {
    "sidebar": {"x": 0.0, "y": 0.0, "w": 0.27, "h": 1.0},
    "summary": {"x": 0.285, "y": 0.0, "w": 0.715, "h": 0.125},
    "history": {"x": 0.285, "y": 0.14, "w": 0.715, "h": 0.655},
    "quick_strip": {"x": 0.285, "y": 0.81, "w": 0.715, "h": 0.065},
    "input": {"x": 0.285, "y": 0.89, "w": 0.715, "h": 0.11},
}

DEFAULT_UI_COLORS: dict[str, str] = {
    "bg_main": "#050811",
    "bg_header": "#090F1D",
    "bg_card": "#0D1526",
    "bg_input": "#121D33",
    "cyan": "#00E5FF",
    "violet": "#8B5CF6",
    "text": "#F1F5F9",
}

VALID_ORB_STYLES: tuple[str, ...] = (
    "holo_sphere",
    "arc_reactor",
    "quantum_rings",
    "sonic_pulse",
    "plasma_vortex",
    "hex_matrix",
)

DEFAULT_UI_CUSTOMIZATION: dict[str, Any] = {
    "theme_preset": "cyber_cyan",
    "colors": dict(DEFAULT_UI_COLORS),
    "font_scale": 0,
    "corner_radius": 10,
    "sidebar_side": "left",
    "sidebar_width": 304,
    "orb_size": 142,
    "orb_style": "holo_sphere",
    "header_subtitle": "ASISTENTE · WINDOWS",
    "show_header_pills": True,
    "show_hud_panel": True,
    "show_hud_metrics": True,
    "show_summary_card": True,
    "show_quick_strip": True,
    "show_wake_hint": True,
    "chat_blocks_order": list(DEFAULT_CHAT_BLOCKS_ORDER),
    "quick_actions": [dict(a) for a in DEFAULT_QUICK_ACTIONS],
    "layout_mode": "auto",
    "snap_to_grid": True,
    "free_layout": copy.deepcopy(DEFAULT_FREE_LAYOUT),
}


def default_ui_customization() -> dict[str, Any]:
    """Devuelve una copia independiente de la personalización de interfaz por defecto."""
    return copy.deepcopy(DEFAULT_UI_CUSTOMIZATION)

AI_PROVIDERS: dict[str, dict[str, Any]] = {
    "local": {
        "label": "IA Local integrada (Sin API key — GGUF / Ollama)",
        "base_url": "http://127.0.0.1:11434/v1",
        "default_model": "qwen2.5-1.5b-instruct",
        "models": ["qwen2.5-1.5b-instruct", "qwen2.5-0.5b-instruct", "qwen2.5-3b-instruct", "llama-3.2-1b-instruct"],
        "env_var": "",
        "signup_url": "https://ollama.com/download",
        "free": True,
        "local": True,
        "requires_api_key": False,
    },
    "ollama": {
        "label": "Ollama (IA local en tu PC — sin API key)",
        "base_url": "http://127.0.0.1:11434/v1",
        "default_model": "qwen2.5:3b",
        "models": ["qwen2.5:3b", "qwen2.5:1.5b", "llama3.2:3b", "llama3.2:1b", "gemma3:4b"],
        "env_var": "OLLAMA_API_KEY",
        "signup_url": "https://ollama.com/download",
        "free": True,
        "local": True,
        "requires_api_key": False,
    },
    "local_server": {
        "label": "Servidor IA local (LM Studio / llama.cpp — sin API key)",
        "base_url": "http://127.0.0.1:1234/v1",
        "default_model": "local-model",
        "models": ["local-model"],
        "env_var": "",
        "signup_url": "https://lmstudio.ai",
        "free": True,
        "local": True,
        "requires_api_key": False,
    },
    "groq": {
        "label": "Groq (Gratis, sin tarjeta — Recomendado)",
        "base_url": "https://api.groq.com/openai/v1",
        "default_model": "openai/gpt-oss-20b",
        "models": ["openai/gpt-oss-20b", "openai/gpt-oss-120b"],
        "env_var": "GROQ_API_KEY",
        "signup_url": "https://console.groq.com/keys",
        "free": True,
        "local": False,
        "requires_api_key": True,
    },
    "openrouter": {
        "label": "OpenRouter (Gratis — sin tarjeta)",
        "base_url": "https://openrouter.ai/api/v1",
        "default_model": "openrouter/free",
        "models": ["openrouter/free"],
        "env_var": "OPENROUTER_API_KEY",
        "signup_url": "https://openrouter.ai/keys",
        "free": True,
        "local": False,
        "requires_api_key": True,
    },
    "gemini": {
        "label": "Google Gemini (Gratis — AI Studio)",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "default_model": "gemini-3.5-flash-lite",
        "models": ["gemini-3.5-flash-lite", "gemini-3-flash-preview"],
        "env_var": "GEMINI_API_KEY",
        "signup_url": "https://aistudio.google.com/apikey",
        "free": True,
        "local": False,
        "requires_api_key": True,
    },
    "deepseek": {
        "label": "DeepSeek API (requiere saldo)",
        "base_url": "https://api.deepseek.com",
        "default_model": "deepseek-chat",
        "models": ["deepseek-chat", "deepseek-reasoner"],
        "env_var": "DEEPSEEK_API_KEY",
        "signup_url": "https://platform.deepseek.com/api_keys",
        "free": False,
        "local": False,
        "requires_api_key": True,
    },
}


def normalize_ai_model(provider: str, model: str) -> str:
    """Migra modelos de Groq retirados en el nivel gratuito."""
    retired = {"llama-3.1-8b-instant", "llama-3.3-70b-versatile"}
    if provider == "groq" and model in retired:
        return "openai/gpt-oss-20b"
    return model


def get_ai_provider_info(provider: str) -> dict[str, Any]:
    """Devuelve los metadatos del proveedor IA solicitado (fallback seguro a 'groq')."""
    key = provider.strip().lower() if isinstance(provider, str) else ""
    if key not in AI_PROVIDERS:
        key = "groq"
    info = AI_PROVIDERS[key]
    return {**info, "models": list(info["models"])}


@dataclass
class AssistantConfig:
    """Configuración persistente del asistente de voz."""

    assistant_name: str = "Jarvis"
    wake_words: list[str] = field(default_factory=lambda: list(DEFAULT_WAKE_WORDS))
    language: str = "es-CL"
    preferred_browser: str = "opera_gx"
    tts_engine: str = "auto"
    tts_voice: str = "es-MX-JorgeNeural"
    stt_engine: str = "google"
    local_stt_backend: str = "auto"
    local_stt_model: str = "small"
    local_stt_model_path: str = ""
    local_stt_binary_path: str = ""
    streaming_tts_enabled: bool = True
    minimize_to_tray: bool = True
    global_hotkey: str = "ctrl+alt+space"
    check_updates_on_startup: bool = True
    weather_city: str = ""
    microphone_device: int = -1
    microphone_sensitivity: str = "alta"
    permissions: dict[str, bool] = field(
        default_factory=lambda: dict(DEFAULT_PERMISSIONS)
    )
    custom_app_aliases: dict[str, str] = field(default_factory=dict)
    custom_sites: dict[str, str] = field(default_factory=dict)
    custom_folder_aliases: dict[str, str] = field(default_factory=dict)
    local_voice_audio: str = ""
    local_voice_transcript: str = ""
    voice_profile_name: str = ""
    voice_style: str = ""
    voice_profiles: list[dict[str, str]] = field(default_factory=list)
    elevenlabs_api_key: str = ""
    elevenlabs_voice_id: str = ""
    fish_api_key: str = ""
    ai_provider: str = "local"
    ai_api_key: str = ""
    ai_model: str = "qwen2.5-1.5b-instruct"
    ai_base_url: str = "http://127.0.0.1:11434/v1"
    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-chat"
    ai_enabled: bool = True
    gemini_api_key: str = ""
    greet_on_startup: bool = True
    local_model_path: str = ""
    ui_customization: dict[str, Any] = field(default_factory=default_ui_customization)

    def to_dict(self) -> dict[str, Any]:
        """Convierte la configuración a un diccionario serializable en JSON."""
        return asdict(self)


def _resolve_path(path: Path | str | None) -> Path:
    if path is None:
        return DEFAULT_CONFIG_PATH
    return Path(path)


DEFAULT_VOICE_PROFILE_OPTIONAL_KEYS: tuple[str, ...] = (
    "attitude_summary",
    "register",
    "energy",
    "pace",
    "catchphrases",
    "tts_style_tag",
)


def get_active_voice_profile(config: AssistantConfig) -> dict[str, str]:
    """Devuelve el perfil de voz activo que coincida con nombre, audio o voice_id."""
    profiles = getattr(config, "voice_profiles", None)
    if not isinstance(profiles, list) or not profiles:
        return {}

    active_name = (getattr(config, "voice_profile_name", "") or "").strip().lower()
    active_audio = (getattr(config, "local_voice_audio", "") or "").strip()
    active_voice_id = (getattr(config, "elevenlabs_voice_id", "") or "").strip()

    def _norm_audio(raw: str) -> str:
        cleaned = (raw or "").strip()
        if not cleaned:
            return ""
        return os.path.normcase(os.path.normpath(cleaned))

    active_audio_norm = _norm_audio(active_audio)

    def _copy_str_dict(item: dict[Any, Any]) -> dict[str, str]:
        return {
            str(k): ("" if v is None else str(v))
            for k, v in item.items()
            if isinstance(k, str)
        }

    if active_name:
        for item in profiles:
            if not isinstance(item, dict):
                continue
            item_name = str(item.get("name") or "").strip().lower()
            if item_name and item_name == active_name:
                return _copy_str_dict(item)

    if active_audio_norm:
        for item in profiles:
            if not isinstance(item, dict):
                continue
            item_audio_norm = _norm_audio(str(item.get("audio") or ""))
            if item_audio_norm and item_audio_norm == active_audio_norm:
                return _copy_str_dict(item)

    if active_voice_id:
        for item in profiles:
            if not isinstance(item, dict):
                continue
            item_vid = str(item.get("voice_id") or "").strip()
            if item_vid and item_vid == active_voice_id:
                return _copy_str_dict(item)

    return {}


def resolve_voice_audio_path(raw_path: str, config_dir: Path | str | None = None) -> str:
    """Resuelve un audio de perfil de voz si la carpeta del proyecto fue movida."""
    cleaned = (raw_path or "").strip()
    if not cleaned:
        return ""
    candidate = Path(cleaned)
    if candidate.is_file():
        return cleaned
    filename = Path(cleaned.replace("\\", "/")).name
    if not filename:
        return cleaned
    search_dirs: list[Path] = []
    if config_dir is not None:
        search_dirs.append(Path(config_dir) / "voices")
    search_dirs.append(DEFAULT_CONFIG_PATH.parent / "voices")
    search_dirs.append(_APP_ROOT / "data" / "voices")
    seen: set[Path] = set()
    for voices_dir in search_dirs:
        try:
            key = voices_dir.resolve()
        except OSError:
            key = voices_dir
        if key in seen:
            continue
        seen.add(key)
        relocated = voices_dir / filename
        if relocated.is_file():
            return str(relocated.resolve())
    return cleaned


def resolve_local_model_path(raw_path: str, config_dir: Path | str | None = None) -> str:
    """Resuelve un modelo .gguf si la carpeta de Jarvis fue movida o copiada a otro PC."""
    cleaned = (raw_path or "").strip()
    if not cleaned:
        return ""
    candidate = Path(cleaned)
    if candidate.is_file():
        return cleaned
    filename = Path(cleaned.replace("\\", "/")).name
    if not filename:
        return cleaned
    search_dirs: list[Path] = []
    if config_dir is not None:
        search_dirs.append(Path(config_dir) / "models")
    search_dirs.append(DEFAULT_CONFIG_PATH.parent / "models")
    search_dirs.append(_APP_ROOT / "data" / "models")
    seen: set[Path] = set()
    for models_dir in search_dirs:
        try:
            key = models_dir.resolve()
        except OSError:
            key = models_dir
        if key in seen:
            continue
        seen.add(key)
        relocated = models_dir / filename
        if relocated.is_file():
            return str(relocated.resolve())
    return cleaned


def _coerce_str(value: Any, default: str) -> str:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return default


def _coerce_optional_str(value: Any, default: str = "") -> str:
    if isinstance(value, str):
        return value.strip()
    return default


def _coerce_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    return default


def _coerce_wake_words(value: Any) -> list[str]:
    if isinstance(value, list):
        cleaned = [item.strip() for item in value if isinstance(item, str) and item.strip()]
        if cleaned:
            return cleaned
    return list(DEFAULT_WAKE_WORDS)


def _coerce_permissions(value: Any) -> dict[str, bool]:
    merged = dict(DEFAULT_PERMISSIONS)
    if isinstance(value, dict):
        for key, raw_flag in value.items():
            if isinstance(key, str):
                merged[key] = bool(raw_flag)
    return merged


def _coerce_str_dict(value: Any) -> dict[str, str]:
    result: dict[str, str] = {}
    if isinstance(value, dict):
        for key, val in value.items():
            if isinstance(key, str) and isinstance(val, str):
                k = key.strip()
                v = val.strip()
                if k and v:
                    result[k] = v
    return result


_HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


def _coerce_hex_color(value: Any, default: str) -> str:
    if isinstance(value, str):
        cleaned = value.strip()
        if _HEX_COLOR_RE.match(cleaned):
            return cleaned.upper()
    return default


def _coerce_int_range(value: Any, default: int, minimum: int, maximum: int) -> int:
    try:
        if isinstance(value, bool):
            return default
        num = int(round(float(value)))
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, num))


def _coerce_free_layout(value: Any) -> dict[str, dict[str, float]]:
    """Valida y acota los rectángulos normalizados (0..1) del lienzo libre."""
    layout = copy.deepcopy(DEFAULT_FREE_LAYOUT)
    if not isinstance(value, dict):
        return layout
    for panel_key, default_rect in DEFAULT_FREE_LAYOUT.items():
        raw_rect = value.get(panel_key)
        if not isinstance(raw_rect, dict):
            continue
        try:
            w = float(raw_rect.get("w", default_rect["w"]))
            h = float(raw_rect.get("h", default_rect["h"]))
            x = float(raw_rect.get("x", default_rect["x"]))
            y = float(raw_rect.get("y", default_rect["y"]))
        except (TypeError, ValueError):
            continue
        w = max(0.12, min(1.0, w))
        h = max(0.06, min(1.0, h))
        x = max(0.0, min(1.0 - w, x))
        y = max(0.0, min(1.0 - h, y))
        layout[panel_key] = {
            "x": round(x, 4),
            "y": round(y, 4),
            "w": round(w, 4),
            "h": round(h, 4),
        }
    return layout


def _coerce_ui_customization(value: Any) -> dict[str, Any]:
    """Valida y normaliza la configuración visual editable por el usuario."""
    result = default_ui_customization()
    if not isinstance(value, dict):
        return result

    preset = value.get("theme_preset")
    if isinstance(preset, str) and preset.strip():
        result["theme_preset"] = preset.strip().lower()

    raw_colors = value.get("colors")
    if isinstance(raw_colors, dict):
        merged_colors = dict(DEFAULT_UI_COLORS)
        for key, default_hex in DEFAULT_UI_COLORS.items():
            if key in raw_colors:
                merged_colors[key] = _coerce_hex_color(raw_colors[key], default_hex)
        result["colors"] = merged_colors

    result["font_scale"] = _coerce_int_range(value.get("font_scale"), 0, -2, 4)
    result["corner_radius"] = _coerce_int_range(value.get("corner_radius"), 10, 0, 18)

    raw_side = value.get("sidebar_side")
    if isinstance(raw_side, str) and raw_side.strip().lower() in {"left", "right", "hidden"}:
        result["sidebar_side"] = raw_side.strip().lower()

    result["sidebar_width"] = _coerce_int_range(value.get("sidebar_width"), 304, 240, 400)
    result["orb_size"] = _coerce_int_range(value.get("orb_size"), 142, 96, 200)

    raw_orb_style = value.get("orb_style")
    if isinstance(raw_orb_style, str):
        cleaned_orb_style = raw_orb_style.strip().lower()
        if cleaned_orb_style in VALID_ORB_STYLES:
            result["orb_style"] = cleaned_orb_style

    if isinstance(value.get("header_subtitle"), str):
        subtitle = value["header_subtitle"].strip()
        result["header_subtitle"] = subtitle[:48]

    for bool_key in (
        "show_header_pills",
        "show_hud_panel",
        "show_hud_metrics",
        "show_summary_card",
        "show_quick_strip",
        "show_wake_hint",
    ):
        result[bool_key] = _coerce_bool(value.get(bool_key), result[bool_key])

    raw_order = value.get("chat_blocks_order")
    if isinstance(raw_order, list):
        valid_order: list[str] = []
        for item in raw_order:
            if isinstance(item, str) and item in DEFAULT_CHAT_BLOCKS_ORDER and item not in valid_order:
                valid_order.append(item)
        for item in DEFAULT_CHAT_BLOCKS_ORDER:
            if item not in valid_order:
                valid_order.append(item)
        result["chat_blocks_order"] = valid_order

    raw_actions = value.get("quick_actions")
    if isinstance(raw_actions, list):
        cleaned_actions: list[dict[str, str]] = []
        for item in raw_actions:
            if not isinstance(item, dict):
                continue
            label = str(item.get("label") or "").strip()
            command = str(item.get("command") or "").strip()
            if label and command:
                cleaned_actions.append({"label": label[:32], "command": command[:240]})
        result["quick_actions"] = cleaned_actions

    raw_mode = value.get("layout_mode")
    if isinstance(raw_mode, str) and raw_mode.strip().lower() in {"auto", "free"}:
        result["layout_mode"] = raw_mode.strip().lower()

    result["snap_to_grid"] = _coerce_bool(value.get("snap_to_grid"), result["snap_to_grid"])
    result["free_layout"] = _coerce_free_layout(value.get("free_layout"))

    return result


def load_config(path: Path | str | None = None) -> AssistantConfig:
    """Carga la configuración desde JSON completando campos faltantes con defaults."""
    config_path = _resolve_path(path)
    defaults = AssistantConfig()

    if not config_path.exists():
        return defaults

    try:
        raw_text = config_path.read_text(encoding="utf-8-sig")
        data = json.loads(raw_text)
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return defaults

    if not isinstance(data, dict):
        return defaults

    raw_provider = data.get("ai_provider")
    if isinstance(raw_provider, str) and raw_provider.strip().lower() in AI_PROVIDERS:
        ai_provider = raw_provider.strip().lower()
    else:
        ai_provider = "groq"

    provider_info = get_ai_provider_info(ai_provider)
    has_provider_in_file = isinstance(raw_provider, str) and bool(raw_provider.strip())

    if has_provider_in_file:
        ai_model = normalize_ai_model(ai_provider, _coerce_str(data.get("ai_model"), provider_info["default_model"]))
        ai_base_url = _coerce_str(data.get("ai_base_url"), provider_info["base_url"])
    else:
        ai_model = provider_info["default_model"]
        ai_base_url = provider_info["base_url"]

    config_dir = config_path.parent
    raw_profiles = data.get("voice_profiles", [])
    resolved_profiles: list[dict[str, str]] = []
    if isinstance(raw_profiles, list):
        for item in raw_profiles:
            if not isinstance(item, dict):
                continue
            cleaned_profile = {
                str(k): ("" if v is None else str(v))
                for k, v in item.items()
                if isinstance(k, str)
            }
            if cleaned_profile.get("audio"):
                cleaned_profile["audio"] = resolve_voice_audio_path(
                    cleaned_profile["audio"], config_dir
                )
            resolved_profiles.append(cleaned_profile)

    return AssistantConfig(
        assistant_name=_coerce_str(data.get("assistant_name"), defaults.assistant_name),
        wake_words=_coerce_wake_words(data.get("wake_words")),
        language=_coerce_str(data.get("language"), defaults.language),
        preferred_browser=_coerce_str(
            data.get("preferred_browser"), defaults.preferred_browser
        ),
        tts_engine=_coerce_str(data.get("tts_engine"), defaults.tts_engine),
        tts_voice=_coerce_str(data.get("tts_voice"), defaults.tts_voice),
        stt_engine=_coerce_str(data.get("stt_engine"), defaults.stt_engine),
        local_stt_backend=_coerce_str(
            data.get("local_stt_backend"), defaults.local_stt_backend
        ),
        local_stt_model=_coerce_str(
            data.get("local_stt_model"), defaults.local_stt_model
        ),
        local_stt_model_path=_coerce_optional_str(
            data.get("local_stt_model_path"), defaults.local_stt_model_path
        ),
        local_stt_binary_path=_coerce_optional_str(
            data.get("local_stt_binary_path"), defaults.local_stt_binary_path
        ),
        streaming_tts_enabled=_coerce_bool(
            data.get("streaming_tts_enabled"), defaults.streaming_tts_enabled
        ),
        minimize_to_tray=_coerce_bool(
            data.get("minimize_to_tray"), defaults.minimize_to_tray
        ),
        global_hotkey=_coerce_str(
            data.get("global_hotkey"), defaults.global_hotkey
        ),
        check_updates_on_startup=_coerce_bool(
            data.get("check_updates_on_startup"), defaults.check_updates_on_startup
        ),
        weather_city=_coerce_optional_str(
            data.get("weather_city"), defaults.weather_city
        ),
        microphone_device=int(data.get("microphone_device", defaults.microphone_device))
        if str(data.get("microphone_device", defaults.microphone_device)).lstrip("-").isdigit()
        else defaults.microphone_device,
        microphone_sensitivity=_coerce_str(data.get("microphone_sensitivity"), defaults.microphone_sensitivity),
        permissions=_coerce_permissions(data.get("permissions")),
        custom_app_aliases=_coerce_str_dict(data.get("custom_app_aliases")),
        custom_sites=_coerce_str_dict(data.get("custom_sites")),
        custom_folder_aliases=_coerce_str_dict(data.get("custom_folder_aliases")),
        local_voice_audio=resolve_voice_audio_path(
            _coerce_optional_str(data.get("local_voice_audio")), config_dir
        ),
        local_voice_transcript=_coerce_optional_str(data.get("local_voice_transcript")),
        voice_profile_name=_coerce_optional_str(data.get("voice_profile_name")),
        voice_style=_coerce_optional_str(data.get("voice_style")),
        voice_profiles=resolved_profiles,
        elevenlabs_api_key=_coerce_optional_str(data.get("elevenlabs_api_key")),
        elevenlabs_voice_id=_coerce_optional_str(data.get("elevenlabs_voice_id")),
        fish_api_key=_coerce_optional_str(data.get("fish_api_key")),
        ai_provider=ai_provider,
        ai_api_key=_coerce_optional_str(data.get("ai_api_key"), defaults.ai_api_key),
        ai_model=ai_model,
        ai_base_url=ai_base_url,
        deepseek_api_key=_coerce_optional_str(
            data.get("deepseek_api_key"), defaults.deepseek_api_key
        ),
        deepseek_base_url=_coerce_str(
            data.get("deepseek_base_url"), defaults.deepseek_base_url
        ),
        deepseek_model=_coerce_str(
            data.get("deepseek_model"), defaults.deepseek_model
        ),
        ai_enabled=_coerce_bool(data.get("ai_enabled"), defaults.ai_enabled),
        gemini_api_key=_coerce_optional_str(
            data.get("gemini_api_key"), defaults.gemini_api_key
        ),
        greet_on_startup=_coerce_bool(
            data.get("greet_on_startup"), defaults.greet_on_startup
        ),
        local_model_path=resolve_local_model_path(
            _coerce_optional_str(data.get("local_model_path"), defaults.local_model_path),
            config_dir,
        ),
        ui_customization=_coerce_ui_customization(data.get("ui_customization")),
    )


def save_config(config: AssistantConfig, path: Path | str | None = None) -> Path:
    """Guarda la configuración en formato JSON UTF-8 y devuelve la ruta escrita."""
    config_path = _resolve_path(path)
    config_path.parent.mkdir(parents=True, exist_ok=True)

    payload = config.to_dict()
    serialized = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=config_path.parent,
            prefix=f".{config_path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temp_file:
            temp_file.write(serialized)
            temp_file.flush()
            os.fsync(temp_file.fileno())
            temp_path = Path(temp_file.name)
        os.replace(temp_path, config_path)
    finally:
        if temp_path is not None and temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass
    return config_path
