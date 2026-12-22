"""Free-tier Fish Audio TTS with instant voice references.

The model name is intentionally pinned to ``s3-pro-free``. Never retry with a
paid model: if the provider changes free access, fail visibly instead.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request

API_URL = "https://api.fish.audio/v1/tts"
FREE_MODEL = "s3-pro-free"


def _msgpack(value: object) -> bytes:
    """Encode the small MessagePack subset used by Fish's TTS request."""
    if isinstance(value, str):
        raw = value.encode("utf-8")
        n = len(raw)
        if n < 32:
            return bytes([0xA0 | n]) + raw
        if n < 256:
            return b"\xd9" + bytes([n]) + raw
        if n < 65536:
            return b"\xda" + n.to_bytes(2, "big") + raw
        return b"\xdb" + n.to_bytes(4, "big") + raw
    if isinstance(value, bytes):
        n = len(value)
        if n < 256:
            return b"\xc4" + bytes([n]) + value
        if n < 65536:
            return b"\xc5" + n.to_bytes(2, "big") + value
        return b"\xc6" + n.to_bytes(4, "big") + value
    if isinstance(value, list):
        n = len(value)
        head = bytes([0x90 | n]) if n < 16 else b"\xdc" + n.to_bytes(2, "big")
        return head + b"".join(_msgpack(item) for item in value)
    if isinstance(value, dict):
        n = len(value)
        head = bytes([0x80 | n]) if n < 16 else b"\xde" + n.to_bytes(2, "big")
        return head + b"".join(_msgpack(str(k)) + _msgpack(v) for k, v in value.items())
    if value is None:
        return b"\xc0"
    if value is False:
        return b"\xc2"
    if value is True:
        return b"\xc3"
    if isinstance(value, int) and 0 <= value < 128:
        return bytes([value])
    if isinstance(value, int) and 0 <= value <= 65535:
        return b"\xcd" + value.to_bytes(2, "big")
    raise TypeError(f"Tipo MessagePack no admitido: {type(value).__name__}")


def synthesize(text: str, api_key: str, reference_audio: bytes | None = None,
               transcript: str = "", language: str = "es") -> bytes:
    payload: dict[str, object] = {"text": text, "format": "mp3", "language": language}
    if reference_audio:
        payload["references"] = [{"audio": reference_audio, "text": transcript}]
    request = urllib.request.Request(
        API_URL,
        data=_msgpack(payload),
        headers={
            "Authorization": f"Bearer {api_key.strip()}",
            "Content-Type": "application/msgpack",
            "model": FREE_MODEL,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            audio = response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:1000]
        raise RuntimeError(f"Fish Audio HTTP {exc.code}: {detail}") from exc
    if not audio or not audio.startswith(b"ID3") and not audio.startswith(b"\xff\xfb") and not audio.startswith(b"\xff\xf3"):
        # Some MP3 streams omit ID3; don't silently play an API error body.
        if audio[:1] in (b"{", b"["):
            try:
                detail = json.loads(audio.decode("utf-8", "replace"))
            except Exception:
                detail = audio[:500].decode("utf-8", "replace")
            raise RuntimeError(f"Fish Audio no devolvió audio: {detail}")
        if not audio:
            raise RuntimeError("Fish Audio devolvió una respuesta vacía.")
    return audio


def test_api_key(api_key: str) -> None:
    # A tiny synthesis confirms both authentication and access to the free model.
    synthesize("Hola.", api_key)


def stream_pcm(text: str, api_key: str, reference_audio: bytes | None = None,
               transcript: str = "", language: str = "es"):
    """Entrega audio PCM conforme Fish Audio lo genera."""
    payload: dict[str, object] = {
        "text": text, "format": "pcm", "sample_rate": 44100,
        "language": language, "latency": "balanced",
    }
    if reference_audio:
        payload["references"] = [{"audio": reference_audio, "text": transcript}]
    request = urllib.request.Request(
        API_URL, data=_msgpack(payload),
        headers={"Authorization": f"Bearer {api_key.strip()}",
                 "Content-Type": "application/msgpack", "model": FREE_MODEL},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=35) as response:
            if "json" in (response.headers.get("Content-Type") or "").lower():
                raise RuntimeError(f"Fish Audio no devolvió audio: {response.read(1000).decode('utf-8', 'replace')}")
            read = getattr(response, "read1", response.read)
            while chunk := read(8192):
                yield chunk
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:1000]
        raise RuntimeError(f"Fish Audio HTTP {exc.code}: {detail}") from exc
