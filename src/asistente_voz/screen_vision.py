from __future__ import annotations

import base64
import ctypes
import io
import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any

from asistente_voz.config import AI_PROVIDERS, AssistantConfig, get_ai_provider_info, normalize_ai_model

DEFAULT_VISION_PROMPT = "Describe brevemente qué aparece en la pantalla y qué es lo más relevante."
_VISION_SYSTEM_PROMPT = (
    "Eres un asistente de voz en español. Analiza la captura de pantalla del usuario y "
    "responde en español de forma clara, concisa y natural, sin usar formato markdown innecesario."
)

_NON_VISION_PROVIDERS = frozenset({"deepseek"})

_VISION_ERROR_HINTS = (
    "vision",
    "image",
    "imagen",
    "multimodal",
    "image_url",
    "inline_data",
    "unsupported",
    "not support",
    "does not support",
)


class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


def get_active_window_bbox() -> tuple[int, int, int, int] | None:
    """Devuelve (left, top, right, bottom) de la ventana activa en Windows, o None si no está disponible."""
    if sys.platform != "win32":
        return None
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return None
    try:
        user32 = windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None
        rect = _RECT()
        ok = user32.GetWindowRect(hwnd, ctypes.byref(rect))
        if not ok:
            return None
        if rect.right <= rect.left or rect.bottom <= rect.top:
            return None
        return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
    except Exception:
        return None


def _detect_mime_type(image_b64: str, fallback: str = "image/jpeg") -> str:
    """Detecta el tipo MIME a partir del encabezado base64 de la imagen."""
    cleaned = (image_b64 or "").strip()
    if cleaned.startswith("iVBORw0KGgo"):
        return "image/png"
    if cleaned.startswith("/9j/"):
        return "image/jpeg"
    if cleaned.startswith("R0lGOD"):
        return "image/gif"
    if cleaned.startswith("UklGR"):
        return "image/webp"
    return fallback


def capture_screen_base64(
    *,
    max_width: int = 1280,
    fmt: str = "JPEG",
    quality: int = 85,
    active_window: bool = False,
) -> str:
    """Captura la pantalla (o la ventana activa), redimensiona y devuelve la imagen en base64."""
    from PIL import Image, ImageGrab

    bbox: tuple[int, int, int, int] | None = None
    if active_window:
        bbox = get_active_window_bbox()

    if bbox is not None:
        try:
            image = ImageGrab.grab(bbox=bbox)
        except Exception:
            image = ImageGrab.grab()
    else:
        image = ImageGrab.grab()

    width, height = image.size
    if max_width > 0 and width > max_width and height > 0:
        ratio = max_width / float(width)
        new_height = max(1, int(round(height * ratio)))
        resampling = getattr(Image, "Resampling", Image)
        resample_filter = getattr(resampling, "LANCZOS", getattr(Image, "LANCZOS", 1))
        image = image.resize((max_width, new_height), resample_filter)

    fmt_upper = (fmt or "JPEG").strip().upper()
    if fmt_upper == "JPG":
        fmt_upper = "JPEG"
    if fmt_upper not in ("JPEG", "PNG"):
        fmt_upper = "JPEG"

    if fmt_upper == "JPEG" and image.mode not in ("RGB", "L"):
        image = image.convert("RGB")

    buf = io.BytesIO()
    save_kwargs: dict[str, Any] = {"format": fmt_upper}
    if fmt_upper == "JPEG":
        save_kwargs["quality"] = max(10, min(95, int(quality)))
        save_kwargs["optimize"] = True
    image.save(buf, **save_kwargs)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def capture_active_window_base64(
    *,
    max_width: int = 1280,
    fmt: str = "JPEG",
    quality: int = 85,
) -> str:
    """Captura únicamente la ventana activa (con respaldo a pantalla completa) en base64."""
    return capture_screen_base64(
        max_width=max_width,
        fmt=fmt,
        quality=quality,
        active_window=True,
    )


def _resolve_provider(config: AssistantConfig) -> str:
    raw = getattr(config, "ai_provider", "groq")
    key = raw.strip().lower() if isinstance(raw, str) else ""
    return key if key in AI_PROVIDERS else "groq"


def _resolve_base_url(config: AssistantConfig, provider: str) -> str:
    info = get_ai_provider_info(provider)
    own_default = str(info["base_url"]).rstrip("/")
    other_defaults = {
        str(p_info["base_url"]).rstrip("/")
        for p_id, p_info in AI_PROVIDERS.items()
        if p_id != provider and str(p_info["base_url"]).rstrip("/") != own_default
    }
    configured = (getattr(config, "ai_base_url", "") or "").strip()
    if configured and configured.rstrip("/") not in other_defaults:
        return configured.rstrip("/")
    if provider == "deepseek":
        legacy_url = (getattr(config, "deepseek_base_url", "") or "").strip()
        if legacy_url:
            return legacy_url.rstrip("/")
    return own_default


def _resolve_model(config: AssistantConfig, provider: str) -> str:
    info = get_ai_provider_info(provider)
    own_models = set(info["models"])
    excluded_providers = {"local", "ollama", "local_server"} if provider == "local" else {provider}
    other_models = {
        model
        for p_id, p_info in AI_PROVIDERS.items()
        if p_id not in excluded_providers
        for model in p_info["models"]
    }
    configured = (getattr(config, "ai_model", "") or "").strip()
    if configured and (configured in own_models or configured not in other_models):
        return normalize_ai_model(provider, configured)
    if provider == "deepseek":
        legacy_model = (getattr(config, "deepseek_model", "") or "").strip()
        if legacy_model:
            return legacy_model
    return str(info["default_model"])


def _resolve_api_key(config: AssistantConfig, provider: str) -> str:
    info = get_ai_provider_info(provider)
    direct_key = (getattr(config, "ai_api_key", "") or "").strip()
    if direct_key:
        return direct_key
    if provider == "deepseek":
        legacy_key = (getattr(config, "deepseek_api_key", "") or "").strip()
        if legacy_key:
            return legacy_key
    elif provider == "gemini":
        legacy_key = (getattr(config, "gemini_api_key", "") or "").strip()
        if legacy_key:
            return legacy_key
    env_var = str(info.get("env_var") or "").strip()
    if not env_var:
        return ""
    return os.environ.get(env_var, "").strip()


def _normalize_gemini_base_url(base_url: str) -> str:
    clean = (base_url or "https://generativelanguage.googleapis.com/v1beta").strip().rstrip("/")
    if clean.endswith("/openai"):
        clean = clean[: -len("/openai")].rstrip("/")
    return clean or "https://generativelanguage.googleapis.com/v1beta"


def _build_gemini_vision_request(
    base_url: str,
    model: str,
    api_key: str,
    prompt: str,
    image_b64: str,
    mime_type: str,
    assistant_name: str,
) -> tuple[str, dict[str, Any], dict[str, str]]:
    gemini_base = _normalize_gemini_base_url(base_url)
    url = f"{gemini_base}/models/{model}:generateContent"
    payload: dict[str, Any] = {
        "systemInstruction": {"parts": [{"text": _VISION_SYSTEM_PROMPT}]},
        "contents": [
            {
                "role": "user",
                "parts": [
                    {"text": prompt},
                    {
                        "inline_data": {
                            "mime_type": mime_type,
                            "data": image_b64,
                        }
                    },
                ],
            }
        ],
        "generationConfig": {
            "temperature": 0.2,
            "maxOutputTokens": 500,
        },
    }
    headers: dict[str, str] = {
        "Content-Type": "application/json",
        "User-Agent": f"{assistant_name}-VoiceAssistant/1.0",
        "x-goog-api-key": api_key,
    }
    return url, payload, headers


def _build_openai_vision_request(
    provider: str,
    base_url: str,
    model: str,
    api_key: str,
    prompt: str,
    image_b64: str,
    mime_type: str,
    assistant_name: str,
) -> tuple[str, dict[str, Any], dict[str, str]]:
    url = f"{base_url.rstrip('/')}/chat/completions"
    payload: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": _VISION_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:{mime_type};base64,{image_b64}",
                        },
                    },
                ],
            },
        ],
        "max_tokens": 500,
        "temperature": 0.2,
    }
    headers: dict[str, str] = {
        "Content-Type": "application/json",
        "User-Agent": f"{assistant_name}-VoiceAssistant/1.0",
    }
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    if provider == "openrouter":
        headers["HTTP-Referer"] = "https://jarvis.local"
        headers["X-Title"] = assistant_name
    return url, payload, headers


def _extract_gemini_text(body: dict[str, Any]) -> str:
    candidates = body.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        return ""
    first = candidates[0] if isinstance(candidates[0], dict) else {}
    content = first.get("content") if isinstance(first, dict) else {}
    parts = content.get("parts") if isinstance(content, dict) else []
    if not isinstance(parts, list):
        return ""
    texts = [
        str(part.get("text") or "")
        for part in parts
        if isinstance(part, dict) and isinstance(part.get("text"), str)
    ]
    return "".join(texts).strip()


def _extract_openai_text(body: dict[str, Any]) -> str:
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices:
        return ""
    first = choices[0] if isinstance(choices[0], dict) else {}
    message = first.get("message") if isinstance(first, dict) else {}
    if not isinstance(message, dict):
        return ""
    content = message.get("content")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = [
            str(item.get("text") or "")
            for item in content
            if isinstance(item, dict) and isinstance(item.get("text"), str)
        ]
        return "".join(parts).strip()
    return ""


def _read_http_error_body(exc: urllib.error.HTTPError) -> str:
    try:
        raw = exc.read()
        if isinstance(raw, bytes):
            return raw.decode("utf-8", errors="replace")
        return str(raw or "")
    except Exception:
        return ""


def _looks_like_unsupported_vision_error(detail: str) -> bool:
    lowered = (detail or "").lower()
    return any(hint in lowered for hint in _VISION_ERROR_HINTS)


def analyze_screen(
    config: AssistantConfig,
    prompt: str = DEFAULT_VISION_PROMPT,
    image_b64: str | None = None,
    check_permission: bool = True,
    *,
    active_window: bool = False,
    timeout: float = 25.0,
    mime_type: str | None = None,
) -> tuple[bool, str]:
    """Analiza una captura de pantalla con el proveedor IA configurado y devuelve (ok, respuesta_en_español)."""
    if check_permission:
        permissions = getattr(config, "permissions", None)
        allowed = bool(permissions.get("screen_vision", False)) if isinstance(permissions, dict) else False
        if not allowed:
            return (
                False,
                "El permiso de visión de pantalla está desactivado. "
                "Activa 'screen_vision' en Ajustes para que pueda ver y analizar tu pantalla.",
            )

    provider = _resolve_provider(config)
    info = get_ai_provider_info(provider)
    label = str(info["label"])
    requires_key = bool(info.get("requires_api_key", True))
    is_local = bool(info.get("local", False))
    env_var = str(info.get("env_var") or "")
    signup_url = str(info.get("signup_url") or "")

    if provider in _NON_VISION_PROVIDERS:
        return (
            False,
            f"{label} no soporta análisis de imágenes. "
            "Cambia a Google Gemini, OpenRouter o un modelo local con visión en Ajustes.",
        )

    api_key = _resolve_api_key(config, provider)
    if requires_key and not api_key:
        hint = f" o en la variable {env_var}" if env_var else ""
        return (
            False,
            f"Falta la clave API para {label}. Consíguela en {signup_url} y configúrala en Ajustes{hint} "
            "para usar la visión de pantalla.",
        )

    clean_prompt = (prompt or "").strip() or DEFAULT_VISION_PROMPT

    resolved_b64 = (image_b64 or "").strip()
    if not resolved_b64:
        try:
            resolved_b64 = capture_screen_base64(active_window=active_window)
        except Exception as exc:
            return False, f"No se pudo capturar la pantalla: {exc}"

    resolved_mime = (mime_type or "").strip() or _detect_mime_type(resolved_b64)
    base_url = _resolve_base_url(config, provider)
    model = _resolve_model(config, provider)
    assistant_name = (getattr(config, "assistant_name", "Jarvis") or "Jarvis").strip() or "Jarvis"
    effective_timeout = max(float(timeout), 60.0) if is_local else float(timeout)

    if provider == "gemini":
        url, payload, headers = _build_gemini_vision_request(
            base_url=base_url,
            model=model,
            api_key=api_key,
            prompt=clean_prompt,
            image_b64=resolved_b64,
            mime_type=resolved_mime,
            assistant_name=assistant_name,
        )
    else:
        url, payload, headers = _build_openai_vision_request(
            provider=provider,
            base_url=base_url,
            model=model,
            api_key=api_key,
            prompt=clean_prompt,
            image_b64=resolved_b64,
            mime_type=resolved_mime,
            assistant_name=assistant_name,
        )

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=effective_timeout) as resp:
            raw_body = resp.read().decode("utf-8", errors="replace")
        body = json.loads(raw_body)
        if not isinstance(body, dict):
            return False, f"{label} devolvió una respuesta inesperada al analizar la pantalla."
    except urllib.error.HTTPError as exc:
        detail = _read_http_error_body(exc)
        if exc.code in (401, 403):
            return False, f"La clave API de {label} no es válida o no tiene permisos (HTTP {exc.code})."
        if exc.code in (400, 415, 422) and _looks_like_unsupported_vision_error(detail):
            return (
                False,
                f"El modelo {model} en {label} no soporta visión de imágenes. "
                "Prueba con Google Gemini, un modelo multimodal en OpenRouter o un modelo local con visión.",
            )
        if exc.code == 404:
            return (
                False,
                f"{label} no encontró el modelo {model} para visión (HTTP 404). "
                "Revisa el modelo configurado en Ajustes.",
            )
        if exc.code == 429:
            return (
                False,
                f"Límite temporal de peticiones alcanzado en {label} (HTTP 429). Intenta de nuevo en unos segundos.",
            )
        return False, f"Error al analizar la pantalla con {label} (HTTP {exc.code})."
    except (urllib.error.URLError, TimeoutError, OSError):
        if is_local:
            return (
                False,
                f"No pude conectar con el servidor IA local en {base_url}. "
                "Verifica que Ollama, LM Studio o llama-server esté activo y con un modelo con visión.",
            )
        return (
            False,
            f"No pude conectar con {label} para analizar la pantalla. Revisa tu conexión a internet.",
        )
    except Exception as exc:
        return False, f"No se pudo analizar la pantalla con {label}: {exc}"

    text = _extract_gemini_text(body) if provider == "gemini" else _extract_openai_text(body)
    if not text:
        return False, f"{label} respondió sin contenido al analizar la pantalla."
    return True, text
