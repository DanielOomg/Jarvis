"""Punto de entrada principal del asistente de voz Jarvis para Windows."""

from __future__ import annotations

import argparse
import inspect
import os
import platform
import string
import sys
from pathlib import Path
from typing import Any, Sequence

if not getattr(sys, "frozen", False):
    _project_root = Path(__file__).resolve().parent.parent
    for _candidate in (
        _project_root / ".venv" / "Lib" / "site-packages",
        _project_root / "src",
    ):
        if _candidate.is_dir():
            _candidate_str = str(_candidate)
            if _candidate_str not in sys.path:
                sys.path.insert(0, _candidate_str)

from asistente_voz import __version__
from asistente_voz.app_launcher import AppLauncher
from asistente_voz.brain import CommandBrain
from asistente_voz.browser_controller import BrowserController
from asistente_voz.config import (
    DEFAULT_CONFIG_PATH,
    DEFAULT_PERMISSIONS,
    AssistantConfig,
    get_ai_provider_info,
    load_config,
    save_config,
)
from asistente_voz.deepseek_client import CloudAIClient
from asistente_voz.file_manager import FileManager
from asistente_voz.local_llm import (
    detect_hardware_profile,
    find_llama_server_executable,
    is_llama_cpp_available,
)
from asistente_voz.memory_store import JarvisMemoryStore
from asistente_voz.models import ActionResult
from asistente_voz.system_controller import SystemController
from asistente_voz.ui_automation import WindowInteractor
from asistente_voz.voice_stt import VoiceListener
from asistente_voz.voice_tts import VoiceSpeaker

BROWSER_NAMES: dict[str, str] = {
    "opera_gx": "Opera GX",
    "chrome": "Google Chrome",
    "edge": "Microsoft Edge",
    "brave": "Brave",
    "firefox": "Mozilla Firefox",
    "default": "Predeterminado del sistema",
}

PERMISSION_LABELS: dict[str, str] = {
    "open_apps": "Abrir aplicaciones",
    "close_apps": "Cerrar aplicaciones",
    "files_and_folders": "Carpetas y mover archivos",
    "browser_navigation": "Navegación web",
    "web_search": "Búsqueda en internet",
    "chat_and_messaging": "Chats, panel lateral y mensajes",
    "camera_control": "Cámara: fotos y video",
    "system_controls": "Controles del sistema",
}


def _configure_console_encoding() -> None:
    """Evita errores de codificación con tildes en consolas Windows."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _accepts_kwarg(callable_obj: Any, param_name: str) -> bool:
    try:
        sig = inspect.signature(callable_obj)
    except (TypeError, ValueError):
        return False
    for param in sig.parameters.values():
        if param.name == param_name or param.kind == inspect.Parameter.VAR_KEYWORD:
            return True
    return False


def _build_runtime(
    config_path: Path | str | None = None,
) -> dict[str, Any]:
    resolved_path = Path(config_path) if config_path else DEFAULT_CONFIG_PATH
    config = load_config(resolved_path)

    browser_controller = BrowserController(config)
    if _accepts_kwarg(AppLauncher.__init__, "browser_controller"):
        app_launcher = AppLauncher(config, browser_controller=browser_controller)
    else:
        app_launcher = AppLauncher(config)
    system_controller = SystemController(config)
    file_manager = FileManager(config)
    ui_automation = WindowInteractor(config)
    ai_client = CloudAIClient(config)
    memory_store = JarvisMemoryStore(resolved_path.parent)
    brain_kwargs: dict[str, Any] = {
        "app_launcher": app_launcher,
        "browser_controller": browser_controller,
        "system_controller": system_controller,
        "file_manager": file_manager,
        "ui_automation": ui_automation,
        "deepseek_client": ai_client,
        "config_path": resolved_path,
    }
    if _accepts_kwarg(CommandBrain.__init__, "memory_store"):
        brain_kwargs["memory_store"] = memory_store
    brain = CommandBrain(config, **brain_kwargs)
    voice_speaker = VoiceSpeaker(config)
    listener_kwargs: dict[str, Any] = {}
    is_speaking_cb = getattr(voice_speaker, "is_speaking", None)
    if callable(is_speaking_cb) and _accepts_kwarg(
        VoiceListener.__init__, "is_speaking"
    ):
        listener_kwargs["is_speaking"] = is_speaking_cb
    if _accepts_kwarg(VoiceListener.__init__, "get_last_spoken"):
        listener_kwargs["get_last_spoken"] = lambda: (
            str(getattr(voice_speaker, "last_spoken_text", "") or ""),
            float(getattr(voice_speaker, "last_spoken_end_time", 0.0) or 0.0),
        )
    voice_listener = VoiceListener(config, **listener_kwargs)

    return {
        "config_path": resolved_path,
        "config": config,
        "app_launcher": app_launcher,
        "browser_controller": browser_controller,
        "system_controller": system_controller,
        "file_manager": file_manager,
        "ui_automation": ui_automation,
        "deepseek_client": ai_client,
        "ai_client": ai_client,
        "memory_store": memory_store,
        "brain": brain,
        "voice_speaker": voice_speaker,
        "voice_listener": voice_listener,
    }


def _format_badge(result: ActionResult) -> str:
    if result.action == "permission_denied":
        return "[Permiso denegado]"
    if result.ok:
        return "[OK]"
    return "[Error]"


def _detect_drives_summary(file_manager: FileManager) -> list[str]:
    for attr in ("list_drives", "detect_drives", "available_drives"):
        fn = getattr(file_manager, attr, None)
        if callable(fn):
            try:
                drives = fn()
                if isinstance(drives, (list, tuple, set)) and drives:
                    return [str(d) for d in drives]
            except Exception:
                pass
    # Respaldo estándar Windows
    found: list[str] = []
    for letter in string.ascii_uppercase:
        drive_path = f"{letter}:\\"
        if os.path.exists(drive_path):
            found.append(drive_path)
    return found


def _resolve_folder_preview(file_manager: FileManager, name: str) -> str:
    get_special = getattr(file_manager, "get_special_folders", None)
    if callable(get_special):
        try:
            mapping = get_special()
            if isinstance(mapping, dict) and name.lower() in mapping:
                return str(mapping[name.lower()])
        except Exception:
            pass
    for attr in ("resolve_folder", "resolve_path"):
        fn = getattr(file_manager, attr, None)
        if callable(fn):
            try:
                resolved = fn(name)
                if resolved:
                    return str(resolved)
            except Exception:
                pass
    fallback = {
        "appdata": os.environ.get("APPDATA", ""),
        "escritorio": str(Path.home() / "Desktop"),
        "descargas": str(Path.home() / "Downloads"),
        "documentos": str(Path.home() / "Documents"),
    }
    return fallback.get(name.lower(), "")


def run_check(config_path: Path | str | None = None) -> int:
    """Imprime un diagnóstico completo del entorno y el asistente en español."""
    rt = _build_runtime(config_path)
    config: AssistantConfig = rt["config"]
    resolved_path: Path = rt["config_path"]
    app_launcher: AppLauncher = rt["app_launcher"]
    browser_controller: BrowserController = rt["browser_controller"]
    file_manager: FileManager = rt["file_manager"]
    ai_client: CloudAIClient = rt["ai_client"]
    memory_store: JarvisMemoryStore = rt["memory_store"]
    voice_speaker: VoiceSpeaker = rt["voice_speaker"]
    voice_listener: VoiceListener = rt["voice_listener"]

    print("=" * 66)
    print(f"  Diagnóstico de {config.assistant_name} (Asistente de Voz v{__version__})")
    print("=" * 66)

    # 1. Entorno Python y configuración
    print("\n[1] Entorno y configuración")
    print(f"  - Python: {platform.python_version()} ({sys.executable})")
    print(f"  - Sistema operativo: {platform.system()} {platform.release()}")
    print(f"  - Nombre del asistente: {config.assistant_name}")
    print(f"  - Idioma: {config.language}")
    print(f"  - Palabras de activación: {', '.join(config.wake_words)}")
    print(
        f"  - Saludo al iniciar: {'Sí' if getattr(config, 'greet_on_startup', True) else 'No'}"
    )
    exists_label = "existe" if resolved_path.exists() else "usando valores por defecto"
    print(f"  - Archivo config.json: {resolved_path} ({exists_label})")

    # 2. Inteligencia Artificial (local sin API key o en la nube)
    print("\n[2] Inteligencia Artificial")
    ai_enabled = bool(getattr(config, "ai_enabled", True))
    provider_key = ai_client.get_active_provider()
    provider_info = get_ai_provider_info(provider_key)
    provider_label = ai_client.provider_label()
    is_free = ai_client.is_free_provider()
    is_local = ai_client.is_local_provider()
    requires_key = ai_client.requires_api_key()
    model_name = ai_client.get_active_model()
    endpoint = ai_client.endpoint_url
    env_var = str(provider_info.get("env_var") or "")
    signup_url = ai_client.get_signup_url()

    direct_cfg_key = (getattr(config, "ai_api_key", "") or "").strip()
    if not direct_cfg_key and provider_key == "deepseek":
        direct_cfg_key = (getattr(config, "deepseek_api_key", "") or "").strip()
    elif not direct_cfg_key and provider_key == "gemini":
        direct_cfg_key = (getattr(config, "gemini_api_key", "") or "").strip()
    env_key = os.environ.get(env_var, "").strip() if env_var else ""

    if not ai_enabled:
        key_state = "Desactivada en configuración (modo comandos rápidos local)"
    elif not requires_key:
        key_state = "IA local (no requiere API key)"
    elif direct_cfg_key:
        key_state = "Configurada (config.json)"
    elif env_key:
        key_state = f"Configurada (env {env_var})"
    else:
        key_state = (
            f"Sin API key — modo comandos rápidos local (consíguela en {signup_url})"
        )

    print(f"  - Proveedor activo: {provider_label} ({provider_key})")
    print(f"  - Modo: {'IA local (sin API key)' if is_local else 'Nube (requiere API key)'}")
    print(f"  - Gratuito: {'Sí (sin tarjeta)' if is_free else 'No (requiere saldo)'}")
    print(f"  - Estado de clave: {key_state}")
    print(f"  - Modelo activo: {model_name}")
    print(f"  - Endpoint API: {endpoint}")
    if is_local:
        local_model_path = (getattr(config, "local_model_path", "") or "").strip()
        if local_model_path:
            print(f"  - Modelo GGUF configurado: {local_model_path}")
        hw_profile = detect_hardware_profile()
        print(f"  - Perfil de hardware detectado: {hw_profile['summary']}")
        llama_server_exe = find_llama_server_executable()
        if llama_server_exe is not None:
            print(
                f"  - Motor local integrado (llama-server): Disponible ({llama_server_exe})"
            )
        else:
            print("  - Motor local integrado (llama-server): No encontrado")
        print(
            f"  - Motor embebido llama-cpp-python: {'Disponible' if is_llama_cpp_available() else 'No instalado (opcional)'}"
        )
        detected_local = ai_client.list_local_models()
        if detected_local:
            print(f"  - Modelos locales detectados: {', '.join(detected_local[:8])}")
        else:
            print(
                "  - Modelos locales detectados: ninguno (descarga un .gguf o inicia Ollama)"
            )

    # 3. Navegadores detectados (con énfasis en Opera GX)
    print("\n[3] Navegadores detectados")
    preferred_name = BROWSER_NAMES.get(
        config.preferred_browser, config.preferred_browser
    )
    print(f"  - Navegador preferido: {preferred_name} ({config.preferred_browser})")
    try:
        browsers = browser_controller.detect_browsers() or {}
    except Exception as exc:
        browsers = {}
        print(f"  - [Aviso] Error detectando navegadores: {exc}")

    if browsers:
        opera_status = "DETECTADO" if "opera_gx" in browsers else "no detectado"
        print(f"  - Opera GX: {opera_status}")
        for key, exe_path in browsers.items():
            label = BROWSER_NAMES.get(key, key)
            print(f"    * {label} ({key}): {exe_path}")
    else:
        print("  - Opera GX: no detectado")
        print(
            "  - No se hallaron rutas específicas; se usará el navegador predeterminado."
        )

    # 4. Unidades y carpetas detectadas (FileManager)
    print("\n[4] Unidades y carpetas detectadas (FileManager)")
    drives = _detect_drives_summary(file_manager)
    print(f"  - Unidades detectadas: {', '.join(drives) if drives else '(ninguna)'}")
    for folder_key, label in (
        ("appdata", "AppData"),
        ("escritorio", "Escritorio"),
        ("descargas", "Descargas"),
        ("documentos", "Documentos"),
    ):
        resolved_folder = _resolve_folder_preview(file_manager, folder_key)
        if resolved_folder:
            print(f"  - {label}: {resolved_folder}")
    custom_folders = getattr(config, "custom_folder_aliases", {}) or {}
    print(f"  - Alias de carpetas personalizadas: {len(custom_folders)}")

    # 5. Aplicaciones descubiertas en Windows
    print("\n[5] Aplicaciones instaladas en Windows")
    try:
        indexed_apps = app_launcher.refresh_index() or []
        app_count = len(indexed_apps)
        sample_names = app_launcher.list_apps(limit=8) or []
        print(f"  - Aplicaciones descubiertas: {app_count}")
        if sample_names:
            print(f"  - Muestra: {', '.join(sample_names)}")
    except Exception as exc:
        print(f"  - [Aviso] No se pudo construir el índice de aplicaciones: {exc}")

    # 6. Voz de salida (TTS)
    print("\n[6] Voz de salida (TTS)")
    try:
        engines = voice_speaker.available_engines() or []
    except Exception as exc:
        engines = []
        print(f"  - [Aviso] Error consultando motores TTS: {exc}")
    try:
        voices = voice_speaker.list_voices() or []
    except Exception:
        voices = []
    print(f"  - Motor configurado: {config.tts_engine}")
    print(f"  - Voz configurada: {config.tts_voice}")
    print(f"  - Motores disponibles: {', '.join(engines) if engines else 'ninguno'}")
    print(f"  - Voces listadas: {len(voices)}")

    # 7. Reconocimiento de voz (STT) y micrófono
    print("\n[7] Reconocimiento de voz (STT) y micrófono")
    try:
        stt = voice_listener.get_status() or {}
    except Exception as exc:
        stt = {
            "available": False,
            "backend": "none",
            "microphones": [],
            "error": str(exc),
        }

    stt_ok = bool(stt.get("available"))
    backend = stt.get("backend") or "ninguno"
    mics = stt.get("microphones") or []
    err = stt.get("error") or ""
    print(f"  - Disponible: {'Sí' if stt_ok else 'No'}")
    print(f"  - Backend STT: {backend}")
    print(f"  - Micrófonos detectados ({len(mics)}):")
    if mics:
        for idx, mic_name in enumerate(mics[:5], start=1):
            print(f"    {idx}. {mic_name}")
        if len(mics) > 5:
            print(f"    ... y {len(mics) - 5} más")
    else:
        print("    (ninguno reportado)")
    if err:
        print(f"  - Nota: {err}")

    # 8. Permisos activos (8 permisos granulares)
    print(f"\n[8] Permisos del asistente ({len(PERMISSION_LABELS)})")
    for perm_key, perm_label in PERMISSION_LABELS.items():
        enabled = bool(
            config.permissions.get(perm_key, DEFAULT_PERMISSIONS.get(perm_key, True))
        )
        state = "ACTIVO" if enabled else "DESACTIVADO"
        print(f"  - {perm_label} ({perm_key}): {state}")

    # 9. Memoria y aprendizaje local
    print("\n[9] Memoria y aprendizaje local")
    try:
        mem_summary = memory_store.get_summary()
        print(f"  - Archivo de memoria: {mem_summary.get('memory_file')}")
        print(f"  - Base de historial SQLite: {mem_summary.get('history_db')}")
        print(f"  - Frases aprendidas: {mem_summary.get('phrases_count', 0)}")
        print(f"  - Recuerdos guardados: {mem_summary.get('facts_count', 0)}")
        print(f"  - Interacciones registradas: {mem_summary.get('turns_count', 0)}")
    except Exception as exc:
        print(f"  - [Aviso] Error consultando memoria local: {exc}")

    print("\nDiagnóstico finalizado correctamente.")
    return 0


def run_single_command(
    text: str,
    use_voice: bool = False,
    config_path: Path | str | None = None,
) -> int:
    """Ejecuta un solo comando por consola y muestra el resultado."""
    rt = _build_runtime(config_path)
    config: AssistantConfig = rt["config"]
    resolved_path: Path = rt["config_path"]
    brain: CommandBrain = rt["brain"]
    voice_speaker: VoiceSpeaker = rt["voice_speaker"]

    result = brain.handle(text)
    if result.action in {"set_permission", "permission_updated"}:
        try:
            save_config(config, resolved_path)
        except OSError:
            pass

    badge = _format_badge(result)
    print(f"{badge} {result.message}")

    if use_voice and config.tts_engine != "off" and result.message.strip():
        try:
            voice_speaker.speak(result.message)
        except Exception:
            pass

    return 0 if result.ok else 1


def run_cli(
    use_voice: bool = False,
    config_path: Path | str | None = None,
) -> int:
    """Ejecuta el modo interactivo de consola en español."""
    rt = _build_runtime(config_path)
    config: AssistantConfig = rt["config"]
    resolved_path: Path = rt["config_path"]
    brain: CommandBrain = rt["brain"]
    voice_speaker: VoiceSpeaker = rt["voice_speaker"]
    voice_listener: VoiceListener = rt["voice_listener"]

    print("=" * 62)
    print(f"  {config.assistant_name} - Modo Consola Interactivo")
    print("=" * 62)
    if use_voice:
        stt_status = voice_listener.get_status()
        if stt_status.get("available"):
            print("Modo voz activo: pulsa Enter (vacío) o escribe 'voz' para hablar.")
        else:
            print(
                f"[Aviso] STT no disponible ({stt_status.get('error') or 'sin backend'}). "
                "Puedes escribir comandos normalmente."
            )
    print("Escribe un comando en español, 'ayuda' o 'salir' para terminar.\n")

    while True:
        try:
            prompt_hint = "[Enter=hablar] > " if use_voice else "> "
            raw = input(prompt_hint).strip()
        except (EOFError, KeyboardInterrupt):
            print("\n¡Hasta luego!")
            break

        if raw.lower() in {"salir", "exit", "quit", "adios", "adiós"}:
            print(f"{config.assistant_name}: ¡Nos vemos pronto!")
            break

        if not raw:
            if not use_voice:
                continue
            print("Escuchando...")
            ok, spoken = voice_listener.listen_once()
            if not ok or not spoken.strip():
                print(f"[Aviso] {spoken or 'No se detectó voz.'}")
                continue
            raw = spoken.strip()
            print(f"Tú (voz): {raw}")
        elif raw.lower() in {"voz", "hablar"} and use_voice:
            print("Escuchando...")
            ok, spoken = voice_listener.listen_once()
            if not ok or not spoken.strip():
                print(f"[Aviso] {spoken or 'No se detectó voz.'}")
                continue
            raw = spoken.strip()
            print(f"Tú (voz): {raw}")

        result = brain.handle(raw)
        if result.action in {"set_permission", "permission_updated"}:
            try:
                save_config(config, resolved_path)
            except OSError:
                pass

        badge = _format_badge(result)
        print(f"{config.assistant_name} {badge}: {result.message}")

        if use_voice and config.tts_engine != "off" and result.message.strip():
            try:
                voice_speaker.speak(result.message)
            except Exception:
                pass

    voice_speaker.stop()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="asistente-voz",
        description="Jarvis — Asistente de voz personal en español para Windows.",
    )
    parser.add_argument(
        "--cli",
        action="store_true",
        help="Inicia el asistente en modo consola interactivo.",
    )
    parser.add_argument(
        "--voice",
        action="store_true",
        help="Activa entrada y salida de voz en modo --cli o --cmd.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Ejecuta un diagnóstico completo del sistema y sale.",
    )
    parser.add_argument(
        "--cmd",
        type=str,
        default="",
        metavar="TEXTO",
        help="Ejecuta un único comando por consola y muestra el resultado.",
    )
    parser.add_argument(
        "--config",
        type=str,
        default=None,
        metavar="RUTA",
        help="Ruta opcional a un archivo config.json personalizado.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    _configure_console_encoding()
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.check:
        return run_check(config_path=args.config)

    if args.cmd:
        return run_single_command(
            args.cmd, use_voice=args.voice, config_path=args.config
        )

    if args.cli:
        return run_cli(use_voice=args.voice, config_path=args.config)

    from asistente_voz.gui import launch_gui

    return launch_gui(config_path=args.config)


if __name__ == "__main__":
    raise SystemExit(main())
