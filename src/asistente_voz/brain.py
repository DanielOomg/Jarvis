from __future__ import annotations

import json
import os
import re
import threading
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime
from collections.abc import Callable
from pathlib import Path
from typing import Any

from asistente_voz.automation_hub import AutomationHub, SkillItem
from asistente_voz.clipboard_tools import ClipboardAssistant
from asistente_voz.config import (
    AI_PROVIDERS,
    DEFAULT_CONFIG_PATH,
    AssistantConfig,
    get_active_voice_profile,
    get_ai_provider_info,
    save_config,
)
from asistente_voz.deepseek_client import CloudAIClient
from asistente_voz.dictation_mode import DictationSession
from asistente_voz.intent_extensions import ExtendedCommandRouter, parse_extended_intent
from asistente_voz.memory_store import JarvisMemoryStore, normalize_memory_key
from asistente_voz.models import ActionResult, Intent
from asistente_voz.personality import (
    build_personality_prompt,
    format_natural_greeting,
    normalize_register,
)
from asistente_voz.screen_vision import analyze_screen
from asistente_voz.timers_pomodoro import TimerManager
from asistente_voz.updater import check_for_updates
from asistente_voz.web_learning import is_stale, search_references

BROWSER_ALIASES: dict[str, str] = {
    "opera gx": "opera_gx",
    "operagx": "opera_gx",
    "opera_gx": "opera_gx",
    "opera": "opera",
    "google chrome": "chrome",
    "chrome": "chrome",
    "microsoft edge": "edge",
    "edge": "edge",
    "brave": "brave",
    "brave browser": "brave",
    "mozilla firefox": "firefox",
    "firefox": "firefox",
    "mozilla": "firefox",
}

GENERIC_BROWSER_PHRASES: set[str] = {
    "navegador",
    "el navegador",
    "navegador web",
    "el navegador web",
    "mi navegador",
    "browser",
    "el browser",
}

KNOWN_WEB_SITES: set[str] = {
    "google",
    "youtube",
    "gmail",
    "github",
    "twitch",
    "instagram",
    "facebook",
    "x",
    "twitter",
    "chatgpt",
    "netflix",
    "wikipedia",
    "amazon",
    "mercadolibre",
    "mercado libre",
    "reddit",
    "maps",
    "google maps",
    "drive",
    "google drive",
    "traductor",
    "google translate",
    "translate",
    "outlook",
    "linkedin",
    "tiktok",
    "pinterest",
    "bing",
    "duckduckgo",
    "canva",
    "stackoverflow",
    "stack overflow",
}

KNOWN_FOLDERS: set[str] = {
    "appdata",
    "appdata local",
    "local appdata",
    "appdata roaming",
    "roaming",
    "escritorio",
    "mi escritorio",
    "desktop",
    "descargas",
    "mis descargas",
    "downloads",
    "documentos",
    "documents",
    "mis documentos",
    "imagenes",
    "pictures",
    "mis imagenes",
    "videos",
    "mis videos",
    "musica",
    "mi musica",
    "usuario",
    "home",
    "carpeta personal",
    "temp",
    "temporales",
    "archivos de programa",
    "program files",
}

CHAT_APPS: dict[str, str] = {
    "whatsapp": "whatsapp",
    "discord": "discord",
    "instagram": "instagram",
    "messenger": "messenger",
    "telegram": "telegram",
    "slack": "slack",
    "teams": "teams",
}

SIDEBAR_APPS: dict[str, str] = {
    "whatsapp": "whatsapp",
    "discord": "discord",
    "instagram": "instagram",
    "messenger": "messenger",
    "telegram": "telegram",
    "spotify": "spotify",
    "tiktok": "tiktok",
    "twitch": "twitch",
    "x": "x",
    "twitter": "twitter",
}

SEARCH_ENGINES: dict[str, str] = {
    "google": "google",
    "youtube": "youtube",
    "yt": "youtube",
    "wikipedia": "wikipedia",
    "wiki": "wikipedia",
    "duckduckgo": "duckduckgo",
    "duck duck go": "duckduckgo",
    "internet": "google",
    "la web": "google",
    "web": "google",
}

PERMISSION_LABELS: dict[str, str] = {
    "open_apps": "abrir aplicaciones",
    "close_apps": "cerrar aplicaciones",
    "files_and_folders": "abrir carpetas y mover archivos",
    "browser_navigation": "navegar por internet y controlar el navegador",
    "web_search": "hacer búsquedas en internet",
    "chat_and_messaging": "entrar a chats, panel lateral y enviar mensajes",
    "camera_control": "controlar la cámara",
    "system_controls": "usar controles del sistema",
    "screen_vision": "ver y analizar tu pantalla",
}

WAKE_PHONETIC_VARIANTS: dict[str, tuple[str, ...]] = {
    "jarvis": (
        "jarvis",
        "yarvis",
        "charvis",
        "harvis",
        "garvis",
        "jarbis",
        "yarbis",
        "yervis",
        "llarvis",
    ),
}

_ORDINALS_ES: dict[str, int] = {
    "primer": 1,
    "primero": 1,
    "primera": 1,
    "1er": 1,
    "1ro": 1,
    "uno": 1,
    "segundo": 2,
    "segunda": 2,
    "2do": 2,
    "dos": 2,
    "tercer": 3,
    "tercero": 3,
    "tercera": 3,
    "3er": 3,
    "3ro": 3,
    "tres": 3,
    "cuarto": 4,
    "cuarta": 4,
    "4to": 4,
    "cuatro": 4,
    "quinto": 5,
    "quinta": 5,
    "5to": 5,
    "cinco": 5,
    "sexto": 6,
    "sexta": 6,
    "septimo": 7,
    "septima": 7,
    "octavo": 8,
    "octava": 8,
    "noveno": 9,
    "novena": 9,
    "decimo": 10,
    "decima": 10,
}

_DAYS_ES = [
    "lunes",
    "martes",
    "miércoles",
    "jueves",
    "viernes",
    "sábado",
    "domingo",
]

_MONTHS_ES = [
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
]

_OPEN_VERBS = (
    r"(?:abre|abrir|abreme|abras|ejecuta|ejecutar|ejecutes|inicia|iniciar|"
    r"inicies|lanza|lanzar|lances|arranca|arrancar|pon|poner|ponme|pongas|"
    r"corre|correr)"
)

_WEB_NAV_VERBS = (
    r"(?:entra\s+a|entrar\s+a|entres\s+a|entra\s+en|entrar\s+en|"
    r"ve\s+a|ir\s+a|vayas\s+a|anda\s+a|navega\s+a|navegar\s+a|visita|visitar|"
    r"accede\s+a|acceder\s+a|dirigete\s+a)"
)

_CLOSE_VERBS = (
    r"(?:cierra|cerrar|cierrame|cierres|termina|terminar|finaliza|finalizar|"
    r"mata|matar|deten|detener)"
)

_SEARCH_VERBS = (
    r"(?:busca|buscar|buscame|busques|encuentra|encontrar|investiga|investigar|"
    r"consulta|consultar|googlea|googlear)"
)

_BROWSER_ALT = "|".join(
    re.escape(k).replace(r"\ ", r"\s+")
    for k in (
        sorted(BROWSER_ALIASES.keys(), key=len, reverse=True)
        + sorted(GENERIC_BROWSER_PHRASES, key=len, reverse=True)
    )
)
_BROWSER_END_RE = re.compile(
    rf"(?:^|\s)(?:en|con|usando|por|desde|dentro\s+de)\s+(?:el\s+navegador\s+|el\s+|la\s+)?(?P<br>{_BROWSER_ALT})\s*$"
)
_BROWSER_START_RE = re.compile(
    rf"^(?:en|con|usando|por|desde|dentro\s+de)\s+(?:el\s+navegador\s+|el\s+|la\s+)?(?P<br>{_BROWSER_ALT})(?:\s+|$)"
)

_CHAT_APP_ALT = "|".join(re.escape(k) for k in sorted(CHAT_APPS.keys(), key=len, reverse=True))
_CHAT_APP_END_RE = re.compile(rf"(?:^|\s)(?:en|de|por|desde)\s+(?P<app>{_CHAT_APP_ALT})\s*$")
_CHAT_APP_START_RE = re.compile(rf"^(?:(?:de|en)\s+)?(?P<app>{_CHAT_APP_ALT})\s+")

_SIDEBAR_APP_ALT = "|".join(re.escape(k) for k in sorted(SIDEBAR_APPS.keys(), key=len, reverse=True))
_SIDEBAR_OPEN_RE = re.compile(
    rf"^(?:{_OPEN_VERBS}|pasa\s+a|cambia\s+a|ve\s+a|entra\s+a)\s+(?:el\s+|la\s+)?(?P<app>{_SIDEBAR_APP_ALT})\s+"
    rf"(?:en|desde|por)\s+(?:el\s+|la\s+)?(?:panel|barra)\s+lateral(?:\s+de\s+(?:opera(?:\s+gx)?))?$"
)
_SIDEBAR_SWITCH_RE = re.compile(
    rf"^(?:pasa|pasar|cambia|cambiar)\s+a\s+(?P<app>{_SIDEBAR_APP_ALT})\s+en\s+(?P<br>opera(?:\s+gx)?)$"
)
_SIDEBAR_PANEL_RE = re.compile(
    rf"^(?:{_OPEN_VERBS})\s+(?:el\s+|la\s+)?(?:panel|barra)\s+lateral\s+de\s+(?P<app>{_SIDEBAR_APP_ALT})(?:\s+en\s+opera(?:\s+gx)?)?$"
)

_SEARCH_ENGINE_ALT = "|".join(
    re.escape(k).replace(r"\ ", r"\s+")
    for k in sorted(SEARCH_ENGINES.keys(), key=len, reverse=True)
)
_SEARCH_ENGINE_START_RE = re.compile(rf"^en\s+(?P<eng>{_SEARCH_ENGINE_ALT})(?:\s+|$)")
_SEARCH_ENGINE_END_RE = re.compile(rf"\s+en\s+(?P<eng>{_SEARCH_ENGINE_ALT})\s*$")

_STT_DIRECT_REPLACEMENTS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern, flags=re.IGNORECASE), replacement)
    for pattern, replacement in (
        (r"\bopera\s+ge\s+equis\b", "Opera GX"),
        (r"\bopera\s+g\s+x\b", "Opera GX"),
        (r"\boperagx\b", "Opera GX"),
        (r"\boperar\s+ge\s+equis\b", "Opera GX"),
        (r"\boperar\s+gx\b", "Opera GX"),
        (
            r"\b((?:abre|abrir|abreme|ábreme|inicia|iniciar|ejecuta|ejecutar|lanza|pon|"
            r"cierra|cerrar|en|con|usando|de|del|entra\s+a|ve\s+a|ir\s+a)\s+(?:el\s+)?)operar\b",
            r"\1opera",
        ),
        (r"\b(?:yutub|yutu|yutube)\b", "YouTube"),
        (
            r"\b((?:abre|abrir|abreme|ábreme|entra\s+a|entrar\s+a|ve\s+a|ir\s+a|busca\s+en|en)\s+)yo\s+tuve\b",
            r"\1YouTube",
        ),
        (r"\b(?:maincraft|main\s+craft|mi\s+craft|maicra|mayncraft|mine\s+craft)\b", "Minecraft"),
        (r"\b(?:guasap|wasap|what\s+app|whats\s+app|wasapp|wasa)\b", "WhatsApp"),
        (r"\b(?:discor|discort)\b", "Discord"),
        (r"\b(?:app\s+data|apdata|ap\s+data|abdata)\b", "AppData"),
        (r"\b(?:instagran|istagram)\b", "Instagram"),
        (r"\b(?:gugul|gugle)\b", "Google"),
        (r"\b(?:tuitsh|tuich)\b", "Twitch"),
    )
)

_POLITE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^(?:me\s+)?(?:puedes|podrias|podrías|podes|podés)\s+", flags=re.IGNORECASE),
    re.compile(r"^(?:quiero|necesito|quisiera)\s+que\s+(?:me\s+)?", flags=re.IGNORECASE),
    re.compile(r"^(?:hazme|haz)\s+el\s+favor\s+de\s+", flags=re.IGNORECASE),
    re.compile(r"^oye\s*,?\s+", flags=re.IGNORECASE),
)

_WEB_LEARNING_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^(?:investiga y aprende|aprende de internet|actualiza lo aprendido)\s+(?:sobre|acerca de)\s+(.+)$", flags=re.IGNORECASE), "web_learn"),
    (re.compile(r"^olvida lo aprendido\s+(?:sobre|acerca de)\s+(.+)$", flags=re.IGNORECASE), "web_forget"),
    (re.compile(r"^explica lo aprendido\s+(?:sobre|acerca de)\s+(.+)$", flags=re.IGNORECASE), "web_explain"),
    (re.compile(r"^fuentes de lo aprendido\s+(?:sobre|acerca de)\s+(.+)$", flags=re.IGNORECASE), "web_sources"),
)

_HELP_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p)
    for p in (
        r"^ayuda$",
        r"^ayudame$",
        r"^necesito\s+ayuda$",
        r"^que\s+puedes\s+hacer$",
        r"^que\s+sabes\s+hacer$",
        r"^que\s+comandos\s+(?:tienes|hay|aceptas|entiendes)$",
        r"^(?:muestra|dime|lista\s+de)\s+(?:los\s+)?comandos$",
        r"^comandos$",
        r"^como\s+(?:funcionas|te\s+uso)$",
        r"^instrucciones$",
        r"^menu\s+de\s+ayuda$",
    )
)

_LIST_APPS_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p)
    for p in (
        r"^que\s+(?:aplicaciones|apps|programas)\s+(?:tienes|hay|conoces|estan\s+instaladas|instaladas|puedes\s+abrir)$",
        r"^(?:dime|muestra|muestrame|ver|listar|lista)\s+(?:la\s+lista\s+de\s+|las\s+|los\s+)?(?:aplicaciones|apps|programas)(?:\s+(?:instaladas|disponibles|detectadas))?$",
        r"^lista\s+de\s+(?:aplicaciones|apps|programas)$",
        r"^(?:aplicaciones|apps|programas)\s+(?:disponibles|instaladas|detectadas)$",
    )
)

_CAMERA_STOP_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^(?:deten|detener|para|parar|termina|terminar|deja\s+de|corta)\s+(?:la\s+)?(?:grabacion|grabar|el\s+video)$"),
    re.compile(r"^(?:deja|para)\s+de\s+grabar$"),
)

_CAMERA_RECORD_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^(?:abre|abrir|abreme|pon|inicia|enciende)\s+(?:la\s+)?camara\s+y\s+(?:empieza\s+a\s+|ponte\s+a\s+|inicia\s+a\s+)?(?:graba|grabar)(?:\s+un\s+video)?$"),
    re.compile(r"^(?:empieza|inicia|pon|ponte|comienza)\s+a\s+grabar(?:\s+un\s+video|\s+con\s+la\s+camara)?$"),
    re.compile(r"^(?:graba|grabar|grabame)\s+(?:un\s+)?(?:video|clip)(?:\s+con\s+la\s+camara)?$"),
    re.compile(r"^(?:graba|inicia\s+la\s+grabacion)$"),
)

_CAMERA_PHOTO_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^(?:abre|abrir|abreme)\s+(?:la\s+)?camara\s+y\s+(?:toma|saca|haz|tomame|sacame)\s+(?:una\s+)?foto$"),
    re.compile(r"^(?:toma|tomar|tomame|saca|sacar|sacame|haz|hacer|hazme)\s+(?:una\s+)?(?:foto|fotografia|selfie)(?:\s+con\s+la\s+camara)?$"),
)

_CAMERA_OPEN_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^(?:abre|abrir|abreme|inicia|enciende|pon)\s+(?:la\s+)?camara$"),
)

_BROWSER_ACTION_RULES: tuple[tuple[str, tuple[re.Pattern[str], ...]], ...] = (
    (
        "new_tab",
        (re.compile(r"^(?:abre|abrir|abreme|abras|crea|crear|pon)?\s*(?:una\s+)?(?:nueva\s+pestana|pestana\s+nueva|otra\s+pestana)$"),),
    ),
    (
        "close_tab",
        (
            re.compile(r"^(?:cierra|cerrar|cierrame|cierres)\s+(?:la\s+|esta\s+)?pestana(?:\s+actual)?$"),
            re.compile(r"^pestana\s+cerrar$"),
        ),
    ),
    (
        "next_tab",
        (
            re.compile(r"^(?:ir\s+a\s+la\s+|ve\s+a\s+la\s+|cambia\s+a\s+la\s+|avanza\s+a\s+la\s+)?(?:pestana\s+siguiente|siguiente\s+pestana|proxima\s+pestana)$"),
            re.compile(r"^(?:cambia|avanza)\s+de\s+pestana$"),
        ),
    ),
    (
        "prev_tab",
        (re.compile(r"^(?:ir\s+a\s+la\s+|ve\s+a\s+la\s+|vuelve\s+a\s+la\s+|regresa\s+a\s+la\s+)?(?:pestana\s+anterior|anterior\s+pestana|pestana\s+previa)$"),),
    ),
    (
        "reload",
        (re.compile(r"^(?:recarga|recargar|recargues|refresca|refrescar|actualiza|actualizar|vuelve\s+a\s+cargar)(?:\s+(?:la\s+|esta\s+)?(?:pagina|pestana|web))?$"),),
    ),
    (
        "back",
        (
            re.compile(r"^(?:volver|vuelve|ir|ve|regresa|regresar)\s+(?:hacia\s+)?atras$"),
            re.compile(r"^(?:atras|pagina\s+anterior)$"),
        ),
    ),
    (
        "forward",
        (
            re.compile(r"^(?:ir|ve|avanza|avanzar)\s+(?:hacia\s+)?adelante$"),
            re.compile(r"^(?:adelante|pagina\s+siguiente|avanza\s+pagina|avanzar\s+pagina)$"),
        ),
    ),
)

_SYSTEM_CONTROL_RULES: tuple[tuple[str, tuple[re.Pattern[str], ...]], ...] = (
    (
        "volume_up",
        (
            re.compile(r"^(?:sube|subir|subas|subele|aumenta|aumentar|incrementa)\s+(?:el\s+|al\s+)?(?:volumen|sonido)(?:\s+.*)?$"),
            re.compile(r"^mas\s+(?:volumen|sonido)$"),
        ),
    ),
    (
        "volume_down",
        (
            re.compile(r"^(?:baja|bajar|bajes|bajale|disminuye|disminuir|reduce)\s+(?:el\s+|al\s+)?(?:volumen|sonido)(?:\s+.*)?$"),
            re.compile(r"^menos\s+(?:volumen|sonido)$"),
        ),
    ),
    (
        "volume_mute",
        (
            re.compile(r"^(?:silencia|silenciar|silencies|mute|mutear|desmutear)(?:\s+(?:el\s+)?(?:volumen|sonido|audio|pc|equipo))?$"),
            re.compile(r"^(?:pon|poner|quita|quitar|activa|activar)\s+(?:el\s+)?(?:silencio|sonido|audio|mute)$"),
            re.compile(r"^(?:sin\s+sonido|sin\s+volumen|silencio)$"),
        ),
    ),
    (
        "media_next",
        (
            re.compile(r"^(?:siguiente|proxima)\s+(?:cancion|pista|tema|musica)$"),
            re.compile(r"^(?:cancion|pista|tema)\s+siguiente$"),
            re.compile(r"^(?:pasa|cambiar|cambia|salta|adelanta)\s+(?:de\s+|la\s+)?(?:cancion|pista|tema)$"),
        ),
    ),
    (
        "media_prev",
        (
            re.compile(r"^(?:anterior|previa)\s+(?:cancion|pista|tema)$"),
            re.compile(r"^(?:cancion|pista|tema)\s+(?:anterior|previa)$"),
            re.compile(r"^(?:vuelve|regresa)\s+a\s+la\s+(?:cancion|pista)\s+anterior$"),
        ),
    ),
    (
        "media_play_pause",
        (
            re.compile(r"^(?:pausa|pausar|pauses|play|reproduce|reproducir|reanuda|reanudar|continua|continuar)(?:\s+(?:la\s+|el\s+)?(?:musica|cancion|video|reproduccion|audio))?$"),
            re.compile(r"^(?:pon|quita|dale)\s+(?:en\s+)?(?:pausa|play)$"),
            re.compile(r"^deten\s+la\s+(?:musica|reproduccion)$"),
        ),
    ),
    (
        "time",
        (
            re.compile(r"^(?:dime\s+|cual\s+es\s+)?(?:la\s+)?hora(?:\s+actual)?$"),
            re.compile(r"^(?:dime\s+)?que\s+horas?\s+(?:es|son)$"),
            re.compile(r"^me\s+dices\s+la\s+hora$"),
        ),
    ),
    (
        "date",
        (
            re.compile(r"^(?:dime\s+|cual\s+es\s+)?(?:la\s+)?fecha(?:\s+(?:actual|de\s+hoy))?$"),
            re.compile(r"^(?:dime\s+)?que\s+(?:fecha|dia)\s+(?:es|estamos)(?:\s+hoy)?$"),
            re.compile(r"^a\s+cuanto\s+estamos(?:\s+hoy)?$"),
        ),
    ),
    (
        "cancel_shutdown",
        (
            re.compile(r"^(?:cancela|cancelar|deten|detener|anula|anular|aborta|abortar)\s+(?:el\s+)?(?:apagado|reinicio)$"),
            re.compile(r"^no\s+(?:apagues|reinicies)\s+(?:el\s+|la\s+)?(?:pc|computadora|compu|equipo|ordenador|maquina)$"),
        ),
    ),
    (
        "shutdown",
        (re.compile(r"^(?:apaga|apagar|apagues)\s+(?:el\s+|la\s+)?(?:pc|computadora|compu|equipo|ordenador|maquina|sistema)$"),),
    ),
    (
        "restart",
        (re.compile(r"^(?:reinicia|reiniciar|reinicies)\s+(?:el\s+|la\s+)?(?:pc|computadora|compu|equipo|ordenador|maquina|sistema)$"),),
    ),
    (
        "sleep",
        (
            re.compile(r"^(?:suspende|suspender|suspendas|duerme|dormir|hiberna|hibernar)\s+(?:el\s+|la\s+)?(?:pc|computadora|compu|equipo|ordenador|maquina)$"),
            re.compile(r"^(?:pon|poner)\s+a\s+dormir\s+(?:el\s+|la\s+)?(?:pc|computadora|compu|equipo|ordenador)$"),
        ),
    ),
)

_SCROLL_DOWN_RE = re.compile(
    r"^(?:baja|bajar|bajes|baja\s+la\s+pagina|desliza\s+(?:hacia\s+)?abajo|haz\s+scroll\s+(?:hacia\s+)?abajo|scroll\s+abajo|mas\s+abajo)(?:\s+(?P<mod>.*))?$"
)
_SCROLL_UP_RE = re.compile(
    r"^(?:sube|subir|subas|sube\s+la\s+pagina|desliza\s+(?:hacia\s+)?arriba|haz\s+scroll\s+(?:hacia\s+)?arriba|scroll\s+arriba|mas\s+arriba)(?:\s+(?P<mod>.*))?$"
)

_RECALL_MEMORY_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^que\s+(?:recuerdas|sabes\s+de\s+mi|has\s+aprendido|aprendiste|tienes\s+en\s+(?:tu\s+)?memoria)$"),
    re.compile(r"^(?:muestra|dime|lista|ver)\s+(?:tu\s+|la\s+)?memoria$"),
    re.compile(r"^(?:cuales\s+son\s+tus\s+|que\s+)recuerdos(?:\s+tienes)?$"),
)

_TOPIC_CUE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(?:estoy\s+(?:haciendo|trabajando\s+en|construyendo|programando|probando|aprendiendo|estudiando|leyendo|viendo|jugando(?:\s+a)?))\s+(?P<topic>[^,.!?;:]{3,60})"),
    re.compile(r"\b(?:mi\s+proyecto\s+(?:de|es\s+sobre|sobre)|trabajo\s+en)\s+(?P<topic>[^,.!?;:]{3,60})"),
    re.compile(r"\b(?:jugando(?:\s+a)?|estudiando)\s+(?P<topic>[^,.!?;:]{3,60})"),
    re.compile(r"\b(?:sobre|acerca\s+de)\s+(?P<topic>[^,.!?;:]{3,60})"),
)

_DOMAIN_RE = re.compile(
    r"^(?:https?://\S+|www\.\S+|[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:/\S*)?|localhost(?::\d+)?(?:/\S*)?)$",
    re.IGNORECASE,
)

_WINDOWS_PATH_RE = re.compile(
    r"^(?:[a-zA-Z]:(?:\\|/).*|[a-zA-Z]:|%[a-zA-Z0-9_]+%(?:\\.*)?)$"
)

_DRIVE_PHRASE_RE = re.compile(
    r"^(?:(?:el\s+|la\s+)?(?:disco|unidad)(?:\s+local)?\s+([a-zA-Z])(?::)?|([a-zA-Z]):)$",
    re.IGNORECASE,
)

_NON_NICKNAME_WORDS: set[str] = {
    "a", "al", "algo", "aqui", "ahora", "ayuda", "bien", "chiste", "clima",
    "comandos", "como", "cual", "cuales", "cuando", "cuanta", "cuantas",
    "cuanto", "cuantos", "de", "del", "dia", "donde", "el", "en", "es",
    "esa", "ese", "eso", "esta", "este", "esto", "favor", "fecha", "gracias",
    "historia", "hola", "hora", "hoy", "la", "las", "lista", "lo", "los",
    "mal", "mas", "me", "memoria", "mi", "mis", "nada", "no", "nombre",
    "nos", "nota", "notas", "ok", "para", "perdon", "por", "porque", "que",
    "quien", "resumen", "rutina", "rutinas", "se", "si", "skill", "skills",
    "su", "sus", "tal", "te", "tiempo", "todo", "todos", "tu", "tus", "un",
    "una", "unas", "unos", "vale", "verdad",
}

_REGISTER_SYNONYM_MAP: dict[str, str] = {
    "cercano": "cercano",
    "cercana": "cercano",
    "informal": "cercano",
    "amigable": "cercano",
    "relajado": "cercano",
    "relajada": "cercano",
    "casual": "cercano",
    "directo": "directo",
    "directa": "directo",
    "breve": "directo",
    "conciso": "directo",
    "concisa": "directo",
    "neutro": "neutro",
    "neutra": "neutro",
    "normal": "neutro",
    "formal": "formal",
    "serio": "formal",
    "seria": "formal",
    "profesional": "formal",
}

_TOPIC_STOPWORDS: set[str] = {
    "a", "al", "algo", "aqui", "ahora", "ayer", "buenas", "buenos", "chao",
    "como", "con", "cual", "cuando", "de", "del", "dias", "donde", "el",
    "ella", "ellos", "en", "es", "esa", "ese", "eso", "esta", "estamos",
    "este", "esto", "estos", "estoy", "gracias", "hola", "hoy", "la", "las",
    "lo", "los", "mas", "me", "mi", "mis", "mucho", "muy", "nada", "noches",
    "nos", "otra", "otro", "para", "pero", "por", "porfa", "porque", "que",
    "quien", "se", "si", "sin", "sobre", "su", "sus", "tal", "tardes", "te",
    "todo", "todos", "tu", "tus", "un", "una", "unas", "unos", "y", "ya",
}


def _strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def _normalize(text: str) -> str:
    cleaned = _strip_accents(text.lower())
    cleaned = re.sub(r"[¡!¿?.,;:()\"'`]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _normalize_with_index_map(text: str) -> tuple[str, list[int]]:
    """Normaliza a minúsculas sin tildes devolviendo el índice original de cada carácter."""
    out_chars: list[str] = []
    idx_map: list[int] = []
    for orig_idx, ch in enumerate(text):
        decomposed = unicodedata.normalize("NFD", ch.lower())
        for sub in decomposed:
            if unicodedata.category(sub) != "Mn":
                out_chars.append(sub)
                idx_map.append(orig_idx)
    return "".join(out_chars), idx_map


def normalize_stt_text(text: str) -> str:
    """Corrige errores fonéticos típicos del dictado de voz en español sin dañar el mensaje."""
    if not text or not text.strip():
        return text

    result = text

    # No deformar el cuerpo literal de un mensaje dictado ("dile ...", "comenta ...", "escribe ...")
    # Solo normalizamos la parte de comando y apps conocidas.
    for pattern, replacement in _STT_DIRECT_REPLACEMENTS:
        result = pattern.sub(replacement, result)

    return result


def _clean_article_prefix(target: str) -> str:
    cleaned = target.strip(" .,;:!?¡¿\"'")
    cleaned = re.sub(
        r"^(?:la\s+aplicaci[oó]n\s+(?:de\s+)?|la\s+app\s+(?:de\s+)?|"
        r"el\s+programa\s+(?:de\s+)?|el\s+sitio\s+(?:web\s+)?(?:de\s+)?|"
        r"la\s+p[aá]gina\s+(?:web\s+)?(?:de\s+)?|la\s+web\s+(?:de\s+)?)",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"^(?:el|la|los|las|un|una)\s+", "", cleaned, flags=re.IGNORECASE)
    return cleaned.strip(" .,;:!?¡¿\"'")


def _clean_folder_prefix(target: str) -> str:
    cleaned = target.strip(" .,;:!?¡¿\"'")
    cleaned = re.sub(
        r"^(?:la\s+carpeta\s+(?:de\s+)?|carpeta\s+(?:de\s+)?|"
        r"el\s+directorio\s+(?:de\s+)?|directorio\s+(?:de\s+)?|"
        r"el\s+archivo\s+(?:de\s+)?|archivo\s+(?:de\s+)?)",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"^(?:el|la|los|las)\s+", "", cleaned, flags=re.IGNORECASE)
    return cleaned.strip(" .,;:!?¡¿\"'")


def _resolve_browser_name(phrase: str) -> str:
    norm = _normalize(phrase)
    if norm in BROWSER_ALIASES:
        return BROWSER_ALIASES[norm]
    if norm in GENERIC_BROWSER_PHRASES:
        return ""
    return ""


def _is_browser_phrase(phrase: str) -> bool:
    norm = _normalize(phrase)
    return norm in BROWSER_ALIASES or norm in GENERIC_BROWSER_PHRASES


def _clean_message_body(text: str) -> str:
    """Limpia espacios y comillas envolventes de un mensaje preservando ? y !."""
    cleaned = text.strip()
    if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in ("'", '"'):
        cleaned = cleaned[1:-1].strip()
    return cleaned.strip(" ,;:")


def _is_chat_message_utterance(text: str) -> bool:
    norm = _normalize(text)
    if re.match(
        r"^(?:dile|escribele|enviale|mandale|respondele|contestale|escribe|escribir|"
        r"envia|enviar|manda|mandar|comenta|comentar|pon\s+un\s+comentario)\b",
        norm,
    ):
        return True
    return bool(
        re.search(
            r"\by\s+(?:dile|escribele|escribe|enviale|envia|mandale|manda|ponle)\b",
            norm,
        )
    )


def _strip_polite_wrappers(text: str) -> str:
    cleaned = text.strip()
    cleaned = re.sub(r"^[¡¿\s,.;:!?-]+", "", cleaned)
    preserve_end_punct = _is_chat_message_utterance(cleaned) or bool(re.search(r"[¿¡]", cleaned))
    if preserve_end_punct:
        cleaned = re.sub(r"[\s,;:-]+$", "", cleaned)
    else:
        cleaned = re.sub(r"[\s,.;:!?]+$", "", cleaned)

    cleaned = re.sub(r"^(?:por\s+favor|porfa|porfis)\s*,?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*,?\s*(?:por\s+favor|porfa|porfis)$", "", cleaned, flags=re.IGNORECASE)

    for pattern in _POLITE_PATTERNS:
        updated = pattern.sub("", cleaned)
        if updated != cleaned and updated.strip():
            cleaned = updated.strip()

    preserve_end_punct = _is_chat_message_utterance(cleaned) or bool(re.search(r"[¿¡]", cleaned))
    if preserve_end_punct:
        return cleaned.lstrip(" ,.;:!?¡¿").rstrip(" ,;:")
    return cleaned.strip(" ,.;:!?¡¿")


def _parse_ordinal(token: str) -> int:
    norm = _normalize(token)
    if norm in _ORDINALS_ES:
        return _ORDINALS_ES[norm]
    m = re.match(r"^(\d+)(?:er|ro|do|to|o|a)?$", norm)
    if m:
        val = int(m.group(1))
        return val if val > 0 else 0
    return 0


def build_startup_greeting(
    assistant_name: str, user_name: str = "", now: datetime | None = None
) -> str:
    """Construye un saludo cálido y natural en español según la hora del día."""
    clean_assistant = (assistant_name or "Jarvis").strip() or "Jarvis"
    clean_user = (user_name or "").strip()
    current = now if now is not None else datetime.now()
    hour = current.hour

    if 5 <= hour <= 11:
        saludo = "¡Buenos días"
    elif 12 <= hour <= 19:
        saludo = "¡Buenas tardes"
    else:
        saludo = "¡Buenas noches"

    if clean_user:
        return f"{saludo}, {clean_user}! Soy {clean_assistant}, ya estoy listo para ayudarte. ¿Qué hacemos hoy?"
    return f"{saludo}! Soy {clean_assistant}, ya estoy listo para ayudarte. ¿En qué te ayudo hoy?"


class CommandBrain:
    """Cerebro de interpretación, memoria conversacional y despacho de comandos en español."""

    def __init__(
        self,
        config: AssistantConfig,
        app_launcher: Any = None,
        browser_controller: Any = None,
        system_controller: Any = None,
        file_manager: Any = None,
        ui_automation: Any = None,
        deepseek_client: Any = None,
        config_path: Path | str | None = None,
        memory_store: JarvisMemoryStore | None = None,
        automation_hub: AutomationHub | None = None,
    ) -> None:
        self.config = config
        self.app_launcher = app_launcher
        self.browser_controller = browser_controller
        self.system_controller = system_controller
        self.file_manager = file_manager
        self.ui_automation = ui_automation
        self.deepseek_client = deepseek_client
        self.config_path = config_path

        if memory_store is not None:
            self.memory_store = memory_store
        elif config_path is not None:
            self.memory_store = JarvisMemoryStore(Path(config_path).resolve().parent)
        else:
            self.memory_store = JarvisMemoryStore(DEFAULT_CONFIG_PATH.parent)

        self.automation_hub = (
            automation_hub
            if automation_hub is not None
            else AutomationHub(self.memory_store.base_dir)
        )
        self._skill_depth: int = 0
        self._active_skill_slugs: list[str] = []

        # Memoria conversacional multi-turno (precargada desde SQLite si existe historial)
        self.history: list[dict[str, str]] = self.memory_store.get_recent_turns(limit=8)
        self.last_intent: Intent | None = None
        self.last_target: str = ""
        self.last_browser: str = ""
        self.last_chat_app: str = ""
        self.last_chat_name: str = ""
        self.last_folder: str = ""
        self.last_failed_text: str = ""
        self.last_suggestions: list[str] = []
        self._refreshing_topics: set[str] = set()
        self._refresh_lock = threading.Lock()

        # Extensiones modulares (portapapeles, temporizadores, dictado, visión, HUD, updater)
        self.hud_callback: Callable[[str], Any] | None = None
        self.on_timer_notify: Callable[[str, str], None] | None = None
        self.clipboard_assistant = ClipboardAssistant()
        self.timer_manager = TimerManager(on_notify=self._handle_timer_notify)
        self.dictation_session = DictationSession()
        self.extended_router = ExtendedCommandRouter(
            screen_vision_fn=analyze_screen,
            clipboard_assistant=self.clipboard_assistant,
            timer_manager=self.timer_manager,
            dictation_session=self.dictation_session,
            updater_fn=check_for_updates,
            hud_callback=self._hud_callback_proxy,
            ai_text_callback=self._ai_text_callback,
            config=self.config,
        )

    def _handle_timer_notify(self, title: str, spoken_message: str) -> None:
        callback = self.on_timer_notify
        if callable(callback):
            try:
                callback(title, spoken_message)
            except Exception:
                pass

    def _hud_callback_proxy(self, action: str) -> Any:
        callback = self.hud_callback
        if not callable(callback):
            return (False, "El control del Mini-HUD y bandeja no está conectado.")
        normalized = {
            "show_hud": "show",
            "hide_hud": "hide",
            "toggle_hud": "toggle",
            "minimize_to_tray": "minimize_to_tray",
        }.get(action, action)
        return callback(normalized)

    def _ai_text_callback(self, prompt: str) -> str:
        ai_client = self._get_ai_client()
        if ai_client is None:
            return ""
        ask_simple = getattr(ai_client, "ask_text_simple", None)
        if callable(ask_simple):
            res = ask_simple(prompt)
            if isinstance(res, tuple) and len(res) >= 2:
                return str(res[1]) if res[0] else ""
            return str(res or "")
        if hasattr(ai_client, "interpret_or_reply"):
            data = ai_client.interpret_or_reply(prompt, history=[], context_summary={})
            if isinstance(data, dict):
                return str(data.get("reply") or "").strip()
        return ""

    def shutdown(self) -> None:
        """Detiene recursos en segundo plano (temporizadores, alarmas y Pomodoro)."""
        if self.timer_manager is not None and hasattr(self.timer_manager, "shutdown"):
            try:
                self.timer_manager.shutdown()
            except Exception:
                pass

    def _get_ai_client(self) -> Any:
        if self.deepseek_client is not None:
            return self.deepseek_client
        client = CloudAIClient(self.config)
        return client if client.is_enabled() else None

    def _get_ai_provider_name(self, ai_client: Any = None) -> str:
        if ai_client is not None and hasattr(ai_client, "get_active_provider"):
            try:
                name = ai_client.get_active_provider()
                if isinstance(name, str) and name.strip():
                    return name.strip()
            except Exception:
                pass
        return (getattr(self.config, "ai_provider", "groq") or "groq").strip().lower()

    def get_context_summary(self, query: str = "") -> dict[str, Any]:
        """Resume el contexto reciente para seguimiento e IA en la nube."""
        return {
            "assistant_name": self.config.assistant_name,
            "preferred_browser": self.config.preferred_browser,
            "ai_provider": self.config.ai_provider,
            "last_intent": self.last_intent.kind if self.last_intent else "",
            "last_target": self.last_target,
            "last_browser": self.last_browser,
            "last_chat_app": self.last_chat_app,
            "last_chat_name": self.last_chat_name,
            "last_folder": self.last_folder,
            "last_failed_text": self.last_failed_text,
            "last_suggestions": list(self.last_suggestions[:5]),
            "permissions": dict(self.config.permissions),
            "custom_app_aliases": dict(self.config.custom_app_aliases),
            "custom_folder_aliases": dict(self.config.custom_folder_aliases),
            "custom_sites": dict(self.config.custom_sites),
            "memory": self.memory_store.get_prompt_context(),
            "user_profile": self.automation_hub.profile.get_prompt_context(),
            "web_references": self._relevant_web_references(query),
        }

    def _relevant_web_references(self, query: str) -> list[dict[str, Any]]:
        entries = self.memory_store.get_web_knowledge(query) if query else []
        for entry in entries:
            topic = str(entry.get("topic", ""))
            updated = str(entry.get("updated_at", ""))
            if not topic or not self.config.permissions.get("web_search", True) or not is_stale(updated):
                continue
            with self._refresh_lock:
                if topic in self._refreshing_topics:
                    continue
                self._refreshing_topics.add(topic)

            def refresh(topic: str = topic, updated: str = updated) -> None:
                try:
                    sources = search_references(topic)
                    self.memory_store.refresh_web_knowledge(topic, updated, sources)
                except (OSError, ValueError, TypeError):
                    pass
                finally:
                    with self._refresh_lock:
                        self._refreshing_topics.discard(topic)

            threading.Thread(target=refresh, daemon=True).start()
        return entries

    def _parse_web_learning(self, text: str, raw_text: str) -> Intent | None:
        stripped = text.strip()
        for pattern, kind in _WEB_LEARNING_PATTERNS:
            match = pattern.match(stripped)
            if match:
                return Intent(kind=kind, query=match.group(1).strip(" .?!¿¡")[:200], raw_text=raw_text)
        if _normalize(text) in ("que aprendiste de internet", "lista lo aprendido de internet"):
            return Intent(kind="web_list", raw_text=raw_text)
        return None

    def _handle_web_learning(self, intent: Intent) -> ActionResult:
        if intent.kind in ("web_explain", "web_sources"):
            self._relevant_web_references(intent.query)
            entries = self.memory_store.get_web_knowledge(intent.query)
            if not entries:
                return ActionResult(False, "Todavía no tengo ese tema. Pídeme que investigue y aprenda sobre él.", intent.kind)
            sources = entries[-1].get("sources", [])
            if not sources:
                return ActionResult(False, "Ese tema no tiene referencias guardadas.", intent.kind)
            if intent.kind == "web_sources":
                links = "\n".join(f"{s['title']}: {s['url']}" for s in sources)
                return ActionResult(True, links, intent.kind, {"sources": sources})
            source = sources[0]
            return ActionResult(True, f"Según Wikipedia, {source['text'][:650]}", intent.kind, {"sources": sources})
        if intent.kind == "web_list":
            topics = [str(e.get("topic", "")) for e in self.memory_store.get_web_knowledge()]
            return ActionResult(True, "He aprendido sobre " + ", ".join(topics) if topics else "Todavía no guardé referencias de internet.", intent.kind)
        if intent.kind == "web_forget":
            removed = self.memory_store.forget_web_knowledge(intent.query)
            return ActionResult(removed, "Olvidé ese tema." if removed else "No encontré ese tema guardado.", intent.kind)
        denied = self._check_permission("web_search", intent.kind)
        if denied:
            return denied
        try:
            sources = search_references(intent.query)
            if not sources:
                return ActionResult(False, "No encontré referencias para ese tema.", intent.kind)
            self.memory_store.save_web_knowledge(intent.query, sources)
            titles = ", ".join(s["title"] for s in sources)
            return ActionResult(True, f"Guardé referencias sobre {intent.query} de Wikipedia. Encontré {titles}. Puedes pedirme que te explique el tema.", intent.kind, {"sources": sources})
        except (OSError, ValueError, TypeError):
            return ActionResult(False, "No pude consultar Wikipedia ahora. Intenta de nuevo más tarde.", intent.kind)

    def _record_turn(self, user_text: str, assistant_reply: str) -> None:
        if user_text and user_text.strip():
            self.history.append({"role": "user", "content": user_text.strip()})
        if assistant_reply and assistant_reply.strip():
            self.history.append({"role": "assistant", "content": assistant_reply.strip()})
        if len(self.history) > 16:
            self.history = self.history[-16:]

    def _expand_wake_candidates(self) -> list[str]:
        expanded: set[str] = set()
        raw_words = list(self.config.wake_words or [])
        assistant_norm = _normalize(self.config.assistant_name or "")
        if assistant_norm:
            raw_words.extend([assistant_norm, f"oye {assistant_norm}", f"hola {assistant_norm}"])

        for raw in raw_words:
            if not isinstance(raw, str):
                continue
            norm = _normalize(raw)
            if not norm:
                continue
            expanded.add(norm)
            tokens = norm.split()
            for canonical, variants in WAKE_PHONETIC_VARIANTS.items():
                if canonical in tokens:
                    for variant in variants:
                        replaced = " ".join(
                            variant if tok == canonical else tok for tok in tokens
                        )
                        expanded.add(replaced)

        return sorted(expanded, key=len, reverse=True)

    def strip_wake_word(self, text: str) -> tuple[bool, str]:
        """Detecta y elimina una wake word al inicio ignorando tildes, mayúsculas y variantes fonéticas."""
        if not text or not text.strip():
            return False, ""

        norm_text, idx_map = _normalize_with_index_map(text)
        start_pos = 0
        while start_pos < len(norm_text) and norm_text[start_pos] in " \t\n\r¡!¿?,.;:-":
            start_pos += 1

        candidates = self._expand_wake_candidates()
        remaining_norm = norm_text[start_pos:]
        for wake in candidates:
            pattern = r"^" + r"[\s,.;:!¡¿?-]+".join(re.escape(part) for part in wake.split())
            match = re.match(pattern, remaining_norm)
            if not match:
                continue

            end_in_norm = start_pos + match.end()
            if end_in_norm < len(norm_text) and norm_text[end_in_norm].isalnum():
                continue

            if end_in_norm >= len(idx_map):
                return True, ""

            orig_cut = idx_map[end_in_norm]
            if end_in_norm > 0 and orig_cut == idx_map[end_in_norm - 1]:
                orig_cut += 1

            remainder = text[orig_cut:].lstrip(" \t\n\r,.;:!?¡¿-")
            return True, remainder.strip()

        return False, text.strip()

    def _extract_browser_clause(self, text: str) -> tuple[str, str]:
        """Extrae menciones de navegador ('en Opera GX', 'con Chrome', etc.)."""
        norm_text, idx_map = _normalize_with_index_map(text)

        m = _BROWSER_END_RE.search(norm_text)
        if m:
            br = _resolve_browser_name(m.group("br"))
            cut_orig = idx_map[m.start()] if m.start() < len(idx_map) else len(text)
            remaining = text[:cut_orig].strip(" ,.;:!?")
            return remaining, br

        m = _BROWSER_START_RE.match(norm_text)
        if m:
            br = _resolve_browser_name(m.group("br"))
            end_idx = m.end()
            cut_orig = idx_map[end_idx] if end_idx < len(idx_map) else len(text)
            remaining = text[cut_orig:].strip(" ,.;:!?")
            return remaining, br

        return text.strip(), ""

    def _extract_chat_app_clause(self, text: str, preserve_punct: bool = False) -> tuple[str, str]:
        norm_text, idx_map = _normalize_with_index_map(text)
        strip_chars = " ,;:" if preserve_punct else " ,.;:!?"

        m_end = _CHAT_APP_END_RE.search(norm_text)
        if m_end:
            app = CHAT_APPS[m_end.group("app")]
            cut = idx_map[m_end.start()] if m_end.start() < len(idx_map) else len(text)
            return text[:cut].strip(strip_chars), app

        m_start = _CHAT_APP_START_RE.match(norm_text)
        if m_start:
            app = CHAT_APPS[m_start.group("app")]
            cut = idx_map[m_start.end()] if m_start.end() < len(idx_map) else len(text)
            return text[cut:].strip(strip_chars), app

        return text.strip(), ""

    def _parse_set_permission(self, norm: str, raw_text: str) -> Intent | None:
        enable_re = r"(?:activa|activar|actives|habilita|habilitar|habilites|permite|permitir|enciende|encender|da|dar|otorga|otorgar)"
        disable_re = r"(?:desactiva|desactivar|desactives|deshabilita|deshabilitar|bloquea|bloquear|prohibe|prohibir|apaga|apagar|quita|quitar|revoca|revocar)"

        m = re.match(
            rf"^(?P<verb>{enable_re}|{disable_re})\s+(?:el\s+|los\s+|la\s+|las\s+)?(?:permisos?|acceso|funcion|opcion)?\s*(?:de\s+|para\s+|del\s+|al\s+|a\s+)?(?P<scope>.+)$",
            norm,
        )
        if not m:
            return None

        verb = m.group("verb")
        scope = m.group("scope").strip()
        is_enable = bool(re.match(rf"^(?:{enable_re})$", verb))
        explicit_perm_word = bool(re.search(r"\b(?:permiso|permisos|acceso)\b", norm))

        if not explicit_perm_word:
            if any(
                word in scope for word in ("sonido", "silencio", "volumen", "musica", "pausa")
            ):
                return None
            if verb in ("apaga", "apagar", "enciende", "encender", "quita", "quitar", "da", "dar"):
                return None

        target = ""
        if any(k in scope for k in ("todos", "todo")):
            target = "all"
        elif "cerrar" in scope and any(k in scope for k in ("app", "aplicacion", "programa")):
            target = "close_apps"
        elif "abrir" in scope and any(k in scope for k in ("app", "aplicacion", "programa")):
            target = "open_apps"
        elif any(k in scope for k in ("aplicaciones", "aplicacion", "apps", "programas")):
            target = "apps"
        elif any(k in scope for k in ("carpeta", "carpetas", "archivo", "archivos", "mover")):
            target = "files_and_folders"
        elif any(k in scope for k in ("chat", "chats", "mensaje", "mensajes", "mensajeria", "panel lateral")):
            target = "chat_and_messaging"
        elif any(k in scope for k in ("camara", "foto", "fotos", "video", "grabacion")):
            target = "camera_control"
        elif any(k in scope for k in ("busqueda", "busquedas", "buscar")):
            target = "web_search"
        elif any(k in scope for k in ("navegador", "navegacion", "web", "sitios", "urls", "internet")):
            target = "browser_navigation"
        elif any(k in scope for k in ("sistema", "controles", "control")):
            target = "system_controls"
        else:
            return None

        return Intent(
            kind="set_permission",
            target=target,
            query="enable" if is_enable else "disable",
            raw_text=raw_text,
            confidence=0.95,
        )

    def _parse_help(self, norm: str, raw_text: str) -> Intent | None:
        for pattern in _HELP_PATTERNS:
            if pattern.match(norm):
                return Intent(kind="help", raw_text=raw_text, confidence=1.0)
        return None

    def _parse_list_apps(self, norm: str, raw_text: str) -> Intent | None:
        for pattern in _LIST_APPS_PATTERNS:
            if pattern.match(norm):
                return Intent(kind="list_apps", raw_text=raw_text, confidence=0.95)
        return None

    def _parse_camera_action(self, norm: str, raw_text: str) -> Intent | None:
        for pat in _CAMERA_STOP_PATTERNS:
            if pat.match(norm):
                return Intent(kind="camera_action", target="video_stop", raw_text=raw_text, confidence=0.98)

        for pat in _CAMERA_RECORD_PATTERNS:
            if pat.match(norm):
                return Intent(kind="camera_action", target="video_start", raw_text=raw_text, confidence=0.98)

        for pat in _CAMERA_PHOTO_PATTERNS:
            if pat.match(norm):
                return Intent(kind="camera_action", target="photo", raw_text=raw_text, confidence=0.98)

        for pat in _CAMERA_OPEN_PATTERNS:
            if pat.match(norm):
                return Intent(kind="camera_action", target="open", raw_text=raw_text, confidence=0.98)

        return None

    def _parse_open_sidebar_app(self, cleaned_text: str, raw_text: str) -> Intent | None:
        norm = _normalize(cleaned_text)

        # 1) "abre WhatsApp en/desde el panel lateral (de Opera/Opera GX)"
        m1 = _SIDEBAR_OPEN_RE.match(norm)
        if m1:
            app = SIDEBAR_APPS[m1.group("app")]
            return Intent(
                kind="open_sidebar_app",
                target=app,
                app_context=app,
                browser="opera_gx",
                raw_text=raw_text,
                confidence=0.98,
            )

        # 2) "pasa a Discord en Opera" / "cambia a WhatsApp en Opera GX"
        m2 = _SIDEBAR_SWITCH_RE.match(norm)
        if m2:
            app = SIDEBAR_APPS[m2.group("app")]
            return Intent(
                kind="open_sidebar_app",
                target=app,
                app_context=app,
                browser="opera_gx",
                raw_text=raw_text,
                confidence=0.96,
            )

        # 3) "abre el panel lateral de WhatsApp en Opera"
        m3 = _SIDEBAR_PANEL_RE.match(norm)
        if m3:
            app = SIDEBAR_APPS[m3.group("app")]
            return Intent(
                kind="open_sidebar_app",
                target=app,
                app_context=app,
                browser="opera_gx",
                raw_text=raw_text,
                confidence=0.96,
            )

        return None

    def _parse_chat_commands(self, cleaned_text: str, raw_text: str) -> list[Intent] | None:
        norm_text, idx_map = _normalize_with_index_map(cleaned_text)

        # A) Orden compuesta: "entra/anda/ve/abre al chat <nombre> [en <app>] y dile/escribe/envíale <mensaje>"
        m_comp = re.match(
            r"^(?:anda|ve|ir|entra|entrar|abre|abrir|busca|buscar)\s+(?:a\s+|al\s+|el\s+|la\s+)?(?:chat|conversacion)\s+(?:de\s+|con\s+)?",
            norm_text,
        )
        if m_comp:
            rest_start = idx_map[m_comp.end()] if m_comp.end() < len(idx_map) else len(cleaned_text)
            rest = cleaned_text[rest_start:].strip(" ,;:")
            norm_rest, rest_map = _normalize_with_index_map(rest)

            split_m = re.search(
                r"\s+y\s+(?:dile|escribele|escribe|enviale|envia|mandale|manda|ponle)\s+",
                norm_rest,
            )
            if split_m:
                chat_part_end = rest_map[split_m.start()]
                msg_part_start = rest_map[split_m.end()] if split_m.end() < len(rest_map) else len(rest)
                chat_part = rest[:chat_part_end].strip(" ,.;:!?")
                msg_part = _clean_message_body(rest[msg_part_start:])

                chat_name, app_ctx = self._extract_chat_app_clause(chat_part)
                chat_name = chat_name.strip(" ,.;:!?\"'")
                if chat_name and msg_part:
                    return [
                        Intent(
                            kind="open_chat",
                            target=chat_name,
                            app_context=app_ctx,
                            raw_text=raw_text,
                            confidence=0.96,
                        ),
                        Intent(
                            kind="send_chat_message",
                            target="",
                            query=msg_part,
                            app_context=app_ctx,
                            raw_text=raw_text,
                            confidence=0.96,
                            extra={"send": True},
                        ),
                    ]

            # Solo abrir chat: "anda al chat Valle Lucky", "busca el chat Valle Lucky en WhatsApp"
            chat_name, app_ctx = self._extract_chat_app_clause(rest.strip(" ,.;:!?"))
            chat_name = re.sub(r"^(?:de|con)\s+", "", chat_name, flags=re.IGNORECASE).strip(" ,.;:!?\"'")
            if chat_name:
                return [
                    Intent(
                        kind="open_chat",
                        target=chat_name,
                        app_context=app_ctx,
                        raw_text=raw_text,
                        confidence=0.96,
                    )
                ]

        # A2) Frases naturales con mención explícita a app de chat: "busca a <nombre> en wasap", "entra a <nombre> en whatsapp"
        m_direct_app = re.match(
            r"^(?:busca|buscar|entra|entrar|abre|abrir|habla|hablar|chatea|chatear)\s+(?:a\s+|con\s+)?(?P<body>.+?)\s+(?:en|por)\s+(?P<app>whatsapp|guasap|wasap|wasa|what\s+app|whats\s+app|discord|discor|discort|instagram|istagram|intagram|insta|telegram|messenger)$",
            norm_text,
        )
        if m_direct_app:
            body_start = idx_map[m_direct_app.start("body")]
            body_end = idx_map[m_direct_app.end("body")]
            chat_name = cleaned_text[body_start:body_end].strip(" ,.;:!?\"'")
            chat_name = re.sub(
                r"^(?:a|con)\s+", "", chat_name, flags=re.IGNORECASE
            ).strip(" ,.;:!?\"'")
            app_raw = m_direct_app.group("app")
            app_ctx = CHAT_APPS.get(app_raw, app_raw)
            if chat_name and "panel lateral" not in _normalize(chat_name):
                return [
                    Intent(
                        kind="open_chat",
                        target=chat_name,
                        app_context=app_ctx,
                        raw_text=raw_text,
                        confidence=0.95,
                    )
                ]

        # B) "comenta <mensaje> en Instagram / en el chat / en el video"
        m_comment = re.match(r"^(?:comenta|comentar|pon\s+un\s+comentario(?:\s+que\s+diga)?)\s+", norm_text)
        if m_comment:
            start = idx_map[m_comment.end()] if m_comment.end() < len(idx_map) else len(cleaned_text)
            body = cleaned_text[start:].strip(" ,;:")
            body, app_ctx = self._extract_chat_app_clause(body, preserve_punct=True)
            body = re.sub(r"\s+en\s+(?:el\s+chat|el\s+video|la\s+publicacion|el\s+post)$", "", body, flags=re.IGNORECASE)
            body = _clean_message_body(body)
            if body:
                return [
                    Intent(
                        kind="send_chat_message",
                        query=body,
                        app_context=app_ctx,
                        raw_text=raw_text,
                        confidence=0.95,
                        extra={"send": True},
                    )
                ]

        # C) "dile a <contacto> <mensaje>" / "dile <mensaje>" / "escribe <mensaje> en el chat" / "envía <mensaje>"
        m_tell = re.match(
            r"^(?P<verb>dile|escribele|enviale|mandale|respondele|contestale|escribe|escribir|envia|enviar|manda|mandar)\s+",
            norm_text,
        )
        if m_tell:
            verb = m_tell.group("verb")
            start = idx_map[m_tell.end()] if m_tell.end() < len(idx_map) else len(cleaned_text)
            body = cleaned_text[start:].strip(" ,;:")

            send_flag = True
            if re.search(r"\bsin\s+enviar\b", _normalize(body)):
                send_flag = False
                body = re.sub(r"\s*sin\s+enviar\b", "", body, flags=re.IGNORECASE).strip()

            body, app_ctx = self._extract_chat_app_clause(body, preserve_punct=True)

            # Si es "escribe <texto>", confirmar que es para chat/mensaje o hay contexto de chat
            is_chat_specific = bool(
                verb in ("dile", "escribele", "enviale", "mandale", "respondele", "contestale")
                or app_ctx
                or re.search(r"\ben\s+el\s+chat\b", _normalize(body))
                or self.last_chat_app
                or self.last_chat_name
            )
            if is_chat_specific:
                body = re.sub(r"\s+en\s+el\s+chat$", "", body, flags=re.IGNORECASE).strip()
                # Caso "dile a Valle Lucky que ya voy"
                chat_target = ""
                m_to = re.match(r"^a\s+([^,:]+?)(?:\s*[:,]\s*|\s+que\s+)(.+)$", body, flags=re.IGNORECASE)
                if m_to and verb in ("dile", "escribele", "enviale", "mandale"):
                    chat_target = m_to.group(1).strip(" ,.;:!?\"'")
                    body = _clean_message_body(m_to.group(2))
                body = _clean_message_body(body)
                if body:
                    return [
                        Intent(
                            kind="send_chat_message",
                            target=chat_target,
                            query=body,
                            app_context=app_ctx,
                            raw_text=raw_text,
                            confidence=0.95,
                            extra={"send": send_flag},
                        )
                    ]

        return None

    def _extract_site_clause(self, text: str) -> tuple[str, str]:
        """Extrae menciones de sitio web al inicio o final ('en YouTube ...', '... de YouTube')."""
        site_keys = sorted(
            KNOWN_WEB_SITES | {_normalize(k) for k in self.config.custom_sites.keys() if _normalize(k)},
            key=len,
            reverse=True,
        )
        if not site_keys:
            return text.strip(), ""
        site_alt = "|".join(re.escape(k).replace(r"\ ", r"\s+") for k in site_keys)
        norm_text, idx_map = _normalize_with_index_map(text)

        m_start = re.match(
            rf"^(?:en|de|desde|sobre)\s+(?:el\s+|la\s+)?(?P<site>{site_alt})(?:[\s,.;:!?]+|$)",
            norm_text,
        )
        if m_start:
            site = _normalize(m_start.group("site"))
            cut = idx_map[m_start.end()] if m_start.end() < len(idx_map) else len(text)
            return text[cut:].strip(" ,.;:!?"), site

        m_end = re.search(
            rf"(?:^|\s)(?:en|de|desde)\s+(?:el\s+|la\s+)?(?P<site>{site_alt})\s*$",
            norm_text,
        )
        if m_end:
            site = _normalize(m_end.group("site"))
            cut = idx_map[m_end.start()] if m_end.start() < len(idx_map) else len(text)
            return text[:cut].strip(" ,.;:!?"), site

        return text.strip(), ""

    def _parse_click_link(self, cleaned_text: str, raw_text: str) -> Intent | None:
        remainder, browser = self._extract_browser_clause(cleaned_text)
        remainder, site = self._extract_site_clause(remainder)
        if not browser:
            remainder, browser = self._extract_browser_clause(remainder)
        norm = _normalize(remainder)

        ord_alt = "|".join(sorted(_ORDINALS_ES.keys(), key=len, reverse=True)) + r"|\d+(?:er|ro|do|to|o|a)?"
        link_noun = r"(?:link|enlace|resultado|opcion|pagina|video|url)"
        extra: dict[str, Any] = {"site": site} if site else {}

        # 1) "pínchale al primer link", "pincha el segundo enlace", "abre el tercer resultado", "abre el primer video"
        m1 = re.match(
            rf"^(?:pinchale|pincha|pinchar|click|clic|haz\s+clic|dale\s+clic|dale|abre|abrir|abreme|"
            rf"entra|anda|ve|ir|selecciona|elige)\s+(?:a\s+|al\s+|en\s+|en\s+el\s+|el\s+|la\s+)?(?P<ord>{ord_alt})"
            rf"(?:\s+(?:{link_noun}))?$",
            norm,
        )
        if m1:
            idx = _parse_ordinal(m1.group("ord"))
            # Si solo dijo "abre el primero" sin sustantivo link y tenemos sugerencias de apps,
            # dejamos que lo maneje el seguimiento de sugerencias.
            has_link_word = bool(re.search(rf"\b{link_noun}\b", norm))
            if idx > 0 and (has_link_word or not self.last_suggestions or "pinch" in norm or "clic" in norm):
                return Intent(
                    kind="click_link",
                    index=idx,
                    target=str(idx),
                    browser=browser,
                    raw_text=raw_text,
                    confidence=0.96,
                    extra=extra,
                )

        # 2) "abre el link 2", "pincha el enlace número 3", "abre el video 1"
        m2 = re.match(
            rf"^(?:pinchale|pincha|clic|haz\s+clic|abre|abrir|entra|anda|ve)\s+(?:a\s+|al\s+|en\s+|el\s+|la\s+)?{link_noun}\s+(?:numero\s+)?(?P<ord>{ord_alt})$",
            norm,
        )
        if m2:
            idx = _parse_ordinal(m2.group("ord"))
            if idx > 0:
                return Intent(
                    kind="click_link",
                    index=idx,
                    target=str(idx),
                    browser=browser,
                    raw_text=raw_text,
                    confidence=0.96,
                    extra=extra,
                )

        # 3) Frase corta directa: "el primer link", "el segundo enlace", "tercer resultado", "primer video"
        m3 = re.match(rf"^(?:el\s+|la\s+)?(?P<ord>{ord_alt})\s+{link_noun}$", norm)
        if m3:
            idx = _parse_ordinal(m3.group("ord"))
            if idx > 0:
                return Intent(
                    kind="click_link",
                    index=idx,
                    target=str(idx),
                    browser=browser,
                    raw_text=raw_text,
                    confidence=0.94,
                    extra=extra,
                )

        return None

    def _parse_move_item(self, cleaned_text: str, raw_text: str) -> Intent | None:
        norm_text, idx_map = _normalize_with_index_map(cleaned_text)

        m_verb = re.match(
            r"^(?P<verb>mueve|mover|muevas|mueveme|traslada|trasladar|lleva|llevar|pasa|pasar)\s+",
            norm_text,
        )
        if not m_verb:
            return None

        verb = m_verb.group("verb")
        rest_start = idx_map[m_verb.end()] if m_verb.end() < len(idx_map) else len(cleaned_text)
        rest = cleaned_text[rest_start:].strip(" ,.;:!?")
        norm_rest, rest_map = _normalize_with_index_map(rest)

        # Si el verbo es "pasa", exigir contexto de archivo/carpeta/disco para no chocar con música o sidebar
        if verb in ("pasa", "pasar") and not re.search(
            r"\b(?:carpeta|archivo|directorio|disco|unidad|escritorio|descargas|documentos|appdata)\b",
            norm_rest,
        ):
            return None

        # Buscar separador de destino (" al ", " a ", " hacia ", " para ") tomando la ÚLTIMA coincidencia válida
        sep_matches = list(re.finditer(r"\s+(?:al|a\s+la|a\s+el|a|hacia|para)\s+", norm_rest))
        if not sep_matches:
            return None

        sep = sep_matches[-1]
        src_orig_end = rest_map[sep.start()]
        dst_orig_start = rest_map[sep.end()] if sep.end() < len(rest_map) else len(rest)

        raw_source = rest[:src_orig_end].strip(" ,.;:!?")
        raw_dest = rest[dst_orig_start:].strip(" ,.;:!?")
        if not raw_source or not raw_dest:
            return None

        # Detectar "la carpeta fotos de Descargas" -> source="Descargas\\fotos"
        source_clean = _clean_folder_prefix(raw_source)
        extra: dict[str, Any] = {}
        m_from = re.match(
            r"^(?P<item>.+?)\s+(?:de|desde)\s+(?:la\s+carpeta\s+|el\s+|la\s+|mi\s+|mis\s+)?(?P<parent>.+)$",
            source_clean,
            flags=re.IGNORECASE,
        )
        if m_from:
            item_name = m_from.group("item").strip(" ,.;:!?\"'")
            parent_name = m_from.group("parent").strip(" ,.;:!?\"'")
            if item_name and parent_name:
                extra["source_name"] = item_name
                extra["source_folder"] = parent_name
                source_clean = f"{parent_name}\\{item_name}"

        dest_clean = raw_dest
        # Preservar "disco D" / "unidad D" / "D:" limpios
        m_drive = _DRIVE_PHRASE_RE.match(_normalize(dest_clean))
        if m_drive:
            letter = (m_drive.group(1) or m_drive.group(2)).upper()
            dest_clean = f"disco {letter}"
        else:
            dest_clean = _clean_folder_prefix(dest_clean)

        return Intent(
            kind="move_item",
            target=source_clean,
            destination=dest_clean,
            raw_text=raw_text,
            confidence=0.96,
            extra=extra,
        )

    def _is_known_folder_or_path(self, target: str) -> bool:
        stripped = target.strip()
        if not stripped:
            return False
        if _WINDOWS_PATH_RE.match(stripped):
            return True
        norm = _normalize(stripped)
        if _DRIVE_PHRASE_RE.match(norm):
            return True
        if norm in KNOWN_FOLDERS:
            return True
        custom_folders = {_normalize(k) for k in self.config.custom_folder_aliases.keys()}
        return norm in custom_folders

    def _parse_open_folder(self, cleaned_text: str, raw_text: str) -> Intent | None:
        norm_text, idx_map = _normalize_with_index_map(cleaned_text)

        # 1) "abre/entra a la carpeta <nombre>" o "abre el directorio <nombre>"
        m_explicit = re.match(
            rf"^(?:{_OPEN_VERBS}|{_WEB_NAV_VERBS}|muestra|muestrame|ver)\s+(?:la\s+carpeta|carpeta|el\s+directorio|directorio)\s+(?:de\s+|llamada\s+)?",
            norm_text,
        )
        if m_explicit:
            start = idx_map[m_explicit.end()] if m_explicit.end() < len(idx_map) else len(cleaned_text)
            folder = cleaned_text[start:].strip(" ,.;:!?\"'")
            if folder:
                return Intent(
                    kind="open_folder",
                    target=folder,
                    raw_text=raw_text,
                    confidence=0.97,
                )

        # 2) "abre/entra a <carpeta conocida / disco D / ruta Windows / alias de carpeta>"
        m_open = re.match(rf"^(?:{_OPEN_VERBS}|{_WEB_NAV_VERBS}|entra\s+al|ve\s+al|ir\s+al)\s+", norm_text)
        if m_open:
            start = idx_map[m_open.end()] if m_open.end() < len(idx_map) else len(cleaned_text)
            raw_target = cleaned_text[start:].strip(" ,.;:!?\"'")
            norm_target = _normalize(raw_target)

            # Si mencionó un navegador explícitamente (ej. "abre Descargas en Opera"), no es open_folder
            _, browser = self._extract_browser_clause(raw_target)
            if browser:
                return None

            m_drive = _DRIVE_PHRASE_RE.match(norm_target)
            if m_drive:
                letter = (m_drive.group(1) or m_drive.group(2)).upper()
                return Intent(
                    kind="open_folder",
                    target=f"disco {letter}",
                    raw_text=raw_text,
                    confidence=0.97,
                )

            candidate = _clean_folder_prefix(raw_target)
            if self._is_known_folder_or_path(raw_target) or self._is_known_folder_or_path(candidate):
                final_target = raw_target if _WINDOWS_PATH_RE.match(raw_target) else candidate
                return Intent(
                    kind="open_folder",
                    target=final_target,
                    raw_text=raw_text,
                    confidence=0.96,
                )

        return None

    def _parse_browser_action(self, norm: str, raw_text: str) -> Intent | None:
        for action_name, patterns in _BROWSER_ACTION_RULES:
            for pattern in patterns:
                if pattern.match(norm):
                    return Intent(
                        kind="browser_action",
                        target=action_name,
                        raw_text=raw_text,
                        confidence=0.95,
                    )
        # Cambio a pestaña ya abierta: "anda a la pestaña que ya está abierta dentro de ópera",
        # "cambia a la pestaña de YouTube en Opera GX", "ve a la pestaña 1", "vuelve a la pestaña abierta"
        if re.search(r"\bpestanas?\b", norm):
            cleaned_tab, tab_browser = self._extract_browser_clause(raw_text)
            norm_tab = _normalize(cleaned_tab)
            m_switch = re.match(
                r"^(?:ir|ve|anda|vete|cambia|cambiar|pasa|pasar|vuelve|volver|regresa|regresar|pon|abre|abrir|muestra)\s+"
                r"(?:a\s+|en\s+)?(?:la\s+|esa\s+|esta\s+)?(?P<body1>.*)$",
                norm_tab,
            )
            if m_switch and re.search(
                r"\b(?:pestana\s+(?:que\s+)?(?:ya\s+)?(?:esta\s+)?abierta|"
                r"pestana\s+de\s+\S+|"
                r"(?:primera|segunda|tercera|cuarta|quinta|sexta|septima|octava|ultima|\d+)\s+pestana|"
                r"pestana\s+(?:numero\s+)?(?:\d+|primera|segunda|tercera|cuarta|quinta|uno|dos|tres|cuatro|cinco))\b",
                norm_tab,
            ):
                tab_idx = _parse_ordinal(norm_tab) or 0
                if not tab_idx:
                    m_num = re.search(r"\bpestana\s+(?:numero\s+)?([1-9])\b", norm_tab)
                    if m_num:
                        tab_idx = int(m_num.group(1))
                tab_query = ""
                m_site = re.search(r"\bpestana\s+(?:de|del|con)\s+([a-z0-9._\-\s]{2,40})$", norm_tab)
                if m_site:
                    cand = _clean_article_prefix(m_site.group(1)).strip()
                    if cand and not re.match(r"^(?:que\s+ya|ya\s+esta|esta\s+abierta|abierta)", cand):
                        tab_query = cand
                return Intent(
                    kind="browser_action",
                    target="switch_tab",
                    query=tab_query,
                    browser=tab_browser,
                    index=tab_idx,
                    raw_text=raw_text,
                    confidence=0.96,
                )

        # Cambio a sitio/pestaña ya abierta sin decir la palabra "pestaña":
        # "Andá a YouTube que ya está abierto en el ópera", "ve a Twitch que ya está abierto"
        if re.search(r"\b(?:(?:que\s+)?ya\s+esta\s+abiert[oa]|(?:que\s+)?tengo\s+abiert[oa])\b", norm):
            cleaned_tab, tab_browser = self._extract_browser_clause(raw_text)
            norm_tab = _normalize(cleaned_tab)
            m_open_ref = re.match(
                r"^(?:ir|ve|anda|vete|cambia|cambiar|pasa|pasar|vuelve|volver|regresa|regresar|abre|abrir|pon)\s+"
                r"(?:a\s+|en\s+|al\s+)?(?:la\s+|el\s+)?(?P<body>.+)$",
                norm_tab,
            )
            if m_open_ref:
                body = re.sub(
                    r"\s+(?:que\s+)?(?:ya\s+esta|tengo)\s+abiert[oa].*$",
                    "",
                    m_open_ref.group("body"),
                ).strip()
                body = _clean_article_prefix(body).strip()
                if body and body not in ("pestana", "ventana"):
                    return Intent(
                        kind="browser_action",
                        target="switch_tab",
                        query=body,
                        browser=tab_browser,
                        index=0,
                        raw_text=raw_text,
                        confidence=0.96,
                    )

        return None

    def _parse_system_control(self, norm: str, raw_text: str) -> Intent | None:
        num_match = re.search(r"\b(\d+)\b", norm)
        num_value = num_match.group(1) if num_match else ""

        for action_name, patterns in _SYSTEM_CONTROL_RULES:
            for pattern in patterns:
                if pattern.match(norm):
                    value = num_value if action_name in ("volume_up", "volume_down") else ""
                    return Intent(
                        kind="system_control",
                        target=action_name,
                        query=value,
                        raw_text=raw_text,
                        confidence=0.95,
                    )
        return None

    def _parse_browser_scroll(self, norm: str, raw_text: str) -> Intent | None:
        direction = ""
        mod = ""
        m = _SCROLL_DOWN_RE.match(norm)
        if m:
            direction = "down"
            mod = (m.group("mod") or "").strip()
        else:
            m = _SCROLL_UP_RE.match(norm)
            if m:
                direction = "up"
                mod = (m.group("mod") or "").strip()

        if not direction:
            return None

        # Evitar falsos positivos si mod menciona algo no relacionado con scroll
        if mod and not re.match(
            r"^(?:de\s+poquito|un\s+poquito|poquito|un\s+poco|poco|un\s+poco\s+mas|un\s+poquito\s+mas|"
            r"mas|suave|despacio|tantito|la\s+pagina|una\s+pagina|bastante|mucho|todo|hasta\s+(?:abajo|arriba)|medio)$",
            mod,
        ):
            return None

        amount = "little"
        if any(k in mod for k in ("mucho", "bastante", "una pagina", "hasta abajo", "hasta arriba", "todo")):
            amount = "page"
        elif mod in ("medio", "la pagina"):
            amount = "medium"

        return Intent(
            kind="browser_scroll",
            target=direction,
            amount=amount,
            raw_text=raw_text,
            confidence=0.95,
        )

    def _parse_web_search(self, cleaned_text: str, raw_text: str) -> Intent | None:
        norm_text, idx_map = _normalize_with_index_map(cleaned_text)
        m = re.match(rf"^(?P<verb>{_SEARCH_VERBS})(?:\s+|$)", norm_text)
        if not m:
            return None

        verb = m.group("verb")
        rest_start = idx_map[m.end()] if m.end() < len(idx_map) else len(cleaned_text)
        remainder = cleaned_text[rest_start:].strip(" ,.;:!?")
        if not remainder:
            return None

        remainder, browser = self._extract_browser_clause(remainder)

        engine = "google"
        norm_rem, rem_map = _normalize_with_index_map(remainder)

        m_start = _SEARCH_ENGINE_START_RE.match(norm_rem)
        if m_start:
            engine = SEARCH_ENGINES[_normalize(m_start.group("eng"))]
            cut = rem_map[m_start.end()] if m_start.end() < len(rem_map) else len(remainder)
            remainder = remainder[cut:].strip(" ,.;:!?")
        else:
            m_end = _SEARCH_ENGINE_END_RE.search(norm_rem)
            if m_end:
                engine = SEARCH_ENGINES[_normalize(m_end.group("eng"))]
                cut = rem_map[m_end.start()] if m_end.start() < len(rem_map) else len(remainder)
                remainder = remainder[:cut].strip(" ,.;:!?")

        if not browser:
            remainder, browser = self._extract_browser_clause(remainder)

        if verb in ("investiga", "investigar", "consulta", "consultar") or m_start:
            remainder = re.sub(
                r"^(?:sobre|acerca\s+de)\s+",
                "",
                remainder,
                flags=re.IGNORECASE,
            ).strip()

        query = remainder.strip(" ,.;:!?\"'")
        if not query:
            return None

        return Intent(
            kind="web_search",
            target=engine,
            query=query,
            browser=browser,
            engine=engine,
            raw_text=raw_text,
            confidence=0.95,
        )

    def _is_known_site_or_url(self, target: str) -> bool:
        stripped = target.strip()
        if not stripped:
            return False
        if _DOMAIN_RE.match(stripped):
            return True
        norm_target = _normalize(stripped)
        if norm_target in KNOWN_WEB_SITES:
            return True
        custom_sites_norm = {_normalize(k) for k in self.config.custom_sites.keys()}
        return norm_target in custom_sites_norm

    def _is_custom_app_alias(self, target: str) -> bool:
        norm_target = _normalize(target)
        custom_apps_norm = {_normalize(k) for k in self.config.custom_app_aliases.keys()}
        return norm_target in custom_apps_norm

    def _parse_navigation_or_app(self, cleaned_text: str, raw_text: str) -> Intent | None:
        norm_text, idx_map = _normalize_with_index_map(cleaned_text)

        # 1) Verbos explícitos de navegación web ("entra a ...", "ve a ...", "ir a ...")
        m_web = re.match(rf"^(?:{_WEB_NAV_VERBS})\s+", norm_text)
        if (
            m_web
            and not re.search(r"\bpestanas?\b", norm_text)
            and not re.search(
                r"\b(?:(?:que\s+)?ya\s+esta\s+abiert[oa]|(?:que\s+)?tengo\s+abiert[oa])\b",
                norm_text,
            )
        ):
            start_orig = idx_map[m_web.end()] if m_web.end() < len(idx_map) else len(cleaned_text)
            remainder = cleaned_text[start_orig:].strip(" ,.;:!?")
            remainder, browser = self._extract_browser_clause(remainder)
            target = _clean_article_prefix(remainder)
            if target:
                return Intent(
                    kind="open_url",
                    target=target,
                    browser=browser,
                    raw_text=raw_text,
                    confidence=0.95,
                )

        # 2) Verbos de cierre ("cierra Spotify", "cerrar calculadora")
        m_close = re.match(rf"^(?:{_CLOSE_VERBS})\s+", norm_text)
        if m_close:
            start_orig = idx_map[m_close.end()] if m_close.end() < len(idx_map) else len(cleaned_text)
            target = _clean_article_prefix(cleaned_text[start_orig:])
            if target:
                return Intent(
                    kind="close_app",
                    target=target,
                    raw_text=raw_text,
                    confidence=0.95,
                )

        # 3) Verbos de apertura ("abre ...", "abrir ...", "ejecuta ...", "inicia ...", "pon ...")
        m_open = re.match(rf"^(?:{_OPEN_VERBS})\s+", norm_text)
        if m_open:
            start_orig = idx_map[m_open.end()] if m_open.end() < len(idx_map) else len(cleaned_text)
            remainder = cleaned_text[start_orig:].strip(" ,.;:!?")
            if not remainder:
                return None

            if _is_browser_phrase(remainder):
                browser = _resolve_browser_name(remainder)
                return Intent(
                    kind="open_browser",
                    target=browser,
                    browser=browser,
                    raw_text=raw_text,
                    confidence=0.98,
                )

            stripped_rem, browser = self._extract_browser_clause(remainder)
            target = _clean_article_prefix(stripped_rem)
            if not target:
                if browser:
                    return Intent(
                        kind="open_browser",
                        target=browser,
                        browser=browser,
                        raw_text=raw_text,
                        confidence=0.95,
                    )
                return None

            if browser:
                return Intent(
                    kind="open_url",
                    target=target,
                    browser=browser,
                    raw_text=raw_text,
                    confidence=0.95,
                )

            if self._is_custom_app_alias(target):
                return Intent(
                    kind="open_app",
                    target=target,
                    raw_text=raw_text,
                    confidence=0.95,
                )

            if self._is_known_site_or_url(target):
                return Intent(
                    kind="open_url",
                    target=target,
                    browser="",
                    raw_text=raw_text,
                    confidence=0.95,
                )

            return Intent(
                kind="open_app",
                target=target,
                raw_text=raw_text,
                confidence=0.9,
            )

        # 4) URL directa escrita sin verbo ("https://youtube.com", "google.com")
        stripped_direct, browser = self._extract_browser_clause(cleaned_text)
        if _DOMAIN_RE.match(stripped_direct.strip()):
            return Intent(
                kind="open_url",
                target=stripped_direct.strip(),
                browser=browser,
                raw_text=raw_text,
                confidence=0.9,
            )

        return None

    def _parse_followup_or_correction(
        self, cleaned_text: str, norm: str, raw_text: str
    ) -> list[Intent] | None:
        """Interpreta correcciones y seguimientos apoyándose en el turno anterior."""
        # 1) "pero ábreme esta", "ábreme esa", "sí, la primera", "esa misma" cuando hay sugerencias o último objetivo
        m_pick = re.match(
            r"^(?:pero\s+)?(?:si\s+)?(?:abreme|abre|pon|ponme|usa|quiero)\s+(?:esta|esa|ese|la\s+primera|el\s+primero|la\s+segunda|el\s+segundo|la\s+tercera|el\s+tercero)$"
            r"|^(?:si\s+)?(?:esa\s+misma|esta\s+misma|la\s+primera|la\s+segunda|la\s+tercera)$",
            norm,
        )
        if m_pick and self.last_suggestions:
            pick_idx = 0
            if "segund" in norm:
                pick_idx = 1
            elif "tercer" in norm:
                pick_idx = 2
            chosen = (
                self.last_suggestions[pick_idx]
                if pick_idx < len(self.last_suggestions)
                else self.last_suggestions[0]
            )
            return [
                Intent(
                    kind="open_app",
                    target=chosen,
                    raw_text=raw_text,
                    confidence=0.92,
                )
            ]

        # 2) Correcciones explícitas: "no, quise decir Opera GX", "en vez de eso abre Minecraft", "mejor abre X"
        norm_text, idx_map = _normalize_with_index_map(cleaned_text)
        m_corr = re.match(
            r"^(?:no[\s,.;:!?]+(?:quise\s+decir|mejor|digo|me\s+refiero\s+a)|quise\s+decir|"
            r"en\s+vez\s+de\s+eso|mejor\s+dicho|mejor|pero)[\s,.;:!?]+",
            norm_text,
        )
        if m_corr:
            cut = idx_map[m_corr.end()] if m_corr.end() < len(idx_map) else len(cleaned_text)
            rest = cleaned_text[cut:].strip(" ,.;:!?")
            if not rest:
                return None

            # Primero intentar parsear el resto como un comando completo ("en vez de eso abre Minecraft")
            nested = self._parse_single_or_compound(rest, raw_text, allow_followup=False)
            if nested and nested[0].kind != "chat":
                for item in nested:
                    item.extra = {**(item.extra or {}), "is_correction": True, "correction_text": rest}
                return nested

            # Si solo dio el nuevo destino ("no, quise decir Opera GX"), reusar última intención
            if _is_browser_phrase(rest):
                br = _resolve_browser_name(rest)
                if self.last_intent and self.last_intent.kind == "open_url" and self.last_target:
                    return [
                        Intent(
                            kind="open_url",
                            target=self.last_target,
                            browser=br,
                            raw_text=raw_text,
                            confidence=0.92,
                            extra={"is_correction": True, "correction_text": f"abre {self.last_target} en {rest}"},
                        )
                    ]
                if self.last_intent and self.last_intent.kind == "web_search" and self.last_intent.query:
                    return [
                        Intent(
                            kind="web_search",
                            target=self.last_intent.engine,
                            query=self.last_intent.query,
                            engine=self.last_intent.engine,
                            browser=br,
                            raw_text=raw_text,
                            confidence=0.92,
                            extra={"is_correction": True, "correction_text": f"busca {self.last_intent.query} en {rest}"},
                        )
                    ]
                return [
                    Intent(
                        kind="open_browser",
                        target=br,
                        browser=br,
                        raw_text=raw_text,
                        confidence=0.92,
                        extra={"is_correction": True, "correction_text": f"abre {rest}"},
                    )
                ]

            if self.last_intent:
                if self.last_intent.kind == "open_folder" or self._is_known_folder_or_path(rest):
                    return [
                        Intent(
                            kind="open_folder",
                            target=_clean_folder_prefix(rest),
                            raw_text=raw_text,
                            confidence=0.9,
                            extra={"is_correction": True, "correction_text": f"abre la carpeta {rest}"},
                        )
                    ]
                if self.last_intent.kind == "open_chat":
                    return [
                        Intent(
                            kind="open_chat",
                            target=rest,
                            app_context=self.last_chat_app,
                            raw_text=raw_text,
                            confidence=0.9,
                            extra={"is_correction": True, "correction_text": f"anda al chat {rest}"},
                        )
                    ]
                if self.last_intent.kind in ("open_app", "close_app", "open_browser"):
                    kind = "close_app" if self.last_intent.kind == "close_app" else "open_app"
                    verb = "cierra" if kind == "close_app" else "abre"
                    cleaned_t = _clean_article_prefix(rest)
                    return [
                        Intent(
                            kind=kind,
                            target=cleaned_t,
                            raw_text=raw_text,
                            confidence=0.9,
                            extra={"is_correction": True, "correction_text": f"{verb} {cleaned_t}"},
                        )
                    ]

        # 3) Seguimiento de scroll: "un poco más" / "otro poquito" tras browser_scroll
        if (
            self.last_intent
            and self.last_intent.kind == "browser_scroll"
            and norm in ("un poco mas", "otro poquito", "un poquito mas", "mas")
        ):
            return [
                Intent(
                    kind="browser_scroll",
                    target=self.last_intent.target or "down",
                    amount="little",
                    raw_text=raw_text,
                    confidence=0.92,
                )
            ]

        return None

    def _parse_memory_commands(self, cleaned_text: str, raw_text: str) -> Intent | None:
        norm_text, idx_map = _normalize_with_index_map(cleaned_text)

        # 0) Memoria ligera: apodo del usuario y registro preferido
        light_intent = self._parse_light_memory_commands(cleaned_text, raw_text)
        if light_intent is not None:
            return light_intent

        # 1) Consultar memoria: "qué recuerdas", "qué sabes de mí", "qué has aprendido"
        for pat in _RECALL_MEMORY_PATTERNS:
            if pat.match(norm_text):
                return Intent(kind="recall_memory", raw_text=raw_text, confidence=0.97)

        # 2) Olvidar: "olvida ...", "borra de tu memoria ...", "elimina de tu memoria ..."
        m_forget = re.match(
            r"^(?:olvida|olvidate\s+de|borra\s+de\s+(?:tu\s+)?memoria|elimina\s+de\s+(?:tu\s+)?memoria|olvida\s+que)\s+",
            norm_text,
        )
        if m_forget:
            start = idx_map[m_forget.end()] if m_forget.end() < len(idx_map) else len(cleaned_text)
            query = cleaned_text[start:].strip(" ,.;:!?\"'")
            query = re.sub(r"^(?:que|cuando\s+te\s+diga|cuando\s+diga)\s+", "", query, flags=re.IGNORECASE).strip()
            if query:
                return Intent(kind="forget_memory", query=query, raw_text=raw_text, confidence=0.96)

        # 3) Recordar hecho: "recuerda que ...", "apunta que ...", "memoriza que ..."
        m_rem = re.match(
            r"^(?:recuerda|recuerdame|apunta|anota|memoriza|guarda\s+en\s+(?:tu\s+)?memoria)\s+(?:que\s+)?",
            norm_text,
        )
        if m_rem:
            start = idx_map[m_rem.end()] if m_rem.end() < len(idx_map) else len(cleaned_text)
            fact = cleaned_text[start:].strip(" ,.;:!?\"'")
            if fact:
                return Intent(kind="remember_fact", query=fact, raw_text=raw_text, confidence=0.97)

        # 4) Enseñar frase / costumbre:
        #    "cuando te diga X haz Y", "cuando diga X significa Y", "si te digo X entonces Y", "aprende que X es Y"
        m_learn_when = re.match(
            r"^(?:cuando\s+(?:te\s+)?diga|si\s+(?:te\s+)?digo)\s+(?P<body>.+)$",
            norm_text,
        )
        if m_learn_when:
            body_start = idx_map[m_learn_when.start("body")]
            body_orig = cleaned_text[body_start:].strip(" ,.;:!?")
            norm_body, body_map = _normalize_with_index_map(body_orig)

            m_sep = re.search(
                r"\s+(?:entonces|significa(?:\s+que)?|haz|quiero\s+que|es|seria|por\s+favor)\s+|,\s*",
                norm_body,
            )
            if m_sep:
                trig_end = body_map[m_sep.start()] if m_sep.start() < len(body_map) else 0
                cmd_start = body_map[m_sep.end()] if m_sep.end() < len(body_map) else len(body_orig)
                trigger = body_orig[:trig_end].strip(" ,.;:!?\"'")
                command = body_orig[cmd_start:].strip(" ,.;:!?\"'")
                if trigger and command:
                    return Intent(
                        kind="learn_phrase",
                        target=trigger,
                        query=command,
                        raw_text=raw_text,
                        confidence=0.97,
                    )

            # Sin conector explícito: buscar verbo de acción dentro de la frase ("cuando te diga modo gamer abre Minecraft")
            m_action_split = re.search(
                r"\s+(?=(?:abre|abrir|entra|ve|busca|pon|inicia|ejecuta|cierra|sube|baja|toma|graba|anda|mueve)\b)",
                norm_body,
            )
            if m_action_split:
                cut_pos = body_map[m_action_split.start()] if m_action_split.start() < len(body_map) else 0
                trigger = body_orig[:cut_pos].strip(" ,.;:!?\"'")
                command = body_orig[cut_pos:].strip(" ,.;:!?\"'")
                if trigger and command:
                    return Intent(
                        kind="learn_phrase",
                        target=trigger,
                        query=command,
                        raw_text=raw_text,
                        confidence=0.95,
                    )

        m_learn_eq = re.match(r"^aprende\s+(?:que\s+)?(?P<body>.+)$", norm_text)
        if m_learn_eq:
            body_start = idx_map[m_learn_eq.start("body")]
            body_orig = cleaned_text[body_start:].strip(" ,.;:!?")
            norm_body, body_map = _normalize_with_index_map(body_orig)
            m_sep = re.search(r"\s+(?:significa(?:\s+que)?|es|equivale\s+a|entonces)\s+", norm_body)
            if m_sep:
                trig_end = body_map[m_sep.start()]
                cmd_start = body_map[m_sep.end()] if m_sep.end() < len(body_map) else len(body_orig)
                trigger = body_orig[:trig_end].strip(" ,.;:!?\"'")
                command = body_orig[cmd_start:].strip(" ,.;:!?\"'")
                if trigger and command:
                    return Intent(
                        kind="learn_phrase",
                        target=trigger,
                        query=command,
                        raw_text=raw_text,
                        confidence=0.96,
                    )

        return None

    def _parse_light_memory_commands(self, cleaned_text: str, raw_text: str) -> Intent | None:
        norm_text, idx_map = _normalize_with_index_map(cleaned_text)

        # A) Registro/tono preferido:
        #    "háblame más directo", "háblame de forma formal", "cambia tu tono a neutro"
        reg_words = "|".join(sorted(_REGISTER_SYNONYM_MAP.keys(), key=len, reverse=True))
        m_reg = re.match(
            rf"^(?:hablame|respondeme|tratame|se|ponte)\s+"
            rf"(?:un\s+poco\s+|mas\s+|de\s+forma\s+|de\s+manera\s+|en\s+(?:un\s+)?tono\s+|"
            rf"en\s+(?:un\s+)?registro\s+|mas\s+bien\s+)*"
            rf"(?P<reg>{reg_words})$",
            norm_text,
        )
        if not m_reg:
            m_reg = re.match(
                rf"^(?:cambia|cambies|pon|usa|ajusta)\s+(?:tu\s+)?(?:tono|registro|estilo|trato)\s+"
                rf"(?:a|como|en|mas)\s+(?:un\s+poco\s+|mas\s+)*"
                rf"(?P<reg>{reg_words})$",
                norm_text,
            )
        if m_reg:
            raw_reg = m_reg.group("reg").strip()
            canonical = normalize_register(raw_reg) or _REGISTER_SYNONYM_MAP.get(raw_reg, "")
            if canonical:
                return Intent(
                    kind="set_register",
                    target=canonical,
                    raw_text=raw_text,
                    confidence=0.96,
                )

        # B) Apodo explícito: "llámame Alex", "puedes llamarme Alex" (-> "llamarme Alex"),
        #    "mi apodo es Alex", "mi nombre es Alex"
        m_nick = re.match(
            r"^(?:llamame|llamarme|llames|quiero\s+que\s+me\s+llames|prefiero\s+que\s+me\s+llames|"
            r"me\s+puedes\s+llamar|dime\s+por|mi\s+apodo\s+es|mi\s+nombre\s+es)\s+",
            norm_text,
        )
        if m_nick:
            start = idx_map[m_nick.end()] if m_nick.end() < len(idx_map) else len(cleaned_text)
            nick = cleaned_text[start:].strip(" ,.;:!?\"'")[:40]
            if nick and len(nick.split()) <= 3:
                return Intent(
                    kind="set_nickname",
                    target=nick,
                    raw_text=raw_text,
                    confidence=0.97,
                )

        # C) "dime Alex" (solo nombre corto propio que no choque con comandos como "dime la hora")
        m_dime = re.match(r"^dime\s+(?P<nick>[^\s,.;:!?]+(?:\s+[^\s,.;:!?]+)?)$", cleaned_text.strip(" ,.;:!?"), flags=re.IGNORECASE)
        if m_dime:
            candidate = m_dime.group("nick").strip(" ,.;:!?\"'")
            tokens = candidate.split()
            if 1 <= len(tokens) <= 2 and len(candidate) <= 30:
                valid = True
                for tok in tokens:
                    if len(tok) < 2 or not re.match(r"^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ'-]+$", tok):
                        valid = False
                        break
                    if _normalize(tok) in _NON_NICKNAME_WORDS:
                        valid = False
                        break
                if valid:
                    return Intent(
                        kind="set_nickname",
                        target=candidate,
                        raw_text=raw_text,
                        confidence=0.9,
                    )

        return None

    def _extract_recurring_topic(self, text: str, intent_kind: str) -> str:
        raw = (text or "").strip()
        if not raw:
            return ""

        candidate = ""
        if intent_kind in ("web_search", "web_learn"):
            candidate = raw
        elif intent_kind == "chat":
            norm_raw, idx_map = _normalize_with_index_map(raw)
            if len(norm_raw) < 6:
                return ""
            for pat in _TOPIC_CUE_PATTERNS:
                m = pat.search(norm_raw)
                if m:
                    t_start = idx_map[m.start("topic")]
                    t_end = idx_map[m.end("topic")] if m.end("topic") < len(idx_map) else len(raw)
                    candidate = raw[t_start:t_end].strip()
                    break
        else:
            return ""

        if not candidate:
            return ""

        # Quitar artículos/muletillas iniciales y recortar limpiamente
        candidate = re.sub(
            r"^(?:el|la|los|las|un|una|unos|unas|mi|mis|tu|tus|este|esta|esto|eso|algo\s+de)\s+",
            "",
            candidate.strip(" ,.;:!?\"'"),
            flags=re.IGNORECASE,
        )
        candidate = re.split(r"\s+(?:porque|pero|aunque|mientras)\b", candidate, maxsplit=1, flags=re.IGNORECASE)[0]
        candidate = candidate.strip(" ,.;:!?\"'")
        words = candidate.split()
        if not words:
            return ""
        # Limitar longitud para mantener memoria ligera
        if len(words) > 5:
            words = words[:5]
        candidate = " ".join(words)[:60].strip(" ,.;:!?\"'")
        if len(candidate) < 3:
            return ""

        meaningful = [w for w in words if _normalize(w) not in _TOPIC_STOPWORDS and len(_normalize(w)) >= 2]
        if not meaningful:
            return ""
        return candidate

    def _maybe_record_recurring_topic(self, intents: list[Intent], result: ActionResult) -> None:
        if not result.ok or not intents:
            return
        if not hasattr(self.memory_store, "record_recurring_topic"):
            return
        main = intents[0]
        if main.kind not in ("chat", "web_search", "web_learn"):
            return
        topic = self._extract_recurring_topic(main.query or main.raw_text, main.kind)
        if topic:
            self.memory_store.record_recurring_topic(topic)

    def _parse_single_or_compound(
        self, cleaned_text: str, raw_text: str, allow_followup: bool = True
    ) -> list[Intent]:
        norm = _normalize(cleaned_text)

        ext_intent = parse_extended_intent(cleaned_text)
        if ext_intent is not None:
            ext_intent.raw_text = raw_text
            return [ext_intent]

        mem_intent = self._parse_memory_commands(cleaned_text, raw_text)
        if mem_intent is not None:
            return [mem_intent]

        if allow_followup:
            followup = self._parse_followup_or_correction(cleaned_text, norm, raw_text)
            if followup:
                return followup

        chat_cmds = self._parse_chat_commands(cleaned_text, raw_text)
        if chat_cmds:
            return chat_cmds

        for parser in (
            lambda: self._parse_set_permission(norm, raw_text),
            lambda: self._parse_help(norm, raw_text),
            lambda: self._parse_list_apps(norm, raw_text),
            lambda: self._parse_camera_action(norm, raw_text),
            lambda: self._parse_open_sidebar_app(cleaned_text, raw_text),
            lambda: self._parse_click_link(cleaned_text, raw_text),
            lambda: self._parse_move_item(cleaned_text, raw_text),
            lambda: self._parse_open_folder(cleaned_text, raw_text),
            lambda: self._parse_browser_action(norm, raw_text),
            lambda: self._parse_system_control(norm, raw_text),
            lambda: self._parse_browser_scroll(norm, raw_text),
            lambda: self._parse_web_search(cleaned_text, raw_text),
            lambda: self._parse_navigation_or_app(cleaned_text, raw_text),
        ):
            result = parser()
            if result is not None:
                return [result]

        return [Intent(kind="chat", query=cleaned_text, raw_text=raw_text, confidence=0.6)]

    def parse_intents(self, text: str) -> list[Intent]:
        """Interpreta una frase en español devolviendo una o varias intenciones."""
        raw_text = text or ""
        wake_found, without_wake = self.strip_wake_word(raw_text)
        cleaned = _strip_polite_wrappers(without_wake)

        if not cleaned:
            if wake_found:
                return [Intent(kind="chat", query="hola", raw_text=raw_text, confidence=1.0)]
            return [Intent(kind="empty", raw_text=raw_text, confidence=1.0)]

        # Primero respetar comandos explícitos de memoria/aprendizaje sin sobrescribirlos
        web_intent = self._parse_web_learning(cleaned, raw_text)
        if web_intent is not None:
            return [web_intent]
        if parse_extended_intent(cleaned) is None:
            mem_direct = self._parse_memory_commands(cleaned, raw_text)
            if mem_direct is not None:
                return [mem_direct]

        # Consultar costumbres/frases aprendidas localmente en jarvis_memory.json
        learned = self.memory_store.match_learned_phrase(cleaned)
        if learned is not None:
            trigger, learned_cmd = learned
            cmd_norm = normalize_stt_text(learned_cmd)
            resolved = self._parse_single_or_compound(cmd_norm, raw_text, allow_followup=False)
            for item in resolved:
                item.extra = {
                    **(item.extra or {}),
                    "learned_trigger": trigger,
                    "learned_command": learned_cmd,
                }
            return resolved

        # Aplicar corrección fonética STT preservando mensajes literales de "dile/comenta"
        norm_preview = _normalize(cleaned)
        if re.match(r"^(?:dile|escribele|enviale|mandale|comenta)\s+", norm_preview):
            normalized_cmd = cleaned
        else:
            normalized_cmd = normalize_stt_text(cleaned)

        return self._parse_single_or_compound(normalized_cmd, raw_text, allow_followup=True)

    def parse_intent(self, text: str) -> Intent:
        """Interpreta una frase en español y devuelve el Intent principal."""
        return self.parse_intents(text)[0]

    def _check_permission(self, perm_key: str, intent_kind: str) -> ActionResult | None:
        if self.config.permissions.get(perm_key, True):
            return None
        label = PERMISSION_LABELS.get(perm_key, perm_key)
        return ActionResult(
            ok=False,
            message=(
                f"Oye, ahora mismo tengo desactivado el permiso para {label}. "
                "Actívalo en Ajustes o pídeme activarlo cuando quieras."
            ),
            action="permission_denied",
            details={"permission": perm_key, "intent": intent_kind},
        )

    def _handle_set_permission(self, intent: Intent) -> ActionResult:
        enabled = intent.query == "enable"
        state_word = "activados" if enabled else "desactivados"

        if intent.target == "all":
            keys = list(PERMISSION_LABELS.keys())
        elif intent.target == "apps":
            keys = ["open_apps", "close_apps"]
        elif intent.target in PERMISSION_LABELS:
            keys = [intent.target]
        else:
            return ActionResult(
                ok=False,
                message=(
                    "Mmm, no reconozco ese permiso. Puedo cambiar permisos de aplicaciones, "
                    "carpetas, navegador, búsqueda, chats, cámara o controles del sistema."
                ),
                action="set_permission",
                details={"invalid_permission": intent.target},
            )

        for key in keys:
            self.config.permissions[key] = enabled

        if self.config_path is not None:
            try:
                save_config(self.config, self.config_path)
            except OSError:
                pass

        labels = ", ".join(PERMISSION_LABELS.get(k, k) for k in keys)
        return ActionResult(
            ok=True,
            message=f"¡Hecho! Permisos de {labels} {state_word}.",
            action="set_permission",
            details={"permissions": {k: enabled for k in keys}},
        )

    def _handle_help(self) -> ActionResult:
        name = self.config.assistant_name
        message = (
            f"¡Hola! Soy {name}, tu asistente personal en Windows. Esto es lo que puedo hacer por ti:\n"
            "- Aplicaciones: 'abre Opera GX', 'abre Minecraft', 'abre Minecraft Launcher', 'cierra Discord', 'lista de aplicaciones'.\n"
            "- Carpetas y archivos: 'abre la carpeta AppData', 'abre Descargas', 'abre el disco D', 'mueve la carpeta fotos de Descargas a Documentos'.\n"
            "- Navegador y enlaces: 'entra a YouTube en Opera GX', 'busca Python en YouTube', 'pincha el segundo link', 'baja de poquito', 'nueva pestaña'.\n"
            "- Panel lateral y chats: 'abre WhatsApp en el panel lateral de Opera', 'anda al chat Valle Lucky', 'dile hola cómo te va'.\n"
            "- Cámara: 'abre la cámara', 'abre la cámara y graba', 'toma una foto', 'detén la grabación'.\n"
            "- Sistema y permisos: 'sube el volumen', 'pausa', 'qué hora es', 'activa/desactiva permisos de cámara/carpetas/chats/navegador'."
        )
        return ActionResult(ok=True, message=message, action="help")

    def _handle_list_apps(self) -> ActionResult:
        if self.app_launcher is None:
            return ActionResult(
                ok=False,
                message="Todavía no tengo conectado el lanzador de aplicaciones.",
                action="list_apps",
            )
        try:
            apps = self.app_launcher.list_apps(limit=50)
        except Exception as exc:
            return ActionResult(
                ok=False,
                message="Uy, se me trabó un momento el listado de aplicaciones. ¿Probamos otra vez?",
                action="list_apps",
                details={"error": str(exc)},
            )

        if isinstance(apps, ActionResult):
            return apps

        if not apps:
            return ActionResult(
                ok=True,
                message="Todavía no veo aplicaciones en el índice, pero podemos actualizarlo desde Ajustes.",
                action="list_apps",
                details={"apps": [], "count": 0},
            )

        preview = ", ".join(apps[:12])
        suffix = f" y {len(apps) - 12} más." if len(apps) > 12 else "."
        return ActionResult(
            ok=True,
            message=f"¡Listo! Tengo {len(apps)} aplicaciones a mano, por ejemplo: {preview}{suffix}",
            action="list_apps",
            details={"apps": list(apps), "count": len(apps)},
        )

    def _fallback_time_or_date(self, action: str) -> ActionResult:
        now = datetime.now()
        if action == "time":
            msg = f"Son las {now.strftime('%H:%M')}."
        else:
            day_name = _DAYS_ES[now.weekday()]
            month_name = _MONTHS_ES[now.month - 1]
            msg = f"Hoy es {day_name} {now.day} de {month_name} de {now.year}."
        return ActionResult(ok=True, message=msg, action=f"system_{action}")

    def _call_gemini(self, prompt: str) -> str | None:
        api_key = (self.config.gemini_api_key or os.environ.get("GEMINI_API_KEY", "")).strip()
        if not api_key:
            return None

        light_memory = (
            self.memory_store.get_light_memory()
            if hasattr(self.memory_store, "get_light_memory")
            else None
        )
        profile = get_active_voice_profile(self.config)
        style = (getattr(self.config, "voice_style", "") or profile.get("style", "") or "").strip()[:900]
        system_instruction = build_personality_prompt(
            assistant_name=self.config.assistant_name,
            voice_style=style,
            voice_attitude=(profile.get("attitude_summary") or "").strip(),
            voice_register=(profile.get("register") or "").strip(),
            voice_catchphrases=(profile.get("catchphrases") or "").strip(),
            light_memory=light_memory,
            compact=True,
        )

        try:
            from google import genai  # type: ignore

            client = genai.Client(api_key=api_key)
            response = client.models.generate_content(
                model="gemini-2.0-flash",
                contents=f"{system_instruction}\n\nUsuario: {prompt}",
            )
            text = getattr(response, "text", None)
            if isinstance(text, str) and text.strip():
                return text.strip()
        except Exception:
            pass

        try:
            url = (
                "https://generativelanguage.googleapis.com/v1beta/models/"
                f"gemini-2.0-flash:generateContent?key={api_key}"
            )
            payload = {
                "contents": [
                    {
                        "role": "user",
                        "parts": [{"text": f"{system_instruction}\n\nUsuario: {prompt}"}],
                    }
                ]
            }
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=8) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            candidates = body.get("candidates") or []
            if candidates:
                parts = candidates[0].get("content", {}).get("parts") or []
                reply = "".join(
                    p.get("text", "") for p in parts if isinstance(p, dict)
                ).strip()
                if reply:
                    return reply
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError):
            return None
        except Exception:
            return None

        return None

    def _local_smalltalk(self, norm: str) -> ActionResult | None:
        name = self.config.assistant_name

        greeting_match = re.match(
            r"^(?:saluda(?:r)?|di(?:le)?\s+hola|manda\s+saludos)\s+(?:a\s+)?"
            r"(?:la\s+persona(?:\s+llamada)?\s+)?(?P<person>.+)$",
            norm,
        )
        if greeting_match:
            person = greeting_match.group("person").strip(" ,.;:!?¡¿")
            if person and person not in {"alguien", "una persona", "todos"}:
                display_name = " ".join(part.capitalize() for part in person.split())
                return ActionResult(
                    ok=True,
                    message=f"¡Hola, {display_name}! ¿Cómo estás? {name} te manda un saludo.",
                    action="chat",
                )

        if re.match(
            r"^(?:hola|hey|ei|ey|buenas|buenos\s+dias|buenas\s+tardes|buenas\s+noches|saludos|que\s+tal|que\s+onda)(?:\s+.*)?$",
            norm,
        ):
            user_nickname = ""
            if hasattr(self.memory_store, "get_light_memory"):
                try:
                    light = self.memory_store.get_light_memory()
                    if isinstance(light, dict):
                        user_nickname = str(light.get("user_nickname") or "").strip()
                except Exception:
                    user_nickname = ""
            return ActionResult(
                ok=True,
                message=format_natural_greeting(name, user_nickname=user_nickname),
                action="chat",
            )

        if any(
            phrase in norm
            for phrase in ("como te llamas", "cual es tu nombre", "quien eres", "quien sos")
        ):
            return ActionResult(
                ok=True,
                message=(
                    f"Soy {name}, tu asistente personal en Windows. Puedo abrir cualquier app, "
                    "manejar Opera GX, mover tus carpetas, entrar a tus chats y hasta controlar la cámara."
                ),
                action="chat",
            )

        if any(phrase in norm for phrase in ("como estas", "como andas", "todo bien", "que haces")):
            return ActionResult(
                ok=True,
                message=f"¡Al cien y con toda la energía! Aquí {name}, listo para lo que me pidas.",
                action="chat",
            )

        if any(phrase in norm for phrase in ("gracias", "te lo agradezco", "mil gracias")):
            return ActionResult(
                ok=True,
                message="¡Con gusto! Para eso estoy, solo llámame cuando necesites otra mano.",
                action="chat",
            )

        if any(phrase in norm for phrase in ("adios", "hasta luego", "chao", "chau", "nos vemos")):
            return ActionResult(
                ok=True,
                message=f"¡Nos vemos! Aquí me quedo pendiente cuando me llames. — {name}",
                action="chat",
            )

        if "chiste" in norm:
            return ActionResult(
                ok=True,
                message=(
                    "¿Por qué los programadores confunden Halloween con Navidad? "
                    "Porque Oct 31 es igual a Dec 25. ¡Clásico!"
                ),
                action="chat",
            )

        if norm in ("ok", "vale", "genial", "perfecto", "excelente", "listo", "bien", "buen trabajo", "super"):
            return ActionResult(
                ok=True,
                message="¡Excelente! Dime si quieres que hagamos algo más.",
                action="chat",
            )

        return None

    def _intent_from_ai_action(
        self, item: dict[str, Any], raw_text: str, provider_name: str = ""
    ) -> Intent:
        source_name = provider_name or (getattr(self.config, "ai_provider", "groq") or "groq")
        return Intent(
            kind=item["kind"],
            target=item.get("target", ""),
            query=item.get("query", ""),
            browser=item.get("browser", ""),
            engine=item.get("engine", "google") or "google",
            raw_text=raw_text,
            confidence=0.9,
            destination=item.get("destination", ""),
            app_context=item.get("app_context", ""),
            index=int(item.get("index") or 0),
            amount=item.get("amount", ""),
            extra={"source": source_name},
        )

    def _update_context_from_result(self, intent: Intent, result: ActionResult) -> None:
        self.last_intent = intent
        if intent.browser:
            self.last_browser = intent.browser
        if intent.app_context:
            self.last_chat_app = intent.app_context.lower()

        if result.ok:
            self.last_failed_text = ""
            self.last_suggestions = []
            if intent.target:
                self.last_target = intent.target
            if intent.kind == "open_app" and _normalize(intent.target) in CHAT_APPS:
                self.last_chat_app = CHAT_APPS[_normalize(intent.target)]
            elif intent.kind == "open_sidebar_app":
                self.last_chat_app = intent.target.lower()
                self.last_browser = "opera_gx"
            elif intent.kind == "open_chat":
                self.last_chat_name = intent.target
                if intent.app_context:
                    self.last_chat_app = intent.app_context.lower()
            elif intent.kind == "open_folder":
                self.last_folder = str(result.details.get("path") or intent.target)
        else:
            self.last_failed_text = intent.raw_text
            suggestions = result.details.get("suggestions") if isinstance(result.details, dict) else None
            if isinstance(suggestions, list):
                self.last_suggestions = [str(s) for s in suggestions if str(s).strip()]

    def _handle_learn_phrase(self, intent: Intent) -> ActionResult:
        trigger = intent.target.strip()
        command = intent.query.strip()
        if not trigger or not command:
            return ActionResult(
                ok=False,
                message="Dime qué frase quieres enseñarme y qué acción debo hacer cuando la digas.",
                action="learn_phrase",
            )
        if not self.memory_store.learn_phrase(trigger, command):
            return ActionResult(
                ok=False,
                message="No pude guardar esa regla porque la frase y la acción quedaron iguales o vacías.",
                action="learn_phrase",
            )
        return ActionResult(
            ok=True,
            message=f"¡Anotado! Cuando me digas «{trigger}», haré: «{command}».",
            action="learn_phrase",
            details={"trigger": trigger, "command": command},
        )

    def _handle_remember_fact(self, intent: Intent) -> ActionResult:
        fact = intent.query.strip()
        if not fact:
            return ActionResult(
                ok=False,
                message="Dime qué quieres que recuerde y lo guardo enseguida.",
                action="remember_fact",
            )
        record = self.memory_store.remember_fact(fact)
        return ActionResult(
            ok=True,
            message=f"¡Perfecto, guardado! Recordaré que: {record.get('text', fact)}.",
            action="remember_fact",
            details={"fact": record},
        )

    def _handle_set_nickname(self, intent: Intent) -> ActionResult:
        saved = self.memory_store.set_user_nickname(intent.target)
        if not saved:
            return ActionResult(
                ok=False,
                message="Dime cómo quieres que te llame y lo guardo.",
                action="set_nickname",
            )
        return ActionResult(
            ok=True,
            message=f"Perfecto, te llamaré {saved}.",
            action="set_nickname",
            details={"user_nickname": saved},
        )

    def _handle_set_register(self, intent: Intent) -> ActionResult:
        saved = self.memory_store.set_preferred_register(intent.target)
        if not saved:
            return ActionResult(
                ok=False,
                message="Puedo hablarte en tono cercano, directo, neutro o formal.",
                action="set_register",
            )
        return ActionResult(
            ok=True,
            message=f"Hecho, a partir de ahora te hablo en tono {saved}.",
            action="set_register",
            details={"preferred_register": saved},
        )

    def _handle_recall_memory(self) -> ActionResult:
        summary = self.memory_store.get_summary()
        phrases = summary.get("phrases") or []
        facts = summary.get("facts") or []
        turns_count = int(summary.get("turns_count") or 0)
        light_mem = summary.get("light_memory") or {}
        if not isinstance(light_mem, dict):
            light_mem = {}
        user_nickname = str(light_mem.get("user_nickname") or "").strip()
        preferred_register = str(light_mem.get("preferred_register") or "").strip()
        nicknames = light_mem.get("nicknames") or {}
        if not isinstance(nicknames, dict):
            nicknames = {}
        recurring_topics = light_mem.get("recurring_topics") or []
        if not isinstance(recurring_topics, list):
            recurring_topics = []

        has_light = bool(user_nickname or preferred_register or nicknames or recurring_topics)
        if not phrases and not facts and not has_light:
            return ActionResult(
                ok=True,
                message=(
                    "Todavía no me has enseñado reglas ni recuerdos propios"
                    + (f" (llevamos {turns_count} charlas guardadas)." if turns_count else ".")
                    + " Puedes decirme: «cuando te diga modo gamer abre Minecraft» o «recuerda que ...»."
                ),
                action="recall_memory",
                details=summary,
            )

        parts: list[str] = []
        if user_nickname:
            parts.append(f"Tu apodo: {user_nickname}")
        if preferred_register:
            parts.append(f"Registro preferido: {preferred_register}")
        if nicknames:
            nick_items: list[str] = []
            for key, entry in list(nicknames.items())[:5]:
                if isinstance(entry, dict):
                    alias = str(entry.get("alias") or key).strip()
                    target = str(entry.get("target") or "").strip()
                    if alias and target:
                        nick_items.append(f"{alias} → {target}")
                elif entry:
                    nick_items.append(f"{key} → {entry}")
            if nick_items:
                parts.append(f"Apodos ({len(nicknames)}): " + "; ".join(nick_items))
        if recurring_topics:
            topic_names = [
                str(t.get("topic") if isinstance(t, dict) else t).strip()
                for t in recurring_topics[:5]
            ]
            topic_names = [t for t in topic_names if t]
            if topic_names:
                parts.append(f"Temas frecuentes ({len(recurring_topics)}): " + ", ".join(topic_names))
        if phrases:
            rules_preview = "; ".join(
                f"«{p['trigger']}» → {p['command']}" for p in phrases[:5]
            )
            parts.append(f"Reglas aprendidas ({len(phrases)}): {rules_preview}")
        if facts:
            facts_preview = "; ".join(f["text"] for f in facts[:5])
            parts.append(f"Recuerdos ({len(facts)}): {facts_preview}")

        return ActionResult(
            ok=True,
            message="Esto es lo que recuerdo ahora mismo. " + " | ".join(parts),
            action="recall_memory",
            details=summary,
        )

    def _handle_forget_memory(self, intent: Intent) -> ActionResult:
        query = intent.query.strip()
        if not query:
            return ActionResult(
                ok=False,
                message="Dime qué regla o recuerdo quieres que borre de mi memoria.",
                action="forget_memory",
            )
        removed_phrase = self.memory_store.forget_phrase(query)
        removed_fact = self.memory_store.forget_fact(query)
        removed_light = (
            self.memory_store.forget_light_memory(query)
            if hasattr(self.memory_store, "forget_light_memory")
            else False
        )
        if removed_phrase or removed_fact or removed_light:
            return ActionResult(
                ok=True,
                message=f"¡Listo! Ya borré «{query}» de mi memoria.",
                action="forget_memory",
                details={
                    "query": query,
                    "removed_phrase": removed_phrase,
                    "removed_fact": removed_fact,
                    "removed_light": removed_light,
                },
            )
        return ActionResult(
            ok=False,
            message=f"No encontré nada en mi memoria que coincida con «{query}».",
            action="forget_memory",
        )

    def _execute_intent(self, intent: Intent) -> ActionResult:
        if self.extended_router.can_handle(intent):
            if intent.kind == "system_extra" and intent.target == "weather" and not intent.query:
                default_city = str(getattr(self.config, "weather_city", "") or "").strip()
                if default_city:
                    intent.query = default_city
            return self.extended_router.execute(intent)
        if intent.kind in ("web_learn", "web_forget", "web_list", "web_explain", "web_sources"):
            return self._handle_web_learning(intent)
        if intent.kind == "empty":
            return ActionResult(
                ok=False,
                message="¡Aquí estoy! Dime qué necesitas y nos ponemos en marcha.",
                action="empty",
            )

        if intent.kind == "help":
            return self._handle_help()

        if intent.kind == "set_permission":
            return self._handle_set_permission(intent)

        if intent.kind == "set_nickname":
            return self._handle_set_nickname(intent)

        if intent.kind == "set_register":
            return self._handle_set_register(intent)

        if intent.kind == "learn_phrase":
            return self._handle_learn_phrase(intent)

        if intent.kind == "remember_fact":
            return self._handle_remember_fact(intent)

        if intent.kind == "recall_memory":
            return self._handle_recall_memory()

        if intent.kind == "forget_memory":
            return self._handle_forget_memory(intent)

        if intent.kind == "list_apps":
            return self._handle_list_apps()

        if intent.kind == "open_app":
            denied = self._check_permission("open_apps", intent.kind)
            if denied:
                return denied
            if self.app_launcher is None:
                return ActionResult(
                    ok=False,
                    message="Aún no tengo conectado el lanzador de aplicaciones.",
                    action="open_app",
                )
            try:
                res = self.app_launcher.open_app(intent.target)
            except Exception as exc:
                return ActionResult(
                    ok=False,
                    message=f"Uy, algo se atravesó al intentar abrir {intent.target}. ¿Quieres que lo intentemos de otra forma?",
                    action="open_app",
                    details={"error": str(exc)},
                )
            if not res.ok and isinstance(res.details, dict) and res.details.get("suggestions"):
                sug = [str(s) for s in res.details["suggestions"][:3]]
                res = ActionResult(
                    ok=False,
                    message=(
                        f"Mmm, no pillé «{intent.target}» exacta, pero tengo estas parecidas: "
                        f"{', '.join(sug)}. Si quieres alguna, dime «ábreme la primera» o su nombre."
                    ),
                    action=res.action,
                    details=res.details,
                )
            return res

        if intent.kind == "close_app":
            denied = self._check_permission("close_apps", intent.kind)
            if denied:
                return denied
            if self.app_launcher is None:
                return ActionResult(
                    ok=False,
                    message="Aún no tengo conectado el lanzador de aplicaciones.",
                    action="close_app",
                )
            try:
                return self.app_launcher.close_app(intent.target)
            except Exception as exc:
                return ActionResult(
                    ok=False,
                    message=f"Uy, no pude cerrar {intent.target} ahora mismo.",
                    action="close_app",
                    details={"error": str(exc)},
                )

        if intent.kind == "open_folder":
            denied = self._check_permission("files_and_folders", intent.kind)
            if denied:
                return denied
            if self.file_manager is None:
                return ActionResult(
                    ok=False,
                    message="Todavía no tengo conectado el gestor de carpetas.",
                    action="open_folder",
                )
            try:
                return self.file_manager.open_folder(intent.target)
            except Exception as exc:
                return ActionResult(
                    ok=False,
                    message=f"Uy, no pude abrir la carpeta {intent.target} ahora mismo.",
                    action="open_folder",
                    details={"error": str(exc)},
                )

        if intent.kind == "move_item":
            denied = self._check_permission("files_and_folders", intent.kind)
            if denied:
                return denied
            if self.file_manager is None:
                return ActionResult(
                    ok=False,
                    message="Todavía no tengo conectado el gestor de archivos y carpetas.",
                    action="move_item",
                )
            try:
                return self.file_manager.move_item(intent.target, intent.destination)
            except Exception as exc:
                return ActionResult(
                    ok=False,
                    message=f"Uy, no pude mover {intent.target} a {intent.destination} ahora mismo.",
                    action="move_item",
                    details={"error": str(exc)},
                )

        if intent.kind == "open_browser":
            denied = self._check_permission("browser_navigation", intent.kind)
            if denied:
                return denied
            if self.browser_controller is None:
                return ActionResult(
                    ok=False,
                    message="Todavía no tengo conectado el controlador del navegador.",
                    action="open_browser",
                )
            try:
                return self.browser_controller.open_browser(browser_name=intent.browser)
            except Exception as exc:
                return ActionResult(
                    ok=False,
                    message="Uy, se complicó abrir el navegador en este momento.",
                    action="open_browser",
                    details={"error": str(exc)},
                )

        if intent.kind == "open_url":
            denied = self._check_permission("browser_navigation", intent.kind)
            if denied:
                return denied
            if self.browser_controller is None:
                return ActionResult(
                    ok=False,
                    message="Todavía no tengo conectado el controlador del navegador.",
                    action="open_url",
                )
            try:
                return self.browser_controller.open_url(
                    intent.target, browser_name=intent.browser
                )
            except Exception as exc:
                return ActionResult(
                    ok=False,
                    message=f"Uy, no pude abrir {intent.target} en el navegador.",
                    action="open_url",
                    details={"error": str(exc)},
                )

        if intent.kind == "web_search":
            denied = self._check_permission("web_search", intent.kind)
            if denied:
                return denied
            if self.browser_controller is None:
                return ActionResult(
                    ok=False,
                    message="Todavía no tengo conectado el controlador del navegador.",
                    action="web_search",
                )
            try:
                return self.browser_controller.search_web(
                    intent.query, engine=intent.engine, browser_name=intent.browser
                )
            except Exception as exc:
                return ActionResult(
                    ok=False,
                    message="Uy, no pude completar esa búsqueda en internet ahora mismo.",
                    action="web_search",
                    details={"error": str(exc)},
                )

        if intent.kind == "browser_action":
            denied = self._check_permission("browser_navigation", intent.kind)
            if denied:
                return denied
            if self.browser_controller is None:
                return ActionResult(
                    ok=False,
                    message="Todavía no tengo conectado el controlador del navegador.",
                    action="browser_action",
                )
            try:
                if intent.target == "switch_tab" and hasattr(self.browser_controller, "switch_tab"):
                    return self.browser_controller.switch_tab(
                        tab_query=intent.query,
                        browser_name=intent.browser or self.last_browser,
                        index=intent.index,
                    )
                return self.browser_controller.browser_shortcut(intent.target)
            except Exception as exc:
                return ActionResult(
                    ok=False,
                    message="Uy, no pude aplicar ese atajo del navegador ahora mismo.",
                    action="browser_action",
                    details={"error": str(exc)},
                )

        if intent.kind == "open_sidebar_app":
            denied = self._check_permission("chat_and_messaging", intent.kind)
            if denied:
                return denied
            if self.browser_controller is None:
                return ActionResult(
                    ok=False,
                    message="Todavía no tengo conectado el controlador del navegador para el panel lateral.",
                    action="open_sidebar_app",
                )
            try:
                return self.browser_controller.open_sidebar_app(intent.target)
            except Exception as exc:
                return ActionResult(
                    ok=False,
                    message=f"Uy, no pude abrir {intent.target} en el panel lateral de Opera ahora mismo.",
                    action="open_sidebar_app",
                    details={"error": str(exc)},
                )

        if intent.kind == "click_link":
            denied = self._check_permission("browser_navigation", intent.kind)
            if denied:
                return denied
            if self.browser_controller is None:
                return ActionResult(
                    ok=False,
                    message="Todavía no tengo conectado el controlador del navegador.",
                    action="click_link",
                )
            browser_name = intent.browser or self.last_browser
            idx = intent.index or _parse_ordinal(intent.target) or 1
            site = str(intent.extra.get("site") or "").strip() if isinstance(intent.extra, dict) else ""
            try:
                if site:
                    last_q = str(getattr(self.browser_controller, "last_search_query", "") or "")
                    last_eng = str(getattr(self.browser_controller, "last_search_engine", "") or "")
                    same_context = (
                        (_normalize(site) in _normalize(self.last_target))
                        or (last_q and _normalize(site) == _normalize(last_eng))
                    )
                    if not same_context:
                        self.browser_controller.open_url(site, browser_name=browser_name)
                return self.browser_controller.click_result_link(idx, browser_name=browser_name)
            except Exception as exc:
                return ActionResult(
                    ok=False,
                    message=f"Uy, no pude abrir el enlace #{idx} ahora mismo.",
                    action="click_link",
                    details={"error": str(exc)},
                )

        if intent.kind == "browser_scroll":
            denied = self._check_permission("browser_navigation", intent.kind)
            if denied:
                return denied
            if self.browser_controller is None:
                return ActionResult(
                    ok=False,
                    message="Todavía no tengo conectado el controlador del navegador.",
                    action="browser_scroll",
                )
            direction = intent.target or "down"
            amount = intent.amount or "little"
            try:
                return self.browser_controller.scroll(direction=direction, amount=amount)
            except Exception as exc:
                return ActionResult(
                    ok=False,
                    message="Uy, no pude desplazar la página en este momento.",
                    action="browser_scroll",
                    details={"error": str(exc)},
                )

        if intent.kind == "open_chat":
            denied = self._check_permission("chat_and_messaging", intent.kind)
            if denied:
                return denied
            if self.ui_automation is None:
                return ActionResult(
                    ok=False,
                    message="Todavía no tengo conectado el módulo de automatización de chats.",
                    action="open_chat",
                )
            app_name = intent.app_context or self.last_chat_app
            if (app_name or "").strip().lower() in ("", "whatsapp") and self.browser_controller is not None:
                switch_fn = getattr(self.browser_controller, "switch_tab", None)
                if callable(switch_fn):
                    try:
                        switch_fn(tab_query="whatsapp")
                    except Exception:
                        pass
            try:
                return self.ui_automation.open_chat(intent.target, app_name=app_name)
            except Exception as exc:
                return ActionResult(
                    ok=False,
                    message=f"Uy, no pude entrar al chat {intent.target} ahora mismo.",
                    action="open_chat",
                    details={"error": str(exc)},
                )

        if intent.kind == "send_chat_message":
            denied = self._check_permission("chat_and_messaging", intent.kind)
            if denied:
                return denied
            if self.ui_automation is None:
                return ActionResult(
                    ok=False,
                    message="Todavía no tengo conectado el módulo de mensajes.",
                    action="send_chat_message",
                )
            app_name = intent.app_context or self.last_chat_app
            send_flag = bool(intent.extra.get("send", True))
            try:
                return self.ui_automation.send_chat_message(
                    intent.query,
                    app_name=app_name,
                    send=send_flag,
                    chat_name=intent.target,
                )
            except Exception as exc:
                return ActionResult(
                    ok=False,
                    message="Uy, no pude enviar ese mensaje ahora mismo.",
                    action="send_chat_message",
                    details={"error": str(exc)},
                )

        if intent.kind == "camera_action":
            denied = self._check_permission("camera_control", intent.kind)
            if denied:
                return denied
            if self.ui_automation is None:
                return ActionResult(
                    ok=False,
                    message="Todavía no tengo conectado el control de cámara.",
                    action="camera_action",
                )
            mode = intent.target or "open"
            try:
                return self.ui_automation.camera_action(mode=mode)
            except Exception as exc:
                return ActionResult(
                    ok=False,
                    message="Uy, no pude controlar la cámara en este momento.",
                    action="camera_action",
                    details={"error": str(exc)},
                )

        if intent.kind == "system_control":
            denied = self._check_permission("system_controls", intent.kind)
            if denied:
                return denied
            if self.system_controller is None:
                if intent.target in ("time", "date"):
                    return self._fallback_time_or_date(intent.target)
                return ActionResult(
                    ok=False,
                    message="Todavía no tengo conectado el controlador del sistema.",
                    action="system_control",
                )
            try:
                return self.system_controller.execute(intent.target, intent.query)
            except Exception as exc:
                return ActionResult(
                    ok=False,
                    message="Uy, no pude ejecutar ese control del sistema ahora mismo.",
                    action="system_control",
                    details={"error": str(exc)},
                )

        return self._handle_chat(intent)

    def _run_action_list(
        self, intents: list[Intent], ai_reply: str = "", ai_provider: str = ""
    ) -> ActionResult:
        results: list[ActionResult] = []
        for intent in intents:
            res = self._execute_intent(intent)
            self._update_context_from_result(intent, res)
            results.append(res)
            if not res.ok:
                return res

        if len(results) == 1:
            single = results[0]
            if ai_reply and single.ok:
                provider = ai_provider or self._get_ai_provider_name()
                return ActionResult(
                    ok=True,
                    message=ai_reply,
                    action=single.action,
                    details={**single.details, "provider": provider},
                )
            return single

        combined_msg = ai_reply or " ".join(r.message for r in results if r.message)
        details: dict[str, Any] = {
            "steps": [
                {"action": r.action, "ok": r.ok, "message": r.message}
                for r in results
            ]
        }
        if ai_provider:
            details["provider"] = ai_provider
        return ActionResult(
            ok=True,
            message=combined_msg,
            action="multi_action",
            details=details,
        )

    def _handle_chat(self, intent: Intent) -> ActionResult:
        name = self.config.assistant_name
        user_prompt = intent.query or intent.raw_text
        norm = _normalize(user_prompt)

        smalltalk = self._local_smalltalk(norm)
        if smalltalk is not None:
            return smalltalk

        # 1) API de IA en la nube (Groq, OpenRouter, Gemini o DeepSeek según configuración)
        ai_client = self._get_ai_client()
        ai_is_active = bool(
            ai_client is not None
            and (not hasattr(ai_client, "is_enabled") or ai_client.is_enabled())
        )
        if ai_is_active:
            provider_name = self._get_ai_provider_name(ai_client)
            ai_data = ai_client.interpret_or_reply(
                user_prompt,
                history=self.history,
                context_summary=self.get_context_summary(user_prompt),
            )
            if isinstance(ai_data, dict):
                ai_reply = str(ai_data.get("reply") or "").strip()
                raw_actions = ai_data.get("actions") or []
                action_intents = [
                    self._intent_from_ai_action(a, intent.raw_text, provider_name=provider_name)
                    for a in raw_actions
                    if isinstance(a, dict) and a.get("kind") and a.get("kind") != "chat"
                ]
                if action_intents:
                    return self._run_action_list(
                        action_intents, ai_reply=ai_reply, ai_provider=provider_name
                    )
                if ai_reply:
                    return ActionResult(
                        ok=True,
                        message=ai_reply,
                        action="chat",
                        details={"provider": provider_name},
                    )

        provider_name = self._get_ai_provider_name(ai_client)
        is_local = False
        if provider_name in AI_PROVIDERS:
            is_local = bool(get_ai_provider_info(provider_name).get("local", False))
        elif ai_client is not None and hasattr(ai_client, "is_local_provider"):
            try:
                raw_local = ai_client.is_local_provider()
                if isinstance(raw_local, bool):
                    is_local = raw_local
            except Exception:
                is_local = False

        # 2) Respaldo opcional a Gemini nativo si la IA está habilitada, no es local y existe GEMINI_API_KEY
        if self.config.ai_enabled and not is_local and provider_name != "gemini":
            gemini_reply = self._call_gemini(user_prompt)
            if gemini_reply:
                return ActionResult(
                    ok=True,
                    message=gemini_reply,
                    action="chat",
                    details={"provider": "gemini"},
                )

        # 3) Si la IA SÍ estaba habilitada pero no respondió bien, nunca decir que falta API
        if ai_is_active:
            err_detail = str(getattr(ai_client, "last_error", "") or "")
            if is_local:
                msg = (
                    "Mi IA local no pudo responder ahora. "
                    "Asegúrate de tener Ollama abierto o un modelo .gguf descargado en Ajustes "
                    "(no necesitas clave API) y volvemos a intentarlo."
                )
            else:
                msg = "Uy, la IA no me respondió bien esa vez. ¿Me lo repites?"
            return ActionResult(
                ok=True,
                message=msg,
                action="chat",
                details={
                    "provider": provider_name,
                    "error": err_detail,
                },
            )

        # 4) Sin API configurada: respuesta corta sin repetir la lista larga
        return ActionResult(
            ok=True,
            message="No tengo mi API de IA conectada.",
            action="chat",
            details={"provider": "local"},
        )

    def _maybe_auto_learn_correction(
        self, prev_failed_raw: str, intents: list[Intent], result: ActionResult
    ) -> ActionResult:
        if not prev_failed_raw or not result.ok or not intents:
            return result
        main_intent = intents[0]
        if not isinstance(main_intent.extra, dict) or not main_intent.extra.get("is_correction"):
            return result
        if main_intent.kind not in (
            "open_app",
            "open_folder",
            "open_url",
            "open_chat",
            "open_sidebar_app",
        ):
            return result

        _, prev_no_wake = self.strip_wake_word(prev_failed_raw)
        trigger_clean = _strip_polite_wrappers(prev_no_wake)
        correction_cmd = str(main_intent.extra.get("correction_text") or "").strip()
        if not trigger_clean or not correction_cmd:
            return result

        if (
            len(trigger_clean) <= 50
            and len(trigger_clean.split()) <= 6
            and len(correction_cmd) <= 60
            and normalize_memory_key(trigger_clean) != normalize_memory_key(correction_cmd)
        ):
            if self.memory_store.learn_phrase(trigger_clean, correction_cmd):
                return ActionResult(
                    ok=result.ok,
                    message=f"{result.message} (Aprendí que cuando digas «{trigger_clean}» quieres eso.)",
                    action=result.action,
                    details={
                        **(result.details or {}),
                        "auto_learned": {"trigger": trigger_clean, "command": correction_cmd},
                    },
                )
        return result

    def _execute_skill(self, skill: SkillItem) -> ActionResult:
        if self._skill_depth >= 2 or skill.slug in self._active_skill_slugs:
            return ActionResult(
                ok=False,
                message=f"Detuve la rutina «{skill.name}» para evitar un bucle infinito.",
                action="skill_recursion_blocked",
                details={"skill": skill.slug, "depth": self._skill_depth},
            )
        if not skill.steps:
            return ActionResult(
                ok=True,
                message=f"La rutina «{skill.name}» no tiene pasos configurados.",
                action="run_skill",
                details={"skill": skill.slug, "name": skill.name, "steps": []},
            )

        self._skill_depth += 1
        self._active_skill_slugs.append(skill.slug)
        step_results: list[dict[str, Any]] = []
        all_ok = True
        try:
            for step in skill.steps:
                res, _ = self._process_turn_text(step)
                step_results.append(
                    {"step": step, "ok": res.ok, "action": res.action, "message": res.message}
                )
                if not res.ok:
                    all_ok = False
                    break
        finally:
            self._skill_depth = max(0, self._skill_depth - 1)
            if self._active_skill_slugs and self._active_skill_slugs[-1] == skill.slug:
                self._active_skill_slugs.pop()

        messages = [str(item["message"]) for item in step_results if item["message"]]
        combined = " ".join(messages) if messages else f"Rutina «{skill.name}» completada."
        return ActionResult(
            ok=all_ok,
            message=combined,
            action="run_skill",
            details={"skill": skill.slug, "name": skill.name, "steps": step_results},
        )

    def _try_handle_automation(self, text: str) -> ActionResult | None:
        _, without_wake = self.strip_wake_word(text or "")
        cleaned = _strip_polite_wrappers(without_wake)
        if not cleaned:
            return None
        norm = _normalize(cleaned)

        if norm in {
            "resumen del dia",
            "dame mi resumen",
            "mi resumen",
            "resumen diario",
            "que tengo hoy",
            "que hay para hoy",
        }:
            summary = self.automation_hub.build_daily_summary()
            return ActionResult(
                ok=True,
                message=summary["spoken_text"],
                action="daily_summary",
                details=summary,
            )

        if norm in {
            "mis notas",
            "ver mis notas",
            "lista mis notas",
            "que notas tengo",
            "leer mis notas",
        }:
            notes = self.automation_hub.notes.list_notes()
            if not notes:
                return ActionResult(
                    ok=True,
                    message="No tienes notas rápidas guardadas todavía.",
                    action="list_notes",
                    details={"notes": []},
                )
            preview = "; ".join(str(n["text"]) for n in notes[:5])
            return ActionResult(
                ok=True,
                message=f"Tienes {len(notes)} nota(s): {preview}.",
                action="list_notes",
                details={"notes": notes},
            )

        note_match = re.match(
            r"^(?:anota|apunta|(?:guarda|a[nñ]ade|agrega)\s+(?:una\s+)?nota|nueva\s+nota)(?:\s*:\s*|\s+)(.+)$",
            cleaned,
            flags=re.IGNORECASE,
        )
        if note_match:
            note_text = note_match.group(1).strip()
            if note_text:
                note = self.automation_hub.notes.add_note(note_text)
                return ActionResult(
                    ok=True,
                    message=f"Listo, anotado: «{note['text']}».",
                    action="add_note",
                    details={"note": note},
                )

        if norm in {
            "lista mis skills",
            "mis skills",
            "que skills tengo",
            "lista mis rutinas",
            "mis rutinas",
            "que rutinas tengo",
        }:
            skills = [s for s in self.automation_hub.skills.list_skills() if s.enabled]
            if not skills:
                return ActionResult(
                    ok=True,
                    message="No tienes rutinas activas en este momento.",
                    action="list_skills",
                    details={"skills": []},
                )
            names = ", ".join(s.name for s in skills)
            return ActionResult(
                ok=True,
                message=f"Tienes {len(skills)} rutina(s) activa(s): {names}.",
                action="list_skills",
                details={"skills": [s.slug for s in skills]},
            )

        matched_skill = self.automation_hub.skills.match_skill(cleaned)
        if matched_skill is not None:
            return self._execute_skill(matched_skill)

        return None

    def _process_turn_text(self, text: str) -> tuple[ActionResult, list[Intent]]:
        if self.dictation_session.active:
            ok, msg = self.dictation_session.handle_utterance(text)
            action = "dictation_stop" if not self.dictation_session.active else "dictation_type"
            return (
                ActionResult(
                    ok=ok,
                    message=msg,
                    action=action,
                    details={"dictation_active": self.dictation_session.active},
                ),
                [Intent(kind="dictation_action", target=action, raw_text=text, confidence=1.0)],
            )
        auto_result = self._try_handle_automation(text)
        if auto_result is not None:
            return auto_result, [Intent(kind=auto_result.action, raw_text=text, confidence=1.0)]
        intents = self.parse_intents(text)
        if len(intents) == 1 and intents[0].kind == "chat":
            result = self._handle_chat(intents[0])
            if result.action == "chat":
                self._update_context_from_result(intents[0], result)
        else:
            result = self._run_action_list(intents)
        return result, intents

    def prepare_turn(self, text: str) -> tuple[ActionResult, Callable[[], None]]:
        """Ejecuta la orden y prepara el guardado para después de presentar el mensaje."""
        with self.memory_store.defer_changes() as changes:
            prev_failed = self.last_failed_text
            result, intents = self._process_turn_text(text)
            result = self._maybe_auto_learn_correction(prev_failed, intents, result)
            self._maybe_record_recurring_topic(intents, result)

        resolved_text = ""
        if intents and isinstance(intents[0].extra, dict):
            resolved_text = str(intents[0].extra.get("learned_command") or "")
        intent_kind = intents[0].kind if intents else "unknown"
        commit_lock = threading.Lock()
        committed = False

        def commit() -> None:
            nonlocal committed
            with commit_lock:
                if committed:
                    return
                committed = True
            self.memory_store.apply_changes(changes)
            self._record_turn(text, result.message)
            self.memory_store.log_turn(
                user_text=text,
                resolved_text=resolved_text or text,
                intent_kind=intent_kind,
                assistant_reply=result.message,
                ok=result.ok,
            )

        return result, commit

    def handle(self, text: str) -> ActionResult:
        """Procesa y guarda una orden cuando no hay una interfaz que presente el mensaje."""
        result, commit = self.prepare_turn(text)
        commit()
        return result
