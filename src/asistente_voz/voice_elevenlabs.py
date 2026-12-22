"""Cliente pequeño para clonación instantánea y TTS de ElevenLabs."""

from __future__ import annotations

import json
import mimetypes
import uuid
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


API_ROOT = "https://api.elevenlabs.io/v1"


def _read_response(request: Request, timeout: float = 90.0) -> bytes:
    try:
        with urlopen(request, timeout=timeout) as response:
            return response.read()
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:1200]
        try:
            error_data = json.loads(detail)
        except (TypeError, ValueError):
            error_data = {}

        details = error_data.get("detail", []) if isinstance(error_data, dict) else []
        if isinstance(details, dict):
            details = [details]
        if any(
            isinstance(item, dict)
            and item.get("code") == "paid_plan_required"
            for item in details
        ):
            raise RuntimeError(
                "Tu plan actual de ElevenLabs no incluye Instant Voice Cloning. "
                "El perfil de estilo se guardará en Jarvis, pero para clonar el "
                "timbre necesitas un plan de ElevenLabs que incluya esa función."
            ) from exc
        raise RuntimeError(f"ElevenLabs respondió HTTP {exc.code}: {detail}") from exc
    except URLError as exc:
        raise RuntimeError(f"No se pudo conectar con ElevenLabs: {exc.reason}") from exc


def test_api_key(api_key: str) -> None:
    """Comprueba autenticación contra la lista de modelos, sin generar audio."""
    key = api_key.strip()
    if not key:
        raise ValueError("Pega primero tu clave API de ElevenLabs.")
    request = Request(
        f"{API_ROOT}/models",
        headers={"xi-api-key": key, "Accept": "application/json"},
        method="GET",
    )
    result = json.loads(_read_response(request, timeout=20.0).decode("utf-8"))
    if not isinstance(result, (list, dict)):
        raise RuntimeError("ElevenLabs no devolvió una respuesta válida.")


def create_voice_clone(audio_path: Path | str, name: str, api_key: str) -> str:
    """Sube una grabación consentida y devuelve su voice_id de ElevenLabs."""
    path = Path(audio_path)
    if not path.is_file() or path.stat().st_size == 0:
        raise ValueError("No se encontró el audio para crear la voz.")
    boundary = f"----Jarvis{uuid.uuid4().hex}"
    mime = mimetypes.guess_type(path.name)[0] or "audio/wav"
    file_header = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="files"; filename="{path.name}"\r\n'
        f"Content-Type: {mime}\r\n\r\n"
    ).encode("utf-8")
    name_part = (
        f"\r\n--{boundary}\r\n"
        'Content-Disposition: form-data; name="name"\r\n\r\n'
        f"{name[:80]}\r\n"
    ).encode("utf-8")
    noise_part = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="remove_background_noise"\r\n\r\n'
        "true\r\n"
    ).encode("utf-8")
    description_part = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="description"\r\n\r\n'
        "Voz personal de Jarvis, creada con autorización.\r\n"
        f"--{boundary}--\r\n"
    ).encode("utf-8")
    body = file_header + path.read_bytes() + name_part + noise_part + description_part
    request = Request(
        f"{API_ROOT}/voices/add",
        data=body,
        headers={
            "xi-api-key": api_key.strip(),
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Accept": "application/json",
        },
        method="POST",
    )
    result = json.loads(_read_response(request).decode("utf-8"))
    voice_id = str(result.get("voice_id") or "").strip()
    if not voice_id:
        raise RuntimeError("ElevenLabs no devolvió el identificador de voz.")
    if result.get("requires_verification"):
        raise RuntimeError(
            "ElevenLabs requiere verificar esta voz desde tu cuenta antes de usarla."
        )
    return voice_id


def synthesize(
    text: str,
    voice_id: str,
    api_key: str,
    *,
    model_id: str = "eleven_multilingual_v2",
    stability: float = 0.45,
    similarity_boost: float = 0.85,
    style: float = 0.45,
) -> bytes:
    """Genera audio MP3 con la voz clonada indicada."""
    payload = json.dumps(
        {
            "text": text,
            "model_id": model_id,
            "voice_settings": {
                "stability": stability,
                "similarity_boost": similarity_boost,
                "style": style,
                "use_speaker_boost": True,
            },
        }
    ).encode("utf-8")
    request = Request(
        f"{API_ROOT}/text-to-speech/{voice_id}?output_format=mp3_44100_128",
        data=payload,
        headers={
            "xi-api-key": api_key.strip(),
            "Content-Type": "application/json",
            "Accept": "audio/mpeg",
        },
        method="POST",
    )
    audio = _read_response(request, timeout=25.0)
    if not audio:
        raise RuntimeError("ElevenLabs devolvió un audio vacío.")
    return audio
