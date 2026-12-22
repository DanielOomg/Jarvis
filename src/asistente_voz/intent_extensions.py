from __future__ import annotations

import inspect
import re
import unicodedata
from collections.abc import Callable
from typing import Any

from asistente_voz.models import ActionResult, Intent
from asistente_voz.updater import UpdateInfo, check_for_updates

EXTENDED_INTENT_KINDS: frozenset[str] = frozenset(
    {
        "screen_vision",
        "clipboard_action",
        "timer_action",
        "system_extra",
        "dictation_action",
        "app_update",
        "hud_toggle",
    }
)

EXTENDED_PERMISSION_LABELS: dict[str, str] = {
    "screen_vision": "ver y analizar tu pantalla",
    "system_controls": "usar controles del sistema",
    "web_search": "consultar servicios en internet",
}

_NUMBER_WORDS_ES: dict[str, int] = {
    "un": 1,
    "uno": 1,
    "una": 1,
    "dos": 2,
    "tres": 3,
    "cuatro": 4,
    "cinco": 5,
    "seis": 6,
    "siete": 7,
    "ocho": 8,
    "nueve": 9,
    "diez": 10,
    "once": 11,
    "doce": 12,
    "quince": 15,
    "veinte": 20,
    "veinticinco": 25,
    "treinta": 30,
    "cuarenta": 40,
    "cuarenta y cinco": 45,
    "cincuenta": 50,
    "sesenta": 60,
}

_LANGUAGE_MAP: dict[str, str] = {
    "ingles": "inglés",
    "english": "inglés",
    "espanol": "español",
    "castellano": "español",
    "spanish": "español",
    "frances": "francés",
    "french": "francés",
    "aleman": "alemán",
    "german": "alemán",
    "italiano": "italiano",
    "italian": "italiano",
    "portugues": "portugués",
    "portuguese": "portugués",
    "japones": "japonés",
    "chino": "chino",
    "coreano": "coreano",
    "ruso": "ruso",
}

_DEFAULT_BRIGHTNESS_STEP = 15


def _strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def _normalize(text: str) -> str:
    cleaned = _strip_accents(text.lower())
    cleaned = re.sub(r"[¡!¿?.,;()\"'`]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


_normalize_keep_colon_pct = _normalize


def _strip_politeness(norm: str) -> str:
    cleaned = re.sub(
        r"^(?:oye\s+|hola\s+|hey\s+|ei\s+)?(?:jarvis\s+)?(?:por\s+favor\s+|porfa\s+)?",
        "",
        norm,
    ).strip()
    cleaned = re.sub(r"\s+(?:por\s+favor|porfa)$", "", cleaned).strip()
    return cleaned


def _extract_raw_slice_after(raw_text: str, marker_regex: str) -> str:
    """Extrae la subcadena original (preservando mayúsculas/tildes) tras un patrón."""
    out_chars: list[str] = []
    idx_map: list[int] = []
    for orig_idx, ch in enumerate(raw_text):
        decomposed = unicodedata.normalize("NFD", ch.lower())
        for sub in decomposed:
            if unicodedata.category(sub) != "Mn":
                out_chars.append(sub)
                idx_map.append(orig_idx)
    norm_full = "".join(out_chars)
    match = re.search(marker_regex, norm_full)
    if not match or match.end() >= len(idx_map):
        return ""
    start_orig = idx_map[match.end()]
    return raw_text[start_orig:].strip(" .,;:!?¡¿\"'")


_DURATION_UNIT_RE = re.compile(
    r"\b(\d+|un|uno|una|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|once|doce|"
    r"quince|veinte|veinticinco|treinta|cuarenta|cincuenta|sesenta)\s*"
    r"(horas?|hrs?|h|minutos?|mins?|min|m|segundos?|segs?|seg|s)\b"
)


def _fallback_parse_duration_seconds(text: str) -> int | None:
    """Parser ligero de respaldo para duraciones en español si timers_pomodoro no está cargado."""
    norm = _normalize(text)
    if not norm:
        return None

    total = 0
    matched = False

    if re.search(r"\bmedia\s+hora\b", norm):
        total += 1800
        matched = True

    hour_half = re.search(r"\b(\d+|un|una|uno|dos|tres|cuatro)\s+horas?\s+y\s+media\b", norm)
    if hour_half:
        raw_val = hour_half.group(1)
        val = int(raw_val) if raw_val.isdigit() else _NUMBER_WORDS_ES.get(raw_val, 1)
        total += val * 3600 + 1800
        matched = True
        norm = norm[: hour_half.start()] + " " + norm[hour_half.end() :]

    for m in _DURATION_UNIT_RE.finditer(norm):
        raw_num, unit = m.group(1), m.group(2)
        num = int(raw_num) if raw_num.isdigit() else _NUMBER_WORDS_ES.get(raw_num, 0)
        if num <= 0:
            continue
        if unit.startswith("h"):
            total += num * 3600
        elif unit.startswith("m"):
            total += num * 60
        else:
            total += num
        matched = True

    return total if matched and total > 0 else None


def _parse_hhmm(raw_hour: str, raw_min: str | None = None, ampm: str = "") -> str | None:
    try:
        hour = int(raw_hour)
        minute = int(raw_min) if raw_min is not None else 0
    except (TypeError, ValueError):
        return None
    ampm_norm = _normalize(ampm)
    if ampm_norm in {"pm", "p m", "tarde", "noche", "de la tarde", "de la noche"} and hour < 12:
        hour += 12
    elif ampm_norm in {"am", "a m", "manana", "de la manana"} and hour == 12:
        hour = 0
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return f"{hour:02d}:{minute:02d}"


def _parse_hud_toggle(norm: str, raw_text: str) -> Intent | None:
    if re.search(
        r"\b(?:minimiza|minimizar|manda|mandar|envia|enviar|oculta|ocultar|esconde|esconder|ve)\b"
        r".*\b(?:bandeja|tray|icono\s+de\s+bandeja)\b",
        norm,
    ):
        return Intent(kind="hud_toggle", target="minimize_to_tray", raw_text=raw_text)

    if re.search(r"\b(?:mini\s*hud|minihud|hud\s+flotante|panel\s+flotante)\b", norm):
        if re.search(r"\b(?:oculta|ocultar|cierra|cerrar|esconde|esconder|quita|quitar|apaga|apagar|desactiva|desactivar)\b", norm):
            return Intent(kind="hud_toggle", target="hide_hud", raw_text=raw_text)
        if re.search(r"\b(?:abre|abrir|muestra|mostrar|activa|activar|enciende|encender|pon|poner)\b", norm):
            return Intent(kind="hud_toggle", target="show_hud", raw_text=raw_text)
        return Intent(kind="hud_toggle", target="toggle_hud", raw_text=raw_text)

    return None


def _parse_app_update(norm: str, raw_text: str) -> Intent | None:
    patterns = (
        r"\b(?:busca|buscar|comprueba|comprobar|revisa|revisar|verifica|verificar|checa|checar|chequea)\s+"
        r"(?:si\s+hay\s+)?actualizaciones?\b",
        r"\bhay\s+(?:una\s+)?(?:nueva\s+version|version\s+nueva|actualizacion|actualizaciones)\b",
        r"\b(?:actualiza|actualizar)\s+(?:a\s+)?jarvis\b",
        r"\bcomprobar\s+nueva\s+version\b",
    )
    for pat in patterns:
        if re.search(pat, norm):
            return Intent(kind="app_update", target="check", raw_text=raw_text)
    return None


def _parse_dictation_action(norm: str, raw_text: str) -> Intent | None:
    # Detener dictado
    if re.search(
        r"\b(?:termina|terminar|deten|detener|para|parar|sal|salir|desactiva|desactivar|apaga|apagar|finaliza|finalizar)"
        r"(?:\s+(?:el|del))?\s+(?:modo\s+)?dictado\b",
        norm,
    ):
        return Intent(kind="dictation_action", target="stop_dictation", raw_text=raw_text)

    # Iniciar modo dictado continuo
    if re.search(
        r"^(?:(?:activa|activar|inicia|iniciar|empieza|empezar|enciende|encender|pon|poner|abre|abrir)\s+(?:el\s+)?)?"
        r"modo\s+(?:de\s+)?dictado$",
        norm,
    ) or re.search(
        r"\b(?:activa|activar|inicia|iniciar|empieza|empezar|enciende|encender)\s+(?:el\s+)?(?:modo\s+)?dictado\b",
        norm,
    ):
        return Intent(kind="dictation_action", target="start_dictation", raw_text=raw_text)

    # Dictado puntual: "dicta hola cómo estás" / "díctame ..."
    if re.match(r"^(?:dicta|dictame|dictar)\s+\S+", norm):
        dictated = _extract_raw_slice_after(
            raw_text,
            r"(?:^|\b)(?:dicta|dictame|dictar)\s+",
        )
        if dictated:
            return Intent(
                kind="dictation_action",
                target="dictate_once",
                query=dictated,
                raw_text=raw_text,
            )

    return None


def _parse_clipboard_action(norm: str, raw_text: str) -> Intent | None:
    has_clipboard_ref = bool(
        re.search(
            r"\b(?:portapapeles|clipboard|tengo\s+copiado|lo\s+que\s+copiado|lo\s+que\s+copie|texto\s+copiado)\b",
            norm,
        )
    )
    if not has_clipboard_ref:
        return None

    replace = bool(re.search(r"\b(?:reemplaza|reemplazalo|sustituye|sobrescribe|guarda\s+en\s+el\s+portapapeles)\b", norm))

    # Traducir
    if re.search(r"\b(?:traduce|traducir|traduceme)\b", norm):
        lang = "inglés"
        lang_match = re.search(r"\b(?:al|a)\s+([a-z]+)\b", norm)
        if lang_match:
            candidate = lang_match.group(1)
            lang = _LANGUAGE_MAP.get(candidate, candidate)
        return Intent(
            kind="clipboard_action",
            target="translate",
            query=lang,
            raw_text=raw_text,
            extra={"mode": "translate", "target_lang": lang, "replace": replace},
        )

    # Resumir
    if re.search(r"\b(?:resume|resumir|resumeme|haz\s+un\s+resumen)\b", norm):
        return Intent(
            kind="clipboard_action",
            target="summarize",
            raw_text=raw_text,
            extra={"mode": "summarize", "replace": replace},
        )

    # Corregir / revisar
    if re.search(r"\b(?:corrige|corregir|corrigeme|revisa|revisar|mejora|mejorar|ortografia)\b", norm):
        return Intent(
            kind="clipboard_action",
            target="proofread",
            raw_text=raw_text,
            extra={"mode": "proofread", "replace": replace},
        )

    # Explicar
    if re.search(r"\b(?:explica|explicar|explicame)\b", norm):
        return Intent(
            kind="clipboard_action",
            target="explain",
            raw_text=raw_text,
            extra={"mode": "explain", "replace": replace},
        )

    # Leer / consultar
    if re.search(r"\b(?:lee|leer|leeme|que\s+tengo|que\s+hay|muestra|mostrar|dime|ver)\b", norm):
        return Intent(
            kind="clipboard_action",
            target="read",
            raw_text=raw_text,
            extra={"mode": "read"},
        )

    return None


def _parse_timer_action(norm: str, raw_text: str) -> Intent | None:
    # Pomodoro detener
    if re.search(
        r"\b(?:deten|detener|para|parar|cancela|cancelar|termina|terminar|apaga|apagar)\s+(?:el\s+)?pomodoro\b",
        norm,
    ):
        return Intent(kind="timer_action", target="stop_pomodoro", raw_text=raw_text)

    # Pomodoro iniciar
    if re.search(r"\b(?:inicia|iniciar|empieza|empezar|pon|poner|arranca|arrancar|activa|activar)?\s*(?:un\s+|el\s+)?pomodoro\b", norm) and not re.search(
        r"\b(?:cuanto|falta|queda|estado|lista)\b", norm
    ):
        work_min = 25
        break_min = 5
        cycles = 4
        m_work = re.search(r"\bde\s+(\d+)\s*(?:minutos?|mins?|m)\b", norm)
        if m_work:
            work_min = max(1, int(m_work.group(1)))
        m_break = re.search(r"\bdescanso\s+(?:de\s+)?(\d+)\b", norm)
        if m_break:
            break_min = max(1, int(m_break.group(1)))
        m_cycles = re.search(r"\b(\d+)\s+ciclos?\b", norm)
        if m_cycles:
            cycles = max(1, int(m_cycles.group(1)))
        return Intent(
            kind="timer_action",
            target="start_pomodoro",
            raw_text=raw_text,
            extra={"work_min": work_min, "break_min": break_min, "cycles": cycles},
        )

    # Consultar temporizadores / pomodoro
    if re.search(
        r"\b(?:cuanto\s+(?:falta|queda)|estado|lista|listar|que\s+temporizadores|ver\s+temporizadores|mis\s+temporizadores)\b"
        r".*\b(?:temporizador|temporizadores|timer|alarma|alarmas|pomodoro)\b",
        norm,
    ) or re.search(r"\b(?:temporizadores|alarmas)\s+activ[oa]s\b", norm):
        return Intent(kind="timer_action", target="list_timers", raw_text=raw_text)

    # Cancelar temporizador / alarma
    if re.search(
        r"\b(?:cancela|cancelar|borra|borrar|elimina|eliminar|quita|quitar|deten|detener|para|parar)\s+"
        r"(?:el\s+|la\s+|los\s+|las\s+|todos?\s+los\s+)?(?:temporizador(?:es)?|timer|alarma(?:s)?)\b",
        norm,
    ):
        label = ""
        m_lbl = re.search(r"\b(?:temporizador|timer|alarma)\s+(?:de|del|para)\s+(.+)$", norm)
        if m_lbl:
            label = m_lbl.group(1).strip()
        return Intent(kind="timer_action", target="cancel_timer", query=label, raw_text=raw_text)

    # Alarma a una hora concreta: "alarma a las 18:30", "pon una alarma a las 7:15 para despertar"
    alarm_match = re.search(
        r"\b(?:pon(?:me)?\s+(?:una\s+)?|crea\s+(?:una\s+)?|programa\s+(?:una\s+)?)?"
        r"(?:alarma|despertador)\s+(?:a\s+las?|para\s+las?)\s+(\d{1,2})(?::(\d{2}))?"
        r"(?:\s*(am|pm|de\s+la\s+manana|de\s+la\s+tarde|de\s+la\s+noche))?",
        norm,
    )
    if alarm_match:
        hhmm = _parse_hhmm(alarm_match.group(1), alarm_match.group(2), alarm_match.group(3) or "")
        if hhmm:
            rest = norm[alarm_match.end() :].strip()
            label = re.sub(r"^(?:para|de|que|con\s+etiqueta)\s+", "", rest).strip()
            return Intent(
                kind="timer_action",
                target="add_alarm",
                amount=hhmm,
                query=label,
                raw_text=raw_text,
            )

    # Temporizador / "avísame en X minutos que ..."
    timer_match = re.search(
        r"\b(?:pon(?:me)?\s+(?:un\s+)?|crea\s+(?:un\s+)?|inicia\s+(?:un\s+)?|configura\s+(?:un\s+)?)?"
        r"(?:temporizador|timer|cuenta\s+regresiva|cuenta\s+atras)\s+(?:de|por|en)\s+(.+)$",
        norm,
    )
    if timer_match:
        tail = timer_match.group(1).strip()
        label = ""
        dur_text = tail
        split_lbl = re.search(r"\s+(?:para|que|llamado|con\s+etiqueta)\s+(.+)$", tail)
        if split_lbl:
            dur_text = tail[: split_lbl.start()].strip()
            label = split_lbl.group(1).strip()
        return Intent(
            kind="timer_action",
            target="add_timer",
            amount=dur_text,
            query=label,
            raw_text=raw_text,
        )

    remind_match = re.search(
        r"\b(?:avisame|avisa|recuerdame|notificame)\s+en\s+(.+)$",
        norm,
    )
    if remind_match:
        tail = remind_match.group(1).strip()
        dur_part = tail
        label = ""
        split_lbl = re.search(
            r"((?:\d+|media|un|uno|una|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|quince|veinte|treinta|cuarenta|cincuenta|sesenta)"
            r"(?:\s+(?:horas?|hrs?|h|minutos?|mins?|min|m|segundos?|segs?|seg|s|y\s+media))+)\s+(?:que|para|de)?\s*(.+)?$",
            tail,
        )
        if split_lbl:
            dur_part = split_lbl.group(1).strip()
            label = (split_lbl.group(2) or "").strip()
        return Intent(
            kind="timer_action",
            target="add_timer",
            amount=dur_part,
            query=label,
            raw_text=raw_text,
        )

    return None


def _parse_system_extra(norm: str, raw_text: str) -> Intent | None:
    # Captura de pantalla (antes que screen_vision para evitar ambigüedad)
    if re.search(
        r"\b(?:toma|tomar|haz|hacer|saca|sacar|guarda|guardar)?\s*(?:una\s+|un\s+)?"
        r"(?:captura\s+de\s+pantalla|captura\s+pantalla|screenshot|pantallazo)\b",
        norm,
    ) or re.search(r"\b(?:toma|haz|saca)\s+una\s+captura\b", norm):
        return Intent(kind="system_extra", target="screenshot", raw_text=raw_text)

    # Brillo: establecer porcentaje concreto
    m_set_brightness = re.search(
        r"\b(?:pon|poner|ajusta|ajustar|establece|establecer|deja|dejar|cambia|cambiar)?\s*"
        r"(?:el\s+)?brillo\s+(?:al|a|en)\s+(\d{1,3})(?:\s*%|(?=\s|$))",
        norm,
    )
    if m_set_brightness:
        level = max(0, min(100, int(m_set_brightness.group(1))))
        return Intent(
            kind="system_extra",
            target="brightness_set",
            amount=str(level),
            raw_text=raw_text,
            extra={"level": level},
        )

    # Brillo: subir
    if re.search(r"\b(?:sube|subir|aumenta|aumentar|mas)\s+(?:el\s+)?brillo\b", norm):
        m_delta = re.search(r"\b(\d{1,3})\s*%?", norm)
        delta = max(1, min(100, int(m_delta.group(1)))) if m_delta else _DEFAULT_BRIGHTNESS_STEP
        return Intent(
            kind="system_extra",
            target="brightness_up",
            amount=str(delta),
            raw_text=raw_text,
            extra={"delta": delta},
        )

    # Brillo: bajar
    if re.search(r"\b(?:baja|bajar|disminuye|disminuir|reduce|reducir|menos)\s+(?:el\s+)?brillo\b", norm):
        m_delta = re.search(r"\b(\d{1,3})\s*%?", norm)
        delta = max(1, min(100, int(m_delta.group(1)))) if m_delta else _DEFAULT_BRIGHTNESS_STEP
        return Intent(
            kind="system_extra",
            target="brightness_down",
            amount=str(delta),
            raw_text=raw_text,
            extra={"delta": delta},
        )

    # Estado del PC / RAM / Batería / CPU / Disco
    if re.search(r"\b(?:cuanta\s+ram|uso\s+de\s+ram|memoria\s+ram|cuanta\s+memoria\s+(?:tengo|queda|libre))\b", norm):
        return Intent(kind="system_extra", target="pc_status", raw_text=raw_text, extra={"focus": "ram"})

    if re.search(r"\b(?:cuanta\s+bateria|nivel\s+de\s+bateria|como\s+esta\s+la\s+bateria|bateria\s+(?:queda|restante))\b", norm):
        return Intent(kind="system_extra", target="pc_status", raw_text=raw_text, extra={"focus": "battery"})

    if re.search(
        r"\b(?:estado\s+del\s+(?:pc|equipo|ordenador|computador|computadora|sistema)|"
        r"como\s+esta\s+el\s+(?:pc|equipo|ordenador)|rendimiento\s+del\s+(?:pc|equipo)|"
        r"uso\s+de\s+cpu|espacio\s+en\s+disco)\b",
        norm,
    ):
        return Intent(kind="system_extra", target="pc_status", raw_text=raw_text, extra={"focus": "all"})

    # Clima / Tiempo
    weather_city_pattern = (
        r"\b(?:que\s+)?(?:clima|tiempo)\s+(?:hace\s+|hay\s+)?en\s+"
    )
    if re.search(weather_city_pattern, norm):
        city = _extract_raw_slice_after(raw_text, r"(?:clima|tiempo)\s+(?:hace\s+|hay\s+)?en\s+")
        city = re.sub(r"\s+(?:hoy|ahora|por\s+favor|porfa)$", "", city, flags=re.IGNORECASE).strip(" .,;:!?¡¿")
        return Intent(kind="system_extra", target="weather", query=city, raw_text=raw_text)

    if re.search(
        r"\b(?:que\s+clima\s+hace|como\s+esta\s+el\s+clima|dime\s+el\s+clima|cual\s+es\s+el\s+clima|"
        r"que\s+tiempo\s+hace|como\s+esta\s+el\s+tiempo|pronostico\s+del\s+clima)\b",
        norm,
    ):
        return Intent(kind="system_extra", target="weather", query="", raw_text=raw_text)

    return None


_SCREEN_VISION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(?:mira|mirar|observa|observar|analiza|analizar|revisa|revisar|lee|leer|describe|describir)\s+(?:mi\s+|la\s+)?pantalla\b"),
    re.compile(r"\bque\s+(?:ves|hay|aparece|pasa|dice)\s+en\s+(?:mi\s+|la\s+)?pantalla\b"),
    re.compile(r"\b(?:que\s+es|explica|explicame|ayudame\s+con)\s+(?:este\s+|ese\s+|el\s+)?error\s+(?:en|de)\s+(?:mi\s+|la\s+)?pantalla\b"),
    re.compile(r"\b(?:resume|resumir|explica|explicar|describe|describir|analiza|analizar)\s+lo\s+que\s+estoy\s+viendo\b"),
    re.compile(r"\bque\s+estoy\s+viendo(?:\s+en\s+(?:mi\s+|la\s+)?pantalla)?\b"),
)


def _parse_screen_vision(norm: str, raw_text: str) -> Intent | None:
    for pat in _SCREEN_VISION_PATTERNS:
        if pat.search(norm):
            mode = "analyze"
            if re.search(r"\b(?:resume|resumir)\b", norm):
                mode = "summarize"
            elif re.search(r"\berror\b", norm):
                mode = "error"
            return Intent(
                kind="screen_vision",
                target=mode,
                query=raw_text.strip(),
                raw_text=raw_text,
                extra={"mode": mode},
            )
    return None


def parse_extended_intent(text: str) -> Intent | None:
    """Interpreta comandos naturales en español para las capacidades extendidas de Jarvis."""
    if not text or not isinstance(text, str) or not text.strip():
        return None

    norm = _strip_politeness(_normalize_keep_colon_pct(text))
    if not norm:
        return None

    # El orden evita colisiones (p. ej. "captura de pantalla" antes de "screen_vision")
    for parser in (
        _parse_hud_toggle,
        _parse_app_update,
        _parse_dictation_action,
        _parse_clipboard_action,
        _parse_timer_action,
        _parse_system_extra,
        _parse_screen_vision,
    ):
        intent = parser(norm, text)
        if intent is not None:
            return intent

    return None


class ExtendedCommandRouter:
    """Despachador modular para ejecutar intenciones extendidas con control de permisos."""

    def __init__(
        self,
        screen_vision_fn: Callable[..., Any] | None = None,
        clipboard_assistant: Any | None = None,
        timer_manager: Any | None = None,
        dictation_session: Any | None = None,
        updater_fn: Callable[..., Any] | None = None,
        hud_callback: Callable[[str], Any] | None = None,
        ai_text_callback: Callable[[str], str] | None = None,
        config: Any | None = None,
        *,
        system_extras_module: Any | None = None,
        type_text_fn: Callable[..., tuple[bool, str]] | None = None,
    ) -> None:
        self.screen_vision_fn = screen_vision_fn
        self.clipboard_assistant = clipboard_assistant
        self.timer_manager = timer_manager
        self.dictation_session = dictation_session
        self.updater_fn = updater_fn
        self.hud_callback = hud_callback
        self.ai_text_callback = ai_text_callback
        self.config = config
        self._system_extras_module = system_extras_module
        self._type_text_fn = type_text_fn

    def can_handle(self, intent: Intent | None) -> bool:
        return intent is not None and intent.kind in EXTENDED_INTENT_KINDS

    def handle_text(self, text: str) -> ActionResult | None:
        intent = parse_extended_intent(text)
        if intent is None:
            return None
        return self.execute(intent)

    def _is_permission_allowed(self, permission: str, default: bool = True) -> bool:
        if self.config is None:
            return True
        if isinstance(self.config, dict):
            perms = self.config.get("permissions")
        else:
            perms = getattr(self.config, "permissions", None)
        if not isinstance(perms, dict):
            return default
        if permission in perms:
            return bool(perms[permission])
        return default

    def _deny_permission(self, permission: str, action: str) -> ActionResult:
        label = EXTENDED_PERMISSION_LABELS.get(permission, permission)
        return ActionResult(
            ok=False,
            message=f"No tengo permiso para {label}. Activa el permiso '{permission}' en la configuración de Jarvis.",
            action=action,
            details={"permission_denied": permission},
        )

    def _get_system_extras(self) -> Any | None:
        if self._system_extras_module is not None:
            return self._system_extras_module
        try:
            from asistente_voz import system_extras

            return system_extras
        except ImportError:
            return None

    def _get_clipboard_assistant(self) -> Any | None:
        if self.clipboard_assistant is not None:
            return self.clipboard_assistant
        try:
            from asistente_voz.clipboard_tools import ClipboardAssistant

            self.clipboard_assistant = ClipboardAssistant()
            return self.clipboard_assistant
        except ImportError:
            return None

    def _parse_duration_seconds(self, text: str) -> int | None:
        try:
            from asistente_voz.timers_pomodoro import parse_spanish_duration

            seconds = parse_spanish_duration(text)
            if seconds is not None:
                return seconds
        except ImportError:
            pass
        return _fallback_parse_duration_seconds(text)

    def execute(self, intent: Intent) -> ActionResult:
        handlers: dict[str, Callable[[Intent], ActionResult]] = {
            "screen_vision": self._handle_screen_vision,
            "clipboard_action": self._handle_clipboard_action,
            "timer_action": self._handle_timer_action,
            "system_extra": self._handle_system_extra,
            "dictation_action": self._handle_dictation_action,
            "app_update": self._handle_app_update,
            "hud_toggle": self._handle_hud_toggle,
        }
        handler = handlers.get(intent.kind)
        if handler is None:
            return ActionResult(
                ok=False,
                message=f"Intención extendida no soportada: {intent.kind}.",
                action=intent.kind,
            )
        return handler(intent)

    def _handle_screen_vision(self, intent: Intent) -> ActionResult:
        # screen_vision es opt-in cuando hay configuración explícita
        if not self._is_permission_allowed("screen_vision", default=False):
            return self._deny_permission("screen_vision", "screen_vision")

        vision_fn = self.screen_vision_fn
        if vision_fn is None:
            try:
                from asistente_voz.screen_vision import analyze_screen

                vision_fn = analyze_screen
            except ImportError:
                return ActionResult(
                    ok=False,
                    message="La visión de pantalla no está disponible en esta instalación.",
                    action="screen_vision",
                )

        prompt = intent.query or intent.raw_text or "Describe brevemente qué ves en la pantalla."
        result = self._call_vision_fn(vision_fn, prompt)

        if isinstance(result, ActionResult):
            return result
        if isinstance(result, tuple) and len(result) >= 2:
            return ActionResult(ok=bool(result[0]), message=str(result[1]), action="screen_vision")
        return ActionResult(ok=True, message=str(result), action="screen_vision")

    def _call_vision_fn(self, vision_fn: Callable[..., Any], prompt: str) -> Any:
        try:
            sig = inspect.signature(vision_fn)
            params = [
                p
                for p in sig.parameters.values()
                if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
            ]
            has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in sig.parameters.values())
            if len(params) >= 2 or (has_varargs and self.config is not None):
                return vision_fn(self.config, prompt)
            return vision_fn(prompt)
        except (TypeError, ValueError):
            return vision_fn(prompt)

    def _handle_clipboard_action(self, intent: Intent) -> ActionResult:
        assistant = self._get_clipboard_assistant()
        if assistant is None:
            return ActionResult(
                ok=False,
                message="Las herramientas de portapapeles no están disponibles.",
                action="clipboard_action",
            )

        mode = intent.target or str(intent.extra.get("mode") or "read")
        if mode == "read":
            res = assistant.read_clipboard()
            if isinstance(res, tuple) and len(res) >= 2:
                return ActionResult(ok=bool(res[0]), message=str(res[1]), action="clipboard_read")
            text = str(res or "").strip()
            if not text:
                return ActionResult(ok=False, message="El portapapeles está vacío.", action="clipboard_read")
            return ActionResult(ok=True, message=text, action="clipboard_read")

        if self.ai_text_callback is None:
            return ActionResult(
                ok=False,
                message="Necesito un modelo de IA configurado para procesar el portapapeles.",
                action=f"clipboard_{mode}",
            )

        target_lang = str(intent.query or intent.extra.get("target_lang") or "inglés")
        replace = bool(intent.extra.get("replace", False))
        res = assistant.transform_clipboard(
            mode,
            self.ai_text_callback,
            target_lang=target_lang,
            replace=replace,
        )
        if isinstance(res, tuple) and len(res) >= 2:
            return ActionResult(
                ok=bool(res[0]),
                message=str(res[1]),
                action=f"clipboard_{mode}",
                details={"mode": mode, "target_lang": target_lang, "replace": replace},
            )
        return ActionResult(ok=True, message=str(res), action=f"clipboard_{mode}")

    def _handle_timer_action(self, intent: Intent) -> ActionResult:
        manager = self.timer_manager
        if manager is None:
            return ActionResult(
                ok=False,
                message="El gestor de temporizadores y Pomodoro no está disponible.",
                action="timer_action",
            )

        target = intent.target
        if target == "add_timer":
            seconds = self._parse_duration_seconds(intent.amount or intent.raw_text)
            if not seconds or seconds <= 0:
                return ActionResult(
                    ok=False,
                    message="No pude entender la duración del temporizador. Indica por ejemplo '15 minutos' o '30 segundos'.",
                    action="timer_add",
                )
            msg = str(manager.add_timer(seconds, label=intent.query))
            return ActionResult(
                ok=True,
                message=msg,
                action="timer_add",
                details={"seconds": seconds, "label": intent.query},
            )

        if target == "add_alarm":
            if not intent.amount:
                return ActionResult(
                    ok=False,
                    message="Indica una hora válida para la alarma, por ejemplo '18:30'.",
                    action="alarm_add",
                )
            msg = str(manager.add_alarm(intent.amount, label=intent.query))
            return ActionResult(
                ok=True,
                message=msg,
                action="alarm_add",
                details={"time": intent.amount, "label": intent.query},
            )

        if target == "start_pomodoro":
            work_min = int(intent.extra.get("work_min", 25))
            break_min = int(intent.extra.get("break_min", 5))
            cycles = int(intent.extra.get("cycles", 4))
            msg = str(manager.start_pomodoro(work_min=work_min, break_min=break_min, cycles=cycles))
            return ActionResult(
                ok=True,
                message=msg,
                action="pomodoro_start",
                details={"work_min": work_min, "break_min": break_min, "cycles": cycles},
            )

        if target == "stop_pomodoro":
            msg = str(manager.stop_pomodoro())
            return ActionResult(ok=True, message=msg, action="pomodoro_stop")

        if target == "list_timers":
            msg = str(manager.format_active_spanish())
            return ActionResult(ok=True, message=msg, action="timer_list")

        if target == "cancel_timer":
            msg = str(manager.cancel_timer(intent.query))
            return ActionResult(ok=True, message=msg, action="timer_cancel")

        return ActionResult(ok=False, message="Acción de temporizador no reconocida.", action="timer_action")

    def _handle_system_extra(self, intent: Intent) -> ActionResult:
        target = intent.target
        if target == "weather":
            if not self._is_permission_allowed("web_search", default=True):
                return self._deny_permission("web_search", "system_weather")
        else:
            if not self._is_permission_allowed("system_controls", default=True):
                return self._deny_permission("system_controls", f"system_{target}")

        extras = self._get_system_extras()
        if extras is None:
            return ActionResult(
                ok=False,
                message="El módulo de controles extra del sistema no está disponible.",
                action=f"system_{target}",
            )

        if target == "brightness_up":
            delta = int(intent.extra.get("delta", _DEFAULT_BRIGHTNESS_STEP))
            ok, msg = extras.adjust_brightness(delta)
            return ActionResult(ok=bool(ok), message=str(msg), action="brightness_up", details={"delta": delta})

        if target == "brightness_down":
            delta = int(intent.extra.get("delta", _DEFAULT_BRIGHTNESS_STEP))
            ok, msg = extras.adjust_brightness(-abs(delta))
            return ActionResult(ok=bool(ok), message=str(msg), action="brightness_down", details={"delta": -abs(delta)})

        if target == "brightness_set":
            level = int(intent.extra.get("level", int(intent.amount or "50")))
            ok, msg = extras.set_brightness(level)
            return ActionResult(ok=bool(ok), message=str(msg), action="brightness_set", details={"level": level})

        if target == "screenshot":
            res = extras.take_screenshot()
            if isinstance(res, tuple) and len(res) >= 3:
                ok, msg, saved_path = res[0], res[1], res[2]
                details = {"path": str(saved_path)} if saved_path else {}
                return ActionResult(ok=bool(ok), message=str(msg), action="screenshot", details=details)
            ok, msg = res[0], res[1]
            return ActionResult(ok=bool(ok), message=str(msg), action="screenshot")

        if target == "pc_status":
            msg = str(extras.format_pc_status_spanish())
            return ActionResult(
                ok=True,
                message=msg,
                action="pc_status",
                details={"focus": intent.extra.get("focus", "all")},
            )

        if target == "weather":
            ok, msg = extras.get_weather(intent.query)
            return ActionResult(
                ok=bool(ok),
                message=str(msg),
                action="weather",
                details={"city": intent.query},
            )

        return ActionResult(ok=False, message="Control del sistema no reconocido.", action="system_extra")

    def _handle_dictation_action(self, intent: Intent) -> ActionResult:
        if not self._is_permission_allowed("system_controls", default=True):
            return self._deny_permission("system_controls", "dictation_action")

        target = intent.target
        if target == "start_dictation":
            if self.dictation_session is None:
                return ActionResult(
                    ok=False,
                    message="El modo dictado no está disponible.",
                    action="dictation_start",
                )
            res = self.dictation_session.start()
            msg = str(res) if res else "Modo dictado activado. Di 'terminar dictado' cuando quieras salir."
            return ActionResult(ok=True, message=msg, action="dictation_start")

        if target == "stop_dictation":
            if self.dictation_session is None:
                return ActionResult(
                    ok=False,
                    message="El modo dictado no está activo.",
                    action="dictation_stop",
                )
            res = self.dictation_session.stop()
            msg = str(res) if res else "Modo dictado desactivado."
            return ActionResult(ok=True, message=msg, action="dictation_stop")

        if target == "dictate_once":
            type_fn = self._type_text_fn
            if type_fn is None:
                try:
                    from asistente_voz.dictation_mode import type_text_into_active_window

                    type_fn = type_text_into_active_window
                except ImportError:
                    return ActionResult(
                        ok=False,
                        message="El módulo de dictado no está disponible.",
                        action="dictation_type",
                    )
            ok, msg = type_fn(intent.query)
            return ActionResult(
                ok=bool(ok),
                message=str(msg),
                action="dictation_type",
                details={"text": intent.query},
            )

        return ActionResult(ok=False, message="Acción de dictado no reconocida.", action="dictation_action")

    def _handle_app_update(self, intent: Intent) -> ActionResult:
        if not self._is_permission_allowed("web_search", default=True):
            return self._deny_permission("web_search", "app_update")

        fn = self.updater_fn or check_for_updates
        result = fn()

        if isinstance(result, ActionResult):
            return result
        if isinstance(result, UpdateInfo):
            if result.error:
                return ActionResult(
                    ok=False,
                    message=f"No pude comprobar actualizaciones: {result.error}",
                    action="app_update",
                    details={"error": result.error, "release_url": result.release_url},
                )
            if result.has_update:
                msg = (
                    f"Hay una nueva versión disponible: Jarvis {result.latest_version} "
                    f"(actualmente usas {result.current_version})."
                )
            else:
                msg = f"Jarvis está actualizado en la versión {result.current_version}."
            return ActionResult(
                ok=True,
                message=msg,
                action="app_update",
                details={
                    "has_update": result.has_update,
                    "current_version": result.current_version,
                    "latest_version": result.latest_version,
                    "release_url": result.release_url,
                    "download_url": result.download_url,
                    "asset_name": result.asset_name,
                    "release_notes": result.release_notes,
                },
            )
        return ActionResult(ok=True, message=str(result), action="app_update")

    def _handle_hud_toggle(self, intent: Intent) -> ActionResult:
        if self.hud_callback is None:
            return ActionResult(
                ok=False,
                message="El control del Mini-HUD y bandeja no está conectado.",
                action=intent.target or "hud_toggle",
            )

        res = self.hud_callback(intent.target)
        if isinstance(res, ActionResult):
            return res
        if isinstance(res, tuple) and len(res) >= 2:
            return ActionResult(ok=bool(res[0]), message=str(res[1]), action=intent.target)
        if isinstance(res, str) and res.strip():
            return ActionResult(ok=True, message=res.strip(), action=intent.target)

        default_messages = {
            "show_hud": "Mini-HUD abierto.",
            "hide_hud": "Mini-HUD ocultado.",
            "toggle_hud": "Estado del Mini-HUD alternado.",
            "minimize_to_tray": "Jarvis minimizado a la bandeja del sistema.",
        }
        return ActionResult(
            ok=True,
            message=default_messages.get(intent.target, "Acción de interfaz ejecutada."),
            action=intent.target or "hud_toggle",
        )
