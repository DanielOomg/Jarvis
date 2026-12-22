"""Interfaz gráfica moderna en tema oscuro para el asistente de voz Jarvis."""

from __future__ import annotations

import base64
import copy
import inspect
import math
import os
import json
import re
import sys
import threading
import time
import tkinter as tk
import webbrowser
import urllib.request
import urllib.error
from collections import deque
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import Any, Callable

from asistente_voz.app_launcher import AppLauncher
from asistente_voz.brain import CommandBrain
from asistente_voz.browser_controller import BrowserController
from asistente_voz.config import (
    AI_PROVIDERS,
    DEFAULT_CHAT_BLOCKS_ORDER,
    DEFAULT_CONFIG_PATH,
    DEFAULT_FREE_LAYOUT,
    DEFAULT_PERMISSIONS,
    AssistantConfig,
    default_ui_customization,
    get_ai_provider_info,
    load_config,
    save_config,
)
from asistente_voz.deepseek_client import CloudAIClient, DeepSeekClient
from asistente_voz.file_manager import FileManager
try:
    from asistente_voz.local_llm import (
        is_local_gguf_runtime_available as _imported_is_local_gguf_runtime_available,
    )
except Exception:
    _imported_is_local_gguf_runtime_available = None
try:
    from asistente_voz.local_llm import (
        shutdown_local_llm_runtime as _imported_shutdown_local_llm_runtime,
    )
except Exception:
    _imported_shutdown_local_llm_runtime = None
from asistente_voz.memory_store import JarvisMemoryStore
from asistente_voz.models import ActionResult
from asistente_voz.system_controller import SystemController
from asistente_voz.ui_automation import WindowInteractor
from asistente_voz.voice_stt import VoiceListener
from asistente_voz.voice_tts import VoiceSpeaker
from asistente_voz.voice_elevenlabs import create_voice_clone, test_api_key
from asistente_voz import voice_fish
from asistente_voz.automation_hub import (
    AutomationHub,
    ScheduledTask,
    SkillItem,
    TaskScheduler,
)
from asistente_voz.ui_modern import (
    BASE_MODERN_COLORS,
    MODERN_COLORS,
    PIL_AVAILABLE,
    ChatBubbleCard,
    HudFrame,
    HudTelemetryPanel,
    RoundedButton,
    RoundedInputBar,
    RoundedPill,
    SmoothNeonOrb,
    SmoothNeonToggle,
    VoiceCard,
    apply_windows_dark_chrome,
    draw_vector_icon,
    enable_windows_dpi_awareness,
    resolve_ui_font,
)
from asistente_voz.ui_editor import (
    CHAT_BLOCK_LABELS,
    PANEL_LABELS,
    FreeformPanelController,
    UIEditorPanel,
    apply_palette_to_tree,
    capture_theme_roles,
    derive_palette,
)
from asistente_voz.tray_hud import (
    DEFAULT_HOTKEY,
    FloatingMiniHUD,
    GlobalHotkeyManager,
    SystemTrayManager,
)

# Paleta oscura moderna refinada
COLORS: dict[str, str] = dict(MODERN_COLORS)

FONT_UI = "Segoe UI"
FONT_MONO = "Consolas"

_USER_NAME_KV_RE = re.compile(
    r"^\s*[-*•]?\s*\*{0,2}(?:nombre|name|ll[aá]mame|usuario)\*{0,2}\s*[:=]\s*(.+?)\s*$",
    flags=re.IGNORECASE,
)
_USER_NAME_PHRASE_RE = re.compile(
    r"^\s*[-*•]?\s*(?:me\s+llamo|mi\s+nombre\s+es)\s+(.+?)\s*$",
    flags=re.IGNORECASE,
)

BROWSER_LABELS: dict[str, str] = {
    "opera_gx": "Opera GX",
    "chrome": "Google Chrome",
    "edge": "Microsoft Edge",
    "brave": "Brave",
    "firefox": "Mozilla Firefox",
    "default": "Predeterminado del sistema",
}

BROWSER_LABEL_TO_KEY: dict[str, str] = {v: k for k, v in BROWSER_LABELS.items()}

TTS_ENGINE_LABELS: dict[str, str] = {
    "auto": "Automático (Edge Neural / Windows SAPI)",
    "edge": "Edge Neural (online, voz natural)",
    "local_clone": "Clonación local (experimental, puede bloquearla Windows)",
    "elevenlabs": "ElevenLabs (clonación en la nube, API)",
    "fish_free": "Fish Audio gratis (clonación por audio, API)",
    "sapi": "Windows SAPI (offline integrado)",
    "pyttsx3": "pyttsx3 (offline)",
    "off": "Desactivado (solo texto)",
}

TTS_LABEL_TO_KEY: dict[str, str] = {v: k for k, v in TTS_ENGINE_LABELS.items()}

STT_ENGINE_LABELS: dict[str, str] = {
    "google": "Google STT (online)",
    "local": "Whisper Local (100% offline)",
    "auto": "Automático (Local → Google)",
}

STT_LABEL_TO_KEY: dict[str, str] = {v: k for k, v in STT_ENGINE_LABELS.items()}

AI_PROVIDER_LABELS: dict[str, str] = {
    key: str(info["label"]) for key, info in AI_PROVIDERS.items()
}

AI_LABEL_TO_PROVIDER: dict[str, str] = {
    label: key for key, label in AI_PROVIDER_LABELS.items()
}

AI_PROVIDER_SHORT_NAMES: dict[str, str] = {
    "local": "Local",
    "ollama": "Ollama",
    "local_server": "Servidor Local",
    "groq": "Groq",
    "openrouter": "OpenRouter",
    "gemini": "Gemini",
    "deepseek": "DeepSeek",
}

LANGUAGE_OPTIONS: list[str] = [
    "es-ES",
    "es-MX",
    "es-AR",
    "es-CO",
    "es-CL",
    "es-PE",
    "es-US",
]

MIC_SENSITIVITY_LABELS = {
    "normal": "Normal",
    "alta": "Alta",
    "muy_alta": "Muy alta",
}

PERMISSION_META: list[tuple[str, str, str]] = [
    (
        "open_apps",
        "Abrir aplicaciones",
        "Permite iniciar programas, juegos (como Minecraft) y apps de Windows.",
    ),
    (
        "close_apps",
        "Cerrar aplicaciones",
        "Permite cerrar aplicaciones abiertas (protege procesos críticos del sistema).",
    ),
    (
        "files_and_folders",
        "Carpetas y mover archivos",
        "Permite abrir carpetas (AppData, Descargas, discos) y mover carpetas o archivos.",
    ),
    (
        "browser_navigation",
        "Navegación web",
        "Permite abrir Opera GX u otro navegador, visitar URLs, abrir links y hacer scroll.",
    ),
    (
        "web_search",
        "Búsqueda en internet",
        "Permite buscar en Google, YouTube, Wikipedia y otros buscadores.",
    ),
    (
        "chat_and_messaging",
        "Chats, panel lateral y mensajes",
        "Permite abrir WhatsApp/Discord/Instagram en Opera GX, entrar a chats y enviar mensajes.",
    ),
    (
        "camera_control",
        "Cámara: fotos y video",
        "Permite abrir la Cámara de Windows, tomar fotos y grabar o detener video.",
    ),
    (
        "system_controls",
        "Controles del sistema",
        "Permite ajustar volumen, controlar multimedia y consultar hora/fecha.",
    ),
    (
        "screen_vision",
        "Ver y analizar mi pantalla",
        "Permite capturar tu pantalla y analizarla con tu IA configurada cuando lo solicites.",
    ),
]

ORB_STATE_TEXT: dict[str, tuple[str, str]] = {
    "idle": ("En espera", COLORS["cyan"]),
    "listening": ("Escuchando...", COLORS["success"]),
    "processing": ("Procesando...", COLORS["violet"]),
    "speaking": ("Hablando...", COLORS["cyan_hover"]),
}


def _enable_windows_dpi_awareness() -> None:
    """Mejora la nitidez de texto y canvas en pantallas Windows HiDPI."""
    enable_windows_dpi_awareness()


def is_local_gguf_runtime_available() -> bool:
    """Comprueba de forma segura si hay motor GGUF local integrado (llama-server o llama-cpp)."""
    try:
        import asistente_voz.local_llm as _local_llm

        runtime_fn = getattr(_local_llm, "is_local_gguf_runtime_available", None)
        if callable(runtime_fn):
            return bool(runtime_fn())
        if callable(_imported_is_local_gguf_runtime_available):
            return bool(_imported_is_local_gguf_runtime_available())
        legacy_fn = getattr(_local_llm, "is_llama_cpp_available", None)
        if callable(legacy_fn):
            return bool(legacy_fn())
    except Exception:
        pass
    return False


def shutdown_local_llm_runtime() -> None:
    """Detiene de forma segura el motor GGUF local (llama-server) al cerrar Jarvis."""
    try:
        import asistente_voz.local_llm as _local_llm

        shutdown_fn = getattr(_local_llm, "shutdown_local_llm_runtime", None)
        if callable(shutdown_fn):
            shutdown_fn()
            return
        if callable(_imported_shutdown_local_llm_runtime):
            _imported_shutdown_local_llm_runtime()
    except Exception:
        pass


def _accepts_kwarg(callable_obj: Any, param_name: str) -> bool:
    """Comprueba si una función o constructor acepta un parámetro con nombre dado."""
    try:
        sig = inspect.signature(callable_obj)
    except (TypeError, ValueError):
        return False
    for param in sig.parameters.values():
        if param.name == param_name or param.kind == inspect.Parameter.VAR_KEYWORD:
            return True
    return False


NeonToggle = SmoothNeonToggle
NeonOrb = SmoothNeonOrb


class AssistantApp:
    """Aplicación principal de escritorio en Tkinter para el asistente de voz."""

    def __init__(
        self,
        root: tk.Tk,
        config: AssistantConfig | None = None,
        config_path: Path | str | None = None,
        app_launcher: AppLauncher | None = None,
        browser_controller: BrowserController | None = None,
        system_controller: SystemController | None = None,
        file_manager: FileManager | None = None,
        ui_automation: WindowInteractor | None = None,
        deepseek_client: DeepSeekClient | None = None,
        memory_store: JarvisMemoryStore | None = None,
        brain: CommandBrain | None = None,
        voice_speaker: VoiceSpeaker | None = None,
        voice_listener: VoiceListener | None = None,
        auto_bootstrap: bool = True,
    ) -> None:
        self.root = root
        self.config_path = Path(config_path) if config_path else DEFAULT_CONFIG_PATH
        self.config = config if config is not None else load_config(self.config_path)

        # Controladores compartidos
        self.browser_controller = browser_controller or BrowserController(self.config)
        if app_launcher is not None:
            self.app_launcher = app_launcher
        elif _accepts_kwarg(AppLauncher.__init__, "browser_controller"):
            self.app_launcher = AppLauncher(
                self.config, browser_controller=self.browser_controller
            )
        else:
            self.app_launcher = AppLauncher(self.config)
        self.system_controller = system_controller or SystemController(self.config)
        self.file_manager = file_manager or FileManager(self.config)
        self.ui_automation = ui_automation or WindowInteractor(self.config)
        self.deepseek_client = deepseek_client or CloudAIClient(self.config)
        self.ai_client = self.deepseek_client

        if memory_store is not None:
            self.memory_store = memory_store
        elif brain is not None and getattr(brain, "memory_store", None) is not None:
            self.memory_store = brain.memory_store
        else:
            self.memory_store = JarvisMemoryStore(self.config_path.parent)

        if brain is not None:
            self.brain = brain
        else:
            brain_kwargs: dict[str, Any] = {
                "app_launcher": self.app_launcher,
                "browser_controller": self.browser_controller,
                "system_controller": self.system_controller,
                "file_manager": self.file_manager,
                "ui_automation": self.ui_automation,
                "deepseek_client": self.deepseek_client,
                "config_path": self.config_path,
            }
            if _accepts_kwarg(CommandBrain.__init__, "memory_store"):
                brain_kwargs["memory_store"] = self.memory_store
            self.brain = CommandBrain(self.config, **brain_kwargs)
        self.automation_hub = getattr(self.brain, "automation_hub", None) or AutomationHub(
            self.memory_store.base_dir
        )
        self.task_scheduler = TaskScheduler(
            self.automation_hub.tasks,
            on_trigger=self._on_scheduled_task_triggered,
            interval_s=15.0,
        )
        self.speaker = voice_speaker or VoiceSpeaker(self.config)
        self.voice_speaker = self.speaker  # Alias retrocompatible
        self.voice_listener = voice_listener or self._create_voice_listener()
        self.listener = self.voice_listener

        # Estado de ejecución
        self._closing = False
        self._response_active = False
        self._pending_commands: deque[tuple[str, bool]] = deque()
        self._presentation: dict[str, Any] | None = None
        self._presentation_id = 0
        self._voice_test_seq = 0
        self._save_done = threading.Event()
        self._save_done.set()
        self._listening_once = False
        self._wake_active = False
        self._muted = self.config.tts_engine == "off"
        self._current_tab = "chat"
        self._detected_browsers: dict[str, str] = {}
        self._all_apps: list[str] = []
        self._placeholder_active = False
        self._scroll_canvases: list[tk.Canvas] = []
        self._scroll_wheel_bound = False
        self._startup_greeting_text = ""
        self._greeting_timer_id: str | None = None
        self._downloading_local_model = False
        self._local_download_cancel: threading.Event | None = None

        # Variables Tkinter de cabecera y estado
        if not isinstance(getattr(self.config, "ui_customization", None), dict):
            self.config.ui_customization = default_ui_customization()
        self._editor_mode = False
        self._editor_snapshot: dict[str, Any] | None = None
        self._editor_panel: UIEditorPanel | None = None
        self._header_subtitle_var = tk.StringVar(
            value=str(self.config.ui_customization.get("header_subtitle", "ASISTENTE · WINDOWS"))
        )
        self._editor_coords_var = tk.StringVar(
            value="Arrastra cualquier panel desde su barra superior (⋮⋮) o estira sus bordes"
        )
        self._selected_panel_key = "history"
        self._panel_controllers: dict[str, FreeformPanelController] = {}
        self._chat_blocks: dict[str, tk.Widget] = {}
        self._block_edit_bars: dict[str, tk.Frame] = {}
        self._base_hex_to_role: dict[str, str] = {}
        self._skip_theme_widgets: set[tk.Misc] = set()

        self.header_name_var = tk.StringVar(value=self.config.assistant_name)
        self.ai_pill_var = tk.StringVar(value="")
        self.browser_pill_var = tk.StringVar(
            value=f"Navegador: {self._browser_display_name(self.config.preferred_browser)}"
        )
        self.mic_pill_var = tk.StringVar(value="Micrófono: Verificando...")
        self.state_label_var = tk.StringVar(value="En espera")
        self.substatus_var = tk.StringVar(value='Pulsa Espacio o "Hablar"')
        self.wake_hint_var = tk.StringVar(value=self._format_wake_hint())

        # Variables de configuración e IA en la nube (multi-proveedor)
        self.name_var = tk.StringVar(value=self.config.assistant_name)
        self.wake_words_var = tk.StringVar(value=", ".join(self.config.wake_words))
        self.language_var = tk.StringVar(value=self.config.language)

        initial_provider = self.ai_client.get_active_provider()
        initial_info = get_ai_provider_info(initial_provider)
        self._initializing_ai_form = True
        self._current_signup_url = str(initial_info["signup_url"])
        self.ai_provider_var = tk.StringVar(
            value=(
                AI_PROVIDER_LABELS.get(initial_provider)
                or AI_PROVIDER_LABELS.get("local")
                or AI_PROVIDER_LABELS.get("groq", "")
            )
        )
        self.ai_api_key_var = tk.StringVar(
            value=self._resolve_initial_config_key(initial_provider)
        )
        self.ai_model_var = tk.StringVar(value=self.ai_client.get_active_model())
        self.ai_base_url_var = tk.StringVar(value=self.ai_client.get_base_url())
        self.local_model_path_var = tk.StringVar(
            value=str(getattr(self.config, "local_model_path", "") or "")
        )
        self.ai_provider_note_var = tk.StringVar(value="")
        self.ai_status_var = tk.StringVar(value="")

        self.browser_var = tk.StringVar(
            value=self._browser_display_name(self.config.preferred_browser)
        )
        self.tts_engine_var = tk.StringVar(
            value=TTS_ENGINE_LABELS.get(
                self.config.tts_engine, TTS_ENGINE_LABELS["auto"]
            )
        )
        self.tts_voice_var = tk.StringVar(value=self._voice_choice_for_config())
        self.voice_profile_name_var = tk.StringVar(value=self.config.voice_profile_name)
        self.voice_profile_choice_var = tk.StringVar(value="")
        self._profile_choice_indices: dict[str, int] = {}
        self.elevenlabs_api_key_var = tk.StringVar(value=self.config.elevenlabs_api_key)
        self.fish_api_key_var = tk.StringVar(value=self.config.fish_api_key)
        self.fish_status_var = tk.StringVar(value="")
        self.elevenlabs_status_var = tk.StringVar(value="")
        self.gemini_voice_status_var = tk.StringVar(value="")
        self.settings_feedback_var = tk.StringVar(value="")
        self.detected_browsers_var = tk.StringVar(value="Detectando navegadores...")
        self.tts_engines_info_var = tk.StringVar(
            value="Motores disponibles: verificando..."
        )
        self.stt_status_info_var = tk.StringVar(
            value="Verificando estado del micrófono..."
        )
        self.microphone_var = tk.StringVar(value="Predeterminado de Windows")
        self._microphone_choice_map: dict[str, int] = {"Predeterminado de Windows": -1}
        self.mic_sensitivity_var = tk.StringVar(value=MIC_SENSITIVITY_LABELS.get(self.config.microphone_sensitivity, "Alta"))
        self.mic_level_var = tk.DoubleVar(value=0)
        self.mic_test_status_var = tk.StringVar(value="")
        self._mic_test_running = False

        # Variables de apps, carpetas y favoritos
        self.app_filter_var = tk.StringVar(value="")
        self.app_count_var = tk.StringVar(value="Cargando aplicaciones...")
        self.alias_name_var = tk.StringVar(value="")
        self.alias_target_var = tk.StringVar(value="")
        self.folder_alias_var = tk.StringVar(value="")
        self.folder_path_var = tk.StringVar(value="")
        self.site_name_var = tk.StringVar(value="")
        self.site_url_var = tk.StringVar(value="")
        self.memory_paths_var = tk.StringVar(value="")
        self.memory_counts_var = tk.StringVar(value="")
        self.memory_light_var = tk.StringVar(value="")
        self.memory_trigger_var = tk.StringVar(value="")
        self.memory_command_var = tk.StringVar(value="")
        self.memory_fact_var = tk.StringVar(value="")
        self._memory_items: list[tuple[str, Any]] = []

        self._permission_toggles: dict[str, NeonToggle] = {}
        self._tab_buttons: dict[str, tk.Button] = {}
        self._tab_indicators: dict[str, tk.Frame] = {}
        self._tab_frames: dict[str, tk.Frame] = {}
        self._hud_timer_id: str | None = None
        self._voice_cards: list[VoiceCard] = []
        self._voice_card_values: list[str] = []

        # Variables de Rutinas, Perfil USER.md y Tareas Programadas
        self.clock_var = tk.StringVar(value=datetime.now().strftime("%H:%M:%S"))
        self.daily_summary_var = tk.StringVar(value="Cargando resumen del día...")
        self.profile_save_status_var = tk.StringVar(value="")
        self.new_skill_name_var = tk.StringVar(value="")
        self.new_skill_triggers_var = tk.StringVar(value="")
        self.new_skill_steps_var = tk.StringVar(value="")
        self.skill_feedback_var = tk.StringVar(value="")
        self.new_task_time_var = tk.StringVar(value="09:00")
        self.new_task_name_var = tk.StringVar(value="")
        self.new_task_cmd_var = tk.StringVar(value="")
        self.task_feedback_var = tk.StringVar(value="")

        # Variables de escritorio, STT local, streaming TTS y actualizaciones
        self.stt_engine_var = tk.StringVar(
            value=STT_ENGINE_LABELS.get(
                str(getattr(self.config, "stt_engine", "google") or "google"),
                STT_ENGINE_LABELS["google"],
            )
        )
        self.global_hotkey_var = tk.StringVar(
            value=str(getattr(self.config, "global_hotkey", DEFAULT_HOTKEY) or DEFAULT_HOTKEY)
        )
        self.update_status_var = tk.StringVar(value="")
        self._checking_updates = False
        self._latest_update_info: Any = None
        self._force_quit = False
        self._desktop_integrations_enabled = bool(auto_bootstrap)

        # Restablece la paleta global a sus valores base antes de construir y capturar roles
        MODERN_COLORS.clear()
        MODERN_COLORS.update(BASE_MODERN_COLORS)
        COLORS.clear()
        COLORS.update(BASE_MODERN_COLORS)

        self._configure_window()
        self._configure_styles()
        self._build_ui()
        self._bind_combo_mousewheel_handlers()
        capture_theme_roles(self.root, BASE_MODERN_COLORS)
        self._apply_ui_customization(save=False)
        self._initializing_ai_form = False
        self._sync_ai_provider_metadata(reset_model_and_url=False)
        self.ai_provider_var.trace_add("write", lambda *_: self._on_ai_provider_changed())
        self.tts_voice_var.trace_add("write", lambda *_: self._sync_voice_cards_selection())
        self._refresh_ai_status_indicators()
        self._refresh_automation_views()
        self._bind_shortcuts()
        self._append_system_welcome()
        self._schedule_hud_metrics()
        self.task_scheduler.start()

        # Bandeja del sistema, atajo global, Mini-HUD flotante y callbacks de brain
        self.mini_hud = FloatingMiniHUD(
            self.root,
            on_send_text=self._on_mini_hud_send,
            on_toggle_mic=self._on_mini_hud_mic,
            on_open_main=self._show_main_window,
            colors=COLORS,
        )
        self.tray_manager = SystemTrayManager(
            tooltip=f"{self.config.assistant_name or 'Jarvis'} - Asistente de Voz",
            on_toggle_window=self._toggle_main_window,
            on_speak_now=self._on_tray_speak_now,
            on_toggle_hud=self._toggle_mini_hud,
            on_exit=self.quit_app,
            dispatch=lambda fn: self._ui_call(fn),
            enabled=self._desktop_integrations_enabled,
        )
        self.hotkey_manager = self._create_hotkey_manager(
            enabled=self._desktop_integrations_enabled
        )
        self._attach_brain_callbacks()

        if auto_bootstrap:
            self._start_desktop_integrations()
            self._bootstrap_async()

    def _resolve_initial_config_key(self, provider: str) -> str:
        direct = (getattr(self.config, "ai_api_key", "") or "").strip()
        if direct:
            return direct
        if provider == "deepseek":
            return (getattr(self.config, "deepseek_api_key", "") or "").strip()
        if provider == "gemini":
            return (getattr(self.config, "gemini_api_key", "") or "").strip()
        return ""

    def _get_last_spoken_info(self) -> tuple[str, float]:
        return (
            str(getattr(self.speaker, "last_spoken_text", "") or ""),
            float(getattr(self.speaker, "last_spoken_end_time", 0.0) or 0.0),
        )

    def _create_voice_listener(self) -> VoiceListener:
        kwargs: dict[str, Any] = {}
        is_speaking_cb = getattr(self.speaker, "is_speaking", None)
        if callable(is_speaking_cb) and _accepts_kwarg(
            VoiceListener.__init__, "is_speaking"
        ):
            kwargs["is_speaking"] = is_speaking_cb
        if _accepts_kwarg(VoiceListener.__init__, "get_last_spoken"):
            kwargs["get_last_spoken"] = self._get_last_spoken_info
        return VoiceListener(self.config, **kwargs)

    # ------------------------------------------------------------------
    # Configuración de ventana y estilos ttk oscuros
    # ------------------------------------------------------------------
    def _configure_window(self) -> None:
        global FONT_UI
        FONT_UI = resolve_ui_font(self.root)
        self._update_window_title()
        self.root.configure(bg=COLORS["bg_main"])
        self.root.geometry("1180x780")
        self.root.minsize(960, 650)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        apply_windows_dark_chrome(
            self.root,
            caption_hex=COLORS["bg_header"],
            border_hex=COLORS["border"],
            text_hex=COLORS["text"],
        )

    def _configure_styles(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        style.configure(
            "Dark.TCombobox",
            fieldbackground=COLORS["bg_input"],
            background=COLORS["bg_hover"],
            foreground=COLORS["text"],
            arrowcolor=COLORS["cyan"],
            bordercolor=COLORS["border"],
            lightcolor=COLORS["border"],
            darkcolor=COLORS["border"],
            padding=6,
        )
        style.map(
            "Dark.TCombobox",
            fieldbackground=[("readonly", COLORS["bg_input"])],
            foreground=[("readonly", COLORS["text"])],
            selectbackground=[("readonly", COLORS["bg_input"])],
            selectforeground=[("readonly", COLORS["text"])],
        )
        style.configure(
            "Dark.TEntry",
            fieldbackground=COLORS["bg_input"],
            foreground=COLORS["text"],
            bordercolor=COLORS["border"],
            lightcolor=COLORS["border"],
            darkcolor=COLORS["border"],
            padding=6,
        )

        try:
            style.layout(
                "Dark.Vertical.TScrollbar",
                [
                    (
                        "Vertical.Scrollbar.trough",
                        {
                            "sticky": "ns",
                            "children": [
                                (
                                    "Vertical.Scrollbar.thumb",
                                    {"expand": "1", "sticky": "nswe"},
                                )
                            ],
                        },
                    )
                ],
            )
        except tk.TclError:
            pass
        style.configure(
            "Dark.Vertical.TScrollbar",
            background=COLORS["bg_hover"],
            troughcolor=COLORS["bg_card"],
            bordercolor=COLORS["bg_card"],
            lightcolor=COLORS["bg_card"],
            darkcolor=COLORS["bg_card"],
            arrowcolor=COLORS["text_muted"],
            gripcount=0,
            width=9,
            relief="flat",
        )
        style.map(
            "Dark.Vertical.TScrollbar",
            background=[("active", COLORS["cyan_dim"]), ("pressed", COLORS["cyan"])],
        )
        style.configure(
            "Dark.Horizontal.TProgressbar",
            troughcolor=COLORS["bg_input"],
            background=COLORS["cyan"],
            bordercolor=COLORS["border"],
            lightcolor=COLORS["cyan"],
            darkcolor=COLORS["cyan"],
            thickness=8,
        )

        self.root.option_add("*TCombobox*Listbox.background", COLORS["bg_input"])
        self.root.option_add("*TCombobox*Listbox.foreground", COLORS["text"])
        self.root.option_add("*TCombobox*Listbox.selectBackground", COLORS["cyan_dim"])
        self.root.option_add("*TCombobox*Listbox.selectForeground", COLORS["cyan"])

    def _placeholder_text(self) -> str:
        name = self.config.assistant_name or "Jarvis"
        return (
            f'Escríbele a {name}... ej: "abre Opera GX", "abre Minecraft", '
            '"abre AppData", "abre la cámara"'
        )

    def _update_window_title(self) -> None:
        self.root.title(f"{self.config.assistant_name} v4 — Asistente de Voz Personal")
        self.header_name_var.set(self.config.assistant_name)
        self.wake_hint_var.set(self._format_wake_hint())

    def _format_wake_hint(self) -> str:
        if self.config.wake_words:
            sample = ", ".join(f'"{w}"' for w in self.config.wake_words[:2])
            return f"Activación por voz: {sample}"
        return "Sin palabras clave configuradas"

    @staticmethod
    def _browser_display_name(key: str) -> str:
        return BROWSER_LABELS.get(key, key or "Predeterminado del sistema")

    def _bind_shortcuts(self) -> None:
        self.root.bind("<space>", self._on_space_key)
        self.root.bind("<Escape>", self._on_escape_key)

    # ------------------------------------------------------------------
    # Construcción de la interfaz gráfica
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        self._build_header()

        body = tk.Frame(self.root, bg=COLORS["bg_main"])
        body.pack(fill="both", expand=True, padx=14, pady=(12, 14))
        self._body = body

        # Banner superior visible solo mientras el Modo Editor está activo
        self._editor_banner = tk.Frame(
            body,
            bg=COLORS["cyan_dim"],
            highlightbackground=COLORS["cyan"],
            highlightthickness=1,
        )
        tk.Label(
            self._editor_banner,
            text="MODO EDITOR",
            bg=COLORS["cyan_dim"],
            fg=COLORS["cyan"],
            font=(FONT_UI, 8, "bold"),
            padx=10,
            pady=5,
        ).pack(side="left")
        tk.Label(
            self._editor_banner,
            textvariable=self._editor_coords_var,
            bg=COLORS["cyan_dim"],
            fg=COLORS["text"],
            font=(FONT_MONO, 8),
            padx=4,
            pady=5,
        ).pack(side="left")
        tk.Button(
            self._editor_banner,
            text="Salir",
            command=self._toggle_editor_mode,
            bg=COLORS["bg_input"],
            fg=COLORS["text"],
            relief="flat",
            bd=0,
            padx=8,
            pady=3,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        ).pack(side="right", padx=(4, 8), pady=3)
        tk.Button(
            self._editor_banner,
            text="Guardar",
            command=self._on_editor_save,
            bg=COLORS["cyan"],
            fg=COLORS["bg_main"],
            relief="flat",
            bd=0,
            padx=8,
            pady=3,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        ).pack(side="right", padx=4, pady=3)

        self._canvas_area = tk.Frame(body, bg=COLORS["bg_main"])
        self._canvas_area.pack(side="left", fill="both", expand=True)

        self._build_left_sidebar(self._canvas_area)

        self._workspace = tk.Frame(self._canvas_area, bg=COLORS["bg_main"])
        self._workspace.pack(side="left", fill="both", expand=True, padx=(14, 0))

        self._build_chat_tab(self._workspace)
        self._build_automation_tab(self._workspace)
        self._build_settings_tab(self._workspace)
        self._build_apps_tab(self._workspace)
        self._init_freeform_controllers()
        self._refresh_voice_profiles()
        self._switch_tab("chat")

    def _bind_combo_mousewheel_handlers(self) -> None:
        """Scroll the page over comboboxes without changing their selection."""
        pending = [self.root]
        while pending:
            widget = pending.pop()
            pending.extend(widget.winfo_children())
            if isinstance(widget, ttk.Combobox):
                for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                    widget.bind(sequence, self._on_scroll_mousewheel, add="+")

    def _build_header(self) -> None:
        tk.Frame(self.root, bg=COLORS["cyan_dim"], height=2).pack(fill="x", side="top")

        header = tk.Frame(self.root, bg=COLORS["bg_header"], height=64)
        header.pack(fill="x", side="top")
        header.pack_propagate(False)
        self._header_frame = header

        tk.Frame(self.root, bg=COLORS["border_light"], height=1).pack(fill="x", side="top")

        # Izquierda: Identidad dinámica con emblema vectorial antialias
        brand = tk.Frame(header, bg=COLORS["bg_header"])
        brand.pack(side="left", padx=(14, 8))

        self._brand_emblem_label: tk.Label | None = None
        emblem_img = draw_vector_icon("jarvis", 24, COLORS["cyan"])
        if emblem_img is not None and PIL_AVAILABLE:
            from PIL import ImageTk

            self._brand_photo = ImageTk.PhotoImage(emblem_img)
            self._brand_emblem_label = tk.Label(
                brand,
                image=self._brand_photo,
                bg=COLORS["bg_header"],
                bd=0,
            )
            self._brand_emblem_label.pack(side="left", padx=(0, 8))

        title_col = tk.Frame(brand, bg=COLORS["bg_header"])
        title_col.pack(side="left")

        tk.Label(
            title_col,
            textvariable=self.header_name_var,
            bg=COLORS["bg_header"],
            fg=COLORS["text"],
            font=(FONT_UI, 14, "bold"),
        ).pack(anchor="w")

        self._header_subtitle_label = tk.Label(
            title_col,
            textvariable=self._header_subtitle_var,
            bg=COLORS["bg_header"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 7, "bold"),
        )
        self._header_subtitle_label.pack(anchor="w")

        # Centro: Navegación de pestañas (ajustada para 960px sin desborde)
        nav = tk.Frame(header, bg=COLORS["bg_header"])
        nav.pack(side="left", padx=8, fill="y")

        tabs = [
            ("chat", "Conversación"),
            ("automation", "Rutinas y Perfil"),
            ("settings", "Ajustes e IA"),
            ("voice", "Voz"),
            ("apps", "Apps y rutas"),
        ]
        for key, label in tabs:
            tab_wrap = tk.Frame(nav, bg=COLORS["bg_header"])
            tab_wrap.pack(side="left", padx=1, fill="y")

            btn = tk.Button(
                tab_wrap,
                text=label,
                command=lambda k=key: self._switch_tab(k),
                bg=COLORS["bg_header"],
                fg=COLORS["text_sec"],
                activebackground=COLORS["bg_hover"],
                activeforeground=COLORS["cyan"],
                relief="flat",
                bd=0,
                padx=10,
                pady=6,
                font=(FONT_UI, 9, "bold"),
                cursor="hand2",
            )
            btn.pack(side="top", expand=True, fill="both", pady=(6, 0))

            indicator = tk.Frame(tab_wrap, bg=COLORS["bg_header"], height=3)
            indicator.pack(side="bottom", fill="x")

            btn.bind(
                "<Enter>",
                lambda _e, k=key, b=btn, ind=indicator: (
                    b.configure(bg=COLORS["bg_hover"], fg=COLORS["text"]),
                    ind.configure(bg=COLORS["border_light"]),
                )
                if self._current_tab != k
                else None,
            )
            btn.bind(
                "<Leave>",
                lambda _e, k=key, b=btn, ind=indicator: (
                    b.configure(bg=COLORS["bg_header"], fg=COLORS["text_sec"]),
                    ind.configure(bg=COLORS["bg_header"]),
                )
                if self._current_tab != k
                else None,
            )

            self._tab_buttons[key] = btn
            self._tab_indicators[key] = indicator

        # Derecha: Botón Modo Editor + píldoras de estado redondeadas antialias
        self._editor_btn = RoundedButton(
            header,
            text="Editar",
            command=self._toggle_editor_mode,
            bg=COLORS["bg_input"],
            fg=COLORS["cyan"],
            activebackground=COLORS["bg_hover"],
            activeforeground=COLORS["cyan_hover"],
            border_color=COLORS["border"],
            radius=8,
            padx=10,
            pady=5,
            font=(FONT_UI, 8, "bold"),
            icon="edit",
            icon_size=12,
            canvas_bg=COLORS["bg_header"],
        )
        self._editor_btn.pack(side="right", padx=(6, 14))

        pills = tk.Frame(header, bg=COLORS["bg_header"])
        pills.pack(side="right", padx=(4, 0))
        self._header_pills_frame = pills

        self._browser_pill = RoundedPill(
            pills,
            textvariable=self.browser_pill_var,
            bg=COLORS["cyan_dim"],
            fg=COLORS["cyan"],
            border_color=COLORS["border_light"],
            font=(FONT_UI, 8, "bold"),
            canvas_bg=COLORS["bg_header"],
        )
        self._browser_pill.pack(side="right", padx=(6, 0))

        self._ai_pill = RoundedPill(
            pills,
            textvariable=self.ai_pill_var,
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            border_color=COLORS["border"],
            font=(FONT_UI, 8, "bold"),
            canvas_bg=COLORS["bg_header"],
        )
        self._ai_pill.pack(side="right", padx=(6, 0))

        self._mic_pill = RoundedPill(
            pills,
            textvariable=self.mic_pill_var,
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            border_color=COLORS["border"],
            font=(FONT_UI, 8, "bold"),
            canvas_bg=COLORS["bg_header"],
        )
        self._mic_pill.pack(side="right")

    def _build_left_sidebar(self, parent: tk.Frame) -> None:
        sidebar = tk.Frame(
            parent,
            bg=COLORS["bg_card"],
            width=304,
            highlightbackground=COLORS["border_light"],
            highlightthickness=1,
        )
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)
        self._sidebar = sidebar
        tk.Frame(sidebar, bg=COLORS["cyan_dim"], height=2).pack(fill="x", side="top")
        self._block_edit_bars["sidebar"] = self._create_sidebar_edit_bar(sidebar)

        inner = tk.Frame(sidebar, bg=COLORS["bg_card"])
        inner.pack(fill="both", expand=True, padx=14, pady=12)
        self._sidebar_inner = inner

        # Panel HUD de telemetría (orbe 3D + onda de audio + estado + métricas)
        hud_kwargs: dict[str, Any] = {
            "state_label_var": self.state_label_var,
            "substatus_var": self.substatus_var,
            "on_orb_click": self._on_speak_click,
            "font_ui": FONT_UI,
            "font_mono": FONT_MONO,
            "orb_size": 142,
        }
        if _accepts_kwarg(HudTelemetryPanel.__init__, "orb_style"):
            ui_cfg = getattr(self.config, "ui_customization", None)
            hud_kwargs["orb_style"] = (
                str(ui_cfg.get("orb_style", "holo_sphere"))
                if isinstance(ui_cfg, dict)
                else "holo_sphere"
            )
        self.hud_panel = HudTelemetryPanel(inner, **hud_kwargs)
        self.hud_panel.pack(fill="x", pady=(0, 12))
        self.orb = self.hud_panel.orb
        self._state_label = self.hud_panel.state_label

        # Botón principal "Hablar"
        self.speak_btn = RoundedButton(
            inner,
            text="Hablar  (Espacio)",
            command=self._on_speak_click,
            bg=COLORS["cyan"],
            fg=COLORS["bg_main"],
            activebackground=COLORS["cyan_hover"],
            activeforeground=COLORS["bg_main"],
            border_color=COLORS["cyan"],
            radius=10,
            pady=10,
            font=(FONT_UI, 10, "bold"),
            icon="mic",
            icon_size=15,
            canvas_bg=COLORS["bg_card"],
        )
        self.speak_btn.pack(fill="x", pady=(0, 8))

        # Botón toggle "Escucha continua (palabra clave)"
        self.wake_btn = RoundedButton(
            inner,
            text="Escucha continua (palabra clave)",
            command=self._on_toggle_wake,
            bg=COLORS["bg_input"],
            fg=COLORS["text"],
            activebackground=COLORS["bg_hover"],
            activeforeground=COLORS["text"],
            border_color=COLORS["border"],
            radius=10,
            pady=8,
            font=(FONT_UI, 9, "bold"),
            icon="waves",
            icon_size=14,
            canvas_bg=COLORS["bg_card"],
        )
        self.wake_btn.pack(fill="x", pady=(0, 8))

        # Botón "Silenciar voz"
        self.mute_btn = RoundedButton(
            inner,
            text="Silenciar voz",
            command=self._on_toggle_mute,
            bg=COLORS["bg_input"],
            fg=COLORS["text_sec"],
            activebackground=COLORS["bg_hover"],
            activeforeground=COLORS["text"],
            border_color=COLORS["border"],
            radius=10,
            pady=8,
            font=(FONT_UI, 9, "bold"),
            icon="speaker",
            icon_size=14,
            canvas_bg=COLORS["bg_card"],
        )
        self.mute_btn.pack(fill="x")
        self._refresh_mute_button()

        self._wake_hint_label = tk.Label(
            inner,
            textvariable=self.wake_hint_var,
            bg=COLORS["bg_card"],
            fg=COLORS["text_muted"],
            font=(FONT_UI, 8),
            wraplength=268,
            justify="left",
        )
        self._wake_hint_label.pack(side="bottom", anchor="w", pady=(8, 0))

    # ------------------------------------------------------------------
    # Pestaña 1: Conversación
    # ------------------------------------------------------------------
    def _build_chat_tab(self, parent: tk.Frame) -> None:
        tab = tk.Frame(parent, bg=COLORS["bg_main"])
        self._tab_frames["chat"] = tab
        self._chat_tab = tab

        # Los 4 bloques de Conversación tienen como master _canvas_area para poder
        # usar pack(in_=tab) en modo automático o place(in_=_canvas_area) en modo libre.
        input_card = tk.Frame(
            self._canvas_area,
            bg=COLORS["bg_card"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
        )
        input_card.pack(in_=tab, side="bottom", fill="x", pady=(10, 0))
        self._chat_blocks["input"] = input_card
        self._block_edit_bars["input"] = self._create_block_edit_bar(input_card, "input", hideable=False)

        input_row = tk.Frame(input_card, bg=COLORS["bg_card"])
        input_row.pack(fill="x", padx=12, pady=10)

        self._input_bar = RoundedInputBar(
            input_row,
            bg=COLORS["bg_card"],
            inner_bg=COLORS["bg_input"],
            border_color=COLORS["border"],
            focus_color=COLORS["cyan"],
            radius=10,
        )
        self._input_bar.pack(side="left", fill="x", expand=True, padx=(0, 10))

        self.cmd_entry = tk.Entry(
            self._input_bar.inner,
            bg=COLORS["bg_input"],
            fg=COLORS["text"],
            insertbackground=COLORS["cyan"],
            relief="flat",
            bd=0,
            font=(FONT_UI, 10),
            highlightthickness=0,
        )
        self.cmd_entry.pack(fill="both", expand=True, ipady=4)
        self.cmd_entry.bind("<Return>", self._on_send_entry)
        self.cmd_entry.bind("<FocusIn>", self._on_entry_focus_in)
        self.cmd_entry.bind("<FocusOut>", self._on_entry_focus_out)
        self._set_entry_placeholder()

        self.send_btn = RoundedButton(
            input_row,
            text="Enviar",
            command=self._on_send_entry,
            bg=COLORS["cyan"],
            fg=COLORS["bg_main"],
            activebackground=COLORS["cyan_hover"],
            activeforeground=COLORS["bg_main"],
            border_color=COLORS["cyan"],
            radius=10,
            padx=18,
            pady=9,
            font=(FONT_UI, 10, "bold"),
            icon="send",
            icon_size=13,
            canvas_bg=COLORS["bg_card"],
        )
        self.send_btn.pack(side="right")

        # Tira horizontal compacta de chips rápidos justo encima del Command Dock
        quick_strip_wrap = tk.Frame(self._canvas_area, bg=COLORS["bg_main"])
        quick_strip_wrap.pack(in_=tab, side="bottom", fill="x", pady=(8, 0))
        self._chat_blocks["quick_strip"] = quick_strip_wrap
        self._block_edit_bars["quick_strip"] = self._create_block_edit_bar(
            quick_strip_wrap, "quick_strip", hideable=True
        )
        quick_strip = tk.Frame(quick_strip_wrap, bg=COLORS["bg_main"])
        quick_strip.pack(fill="x")
        self._quick_strip_frame = quick_strip
        self._rebuild_quick_strip()

        # Tarjeta compacta "Resumen del día" arriba en Conversación con escuadras HUD y reloj
        summary_card = HudFrame(
            self._canvas_area,
            bg=COLORS["bg_card"],
            border_color=COLORS["border"],
            bracket_color=COLORS["cyan"],
            top_accent_color=COLORS["cyan_dim"],
        )
        summary_card.pack(in_=tab, side="top", fill="x", pady=(0, 8))
        self._chat_blocks["summary"] = summary_card
        self._block_edit_bars["summary"] = self._create_block_edit_bar(
            summary_card, "summary", hideable=True
        )

        summary_row = tk.Frame(summary_card, bg=COLORS["bg_card"])
        summary_row.pack(fill="x", padx=14, pady=9)

        summary_left = tk.Frame(summary_row, bg=COLORS["bg_card"])
        summary_left.pack(side="left", fill="x", expand=True)

        tk.Label(
            summary_left,
            text="RESUMEN DEL DÍA",
            bg=COLORS["bg_card"],
            fg=COLORS["cyan"],
            font=(FONT_UI, 8, "bold"),
        ).pack(anchor="w")

        summary_lbl = tk.Label(
            summary_left,
            textvariable=self.daily_summary_var,
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 8),
            anchor="w",
            justify="left",
            wraplength=360,
        )
        summary_lbl.pack(anchor="w", pady=(1, 0))
        self._bind_wraplength(summary_lbl, summary_left, margin=16, min_wrap=160)

        RoundedButton(
            summary_row,
            text="Resumen del día",
            command=lambda: self._submit_command("resumen del día"),
            bg=COLORS["bg_input"],
            fg=COLORS["cyan"],
            activebackground=COLORS["bg_hover"],
            activeforeground=COLORS["cyan"],
            border_color=COLORS["border"],
            radius=8,
            padx=12,
            pady=6,
            font=(FONT_UI, 8, "bold"),
            icon="play",
            icon_size=11,
            canvas_bg=COLORS["bg_card"],
        ).pack(side="right", padx=(10, 0))

        tk.Label(
            summary_row,
            textvariable=self.clock_var,
            bg=COLORS["bg_input"],
            fg=COLORS["cyan"],
            font=(FONT_MONO, 10, "bold"),
            padx=10,
            pady=4,
            highlightbackground=COLORS["border_light"],
            highlightthickness=1,
        ).pack(side="right", padx=(8, 0))

        history_card = HudFrame(
            self._canvas_area,
            bg=COLORS["bg_card"],
            border_color=COLORS["border"],
            bracket_color=COLORS["border_light"],
            top_accent_color=COLORS["border"],
        )
        history_card.pack(in_=tab, fill="both", expand=True)
        self._chat_blocks["history"] = history_card
        self._block_edit_bars["history"] = self._create_block_edit_bar(
            history_card, "history", hideable=False
        )

        top_bar = tk.Frame(history_card, bg=COLORS["bg_card"])
        top_bar.pack(fill="x", padx=16, pady=(12, 8))

        tk.Label(
            top_bar,
            text="HISTORIAL DE CONVERSACIÓN",
            bg=COLORS["bg_card"],
            fg=COLORS["text_muted"],
            font=(FONT_UI, 8, "bold"),
        ).pack(side="left")

        clear_btn = RoundedButton(
            top_bar,
            text="Limpiar historial",
            command=self._clear_history,
            bg=COLORS["bg_input"],
            fg=COLORS["text_sec"],
            activebackground=COLORS["bg_hover"],
            activeforeground=COLORS["text"],
            border_color=COLORS["border"],
            radius=8,
            padx=11,
            pady=5,
            font=(FONT_UI, 8, "bold"),
            icon="trash",
            icon_size=12,
            canvas_bg=COLORS["bg_card"],
        )
        clear_btn.pack(side="right")

        tk.Frame(history_card, bg=COLORS["border"], height=1).pack(fill="x")

        feed_wrap = tk.Frame(history_card, bg=COLORS["bg_card"])
        feed_wrap.pack(fill="both", expand=True, padx=(12, 6), pady=8)

        self.chat_text = tk.Text(
            feed_wrap,
            height=1,
            bg=COLORS["bg_card"],
            fg=COLORS["text"],
            insertbackground=COLORS["cyan"],
            selectbackground=COLORS["cyan_dim"],
            selectforeground=COLORS["text"],
            relief="flat",
            bd=0,
            wrap="word",
            font=(FONT_UI, 10),
            state="disabled",
            padx=10,
            pady=8,
            spacing1=3,
            spacing3=4,
        )
        chat_scroll = ttk.Scrollbar(
            feed_wrap,
            orient="vertical",
            command=self.chat_text.yview,
            style="Dark.Vertical.TScrollbar",
        )
        self.chat_text.configure(yscrollcommand=chat_scroll.set)
        chat_scroll.pack(side="right", fill="y")
        self.chat_text.pack(side="left", fill="both", expand=True)
        self._chat_bubbles: list[ChatBubbleCard] = []
        self.chat_text.bind("<Configure>", self._on_chat_text_configure, add="+")

        self.chat_text.tag_configure(
            "timestamp", foreground=COLORS["text_muted"], font=(FONT_MONO, 8)
        )
        self.chat_text.tag_configure(
            "user_name", foreground=COLORS["cyan"], font=(FONT_UI, 10, "bold")
        )
        self.chat_text.tag_configure(
            "bot_name", foreground="#C4B5FD", font=(FONT_UI, 10, "bold")
        )
        self.chat_text.tag_configure(
            "sys_name", foreground=COLORS["text_sec"], font=(FONT_UI, 9, "bold")
        )
        self.chat_text.tag_configure(
            "body",
            foreground=COLORS["text"],
            font=(FONT_UI, 10),
            lmargin1=16,
            lmargin2=16,
            spacing3=10,
        )
        self.chat_text.tag_configure(
            "user_body",
            foreground=COLORS["text"],
            font=(FONT_UI, 10),
            lmargin1=16,
            lmargin2=16,
            spacing3=10,
        )
        self.chat_text.tag_configure(
            "sys_body",
            foreground=COLORS["text_sec"],
            font=(FONT_UI, 9),
            lmargin1=16,
            lmargin2=16,
            spacing3=10,
        )
        self.chat_text.tag_configure(
            "turn_sep",
            foreground=COLORS["border"],
            font=(FONT_UI, 4),
            spacing1=2,
            spacing3=6,
        )
        self.chat_text.tag_configure(
            "badge_ok",
            background=COLORS["success_bg"],
            foreground=COLORS["success"],
            font=(FONT_UI, 8, "bold"),
        )
        self.chat_text.tag_configure(
            "badge_denied",
            background=COLORS["warning_bg"],
            foreground=COLORS["warning"],
            font=(FONT_UI, 8, "bold"),
        )
        self.chat_text.tag_configure(
            "badge_error",
            background=COLORS["error_bg"],
            foreground=COLORS["error"],
            font=(FONT_UI, 8, "bold"),
        )

    # ------------------------------------------------------------------
    # Pestaña: Rutinas y Perfil (USER.md, Skills y Tareas Programadas)
    # ------------------------------------------------------------------
    def _build_automation_tab(self, parent: tk.Frame) -> None:
        tab = tk.Frame(parent, bg=COLORS["bg_main"])
        self._tab_frames["automation"] = tab

        scroll_host, content = self._create_scrollable_container(tab)
        scroll_host.pack(fill="both", expand=True)

        # Tarjeta 1: Mi Contexto Personal (USER.md)
        card_profile = self._create_card(
            content,
            "MI CONTEXTO PERSONAL (USER.MD)",
            "Describe quién eres, tus preferencias y proyectos para que Jarvis personalice cada respuesta.",
        )

        self.user_profile_text = tk.Text(
            card_profile,
            height=8,
            bg=COLORS["bg_input"],
            fg=COLORS["text"],
            insertbackground=COLORS["cyan"],
            selectbackground=COLORS["cyan_dim"],
            selectforeground=COLORS["text"],
            relief="flat",
            bd=0,
            wrap="word",
            font=(FONT_UI, 9),
            padx=10,
            pady=8,
            highlightbackground=COLORS["border"],
            highlightcolor=COLORS["cyan"],
            highlightthickness=1,
        )
        self.user_profile_text.pack(fill="x", pady=(0, 8))
        try:
            self.user_profile_text.insert("1.0", self.automation_hub.profile.load())
        except Exception:
            pass

        profile_actions = tk.Frame(card_profile, bg=COLORS["bg_card"])
        profile_actions.pack(fill="x")

        RoundedButton(
            profile_actions,
            text="Guardar contexto",
            command=self._save_user_profile_md,
            bg=COLORS["cyan"],
            fg=COLORS["bg_main"],
            activebackground=COLORS["cyan_hover"],
            activeforeground=COLORS["bg_main"],
            border_color=COLORS["cyan"],
            radius=8,
            padx=14,
            pady=6,
            font=(FONT_UI, 8, "bold"),
            canvas_bg=COLORS["bg_card"],
        ).pack(side="left")

        self._profile_save_lbl = tk.Label(
            profile_actions,
            textvariable=self.profile_save_status_var,
            bg=COLORS["bg_card"],
            fg=COLORS["success"],
            font=(FONT_UI, 8),
        )
        self._profile_save_lbl.pack(side="left", padx=(10, 0))

        # Tarjeta 2: Skills / Rutinas reutilizables
        card_skills = self._create_card(
            content,
            "SKILLS / RUTINAS REUTILIZABLES",
            "Activa, ejecuta al instante o crea rutinas multi-paso activadas por voz o botón.",
        )

        self.skills_list_frame = tk.Frame(card_skills, bg=COLORS["bg_card"])
        self.skills_list_frame.pack(fill="x", pady=(0, 10))

        tk.Frame(card_skills, bg=COLORS["border"], height=1).pack(fill="x", pady=(2, 8))

        tk.Label(
            card_skills,
            text="Añadir nueva skill",
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 8, "bold"),
        ).pack(anchor="w", pady=(0, 6))

        sk_row1 = tk.Frame(card_skills, bg=COLORS["bg_card"])
        sk_row1.pack(fill="x", pady=(0, 6))
        sk_row1.columnconfigure(0, weight=1)
        sk_row1.columnconfigure(1, weight=1)

        sk_name_col = tk.Frame(sk_row1, bg=COLORS["bg_card"])
        sk_name_col.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        tk.Label(
            sk_name_col,
            text="Nombre",
            bg=COLORS["bg_card"],
            fg=COLORS["text_muted"],
            font=(FONT_UI, 8),
        ).pack(anchor="w", pady=(0, 2))
        self._make_dark_entry(sk_name_col, self.new_skill_name_var).pack(
            fill="x", ipady=5
        )

        sk_trig_col = tk.Frame(sk_row1, bg=COLORS["bg_card"])
        sk_trig_col.grid(row=0, column=1, sticky="ew", padx=(6, 0))
        tk.Label(
            sk_trig_col,
            text="Triggers (separados por coma)",
            bg=COLORS["bg_card"],
            fg=COLORS["text_muted"],
            font=(FONT_UI, 8),
        ).pack(anchor="w", pady=(0, 2))
        self._make_dark_entry(sk_trig_col, self.new_skill_triggers_var).pack(
            fill="x", ipady=5
        )

        tk.Label(
            card_skills,
            text="Pasos (separados por punto y coma ';')",
            bg=COLORS["bg_card"],
            fg=COLORS["text_muted"],
            font=(FONT_UI, 8),
        ).pack(anchor="w", pady=(0, 2))

        sk_row2 = tk.Frame(card_skills, bg=COLORS["bg_card"])
        sk_row2.pack(fill="x")
        self._make_dark_entry(sk_row2, self.new_skill_steps_var).pack(
            side="left", fill="x", expand=True, ipady=5, padx=(0, 8)
        )
        RoundedButton(
            sk_row2,
            text="+ Nueva skill",
            command=self._add_skill_from_ui,
            bg=COLORS["violet"],
            fg=COLORS["text"],
            activebackground=COLORS["violet_hover"],
            activeforeground=COLORS["text"],
            border_color=COLORS["violet"],
            radius=8,
            padx=12,
            pady=6,
            font=(FONT_UI, 8, "bold"),
            canvas_bg=COLORS["bg_card"],
        ).pack(side="right")

        self._skill_feedback_lbl = tk.Label(
            card_skills,
            textvariable=self.skill_feedback_var,
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 8),
            anchor="w",
        )
        self._skill_feedback_lbl.pack(fill="x", pady=(4, 0))

        # Tarjeta 3: Tareas Programadas (Proactivo)
        card_tasks = self._create_card(
            content,
            "TAREAS PROGRAMADAS (PROACTIVO)",
            "Programa acciones automáticas diarias por hora (HH:MM) con notificación en chat y voz.",
        )

        self.tasks_list_frame = tk.Frame(card_tasks, bg=COLORS["bg_card"])
        self.tasks_list_frame.pack(fill="x", pady=(0, 10))

        tk.Frame(card_tasks, bg=COLORS["border"], height=1).pack(fill="x", pady=(2, 8))

        tk.Label(
            card_tasks,
            text="Añadir nueva tarea programada",
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 8, "bold"),
        ).pack(anchor="w", pady=(0, 6))

        tk_row = tk.Frame(card_tasks, bg=COLORS["bg_card"])
        tk_row.pack(fill="x")

        tk_time_col = tk.Frame(tk_row, bg=COLORS["bg_card"], width=74)
        tk_time_col.pack(side="left", padx=(0, 6))
        tk.Label(
            tk_time_col,
            text="Hora",
            bg=COLORS["bg_card"],
            fg=COLORS["text_muted"],
            font=(FONT_UI, 8),
        ).pack(anchor="w", pady=(0, 2))
        self._make_dark_entry(tk_time_col, self.new_task_time_var, width=8).pack(
            ipady=5
        )

        tk_name_col = tk.Frame(tk_row, bg=COLORS["bg_card"])
        tk_name_col.pack(side="left", fill="x", expand=True, padx=(0, 6))
        tk.Label(
            tk_name_col,
            text="Nombre",
            bg=COLORS["bg_card"],
            fg=COLORS["text_muted"],
            font=(FONT_UI, 8),
        ).pack(anchor="w", pady=(0, 2))
        self._make_dark_entry(tk_name_col, self.new_task_name_var).pack(
            fill="x", ipady=5
        )

        tk_cmd_col = tk.Frame(tk_row, bg=COLORS["bg_card"])
        tk_cmd_col.pack(side="left", fill="x", expand=True, padx=(0, 8))
        tk.Label(
            tk_cmd_col,
            text="Comando",
            bg=COLORS["bg_card"],
            fg=COLORS["text_muted"],
            font=(FONT_UI, 8),
        ).pack(anchor="w", pady=(0, 2))
        self._make_dark_entry(tk_cmd_col, self.new_task_cmd_var).pack(
            fill="x", ipady=5
        )

        RoundedButton(
            tk_row,
            text="+ Nueva tarea",
            command=self._add_task_from_ui,
            bg=COLORS["violet"],
            fg=COLORS["text"],
            activebackground=COLORS["violet_hover"],
            activeforeground=COLORS["text"],
            border_color=COLORS["violet"],
            radius=8,
            padx=12,
            pady=6,
            font=(FONT_UI, 8, "bold"),
            canvas_bg=COLORS["bg_card"],
        ).pack(side="right", anchor="s")

        self._task_feedback_lbl = tk.Label(
            card_tasks,
            textvariable=self.task_feedback_var,
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 8),
            anchor="w",
        )
        self._task_feedback_lbl.pack(fill="x", pady=(4, 0))

    # ------------------------------------------------------------------
    # Pestaña 2: Personalización, IA y Permisos
    # ------------------------------------------------------------------
    def _build_settings_tab(self, parent: tk.Frame) -> None:
        tab = tk.Frame(parent, bg=COLORS["bg_main"])
        self._tab_frames["settings"] = tab

        scroll_host, content = self._create_scrollable_container(tab)
        scroll_host.pack(fill="both", expand=True)

        # Tarjeta 1: Identidad y Palabras de activación
        card_id = self._create_card(
            content,
            "IDENTIDAD Y ACTIVACIÓN",
            "Define el nombre de tu asistente (por defecto Jarvis) y cómo llamarlo por voz.",
        )

        row1 = tk.Frame(card_id, bg=COLORS["bg_card"])
        row1.pack(fill="x", pady=(4, 8))
        row1.columnconfigure(0, weight=1)
        row1.columnconfigure(1, weight=1)

        col_name = tk.Frame(row1, bg=COLORS["bg_card"])
        col_name.grid(row=0, column=0, sticky="ew", padx=(0, 10))
        tk.Label(
            col_name,
            text="Nombre del asistente",
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 9),
        ).pack(anchor="w", pady=(0, 4))
        self._make_dark_entry(col_name, self.name_var).pack(fill="x", ipady=6)

        wake_head = tk.Frame(card_id, bg=COLORS["bg_card"])
        wake_head.pack(fill="x", pady=(4, 4))
        tk.Label(
            wake_head,
            text="Palabras de activación (separadas por coma)",
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 9),
        ).pack(side="left")
        tk.Button(
            wake_head,
            text="Adaptar al nombre",
            command=self._sync_wake_words_with_name,
            bg=COLORS["bg_input"],
            fg=COLORS["cyan"],
            activebackground=COLORS["bg_hover"],
            activeforeground=COLORS["cyan"],
            relief="flat",
            bd=0,
            padx=8,
            pady=2,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        ).pack(side="right")

        self._make_dark_entry(card_id, self.wake_words_var).pack(fill="x", ipady=6)

        tk.Frame(card_id, bg=COLORS["border"], height=1).pack(fill="x", pady=(12, 8))

        greet_row = tk.Frame(card_id, bg=COLORS["bg_card"])
        greet_row.pack(fill="x", pady=(2, 2))
        greet_txt = tk.Frame(greet_row, bg=COLORS["bg_card"])
        greet_txt.pack(side="left", fill="x", expand=True)
        tk.Label(
            greet_txt,
            text="Saludar al abrir la aplicación",
            bg=COLORS["bg_card"],
            fg=COLORS["text"],
            font=(FONT_UI, 9, "bold"),
        ).pack(anchor="w")
        greet_sub_lbl = tk.Label(
            greet_txt,
            text="Jarvis te da la bienvenida por voz y en el chat cada vez que abres la app",
            bg=COLORS["bg_card"],
            fg=COLORS["text_muted"],
            font=(FONT_UI, 8),
            justify="left",
            wraplength=480,
        )
        greet_sub_lbl.pack(anchor="w")
        self._bind_wraplength(greet_sub_lbl, greet_txt, margin=12, min_wrap=200)
        self.greet_on_startup_toggle = NeonToggle(
            greet_row,
            initial=bool(getattr(self.config, "greet_on_startup", True)),
            on_change=self._on_greet_on_startup_toggled,
            bg=COLORS["bg_card"],
        )
        self.greet_on_startup_toggle.pack(side="right", padx=(12, 0))

        # Tarjeta 2: Inteligencia Artificial (Local o en la nube)
        card_ai = self._create_card(
            content,
            "INTELIGENCIA ARTIFICIAL (LOCAL O EN LA NUBE)",
            "Usa IA local gratis sin clave API (modelo GGUF integrado, Ollama o LM Studio) o conecta opcionalmente una API en la nube.",
        )

        ai_toggle_row = tk.Frame(card_ai, bg=COLORS["bg_card"])
        ai_toggle_row.pack(fill="x", pady=(2, 10))
        ai_txt = tk.Frame(ai_toggle_row, bg=COLORS["bg_card"])
        ai_txt.pack(side="left", fill="x", expand=True)
        tk.Label(
            ai_txt,
            text="Activar Inteligencia Artificial",
            bg=COLORS["bg_card"],
            fg=COLORS["text"],
            font=(FONT_UI, 9, "bold"),
        ).pack(anchor="w")
        ai_toggle_sub_lbl = tk.Label(
            ai_txt,
            text="Con IA local no necesitas clave API. Si la desactivas, Jarvis funciona en modo comandos rápidos.",
            bg=COLORS["bg_card"],
            fg=COLORS["text_muted"],
            font=(FONT_UI, 8),
            justify="left",
            wraplength=480,
        )
        ai_toggle_sub_lbl.pack(anchor="w")
        self._bind_wraplength(ai_toggle_sub_lbl, ai_txt, margin=12, min_wrap=200)
        self.ai_enabled_toggle = NeonToggle(
            ai_toggle_row,
            initial=bool(getattr(self.config, "ai_enabled", True)),
            on_change=self._on_ai_enabled_toggled,
            bg=COLORS["bg_card"],
        )
        self.ai_enabled_toggle.pack(side="right", padx=(12, 0))

        tk.Label(
            card_ai,
            text="Proveedor de IA",
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 9),
        ).pack(anchor="w", pady=(0, 4))

        prov_row = tk.Frame(card_ai, bg=COLORS["bg_card"])
        prov_row.pack(fill="x", pady=(0, 6))

        self.ai_provider_combo = ttk.Combobox(
            prov_row,
            textvariable=self.ai_provider_var,
            values=list(AI_PROVIDER_LABELS.values()),
            state="readonly",
            style="Dark.TCombobox",
            font=(FONT_UI, 9),
        )
        self.ai_provider_combo.pack(side="left", fill="x", expand=True)
        self.ai_provider_combo.bind(
            "<<ComboboxSelected>>", lambda _e: self._on_ai_provider_changed()
        )

        self.ai_signup_btn = tk.Button(
            prov_row,
            text="🔑 Obtener clave gratis",
            command=self._on_open_ai_signup,
            bg=COLORS["cyan_dim"],
            fg=COLORS["cyan"],
            activebackground=COLORS["bg_hover"],
            activeforeground=COLORS["cyan"],
            relief="flat",
            bd=0,
            padx=12,
            pady=6,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        )
        self.ai_signup_btn.pack(side="right", padx=(10, 0))

        self._ai_provider_note_label = tk.Label(
            card_ai,
            textvariable=self.ai_provider_note_var,
            bg=COLORS["bg_input"],
            fg=COLORS["success"],
            font=(FONT_UI, 8),
            anchor="w",
            justify="left",
            padx=10,
            pady=6,
            wraplength=560,
        )
        self._ai_provider_note_label.pack(fill="x", pady=(0, 8))
        self._bind_wraplength(self._ai_provider_note_label, card_ai, margin=24)

        # Controles específicos para IA Local (visibles solo con proveedores locales)
        self._local_ai_host = tk.Frame(card_ai, bg=COLORS["bg_card"])
        self._local_ai_host.pack(fill="x")

        self._local_ai_frame = tk.Frame(
            self._local_ai_host,
            bg=COLORS["bg_input"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
        )
        local_inner = tk.Frame(self._local_ai_frame, bg=COLORS["bg_input"])
        local_inner.pack(fill="x", padx=10, pady=8)

        self._local_gguf_frame = tk.Frame(local_inner, bg=COLORS["bg_input"])
        tk.Label(
            self._local_gguf_frame,
            text="Archivo de modelo local (.gguf) — opcional si ya tienes Ollama abierto",
            bg=COLORS["bg_input"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 8, "bold"),
        ).pack(anchor="w", pady=(0, 4))

        gguf_row = tk.Frame(self._local_gguf_frame, bg=COLORS["bg_input"])
        gguf_row.pack(fill="x")
        self._local_model_path_entry = self._make_dark_entry(
            gguf_row, self.local_model_path_var
        )
        self._local_model_path_entry.pack(side="left", fill="x", expand=True, ipady=5)

        self._browse_gguf_btn = tk.Button(
            gguf_row,
            text="📁 Elegir .gguf",
            command=self._on_browse_gguf_model,
            bg=COLORS["bg_card"],
            fg=COLORS["cyan"],
            activebackground=COLORS["bg_hover"],
            activeforeground=COLORS["cyan"],
            relief="flat",
            bd=0,
            padx=10,
            pady=6,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        )
        self._browse_gguf_btn.pack(side="left", padx=(6, 0))
        self._bind_hover(self._browse_gguf_btn, COLORS["bg_card"], COLORS["bg_hover"])

        self._local_download_btn = tk.Button(
            gguf_row,
            text="⬇ Descargar modelo local",
            command=self._on_download_local_model,
            bg=COLORS["cyan_dim"],
            fg=COLORS["cyan"],
            activebackground=COLORS["bg_hover"],
            activeforeground=COLORS["cyan"],
            relief="flat",
            bd=0,
            padx=10,
            pady=6,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        )
        self._local_download_btn.pack(side="left", padx=(6, 0))
        self._bind_hover(self._local_download_btn, COLORS["cyan_dim"], COLORS["bg_hover"])

        detect_row = tk.Frame(local_inner, bg=COLORS["bg_input"])
        detect_row.pack(fill="x", pady=(6, 0))
        self._detect_local_models_btn = tk.Button(
            detect_row,
            text="↻ Detectar modelos",
            command=self._on_detect_local_models,
            bg=COLORS["bg_card"],
            fg=COLORS["cyan"],
            activebackground=COLORS["bg_hover"],
            activeforeground=COLORS["cyan"],
            relief="flat",
            bd=0,
            padx=10,
            pady=5,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        )
        self._detect_local_models_btn.pack(side="left")
        self._bind_hover(
            self._detect_local_models_btn, COLORS["bg_card"], COLORS["bg_hover"]
        )

        local_hint_lbl = tk.Label(
            detect_row,
            text="Detecta modelos .gguf locales, Ollama o tu servidor local y rellena la lista de modelos.",
            bg=COLORS["bg_input"],
            fg=COLORS["text_muted"],
            font=(FONT_UI, 8),
            anchor="w",
            justify="left",
            wraplength=420,
        )
        local_hint_lbl.pack(side="left", fill="x", expand=True, padx=(10, 0))
        self._bind_wraplength(local_hint_lbl, detect_row, margin=150, min_wrap=180)

        self._ai_api_key_label = tk.Label(
            card_ai,
            text="Clave API",
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 9),
        )
        self._ai_api_key_label.pack(anchor="w", pady=(2, 4))

        ai_key_row = tk.Frame(card_ai, bg=COLORS["bg_card"])
        ai_key_row.pack(fill="x", pady=(0, 8))
        self._ai_key_entry = self._make_dark_entry(
            ai_key_row, self.ai_api_key_var, show="•"
        )
        self._ai_key_entry.pack(side="left", fill="x", expand=True, ipady=6)
        self._ai_key_visible = False
        self._ai_key_toggle_btn = tk.Button(
            ai_key_row,
            text="Mostrar",
            command=self._toggle_ai_key_visibility,
            bg=COLORS["bg_input"],
            fg=COLORS["text_sec"],
            activebackground=COLORS["bg_hover"],
            activeforeground=COLORS["text"],
            relief="flat",
            bd=0,
            padx=10,
            pady=6,
            font=(FONT_UI, 8),
            cursor="hand2",
        )
        self._ai_key_toggle_btn.pack(side="right", padx=(8, 0))

        ai_grid = tk.Frame(card_ai, bg=COLORS["bg_card"])
        ai_grid.pack(fill="x", pady=(0, 10))
        ai_grid.columnconfigure(0, weight=1)
        ai_grid.columnconfigure(1, weight=2)

        col_model = tk.Frame(ai_grid, bg=COLORS["bg_card"])
        col_model.grid(row=0, column=0, sticky="ew", padx=(0, 10))
        tk.Label(
            col_model,
            text="Modelo",
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 9),
        ).pack(anchor="w", pady=(0, 4))
        self.ai_model_combo = ttk.Combobox(
            col_model,
            textvariable=self.ai_model_var,
            values=get_ai_provider_info(self.ai_client.get_active_provider())["models"],
            state="normal",
            style="Dark.TCombobox",
            font=(FONT_UI, 9),
        )
        self.ai_model_combo.pack(fill="x")

        col_url = tk.Frame(ai_grid, bg=COLORS["bg_card"])
        col_url.grid(row=0, column=1, sticky="ew", padx=(10, 0))
        tk.Label(
            col_url,
            text="URL Base API",
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 9),
        ).pack(anchor="w", pady=(0, 4))
        self._make_dark_entry(col_url, self.ai_base_url_var).pack(fill="x", ipady=6)

        ai_actions = tk.Frame(card_ai, bg=COLORS["bg_card"])
        ai_actions.pack(fill="x")

        self.ai_test_btn = tk.Button(
            ai_actions,
            text="⚡ Probar conexión IA",
            command=self._on_test_ai,
            bg=COLORS["violet"],
            fg=COLORS["text"],
            activebackground=COLORS["violet_hover"],
            activeforeground=COLORS["text"],
            relief="flat",
            bd=0,
            padx=14,
            pady=6,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        )
        self.ai_test_btn.pack(side="left")

        self._ai_status_label = tk.Label(
            ai_actions,
            textvariable=self.ai_status_var,
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 8, "bold"),
            wraplength=420,
            justify="left",
        )
        self._ai_status_label.pack(side="left", padx=(12, 0))

        # Tarjeta 3: Permisos granulares (8 permisos)
        card_perm = self._create_card(
            content,
            "PERMISOS GRANULARES DEL ASISTENTE",
            "Controla exactamente qué puede ejecutar Jarvis en tu PC. Se guarda al instante en config.json.",
        )

        for key, title, desc in PERMISSION_META:
            prow = tk.Frame(card_perm, bg=COLORS["bg_card"])
            prow.pack(fill="x", pady=5)

            txt = tk.Frame(prow, bg=COLORS["bg_card"])
            txt.pack(side="left", fill="x", expand=True)
            tk.Label(
                txt,
                text=title,
                bg=COLORS["bg_card"],
                fg=COLORS["text"],
                font=(FONT_UI, 10, "bold"),
            ).pack(anchor="w")
            tk.Label(
                txt,
                text=desc,
                bg=COLORS["bg_card"],
                fg=COLORS["text_muted"],
                font=(FONT_UI, 8),
            ).pack(anchor="w")

            initial = bool(
                self.config.permissions.get(
                    key,
                    DEFAULT_PERMISSIONS.get(key, False if key == "screen_vision" else True),
                )
            )
            toggle = NeonToggle(
                prow,
                initial=initial,
                on_change=lambda val, k=key: self._on_permission_toggled(k, val),
                bg=COLORS["bg_card"],
            )
            toggle.pack(side="right", padx=(12, 0))
            self._permission_toggles[key] = toggle

        # Tarjeta 4: Navegador preferido
        card_browser = self._create_card(
            content,
            "NAVEGADOR PREFERIDO",
            "Elige con qué navegador abrir enlaces, panel lateral y búsquedas (Opera GX recomendado).",
        )

        b_row = tk.Frame(card_browser, bg=COLORS["bg_card"])
        b_row.pack(fill="x", pady=(4, 8))

        self.browser_combo = ttk.Combobox(
            b_row,
            textvariable=self.browser_var,
            values=list(BROWSER_LABELS.values()),
            state="readonly",
            style="Dark.TCombobox",
            font=(FONT_UI, 9),
        )
        self.browser_combo.pack(side="left", fill="x", expand=True)

        tk.Button(
            b_row,
            text="↻ Detectar",
            command=self._refresh_browsers_async,
            bg=COLORS["bg_input"],
            fg=COLORS["cyan"],
            activebackground=COLORS["bg_hover"],
            activeforeground=COLORS["cyan"],
            relief="flat",
            bd=0,
            padx=12,
            pady=6,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        ).pack(side="right", padx=(10, 0))

        detected_browsers_lbl = tk.Label(
            card_browser,
            textvariable=self.detected_browsers_var,
            bg=COLORS["bg_input"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 9),
            anchor="w",
            justify="left",
            padx=10,
            pady=8,
            wraplength=560,
        )
        detected_browsers_lbl.pack(fill="x")
        self._bind_wraplength(detected_browsers_lbl, card_browser, margin=24)

        # Tarjeta 5: Escritorio, bandeja, atajo global, streaming TTS y actualizaciones
        card_desktop = self._create_card(
            content,
            "ESCRITORIO, ATAJOS Y ACTUALIZACIONES",
            "Configura la bandeja de Windows, el atajo global del Mini-HUD, streaming de voz y actualizaciones.",
        )

        tray_row = tk.Frame(card_desktop, bg=COLORS["bg_card"])
        tray_row.pack(fill="x", pady=(2, 6))
        tray_txt = tk.Frame(tray_row, bg=COLORS["bg_card"])
        tray_txt.pack(side="left", fill="x", expand=True)
        tk.Label(
            tray_txt,
            text="Minimizar a la bandeja de Windows",
            bg=COLORS["bg_card"],
            fg=COLORS["text"],
            font=(FONT_UI, 9, "bold"),
        ).pack(anchor="w")
        tk.Label(
            tray_txt,
            text="Al cerrar la ventana, Jarvis sigue activo en la bandeja del sistema.",
            bg=COLORS["bg_card"],
            fg=COLORS["text_muted"],
            font=(FONT_UI, 8),
        ).pack(anchor="w")
        self.minimize_to_tray_toggle = NeonToggle(
            tray_row,
            initial=bool(getattr(self.config, "minimize_to_tray", True)),
            on_change=self._on_minimize_to_tray_toggled,
            bg=COLORS["bg_card"],
        )
        self.minimize_to_tray_toggle.pack(side="right", padx=(12, 0))

        tk.Label(
            card_desktop,
            text="Atajo global para Mini-HUD y voz (ej. ctrl+alt+space, win+shift+j)",
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 9),
        ).pack(anchor="w", pady=(4, 4))
        self.global_hotkey_entry = self._make_dark_entry(
            card_desktop, self.global_hotkey_var
        )
        self.global_hotkey_entry.pack(fill="x", ipady=5, pady=(0, 8))

        stream_row = tk.Frame(card_desktop, bg=COLORS["bg_card"])
        stream_row.pack(fill="x", pady=(2, 6))
        stream_txt = tk.Frame(stream_row, bg=COLORS["bg_card"])
        stream_txt.pack(side="left", fill="x", expand=True)
        tk.Label(
            stream_txt,
            text="Voz en streaming frase por frase",
            bg=COLORS["bg_card"],
            fg=COLORS["text"],
            font=(FONT_UI, 9, "bold"),
        ).pack(anchor="w")
        tk.Label(
            stream_txt,
            text="Empieza a hablar cada frase en cuanto la IA la genera para menor latencia.",
            bg=COLORS["bg_card"],
            fg=COLORS["text_muted"],
            font=(FONT_UI, 8),
        ).pack(anchor="w")
        self.streaming_tts_toggle = NeonToggle(
            stream_row,
            initial=bool(getattr(self.config, "streaming_tts_enabled", True)),
            on_change=self._on_streaming_tts_toggled,
            bg=COLORS["bg_card"],
        )
        self.streaming_tts_toggle.pack(side="right", padx=(12, 0))

        upd_toggle_row = tk.Frame(card_desktop, bg=COLORS["bg_card"])
        upd_toggle_row.pack(fill="x", pady=(2, 8))
        upd_txt = tk.Frame(upd_toggle_row, bg=COLORS["bg_card"])
        upd_txt.pack(side="left", fill="x", expand=True)
        tk.Label(
            upd_txt,
            text="Buscar actualizaciones al iniciar",
            bg=COLORS["bg_card"],
            fg=COLORS["text"],
            font=(FONT_UI, 9, "bold"),
        ).pack(anchor="w")
        tk.Label(
            upd_txt,
            text="Comprueba en segundo plano si hay una nueva versión de Jarvis en GitHub.",
            bg=COLORS["bg_card"],
            fg=COLORS["text_muted"],
            font=(FONT_UI, 8),
        ).pack(anchor="w")
        self.check_updates_toggle = NeonToggle(
            upd_toggle_row,
            initial=bool(getattr(self.config, "check_updates_on_startup", True)),
            on_change=self._on_check_updates_toggled,
            bg=COLORS["bg_card"],
        )
        self.check_updates_toggle.pack(side="right", padx=(12, 0))

        upd_actions = tk.Frame(card_desktop, bg=COLORS["bg_card"])
        upd_actions.pack(fill="x")
        self.check_updates_btn = tk.Button(
            upd_actions,
            text="↻ Buscar actualizaciones",
            command=lambda: self._check_updates_async(silent=False),
            bg=COLORS["bg_input"],
            fg=COLORS["cyan"],
            activebackground=COLORS["bg_hover"],
            activeforeground=COLORS["cyan"],
            relief="flat",
            bd=0,
            padx=12,
            pady=6,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        )
        self.check_updates_btn.pack(side="left")
        self._bind_hover(self.check_updates_btn, COLORS["bg_input"], COLORS["bg_hover"])

        self.download_update_btn = tk.Button(
            upd_actions,
            text="⬇ Abrir actualización",
            command=self._on_open_or_download_update,
            bg=COLORS["cyan_dim"],
            fg=COLORS["cyan"],
            activebackground=COLORS["bg_hover"],
            activeforeground=COLORS["cyan"],
            relief="flat",
            bd=0,
            padx=10,
            pady=6,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        )

        self._update_status_lbl = tk.Label(
            upd_actions,
            textvariable=self.update_status_var,
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 8),
            anchor="w",
            justify="left",
            wraplength=360,
        )
        self._update_status_lbl.pack(side="left", padx=(10, 0), fill="x", expand=True)

        # Pestaña Voz: dividida en 3 tarjetas claras
        voice_tab = tk.Frame(parent, bg=COLORS["bg_main"])
        self._tab_frames["voice"] = voice_tab
        voice_scroll, content = self._create_scrollable_container(voice_tab)
        voice_scroll.pack(fill="both", expand=True)

        # Tarjeta Voz 1: Reconocimiento y Micrófono (STT)
        card_mic = self._create_card(
            content,
            "RECONOCIMIENTO Y MICRÓFONO",
            "Configura el idioma de escucha, selecciona tu micrófono y verifica la señal.",
        )

        tk.Label(
            card_mic,
            text="Idioma de reconocimiento",
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 9),
        ).pack(anchor="w", pady=(2, 4))
        ttk.Combobox(
            card_mic,
            textvariable=self.language_var,
            values=LANGUAGE_OPTIONS,
            state="readonly",
            style="Dark.TCombobox",
            font=(FONT_UI, 9),
        ).pack(fill="x", pady=(0, 8))

        tk.Label(
            card_mic,
            text="Motor de reconocimiento de voz (STT)",
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 9),
        ).pack(anchor="w", pady=(2, 4))
        self.stt_engine_combo = ttk.Combobox(
            card_mic,
            textvariable=self.stt_engine_var,
            values=list(STT_ENGINE_LABELS.values()),
            state="readonly",
            style="Dark.TCombobox",
            font=(FONT_UI, 9),
        )
        self.stt_engine_combo.pack(fill="x", pady=(0, 8))

        stt_status_lbl = tk.Label(
            card_mic,
            textvariable=self.stt_status_info_var,
            bg=COLORS["bg_input"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 8),
            anchor="w",
            justify="left",
            padx=10,
            pady=8,
            wraplength=560,
        )
        stt_status_lbl.pack(fill="x", pady=(0, 8))
        self._bind_wraplength(stt_status_lbl, card_mic, margin=24)

        tk.Label(
            card_mic,
            text="Micrófono de entrada",
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 9),
        ).pack(anchor="w", pady=(2, 4))

        mic_combo_row = tk.Frame(card_mic, bg=COLORS["bg_card"])
        mic_combo_row.pack(fill="x")
        self.microphone_combo = ttk.Combobox(
            mic_combo_row,
            textvariable=self.microphone_var,
            values=["Predeterminado de Windows"],
            state="readonly",
            style="Dark.TCombobox",
            font=(FONT_UI, 9),
        )
        self.microphone_combo.pack(side="left", fill="x", expand=True)
        refresh_mic_btn = tk.Button(
            mic_combo_row,
            text="Actualizar micrófonos",
            command=self._refresh_voice_info_async,
            bg=COLORS["bg_input"],
            fg=COLORS["cyan"],
            activebackground=COLORS["bg_hover"],
            activeforeground=COLORS["cyan"],
            relief="flat",
            bd=0,
            padx=10,
            pady=6,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        )
        refresh_mic_btn.pack(side="left", padx=(8, 0))
        self._bind_hover(refresh_mic_btn, COLORS["bg_input"], COLORS["bg_hover"])

        mic_hint_lbl = tk.Label(
            card_mic,
            text="Si aparecen varios, selecciona el micrófono que usas y pulsa Guardar configuración.",
            bg=COLORS["bg_card"],
            fg=COLORS["text_muted"],
            font=(FONT_UI, 8),
            wraplength=560,
            justify="left",
        )
        mic_hint_lbl.pack(anchor="w", pady=(4, 8))
        self._bind_wraplength(mic_hint_lbl, card_mic, margin=16)

        tk.Label(
            card_mic,
            text="Sensibilidad de detección",
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 9),
        ).pack(anchor="w", pady=(0, 4))
        ttk.Combobox(
            card_mic,
            textvariable=self.mic_sensitivity_var,
            values=list(MIC_SENSITIVITY_LABELS.values()),
            state="readonly",
            style="Dark.TCombobox",
            font=(FONT_UI, 9),
        ).pack(fill="x")

        mic_test_row = tk.Frame(card_mic, bg=COLORS["bg_card"])
        mic_test_row.pack(fill="x", pady=(10, 0))
        self.mic_test_btn = tk.Button(
            mic_test_row,
            text="Probar micrófono",
            command=self._test_microphone,
            bg=COLORS["violet"],
            fg=COLORS["text"],
            activebackground=COLORS["violet_hover"],
            activeforeground=COLORS["text"],
            relief="flat",
            bd=0,
            padx=12,
            pady=6,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        )
        self.mic_test_btn.pack(side="left")
        self._bind_hover(self.mic_test_btn, COLORS["violet"], COLORS["violet_hover"])
        ttk.Progressbar(
            mic_test_row,
            variable=self.mic_level_var,
            maximum=100,
            style="Dark.Horizontal.TProgressbar",
        ).pack(side="left", fill="x", expand=True, padx=(10, 0))
        tk.Label(
            card_mic,
            textvariable=self.mic_test_status_var,
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 8),
            anchor="w",
        ).pack(fill="x", pady=(4, 0))

        # Tarjeta Voz 2: Voz de salida (TTS)
        card_tts = self._create_card(
            content,
            "VOZ DE SALIDA (TTS)",
            "Elige el motor de síntesis y la voz en español con la que responde el asistente.",
        )

        v_grid = tk.Frame(card_tts, bg=COLORS["bg_card"])
        v_grid.pack(fill="x", pady=(2, 8))
        v_grid.columnconfigure(0, weight=1)
        v_grid.columnconfigure(1, weight=1)

        col_eng = tk.Frame(v_grid, bg=COLORS["bg_card"])
        col_eng.grid(row=0, column=0, sticky="ew", padx=(0, 10))
        tk.Label(
            col_eng,
            text="Motor de voz (TTS)",
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 9),
        ).pack(anchor="w", pady=(0, 4))
        self.tts_engine_combo = ttk.Combobox(
            col_eng,
            textvariable=self.tts_engine_var,
            values=list(TTS_ENGINE_LABELS.values()),
            state="readonly",
            style="Dark.TCombobox",
            font=(FONT_UI, 9),
        )
        self.tts_engine_combo.pack(fill="x")

        col_voice = tk.Frame(v_grid, bg=COLORS["bg_card"])
        col_voice.grid(row=0, column=1, sticky="ew", padx=(10, 0))
        tk.Label(
            col_voice,
            text="Voz en español",
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 9),
        ).pack(anchor="w", pady=(0, 4))
        self.tts_voice_combo = ttk.Combobox(
            col_voice,
            textvariable=self.tts_voice_var,
            values=[self.tts_voice_var.get()],
            state="normal",
            style="Dark.TCombobox",
            font=(FONT_UI, 9),
        )
        self.tts_voice_combo.pack(fill="x")

        tk.Label(
            card_tts,
            text="Selector visual de voces",
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 8, "bold"),
        ).pack(anchor="w", pady=(2, 4))

        self.voice_cards_frame = tk.Frame(card_tts, bg=COLORS["bg_card"])
        self.voice_cards_frame.pack(fill="x", pady=(0, 6))
        self._rebuild_voice_cards([self.tts_voice_var.get()])

        v_actions = tk.Frame(card_tts, bg=COLORS["bg_card"])
        v_actions.pack(fill="x", pady=(4, 0))
        tk.Label(
            v_actions,
            textvariable=self.tts_engines_info_var,
            bg=COLORS["bg_card"],
            fg=COLORS["text_muted"],
            font=(FONT_UI, 8),
        ).pack(side="left")

        test_voice_btn = tk.Button(
            v_actions,
            text="♪  Probar voz",
            command=self._on_test_voice,
            bg=COLORS["violet"],
            fg=COLORS["text"],
            activebackground=COLORS["violet_hover"],
            activeforeground=COLORS["text"],
            relief="flat",
            bd=0,
            padx=12,
            pady=6,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        )
        test_voice_btn.pack(side="right")
        self._bind_hover(test_voice_btn, COLORS["violet"], COLORS["violet_hover"])

        # Tarjeta Voz 3: Perfiles de voz y clonación
        card_clone = self._create_card(
            content,
            "PERFILES DE VOZ Y CLONACIÓN",
            "Administra muestras de audio locales y conexiones con ElevenLabs o Fish Audio.",
        )

        gemini_voice_lbl = tk.Label(
            card_clone,
            textvariable=self.gemini_voice_status_var,
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 8),
            justify="left",
            wraplength=560,
        )
        gemini_voice_lbl.pack(anchor="w")
        self._bind_wraplength(gemini_voice_lbl, card_clone, margin=16)

        clone_desc_lbl = tk.Label(
            card_clone,
            text="Nombra el perfil y carga un audio. Gemini analiza su forma de hablar; Fish Audio usa el mismo audio como referencia al generar cada respuesta.",
            bg=COLORS["bg_card"],
            fg=COLORS["text_muted"],
            font=(FONT_UI, 8),
            wraplength=560,
            justify="left",
        )
        clone_desc_lbl.pack(anchor="w", pady=(3, 6))
        self._bind_wraplength(clone_desc_lbl, card_clone, margin=16)

        tk.Label(
            card_clone,
            text="Perfiles guardados",
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 9),
        ).pack(anchor="w", pady=(2, 4))

        profile_row = tk.Frame(card_clone, bg=COLORS["bg_card"])
        profile_row.pack(fill="x")
        self.voice_profile_combo = ttk.Combobox(
            profile_row,
            textvariable=self.voice_profile_choice_var,
            state="readonly",
            style="Dark.TCombobox",
            font=(FONT_UI, 9),
        )
        self.voice_profile_combo.pack(side="left", fill="x", expand=True)
        self.voice_profile_combo.bind(
            "<<ComboboxSelected>>", self._show_selected_voice_profile
        )

        use_prof_btn = tk.Button(
            profile_row,
            text="Usar perfil",
            command=self._activate_selected_voice_profile,
            bg=COLORS["violet"],
            fg=COLORS["text"],
            activebackground=COLORS["violet_hover"],
            activeforeground=COLORS["text"],
            relief="flat",
            bd=0,
            padx=10,
            pady=6,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        )
        use_prof_btn.pack(side="left", padx=(6, 0))
        self._bind_hover(use_prof_btn, COLORS["violet"], COLORS["violet_hover"])

        ren_prof_btn = tk.Button(
            profile_row,
            text="Renombrar",
            command=self._rename_voice_profile,
            bg=COLORS["bg_input"],
            fg=COLORS["cyan"],
            activebackground=COLORS["bg_hover"],
            activeforeground=COLORS["cyan"],
            relief="flat",
            bd=0,
            padx=10,
            pady=6,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        )
        ren_prof_btn.pack(side="left", padx=(6, 0))
        self._bind_hover(ren_prof_btn, COLORS["bg_input"], COLORS["bg_hover"])

        del_prof_btn = tk.Button(
            profile_row,
            text="Eliminar",
            command=self._delete_voice_profile,
            bg=COLORS["bg_input"],
            fg=COLORS["error"],
            activebackground=COLORS["error_bg"],
            activeforeground=COLORS["error"],
            relief="flat",
            bd=0,
            padx=10,
            pady=6,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        )
        del_prof_btn.pack(side="left", padx=(6, 0))
        self._bind_hover(del_prof_btn, COLORS["bg_input"], COLORS["error_bg"])

        self.voice_profile_preview = tk.Label(
            card_clone,
            text="Aún no hay perfiles guardados.",
            bg=COLORS["bg_input"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 8),
            justify="left",
            anchor="nw",
            padx=10,
            pady=7,
            wraplength=560,
        )
        self.voice_profile_preview.pack(fill="x", pady=(6, 6))
        self._bind_wraplength(self.voice_profile_preview, card_clone, margin=24)

        tk.Label(
            card_clone,
            text="Nombre de esta voz",
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 9),
        ).pack(anchor="w", pady=(4, 4))
        ttk.Entry(
            card_clone, textvariable=self.voice_profile_name_var, style="Dark.TEntry"
        ).pack(fill="x")

        pick_audio_btn = tk.Button(
            card_clone,
            text="Elegir archivo de audio y analizar estilo",
            command=self._add_local_voice_profile,
            bg=COLORS["violet"],
            fg=COLORS["text"],
            activebackground=COLORS["violet_hover"],
            activeforeground=COLORS["text"],
            relief="flat",
            bd=0,
            padx=12,
            pady=7,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        )
        pick_audio_btn.pack(anchor="w", pady=(8, 3))
        self._bind_hover(pick_audio_btn, COLORS["violet"], COLORS["violet_hover"])

        audio_fmt_lbl = tk.Label(
            card_clone,
            text="Elige WAV, OGG, MP3, M4A o FLAC. El perfil y el audio se guardan en este PC.",
            bg=COLORS["bg_card"],
            fg=COLORS["text_muted"],
            font=(FONT_UI, 8),
            wraplength=560,
            justify="left",
        )
        audio_fmt_lbl.pack(anchor="w", pady=(0, 8))
        self._bind_wraplength(audio_fmt_lbl, card_clone, margin=16)

        tk.Frame(card_clone, bg=COLORS["border"], height=1).pack(fill="x", pady=(4, 8))

        api_row = tk.Frame(card_clone, bg=COLORS["bg_card"])
        api_row.pack(fill="x", pady=(2, 2))
        tk.Label(
            api_row,
            text="Clave API de ElevenLabs (se guarda solo en este PC)",
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 9),
        ).pack(anchor="w")
        el_perm_lbl = tk.Label(
            api_row,
            text="Al crearla, habilita: Models (read), Voices (write) y Text to Speech (write).",
            bg=COLORS["bg_card"],
            fg=COLORS["text_muted"],
            font=(FONT_UI, 8),
            wraplength=560,
            justify="left",
        )
        el_perm_lbl.pack(anchor="w", pady=(2, 4))
        self._bind_wraplength(el_perm_lbl, card_clone, margin=16)

        api_input_row = tk.Frame(api_row, bg=COLORS["bg_card"])
        api_input_row.pack(fill="x")
        ttk.Entry(
            api_input_row,
            textvariable=self.elevenlabs_api_key_var,
            show="•",
            style="Dark.TEntry",
        ).pack(side="left", fill="x", expand=True)
        el_key_btn = tk.Button(
            api_input_row,
            text="Obtener clave",
            command=lambda: webbrowser.open(
                "https://elevenlabs.io/app/settings/api-keys"
            ),
            bg=COLORS["bg_input"],
            fg=COLORS["cyan"],
            activebackground=COLORS["bg_hover"],
            activeforeground=COLORS["cyan"],
            relief="flat",
            bd=0,
            padx=10,
            pady=6,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        )
        el_key_btn.pack(side="left", padx=(6, 0))
        self._bind_hover(el_key_btn, COLORS["bg_input"], COLORS["bg_hover"])

        api_test_row = tk.Frame(card_clone, bg=COLORS["bg_card"])
        api_test_row.pack(fill="x", pady=(6, 0))
        self.elevenlabs_test_btn = tk.Button(
            api_test_row,
            text="⚡ Probar conexión ElevenLabs",
            command=self._test_elevenlabs_connection,
            bg=COLORS["violet"],
            fg=COLORS["text"],
            activebackground=COLORS["violet_hover"],
            activeforeground=COLORS["text"],
            relief="flat",
            bd=0,
            padx=12,
            pady=6,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        )
        self.elevenlabs_test_btn.pack(side="left")
        self._bind_hover(
            self.elevenlabs_test_btn, COLORS["violet"], COLORS["violet_hover"]
        )
        self.elevenlabs_status_label = tk.Label(
            api_test_row,
            textvariable=self.elevenlabs_status_var,
            bg=COLORS["bg_card"],
            fg=COLORS["success"],
            font=(FONT_UI, 8),
            wraplength=390,
            justify="left",
        )
        self.elevenlabs_status_label.pack(side="left", padx=(8, 0))

        el_note_lbl = tk.Label(
            card_clone,
            text="ElevenLabs crea la voz en tu cuenta y genera el audio por internet; la clave y el identificador no se incluyen en el instalador.",
            bg=COLORS["bg_card"],
            fg=COLORS["text_muted"],
            font=(FONT_UI, 8),
            wraplength=560,
            justify="left",
        )
        el_note_lbl.pack(anchor="w", pady=(4, 8))
        self._bind_wraplength(el_note_lbl, card_clone, margin=16)

        fish_row = tk.Frame(card_clone, bg=COLORS["bg_card"])
        fish_row.pack(fill="x", pady=(6, 2))
        tk.Label(
            fish_row,
            text="Clave API de Fish Audio (modelo s3-pro-free)",
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 9),
        ).pack(anchor="w")
        fish_note_lbl = tk.Label(
            fish_row,
            text="El modelo gratuito hace clonación instantánea desde el audio; no crea modelos guardados en la nube. Sin cambio automático a modelos de pago.",
            bg=COLORS["bg_card"],
            fg=COLORS["text_muted"],
            font=(FONT_UI, 8),
            wraplength=560,
            justify="left",
        )
        fish_note_lbl.pack(anchor="w", pady=(2, 4))
        self._bind_wraplength(fish_note_lbl, card_clone, margin=16)

        fish_input = tk.Frame(fish_row, bg=COLORS["bg_card"])
        fish_input.pack(fill="x")
        ttk.Entry(
            fish_input,
            textvariable=self.fish_api_key_var,
            show="•",
            style="Dark.TEntry",
        ).pack(side="left", fill="x", expand=True)
        fish_key_btn = tk.Button(
            fish_input,
            text="Obtener clave",
            command=lambda: webbrowser.open("https://fish.audio/app/developers/"),
            bg=COLORS["bg_input"],
            fg=COLORS["cyan"],
            activebackground=COLORS["bg_hover"],
            activeforeground=COLORS["cyan"],
            relief="flat",
            bd=0,
            padx=10,
            pady=6,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        )
        fish_key_btn.pack(side="left", padx=(6, 0))
        self._bind_hover(fish_key_btn, COLORS["bg_input"], COLORS["bg_hover"])

        fish_test_row = tk.Frame(fish_row, bg=COLORS["bg_card"])
        fish_test_row.pack(fill="x", pady=(6, 0))
        self.fish_test_btn = tk.Button(
            fish_test_row,
            text="⚡ Probar modelo gratis",
            command=self._test_fish_connection,
            bg=COLORS["violet"],
            fg=COLORS["text"],
            activebackground=COLORS["violet_hover"],
            activeforeground=COLORS["text"],
            relief="flat",
            bd=0,
            padx=12,
            pady=6,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        )
        self.fish_test_btn.pack(side="left")
        self._bind_hover(self.fish_test_btn, COLORS["violet"], COLORS["violet_hover"])
        self.fish_status_label = tk.Label(
            fish_test_row,
            textvariable=self.fish_status_var,
            bg=COLORS["bg_card"],
            fg=COLORS["success"],
            font=(FONT_UI, 8),
            wraplength=390,
            justify="left",
        )
        self.fish_status_label.pack(side="left", padx=(8, 0))

        self._build_settings_footer(tab)
        self._build_settings_footer(voice_tab)

    def _build_settings_footer(self, tab: tk.Frame) -> None:
        # Barra inferior fija para guardar configuración
        footer = tk.Frame(
            tab,
            bg=COLORS["bg_card"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
        )
        footer.pack(fill="x", pady=(10, 0))

        f_inner = tk.Frame(footer, bg=COLORS["bg_card"])
        f_inner.pack(fill="x", padx=16, pady=10)

        tk.Label(
            f_inner,
            textvariable=self.settings_feedback_var,
            bg=COLORS["bg_card"],
            fg=COLORS["success"],
            font=(FONT_UI, 9, "bold"),
        ).pack(side="left")

        tk.Button(
            f_inner,
            text="Guardar configuración",
            command=self._on_save_settings,
            bg=COLORS["cyan"],
            fg=COLORS["bg_main"],
            activebackground=COLORS["cyan_hover"],
            activeforeground=COLORS["bg_main"],
            relief="flat",
            bd=0,
            padx=20,
            pady=8,
            font=(FONT_UI, 9, "bold"),
            cursor="hand2",
        ).pack(side="right")

    # ------------------------------------------------------------------
    # Pestaña 3: Aplicaciones, alias de carpetas y sitios favoritos
    # ------------------------------------------------------------------
    def _voice_profiles(self) -> list[dict[str, str]]:
        profiles = [dict(item) for item in self.config.voice_profiles if isinstance(item, dict)]
        if not profiles and self.config.local_voice_audio:
            voice_id = (getattr(self.config, "elevenlabs_voice_id", "") or "").strip()
            fish_key = (getattr(self.config, "fish_api_key", "") or "").strip()
            profiles.append({
                "name": self.config.voice_profile_name or "Mi voz",
                "audio": self.config.local_voice_audio,
                "transcript": self.config.local_voice_transcript,
                "style": self.config.voice_style,
                "voice_id": voice_id,
                "fish_free": "1" if (self.config.local_voice_audio and not voice_id and fish_key) else "",
            })
            self.config.voice_profiles = profiles
        return profiles

    def _refresh_voice_profiles(self, select_index: int | None = None) -> None:
        if not hasattr(self, "voice_profile_combo"):
            return
        profiles = self._voice_profiles()
        choices: dict[str, int] = {}
        for index, profile in enumerate(profiles):
            name = profile.get("name", "Perfil de voz")
            source = "ElevenLabs" if profile.get("voice_id") else ("Fish Audio gratis" if profile.get("fish_free") else "estilo local")
            choices[f"{index + 1}. {name}  ·  {source}"] = index
        self._profile_choice_indices = choices
        self.voice_profile_combo.configure(values=list(choices))
        if profiles:
            if select_index is None:
                select_index = next((i for i, p in enumerate(profiles) if self._is_active_voice_profile(p)), 0)
            index = max(0, min(select_index, len(profiles) - 1))
            self.voice_profile_choice_var.set(next(label for label, i in choices.items() if i == index))
            self._show_selected_voice_profile()
        else:
            self.voice_profile_choice_var.set("")
            self.voice_profile_preview.configure(text="Aún no hay perfiles guardados.")

    def _selected_voice_profile(self) -> dict[str, str] | None:
        index = self._profile_choice_indices.get(self.voice_profile_choice_var.get())
        profiles = self._voice_profiles()
        return profiles[index] if index is not None and index < len(profiles) else None

    @staticmethod
    def _voice_name_key(name: str) -> str:
        return " ".join(name.split()).casefold()

    def _is_active_voice_profile(self, profile: dict[str, str]) -> bool:
        profile_audio = (profile.get("audio") or "").strip()
        active_audio = (self.config.local_voice_audio or "").strip()
        if profile_audio and active_audio and profile_audio == active_audio:
            return True
        profile_voice_id = (profile.get("voice_id") or "").strip()
        active_voice_id = (self.config.elevenlabs_voice_id or "").strip()
        if profile_voice_id and active_voice_id and profile_voice_id == active_voice_id:
            return True
        profile_name = (profile.get("name") or "").strip()
        active_name = (self.config.voice_profile_name or "").strip()
        if profile_name and active_name and self._voice_name_key(profile_name) == self._voice_name_key(active_name):
            return True
        return False

    def _sync_profile_voice_ui(self, selected_voice: str | None = None) -> None:
        has_voice_profile = bool(self.config.local_voice_audio or self.config.elevenlabs_voice_id)
        profile_label = self._profile_voice_label()
        target_voice = (
            selected_voice if selected_voice is not None else self._voice_choice_for_config()
        ).strip()

        raw_values = self.tts_voice_combo.cget("values") if hasattr(self, "tts_voice_combo") else []
        if isinstance(raw_values, str):
            existing = [raw_values] if raw_values.strip() else []
        else:
            existing = list(raw_values) if raw_values else []

        values = [
            str(v).strip()
            for v in existing
            if str(v).strip() and not self._is_profile_voice_choice(str(v))
        ]
        if has_voice_profile and profile_label not in values:
            values.insert(0, profile_label)
        if target_voice and target_voice not in values:
            values.insert(0, target_voice)
        if not values:
            values = ["es-MX-JorgeNeural"]

        if hasattr(self, "tts_voice_combo"):
            self.tts_voice_combo.configure(values=values)
        if hasattr(self, "tts_voice_var"):
            self.tts_voice_var.set(target_voice or values[0])
        self._rebuild_voice_cards(values)
        if (
            hasattr(self, "tts_engines_info_var")
            and self.config.tts_engine == "elevenlabs"
            and self.config.elevenlabs_voice_id
        ):
            self.tts_engines_info_var.set(
                f"Perfil activo: {self.config.voice_profile_name or 'voz personal'} (ElevenLabs API)"
            )

    def _rename_voice_profile(self) -> None:
        index = self._profile_choice_indices.get(self.voice_profile_choice_var.get())
        profiles = self._voice_profiles()
        if index is None or index >= len(profiles):
            return
        name = simpledialog.askstring("Renombrar perfil", "Nuevo nombre del perfil", initialvalue=profiles[index].get("name", ""), parent=self.root)
        if name is None:
            return
        name = name.strip()[:80]
        if not name or any(i != index and self._voice_name_key(p.get("name", "")) == self._voice_name_key(name) for i, p in enumerate(profiles)):
            messagebox.showwarning("Nombre no disponible", "Elige un nombre distinto y no vacío.", parent=self.root)
            return
        was_active = self._is_active_voice_profile(profiles[index])
        profiles[index]["name"] = name
        self.config.voice_profiles = profiles
        if was_active:
            self.config.voice_profile_name = name
            self.voice_profile_name_var.set(name)
            if self.config.tts_engine in {"fish_free", "elevenlabs", "local_clone"} or self._is_profile_voice_choice(self.config.tts_voice):
                self.config.tts_voice = self._profile_voice_label()
        save_config(self.config, self.config_path)
        self._propagate_config()
        self._refresh_voice_profiles(index)
        if was_active:
            self._sync_profile_voice_ui(self.config.tts_voice)

    def _delete_voice_profile(self) -> None:
        index = self._profile_choice_indices.get(self.voice_profile_choice_var.get())
        profiles = self._voice_profiles()
        if index is None or index >= len(profiles):
            return
        profile = profiles[index]
        if not messagebox.askyesno("Eliminar perfil", f"¿Eliminar «{profile.get('name', 'Perfil de voz')}» de la lista? Los archivos de audio se conservarán.", parent=self.root):
            return
        was_active = self._is_active_voice_profile(profile)
        del profiles[index]
        self.config.voice_profiles = profiles
        if was_active:
            self.config.local_voice_audio = ""
            self.config.local_voice_transcript = ""
            self.config.voice_profile_name = ""
            self.config.voice_style = ""
            self.config.elevenlabs_voice_id = ""
            self.config.tts_engine = "auto"
            self.config.tts_voice = "es-MX-JorgeNeural"
            self.tts_engine_var.set(TTS_ENGINE_LABELS["auto"])
            self.tts_voice_var.set(self.config.tts_voice)
            self.voice_profile_name_var.set("")
        save_config(self.config, self.config_path)
        self._propagate_config()
        self._refresh_voice_profiles()
        if was_active:
            self._sync_profile_voice_ui(self.config.tts_voice)
        self.settings_feedback_var.set("Perfil eliminado de la lista.")

    def _resolve_voice_profile_name(self, name: str) -> tuple[str, int | None] | None:
        profiles = self._voice_profiles()
        name = name.strip()[:80] or "Mi voz"
        while True:
            matches = [i for i, p in enumerate(profiles) if self._voice_name_key(p.get("name", "")) == self._voice_name_key(name)]
            if not matches:
                return name, None
            selected = self._profile_choice_indices.get(self.voice_profile_choice_var.get())
            index = selected if selected in matches else matches[0]
            answer = messagebox.askyesnocancel(
                "Nombre de voz existente",
                f"Ya existe «{name}» (perfil {index + 1}).\nSí reemplaza ese perfil. No permite escribir otro nombre. Cancelar detiene la creación.",
                parent=self.root,
            )
            if answer is None:
                return None
            if answer:
                return name, index
            new_name = simpledialog.askstring("Nuevo nombre", "Escribe un nombre diferente", initialvalue=name, parent=self.root)
            if new_name is None:
                return None
            if new_name.strip():
                name = new_name.strip()[:80]

    @staticmethod
    def _format_voice_profile_preview(profile: dict[str, str]) -> str:
        parts: list[str] = []
        attitude = (profile.get("attitude_summary") or "").strip()
        style = (profile.get("style") or "").strip()
        if attitude:
            parts.append(f"Actitud: {attitude}")
        if style and style != attitude:
            parts.append(style)
        meta_items: list[str] = []
        if (profile.get("register") or "").strip():
            meta_items.append(f"Registro: {profile['register'].strip()}")
        if (profile.get("energy") or "").strip():
            meta_items.append(f"Energía: {profile['energy'].strip()}")
        if (profile.get("pace") or "").strip():
            meta_items.append(f"Ritmo: {profile['pace'].strip()}")
        if meta_items:
            parts.append(" · ".join(meta_items))
        catchphrases = (profile.get("catchphrases") or "").strip()
        if catchphrases:
            parts.append(f"Expresiones: {catchphrases}")
        return "\n".join(parts) if parts else "Sin descripción de estilo."

    @staticmethod
    def _normalize_voice_profile_metadata(analysis: dict[str, Any]) -> dict[str, str]:
        raw_transcript = str(analysis.get("transcript", "") or "")
        cleaned_transcript = re.sub(
            r"\[(?:inaudible|ininteligible|ruido|m[uú]sica|silencio|blank_audio|no_speech|applause|laughter)[^\]]*\]",
            " ",
            raw_transcript,
            flags=re.IGNORECASE,
        )
        transcript = re.sub(r"\s+", " ", cleaned_transcript).strip()[:8000]
        style = str(analysis.get("style", "") or "").strip()[:900]
        attitude_summary = str(analysis.get("attitude_summary", "") or "").strip()[:180]
        if not attitude_summary and style:
            attitude_summary = style[:180].rstrip()

        reg_raw = str(analysis.get("register", "") or "").strip().lower()
        register = reg_raw if reg_raw in {"cercano", "directo", "neutro", "formal"} else ""

        eng_raw = str(analysis.get("energy", "") or "").strip().lower()
        energy = eng_raw if eng_raw in {"baja", "media", "alta"} else ""

        pace_raw = str(analysis.get("pace", "") or "").strip().lower().replace("á", "a")
        pace = pace_raw if pace_raw in {"lento", "normal", "rapido"} else ""

        catchphrases = str(analysis.get("catchphrases", "") or "").strip()[:240]

        tag_raw = str(analysis.get("tts_style_tag", "") or "").strip().lower()
        tts_style_tag = tag_raw if re.fullmatch(r"[a-z]{2,24}", tag_raw) else ""

        return {
            "transcript": transcript,
            "style": style,
            "attitude_summary": attitude_summary,
            "register": register,
            "energy": energy,
            "pace": pace,
            "catchphrases": catchphrases,
            "tts_style_tag": tts_style_tag,
        }

    def _show_selected_voice_profile(self, _event: Any = None) -> None:
        profile = self._selected_voice_profile()
        if profile:
            self.voice_profile_preview.configure(
                text=self._format_voice_profile_preview(profile)
            )

    def _activate_selected_voice_profile(self) -> None:
        profile = self._selected_voice_profile()
        if not profile:
            return
        self.config.voice_profile_name = profile.get("name", "")
        self.config.local_voice_audio = profile.get("audio", "")
        self.config.local_voice_transcript = profile.get("transcript", "")
        self.config.voice_style = profile.get("style") or profile.get("attitude_summary", "")
        self.config.elevenlabs_voice_id = profile.get("voice_id", "")
        if profile.get("fish_free"):
            self.config.tts_engine = "fish_free"
            self.config.tts_voice = self._profile_voice_label()
            self.tts_engine_var.set(TTS_ENGINE_LABELS["fish_free"])
        elif self.config.elevenlabs_voice_id:
            self.config.tts_engine = "elevenlabs"
            self.config.tts_voice = self._profile_voice_label()
            self.tts_engine_var.set(TTS_ENGINE_LABELS["elevenlabs"])
        else:
            self.config.tts_engine = "auto"
            self.config.tts_voice = "es-MX-JorgeNeural"
            self.tts_engine_var.set(TTS_ENGINE_LABELS["auto"])
        self.voice_profile_name_var.set(self.config.voice_profile_name)
        save_config(self.config, self.config_path)
        self._propagate_config()
        self._sync_profile_voice_ui(self.config.tts_voice)
        self.settings_feedback_var.set(f"Perfil «{self.config.voice_profile_name}» activo.")

    def _build_apps_tab(self, parent: tk.Frame) -> None:
        tab = tk.Frame(parent, bg=COLORS["bg_main"])
        self._tab_frames["apps"] = tab

        scroll_host, content = self._create_scrollable_container(tab)
        scroll_host.pack(fill="both", expand=True)

        # Tarjeta 1: Aplicaciones detectadas
        card_apps = self._create_card(
            content,
            "APLICACIONES DETECTADAS EN WINDOWS",
            "Índice automático de programas Win32, juegos (Minecraft), Menú Inicio y Microsoft Store.",
        )

        toolbar = tk.Frame(card_apps, bg=COLORS["bg_card"])
        toolbar.pack(fill="x", pady=(4, 8))

        self._make_dark_entry(toolbar, self.app_filter_var).pack(
            side="left", fill="x", expand=True, ipady=5
        )
        self.app_filter_var.trace_add("write", lambda *_: self._filter_apps_list())

        tk.Button(
            toolbar,
            text="↻ Actualizar índice",
            command=self._refresh_apps_async,
            bg=COLORS["bg_input"],
            fg=COLORS["cyan"],
            activebackground=COLORS["bg_hover"],
            activeforeground=COLORS["cyan"],
            relief="flat",
            bd=0,
            padx=12,
            pady=6,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        ).pack(side="left", padx=(8, 6))

        tk.Button(
            toolbar,
            text="▶ Abrir",
            command=self._open_selected_app,
            bg=COLORS["cyan"],
            fg=COLORS["bg_main"],
            activebackground=COLORS["cyan_hover"],
            activeforeground=COLORS["bg_main"],
            relief="flat",
            bd=0,
            padx=12,
            pady=6,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        ).pack(side="left")

        tk.Label(
            card_apps,
            textvariable=self.app_count_var,
            bg=COLORS["bg_card"],
            fg=COLORS["text_muted"],
            font=(FONT_UI, 8),
        ).pack(anchor="w", pady=(0, 6))

        list_wrap = tk.Frame(card_apps, bg=COLORS["bg_card"])
        list_wrap.pack(fill="x")

        self.apps_listbox = tk.Listbox(
            list_wrap,
            height=8,
            bg=COLORS["bg_input"],
            fg=COLORS["text"],
            selectbackground=COLORS["cyan_dim"],
            selectforeground=COLORS["cyan"],
            relief="flat",
            bd=0,
            font=(FONT_UI, 9),
            highlightbackground=COLORS["border"],
            highlightthickness=1,
        )
        apps_scroll = ttk.Scrollbar(
            list_wrap,
            orient="vertical",
            command=self.apps_listbox.yview,
            style="Dark.Vertical.TScrollbar",
        )
        self.apps_listbox.configure(yscrollcommand=apps_scroll.set)
        apps_scroll.pack(side="right", fill="y")
        self.apps_listbox.pack(side="left", fill="both", expand=True)
        self.apps_listbox.bind(
            "<Double-Button-1>", lambda _e: self._open_selected_app()
        )

        # Tarjeta 2: Alias de aplicaciones favoritas
        card_alias = self._create_card(
            content,
            "ALIAS DE APLICACIONES FAVORITAS",
            'Asocia un nombre corto (ej. "mi juego" o "mi editor") a una app o ruta .exe.',
        )

        a_form = tk.Frame(card_alias, bg=COLORS["bg_card"])
        a_form.pack(fill="x", pady=(4, 8))

        tk.Label(
            a_form,
            text="Alias:",
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 8),
        ).pack(side="left", padx=(0, 6))
        self._make_dark_entry(a_form, self.alias_name_var, width=16).pack(
            side="left", ipady=5, padx=(0, 10)
        )

        tk.Label(
            a_form,
            text="App o ruta:",
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 8),
        ).pack(side="left", padx=(0, 6))
        self._make_dark_entry(a_form, self.alias_target_var).pack(
            side="left", fill="x", expand=True, ipady=5, padx=(0, 6)
        )

        tk.Button(
            a_form,
            text="...",
            command=self._browse_app_executable,
            bg=COLORS["bg_input"],
            fg=COLORS["text"],
            activebackground=COLORS["bg_hover"],
            activeforeground=COLORS["cyan"],
            relief="flat",
            bd=0,
            padx=9,
            pady=5,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        ).pack(side="left", padx=(0, 6))

        tk.Button(
            a_form,
            text="+ Agregar",
            command=self._add_custom_alias,
            bg=COLORS["cyan"],
            fg=COLORS["bg_main"],
            activebackground=COLORS["cyan_hover"],
            activeforeground=COLORS["bg_main"],
            relief="flat",
            bd=0,
            padx=12,
            pady=5,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        ).pack(side="left")

        self.alias_listbox = tk.Listbox(
            card_alias,
            height=4,
            bg=COLORS["bg_input"],
            fg=COLORS["text"],
            selectbackground=COLORS["magenta_dim"],
            selectforeground=COLORS["text"],
            relief="flat",
            bd=0,
            font=(FONT_MONO, 9),
            highlightbackground=COLORS["border"],
            highlightthickness=1,
        )
        self.alias_listbox.pack(fill="x", pady=(0, 6))

        tk.Button(
            card_alias,
            text="Eliminar alias seleccionado",
            command=self._delete_custom_alias,
            bg=COLORS["bg_input"],
            fg=COLORS["magenta"],
            activebackground=COLORS["magenta_dim"],
            activeforeground=COLORS["text"],
            relief="flat",
            bd=0,
            padx=10,
            pady=5,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        ).pack(anchor="e")

        # Tarjeta 3: Alias de carpetas personalizadas
        card_folders = self._create_card(
            content,
            "ALIAS DE CARPETAS PERSONALIZADAS",
            'Añade accesos rápidos a carpetas frecuentes (ej. "mods" -> C:\\...\\.minecraft\\mods).',
        )

        f_form = tk.Frame(card_folders, bg=COLORS["bg_card"])
        f_form.pack(fill="x", pady=(4, 8))

        tk.Label(
            f_form,
            text="Alias:",
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 8),
        ).pack(side="left", padx=(0, 6))
        self._make_dark_entry(f_form, self.folder_alias_var, width=16).pack(
            side="left", ipady=5, padx=(0, 10)
        )

        tk.Label(
            f_form,
            text="Carpeta:",
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 8),
        ).pack(side="left", padx=(0, 6))
        self._make_dark_entry(f_form, self.folder_path_var).pack(
            side="left", fill="x", expand=True, ipady=5, padx=(0, 6)
        )

        tk.Button(
            f_form,
            text="...",
            command=self._browse_folder_path,
            bg=COLORS["bg_input"],
            fg=COLORS["text"],
            activebackground=COLORS["bg_hover"],
            activeforeground=COLORS["cyan"],
            relief="flat",
            bd=0,
            padx=9,
            pady=5,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        ).pack(side="left", padx=(0, 6))

        tk.Button(
            f_form,
            text="+ Agregar",
            command=self._add_custom_folder,
            bg=COLORS["cyan"],
            fg=COLORS["bg_main"],
            activebackground=COLORS["cyan_hover"],
            activeforeground=COLORS["bg_main"],
            relief="flat",
            bd=0,
            padx=12,
            pady=5,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        ).pack(side="left")

        self.folders_listbox = tk.Listbox(
            card_folders,
            height=4,
            bg=COLORS["bg_input"],
            fg=COLORS["text"],
            selectbackground=COLORS["magenta_dim"],
            selectforeground=COLORS["text"],
            relief="flat",
            bd=0,
            font=(FONT_MONO, 9),
            highlightbackground=COLORS["border"],
            highlightthickness=1,
        )
        self.folders_listbox.pack(fill="x", pady=(0, 6))

        f_btns = tk.Frame(card_folders, bg=COLORS["bg_card"])
        f_btns.pack(fill="x")

        tk.Button(
            f_btns,
            text="📂 Abrir carpeta seleccionada",
            command=self._open_selected_custom_folder,
            bg=COLORS["bg_input"],
            fg=COLORS["cyan"],
            activebackground=COLORS["bg_hover"],
            activeforeground=COLORS["cyan"],
            relief="flat",
            bd=0,
            padx=10,
            pady=5,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        ).pack(side="left")

        tk.Button(
            f_btns,
            text="Eliminar carpeta seleccionada",
            command=self._delete_custom_folder,
            bg=COLORS["bg_input"],
            fg=COLORS["magenta"],
            activebackground=COLORS["magenta_dim"],
            activeforeground=COLORS["text"],
            relief="flat",
            bd=0,
            padx=10,
            pady=5,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        ).pack(side="right")

        # Tarjeta 4: Sitios web favoritos
        card_sites = self._create_card(
            content,
            "SITIOS WEB FAVORITOS",
            'Guarda tus páginas frecuentes para decir "entra a <nombre>" en Opera GX o tu navegador.',
        )

        s_form = tk.Frame(card_sites, bg=COLORS["bg_card"])
        s_form.pack(fill="x", pady=(4, 8))

        tk.Label(
            s_form,
            text="Nombre:",
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 8),
        ).pack(side="left", padx=(0, 6))
        self._make_dark_entry(s_form, self.site_name_var, width=16).pack(
            side="left", ipady=5, padx=(0, 10)
        )

        tk.Label(
            s_form,
            text="URL:",
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 8),
        ).pack(side="left", padx=(0, 6))
        self._make_dark_entry(s_form, self.site_url_var).pack(
            side="left", fill="x", expand=True, ipady=5, padx=(0, 6)
        )

        tk.Button(
            s_form,
            text="+ Agregar",
            command=self._add_custom_site,
            bg=COLORS["cyan"],
            fg=COLORS["bg_main"],
            activebackground=COLORS["cyan_hover"],
            activeforeground=COLORS["bg_main"],
            relief="flat",
            bd=0,
            padx=12,
            pady=5,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        ).pack(side="left")

        self.sites_listbox = tk.Listbox(
            card_sites,
            height=4,
            bg=COLORS["bg_input"],
            fg=COLORS["text"],
            selectbackground=COLORS["magenta_dim"],
            selectforeground=COLORS["text"],
            relief="flat",
            bd=0,
            font=(FONT_MONO, 9),
            highlightbackground=COLORS["border"],
            highlightthickness=1,
        )
        self.sites_listbox.pack(fill="x", pady=(0, 6))

        tk.Button(
            card_sites,
            text="Eliminar sitio seleccionado",
            command=self._delete_custom_site,
            bg=COLORS["bg_input"],
            fg=COLORS["magenta"],
            activebackground=COLORS["magenta_dim"],
            activeforeground=COLORS["text"],
            relief="flat",
            bd=0,
            padx=10,
            pady=5,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        ).pack(anchor="e")

        # Tarjeta 5: Memoria aprendida y almacenamiento local
        card_memory = self._create_card(
            content,
            "MEMORIA APRENDIDA Y ALMACENAMIENTO LOCAL",
            "Todo lo que Jarvis aprende (frases, recuerdos e historial) se guarda localmente en tu carpeta.",
        )

        memory_paths_lbl = tk.Label(
            card_memory,
            textvariable=self.memory_paths_var,
            bg=COLORS["bg_input"],
            fg=COLORS["text_sec"],
            font=(FONT_MONO, 8),
            anchor="w",
            justify="left",
            padx=10,
            pady=6,
            wraplength=560,
        )
        memory_paths_lbl.pack(fill="x", pady=(0, 6))
        self._bind_wraplength(memory_paths_lbl, card_memory, margin=24)

        tk.Label(
            card_memory,
            textvariable=self.memory_counts_var,
            bg=COLORS["bg_card"],
            fg=COLORS["cyan"],
            font=(FONT_UI, 9, "bold"),
        ).pack(anchor="w", pady=(0, 4))

        memory_light_lbl = tk.Label(
            card_memory,
            textvariable=self.memory_light_var,
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 8),
            anchor="w",
            justify="left",
            wraplength=560,
        )
        memory_light_lbl.pack(fill="x", pady=(0, 8))
        self._bind_wraplength(memory_light_lbl, card_memory, margin=24)

        # Formulario rápido: Enseñar frase ("Cuando diga..." -> "Acción")
        m_phrase_form = tk.Frame(card_memory, bg=COLORS["bg_card"])
        m_phrase_form.pack(fill="x", pady=(0, 6))

        tk.Label(
            m_phrase_form,
            text="Cuando diga:",
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 8),
        ).pack(side="left", padx=(0, 6))
        self._make_dark_entry(m_phrase_form, self.memory_trigger_var, width=18).pack(
            side="left", ipady=5, padx=(0, 8)
        )

        tk.Label(
            m_phrase_form,
            text="Acción:",
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 8),
        ).pack(side="left", padx=(0, 6))
        self._make_dark_entry(m_phrase_form, self.memory_command_var).pack(
            side="left", fill="x", expand=True, ipady=5, padx=(0, 6)
        )

        tk.Button(
            m_phrase_form,
            text="+ Enseñar frase",
            command=self._add_learned_phrase,
            bg=COLORS["cyan"],
            fg=COLORS["bg_main"],
            activebackground=COLORS["cyan_hover"],
            activeforeground=COLORS["bg_main"],
            relief="flat",
            bd=0,
            padx=10,
            pady=5,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        ).pack(side="left")

        # Formulario rápido: Guardar recuerdo
        m_fact_form = tk.Frame(card_memory, bg=COLORS["bg_card"])
        m_fact_form.pack(fill="x", pady=(0, 8))

        tk.Label(
            m_fact_form,
            text="Recuerda que:",
            bg=COLORS["bg_card"],
            fg=COLORS["text_sec"],
            font=(FONT_UI, 8),
        ).pack(side="left", padx=(0, 6))
        self._make_dark_entry(m_fact_form, self.memory_fact_var).pack(
            side="left", fill="x", expand=True, ipady=5, padx=(0, 6)
        )

        tk.Button(
            m_fact_form,
            text="+ Guardar recuerdo",
            command=self._add_memory_fact,
            bg=COLORS["violet"],
            fg=COLORS["text"],
            activebackground=COLORS["violet_hover"],
            activeforeground=COLORS["text"],
            relief="flat",
            bd=0,
            padx=10,
            pady=5,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        ).pack(side="left")

        self.memory_listbox = tk.Listbox(
            card_memory,
            height=5,
            bg=COLORS["bg_input"],
            fg=COLORS["text"],
            selectbackground=COLORS["cyan_dim"],
            selectforeground=COLORS["cyan"],
            relief="flat",
            bd=0,
            font=(FONT_MONO, 9),
            highlightbackground=COLORS["border"],
            highlightthickness=1,
        )
        self.memory_listbox.pack(fill="x", pady=(0, 6))

        m_btns = tk.Frame(card_memory, bg=COLORS["bg_card"])
        m_btns.pack(fill="x")

        tk.Button(
            m_btns,
            text="↻ Actualizar",
            command=self._refresh_memory_view,
            bg=COLORS["bg_input"],
            fg=COLORS["cyan"],
            activebackground=COLORS["bg_hover"],
            activeforeground=COLORS["cyan"],
            relief="flat",
            bd=0,
            padx=10,
            pady=5,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        ).pack(side="left", padx=(0, 6))

        tk.Button(
            m_btns,
            text="📂 Abrir carpeta de datos",
            command=self._open_data_folder,
            bg=COLORS["bg_input"],
            fg=COLORS["text"],
            activebackground=COLORS["bg_hover"],
            activeforeground=COLORS["cyan"],
            relief="flat",
            bd=0,
            padx=10,
            pady=5,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        ).pack(side="left")

        tk.Button(
            m_btns,
            text="Eliminar seleccionado",
            command=self._delete_selected_memory,
            bg=COLORS["bg_input"],
            fg=COLORS["magenta"],
            activebackground=COLORS["magenta_dim"],
            activeforeground=COLORS["text"],
            relief="flat",
            bd=0,
            padx=10,
            pady=5,
            font=(FONT_UI, 8, "bold"),
            cursor="hand2",
        ).pack(side="right")

        self._refresh_custom_lists()
        self._refresh_memory_view()

    # ------------------------------------------------------------------
    # Auxiliares de UI
    # ------------------------------------------------------------------
    def _create_scrollable_container(
        self, parent: tk.Frame
    ) -> tuple[tk.Frame, tk.Frame]:
        host = tk.Frame(parent, bg=COLORS["bg_main"])
        canvas = tk.Canvas(
            host,
            bg=COLORS["bg_main"],
            highlightthickness=0,
            bd=0,
            yscrollincrement=24,
        )
        scrollbar = ttk.Scrollbar(
            host,
            orient="vertical",
            command=canvas.yview,
            style="Dark.Vertical.TScrollbar",
        )
        inner = tk.Frame(canvas, bg=COLORS["bg_main"])
        window_id = canvas.create_window((0, 0), window=inner, anchor="nw")

        inner.bind(
            "<Configure>",
            lambda _e: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        canvas.bind(
            "<Configure>",
            lambda e: canvas.itemconfigure(window_id, width=e.width),
        )
        canvas.configure(yscrollcommand=scrollbar.set)
        self._scroll_canvases.append(canvas)

        # Keep one global wheel handler and route each event to the canvas under
        # the pointer. Per-panel bind_all/unbind_all handlers interfere with one
        # another when moving between notebook tabs or child widgets.
        if not self._scroll_wheel_bound:
            self.root.bind_all("<MouseWheel>", self._on_scroll_mousewheel, add="+")
            self.root.bind_all("<Button-4>", self._on_scroll_mousewheel, add="+")
            self.root.bind_all("<Button-5>", self._on_scroll_mousewheel, add="+")
            self._scroll_wheel_bound = True

        scrollbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True, padx=(0, 6))
        return host, inner

    def _on_scroll_mousewheel(self, event: tk.Event) -> None:
        widget_path = str(getattr(event, "widget", ""))
        target = next(
            (
                canvas
                for canvas in reversed(self._scroll_canvases)
                if canvas.winfo_ismapped()
                and (widget_path == str(canvas) or widget_path.startswith(f"{canvas}."))
            ),
            None,
        )
        if target is None:
            return

        number = getattr(event, "num", None)
        if number == 4:
            delta = -1
        elif number == 5:
            delta = 1
        else:
            wheel_delta = getattr(event, "delta", 0) or 0
            if abs(wheel_delta) >= 120:
                delta = int(-wheel_delta / 120)
            else:
                delta = -1 if wheel_delta > 0 else 1 if wheel_delta < 0 else 0
        if delta:
            target.yview_scroll(delta, "units")
            return "break"

    def _create_card(self, parent: tk.Frame, title: str, subtitle: str) -> tk.Frame:
        outer = tk.Frame(
            parent,
            bg=COLORS["bg_card"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
        )
        outer.pack(fill="x", pady=(0, 12))

        inner = tk.Frame(outer, bg=COLORS["bg_card"])
        inner.pack(fill="both", expand=True, padx=16, pady=14)

        tk.Label(
            inner,
            text=title,
            bg=COLORS["bg_card"],
            fg=COLORS["cyan"],
            font=(FONT_UI, 9, "bold"),
        ).pack(anchor="w")

        tk.Label(
            inner,
            text=subtitle,
            bg=COLORS["bg_card"],
            fg=COLORS["text_muted"],
            font=(FONT_UI, 8),
        ).pack(anchor="w", pady=(1, 10))

        return inner

    @staticmethod
    def _make_dark_entry(
        parent: tk.Widget,
        variable: tk.StringVar,
        width: int | None = None,
        show: str = "",
    ) -> tk.Entry:
        kwargs: dict[str, Any] = {
            "textvariable": variable,
            "bg": COLORS["bg_input"],
            "fg": COLORS["text"],
            "insertbackground": COLORS["cyan"],
            "relief": "flat",
            "bd": 0,
            "font": (FONT_UI, 9),
            "highlightbackground": COLORS["border"],
            "highlightcolor": COLORS["cyan"],
            "highlightthickness": 1,
        }
        if width is not None:
            kwargs["width"] = width
        if show:
            kwargs["show"] = show
        return tk.Entry(parent, **kwargs)

    @staticmethod
    def _bind_hover(
        widget: tk.Widget,
        normal_bg: str,
        hover_bg: str,
        normal_fg: str | None = None,
        hover_fg: str | None = None,
    ) -> None:
        def _on_enter(_event: tk.Event) -> None:
            if str(widget.cget("state")) == "disabled":
                return
            cfg: dict[str, Any] = {"background": hover_bg}
            if hover_fg is not None:
                cfg["foreground"] = hover_fg
            widget.configure(**cfg)

        def _on_leave(_event: tk.Event) -> None:
            cfg: dict[str, Any] = {"background": normal_bg}
            if normal_fg is not None:
                cfg["foreground"] = normal_fg
            widget.configure(**cfg)

        widget.bind("<Enter>", _on_enter, add="+")
        widget.bind("<Leave>", _on_leave, add="+")

    @staticmethod
    def _bind_wraplength(
        label: tk.Label,
        container: tk.Widget,
        margin: int = 36,
        min_wrap: int = 240,
    ) -> None:
        def _update_wrap(event: tk.Event) -> None:
            if event.width > 40:
                label.configure(wraplength=max(min_wrap, event.width - margin))

        container.bind("<Configure>", _update_wrap, add="+")

    def _switch_tab(self, tab_key: str) -> None:
        self._current_tab = tab_key
        for key, frame in self._tab_frames.items():
            if key == tab_key:
                frame.pack(fill="both", expand=True)
            else:
                frame.pack_forget()
        for key, btn in self._tab_buttons.items():
            indicator = self._tab_indicators.get(key)
            if key == tab_key:
                btn.configure(bg=COLORS["cyan_dim"], fg=COLORS["cyan"])
                if indicator is not None:
                    indicator.configure(bg=COLORS["cyan"])
            else:
                btn.configure(bg=COLORS["bg_header"], fg=COLORS["text_sec"])
                if indicator is not None:
                    indicator.configure(bg=COLORS["bg_header"])
        ui_cfg = getattr(self.config, "ui_customization", None)
        if isinstance(ui_cfg, dict) and hasattr(self, "_canvas_area"):
            self._repack_body_layout(ui_cfg)
            self._repack_chat_blocks(ui_cfg)

    # ------------------------------------------------------------------
    # Modo Editor de interfaz en vivo
    # ------------------------------------------------------------------
    def _create_sidebar_edit_bar(self, parent: tk.Widget) -> tk.Frame:
        bar = tk.Frame(parent, bg=COLORS["cyan_dim"], cursor="fleur")
        tk.Label(
            bar,
            text="⋮⋮ PANEL LATERAL / ORBE",
            bg=COLORS["cyan_dim"],
            fg=COLORS["cyan"],
            font=(FONT_UI, 7, "bold"),
            padx=8,
            pady=3,
            cursor="fleur",
        ).pack(side="left")
        return bar

    def _init_freeform_controllers(self) -> None:
        if not hasattr(self, "_canvas_area"):
            return
        self._panel_controllers.clear()
        panels: dict[str, tk.Widget] = {}
        if hasattr(self, "_sidebar"):
            panels["sidebar"] = self._sidebar
        for k, w in self._chat_blocks.items():
            panels[k] = w

        for key, widget in panels.items():
            drag_bar = self._block_edit_bars.get(key)
            if drag_bar is None:
                continue
            self._panel_controllers[key] = FreeformPanelController(
                key,
                widget,
                self._canvas_area,
                drag_bar,
                get_rect=self._get_panel_rect,
                get_snap=lambda: bool(self.config.ui_customization.get("snap_to_grid", True)),
                on_interaction_start=self._on_panel_interaction_start,
                on_rect_live=self._on_panel_rect_live,
                on_rect_commit=self._on_panel_rect_commit,
            )

    def _get_panel_rect(self, panel_key: str) -> dict[str, float]:
        layout = self.config.ui_customization.get("free_layout", {})
        if isinstance(layout, dict) and panel_key in layout:
            return dict(layout[panel_key])
        return dict(DEFAULT_FREE_LAYOUT.get(panel_key, {"x": 0.2, "y": 0.2, "w": 0.4, "h": 0.3}))

    def _capture_current_rects_into_free_layout(self) -> None:
        canvas = getattr(self, "_canvas_area", None)
        if canvas is None:
            return
        canvas.update_idletasks()
        cw = canvas.winfo_width()
        ch = canvas.winfo_height()
        if cw < 40 or ch < 40:
            return
        cx = canvas.winfo_rootx()
        cy = canvas.winfo_rooty()

        layout = copy.deepcopy(self.config.ui_customization.get("free_layout", DEFAULT_FREE_LAYOUT))
        panels: dict[str, tk.Widget] = {}
        if hasattr(self, "_sidebar"):
            panels["sidebar"] = self._sidebar
        panels.update(self._chat_blocks)

        for key, widget in panels.items():
            try:
                if not widget.winfo_ismapped():
                    continue
                wx = widget.winfo_rootx() - cx
                wy = widget.winfo_rooty() - cy
                ww = widget.winfo_width()
                wh = widget.winfo_height()
                if ww > 20 and wh > 20:
                    w = max(0.12, min(1.0, ww / float(cw)))
                    h = max(0.06, min(1.0, wh / float(ch)))
                    x = max(0.0, min(1.0 - w, wx / float(cw)))
                    y = max(0.0, min(1.0 - h, wy / float(ch)))
                    layout[key] = {
                        "x": round(x, 4),
                        "y": round(y, 4),
                        "w": round(w, 4),
                        "h": round(h, 4),
                    }
            except tk.TclError:
                continue
        self.config.ui_customization["free_layout"] = layout

    def _on_panel_interaction_start(self, panel_key: str) -> None:
        self._selected_panel_key = panel_key
        if self.config.ui_customization.get("layout_mode", "auto") != "free":
            self._capture_current_rects_into_free_layout()
            self.config.ui_customization["layout_mode"] = "free"
            self._repack_body_layout(self.config.ui_customization)
            self._repack_chat_blocks(self.config.ui_customization)
        for key, ctrl in self._panel_controllers.items():
            ctrl.set_active(
                self._editor_mode and self._current_tab == "chat",
                selected=(key == panel_key),
            )
        rect = self._get_panel_rect(panel_key)
        self._update_editor_coords_banner(panel_key, rect)
        if self._editor_panel is not None:
            self._editor_panel.set_selected_panel(panel_key, rect)

    def _on_panel_rect_live(self, panel_key: str, rect: dict[str, float]) -> None:
        self._update_editor_coords_banner(panel_key, rect)
        if self._editor_panel is not None:
            self._editor_panel.set_selected_panel(panel_key, rect)

    def _on_panel_rect_commit(self, panel_key: str, rect: dict[str, float]) -> None:
        layout = copy.deepcopy(self.config.ui_customization.get("free_layout", DEFAULT_FREE_LAYOUT))
        layout[panel_key] = dict(rect)
        self.config.ui_customization["free_layout"] = layout
        self.config.ui_customization["layout_mode"] = "free"
        self._update_editor_coords_banner(panel_key, rect)
        if self._editor_panel is not None:
            self._editor_panel.refresh_from_state(self.config.ui_customization, self.config.assistant_name)
            self._editor_panel.status_var.set("Cambios sin guardar")

    def _update_editor_coords_banner(self, panel_key: str, rect: dict[str, float]) -> None:
        label = PANEL_LABELS.get(panel_key, panel_key)
        xp = round(float(rect.get("x", 0.0)) * 100)
        yp = round(float(rect.get("y", 0.0)) * 100)
        wp = round(float(rect.get("w", 0.3)) * 100)
        hp = round(float(rect.get("h", 0.2)) * 100)
        self._editor_coords_var.set(f"{label}  ·  X: {xp}%  Y: {yp}%  ({wp}% × {hp}%)")

    def _create_block_edit_bar(
        self, parent: tk.Widget, block_key: str, *, hideable: bool
    ) -> tk.Frame:
        bar = tk.Frame(parent, bg=COLORS["cyan_dim"], cursor="fleur")
        label = CHAT_BLOCK_LABELS.get(block_key, block_key)
        tk.Label(
            bar,
            text=f"⋮⋮ {label.upper()}",
            bg=COLORS["cyan_dim"],
            fg=COLORS["cyan"],
            font=(FONT_UI, 7, "bold"),
            padx=8,
            pady=2,
            cursor="fleur",
        ).pack(side="left")

        if hideable:
            tk.Button(
                bar,
                text="Ocultar",
                command=lambda k=block_key: self._hide_chat_block(k),
                bg=COLORS["bg_input"],
                fg=COLORS["error"],
                relief="flat",
                bd=0,
                padx=6,
                pady=1,
                font=(FONT_UI, 7, "bold"),
                cursor="hand2",
            ).pack(side="right", padx=(2, 4), pady=1)

        tk.Button(
            bar,
            text="▼",
            command=lambda k=block_key: self._move_chat_block_inline(k, 1),
            bg=COLORS["bg_input"],
            fg=COLORS["cyan"],
            relief="flat",
            bd=0,
            padx=6,
            pady=1,
            font=(FONT_UI, 7, "bold"),
            cursor="hand2",
        ).pack(side="right", padx=2, pady=1)

        tk.Button(
            bar,
            text="▲",
            command=lambda k=block_key: self._move_chat_block_inline(k, -1),
            bg=COLORS["bg_input"],
            fg=COLORS["cyan"],
            relief="flat",
            bd=0,
            padx=6,
            pady=1,
            font=(FONT_UI, 7, "bold"),
            cursor="hand2",
        ).pack(side="right", padx=2, pady=1)

        return bar

    def _rebuild_quick_strip(self) -> None:
        strip = getattr(self, "_quick_strip_frame", None)
        if strip is None:
            return
        for child in strip.winfo_children():
            child.destroy()

        ui_cfg = getattr(self.config, "ui_customization", None) or default_ui_customization()
        actions = ui_cfg.get("quick_actions", [])
        radius = max(0, round(int(ui_cfg.get("corner_radius", 10)) * 0.8))
        font_scale = int(ui_cfg.get("font_scale", 0))
        chip_font = (FONT_UI, max(6, 8 + font_scale), "bold")

        for idx, action in enumerate(actions):
            if not isinstance(action, dict):
                continue
            label = str(action.get("label") or "").strip()
            cmd = str(action.get("command") or "").strip()
            if not label or not cmd:
                continue
            if cmd.startswith("__tab:"):
                target_tab = cmd.split(":", 1)[1].strip()
                callback: Callable[[], None] = lambda t=target_tab: self._switch_tab(t)
            else:
                callback = lambda c=cmd: self._submit_command(c)
            chip = RoundedButton(
                strip,
                text=label,
                command=callback,
                bg=COLORS["bg_card"],
                fg=COLORS["text_sec"],
                activebackground=COLORS["bg_hover"],
                activeforeground=COLORS["cyan"],
                border_color=COLORS["border"],
                radius=radius,
                pady=5,
                padx=10,
                font=chip_font,
                canvas_bg=COLORS["bg_main"],
            )
            chip.pack(side="left", padx=(0 if idx == 0 else 5, 0))

    def _move_chat_block_inline(self, block_key: str, delta: int) -> None:
        ui_cfg = copy.deepcopy(self.config.ui_customization)
        order = list(ui_cfg.get("chat_blocks_order", DEFAULT_CHAT_BLOCKS_ORDER))
        if block_key not in order:
            return
        idx = order.index(block_key)
        target = idx + delta
        if not (0 <= target < len(order)):
            return
        order[idx], order[target] = order[target], order[idx]
        ui_cfg["chat_blocks_order"] = order
        self.config.ui_customization = ui_cfg
        self._apply_ui_customization(save=False)
        if self._editor_panel is not None:
            self._editor_panel.refresh_from_state(self.config.ui_customization, self.config.assistant_name)

    def _hide_chat_block(self, block_key: str) -> None:
        toggle_map = {
            "summary": "show_summary_card",
            "quick_strip": "show_quick_strip",
        }
        flag = toggle_map.get(block_key)
        if not flag:
            return
        self.config.ui_customization[flag] = False
        self._apply_ui_customization(save=False)
        if self._editor_panel is not None:
            self._editor_panel.refresh_from_state(self.config.ui_customization, self.config.assistant_name)

    def _toggle_editor_mode(self) -> None:
        if not self._editor_mode:
            self._editor_snapshot = {
                "ui_customization": copy.deepcopy(self.config.ui_customization),
                "assistant_name": self.config.assistant_name,
            }
            self._editor_mode = True
            if self._editor_panel is None:
                self._editor_panel = UIEditorPanel(
                    self._body,
                    self.config.ui_customization,
                    self.config.assistant_name,
                    on_change=self._on_editor_change,
                    on_save=self._on_editor_save,
                    on_reset=self._on_editor_reset,
                    on_discard=self._on_editor_discard,
                    font_ui=FONT_UI,
                    font_mono=FONT_MONO,
                )
                capture_theme_roles(self._editor_panel, dict(MODERN_COLORS))
                if hasattr(self._editor_panel, "scroll_canvas"):
                    self._scroll_canvases.append(self._editor_panel.scroll_canvas)
            else:
                self._editor_panel.refresh_from_state(
                    self.config.ui_customization, self.config.assistant_name
                )
            self._editor_btn.configure(
                text="Listo",
                icon="check",
                bg=COLORS["cyan"],
                fg=COLORS["bg_main"],
                border_color=COLORS["cyan"],
            )
            self._apply_ui_customization(save=False)
        else:
            self._on_editor_save()
            self._editor_mode = False
            self._editor_snapshot = None
            self._editor_btn.configure(
                text="Editar",
                icon="edit",
                bg=COLORS["bg_input"],
                fg=COLORS["cyan"],
                border_color=COLORS["border"],
            )
            self._apply_ui_customization(save=False)

    def _on_editor_change(
        self, updated_ui_cfg: dict[str, Any], assistant_name: str | None = None
    ) -> None:
        prev_mode = self.config.ui_customization.get("layout_mode", "auto")
        new_mode = updated_ui_cfg.get("layout_mode", "auto")
        self.config.ui_customization = copy.deepcopy(updated_ui_cfg)
        if prev_mode == "auto" and new_mode == "free":
            if self.config.ui_customization.get("free_layout") == DEFAULT_FREE_LAYOUT:
                self._capture_current_rects_into_free_layout()
        if assistant_name is not None and assistant_name.strip():
            self.config.assistant_name = assistant_name.strip()
            self.name_var.set(self.config.assistant_name)
            self._update_window_title()
        self._apply_ui_customization(save=False)

    def _on_editor_save(self) -> None:
        try:
            save_config(self.config, self.config_path)
            self.substatus_var.set("Diseño guardado correctamente")
        except OSError:
            self.substatus_var.set("No se pudo guardar config.json")

    def _on_editor_discard(self) -> None:
        if self._editor_snapshot is not None:
            self.config.ui_customization = copy.deepcopy(
                self._editor_snapshot["ui_customization"]
            )
            self.config.assistant_name = self._editor_snapshot["assistant_name"]
            self.name_var.set(self.config.assistant_name)
            self._update_window_title()
        self._editor_mode = False
        self._editor_snapshot = None
        self._editor_btn.configure(
            text="Editar",
            icon="edit",
            bg=COLORS["bg_input"],
            fg=COLORS["cyan"],
            border_color=COLORS["border"],
        )
        self._apply_ui_customization(save=False)

    def _on_editor_reset(self) -> None:
        self.config.ui_customization = default_ui_customization()
        self._apply_ui_customization(save=False)
        if self._editor_panel is not None:
            self._editor_panel.refresh_from_state(
                self.config.ui_customization, self.config.assistant_name
            )

    def _repack_body_layout(self, ui_cfg: dict[str, Any]) -> None:
        sidebar = getattr(self, "_sidebar", None)
        workspace = getattr(self, "_workspace", None)
        canvas_area = getattr(self, "_canvas_area", None)
        if sidebar is None or workspace is None or canvas_area is None:
            return

        banner = getattr(self, "_editor_banner", None)
        if banner is not None:
            banner.pack_forget()
        canvas_area.pack_forget()
        if self._editor_panel is not None:
            self._editor_panel.pack_forget()

        if self._editor_mode and banner is not None:
            banner.pack(side="top", fill="x", pady=(0, 8))

        if self._editor_mode and self._editor_panel is not None:
            self._editor_panel.pack(side="right", fill="y", padx=(14, 0))

        canvas_area.pack(side="left", fill="both", expand=True)

        use_free = (
            self._current_tab == "chat"
            and str(ui_cfg.get("layout_mode", "auto")) == "free"
        )
        side = str(ui_cfg.get("sidebar_side", "left")).lower()
        width = max(240, min(400, int(ui_cfg.get("sidebar_width", 304))))
        sidebar.configure(width=width)

        sidebar.pack_forget()
        sidebar.place_forget()
        workspace.pack_forget()
        workspace.place_forget()

        sb_bar = self._block_edit_bars.get("sidebar")
        if sb_bar is not None:
            sb_bar.pack_forget()
            if self._editor_mode and self._current_tab == "chat":
                sb_bar.pack(side="top", fill="x")

        if use_free:
            try:
                sidebar.configure(
                    highlightbackground=COLORS["cyan"] if self._editor_mode else COLORS["border"]
                )
            except tk.TclError:
                pass
            if side != "hidden":
                r = self._get_panel_rect("sidebar")
                sidebar.place(
                    in_=canvas_area,
                    relx=r["x"],
                    rely=r["y"],
                    relwidth=r["w"],
                    relheight=r["h"],
                )
            return

        try:
            sidebar.configure(
                highlightbackground=COLORS["cyan"] if (self._editor_mode and self._current_tab == "chat") else COLORS["border"]
            )
        except tk.TclError:
            pass

        if side == "left":
            sidebar.pack(in_=canvas_area, side="left", fill="y")
            workspace.pack(in_=canvas_area, side="left", fill="both", expand=True, padx=(14, 0))
        elif side == "right":
            sidebar.pack(in_=canvas_area, side="right", fill="y", padx=(14, 0))
            workspace.pack(in_=canvas_area, side="left", fill="both", expand=True)
        else:
            workspace.pack(in_=canvas_area, side="left", fill="both", expand=True)

    def _repack_chat_blocks(self, ui_cfg: dict[str, Any]) -> None:
        blocks = getattr(self, "_chat_blocks", {})
        canvas_area = getattr(self, "_canvas_area", None)
        chat_tab = getattr(self, "_chat_tab", None)
        if not blocks or canvas_area is None or chat_tab is None:
            return

        for widget in blocks.values():
            widget.pack_forget()
            widget.place_forget()

        show_bars = self._editor_mode and self._current_tab == "chat"
        for key, bar in self._block_edit_bars.items():
            if key == "sidebar":
                continue
            bar.pack_forget()
            if show_bars:
                bar.pack(side="top", fill="x")

        if self._current_tab != "chat":
            for ctrl in self._panel_controllers.values():
                ctrl.set_active(False, selected=False)
            return

        visibility = {
            "summary": bool(ui_cfg.get("show_summary_card", True)),
            "history": True,
            "quick_strip": bool(ui_cfg.get("show_quick_strip", True)),
            "input": True,
        }
        use_free = str(ui_cfg.get("layout_mode", "auto")) == "free"

        if use_free:
            for key, widget in blocks.items():
                if not visibility.get(key, True):
                    continue
                r = self._get_panel_rect(key)
                widget.place(
                    in_=canvas_area,
                    relx=r["x"],
                    rely=r["y"],
                    relwidth=r["w"],
                    relheight=r["h"],
                )
        else:
            order = [
                k for k in ui_cfg.get("chat_blocks_order", DEFAULT_CHAT_BLOCKS_ORDER)
                if k in blocks and visibility.get(k, True)
            ]
            if "history" not in order and "history" in blocks:
                order.append("history")

            hist_idx = order.index("history") if "history" in order else len(order)
            before = order[:hist_idx]
            after = order[hist_idx + 1 :]

            for key in before:
                blocks[key].pack(in_=chat_tab, side="top", fill="x", pady=(0, 8))
            for key in reversed(after):
                blocks[key].pack(in_=chat_tab, side="bottom", fill="x", pady=(8, 0))
            if "history" in blocks:
                blocks["history"].pack(in_=chat_tab, side="top", fill="both", expand=True)

        # Resaltar bordes editables y activar asas de redimensionado en Modo Editor
        for key, widget in blocks.items():
            if key == "quick_strip":
                continue
            try:
                is_sel = self._editor_mode and (key == self._selected_panel_key)
                widget.configure(
                    highlightbackground=COLORS["cyan"] if (is_sel or self._editor_mode) else COLORS["border"]
                )
            except tk.TclError:
                pass

        for key, ctrl in self._panel_controllers.items():
            ctrl.set_active(
                self._editor_mode and self._current_tab == "chat",
                selected=(key == self._selected_panel_key),
            )

    def _apply_ui_customization(self, *, save: bool = False) -> None:
        ui_cfg = getattr(self.config, "ui_customization", None)
        if not isinstance(ui_cfg, dict):
            ui_cfg = default_ui_customization()
            self.config.ui_customization = ui_cfg

        palette = derive_palette(ui_cfg)
        MODERN_COLORS.update(palette)
        COLORS.update(palette)

        ORB_STATE_TEXT["idle"] = ("En espera", COLORS["cyan"])
        ORB_STATE_TEXT["listening"] = ("Escuchando...", COLORS["success"])
        ORB_STATE_TEXT["processing"] = ("Procesando...", COLORS["violet"])
        ORB_STATE_TEXT["speaking"] = ("Hablando...", COLORS["cyan_hover"])

        font_scale = max(-2, min(4, int(ui_cfg.get("font_scale", 0))))
        corner_radius = max(0, min(18, int(ui_cfg.get("corner_radius", 10))))

        self._header_subtitle_var.set(str(ui_cfg.get("header_subtitle", "ASISTENTE · WINDOWS")))

        # Aplica paleta, redondeo y escala de fuente a todo el árbol
        apply_palette_to_tree(
            self.root,
            palette,
            radius=corner_radius,
            font_scale=font_scale,
        )
        self._configure_styles()

        try:
            apply_windows_dark_chrome(
                self.root,
                caption_hex=COLORS["bg_header"],
                border_hex=COLORS["border"],
                text_hex=COLORS["text"],
            )
        except Exception:
            pass

        # Redibujar emblema de marca con el color acento actual
        emblem_lbl = getattr(self, "_brand_emblem_label", None)
        if emblem_lbl is not None and PIL_AVAILABLE:
            emblem_img = draw_vector_icon("jarvis", 24, COLORS["cyan"])
            if emblem_img is not None:
                from PIL import ImageTk

                self._brand_photo = ImageTk.PhotoImage(emblem_img)
                emblem_lbl.configure(image=self._brand_photo, bg=COLORS["bg_header"])

        # Actualizar tags del historial de chat y re-temar burbujas vivas
        if hasattr(self, "chat_text"):
            try:
                self.chat_text.tag_configure(
                    "timestamp", foreground=COLORS["text_muted"], font=(FONT_MONO, max(6, 8 + font_scale))
                )
                self.chat_text.tag_configure(
                    "user_name", foreground=COLORS["cyan"], font=(FONT_UI, max(7, 10 + font_scale), "bold")
                )
                self.chat_text.tag_configure(
                    "bot_name", foreground=COLORS["violet_hover"], font=(FONT_UI, max(7, 10 + font_scale), "bold")
                )
                self.chat_text.tag_configure(
                    "sys_name", foreground=COLORS["text_sec"], font=(FONT_UI, max(7, 9 + font_scale), "bold")
                )
                self.chat_text.tag_configure(
                    "body", foreground=COLORS["text"], font=(FONT_UI, max(7, 10 + font_scale))
                )
                self.chat_text.tag_configure(
                    "user_body", foreground=COLORS["text"], font=(FONT_UI, max(7, 10 + font_scale))
                )
                self.chat_text.tag_configure(
                    "sys_body", foreground=COLORS["text_sec"], font=(FONT_UI, max(7, 9 + font_scale))
                )
                self.chat_text.tag_configure("turn_sep", foreground=COLORS["border"])
                self.chat_text.tag_configure(
                    "badge_ok", background=COLORS["success_bg"], foreground=COLORS["success"]
                )
                self.chat_text.tag_configure(
                    "badge_denied", background=COLORS["warning_bg"], foreground=COLORS["warning"]
                )
                self.chat_text.tag_configure(
                    "badge_error", background=COLORS["error_bg"], foreground=COLORS["error"]
                )
            except tk.TclError:
                pass
        for bubble in list(getattr(self, "_chat_bubbles", [])):
            try:
                if bubble.winfo_exists():
                    bubble.apply_theme(palette, font_scale=font_scale)
            except tk.TclError:
                pass

        # Visibilidad de píldoras de cabecera
        pills_frame = getattr(self, "_header_pills_frame", None)
        if pills_frame is not None:
            if bool(ui_cfg.get("show_header_pills", True)):
                if not pills_frame.winfo_manager():
                    pills_frame.pack(side="right", padx=(4, 0))
            else:
                pills_frame.pack_forget()

        # Panel HUD, tamaño y estilo de orbe y métricas
        orb_style = str(ui_cfg.get("orb_style", "holo_sphere"))
        hud_panel = getattr(self, "hud_panel", None)
        if hud_panel is not None:
            orb_size = max(96, min(200, int(ui_cfg.get("orb_size", 142))))
            self.orb.set_size(orb_size)
            set_orb_style = getattr(hud_panel, "set_orb_style", None)
            if callable(set_orb_style):
                set_orb_style(orb_style)
            else:
                set_style = getattr(getattr(self, "orb", None), "set_style", None)
                if callable(set_style):
                    set_style(orb_style)
            hud_panel.set_metrics_visible(bool(ui_cfg.get("show_hud_metrics", True)))
            if bool(ui_cfg.get("show_hud_panel", True)):
                if not hud_panel.winfo_manager():
                    hud_panel.pack(fill="x", pady=(0, 12), before=self.speak_btn)
            else:
                hud_panel.pack_forget()
        else:
            set_style = getattr(getattr(self, "orb", None), "set_style", None)
            if callable(set_style):
                set_style(orb_style)

        wake_lbl = getattr(self, "_wake_hint_label", None)
        if wake_lbl is not None:
            if bool(ui_cfg.get("show_wake_hint", True)):
                if not wake_lbl.winfo_manager():
                    wake_lbl.pack(side="bottom", anchor="w", pady=(8, 0))
            else:
                wake_lbl.pack_forget()

        # Reordenar bloques y reconstruir botones rápidos
        self._rebuild_quick_strip()
        self._repack_body_layout(ui_cfg)
        self._repack_chat_blocks(ui_cfg)

        # Mantener estilo activo en la pestaña actual y en el botón Editar
        for key, btn in self._tab_buttons.items():
            indicator = self._tab_indicators.get(key)
            if key == self._current_tab:
                btn.configure(bg=COLORS["cyan_dim"], fg=COLORS["cyan"])
                if indicator is not None:
                    indicator.configure(bg=COLORS["cyan"])
            else:
                btn.configure(bg=COLORS["bg_header"], fg=COLORS["text_sec"])
                if indicator is not None:
                    indicator.configure(bg=COLORS["bg_header"])

        if hasattr(self, "_editor_btn"):
            if self._editor_mode:
                self._editor_btn.configure(
                    text="Listo",
                    icon="check",
                    bg=COLORS["cyan"],
                    fg=COLORS["bg_main"],
                    border_color=COLORS["cyan"],
                )
            else:
                self._editor_btn.configure(
                    text="Editar",
                    icon="edit",
                    bg=COLORS["bg_input"],
                    fg=COLORS["cyan"],
                    border_color=COLORS["border"],
                )

        if self._editor_panel is not None and self._editor_mode:
            try:
                self._editor_panel.refresh_from_state(ui_cfg, self.config.assistant_name)
            except tk.TclError:
                pass

        if save:
            self._on_editor_save()

    # ------------------------------------------------------------------
    # Placeholder del campo de comando manual
    # ------------------------------------------------------------------
    def _set_entry_placeholder(self) -> None:
        self._placeholder_active = True
        self.cmd_entry.delete(0, tk.END)
        self.cmd_entry.insert(0, self._placeholder_text())
        self.cmd_entry.configure(fg=COLORS["text_muted"])

    def _on_entry_focus_in(self, _event: tk.Event) -> None:
        if hasattr(self, "_input_bar"):
            self._input_bar.set_focused(True)
        if self._placeholder_active:
            self._placeholder_active = False
            self.cmd_entry.delete(0, tk.END)
            self.cmd_entry.configure(fg=COLORS["text"])

    def _on_entry_focus_out(self, _event: tk.Event) -> None:
        if hasattr(self, "_input_bar"):
            self._input_bar.set_focused(False)
        if not self.cmd_entry.get().strip():
            self._set_entry_placeholder()

    # ------------------------------------------------------------------
    # Utilidades de hilos seguros para Tkinter
    # ------------------------------------------------------------------
    def _ui_call(self, func: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        if self._closing:
            return
        try:
            self.root.after(0, lambda: self._safe_invoke(func, *args, **kwargs))
        except (tk.TclError, RuntimeError):
            pass

    def _safe_invoke(self, func: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        if self._closing:
            return
        try:
            func(*args, **kwargs)
        except tk.TclError:
            pass

    def _run_in_thread(self, target: Callable[[], None]) -> None:
        threading.Thread(target=target, daemon=True).start()

    # ------------------------------------------------------------------
    # Carga inicial en segundo plano (sin congelar la ventana)
    # ------------------------------------------------------------------
    def _bootstrap_async(self) -> None:
        self._refresh_browsers_async()
        self._refresh_voice_info_async()
        self._refresh_apps_async()
        self._check_configured_apis_on_startup()
        if bool(getattr(self.config, "greet_on_startup", True)):
            try:
                self._greeting_timer_id = self.root.after(
                    450, self._speak_startup_greeting
                )
            except (tk.TclError, AttributeError):
                self._greeting_timer_id = None
        if bool(getattr(self.config, "check_updates_on_startup", True)) and hasattr(
            self, "_checking_updates"
        ):
            self._check_updates_async(silent=True)

    def _check_configured_apis_on_startup(self) -> None:
        """Comprueba los servicios configurados sin bloquear la interfaz."""
        provider = getattr(self.config, "ai_provider", "groq")
        requires_key = bool(get_ai_provider_info(provider).get("requires_api_key", True))
        if self.config.ai_enabled and (not requires_key or self.ai_client.has_api_key()):
            self._on_test_ai()
        elif not self.config.ai_enabled:
            self.ai_status_var.set("IA desactivada. Prueba manual disponible.")
        else:
            self.ai_status_var.set("Sin clave API de IA configurada.")
        if self.elevenlabs_api_key_var.get().strip():
            self._test_elevenlabs_connection()
        else:
            self.elevenlabs_status_var.set("Sin clave de ElevenLabs configurada.")
        if self.fish_api_key_var.get().strip():
            self._test_fish_connection()
        else:
            self.fish_status_var.set("Sin clave de Fish Audio configurada.")
        if self.config.ai_provider == "gemini" and self.config.ai_enabled:
            self.gemini_voice_status_var.set("Gemini se comprueba en Ajustes, IA y permisos.")
        elif self.config.gemini_api_key.strip():
            self.gemini_voice_status_var.set("Comprobando Gemini para analizar voz…")
            key = self.config.gemini_api_key.strip()

            def check_gemini() -> None:
                info = get_ai_provider_info("gemini")
                config = replace(self.config, ai_provider="gemini", ai_api_key=key,
                                 ai_model=info["default_model"], ai_base_url=info["base_url"], ai_enabled=True)
                try:
                    ok, _ = CloudAIClient(config).test_connection()
                    message = "Gemini para voz conectado." if ok else "No se pudo conectar Gemini para voz."
                except Exception:
                    message = "No se pudo conectar Gemini para voz."
                self._ui_call(self.gemini_voice_status_var.set, message)

            self._run_in_thread(check_gemini)
        else:
            self.gemini_voice_status_var.set("Sin clave de Gemini para analizar voz.")

    def _selected_provider_key(self) -> str:
        raw = self.ai_provider_var.get().strip()
        if raw in AI_LABEL_TO_PROVIDER:
            return AI_LABEL_TO_PROVIDER[raw]
        low = raw.lower()
        if low in AI_PROVIDERS:
            return low
        return self.ai_client.get_active_provider()

    def _schedule_hud_metrics(self) -> None:
        if self._closing:
            return
        if hasattr(self, "clock_var"):
            self.clock_var.set(datetime.now().strftime("%H:%M:%S"))
        if hasattr(self, "hud_panel"):
            try:
                self.hud_panel.refresh_metrics()
            except Exception:
                pass
        try:
            self._hud_timer_id = self.root.after(1000, self._schedule_hud_metrics)
        except tk.TclError:
            self._hud_timer_id = None

    def _describe_voice_option(self, voice_id: str) -> tuple[str, str, str]:
        raw = (voice_id or "").strip()
        low = raw.lower()
        if "perfil añadido" in low or raw == self._profile_voice_label():
            name = (self.config.voice_profile_name or "Voz personal").strip()
            return name, "Clonada · Perfil", COLORS["magenta"]

        known_neural = {
            "es-mx-jorgeneural": ("Jorge (México)", "Masculina · Natural · Edge Neural", COLORS["cyan"]),
            "es-mx-dalianeural": ("Dalia (México)", "Femenina · Clara · Edge Neural", COLORS["violet"]),
            "es-es-alvaroneural": ("Álvaro (España)", "Masculina · Firme · Edge Neural", COLORS["cyan"]),
            "es-es-elviraneural": ("Elvira (España)", "Femenina · Expresiva · Edge Neural", COLORS["violet"]),
            "es-ar-tomasneural": ("Tomás (Argentina)", "Masculina · Cálida · Edge Neural", COLORS["cyan"]),
            "es-ar-elenaneural": ("Elena (Argentina)", "Femenina · Suave · Edge Neural", COLORS["violet"]),
            "es-co-gonzaloneural": ("Gonzalo (Colombia)", "Masculina · Neutra · Edge Neural", COLORS["cyan"]),
            "es-co-salomeneural": ("Salomé (Colombia)", "Femenina · Clara · Edge Neural", COLORS["violet"]),
            "es-cl-lorenzoneural": ("Lorenzo (Chile)", "Masculina · Natural · Edge Neural", COLORS["cyan"]),
            "es-cl-catalinaneural": ("Catalina (Chile)", "Femenina · Clara · Edge Neural", COLORS["violet"]),
        }
        if low in known_neural:
            return known_neural[low]
        if "neural" in low:
            short = raw.split("-")[-1].replace("Neural", "").replace("neural", "")
            region = raw.split("-")[1].upper() if "-" in raw else "ES"
            return f"{short or raw} ({region})", "Voz natural · Edge Neural", COLORS["cyan"]
        if any(k in low for k in ("helena", "sabina", "laura", "monica", "paulina", "paloma")):
            return raw, "Femenina · Offline · Windows SAPI", COLORS["success"]
        if any(k in low for k in ("pablo", "raul", "jorge", "carlos", "microsoft")):
            return raw, "Offline · Windows SAPI", COLORS["success"]
        return raw or "Predeterminada", "Voz del sistema", COLORS["cyan"]

    def _rebuild_voice_cards(self, voice_values: list[str] | None = None) -> None:
        if not hasattr(self, "voice_cards_frame"):
            return
        values = [v for v in (voice_values or list(self.tts_voice_combo.cget("values"))) if str(v).strip()]
        current = self.tts_voice_var.get().strip()
        if current and current not in values:
            values.insert(0, current)
        if not values:
            values = ["es-MX-JorgeNeural"]

        for child in self.voice_cards_frame.winfo_children():
            child.destroy()
        self._voice_cards = []
        self._voice_card_values = list(values)

        for idx, vid in enumerate(values[:6]):
            title, subtitle, color = self._describe_voice_option(vid)
            card = VoiceCard(
                self.voice_cards_frame,
                voice_id=vid,
                display_name=title,
                subtitle=subtitle,
                avatar_color=color,
                selected=(vid == current),
                on_select=self._select_voice_from_card,
                on_test=self._test_voice_from_card,
                font_ui=FONT_UI,
                canvas_bg=COLORS["bg_card"],
            )
            card.pack(fill="x", pady=(0 if idx == 0 else 5, 0))
            self._voice_cards.append(card)

    def _sync_voice_cards_selection(self) -> None:
        current = self.tts_voice_var.get().strip()
        for card in getattr(self, "_voice_cards", []):
            card.set_selected(card.voice_id == current)

    def _is_profile_voice_choice(self, voice_id: str) -> bool:
        cleaned = (voice_id or "").strip()
        low = cleaned.lower()
        return bool(
            cleaned
            and (
                cleaned == self._profile_voice_label()
                or "perfil añadido" in low
                or "perfil de voz añadido" in low
            )
        )

    def _align_engine_for_voice_choice(self, voice_id: str) -> None:
        current_engine = TTS_LABEL_TO_KEY.get(
            self.tts_engine_var.get(), self.config.tts_engine
        )
        if current_engine == "off":
            return
        if self._is_profile_voice_choice(voice_id):
            if current_engine not in {"fish_free", "elevenlabs", "local_clone"}:
                fish_key = (
                    self.fish_api_key_var.get().strip()
                    if hasattr(self, "fish_api_key_var")
                    else (self.config.fish_api_key or "").strip()
                )
                active_profile = next(
                    (p for p in self._voice_profiles() if self._is_active_voice_profile(p)),
                    None,
                )
                profile_fish_free = bool(active_profile and active_profile.get("fish_free"))
                profile_voice_id = (
                    (active_profile.get("voice_id") if active_profile else "")
                    or self.config.elevenlabs_voice_id
                    or ""
                ).strip()
                if profile_fish_free and fish_key and self.config.local_voice_audio:
                    target_engine = "fish_free"
                elif profile_voice_id:
                    target_engine = "elevenlabs"
                elif fish_key and self.config.local_voice_audio and not self.config.elevenlabs_voice_id:
                    target_engine = "fish_free"
                elif self.config.local_voice_audio:
                    target_engine = "local_clone"
                else:
                    return
                self.tts_engine_var.set(TTS_ENGINE_LABELS[target_engine])
            return
        if current_engine in {"fish_free", "elevenlabs", "local_clone"}:
            low = (voice_id or "").strip().lower()
            target_engine = "auto" if ("neural" in low or voice_id.count("-") >= 2) else "sapi"
            self.tts_engine_var.set(TTS_ENGINE_LABELS[target_engine])

    def _select_voice_from_card(self, voice_id: str) -> None:
        self.tts_voice_var.set(voice_id)
        self._align_engine_for_voice_choice(voice_id)
        self._sync_voice_cards_selection()

    def _test_voice_from_card(self, voice_id: str) -> None:
        self._select_voice_from_card(voice_id)
        self._on_test_voice()

    def _refresh_ai_status_indicators(self) -> None:
        ai_on = bool(getattr(self.config, "ai_enabled", True))
        provider = self.ai_client.get_active_provider()
        info = get_ai_provider_info(provider)
        requires_key = bool(info.get("requires_api_key", True))
        short_name = AI_PROVIDER_SHORT_NAMES.get(provider, provider.capitalize())
        has_key = self.ai_client.has_api_key()
        is_ready = bool(ai_on and (not requires_key or has_key))
        if is_ready:
            self.ai_pill_var.set(f"IA: {short_name}")
            self._ai_pill.configure(fg=COLORS["success"], bg=COLORS["success_bg"])
            if not self.ai_status_var.get():
                if not requires_key:
                    if provider == "local" and is_local_gguf_runtime_available():
                        self.ai_status_var.set(
                            "IA local lista (motor GGUF integrado, sin clave API)."
                        )
                    else:
                        self.ai_status_var.set(
                            f"IA local lista ({short_name}, sin clave API)."
                        )
                else:
                    self.ai_status_var.set(f"Clave API lista para {short_name}.")
                self._ai_status_label.configure(fg=COLORS["success"])
        elif not ai_on:
            self.ai_pill_var.set("IA: Desactivada")
            self._ai_pill.configure(fg=COLORS["text_muted"], bg=COLORS["bg_card"])
            if not self.ai_status_var.get():
                self.ai_status_var.set("IA desactivada (modo comandos rápidos).")
                self._ai_status_label.configure(fg=COLORS["text_sec"])
        else:
            self.ai_pill_var.set(f"IA: {short_name} (sin clave)")
            self._ai_pill.configure(fg=COLORS["warning"], bg=COLORS["warning_bg"])
            if not self.ai_status_var.get():
                self.ai_status_var.set(
                    f"Sin clave para {short_name} — modo comandos rápidos local."
                )
                self._ai_status_label.configure(fg=COLORS["warning"])
        if hasattr(self, "hud_panel"):
            self.hud_panel.set_flags(ai=is_ready)

    def _refresh_browsers_async(self) -> None:
        def _worker() -> None:
            try:
                detected = self.browser_controller.detect_browsers() or {}
            except Exception:
                detected = {}
            self._ui_call(self._apply_detected_browsers, detected)

        self._run_in_thread(_worker)

    def _apply_detected_browsers(self, detected: dict[str, str]) -> None:
        self._detected_browsers = dict(detected)
        if detected:
            names = [BROWSER_LABELS.get(k, k) for k in detected.keys()]
            opera_note = " (Opera GX listo)" if "opera_gx" in detected else ""
            self.detected_browsers_var.set(
                f"Detectados en este PC: {', '.join(names)}{opera_note}"
            )
        else:
            self.detected_browsers_var.set(
                "No se detectaron rutas específicas; se usará el navegador predeterminado de Windows."
            )
        self.browser_pill_var.set(
            f"Navegador: {self._browser_display_name(self.config.preferred_browser)}"
        )

    def _refresh_voice_info_async(self) -> None:
        def _worker() -> None:
            try:
                engines = self.speaker.available_engines() or []
            except Exception:
                engines = []
            try:
                voices = self.speaker.list_voices() or []
            except Exception:
                voices = []
            try:
                stt_status = self.voice_listener.get_status() or {}
            except Exception as exc:
                stt_status = {
                    "available": False,
                    "backend": "none",
                    "microphones": [],
                    "error": str(exc),
                }
            self._ui_call(self._apply_voice_info, engines, voices, stt_status)

        self._run_in_thread(_worker)

    def _profile_voice_label(self) -> str:
        name = (self.config.voice_profile_name or "").strip()
        return f"{name} (perfil añadido)" if name else "Perfil de voz añadido"

    def _voice_choice_for_config(self) -> str:
        saved_voice = (self.config.tts_voice or "").strip()
        has_profile = bool(self.config.local_voice_audio or self.config.elevenlabs_voice_id)
        if has_profile and (
            self.config.tts_engine in {"local_clone", "fish_free", "elevenlabs"}
            or self._is_profile_voice_choice(saved_voice)
            or saved_voice.lower().endswith((".wav", ".ogg", ".mp3", ".m4a"))
            or (self.config.voice_profile_name and saved_voice == self.config.local_voice_audio)
        ):
            return self._profile_voice_label()
        return saved_voice

    def _voice_value_to_save(self, engine: str, selected: str) -> str:
        if engine in {"local_clone", "elevenlabs", "fish_free"} and (
            self.config.local_voice_audio or self.config.elevenlabs_voice_id
        ):
            return self._profile_voice_label()
        if self._is_profile_voice_choice(selected):
            return "es-MX-JorgeNeural"
        return selected or "es-MX-JorgeNeural"

    def _apply_voice_info(
        self, engines: list[str], voices: list[str], stt_status: dict[str, Any]
    ) -> None:
        eng_str = ", ".join(engines) if engines else "sapi"
        self.tts_engines_info_var.set(f"Motores detectados: {eng_str}")

        voice_values = [v for v in voices if not self._is_profile_voice_choice(v)]
        profile_label = self._profile_voice_label()
        has_voice_profile = bool(self.config.local_voice_audio or self.config.elevenlabs_voice_id)
        if has_voice_profile and profile_label not in voice_values:
            voice_values.insert(0, profile_label)
        current_choice = self._voice_choice_for_config()
        if current_choice and current_choice not in voice_values:
            voice_values.insert(0, current_choice)
        if voice_values:
            self.tts_voice_combo.configure(values=voice_values)
            self.tts_voice_var.set(current_choice)
            self._rebuild_voice_cards(voice_values)
        if self.config.tts_engine in {"local_clone", "elevenlabs"}:
            if self.config.tts_engine == "elevenlabs" and self.config.elevenlabs_voice_id:
                self.tts_engines_info_var.set(
                    f"Perfil activo: {self.config.voice_profile_name or 'voz personal'} (ElevenLabs API)"
                )
            else:
                self.tts_engines_info_var.set(
                    "El perfil aparece por su nombre; en este .exe la clonación local no está disponible. Configura ElevenLabs API para oír su timbre clonado."
                )

        available = bool(stt_status.get("available"))
        backend = str(stt_status.get("backend") or "desconocido")
        mics = stt_status.get("microphones") or []
        error = str(stt_status.get("error") or "")
        devices = stt_status.get("microphone_devices") or []
        choice_map: dict[str, int] = {}
        name_counts: dict[str, int] = {}
        for _, name in devices:
            name_counts[str(name).casefold()] = name_counts.get(str(name).casefold(), 0) + 1
        for device_index, device_name in devices:
            try:
                index = int(device_index)
            except (TypeError, ValueError):
                continue
            label = str(device_name)
            if name_counts.get(label.casefold(), 0) > 1:
                label = f"{label} [{index}]"
            choice_map[label] = index
        self._microphone_choice_map = choice_map
        if hasattr(self, "microphone_combo"):
            self.microphone_combo.configure(values=list(choice_map), state="readonly" if choice_map else "disabled")
            previous = self.microphone_var.get()
            selected_label = next(
                (label for label, index in choice_map.items()
                 if index == int(getattr(self.config, "microphone_device", -1))),
                previous if previous in choice_map else next(iter(choice_map), "No se detectaron micrófonos"),
            )
            self.microphone_var.set(selected_label)

        if available:
            mic_count = len(mics)
            self.mic_pill_var.set(f"Micrófono ({mic_count})")
            self._mic_pill.configure(fg=COLORS["success"], bg=COLORS["success_bg"])
            mic_sample = ", ".join(mics[:3]) if mics else "Predeterminado del sistema"
            self.stt_status_info_var.set(
                f"STT activo ({backend}) · Micrófonos detectados ({mic_count}): {mic_sample}"
            )
        else:
            self.mic_pill_var.set("Modo texto")
            self._mic_pill.configure(fg=COLORS["warning"], bg=COLORS["warning_bg"])
            detail = (
                error
                or "Ejecuta instalar_y_ejecutar.bat para activar la escucha por micrófono."
            )
            self.stt_status_info_var.set(f"Micrófono / STT no disponible: {detail}")
        if hasattr(self, "hud_panel"):
            self.hud_panel.set_flags(mic=available)

    def _refresh_apps_async(self) -> None:
        self.app_count_var.set("Indexando aplicaciones de Windows...")

        def _worker() -> None:
            names: list[str] = []
            try:
                indexed = self.app_launcher.refresh_index()
                if isinstance(indexed, list) and indexed:
                    seen: set[str] = set()
                    for item in indexed:
                        raw = (
                            item.get("name", "")
                            if isinstance(item, dict)
                            else str(item)
                        )
                        clean = raw.strip()
                        if clean and clean.lower() not in seen:
                            seen.add(clean.lower())
                            names.append(clean)
                    names.sort(key=str.casefold)
                if not names:
                    names = list(self.app_launcher.list_apps(limit=500))
            except Exception:
                names = []
            self._ui_call(self._apply_apps_index, names)

        self._run_in_thread(_worker)

    def _apply_apps_index(self, names: list[str]) -> None:
        self._all_apps = names
        self.app_count_var.set(
            f"{len(names)} aplicaciones detectadas (doble clic para abrir)"
        )
        self._filter_apps_list()

    def _filter_apps_list(self) -> None:
        query = self.app_filter_var.get().strip().lower()
        self.apps_listbox.delete(0, tk.END)
        for app_name in self._all_apps:
            if not query or query in app_name.lower():
                self.apps_listbox.insert(tk.END, app_name)

    # ------------------------------------------------------------------
    # Estados visuales y registro en el historial
    # ------------------------------------------------------------------
    def _set_state(self, state: str, subtitle: str | None = None) -> None:
        if hasattr(self, "hud_panel"):
            self.hud_panel.set_state(state)
        else:
            self.orb.set_state(state)
        label, color = ORB_STATE_TEXT.get(state, ("En espera", COLORS["cyan"]))
        self.state_label_var.set(label)
        self._state_label.configure(fg=color)
        if subtitle is not None:
            self.substatus_var.set(subtitle)
        elif state == "idle":
            if self._wake_active:
                self.substatus_var.set(
                    f"Escucha continua activa · Di «{self.config.assistant_name}»"
                )
            else:
                self.substatus_var.set('Pulsa Espacio o "Hablar"')

        if state == "listening":
            self.speak_btn.configure(
                text="Escuchando...",
                bg=COLORS["magenta"],
                fg=COLORS["text"],
                activebackground=COLORS["magenta_hover"],
                border_color=COLORS["magenta"],
                icon="mic",
            )
        else:
            self.speak_btn.configure(
                text="Hablar  (Espacio)",
                bg=COLORS["cyan"],
                fg=COLORS["bg_main"],
                activebackground=COLORS["cyan_hover"],
                border_color=COLORS["cyan"],
                icon="mic",
            )
        mini_hud = getattr(self, "mini_hud", None)
        if mini_hud is not None:
            try:
                mini_hud.set_state(state, subtitle or "")
            except Exception:
                pass

    def _extract_user_display_name(self) -> str:
        """Lee de forma segura el nombre del usuario desde USER.md ignorando placeholders."""
        hub = getattr(self, "automation_hub", None)
        profile = getattr(hub, "profile", None)
        if profile is None:
            return ""
        try:
            file_path = getattr(profile, "file_path", None)
            if file_path is not None and hasattr(file_path, "exists"):
                if not file_path.exists():
                    return ""
            raw = str(profile.load() or "")
        except Exception:
            return ""
        if not raw.strip():
            return ""

        cleaned = re.sub(r"<!--.*?-->", "", raw, flags=re.DOTALL)
        ignored = {
            "",
            "sin definir",
            "(sin definir)",
            "pendiente",
            "ninguno",
            "ninguna",
            "n/a",
            "na",
            "none",
            "null",
            "tu nombre",
            "mi nombre",
            "usuario",
            "user",
            "...",
            "-",
            "—",
        }

        def _sanitize_candidate(val: str) -> str:
            text = re.sub(r"[*_`\"'<>[\]]+", "", val or "").strip()
            text = re.split(r"[,.;|(]", text, maxsplit=1)[0].strip()
            text = text.strip(" :-–—")
            if not text or len(text) > 40:
                return ""
            low = text.lower()
            if low in ignored or "sin definir" in low or "escribe aqu" in low:
                return ""
            if not any(ch.isalpha() for ch in text):
                return ""
            return text

        for line in cleaned.splitlines():
            m = _USER_NAME_KV_RE.match(line)
            if m:
                candidate = _sanitize_candidate(m.group(1))
                if candidate:
                    return candidate

        for line in cleaned.splitlines():
            m = _USER_NAME_PHRASE_RE.match(line)
            if m:
                candidate = _sanitize_candidate(m.group(1))
                if candidate:
                    return candidate
        return ""

    def _build_startup_greeting_text(self) -> str:
        name = (getattr(self.config, "assistant_name", "") or "Jarvis").strip()
        user_name = self._extract_user_display_name()
        try:
            from asistente_voz.brain import build_startup_greeting

            greeting = str(build_startup_greeting(name, user_name)).strip()
            if greeting:
                return greeting
        except Exception:
            pass
        hour = datetime.now().hour
        if 5 <= hour <= 11:
            saludo = "Buenos días"
        elif 12 <= hour <= 19:
            saludo = "Buenas tardes"
        else:
            saludo = "Buenas noches"
        who = f", {user_name}" if user_name else ""
        return f"¡{saludo}{who}! Soy {name}, ya estoy listo para ayudarte. ¿Qué hacemos hoy?"

    def _append_assistant_greeting(self, text: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        bubble = ChatBubbleCard(
            self.chat_text,
            role="assistant",
            author=self.config.assistant_name or "Jarvis",
            text=text,
            timestamp=ts,
            badge=("HOLA", COLORS["cyan"], COLORS["cyan_dim"]),
            font_ui=FONT_UI,
            font_mono=FONT_MONO,
            parent_bg=COLORS["bg_card"],
        )
        self._insert_chat_bubble(bubble)

    def _append_system_welcome(self) -> None:
        if bool(getattr(self.config, "greet_on_startup", True)):
            greeting = self._build_startup_greeting_text()
            self._startup_greeting_text = greeting
            self._append_assistant_greeting(greeting)
            self._append_system_message(
                'Pulsa «Hablar» (o Espacio), activa la escucha continua o pídeme cosas como '
                '"abre Opera GX", "abre Minecraft", "abre la carpeta AppData" o pregúntame lo que quieras.'
            )
        else:
            name = self.config.assistant_name or "Jarvis"
            self._startup_greeting_text = ""
            self._append_system_message(
                f"{name} listo. Pulsa «Hablar» (o Espacio), activa la escucha continua o escribe un comando."
            )

    def _on_startup_greeting_done(self, _ok: bool = True) -> None:
        if (
            getattr(self, "_closing", False)
            or getattr(self, "_response_active", False)
            or getattr(self, "_listening_once", False)
        ):
            return
        self._set_state("idle")

    def _speak_startup_greeting(self) -> None:
        self._greeting_timer_id = None
        if (
            getattr(self, "_closing", False)
            or getattr(self, "_muted", False)
            or getattr(self, "_response_active", False)
            or getattr(self, "_listening_once", False)
        ):
            return
        if not bool(getattr(self.config, "greet_on_startup", True)):
            return
        tts_engine = (getattr(self.config, "tts_engine", "auto") or "").strip().lower()
        if tts_engine in {"off", "none", "disabled", "mute", "silenciado"}:
            return
        greeting = (getattr(self, "_startup_greeting_text", "") or "").strip()
        if not greeting:
            greeting = self._build_startup_greeting_text()
            self._startup_greeting_text = greeting
        if not greeting:
            return
        self._set_state("speaking", "Saludando...")
        try:
            self.speaker.speak_async(
                greeting,
                on_result=lambda ok: self._ui_call(
                    self._on_startup_greeting_done, ok
                ),
            )
        except Exception:
            self._on_startup_greeting_done(False)

    def _on_chat_text_configure(self, event: tk.Event) -> None:
        if event.width <= 120:
            return
        for bubble in getattr(self, "_chat_bubbles", []):
            try:
                if bubble.winfo_exists():
                    bubble.set_container_width(event.width)
            except tk.TclError:
                pass

    def _insert_chat_bubble(self, bubble: ChatBubbleCard) -> None:
        w = self.chat_text.winfo_width()
        if w > 120:
            bubble.set_container_width(w)
        self._chat_bubbles.append(bubble)
        self.chat_text.configure(state="normal")
        self.chat_text.window_create(tk.END, window=bubble, padx=2, pady=2)
        self.chat_text.insert(tk.END, "\n")
        self.chat_text.configure(state="disabled")
        self.chat_text.see(tk.END)

    def _append_system_message(self, text: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        bubble = ChatBubbleCard(
            self.chat_text,
            role="system",
            author="Sistema",
            text=text,
            timestamp=ts,
            font_ui=FONT_UI,
            font_mono=FONT_MONO,
            parent_bg=COLORS["bg_card"],
        )
        self._insert_chat_bubble(bubble)

    def _append_user_message(self, text: str, via_voice: bool = False) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        author = "TÚ · VOZ" if via_voice else "TÚ"
        bubble = ChatBubbleCard(
            self.chat_text,
            role="user",
            author=author,
            text=text,
            timestamp=ts,
            font_ui=FONT_UI,
            font_mono=FONT_MONO,
            parent_bg=COLORS["bg_card"],
        )
        self._insert_chat_bubble(bubble)

    def _clear_history(self) -> None:
        self._chat_bubbles.clear()
        self.chat_text.configure(state="normal")
        self.chat_text.delete("1.0", tk.END)
        self.chat_text.configure(state="disabled")
        self._append_system_message("Historial limpiado. ¡Seguimos cuando quieras!")

    # ------------------------------------------------------------------
    # Ejecución de comandos y voz
    # ------------------------------------------------------------------
    def _on_space_key(self, _event: tk.Event) -> None:
        focused = self.root.focus_get()
        if isinstance(
            focused,
            (
                tk.Entry,
                tk.Text,
                ttk.Entry,
                ttk.Combobox,
                tk.Spinbox,
                NeonToggle,
                tk.Button,
                ttk.Button,
                tk.Checkbutton,
                ttk.Checkbutton,
            ),
        ):
            return
        self._on_speak_click()

    def _on_escape_key(self, _event: tk.Event) -> None:
        self.speaker.stop()
        if self._presentation is not None:
            self._finish_presentation(self._presentation["id"])
        self._set_state("idle")

    def _on_send_entry(self, _event: tk.Event | None = None) -> None:
        if self._placeholder_active:
            return
        text = self.cmd_entry.get().strip()
        if not text:
            return
        self.cmd_entry.delete(0, tk.END)
        self._submit_command(text, via_voice=False)

    def _submit_command(self, text: str, via_voice: bool = False) -> None:
        cleaned = text.strip()
        if not cleaned:
            return
        if self._response_active:
            self._pending_commands.append((cleaned, via_voice))
            return
        self._response_active = True
        self._append_user_message(cleaned, via_voice=via_voice)
        self._set_state("processing", f'En ello: "{cleaned}"')

        def _worker() -> None:
            try:
                result, commit = self.brain.prepare_turn(cleaned)
            except Exception as exc:
                result = ActionResult(
                    ok=False,
                    message=f"Ups, algo falló al procesar eso: {exc}",
                    action="error",
                )
                commit = lambda: None
            self._ui_call(self._handle_command_result, result, commit)

        self._run_in_thread(_worker)

    def _handle_command_result(self, result: ActionResult, commit: Callable[[], None]) -> None:
        self._sync_permissions_from_config()
        self._refresh_daily_summary_ui()

        # Mantener activa la ventana de seguimiento conversacional
        notify_fn = getattr(self.voice_listener, "notify_interaction", None)
        if callable(notify_fn):
            try:
                notify_fn()
            except Exception:
                pass

        if result.action in {"set_permission", "permission_updated"}:
            try:
                save_config(self.config, self.config_path)
            except OSError:
                pass

        self._presentation_id += 1
        presentation_id = self._presentation_id
        mark = f"assistant_response_{presentation_id}"
        ts = datetime.now().strftime("%H:%M:%S")
        if result.action == "permission_denied":
            badge = ("PERMISO DENEGADO", COLORS["warning"], COLORS["warning_bg"])
        elif result.ok:
            badge = ("OK", COLORS["success"], COLORS["success_bg"])
        else:
            badge = ("ERROR", COLORS["error"], COLORS["error_bg"])

        bubble = ChatBubbleCard(
            self.chat_text,
            role="assistant",
            author=self.config.assistant_name or "Jarvis",
            text="",
            timestamp=ts,
            badge=badge,
            font_ui=FONT_UI,
            font_mono=FONT_MONO,
            parent_bg=COLORS["bg_card"],
        )
        self._insert_chat_bubble(bubble)
        self.chat_text.configure(state="normal")
        self.chat_text.mark_set(mark, "end-1c")
        self.chat_text.mark_gravity(mark, tk.RIGHT)
        self.chat_text.configure(state="disabled")
        self.chat_text.see(tk.END)
        self._presentation = {
            "id": presentation_id, "mark": mark, "bubble": bubble, "text": result.message,
            "shown": 0, "commit": commit,
        }

        if (
            not self._muted
            and self.config.tts_engine != "off"
            and result.message.strip()
        ):
            self._set_state("speaking", result.message)
            try:
                self.speaker.speak_async(
                    result.message,
                    on_progress=lambda fraction: self._ui_call(
                        self._present_progress, presentation_id, fraction
                    ),
                    on_done=lambda: self._ui_call(self._finish_presentation, presentation_id),
                )
            except Exception:
                self._finish_presentation(presentation_id)
        else:
            mini_hud = getattr(self, "mini_hud", None)
            if mini_hud is not None and result.message.strip():
                try:
                    mini_hud.set_state("idle", result.message)
                except Exception:
                    pass
            self._finish_presentation(presentation_id)

    def _present_progress(self, presentation_id: int, fraction: float) -> None:
        state = self._presentation
        if state is None or state["id"] != presentation_id:
            return
        text = state["text"]
        if fraction >= 1.0:
            end = len(text)
        else:
            limit = min(len(text), max(0, int(len(text) * fraction)))
            end = max(text.rfind(" ", 0, limit + 1), text.rfind("\n", 0, limit + 1)) + 1
        if end <= state["shown"]:
            return
        bubble = state.get("bubble")
        if bubble is not None:
            bubble.set_text(text[:end])
        else:
            self.chat_text.configure(state="normal")
            self.chat_text.insert(state["mark"], text[state["shown"]:end], "body")
            self.chat_text.configure(state="disabled")
        state["shown"] = end
        self.chat_text.see(tk.END)

    def _finish_presentation(self, presentation_id: int) -> None:
        state = self._presentation
        if state is None or state["id"] != presentation_id:
            return
        self._present_progress(presentation_id, 1.0)
        self.chat_text.mark_unset(state["mark"])
        self._presentation = None
        commit = state["commit"]
        self._save_done.clear()

        def _save() -> None:
            error = ""
            try:
                commit()
            except Exception as exc:
                error = str(exc)
            finally:
                self._save_done.set()
            self._ui_call(self._after_turn_saved, error)

        self._run_in_thread(_save)

    def _after_turn_saved(self, error: str) -> None:
        if error:
            self._append_system_message(f"No se pudo guardar la memoria del mensaje. {error}")
        self._refresh_memory_view()
        self._response_active = False
        self._on_tts_done()
        if self._pending_commands:
            text, via_voice = self._pending_commands.popleft()
            self._submit_command(text, via_voice)

    def _on_tts_done(self) -> None:
        notify_fn = getattr(self.voice_listener, "notify_interaction", None)
        if callable(notify_fn):
            try:
                notify_fn()
            except Exception:
                pass
        self._set_state("idle")

    def _test_microphone(self) -> None:
        if self._mic_test_running:
            return
        self._mic_test_running = True
        self.mic_test_btn.configure(state="disabled", text="Escuchando…")
        self.mic_test_status_var.set("Habla durante cuatro segundos.")
        device = self._microphone_choice_map.get(self.microphone_var.get(), -1)

        def _level(level: float) -> None:
            db = 20 * math.log10(max(level, 0.001) / 32768)
            self._ui_call(self._show_mic_level, db)

        def _worker() -> None:
            try:
                ok, message = self.voice_listener.measure_microphone(device, _level)
            except Exception as exc:
                ok, message = False, str(exc)
            self._ui_call(self._finish_mic_test, ok, message)

        self._run_in_thread(_worker)

    def _show_mic_level(self, db: float) -> None:
        self.mic_level_var.set(max(0, min(100, (db + 70) * 2)))
        self.mic_test_status_var.set(f"Nivel de entrada {db:.0f} dBFS")

    def _finish_mic_test(self, ok: bool, message: str) -> None:
        self._mic_test_running = False
        self.mic_test_btn.configure(state="normal", text="Probar micrófono")
        self.mic_test_status_var.set(message)

    def _on_speak_click(self) -> None:
        if self._listening_once:
            return
        self._listening_once = True
        self.speaker.stop()
        self._set_state("listening", "Te escucho, dime...")

        def _worker() -> None:
            try:
                ok, text = self.voice_listener.listen_once()
            except Exception as exc:
                ok, text = False, f"No pude acceder al micrófono: {exc}"
            finally:
                self._listening_once = False
            self._ui_call(self._handle_listen_once_done, ok, text)

        self._run_in_thread(_worker)

    def _handle_listen_once_done(self, ok: bool, text: str) -> None:
        if ok and text.strip():
            self._submit_command(text.strip(), via_voice=True)
        else:
            self._set_state("idle", text or "No te escuché esta vez.")
            if text:
                self._append_system_message(text)

    def _on_toggle_wake(self) -> None:
        if self._wake_active:
            self._stop_wake_mode()
        else:
            self._start_wake_mode()

    def _start_wake_mode(self) -> None:
        self.wake_btn.configure(text="📡  Activando escucha continua...")

        def _on_command(cmd_text: str) -> None:
            self._ui_call(self._submit_command, cmd_text, True)

        def _on_status(status_text: str) -> None:
            self._ui_call(self._handle_wake_status, status_text)

        def _on_wake() -> None:
            self._ui_call(
                self._set_state,
                "listening",
                f"¡Dime! {self.config.assistant_name} te escucha...",
            )

        def _worker() -> None:
            try:
                kwargs: dict[str, Any] = {
                    "on_command": _on_command,
                    "on_status": _on_status,
                    "on_wake": _on_wake,
                }
                is_speaking_cb = getattr(self.speaker, "is_speaking", None)
                if callable(is_speaking_cb) and _accepts_kwarg(
                    self.voice_listener.start_wake_loop, "is_speaking"
                ):
                    kwargs["is_speaking"] = is_speaking_cb
                if _accepts_kwarg(
                    self.voice_listener.start_wake_loop, "get_last_spoken"
                ):
                    kwargs["get_last_spoken"] = self._get_last_spoken_info
                started = bool(self.voice_listener.start_wake_loop(**kwargs))
            except Exception as exc:
                started = False
                self._ui_call(
                    self._append_system_message,
                    f"No se pudo iniciar la escucha continua: {exc}",
                )
            self._ui_call(self._apply_wake_state, started)

        self._run_in_thread(_worker)

    def _stop_wake_mode(self) -> None:
        def _worker() -> None:
            try:
                self.voice_listener.stop_wake_loop()
            except Exception:
                pass
            self._ui_call(self._apply_wake_state, False)

        self._run_in_thread(_worker)

    def _apply_wake_state(self, active: bool) -> None:
        self._wake_active = active
        if hasattr(self, "hud_panel"):
            self.hud_panel.set_flags(wake=active)
        if active:
            self.wake_btn.configure(
                text="Escucha continua activa",
                bg=COLORS["violet_dim"],
                fg=COLORS["cyan"],
                activebackground=COLORS["violet"],
                highlightbackground=COLORS["cyan"],
                icon="waves",
            )
            self._set_state(
                "idle", f"Escucha continua activa · Di «{self.config.assistant_name}»"
            )
            self._append_system_message(
                f"Escucha continua encendida ({self._format_wake_hint()}). "
                "Tras cada orden puedes seguir hablándome unos segundos sin repetir mi nombre."
            )
        else:
            self.wake_btn.configure(
                text="Escucha continua (palabra clave)",
                bg=COLORS["bg_input"],
                fg=COLORS["text"],
                activebackground=COLORS["bg_hover"],
                highlightbackground=COLORS["border"],
                icon="waves",
            )
            self._set_state("idle")

    def _handle_wake_status(self, status_text: str) -> None:
        if not status_text:
            return
        lower = status_text.lower()
        if "escuch" in lower and ("activ" in lower or "comando" in lower):
            self._set_state("listening", status_text)
        else:
            self.substatus_var.set(status_text)

    def _on_toggle_mute(self) -> None:
        self._muted = not self._muted
        if self._muted:
            self.speaker.stop()
            self._set_state("idle", "Voz de salida silenciada")
        else:
            self._set_state("idle", "Voz de salida activada")
        self._refresh_mute_button()

    def _refresh_mute_button(self) -> None:
        if hasattr(self, "hud_panel"):
            self.hud_panel.set_flags(voice=not self._muted)
        if self._muted:
            self.mute_btn.configure(
                text="Voz silenciada (activar)",
                bg=COLORS["magenta_dim"],
                fg=COLORS["text"],
                activebackground=COLORS["magenta"],
                highlightbackground=COLORS["magenta"],
                icon="speaker_off",
            )
        else:
            self.mute_btn.configure(
                text="Silenciar voz",
                bg=COLORS["bg_input"],
                fg=COLORS["text_sec"],
                activebackground=COLORS["bg_hover"],
                highlightbackground=COLORS["border"],
                icon="speaker",
            )

    # ------------------------------------------------------------------
    # Personalización, DeepSeek API, permisos, alias y sitios favoritos
    # ------------------------------------------------------------------
    def _on_permission_toggled(self, key: str, value: bool) -> None:
        self.config.permissions[key] = bool(value)
        try:
            save_config(self.config, self.config_path)
            self.settings_feedback_var.set("Permisos guardados en config.json")
        except OSError as exc:
            self.settings_feedback_var.set(f"Error al guardar permisos: {exc}")

    def _propagate_config(self) -> None:
        """Propaga la configuración actualizada en caliente sin reiniciar Jarvis."""
        self.deepseek_client = CloudAIClient(self.config)
        self.ai_client = self.deepseek_client
        self.brain.config = self.config
        self.brain.deepseek_client = self.deepseek_client
        self.app_launcher.config = self.config
        self.browser_controller.config = self.config
        self.system_controller.config = self.config
        self.file_manager.config = self.config
        self.ui_automation.config = self.config
        self.speaker.config = self.config
        self.voice_listener.config = self.config
        self.listener.config = self.config

    def _on_greet_on_startup_toggled(self, value: bool) -> None:
        self.config.greet_on_startup = bool(value)
        try:
            save_config(self.config, self.config_path)
            self.settings_feedback_var.set("Saludo al iniciar guardado en config.json")
        except OSError as exc:
            self.settings_feedback_var.set(f"Error al guardar saludo: {exc}")

    def _on_ai_enabled_toggled(self, value: bool) -> None:
        self.config.ai_enabled = bool(value)
        self._propagate_config()
        try:
            save_config(self.config, self.config_path)
            self.settings_feedback_var.set("Estado de IA guardado en config.json")
        except OSError as exc:
            self.settings_feedback_var.set(f"Error al guardar IA: {exc}")
        self.ai_status_var.set("")
        self._refresh_ai_status_indicators()

    def _sync_ai_provider_metadata(self, reset_model_and_url: bool = True) -> None:
        provider = self._selected_provider_key()
        info = get_ai_provider_info(provider)
        is_local = bool(info.get("local")) or not bool(
            info.get("requires_api_key", True)
        )
        models = list(info["models"])
        self.ai_model_combo.configure(values=models)
        if reset_model_and_url:
            self.ai_model_var.set(str(info["default_model"]))
            self.ai_base_url_var.set(str(info["base_url"]))
        elif not self.ai_model_var.get().strip():
            self.ai_model_var.set(str(info["default_model"]))
        if not self.ai_base_url_var.get().strip():
            self.ai_base_url_var.set(str(info["base_url"]))

        self._current_signup_url = str(info["signup_url"])
        env_var = str(info["env_var"])
        if is_local:
            if hasattr(self, "_ai_api_key_label"):
                self._ai_api_key_label.configure(
                    text="Clave API (opcional — no requerida para IA local)"
                )
            if provider == "local":
                hw_summary = ""
                try:
                    from asistente_voz.local_llm import detect_hardware_profile

                    hw_summary = str(detect_hardware_profile().get("summary") or "").strip()
                except Exception:
                    hw_summary = ""
                hw_part = f" · {hw_summary}" if hw_summary else ""
                if is_local_gguf_runtime_available():
                    self.ai_provider_note_var.set(
                        f"100% gratis en tu PC · Sin clave API · Motor GGUF integrado listo{hw_part}."
                    )
                else:
                    self.ai_provider_note_var.set(
                        f"100% gratis en tu PC · Sin clave API · Usa un modelo .gguf o Ollama{hw_part}."
                    )
                btn_text = "📂 Carpeta modelos"
            elif provider == "ollama":
                self.ai_provider_note_var.set(
                    "100% gratis en tu PC con Ollama · Sin clave API · Abre Ollama y pulsa «Detectar modelos»."
                )
                btn_text = "⬇ Descargar Ollama"
            else:
                self.ai_provider_note_var.set(
                    "100% gratis con servidor local (LM Studio / llama.cpp) · Sin clave API · Compatible con API OpenAI local."
                )
                btn_text = "⬇ Descargar LM Studio"
            self._ai_provider_note_label.configure(fg=COLORS["success"])
            self.ai_signup_btn.configure(
                text=btn_text,
                bg=COLORS["cyan_dim"],
                fg=COLORS["cyan"],
            )
            if hasattr(self, "_local_ai_frame"):
                if self._local_ai_frame.winfo_manager() != "pack":
                    self._local_ai_frame.pack(fill="x", pady=(0, 8))
                if hasattr(self, "_local_gguf_frame"):
                    if provider == "local":
                        if self._local_gguf_frame.winfo_manager() != "pack":
                            self._local_gguf_frame.pack(
                                fill="x", before=self._detect_local_models_btn.master
                            )
                    else:
                        self._local_gguf_frame.pack_forget()
        else:
            if hasattr(self, "_ai_api_key_label"):
                self._ai_api_key_label.configure(text="Clave API")
            if hasattr(self, "_local_ai_frame"):
                self._local_ai_frame.pack_forget()
            if info.get("free"):
                self.ai_provider_note_var.set(
                    f"Gratis sin tarjeta · Variable opcional: {env_var} · {self._current_signup_url}"
                )
                self._ai_provider_note_label.configure(fg=COLORS["success"])
                self.ai_signup_btn.configure(
                    text="🔑 Obtener clave gratis",
                    bg=COLORS["cyan_dim"],
                    fg=COLORS["cyan"],
                )
            else:
                self.ai_provider_note_var.set(
                    f"Requiere saldo en tu cuenta · Variable opcional: {env_var} · {self._current_signup_url}"
                )
                self._ai_provider_note_label.configure(fg=COLORS["warning"])
                self.ai_signup_btn.configure(
                    text="🔑 Obtener clave",
                    bg=COLORS["warning_bg"],
                    fg=COLORS["warning"],
                )

    def _on_ai_provider_changed(self) -> None:
        if self._initializing_ai_form:
            return
        self._sync_ai_provider_metadata(reset_model_and_url=True)
        self.ai_status_var.set("")

    def select_ai_provider(self, provider: str) -> None:
        """Selecciona un proveedor de IA por clave ('local', 'ollama', 'local_server', 'groq', 'openrouter', 'gemini', 'deepseek') o etiqueta."""
        key = provider.strip().lower()
        if key in AI_PROVIDER_LABELS:
            self.ai_provider_var.set(AI_PROVIDER_LABELS[key])
        elif provider in AI_LABEL_TO_PROVIDER:
            self.ai_provider_var.set(provider)

    def _get_local_models_dir(self) -> Path:
        try:
            from asistente_voz.local_llm import get_default_models_dir

            return Path(get_default_models_dir(self.config_path.parent))
        except Exception:
            return self.config_path.parent / "models"

    def _open_local_models_folder(self) -> None:
        models_dir = self._get_local_models_dir()
        try:
            models_dir.mkdir(parents=True, exist_ok=True)
            os.startfile(str(models_dir))  # type: ignore[attr-defined]
        except Exception:
            pass

    def _on_open_ai_signup(self) -> None:
        if self._selected_provider_key() == "local":
            self._open_local_models_folder()
            return
        url = self._current_signup_url or self.ai_client.get_signup_url()
        if url:
            try:
                webbrowser.open(url)
            except Exception:
                pass

    def _on_detect_local_models(self) -> None:
        if (
            hasattr(self, "_detect_local_models_btn")
            and str(self._detect_local_models_btn.cget("state")) == "disabled"
        ):
            return
        self._apply_ai_form_to_config()
        self._propagate_config()
        provider = self._selected_provider_key()
        if hasattr(self, "_detect_local_models_btn"):
            self._detect_local_models_btn.configure(
                state="disabled", text="Detectando..."
            )
        self.ai_status_var.set("Buscando modelos locales disponibles...")
        self._ai_status_label.configure(fg=COLORS["cyan"])

        def _worker() -> None:
            models: list[str] = []
            error = ""
            try:
                list_fn = getattr(self.ai_client, "list_local_models", None)
                if callable(list_fn):
                    models = [str(m).strip() for m in (list_fn() or []) if str(m).strip()]
            except Exception as exc:
                error = str(exc)
            self._ui_call(self._apply_detected_local_models, provider, models, error)

        self._run_in_thread(_worker)

    def _apply_detected_local_models(
        self, provider: str, models: list[str], error: str
    ) -> None:
        if hasattr(self, "_detect_local_models_btn"):
            self._detect_local_models_btn.configure(
                state="normal", text="↻ Detectar modelos"
            )
        if error:
            self.ai_status_var.set(f"Error detectando modelos locales: {error}")
            self._ai_status_label.configure(fg=COLORS["error"])
            return
        if models:
            defaults = list(get_ai_provider_info(provider).get("models", []))
            combined: list[str] = []
            seen: set[str] = set()
            for item in [*models, *defaults]:
                clean = str(item).strip()
                if clean and clean not in seen:
                    seen.add(clean)
                    combined.append(clean)
            self.ai_model_combo.configure(values=combined)
            current = self.ai_model_var.get().strip()
            if not current or current not in models:
                self.ai_model_var.set(models[0])
            preview = ", ".join(models[:3])
            extra = f" (+{len(models) - 3})" if len(models) > 3 else ""
            self.ai_status_var.set(
                f"{len(models)} modelo(s) local(es) detectado(s): {preview}{extra}"
            )
            self._ai_status_label.configure(fg=COLORS["success"])
        else:
            if provider == "ollama":
                msg = "No se detectaron modelos en Ollama. Abre Ollama y descarga uno (ej. ollama pull qwen2.5:3b)."
            elif provider == "local_server":
                msg = "No se detectaron modelos en el servidor local. Comprueba que LM Studio o llama.cpp esté activo."
            else:
                msg = "No se detectaron modelos .gguf ni Ollama activo. Descarga un modelo local o inicia Ollama."
            self.ai_status_var.set(msg)
            self._ai_status_label.configure(fg=COLORS["warning"])

    def _on_browse_gguf_model(self) -> None:
        models_dir = self._get_local_models_dir()
        initial_dir = str(models_dir) if models_dir.is_dir() else str(self.config_path.parent)
        chosen = filedialog.askopenfilename(
            title="Seleccionar modelo de IA local (.gguf)",
            initialdir=initial_dir,
            filetypes=[
                ("Modelos GGUF", "*.gguf"),
                ("Todos los archivos", "*.*"),
            ],
            parent=self.root,
        )
        if not chosen:
            return
        chosen_path = Path(chosen)
        self.local_model_path_var.set(str(chosen_path))
        self.config.local_model_path = str(chosen_path)
        if chosen_path.stem:
            self.ai_model_var.set(chosen_path.stem)
            current_vals = list(self.ai_model_combo.cget("values"))
            if chosen_path.stem not in current_vals:
                self.ai_model_combo.configure(values=[chosen_path.stem, *current_vals])
        try:
            save_config(self.config, self.config_path)
        except OSError:
            pass
        self._propagate_config()
        self.ai_status_var.set(f"Modelo local seleccionado: {chosen_path.name}")
        self._ai_status_label.configure(fg=COLORS["success"])
        self._refresh_ai_status_indicators()

    def _on_download_local_model(self) -> None:
        if self._downloading_local_model:
            return
        try:
            from asistente_voz.local_llm import (
                RECOMMENDED_GGUF_MODELS,
                download_gguf_model,
                get_recommended_gguf_model,
            )
        except Exception as exc:
            self.ai_status_var.set(f"Módulo de IA local no disponible: {exc}")
            self._ai_status_label.configure(fg=COLORS["error"])
            return

        if not RECOMMENDED_GGUF_MODELS:
            self.ai_status_var.set("No hay modelos GGUF recomendados configurados.")
            self._ai_status_label.configure(fg=COLORS["warning"])
            return

        model_info = get_recommended_gguf_model(
            preferred_model_id=self.ai_model_var.get().strip()
        )
        model_id = str(model_info.get("id") or "")
        label = str(model_info.get("label") or model_id or "modelo local")
        size_label = str(model_info.get("size_label") or "")
        dest_dir = self._get_local_models_dir()

        if is_local_gguf_runtime_available():
            extra_note = (
                "\n\nMotor GGUF local integrado listo: se activará automáticamente al terminar la descarga."
            )
        else:
            extra_note = (
                "\n\nNota: no se detectó el motor GGUF integrado en este entorno; "
                "el archivo .gguf se guardará en tu carpeta de modelos y también puedes usar Ollama."
            )

        confirmed = messagebox.askyesno(
            "Descargar modelo local (.gguf)",
            f"Se descargará {label} ({size_label}) en:\n{dest_dir}\n\n"
            f"No requiere clave API y funcionará 100% en tu PC.{extra_note}\n\n¿Continuar?",
            parent=self.root,
        )
        if not confirmed:
            return

        self._downloading_local_model = True
        cancel_event = threading.Event()
        self._local_download_cancel = cancel_event
        if hasattr(self, "_local_download_btn"):
            self._local_download_btn.configure(state="disabled", text="Descargando...")
        self.ai_status_var.set(f"Iniciando descarga de {label} ({size_label})...")
        self._ai_status_label.configure(fg=COLORS["cyan"])

        last_update = [0.0]

        def _on_progress(downloaded: int, total: int) -> None:
            now_t = time.monotonic()
            if total > 0 and downloaded < total and (now_t - last_update[0]) < 0.25:
                return
            last_update[0] = now_t
            self._ui_call(self._on_local_download_progress, label, downloaded, total)

        def _worker() -> None:
            try:
                path = download_gguf_model(
                    model_id,
                    dest_dir=dest_dir,
                    on_progress=_on_progress,
                    cancel_event=cancel_event,
                )
                self._ui_call(self._on_local_download_done, True, str(path), "")
            except Exception as exc:
                self._ui_call(self._on_local_download_done, False, "", str(exc))

        self._run_in_thread(_worker)

    def _on_local_download_progress(
        self, label: str, downloaded: int, total: int
    ) -> None:
        done_mb = downloaded / (1024 * 1024)
        if total > 0:
            total_mb = total / (1024 * 1024)
            pct = min(100, int((downloaded / total) * 100))
            self.ai_status_var.set(
                f"Descargando {label}: {pct}% ({done_mb:.1f} / {total_mb:.1f} MB)"
            )
        else:
            self.ai_status_var.set(f"Descargando {label}: {done_mb:.1f} MB...")
        self._ai_status_label.configure(fg=COLORS["cyan"])

    def _on_local_download_done(
        self, ok: bool, path_str: str, error: str
    ) -> None:
        self._downloading_local_model = False
        self._local_download_cancel = None
        if hasattr(self, "_local_download_btn"):
            self._local_download_btn.configure(
                state="normal", text="⬇ Descargar modelo local"
            )
        if ok and path_str:
            dest_path = Path(path_str)
            if self._selected_provider_key() != "local":
                self.select_ai_provider("local")
            self.local_model_path_var.set(str(dest_path))
            self.config.local_model_path = str(dest_path)
            self.config.ai_provider = "local"
            self.config.ai_model = dest_path.stem
            self.ai_model_var.set(dest_path.stem)
            current_vals = list(self.ai_model_combo.cget("values"))
            if dest_path.stem not in current_vals:
                self.ai_model_combo.configure(values=[dest_path.stem, *current_vals])
            try:
                save_config(self.config, self.config_path)
            except OSError:
                pass
            self._propagate_config()
            self.ai_status_var.set(
                f"Modelo local descargado y listo: {dest_path.name}"
            )
            self._ai_status_label.configure(fg=COLORS["success"])
            self._refresh_ai_status_indicators()
            if not self._closing:
                self._on_test_ai()
        else:
            self.ai_status_var.set(f"Error al descargar modelo local: {error}")
            self._ai_status_label.configure(fg=COLORS["error"])

    def _sync_permissions_from_config(self) -> None:
        for key, toggle in self._permission_toggles.items():
            default_val = False if key == "screen_vision" else True
            val = bool(self.config.permissions.get(key, default_val))
            toggle.set(val, notify=False)

    def _sync_wake_words_with_name(self) -> None:
        name = self.name_var.get().strip() or "Jarvis"
        low = name.lower()
        suggested = [low, f"oye {low}", f"hola {low}", f"ei {low}"]
        self.wake_words_var.set(", ".join(suggested))

    def _toggle_ai_key_visibility(self) -> None:
        self._ai_key_visible = not self._ai_key_visible
        self._ai_key_entry.configure(show="" if self._ai_key_visible else "•")
        self._ai_key_toggle_btn.configure(
            text="Ocultar" if self._ai_key_visible else "Mostrar"
        )

    def _apply_ai_form_to_config(self) -> None:
        provider = self._selected_provider_key()
        info = get_ai_provider_info(provider)
        api_key = self.ai_api_key_var.get().strip()
        model = self.ai_model_var.get().strip() or str(info["default_model"])
        base_url = self.ai_base_url_var.get().strip() or str(info["base_url"])

        self.config.ai_enabled = bool(self.ai_enabled_toggle.get())
        self.config.ai_provider = provider
        self.config.ai_api_key = api_key
        self.config.ai_model = model
        self.config.ai_base_url = base_url
        if hasattr(self, "local_model_path_var"):
            self.config.local_model_path = self.local_model_path_var.get().strip()

        # Sincronización retrocompatible con campos legados si corresponde
        if provider == "deepseek":
            self.config.deepseek_api_key = api_key
            self.config.deepseek_model = model
            self.config.deepseek_base_url = base_url
        elif provider == "gemini":
            self.config.gemini_api_key = api_key

    def _on_test_ai(self) -> None:
        if str(self.ai_test_btn.cget("state")) == "disabled":
            return
        self._apply_ai_form_to_config()
        self._propagate_config()
        provider_label = self.ai_client.provider_label()
        self.ai_test_btn.configure(state="disabled", text="Probando conexión...")
        self.ai_status_var.set(f"Conectando con {provider_label}...")
        self._ai_status_label.configure(fg=COLORS["cyan"])

        def _worker() -> None:
            try:
                ok, msg = self.ai_client.test_connection()
            except Exception as exc:
                ok, msg = False, f"Error probando conexión IA: {exc}"
            self._ui_call(self._apply_ai_test_result, ok, msg)

        self._run_in_thread(_worker)

    def _apply_ai_test_result(self, ok: bool, msg: str) -> None:
        self.ai_test_btn.configure(state="normal", text="⚡ Probar conexión IA")
        self.ai_status_var.set(msg)
        self._ai_status_label.configure(
            fg=COLORS["success"] if ok else COLORS["error"]
        )
        self._refresh_ai_status_indicators()
        if not ok:
            self._ai_pill.configure(fg=COLORS["error"], bg=COLORS["error_bg"])

    def _on_save_settings(self) -> None:
        new_name = self.name_var.get().strip() or "Jarvis"
        raw_wakes = self.wake_words_var.get()
        wake_words = [w.strip().lower() for w in raw_wakes.split(",") if w.strip()]
        if not wake_words:
            wake_words = [new_name.lower(), f"oye {new_name.lower()}"]

        self.config.assistant_name = new_name
        self.config.wake_words = wake_words
        if hasattr(self, "greet_on_startup_toggle"):
            self.config.greet_on_startup = bool(self.greet_on_startup_toggle.get())
        self.config.language = self.language_var.get().strip() or "es-ES"
        self.config.microphone_device = self._microphone_choice_map.get(
            self.microphone_var.get(), -1
        )
        self.config.microphone_sensitivity = next(
            (key for key, label in MIC_SENSITIVITY_LABELS.items() if label == self.mic_sensitivity_var.get()),
            "alta",
        )

        self._apply_ai_form_to_config()

        browser_label = self.browser_var.get()
        self.config.preferred_browser = BROWSER_LABEL_TO_KEY.get(
            browser_label, "opera_gx"
        )

        previous_engine = self.config.tts_engine
        tts_label = self.tts_engine_var.get()
        self.config.tts_engine = TTS_LABEL_TO_KEY.get(tts_label, "auto")
        self.config.tts_voice = self._voice_value_to_save(
            self.config.tts_engine, self.tts_voice_var.get().strip()
        )
        self.config.elevenlabs_api_key = self.elevenlabs_api_key_var.get().strip()
        self.config.fish_api_key = self.fish_api_key_var.get().strip()

        # Guardar opciones de escritorio, STT local, streaming TTS y actualizaciones
        if hasattr(self, "stt_engine_var"):
            self.config.stt_engine = STT_LABEL_TO_KEY.get(
                self.stt_engine_var.get(),
                str(getattr(self.config, "stt_engine", "google") or "google"),
            )
        if hasattr(self, "minimize_to_tray_toggle"):
            self.config.minimize_to_tray = bool(self.minimize_to_tray_toggle.get())
        if hasattr(self, "streaming_tts_toggle"):
            self.config.streaming_tts_enabled = bool(self.streaming_tts_toggle.get())
        if hasattr(self, "check_updates_toggle"):
            self.config.check_updates_on_startup = bool(self.check_updates_toggle.get())
        if hasattr(self, "global_hotkey_var"):
            new_hotkey = self.global_hotkey_var.get().strip() or DEFAULT_HOTKEY
            prev_hotkey = str(getattr(self.config, "global_hotkey", DEFAULT_HOTKEY) or DEFAULT_HOTKEY)
            self.config.global_hotkey = new_hotkey
            if new_hotkey != prev_hotkey:
                self._reload_global_hotkey(new_hotkey)

        if self.config.tts_engine == "off":
            self._muted = True
            self.speaker.stop()
            self._refresh_mute_button()
        elif previous_engine == "off":
            self._muted = False
            self._refresh_mute_button()

        try:
            saved_path = save_config(self.config, self.config_path)
            self._propagate_config()
            self._update_window_title()
            if self._placeholder_active:
                self._set_entry_placeholder()
            self.browser_pill_var.set(
                f"Navegador: {self._browser_display_name(self.config.preferred_browser)}"
            )
            self.ai_status_var.set("")
            self._refresh_ai_status_indicators()
            self.settings_feedback_var.set(
                f"Configuración guardada en {saved_path.name}"
            )
            short_ai = AI_PROVIDER_SHORT_NAMES.get(
                self.config.ai_provider, self.config.ai_provider
            )
            self._append_system_message(
                f"¡Listo! Guardé los cambios de {self.config.assistant_name} "
                f"(IA: {short_ai}, navegador: {self._browser_display_name(self.config.preferred_browser)})."
            )
        except OSError as exc:
            self.settings_feedback_var.set(f"No se pudo guardar: {exc}")
        except Exception as exc:
            self.settings_feedback_var.set(
                f"No se pudo aplicar la configuración: {type(exc).__name__}: {exc}"
            )

    def _on_test_voice(self) -> None:
        self.config.tts_engine = TTS_LABEL_TO_KEY.get(
            self.tts_engine_var.get(), self.config.tts_engine
        )
        self.config.elevenlabs_api_key = self.elevenlabs_api_key_var.get().strip()
        self.config.fish_api_key = self.fish_api_key_var.get().strip()
        self.config.tts_voice = self._voice_value_to_save(
            self.config.tts_engine, self.tts_voice_var.get().strip()
        )
        self.speaker.config = self.config

        if (self.config.tts_engine or "").strip().lower() in {
            "off",
            "none",
            "disabled",
            "mute",
            "silenciado",
        }:
            message = (
                "La voz de salida está desactivada (solo texto). "
                "Elige Automático, Edge Neural o Windows SAPI para probar la voz."
            )
            self._set_state("idle", message)
            parent = getattr(self, "root", None)
            if parent is not None:
                messagebox.showinfo("Voz desactivada", message, parent=parent)
            else:
                messagebox.showinfo("Voz desactivada", message)
            return

        test_seq = getattr(self, "_voice_test_seq", 0) + 1
        self._voice_test_seq = test_seq
        name = self.name_var.get().strip() or self.config.assistant_name
        sample = f"¡Hola! Soy {name}, y ya estoy listo para echarte una mano."
        self._set_state("speaking", "Probando voz configurada...")
        try:
            self.speaker.speak_async(
                sample,
                on_result=lambda ok, seq=test_seq: self._ui_call(
                    self._voice_test_finished, ok, seq
                ),
            )
        except Exception as exc:
            self._set_state("idle", f"Error de voz: {exc}")
            parent = getattr(self, "root", None)
            if parent is not None:
                messagebox.showwarning("No se pudo probar la voz", str(exc), parent=parent)
            else:
                messagebox.showwarning("No se pudo probar la voz", str(exc))

    def _voice_test_finished(self, ok: bool, test_seq: int | None = None) -> None:
        if test_seq is not None and test_seq != getattr(self, "_voice_test_seq", test_seq):
            return
        if ok:
            if getattr(self.speaker, "last_fish_failed", False):
                detail = (getattr(self.speaker, "last_fish_error", "") or "").strip()
                suffix = f" ({detail})" if detail else ""
                self._set_state("idle", f"Fish Audio gratis no respondió{suffix}.")
                return
            if getattr(self.speaker, "last_elevenlabs_failed", False):
                detail = (getattr(self.speaker, "last_elevenlabs_error", "") or "").strip()
                suffix = f" ({detail})" if detail else ""
                self._set_state("idle", f"ElevenLabs no respondió{suffix}; se usó la voz estándar de respaldo.")
                return
            if getattr(self.speaker, "last_local_clone_failed", False):
                self._set_state("idle", "La clonación local está bloqueada; se reprodujo con la voz estándar de respaldo.")
                return
            self._set_state("idle", "Prueba de voz terminada.")
            return
        generic_detail = (getattr(self.speaker, "last_error", "") or "").strip()
        if self.config.tts_engine == "local_clone":
            message = "Windows bloqueó o no pudo cargar el motor de clonación local. Prueba una voz normal (Edge o Windows) o autoriza Jarvis desde Seguridad de Windows."
            if generic_detail:
                message = f"{message}\n\nDetalle: {generic_detail}"
        elif self.config.tts_engine == "elevenlabs":
            detail = (getattr(self.speaker, "last_elevenlabs_error", "") or generic_detail).strip()
            message = "No se pudo generar la voz de ElevenLabs. Comprueba la clave API, los créditos de la cuenta y que el perfil se haya creado correctamente."
            if detail:
                message = f"{message}\n\nDetalle: {detail}"
        elif self.config.tts_engine == "fish_free":
            detail = (getattr(self.speaker, "last_fish_error", "") or generic_detail).strip()
            message = f"No se pudo generar voz con Fish Audio s3-pro-free. {detail}".strip()
        else:
            message = "No se pudo reproducir la voz. Revisa el motor seleccionado y que haya una voz de Windows disponible."
            if generic_detail:
                message = f"{message}\n\nDetalle: {generic_detail}"
        self._set_state("idle", message)
        parent = getattr(self, "root", None)
        if parent is not None:
            messagebox.showwarning("No se pudo probar la voz", message, parent=parent)
        else:
            messagebox.showwarning("No se pudo probar la voz", message)

    def _test_elevenlabs_connection(self) -> None:
        if str(self.elevenlabs_test_btn.cget("state")) == "disabled":
            return
        key = self.elevenlabs_api_key_var.get().strip()
        if not key:
            self.elevenlabs_status_var.set("Pega primero la clave API.")
            return
        self.elevenlabs_test_btn.configure(state="disabled", text="Probando…")

        def _worker() -> None:
            try:
                test_api_key(key)
                ok, message = True, "Clave válida; conexión con ElevenLabs correcta."
            except Exception as exc:
                ok, message = False, str(exc)
            self._ui_call(self._apply_elevenlabs_test_result, ok, message)

        self._run_in_thread(_worker)

    def _apply_elevenlabs_test_result(self, ok: bool, message: str) -> None:
        try:
            self.elevenlabs_test_btn.configure(
                state="normal", text="⚡ Probar conexión ElevenLabs"
            )
        except tk.TclError:
            return
        self.elevenlabs_status_var.set(message)
        try:
            self.elevenlabs_status_label.configure(
                fg=COLORS["success"] if ok else COLORS["error"]
            )
        except (tk.TclError, IndexError):
            pass

    def _test_fish_connection(self) -> None:
        if str(self.fish_test_btn.cget("state")) == "disabled":
            return
        key = self.fish_api_key_var.get().strip()
        if not key:
            self.fish_status_var.set("Pega primero la clave API.")
            return
        self.fish_test_btn.configure(state="disabled", text="Probando…")

        def _worker() -> None:
            try:
                voice_fish.test_api_key(key)
                ok, message = True, "Fish Audio respondió con s3-pro-free (prueba gratuita)."
            except Exception as exc:
                ok, message = False, str(exc)
            self._ui_call(self._apply_fish_test_result, ok, message)

        self._run_in_thread(_worker)

    def _apply_fish_test_result(self, ok: bool, message: str) -> None:
        try:
            self.fish_test_btn.configure(state="normal", text="⚡ Probar modelo gratis")
            self.fish_status_var.set(message)
            self.fish_status_label.configure(fg=COLORS["success"] if ok else COLORS["error"])
        except tk.TclError:
            return

    def _add_local_voice_profile(self) -> None:
        source = filedialog.askopenfilename(
            title="Selecciona un audio claro (recomendado para clon: 1–2 minutos)",
            filetypes=[
                ("Archivos de audio", "*.wav *.ogg *.opus *.mp3 *.m4a *.flac *.aiff *.aif"),
                ("Todos los archivos", "*.*"),
            ],
        )
        if not source:
            return
        proposed_name = self.voice_profile_name_var.get().strip() or Path(source).stem.strip() or "Mi voz"
        resolution = self._resolve_voice_profile_name(proposed_name)
        if resolution is None:
            return
        profile_name, replace_index = resolution
        self.voice_profile_name_var.set(profile_name)
        key = (self.config.gemini_api_key or (self.config.ai_api_key if self.config.ai_provider == "gemini" else "")).strip()
        use_gemini = False
        if key:
            use_gemini = messagebox.askyesno(
                "Enviar audio a Gemini",
                "Jarvis enviará este audio a Google Gemini por internet para transcribirlo y analizar su actitud y estilo. "
                "El perfil y una copia WAV se guardarán en este PC. ¿La persona que habla dio su consentimiento y quieres continuar?",
            )
            if not use_gemini:
                return
        eleven_key = self.elevenlabs_api_key_var.get().strip()
        fish_key = self.fish_api_key_var.get().strip()
        use_fish_free = False
        if fish_key:
            use_fish_free = messagebox.askyesno(
                "Usar Fish Audio gratis",
                "El audio se enviará a Fish Audio para generar cada respuesta con clonación instantánea. "
                "Se usará exclusivamente el modelo s3-pro-free y no se intentará un modelo de pago. "
                "Confirma que es tu voz o tienes autorización para usarla. ¿Continuar?",
            )
        clone_with_elevenlabs = False
        if eleven_key and not use_fish_free:
            clone_with_elevenlabs = messagebox.askyesno(
                "Crear clon con ElevenLabs",
                "También se enviará el audio a ElevenLabs para crear una voz clonada en tu cuenta. "
                "Confirma que es tu voz o que tienes autorización para crear y usar su clon. ¿Continuar?",
            )
        try:
            import soundfile as sf

            profile_dir = self.config_path.parent / "voices"
            profile_dir.mkdir(parents=True, exist_ok=True)
            safe_name = "".join(ch for ch in profile_name if ch.isalnum() or ch in " _-").strip().replace(" ", "_")[:50] or "voz"
            local_audio = profile_dir / f"{safe_name}.wav"
            suffix = 2
            while local_audio.exists():
                local_audio = profile_dir / f"{safe_name}_{suffix}.wav"
                suffix += 1
            samples, sample_rate = sf.read(source, dtype="float32", always_2d=True)
            if samples.shape[0] == 0:
                raise ValueError("El archivo de audio está vacío.")
            # Qwen/Gemini/ElevenLabs usan una copia WAV mono estable aunque el original sea OGG/MP3.
            mono_samples = samples.mean(axis=1)
            sf.write(str(local_audio), mono_samples, sample_rate, subtype="PCM_16")
            local_stt_note = ""
            if use_gemini:
                audio_b64 = base64.b64encode(local_audio.read_bytes()).decode("ascii")
                prompt_text = (
                    "Analiza este audio para crear un perfil de voz y actitud. Devuelve únicamente un objeto JSON válido con estos campos: "
                    "transcript (transcripción literal de lo dicho en el idioma original, SIN etiquetas de hablante ni marcadores [inaudible]; si hay ruido o partes poco claras, omítelas en lugar de escribir [inaudible]), "
                    "style (en español, descripción detallada de rasgos observables: tono, ritmo, formalidad, calidez, humor y actitud; sin inferir identidad ni datos privados), "
                    "attitude_summary (en español, directiva concisa de máximo 180 caracteres indicando qué actitud y estilo debe adoptar Jarvis al responder), "
                    "register (exactamente uno de: cercano, directo, neutro, formal), "
                    "energy (exactamente uno de: baja, media, alta), "
                    "pace (exactamente uno de: lento, normal, rapido), "
                    "catchphrases (lista breve separada por comas de expresiones o muletillas recurrentes observables, o cadena vacía si no hay), "
                    "tts_style_tag (opcional: una sola palabra en inglés de emoción como calm, excited o serious, o cadena vacía si no aplica)."
                )
                response_schema = {
                    "type": "OBJECT",
                    "properties": {
                        "transcript": {"type": "STRING"},
                        "style": {"type": "STRING"},
                        "attitude_summary": {"type": "STRING"},
                        "register": {"type": "STRING"},
                        "energy": {"type": "STRING"},
                        "pace": {"type": "STRING"},
                        "catchphrases": {"type": "STRING"},
                        "tts_style_tag": {"type": "STRING"},
                    },
                    "required": [
                        "transcript",
                        "style",
                        "attitude_summary",
                        "register",
                        "energy",
                        "pace",
                        "catchphrases",
                        "tts_style_tag",
                    ],
                }
                payload = {
                    "contents": [{
                        "parts": [
                            {"text": prompt_text},
                            {"inline_data": {"mime_type": "audio/wav", "data": audio_b64}},
                        ]
                    }],
                    "generationConfig": {
                        "responseMimeType": "application/json",
                        "responseSchema": response_schema,
                    },
                }
                # Reutiliza el mismo modelo Gemini elegido en Ajustes; no fijar un
                # modelo antiguo aquí porque puede dejar de estar disponible.
                model = (
                    self.config.ai_model.strip()
                    if self.config.ai_provider == "gemini"
                    and self.config.ai_model.strip().startswith("gemini-")
                    else "gemini-3.5-flash-lite"
                )
                endpoint = (
                    "https://generativelanguage.googleapis.com/v1beta/models/"
                    f"{model}:generateContent"
                )
                req = urllib.request.Request(endpoint, data=json.dumps(payload).encode("utf-8"), headers={"x-goog-api-key": key, "Content-Type": "application/json"}, method="POST")
                # Gemini puede responder 503 cuando está temporalmente saturado.
                # Reintentar una sola vez evita bucles y respeta Retry-After.
                for attempt in range(2):
                    try:
                        with urllib.request.urlopen(req, timeout=90) as response:
                            result = json.loads(response.read().decode("utf-8"))
                        break
                    except urllib.error.HTTPError as exc:
                        if exc.code == 503 and attempt == 0:
                            retry_after = exc.headers.get("Retry-After", "2")
                            try:
                                delay = max(1, min(8, int(float(retry_after))))
                            except (TypeError, ValueError):
                                delay = 2
                            time.sleep(delay)
                            continue
                        details = exc.read().decode("utf-8", "replace")[:1200]
                        if exc.code == 503:
                            raise RuntimeError(
                                "Gemini está temporalmente saturado (HTTP 503). "
                                "La clave no necesariamente está mal. Espera un poco y vuelve a crear el perfil.\n\n"
                                f"Detalle: {details}"
                            ) from exc
                        raise RuntimeError(f"Gemini respondió HTTP {exc.code}: {details}") from exc
                analysis = json.loads(result["candidates"][0]["content"]["parts"][0]["text"])
                meta = self._normalize_voice_profile_metadata(analysis)
                if not meta["transcript"] or not meta["style"]:
                    raise ValueError("Gemini no devolvió la transcripción y el estilo completos. Prueba con un audio más claro.")
            else:
                transcript_local = ""
                try:
                    from asistente_voz.local_stt import LocalSTTEngine

                    stt_engine = LocalSTTEngine(
                        backend=getattr(self.config, "local_stt_backend", "auto"),
                        model=getattr(self.config, "local_stt_model", "small"),
                        model_path=getattr(self.config, "local_stt_model_path", ""),
                        binary_path=getattr(self.config, "local_stt_binary_path", ""),
                        language=getattr(self.config, "voice_language", "es") or "es",
                    )
                    if stt_engine.is_available():
                        transcript_local = stt_engine.transcribe_wav(local_audio)
                        local_stt_note = "transcripción local lista (sin Gemini)"
                    else:
                        local_stt_note = "sin Gemini ni STT local: transcripción vacía"
                except Exception:
                    local_stt_note = "sin Gemini: no se pudo transcribir localmente"
                meta = self._normalize_voice_profile_metadata({"transcript": transcript_local})
            elevenlabs_voice_id = ""
            elevenlabs_error = ""
            if clone_with_elevenlabs:
                try:
                    elevenlabs_voice_id = create_voice_clone(
                        str(local_audio), profile_name, eleven_key
                    )
                except Exception as exc:
                    elevenlabs_error = str(exc)
            profiles = self._voice_profiles()
            new_profile = {
                "name": profile_name[:80],
                "audio": str(local_audio),
                "transcript": meta["transcript"],
                "style": meta["style"],
                "attitude_summary": meta["attitude_summary"],
                "register": meta["register"],
                "energy": meta["energy"],
                "pace": meta["pace"],
                "catchphrases": meta["catchphrases"],
                "tts_style_tag": meta["tts_style_tag"],
                "voice_id": elevenlabs_voice_id,
                "fish_free": "1" if use_fish_free else "",
            }
            if replace_index is None:
                profiles.append(new_profile)
                profile_index = len(profiles) - 1
            else:
                profiles[replace_index] = new_profile
                profile_index = replace_index
            self.config.voice_profiles = profiles
            self.config.local_voice_audio = str(local_audio)
            self.config.local_voice_transcript = meta["transcript"]
            self.config.voice_profile_name = profile_name[:80]
            self.config.voice_style = meta["style"] or meta["attitude_summary"]
            self.config.elevenlabs_api_key = eleven_key
            self.config.fish_api_key = fish_key
            self.config.elevenlabs_voice_id = ""
            if use_fish_free:
                self.tts_engine_var.set(TTS_ENGINE_LABELS["fish_free"])
                self.config.tts_engine = "fish_free"
                self.config.tts_voice = self._profile_voice_label()
            elif elevenlabs_voice_id:
                self.config.elevenlabs_voice_id = elevenlabs_voice_id
            if elevenlabs_voice_id and not use_fish_free:
                self.tts_engine_var.set(TTS_ENGINE_LABELS["elevenlabs"])
                self.config.tts_engine = "elevenlabs"
                self.config.tts_voice = self._profile_voice_label()
            elif not use_fish_free:
                self.tts_engine_var.set(TTS_ENGINE_LABELS["auto"])
                self.config.tts_engine = "auto"
                self.config.tts_voice = "es-MX-JorgeNeural"
            save_config(self.config, self.config_path)
            self._propagate_config()
            self._refresh_voice_profiles(profile_index)
            self._sync_profile_voice_ui(
                self._profile_voice_label()
                if use_fish_free or elevenlabs_voice_id
                else self.config.tts_voice
            )
            note_suffix = f" ({local_stt_note})" if local_stt_note else ""
            if use_fish_free:
                self.settings_feedback_var.set(f"Perfil «{profile_name}» guardado con Fish Audio gratis{note_suffix}.")
            elif elevenlabs_voice_id:
                self.settings_feedback_var.set(f"Perfil «{profile_name}» guardado y clonado con ElevenLabs{note_suffix}.")
            elif elevenlabs_error:
                self.settings_feedback_var.set(
                    f"Perfil de estilo y transcripción guardados; ElevenLabs no creó el clon{note_suffix}."
                )
                messagebox.showwarning(
                    "El plan de ElevenLabs no permite clonar",
                    f"{elevenlabs_error}\n\nPuedes usar el perfil de estilo con una voz estándar. "
                    "Para obtener el timbre clonado, revisa los planes de tu cuenta ElevenLabs.",
                )
            elif local_stt_note:
                self.settings_feedback_var.set(
                    f"Perfil «{profile_name}» guardado ({local_stt_note}). Añade Gemini para analizar actitud/estilo."
                )
            else:
                self.settings_feedback_var.set(f"Perfil «{profile_name}» guardado. Para clonar el timbre, configura ElevenLabs API.")
        except Exception as exc:
            messagebox.showerror("No se pudo crear el perfil", str(exc))

    def _open_selected_app(self) -> None:
        sel = self.apps_listbox.curselection()
        if not sel:
            return
        app_name = str(self.apps_listbox.get(sel[0])).strip()
        if not app_name:
            return
        self._switch_tab("chat")
        self._submit_command(f"abre {app_name}", via_voice=False)

    def _browse_app_executable(self) -> None:
        chosen = filedialog.askopenfilename(
            title="Seleccionar aplicación o acceso directo",
            filetypes=[
                ("Aplicaciones", "*.exe;*.lnk;*.bat;*.cmd"),
                ("Todos los archivos", "*.*"),
            ],
        )
        if chosen:
            self.alias_target_var.set(chosen)

    def _browse_folder_path(self) -> None:
        chosen = filedialog.askdirectory(title="Seleccionar carpeta")
        if chosen:
            self.folder_path_var.set(chosen)

    def _add_custom_alias(self) -> None:
        alias = self.alias_name_var.get().strip().lower()
        target = self.alias_target_var.get().strip()
        if not alias or not target:
            return
        self.config.custom_app_aliases[alias] = target
        self.alias_name_var.set("")
        self.alias_target_var.set("")
        save_config(self.config, self.config_path)
        self._refresh_custom_lists()
        self._refresh_apps_async()

    def _delete_custom_alias(self) -> None:
        sel = self.alias_listbox.curselection()
        if not sel:
            return
        entry = str(self.alias_listbox.get(sel[0]))
        alias = entry.split(" -> ", 1)[0].strip()
        if alias in self.config.custom_app_aliases:
            del self.config.custom_app_aliases[alias]
            save_config(self.config, self.config_path)
            self._refresh_custom_lists()
            self._refresh_apps_async()

    def _add_custom_folder(self) -> None:
        alias = self.folder_alias_var.get().strip().lower()
        folder = self.folder_path_var.get().strip()
        if not alias or not folder:
            return
        custom_folders = getattr(self.config, "custom_folder_aliases", None)
        if isinstance(custom_folders, dict):
            custom_folders[alias] = folder
        else:
            self.config.custom_folder_aliases = {alias: folder}
        self.folder_alias_var.set("")
        self.folder_path_var.set("")
        save_config(self.config, self.config_path)
        self._refresh_custom_lists()

    def _open_selected_custom_folder(self) -> None:
        sel = self.folders_listbox.curselection()
        if not sel:
            return
        entry = str(self.folders_listbox.get(sel[0]))
        alias = entry.split(" -> ", 1)[0].strip()
        if alias:
            self._switch_tab("chat")
            self._submit_command(f"abre la carpeta {alias}", via_voice=False)

    def _delete_custom_folder(self) -> None:
        sel = self.folders_listbox.curselection()
        if not sel:
            return
        entry = str(self.folders_listbox.get(sel[0]))
        alias = entry.split(" -> ", 1)[0].strip()
        custom_folders = getattr(self.config, "custom_folder_aliases", {})
        if alias in custom_folders:
            del custom_folders[alias]
            save_config(self.config, self.config_path)
            self._refresh_custom_lists()

    def _add_custom_site(self) -> None:
        name = self.site_name_var.get().strip().lower()
        url = self.site_url_var.get().strip()
        if not name or not url:
            return
        self.config.custom_sites[name] = url
        self.site_name_var.set("")
        self.site_url_var.set("")
        save_config(self.config, self.config_path)
        self._refresh_custom_lists()

    def _delete_custom_site(self) -> None:
        sel = self.sites_listbox.curselection()
        if not sel:
            return
        entry = str(self.sites_listbox.get(sel[0]))
        name = entry.split(" -> ", 1)[0].strip()
        if name in self.config.custom_sites:
            del self.config.custom_sites[name]
            save_config(self.config, self.config_path)
            self._refresh_custom_lists()

    def _refresh_custom_lists(self) -> None:
        self.alias_listbox.delete(0, tk.END)
        for alias, target in sorted(self.config.custom_app_aliases.items()):
            self.alias_listbox.insert(tk.END, f"{alias} -> {target}")

        self.folders_listbox.delete(0, tk.END)
        custom_folders = getattr(self.config, "custom_folder_aliases", {}) or {}
        for alias, path in sorted(custom_folders.items()):
            self.folders_listbox.insert(tk.END, f"{alias} -> {path}")

        self.sites_listbox.delete(0, tk.END)
        for name, url in sorted(self.config.custom_sites.items()):
            self.sites_listbox.insert(tk.END, f"{name} -> {url}")

    def _refresh_memory_view(self) -> None:
        if not hasattr(self, "memory_listbox"):
            return
        try:
            summary = self.memory_store.get_summary()
        except Exception:
            summary = {}

        mem_file = str(summary.get("memory_file") or (self.config_path.parent / "jarvis_memory.json"))
        hist_db = str(summary.get("history_db") or (self.config_path.parent / "jarvis_history.db"))
        self.memory_paths_var.set(
            f"Config: {self.config_path}\n"
            f"Memoria: {mem_file}\n"
            f"Historial SQLite: {hist_db}"
        )

        phrases_count = int(summary.get("phrases_count") or 0)
        facts_count = int(summary.get("facts_count") or 0)
        turns_count = int(summary.get("turns_count") or 0)
        self.memory_counts_var.set(
            f"{phrases_count} frases aprendidas · {facts_count} recuerdos · {turns_count} interacciones guardadas"
        )

        light_mem = summary.get("light_memory") or {}
        if isinstance(light_mem, dict):
            light_parts: list[str] = []
            nick = str(light_mem.get("user_nickname") or "").strip()
            reg = str(light_mem.get("preferred_register") or "").strip()
            topics = light_mem.get("recurring_topics") or []
            if nick:
                light_parts.append(f"Apodo: {nick}")
            if reg:
                light_parts.append(f"Tono: {reg}")
            if isinstance(topics, list) and topics:
                t_names = [
                    str(t.get("topic") if isinstance(t, dict) else t).strip()
                    for t in topics[:3]
                ]
                t_names = [t for t in t_names if t]
                if t_names:
                    light_parts.append(f"Temas: {', '.join(t_names)}")
            self.memory_light_var.set(" · ".join(light_parts))
        else:
            self.memory_light_var.set("")

        self.memory_listbox.delete(0, tk.END)
        self._memory_items = []
        for item in summary.get("phrases") or []:
            trig = str(item.get("trigger") or item.get("key") or "").strip()
            cmd = str(item.get("command") or "").strip()
            uses = int(item.get("uses") or 0)
            key = str(item.get("key") or trig)
            if trig and cmd:
                self._memory_items.append(("phrase", key))
                self.memory_listbox.insert(
                    tk.END, f"[Frase] {trig} -> {cmd} ({uses} usos)"
                )
        for fact in summary.get("facts") or []:
            fid = fact.get("id")
            text = str(fact.get("text") or "").strip()
            if text:
                self._memory_items.append(("fact", fid if fid is not None else text))
                self.memory_listbox.insert(tk.END, f"[Recuerdo #{fid}] {text}")

    def _add_learned_phrase(self) -> None:
        trigger = self.memory_trigger_var.get().strip()
        command = self.memory_command_var.get().strip()
        if not trigger or not command:
            return
        if self.memory_store.learn_phrase(trigger, command):
            self.memory_trigger_var.set("")
            self.memory_command_var.set("")
            self._refresh_memory_view()

    def _add_memory_fact(self) -> None:
        fact = self.memory_fact_var.get().strip()
        if not fact:
            return
        self.memory_store.remember_fact(fact)
        self.memory_fact_var.set("")
        self._refresh_memory_view()

    def _delete_selected_memory(self) -> None:
        sel = self.memory_listbox.curselection()
        if not sel:
            return
        idx = int(sel[0])
        if idx < 0 or idx >= len(self._memory_items):
            return
        kind, identifier = self._memory_items[idx]
        if kind == "phrase":
            self.memory_store.forget_phrase(str(identifier))
        else:
            self.memory_store.forget_fact(identifier)
        self._refresh_memory_view()

    def _open_data_folder(self) -> None:
        folder = str(self.config_path.parent)
        try:
            os.startfile(folder)  # type: ignore[attr-defined]
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Rutinas, Perfil USER.md y Tareas Programadas
    # ------------------------------------------------------------------
    def _refresh_automation_views(self) -> None:
        self._refresh_skills_list()
        self._refresh_tasks_list()
        self._refresh_daily_summary_ui()

    def _refresh_daily_summary_ui(self) -> None:
        try:
            summary = self.automation_hub.build_daily_summary()
        except Exception:
            return
        active_tasks = int(summary.get("active_tasks_count", 0) or 0)
        next_task = summary.get("next_task")
        notes_count = len(self.automation_hub.notes.list_notes())
        skills_count = int(summary.get("active_skills_count", 0) or 0)

        if next_task:
            task_str = f"Próxima: {next_task['time_hhmm']} {next_task['name']}"
        elif active_tasks > 0:
            task_str = f"{active_tasks} tarea(s) activa(s)"
        else:
            task_str = "Sin tareas activas"

        self.daily_summary_var.set(
            f"{task_str}  ·  {skills_count} rutinas activas  ·  {notes_count} notas"
        )
        if hasattr(self, "hud_panel"):
            self.hud_panel.set_tasks_count(active_tasks)

    def _save_user_profile_md(self) -> None:
        if not hasattr(self, "user_profile_text"):
            return
        content = self.user_profile_text.get("1.0", "end-1c")
        try:
            self.automation_hub.profile.save(content)
            self.profile_save_status_var.set("Contexto guardado en USER.md")
            self._profile_save_lbl.configure(fg=COLORS["success"])
        except Exception as exc:
            self.profile_save_status_var.set(f"Error al guardar: {exc}")
            self._profile_save_lbl.configure(fg=COLORS["error"])

    def _refresh_skills_list(self) -> None:
        if not hasattr(self, "skills_list_frame"):
            return
        for child in self.skills_list_frame.winfo_children():
            child.destroy()

        skills = self.automation_hub.skills.list_skills()
        if not skills:
            tk.Label(
                self.skills_list_frame,
                text="Aún no hay skills configuradas.",
                bg=COLORS["bg_card"],
                fg=COLORS["text_muted"],
                font=(FONT_UI, 8),
            ).pack(anchor="w")
            return

        for idx, skill in enumerate(skills):
            row = tk.Frame(
                self.skills_list_frame,
                bg=COLORS["bg_input"],
                highlightbackground=COLORS["border"],
                highlightthickness=1,
            )
            row.pack(fill="x", pady=(0 if idx == 0 else 6, 0))

            inner = tk.Frame(row, bg=COLORS["bg_input"])
            inner.pack(fill="x", padx=10, pady=8)

            toggle = NeonToggle(
                inner,
                initial=skill.enabled,
                on_change=lambda val, s=skill.slug: self._toggle_skill(s, val),
                bg=COLORS["bg_input"],
            )
            toggle.pack(side="left", padx=(0, 10))

            info = tk.Frame(inner, bg=COLORS["bg_input"])
            info.pack(side="left", fill="x", expand=True)

            tk.Label(
                info,
                text=skill.name,
                bg=COLORS["bg_input"],
                fg=COLORS["text"] if skill.enabled else COLORS["text_muted"],
                font=(FONT_UI, 9, "bold"),
                anchor="w",
            ).pack(anchor="w")

            trig_txt = ", ".join(skill.triggers[:3]) if skill.triggers else "sin triggers"
            meta_txt = f"Triggers: {trig_txt}  ·  {len(skill.steps)} paso(s)"
            tk.Label(
                info,
                text=meta_txt,
                bg=COLORS["bg_input"],
                fg=COLORS["text_sec"],
                font=(FONT_UI, 8),
                anchor="w",
            ).pack(anchor="w")

            btns = tk.Frame(inner, bg=COLORS["bg_input"])
            btns.pack(side="right", padx=(8, 0))

            RoundedButton(
                btns,
                text="Ejecutar",
                command=lambda sk=skill: self._run_skill_from_ui(sk),
                bg=COLORS["violet"],
                fg=COLORS["text"],
                activebackground=COLORS["violet_hover"],
                activeforeground=COLORS["text"],
                border_color=COLORS["violet"],
                radius=7,
                padx=10,
                pady=4,
                font=(FONT_UI, 8, "bold"),
                icon="play",
                icon_size=10,
                canvas_bg=COLORS["bg_input"],
            ).pack(side="left", padx=(0, 6))

            RoundedButton(
                btns,
                text="Eliminar",
                command=lambda s=skill.slug: self._delete_skill(s),
                bg=COLORS["bg_card"],
                fg=COLORS["error"],
                activebackground=COLORS["error_bg"],
                activeforeground=COLORS["error"],
                border_color=COLORS["border"],
                radius=7,
                padx=9,
                pady=4,
                font=(FONT_UI, 8, "bold"),
                canvas_bg=COLORS["bg_input"],
            ).pack(side="left")

    def _toggle_skill(self, slug: str, enabled: bool) -> None:
        self.automation_hub.skills.toggle_skill(slug, enabled=enabled)
        self._refresh_skills_list()
        self._refresh_daily_summary_ui()

    def _run_skill_from_ui(self, skill: SkillItem) -> None:
        self._switch_tab("chat")
        self._submit_command(f"ejecuta {skill.name}")

    def _add_skill_from_ui(self) -> None:
        name = self.new_skill_name_var.get().strip()
        triggers_raw = self.new_skill_triggers_var.get().strip()
        steps_raw = self.new_skill_steps_var.get().strip()
        if not name or not steps_raw:
            self.skill_feedback_var.set("Ingresa al menos un nombre y un paso.")
            self._skill_feedback_lbl.configure(fg=COLORS["warning"])
            return
        triggers = [t.strip() for t in triggers_raw.split(",") if t.strip()] or [name.lower()]
        steps = [s.strip() for s in steps_raw.split(";") if s.strip()]
        try:
            self.automation_hub.skills.save_skill(
                name=name,
                description=f"Rutina personalizada ({len(steps)} pasos)",
                triggers=triggers,
                steps=steps,
                enabled=True,
            )
            self.new_skill_name_var.set("")
            self.new_skill_triggers_var.set("")
            self.new_skill_steps_var.set("")
            self.skill_feedback_var.set(f"Skill '{name}' guardada.")
            self._skill_feedback_lbl.configure(fg=COLORS["success"])
            self._refresh_skills_list()
            self._refresh_daily_summary_ui()
        except Exception as exc:
            self.skill_feedback_var.set(f"Error: {exc}")
            self._skill_feedback_lbl.configure(fg=COLORS["error"])

    def _delete_skill(self, slug: str) -> None:
        self.automation_hub.skills.delete_skill(slug)
        self._refresh_skills_list()
        self._refresh_daily_summary_ui()

    def _refresh_tasks_list(self) -> None:
        if not hasattr(self, "tasks_list_frame"):
            return
        for child in self.tasks_list_frame.winfo_children():
            child.destroy()

        tasks = self.automation_hub.tasks.list_tasks()
        if not tasks:
            tk.Label(
                self.tasks_list_frame,
                text="No hay tareas programadas.",
                bg=COLORS["bg_card"],
                fg=COLORS["text_muted"],
                font=(FONT_UI, 8),
            ).pack(anchor="w")
            return

        for idx, task in enumerate(tasks):
            row = tk.Frame(
                self.tasks_list_frame,
                bg=COLORS["bg_input"],
                highlightbackground=COLORS["border"],
                highlightthickness=1,
            )
            row.pack(fill="x", pady=(0 if idx == 0 else 6, 0))

            inner = tk.Frame(row, bg=COLORS["bg_input"])
            inner.pack(fill="x", padx=10, pady=8)

            toggle = NeonToggle(
                inner,
                initial=task.enabled,
                on_change=lambda val, tid=task.id: self._toggle_task(tid, val),
                bg=COLORS["bg_input"],
            )
            toggle.pack(side="left", padx=(0, 10))

            tk.Label(
                inner,
                text=task.time_hhmm,
                bg=COLORS["cyan_dim"] if task.enabled else COLORS["bg_card"],
                fg=COLORS["cyan"] if task.enabled else COLORS["text_muted"],
                font=(FONT_MONO, 9, "bold"),
                padx=8,
                pady=3,
            ).pack(side="left", padx=(0, 10))

            info = tk.Frame(inner, bg=COLORS["bg_input"])
            info.pack(side="left", fill="x", expand=True)

            tk.Label(
                info,
                text=task.name,
                bg=COLORS["bg_input"],
                fg=COLORS["text"] if task.enabled else COLORS["text_muted"],
                font=(FONT_UI, 9, "bold"),
                anchor="w",
            ).pack(anchor="w")

            tk.Label(
                info,
                text=f"Comando: {task.command}",
                bg=COLORS["bg_input"],
                fg=COLORS["text_sec"],
                font=(FONT_UI, 8),
                anchor="w",
            ).pack(anchor="w")

            RoundedButton(
                inner,
                text="Eliminar",
                command=lambda tid=task.id: self._delete_task(tid),
                bg=COLORS["bg_card"],
                fg=COLORS["error"],
                activebackground=COLORS["error_bg"],
                activeforeground=COLORS["error"],
                border_color=COLORS["border"],
                radius=7,
                padx=9,
                pady=4,
                font=(FONT_UI, 8, "bold"),
                canvas_bg=COLORS["bg_input"],
            ).pack(side="right", padx=(8, 0))

    def _toggle_task(self, task_id: str, enabled: bool) -> None:
        self.automation_hub.tasks.toggle_task(task_id, enabled=enabled)
        self._refresh_tasks_list()
        self._refresh_daily_summary_ui()

    def _add_task_from_ui(self) -> None:
        hhmm = self.new_task_time_var.get().strip()
        name = self.new_task_name_var.get().strip()
        cmd = self.new_task_cmd_var.get().strip()
        if not name or not cmd:
            self.task_feedback_var.set("Completa hora (HH:MM), nombre y comando.")
            self._task_feedback_lbl.configure(fg=COLORS["warning"])
            return
        try:
            self.automation_hub.tasks.add_task(
                name=name, time_hhmm=hhmm, command=cmd, enabled=True
            )
            self.new_task_name_var.set("")
            self.new_task_cmd_var.set("")
            self.task_feedback_var.set(f"Tarea '{name}' programada a las {hhmm}.")
            self._task_feedback_lbl.configure(fg=COLORS["success"])
            self._refresh_tasks_list()
            self._refresh_daily_summary_ui()
        except Exception as exc:
            self.task_feedback_var.set(f"Hora o datos inválidos: {exc}")
            self._task_feedback_lbl.configure(fg=COLORS["error"])

    def _delete_task(self, task_id: str) -> None:
        self.automation_hub.tasks.delete_task(task_id)
        self._refresh_tasks_list()
        self._refresh_daily_summary_ui()

    def _on_scheduled_task_triggered(self, task: ScheduledTask) -> None:
        self._ui_call(self._execute_scheduled_task_ui, task)

    def _execute_scheduled_task_ui(self, task: ScheduledTask) -> None:
        if self._closing:
            return
        self._append_system_message(
            f"Tarea programada activada: {task.name} ({task.time_hhmm})"
        )
        self._refresh_daily_summary_ui()
        self._submit_command(task.command, via_voice=False)

    # ------------------------------------------------------------------
    # Bandeja del sistema, atajo global, Mini-HUD y actualizaciones
    # ------------------------------------------------------------------
    def _create_hotkey_manager(self, *, enabled: bool) -> GlobalHotkeyManager:
        hotkey_str = str(
            getattr(self.config, "global_hotkey", DEFAULT_HOTKEY) or DEFAULT_HOTKEY
        )
        try:
            return GlobalHotkeyManager(
                hotkey=hotkey_str,
                callback=self._on_global_hotkey,
                dispatch=lambda fn: self._ui_call(fn),
                enabled=enabled,
            )
        except ValueError:
            return GlobalHotkeyManager(
                hotkey=DEFAULT_HOTKEY,
                callback=self._on_global_hotkey,
                dispatch=lambda fn: self._ui_call(fn),
                enabled=enabled,
            )

    def _start_desktop_integrations(self) -> None:
        try:
            self.tray_manager.start()
        except Exception:
            pass
        try:
            self.hotkey_manager.start()
        except Exception:
            pass

    def _reload_global_hotkey(self, new_hotkey: str) -> None:
        was_running = bool(getattr(self.hotkey_manager, "is_running", False))
        try:
            self.hotkey_manager.stop()
        except Exception:
            pass
        self.hotkey_manager = self._create_hotkey_manager(
            enabled=self._desktop_integrations_enabled or was_running
        )
        if was_running:
            try:
                self.hotkey_manager.start()
            except Exception:
                pass

    def _attach_brain_callbacks(self) -> None:
        try:
            self.brain.hud_callback = self._on_brain_hud_action
        except Exception:
            pass
        try:
            self.brain.on_timer_notify = self._on_brain_timer_notify
        except Exception:
            pass

    def _show_main_window(self) -> None:
        if self._closing:
            return
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
        except tk.TclError:
            pass

    def _hide_main_window(self) -> None:
        if self._closing:
            return
        try:
            self.root.withdraw()
        except tk.TclError:
            pass

    def _toggle_main_window(self) -> None:
        if self._closing:
            return
        try:
            state = str(self.root.state())
        except tk.TclError:
            state = "normal"
        if state in ("withdrawn", "iconic"):
            self._show_main_window()
        else:
            self._hide_main_window()

    def _toggle_mini_hud(self) -> None:
        if self._closing:
            return
        try:
            self.mini_hud.toggle()
        except Exception:
            pass

    def _on_tray_speak_now(self) -> None:
        if self._closing:
            return
        try:
            self.mini_hud.show()
        except Exception:
            pass
        self._on_speak_click()

    def _on_global_hotkey(self) -> None:
        if self._closing:
            return
        try:
            visible = self.mini_hud.toggle()
        except Exception:
            visible = False
        if visible:
            self._on_speak_click()

    def _on_mini_hud_send(self, text: str) -> None:
        if self._closing:
            return
        self._submit_command(text, via_voice=False)

    def _on_mini_hud_mic(self) -> None:
        if self._closing:
            return
        self._on_speak_click()

    def _on_brain_hud_action(self, action: str) -> None:
        self._ui_call(self._handle_hud_action_ui, action)

    def _handle_hud_action_ui(self, action: str) -> None:
        if self._closing:
            return
        cmd = (action or "").strip().lower()
        if cmd == "show":
            self.mini_hud.show()
        elif cmd == "hide":
            self.mini_hud.hide()
        elif cmd == "toggle":
            self.mini_hud.toggle()
        elif cmd == "minimize_to_tray":
            self._hide_main_window()

    def _on_brain_timer_notify(self, title: str, spoken_message: str) -> None:
        self._ui_call(self._handle_timer_notify_ui, title, spoken_message)

    def _handle_timer_notify_ui(self, title: str, spoken_message: str) -> None:
        if self._closing:
            return
        clean_title = (title or "Aviso").strip()
        clean_msg = (spoken_message or "").strip()
        display = f"⏰ {clean_title}: {clean_msg}" if clean_msg else f"⏰ {clean_title}"
        self._append_system_message(display)
        try:
            self.mini_hud.set_state("speaking" if not self._muted else "idle", display)
        except Exception:
            pass
        if (
            not self._muted
            and getattr(self.config, "tts_engine", "auto") != "off"
            and clean_msg
        ):
            try:
                self.speaker.speak_async(clean_msg)
            except Exception:
                pass

    def _on_minimize_to_tray_toggled(self, value: bool) -> None:
        self.config.minimize_to_tray = bool(value)
        try:
            save_config(self.config, self.config_path)
            self.settings_feedback_var.set("Preferencia de bandeja guardada")
        except OSError as exc:
            self.settings_feedback_var.set(f"Error al guardar: {exc}")

    def _on_streaming_tts_toggled(self, value: bool) -> None:
        self.config.streaming_tts_enabled = bool(value)
        try:
            save_config(self.config, self.config_path)
            self.settings_feedback_var.set("Preferencia de streaming TTS guardada")
        except OSError as exc:
            self.settings_feedback_var.set(f"Error al guardar: {exc}")

    def _on_check_updates_toggled(self, value: bool) -> None:
        self.config.check_updates_on_startup = bool(value)
        try:
            save_config(self.config, self.config_path)
            self.settings_feedback_var.set("Preferencia de actualizaciones guardada")
        except OSError as exc:
            self.settings_feedback_var.set(f"Error al guardar: {exc}")

    def _check_updates_async(self, *, silent: bool = False) -> None:
        if getattr(self, "_checking_updates", False):
            return
        self._checking_updates = True
        if not silent:
            if hasattr(self, "update_status_var"):
                self.update_status_var.set("Buscando actualizaciones...")
            if hasattr(self, "check_updates_btn"):
                try:
                    self.check_updates_btn.configure(state="disabled")
                except tk.TclError:
                    pass

        def _worker() -> None:
            info = None
            err = ""
            try:
                from asistente_voz.updater import check_for_updates

                info = check_for_updates()
            except Exception as exc:
                err = str(exc)
            self._ui_call(self._apply_update_check_result, info, err, silent)

        self._run_in_thread(_worker)

    def _apply_update_check_result(
        self, info: Any, error: str, silent: bool
    ) -> None:
        self._checking_updates = False
        if hasattr(self, "check_updates_btn"):
            try:
                self.check_updates_btn.configure(state="normal")
            except tk.TclError:
                pass
        if error or info is None:
            if not silent and hasattr(self, "update_status_var"):
                self.update_status_var.set(
                    f"No se pudo comprobar actualizaciones: {error or 'error desconocido'}"
                )
            return
        self._latest_update_info = info
        if getattr(info, "has_update", False):
            latest = getattr(info, "latest_version", "")
            if hasattr(self, "update_status_var"):
                self.update_status_var.set(f"¡Nueva versión disponible: v{latest}!")
            if hasattr(self, "_update_status_lbl"):
                try:
                    self._update_status_lbl.configure(fg=COLORS["success"])
                except tk.TclError:
                    pass
            if hasattr(self, "download_update_btn"):
                try:
                    if self.download_update_btn.winfo_manager() != "pack":
                        self.download_update_btn.pack(side="left", padx=(8, 0))
                except tk.TclError:
                    pass
            if callable(getattr(self, "_append_system_message", None)):
                self._append_system_message(
                    f"Nueva versión de Jarvis disponible (v{latest}). "
                    "Puedes descargarla desde Ajustes → Escritorio y actualizaciones."
                )
        elif not silent:
            current = getattr(info, "current_version", "")
            if hasattr(self, "update_status_var"):
                self.update_status_var.set(f"Jarvis está actualizado (v{current}).")
            if hasattr(self, "_update_status_lbl"):
                try:
                    self._update_status_lbl.configure(fg=COLORS["text_sec"])
                except tk.TclError:
                    pass

    def _on_open_or_download_update(self) -> None:
        info = self._latest_update_info
        if info is None:
            self._check_updates_async(silent=False)
            return
        url = str(getattr(info, "release_url", "") or getattr(info, "download_url", "") or "").strip()
        if url:
            try:
                webbrowser.open(url)
            except Exception:
                pass

    def quit_app(self) -> None:
        """Cierra Jarvis completamente (incluyendo bandeja del sistema y atajos)."""
        self._force_quit = True
        self.on_close(force_quit=True)

    # ------------------------------------------------------------------
    # Cierre limpio
    # ------------------------------------------------------------------
    def on_close(self, *, force_quit: bool = False) -> None:
        if (
            not force_quit
            and not getattr(self, "_force_quit", False)
            and bool(getattr(self.config, "minimize_to_tray", True))
            and getattr(self, "tray_manager", None) is not None
            and self.tray_manager.is_running
        ):
            self._hide_main_window()
            return

        if self._presentation is not None:
            state = self._presentation
            self.speaker.stop()
            self._present_progress(state["id"], 1.0)
            self.chat_text.mark_unset(state["mark"])
            self._presentation = None
            try:
                state["commit"]()
            except Exception:
                pass
        self._save_done.wait(timeout=2.0)
        self._closing = True
        try:
            if getattr(self, "hotkey_manager", None) is not None:
                self.hotkey_manager.stop()
        except Exception:
            pass
        try:
            if getattr(self, "tray_manager", None) is not None:
                self.tray_manager.stop()
        except Exception:
            pass
        try:
            if getattr(self, "mini_hud", None) is not None:
                self.mini_hud.destroy()
        except Exception:
            pass
        try:
            timer_mgr = getattr(self.brain, "timer_manager", None)
            if timer_mgr is not None and callable(getattr(timer_mgr, "shutdown", None)):
                timer_mgr.shutdown()
            elif callable(getattr(self.brain, "shutdown", None)):
                self.brain.shutdown()
        except Exception:
            pass
        if getattr(self, "_local_download_cancel", None) is not None:
            try:
                self._local_download_cancel.set()  # type: ignore[union-attr]
            except Exception:
                pass
        if getattr(self, "_greeting_timer_id", None) is not None:
            try:
                self.root.after_cancel(self._greeting_timer_id)  # type: ignore[arg-type]
            except tk.TclError:
                pass
            self._greeting_timer_id = None
        if self._hud_timer_id is not None:
            try:
                self.root.after_cancel(self._hud_timer_id)
            except tk.TclError:
                pass
            self._hud_timer_id = None
        if hasattr(self, "hud_panel"):
            self.hud_panel.stop()
        else:
            self.orb.stop()
        try:
            self.task_scheduler.stop()
        except Exception:
            pass
        try:
            self.voice_listener.stop_wake_loop()
        except Exception:
            pass
        try:
            self.speaker.stop()
        except Exception:
            pass
        try:
            shutdown_local_llm_runtime()
        except Exception:
            pass
        try:
            self.root.destroy()
        except tk.TclError:
            pass


def launch_gui(config_path: Path | str | None = None) -> int:
    """Inicia la ventana principal del asistente de voz de escritorio."""
    _enable_windows_dpi_awareness()
    root = tk.Tk()
    resource_root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    icon_path = resource_root / "assets" / "jarvis.ico"
    if icon_path.is_file():
        try:
            root.iconbitmap(default=str(icon_path))
        except tk.TclError:
            pass
    AssistantApp(root, config_path=config_path)
    root.mainloop()
    return 0
