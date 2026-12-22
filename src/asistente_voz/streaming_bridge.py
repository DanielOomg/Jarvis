from __future__ import annotations

import json
import re
import threading
import urllib.request
from collections.abc import Callable, Iterable, Iterator
from typing import Any

# Abreviaturas comunes en español que terminan en punto y no cierran oración.
_SPANISH_ABBREVIATIONS = frozenset(
    {
        "sr",
        "sra",
        "srta",
        "srs",
        "dr",
        "dra",
        "drs",
        "ing",
        "lic",
        "prof",
        "profa",
        "arq",
        "etc",
        "ej",
        "p.ej",
        "aprox",
        "núm",
        "num",
        "no",
        "nro",
        "tel",
        "av",
        "avda",
        "ud",
        "uds",
        "vd",
        "vds",
        "vs",
        "fig",
        "pág",
        "pag",
        "págs",
        "pags",
        "cap",
        "vol",
        "art",
        "dept",
        "dpto",
        "min",
        "seg",
        "máx",
        "max",
        "mín",
        "min",
        "a.m",
        "p.m",
        "ee.uu",
        "s.a",
        "c.v",
        "atentamente",
        "atte",
        "pd",
        "p.d",
        "st",
        "sto",
        "sta",
        "gral",
        "gob",
        "adm",
    }
)

_CLOSING_CHARS = frozenset({'"', "'", "”", "»", ")", "]"})
_SENTENCE_END_PUNCT = frozenset({".", "!", "?", ";"})
_TOKEN_BEFORE_DOT_RE = re.compile(r"([A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+(?:\.[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+)*)$")


def _is_false_period_boundary(text_before_dot: str) -> bool:
    """Determina si un punto en `text_before_dot.` corresponde a una abreviatura o inicial."""
    if not text_before_dot:
        return False
    # Puntos suspensivos ("...") sí pueden cerrar frase una vez seguidos de espacio.
    if text_before_dot.endswith("."):
        return False

    match = _TOKEN_BEFORE_DOT_RE.search(text_before_dot)
    if not match:
        return False
    token = match.group(1)
    lowered = token.lower()

    if lowered in _SPANISH_ABBREVIATIONS:
        return True

    # Iniciales de una sola letra como "J." o "A." (pero no pronombres completos; en español
    # "y" / "o" / "a" rara vez cierran oración antes de punto, y "J. K." es inicial).
    if len(token) == 1 and token.isalpha() and token.isupper():
        return True

    # Siglas con puntos internos como "p.ej." o "U.S."
    if "." in token and all(len(part) <= 2 for part in token.split(".")):
        return True

    return False


class SentenceStreamBuffer:
    """Acumula fragmentos de texto en streaming y emite oraciones completas en español."""

    def __init__(self, min_chars: int = 1) -> None:
        self._buffer: str = ""
        self._min_chars = max(0, int(min_chars))

    @property
    def pending(self) -> str:
        """Texto aún acumulado pendiente de cierre de oración."""
        return self._buffer

    def clear(self) -> None:
        """Limpia el búfer interno."""
        self._buffer = ""

    def feed(self, chunk: str) -> list[str]:
        """Agrega un fragmento de texto y devuelve las oraciones completas detectadas."""
        if not isinstance(chunk, str) or not chunk:
            return []
        self._buffer += chunk.replace("\r\n", "\n").replace("\r", "\n")
        return self._extract_ready_sentences()

    def finish(self) -> list[str]:
        """Emite cualquier texto pendiente al finalizar el stream y vacía el búfer."""
        emitted = self._extract_ready_sentences()
        remainder = self._buffer.strip()
        self._buffer = ""
        if remainder:
            emitted.append(remainder)
        return emitted

    def _extract_ready_sentences(self) -> list[str]:
        sentences: list[str] = []
        buf = self._buffer
        n = len(buf)
        start = 0
        i = 0

        while i < n:
            ch = buf[i]

            if ch == "\n":
                candidate = buf[start:i].strip()
                if candidate and len(candidate) >= self._min_chars:
                    sentences.append(candidate)
                    start = i + 1
                elif not candidate:
                    start = i + 1
                i += 1
                continue

            if ch in _SENTENCE_END_PUNCT:
                # Si es una secuencia de signos (ej. "...", "?!", "!!"), avanzar al último signo.
                end_punct = i
                while end_punct + 1 < n and buf[end_punct + 1] in _SENTENCE_END_PUNCT:
                    end_punct += 1

                # Avanzar sobre comillas o paréntesis de cierre pegados a la puntuación.
                end_close = end_punct
                while end_close + 1 < n and buf[end_close + 1] in _CLOSING_CHARS:
                    end_close += 1

                # Solo cortamos si después viene un espacio o salto de línea.
                # Esto evita cortes falsos en "1.5", "google.com" o chunks partidos a mitad de palabra.
                if end_close + 1 < n and buf[end_close + 1].isspace():
                    is_false_split = False
                    if ch == "." and end_punct == i:
                        text_before_dot = buf[start:i]
                        if _is_false_period_boundary(text_before_dot):
                            is_false_split = True

                    if not is_false_split:
                        candidate = buf[start : end_close + 1].strip()
                        if candidate and len(candidate) >= self._min_chars:
                            sentences.append(candidate)
                            # Consumir los espacios posteriores al delimitador.
                            next_idx = end_close + 1
                            while next_idx < n and buf[next_idx] in (" ", "\t"):
                                next_idx += 1
                            if next_idx < n and buf[next_idx] == "\n":
                                next_idx += 1
                            start = next_idx
                            i = start
                            continue

                i = end_close + 1
                continue

            i += 1

        self._buffer = buf[start:]
        return sentences


def _decode_sse_line(raw_line: str | bytes) -> str:
    if isinstance(raw_line, bytes):
        return raw_line.decode("utf-8", errors="replace").strip()
    return raw_line.strip()


def parse_openai_sse_lines(
    lines: Iterable[str | bytes],
    cancel_event: threading.Event | None = None,
) -> Iterator[str]:
    """Parsea líneas SSE de endpoints compatibles con OpenAI y emite deltas de texto."""
    for raw_line in lines:
        if cancel_event is not None and cancel_event.is_set():
            break
        line = _decode_sse_line(raw_line)
        if not line or line.startswith(":"):
            continue
        if not line.startswith("data:"):
            continue
        data_str = line[5:].strip()
        if not data_str:
            continue
        if data_str == "[DONE]":
            break
        try:
            event = json.loads(data_str)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        choices = event.get("choices")
        if not isinstance(choices, list) or not choices:
            continue
        first = choices[0]
        if not isinstance(first, dict):
            continue
        delta = first.get("delta")
        if not isinstance(delta, dict):
            continue
        content = delta.get("content")
        if isinstance(content, str) and content:
            yield content


def parse_gemini_sse_lines(
    lines: Iterable[str | bytes],
    cancel_event: threading.Event | None = None,
) -> Iterator[str]:
    """Parsea líneas SSE de Gemini (`streamGenerateContent?alt=sse`) y emite deltas de texto."""
    for raw_line in lines:
        if cancel_event is not None and cancel_event.is_set():
            break
        line = _decode_sse_line(raw_line)
        if not line or line.startswith(":"):
            continue
        if not line.startswith("data:"):
            continue
        data_str = line[5:].strip()
        if not data_str or data_str == "[DONE]":
            if data_str == "[DONE]":
                break
            continue
        try:
            event = json.loads(data_str)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        candidates = event.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            continue
        first = candidates[0]
        if not isinstance(first, dict):
            continue
        content = first.get("content")
        if not isinstance(content, dict):
            continue
        parts = content.get("parts")
        if not isinstance(parts, list):
            continue
        for part in parts:
            if isinstance(part, dict):
                text = part.get("text")
                if isinstance(text, str) and text:
                    yield text


def stream_openai_compat_chat(
    endpoint_url: str,
    payload: dict[str, Any],
    headers: dict[str, str] | None = None,
    timeout: float = 30.0,
    cancel_event: threading.Event | None = None,
) -> Iterator[str]:
    """Realiza una petición SSE (`stream: true`) a un endpoint OpenAI-compatible y emite deltas."""
    if cancel_event is not None and cancel_event.is_set():
        return

    req_payload = dict(payload)
    req_payload["stream"] = True

    req_headers: dict[str, str] = {
        "Content-Type": "application/json",
        "Accept": "text/event-stream",
    }
    if headers:
        req_headers.update(headers)

    req = urllib.request.Request(
        endpoint_url,
        data=json.dumps(req_payload).encode("utf-8"),
        headers=req_headers,
        method="POST",
    )

    with urllib.request.urlopen(req, timeout=float(timeout)) as resp:
        yield from parse_openai_sse_lines(resp, cancel_event=cancel_event)


def stream_gemini_chat(
    model: str,
    api_key: str,
    contents: list[dict[str, Any]],
    *,
    system_instruction: str | None = None,
    base_url: str = "https://generativelanguage.googleapis.com/v1beta",
    generation_config: dict[str, Any] | None = None,
    timeout: float = 30.0,
    cancel_event: threading.Event | None = None,
) -> Iterator[str]:
    """Realiza una petición SSE a Gemini (`streamGenerateContent?alt=sse`) y emite deltas de texto."""
    if cancel_event is not None and cancel_event.is_set():
        return

    clean_base = (base_url or "https://generativelanguage.googleapis.com/v1beta").strip().rstrip("/")
    if clean_base.endswith("/openai"):
        clean_base = clean_base[: -len("/openai")].rstrip("/")

    endpoint_url = f"{clean_base}/models/{model}:streamGenerateContent?alt=sse"
    payload: dict[str, Any] = {"contents": contents}
    if system_instruction and system_instruction.strip():
        payload["systemInstruction"] = {"parts": [{"text": system_instruction.strip()}]}
    if generation_config:
        payload["generationConfig"] = dict(generation_config)

    req_headers: dict[str, str] = {
        "Content-Type": "application/json",
        "Accept": "text/event-stream",
    }
    clean_key = (api_key or "").strip()
    if clean_key:
        req_headers["x-goog-api-key"] = clean_key

    req = urllib.request.Request(
        endpoint_url,
        data=json.dumps(payload).encode("utf-8"),
        headers=req_headers,
        method="POST",
    )

    with urllib.request.urlopen(req, timeout=float(timeout)) as resp:
        yield from parse_gemini_sse_lines(resp, cancel_event=cancel_event)


def stream_to_tts(
    chunk_iter: Iterable[str],
    speak_callback: Callable[[str], Any] | None,
    on_delta: Callable[[str], Any] | None = None,
    cancel_event: threading.Event | None = None,
    buffer: SentenceStreamBuffer | None = None,
) -> str:
    """Consume un stream de texto, envía oraciones completas a TTS y notifica deltas a la UI."""
    sentence_buffer = buffer if buffer is not None else SentenceStreamBuffer()
    assembled: list[str] = []

    for chunk in chunk_iter:
        if cancel_event is not None and cancel_event.is_set():
            break
        if not isinstance(chunk, str) or not chunk:
            continue

        assembled.append(chunk)

        if on_delta is not None:
            try:
                on_delta(chunk)
            except Exception:
                pass

        for sentence in sentence_buffer.feed(chunk):
            if cancel_event is not None and cancel_event.is_set():
                return "".join(assembled)
            if speak_callback is not None:
                speak_callback(sentence)

    if cancel_event is None or not cancel_event.is_set():
        for sentence in sentence_buffer.finish():
            if cancel_event is not None and cancel_event.is_set():
                break
            if speak_callback is not None:
                speak_callback(sentence)

    return "".join(assembled)
