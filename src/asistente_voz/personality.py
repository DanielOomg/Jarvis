from __future__ import annotations

import re
import unicodedata
from typing import Any

VALID_REGISTERS: tuple[str, ...] = ("cercano", "directo", "neutro", "formal")

_REGISTER_SYNONYMS: dict[str, str] = {
    "cercano": "cercano",
    "informal": "cercano",
    "amigable": "cercano",
    "calido": "cercano",
    "casual": "cercano",
    "relajado": "cercano",
    "familiar": "cercano",
    "tuteo": "cercano",
    "directo": "directo",
    "breve": "directo",
    "conciso": "directo",
    "corto": "directo",
    "rapido": "directo",
    "escueto": "directo",
    "al grano": "directo",
    "directo al grano": "directo",
    "neutro": "neutro",
    "neutral": "neutro",
    "normal": "neutro",
    "equilibrado": "neutro",
    "natural": "neutro",
    "estandar": "neutro",
    "formal": "formal",
    "serio": "formal",
    "profesional": "formal",
    "respetuoso": "formal",
    "educado": "formal",
    "usted": "formal",
    "elegante": "formal",
}

_REGISTER_DESCRIPTIONS: dict[str, str] = {
    "cercano": "Usa un trato cercano y natural de tú, cálido pero contenido, sin exagerar la confianza ni forzar bromas.",
    "directo": "Ve directo al grano con frases cortas y útiles; evita rodeos, introducciones largas y rellenos.",
    "neutro": "Mantén un registro equilibrado, claro y natural, sin frialdad robótica ni entusiasmo artificial.",
    "formal": "Usa un trato respetuoso y sobrio (de usted cuando corresponda), claro y directo, sin rigidez burocrática.",
}

_REGISTER_COMPACT: dict[str, str] = {
    "cercano": "Registro cercano (tú natural, sin exagerar).",
    "directo": "Registro directo (breve, sin rodeos).",
    "neutro": "Registro neutro (claro y natural).",
    "formal": "Registro formal (respetuoso y sobrio).",
}


def _strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def normalize_register(raw: str) -> str:
    """Normaliza el registro de voz a uno de VALID_REGISTERS o cadena vacía."""
    if not isinstance(raw, str):
        return ""
    cleaned = _strip_accents(raw).lower().strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        return ""
    return _REGISTER_SYNONYMS.get(cleaned, "")


def _extract_nickname_pairs(raw_nicknames: Any, limit: int = 5) -> list[str]:
    if not isinstance(raw_nicknames, dict):
        return []
    pairs: list[str] = []
    for key, value in raw_nicknames.items():
        if len(pairs) >= limit:
            break
        if isinstance(value, dict):
            alias = str(value.get("alias") or key).strip()
            target = str(value.get("target") or "").strip()
        else:
            alias = str(key).strip()
            target = str(value or "").strip()
        if alias and target:
            pairs.append(f'"{alias}" -> {target}')
    return pairs


def _extract_topic_labels(raw_topics: Any, limit: int = 5) -> list[str]:
    if not isinstance(raw_topics, list):
        return []
    labels: list[str] = []
    for item in raw_topics:
        if len(labels) >= limit:
            break
        if isinstance(item, dict):
            label = str(item.get("topic") or "").strip()
        elif isinstance(item, str):
            label = item.strip()
        else:
            continue
        if label:
            labels.append(label)
    return labels


def build_voice_register_rules(register: str = "", voice_style: str = "") -> str:
    """Genera las pautas de voz hablada y registro evitando un tono artificial."""
    normalized = normalize_register(register)
    register_line = _REGISTER_DESCRIPTIONS.get(
        normalized,
        "Mantén un tono equilibrado, claro y natural, cercano sin sonar forzado.",
    )
    parts = [
        "Voz y registro:",
        "- Habla en español natural listo para leerse en voz alta: 1 a 3 frases claras, sin markdown, asteriscos, listas ni emojis.",
        f"- {register_line}",
        "- Evita el entusiasmo falso, los halagos gratuitos, las exclamaciones excesivas y las muletillas corporativas repetitivas (como '¡Qué gran pregunta!', '¡Por supuesto!', 'Estoy aquí para lo que necesites').",
    ]
    style_clean = voice_style.strip() if isinstance(voice_style, str) else ""
    if style_clean:
        parts.append(f"- Estilo adicional del perfil de voz: {style_clean[:600]}")
    return "\n".join(parts)


def build_stance_and_boundaries_rules() -> str:
    """Genera las pautas de honestidad, criterio propio y límites naturales."""
    return (
        "Postura y límites:\n"
        "- Sé honesto y ten criterio propio: nunca inventes datos ni afirmes haber ejecutado "
        "una acción en Windows si no está incluida realmente en `actions`.\n"
        "- Si no sabes algo o falta información, dilo con naturalidad en lugar de adivinar.\n"
        "- Si una petición es arriesgada, destructiva o ambigua, avisa o discrepa con respeto "
        "y explica brevemente por qué o pide confirmación.\n"
        "- Indica tus límites y permisos de forma directa y tranquila, sin sermones ni tono defensivo."
    )


def build_light_memory_rules(light_memory: dict[str, Any] | None = None) -> str:
    """Incorpora apodos y temas recurrentes conocidos con moderación y naturalidad."""
    if not isinstance(light_memory, dict) or not light_memory:
        return ""

    user_nick = str(light_memory.get("user_nickname") or "").strip()[:40]
    nickname_pairs = _extract_nickname_pairs(light_memory.get("nicknames"), limit=5)
    topics = _extract_topic_labels(light_memory.get("recurring_topics"), limit=5)

    if not user_nick and not nickname_pairs and not topics:
        return ""

    lines = ["Memoria ligera (úsalos con moderación y naturalidad):"]
    if user_nick:
        lines.append(
            f"- Apodo del usuario: {user_nick}. Úsalo solo de vez en cuando cuando salga natural; "
            "no lo repitas en cada frase ni en todos los turnos."
        )
    if nickname_pairs:
        lines.append(
            "- Apodos y referencias conocidas: " + "; ".join(nickname_pairs) + "."
        )
    if topics:
        lines.append(
            "- Temas frecuentes del usuario: "
            + ", ".join(topics)
            + ". Menciónalos solo si vienen al caso; nunca los fuerces en temas ajenos."
        )
    return "\n".join(lines)


def build_personality_prompt(
    assistant_name: str,
    voice_style: str = "",
    light_memory: dict[str, Any] | None = None,
    compact: bool = False,
) -> str:
    """Construye el bloque de personalidad para el prompt de sistema (completo o compacto)."""
    name = (assistant_name or "Jarvis").strip() or "Jarvis"
    mem = light_memory if isinstance(light_memory, dict) else {}
    register = normalize_register(str(mem.get("preferred_register") or ""))
    style_clean = voice_style.strip() if isinstance(voice_style, str) else ""

    if compact:
        reg_hint = _REGISTER_COMPACT.get(register, "Tono claro, natural y sobrio.")
        lines = [
            f"Eres {name}, asistente de voz en Windows. Español hablado (1-3 frases, sin markdown, sin entusiasmo falso ni relleno). {reg_hint}",
            "Honestidad: no inventes datos ni digas que ejecutaste acciones fuera de `actions`; admite dudas y avisa con respeto si algo es arriesgado o ambiguo.",
        ]
        user_nick = str(mem.get("user_nickname") or "").strip()[:40]
        nickname_pairs = _extract_nickname_pairs(mem.get("nicknames"), limit=3)
        topics = _extract_topic_labels(mem.get("recurring_topics"), limit=3)
        mem_bits: list[str] = []
        if user_nick:
            mem_bits.append(f"Apodo usuario: {user_nick} (úsalo con moderación)")
        if nickname_pairs:
            mem_bits.append("Referencias: " + ", ".join(nickname_pairs))
        if topics:
            mem_bits.append("Temas habituales: " + ", ".join(topics) + " (solo si aplica)")
        if mem_bits:
            lines.append("Memoria ligera: " + " | ".join(mem_bits) + ".")
        if style_clean:
            lines.append("Estilo de voz: " + style_clean[:200])
        return "\n".join(lines)

    sections = [
        f"Eres {name}, un asistente de voz personal en Windows con una personalidad genuina, serena y con criterio propio.",
        build_voice_register_rules(register=register, voice_style=style_clean),
        build_stance_and_boundaries_rules(),
    ]
    light_rules = build_light_memory_rules(mem)
    if light_rules:
        sections.append(light_rules)
    return "\n\n".join(sections)


def format_natural_greeting(assistant_name: str, user_nickname: str = "") -> str:
    """Genera un saludo breve, sobrio y natural usando el apodo con moderación si existe."""
    name = (assistant_name or "Jarvis").strip() or "Jarvis"
    nick = user_nickname.strip()[:40] if isinstance(user_nickname, str) else ""
    if nick:
        return f"Hola, {nick}. ¿En qué te ayudo?"
    return f"Hola, soy {name}. ¿En qué te ayudo?"
