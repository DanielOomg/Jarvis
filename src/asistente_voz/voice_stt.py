from __future__ import annotations

import difflib
import io
import re
import threading
import time
import unicodedata
import wave
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from functools import lru_cache
from typing import Any

from asistente_voz.config import AssistantConfig
from asistente_voz.local_stt import LocalSTTEngine

_MIC_WORD_RE = re.compile(r"\b(microfono|microphone|mic)\b")


def filter_microphone_devices(devices: Sequence[Any], hostapis: Sequence[Any] = ()) -> list[tuple[int, str]]:
    """Conserva entradas de micrófono y agrupa las variantes de PortAudio."""
    candidates: dict[str, list[tuple[int, str, int, int]]] = {}
    for index, device in enumerate(devices):
        try:
            if int(device.get("max_input_channels", 0)) <= 0:
                continue
            name = str(device.get("name", "")).strip()
            key = "".join(c for c in unicodedata.normalize("NFD", name.casefold()) if unicodedata.category(c) != "Mn")
            key = _MIC_WORD_RE.sub("microphone", key)
            key = " ".join(key.split())
            if not key or any(word in key for word in (
                "sound mapper", "controlador primario", "primary sound", "stereo mix", "mezcla estereo",
                "what u hear", "loopback", "output", "salida", "virtual cable", "voicemeeter",
            )):
                continue
            host = int(device.get("hostapi", -1))
            host_name = str(hostapis[host].get("name", "")).casefold() if 0 <= host < len(hostapis) else ""
            priority = next((score for label, score in (("wasapi", 4), ("directsound", 3), ("mme", 2), ("wdm", 1)) if label in host_name), 0)
            candidates.setdefault(key, []).append((index, name, host, priority))
        except (TypeError, ValueError, AttributeError, IndexError):
            continue
    result = []
    for group in candidates.values():
        best = max(group, key=lambda item: item[3])
        result.extend((i, name) for i, name, host, _ in group if host == best[2])
    return sorted(result)

try:
    import sounddevice as sd  # type: ignore[import-not-found]
except Exception:
    sd = None

try:
    import numpy as np  # type: ignore[import-not-found]
except Exception:
    np = None

try:
    import speech_recognition as sr  # type: ignore[import-not-found]
except Exception:
    sr = None

try:
    import pyaudio  # type: ignore[import-not-found]
except Exception:
    pyaudio = None

SAMPLE_RATE = 16000
CHANNELS = 1
SAMPLE_WIDTH = 2  # PCM int16 (2 bytes por muestra)
CHUNK_DURATION_SEC = 0.1
BASE_RMS_THRESHOLD = 28.0
MAX_RMS_THRESHOLD = 5000.0
SILENCE_CUTOFF_SEC = 0.55
MIN_SPEECH_SEC = 0.3
DEFAULT_FOLLOWUP_WINDOW_SEC = 12.0
DEFAULT_ECHO_COOLDOWN_SEC = 0.25
DEFAULT_ECHO_TEXT_WINDOW_SEC = 6.0

_OFF_MODES = {"off", "none", "disabled", "desactivado"}
_LEADING_TRIM_CHARS = " \t\r\n,:;.-!?"
_EDGE_TRIM_CHARS = " \t\r\n,:;.-!?¡¿"

# Mapa fonético extensible para nombres clave que Google STT suele transcribir distinto en español.
WAKE_WORD_PHONETIC_VARIANTS: dict[str, tuple[str, ...]] = {
    "jarvis": (
        "jarvis",
        "yarvis",
        "harvis",
        "charvis",
        "garvis",
        "jarbis",
        "yarbis",
        "yervis",
        "jervis",
        "jarvi",
        "yarvi",
        "javis",
        "harbis",
        "llarvis",
        "jharvis",
    ),
}

# Palabras clave prioritarias al elegir entre múltiples hipótesis de Google STT (show_all=True).
PRIORITY_STT_KEYWORDS: tuple[str, ...] = (
    "opera gx",
    "opera",
    "minecraft",
    "whatsapp",
    "discord",
    "instagram",
    "appdata",
    "youtube",
    "chrome",
    "brave",
    "firefox",
    "edge",
    "spotify",
    "google",
    "camara",
    "descargas",
    "documentos",
    "escritorio",
    "panel lateral",
)


@lru_cache(maxsize=256)
def _compile_word_boundary_pattern(phrase: str) -> re.Pattern[str]:
    parts = [re.escape(part) for part in phrase.split()]
    return re.compile(r"(?<![0-9a-z_])" + r"\s+".join(parts) + r"(?![0-9a-z_])")


_PRIORITY_STT_KEYWORD_RES: tuple[re.Pattern[str], ...] = tuple(
    _compile_word_boundary_pattern(kw) for kw in PRIORITY_STT_KEYWORDS
)

# Muletillas/saludos cortos antes de la palabra de activación que no forman parte de un comando.
_WAKE_PREFIX_FILLERS = {
    "eh",
    "em",
    "emm",
    "hmm",
    "mmm",
    "oye",
    "ey",
    "ei",
    "hey",
    "hola",
    "bueno",
    "a ver",
    "aver",
    "este",
    "pues",
    "che",
}


def _normalize_with_spans(text: str) -> tuple[str, list[int], list[int]]:
    """Normaliza a minúsculas sin tildes conservando los índices [inicio, fin) originales."""
    norm_chars: list[str] = []
    start_positions: list[int] = []
    end_positions: list[int] = []
    for idx, ch in enumerate(text):
        decomposed = unicodedata.normalize("NFKD", ch)
        for sub in decomposed:
            if unicodedata.category(sub) == "Mn":
                continue
            norm_chars.append(sub.lower())
            start_positions.append(idx)
            end_positions.append(idx + 1)
    return "".join(norm_chars), start_positions, end_positions


def _normalize_plain(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return " ".join(stripped.lower().split())


def expand_wake_words(
    wake_words: Sequence[str],
    phonetic_variants: Mapping[str, Sequence[str]] | None = None,
) -> list[str]:
    """Expande palabras de activación con variantes fonéticas conocidas (ordenadas de larga a corta)."""
    phonetic_map: dict[str, tuple[str, ...]] = dict(WAKE_WORD_PHONETIC_VARIANTS)
    if phonetic_variants:
        for key, vals in phonetic_variants.items():
            norm_key = _normalize_plain(key)
            if not norm_key:
                continue
            merged = list(phonetic_map.get(norm_key, (norm_key,)))
            for val in vals:
                norm_val = _normalize_plain(val)
                if norm_val and norm_val not in merged:
                    merged.append(norm_val)
            phonetic_map[norm_key] = tuple(merged)

    expanded: list[str] = []
    seen: set[str] = set()

    def _add(candidate: str) -> None:
        if candidate and candidate not in seen:
            seen.add(candidate)
            expanded.append(candidate)

    for raw_wake in wake_words or []:
        norm_wake = _normalize_plain(raw_wake)
        if not norm_wake:
            continue
        _add(norm_wake)

        tokens = norm_wake.split()
        for idx, token in enumerate(tokens):
            if token in phonetic_map:
                for variant in phonetic_map[token]:
                    alt_tokens = list(tokens)
                    alt_tokens[idx] = variant
                    _add(" ".join(alt_tokens))

    # Prioriza frases más largas (ej. "oye jarvis" / "oye yarvis" antes que "jarvis").
    expanded.sort(key=len, reverse=True)
    return expanded


def _contains_priority_keyword(text: str) -> bool:
    norm = _normalize_plain(text)
    if not norm:
        return False
    for pattern in _PRIORITY_STT_KEYWORD_RES:
        if pattern.search(norm) is not None:
            return True
    return False


def extract_wake_command(
    text: str,
    wake_words: Sequence[str],
    phonetic_variants: Mapping[str, Sequence[str]] | None = None,
) -> tuple[bool, str]:
    """Detecta palabra clave (inicio, medio o fin, con tolerancia fonética) y extrae el comando."""
    if not text or not text.strip():
        return (False, "")

    normalized_text, start_positions, end_positions = _normalize_with_spans(text)
    candidates = expand_wake_words(wake_words, phonetic_variants=phonetic_variants)

    for norm_wake in candidates:
        match = _compile_word_boundary_pattern(norm_wake).search(normalized_text)
        if match is None:
            continue

        orig_start = start_positions[match.start()]
        orig_end = end_positions[match.end() - 1]

        before_raw = text[:orig_start].strip()
        before_clean = before_raw.rstrip(" \t\r\n,:;.-").lstrip(" \t\r\n,:;.-!?").strip()
        before_norm = _normalize_plain(before_raw.strip(_EDGE_TRIM_CHARS))
        after_clean = text[orig_end:].lstrip(_LEADING_TRIM_CHARS).strip()

        before_is_filler = (not before_norm) or (before_norm in _WAKE_PREFIX_FILLERS)

        if after_clean and before_is_filler:
            return (True, after_clean)
        if after_clean and not before_is_filler:
            return (True, f"{before_clean} {after_clean}".strip())
        if not after_clean and not before_is_filler:
            return (True, before_clean)
        return (True, "")

    return (False, "")


def select_best_transcript(
    raw_result: Any,
    wake_words: Sequence[str],
    phonetic_variants: Mapping[str, Sequence[str]] | None = None,
) -> str:
    """Selecciona la mejor transcripción entre un str directo o el dict show_all=True de Google STT."""
    if isinstance(raw_result, str):
        return raw_result.strip()

    if not isinstance(raw_result, dict):
        return ""

    alternatives = raw_result.get("alternative")
    if not isinstance(alternatives, list):
        return ""

    transcripts: list[str] = []
    for item in alternatives:
        if isinstance(item, dict):
            txt = str(item.get("transcript", "")).strip()
            if txt:
                transcripts.append(txt)

    if not transcripts:
        return ""

    # Prioriza primero cualquier hipótesis que contenga una palabra clave (incl. fonéticas).
    for candidate in transcripts:
        detected, _ = extract_wake_command(
            candidate, wake_words, phonetic_variants=phonetic_variants
        )
        if detected:
            return candidate

    # Si ninguna contiene palabra clave, elige la primera con un comando/app conocido.
    for candidate in transcripts:
        if _contains_priority_keyword(candidate):
            return candidate

    return transcripts[0]


def is_echo_of_last_spoken(
    heard: str,
    last_spoken_text: str,
    last_spoken_end_time: float,
    now: float | None = None,
    window_sec: float = DEFAULT_ECHO_TEXT_WINDOW_SEC,
) -> bool:
    """Detecta si lo escuchado es eco reciente de la propia voz del asistente."""
    if not heard or not last_spoken_text or last_spoken_end_time <= 0.0:
        return False

    current_time = time.monotonic() if now is None else float(now)
    elapsed = current_time - float(last_spoken_end_time)
    if elapsed < 0.0 or elapsed > max(0.0, float(window_sec)):
        return False

    heard_words = re.findall(r"[0-9a-z_]+", _normalize_plain(heard))
    spoken_words = re.findall(r"[0-9a-z_]+", _normalize_plain(last_spoken_text))
    if not heard_words or not spoken_words:
        return False

    norm_heard = " ".join(heard_words)
    norm_spoken = " ".join(spoken_words)

    if difflib.SequenceMatcher(None, norm_heard, norm_spoken).ratio() >= 0.6:
        return True

    spoken_word_set = set(spoken_words)
    if len(heard_words) >= 4:
        matched = sum(1 for w in heard_words if w in spoken_word_set)
        if (matched / len(heard_words)) >= 0.6:
            return True

    return False


def pcm16_to_wav_bytes(
    pcm_bytes: bytes, sample_rate: int = SAMPLE_RATE, channels: int = CHANNELS
) -> bytes:
    """Empaqueta PCM int16 en un archivo WAV en memoria."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(channels)
        wav_file.setsampwidth(SAMPLE_WIDTH)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(pcm_bytes)
    return buffer.getvalue()


def _safe_callback(callback: Callable[..., Any] | None, *args: Any) -> None:
    if callback is None:
        return
    try:
        callback(*args)
    except Exception:
        pass


class VoiceListener:
    """Reconocimiento de voz en español compatible con Python 3.13 en Windows."""

    def __init__(
        self,
        config: AssistantConfig,
        is_speaking: Callable[[], bool] | None = None,
        followup_window_sec: float = DEFAULT_FOLLOWUP_WINDOW_SEC,
        get_last_spoken: Callable[[], tuple[str, float]] | None = None,
        echo_cooldown_sec: float = DEFAULT_ECHO_COOLDOWN_SEC,
        speaker: Any | None = None,
    ) -> None:
        self.config = config
        if speaker is not None and is_speaking is None and hasattr(speaker, "is_speaking"):
            is_speaking = speaker.is_speaking
        if get_last_spoken is None:
            source_obj = speaker if speaker is not None else getattr(is_speaking, "__self__", None)
            if source_obj is not None and (
                hasattr(source_obj, "get_last_spoken")
                or (hasattr(source_obj, "last_spoken_text") and hasattr(source_obj, "last_spoken_end_time"))
            ):
                if hasattr(source_obj, "get_last_spoken"):
                    get_last_spoken = source_obj.get_last_spoken
                else:
                    get_last_spoken = lambda obj=source_obj: (
                        str(getattr(obj, "last_spoken_text", "")),
                        float(getattr(obj, "last_spoken_end_time", 0.0)),
                    )

        self._is_speaking_cb = is_speaking
        self._get_last_spoken_cb = get_last_spoken
        self._echo_cooldown_sec = max(0.0, float(echo_cooldown_sec))
        self._followup_window_sec = max(0.0, float(followup_window_sec))
        self._active_followup_window_sec = self._followup_window_sec
        self._followup_until = 0.0
        self._state_lock = threading.Lock()
        self._audio_lock = threading.Lock()
        self._active_listen_count = 0
        self._wake_running = False
        self._wake_stop_event = threading.Event()
        self._wake_thread: threading.Thread | None = None
        self._local_stt_engine: LocalSTTEngine | None = None
        self._local_stt_key: tuple[str, str, str, str, str] | None = None

    def _stt_engine_mode(self) -> str:
        """Devuelve el modo de transcripción configurado ('google', 'local', 'auto' o legado)."""
        raw = str(getattr(self.config, "stt_engine", "google") or "google").strip().lower()
        if raw in {"local", "offline", "whisper"}:
            return "local"
        if raw == "auto":
            return "auto"
        return "google"

    def _get_local_stt_engine(self) -> LocalSTTEngine:
        """Devuelve o actualiza de forma cacheada la instancia de LocalSTTEngine."""
        backend = str(getattr(self.config, "local_stt_backend", "auto") or "auto").strip()
        model = str(getattr(self.config, "local_stt_model", "small") or "small").strip()
        model_path = str(getattr(self.config, "local_stt_model_path", "") or "").strip()
        binary_path = str(getattr(self.config, "local_stt_binary_path", "") or "").strip()
        language = str(getattr(self.config, "language", "es") or "es").strip()
        key = (backend, model, model_path, binary_path, language)

        if self._local_stt_engine is None or self._local_stt_key != key:
            self._local_stt_engine = LocalSTTEngine(
                backend=backend,
                model=model,
                model_path=model_path,
                binary_path=binary_path,
                language=language,
            )
            self._local_stt_key = key
        return self._local_stt_engine

    def get_local_stt_status(self) -> dict[str, Any]:
        """Devuelve el estado del motor STT local offline sin lanzar excepciones."""
        try:
            return self._get_local_stt_engine().get_status()
        except Exception as exc:
            return {
                "available": False,
                "backend": "none",
                "available_backends": [],
                "status_text": f"STT local no disponible: {exc}",
                "error": str(exc),
            }

    def _effective_wake_words(self) -> list[str]:
        words = [w for w in (self.config.wake_words or []) if isinstance(w, str) and w.strip()]
        if words:
            return words
        name = (getattr(self.config, "assistant_name", "") or "").strip()
        return [name] if name else ["jarvis"]

    def notify_interaction(self, duration_sec: float | None = None) -> None:
        """Activa o extiende la ventana de seguimiento conversacional sin repetir wake word."""
        with self._state_lock:
            window = (
                max(0.0, float(duration_sec))
                if duration_sec is not None
                else self._active_followup_window_sec
            )
            if window > 0.0:
                self._followup_until = time.monotonic() + window
            else:
                self._followup_until = 0.0

    def in_followup_window(self) -> bool:
        """Indica si el asistente está en ventana activa de seguimiento conversacional."""
        with self._state_lock:
            return time.monotonic() < self._followup_until

    def _check_is_speaking(
        self, speaking_cb: Callable[[], bool] | None
    ) -> bool:
        if speaking_cb is None:
            return False
        try:
            return bool(speaking_cb())
        except Exception:
            return False

    def _detect_backend(self) -> tuple[str, str]:
        """Determina el backend disponible y devuelve (backend, mensaje_error)."""
        pref = (self.config.stt_engine or "auto").strip().lower()
        if pref in _OFF_MODES:
            return (
                "off",
                "El reconocimiento de voz está desactivado en la configuración.",
            )

        stt_mode = self._stt_engine_mode()
        has_sd = sd is not None and np is not None and (sr is not None or stt_mode == "local")
        has_pyaudio = sr is not None and pyaudio is not None

        if pref in {"sounddevice", "sd"}:
            if has_sd:
                return ("sounddevice", "")
            return ("none", self._missing_libs_message(prefer="sounddevice"))

        if pref in {"pyaudio", "microphone", "sr"}:
            if has_pyaudio:
                return ("pyaudio", "")
            return ("none", self._missing_libs_message(prefer="pyaudio"))

        # Modo automático: prioriza sounddevice + numpy (compatible con Python 3.13 sin PyAudio).
        if has_sd:
            return ("sounddevice", "")
        if has_pyaudio:
            return ("pyaudio", "")
        return ("none", self._missing_libs_message(prefer="sounddevice"))

    def _missing_libs_message(self, prefer: str = "sounddevice") -> str:
        missing: list[str] = []
        if sr is None:
            missing.append("SpeechRecognition")
        if prefer == "pyaudio":
            if pyaudio is None:
                missing.append("PyAudio")
        else:
            if sd is None:
                missing.append("sounddevice")
            if np is None:
                missing.append("numpy")
        deps_str = ", ".join(missing) if missing else "dependencias de audio"
        return (
            f"Faltan librerías de reconocimiento de voz ({deps_str}). "
            "Ejecuta instalar_y_ejecutar.bat para instalarlas automáticamente "
            "(o ejecuta: pip install -r requirements/requirements.txt)."
        )

    def list_microphones(self) -> list[str]:
        """Devuelve la lista de micrófonos detectados por el backend activo."""
        backend, _ = self._detect_backend()
        if backend == "sounddevice":
            return self._list_sounddevice_mics()
        if backend == "pyaudio":
            return self._list_pyaudio_mics()
        if sd is not None:
            return self._list_sounddevice_mics()
        if sr is not None and pyaudio is not None:
            return self._list_pyaudio_mics()
        return []

    def _list_sounddevice_mics(self) -> list[str]:
        return [name for _, name in self.list_microphone_devices()]

    def list_microphone_devices(self) -> list[tuple[int, str]]:
        """Lista entradas con índice estable para permitir elegir el micrófono real."""
        if sd is None:
            return []
        try:
            devices = sd.query_devices()
        except Exception:
            return []
        try:
            hostapis = sd.query_hostapis()
        except Exception:
            hostapis = []
        return filter_microphone_devices(devices, hostapis)

    def _list_pyaudio_mics(self) -> list[str]:
        if sr is None:
            return []
        try:
            raw_names = sr.Microphone.list_microphone_names()
        except Exception:
            return []
        names: list[str] = []
        seen: set[str] = set()
        for raw in raw_names or []:
            name = str(raw).strip()
            if name and name not in seen:
                seen.add(name)
                names.append(name)
        return names

    def get_status(self) -> dict[str, Any]:
        """Devuelve estado del sistema STT sin lanzar excepciones."""
        backend, error = self._detect_backend()
        microphones = self.list_microphones() if backend not in {"none", "off"} else []

        if backend in {"none", "off"}:
            return {
                "available": False,
                "backend": backend,
                "microphones": microphones,
                "microphone_devices": self.list_microphone_devices(),
                "error": error,
            }

        if not microphones:
            return {
                "available": False,
                "backend": backend,
                "microphones": [],
                "microphone_devices": self.list_microphone_devices(),
                "error": (
                    "No se detectó ningún micrófono disponible en Windows. "
                    "Verifica que tu micrófono esté conectado y habilitado."
                ),
            }

        return {
            "available": True,
            "backend": backend,
            "microphones": microphones,
            "microphone_devices": self.list_microphone_devices(),
            "error": "",
        }

    def is_listening(self) -> bool:
        """Indica si el asistente está escuchando actualmente (una vez o en bucle)."""
        with self._state_lock:
            wake_alive = (
                self._wake_running
                and not self._wake_stop_event.is_set()
                and self._wake_thread is not None
                and self._wake_thread.is_alive()
            )
            return wake_alive or self._active_listen_count > 0

    def listen_once(
        self,
        timeout: float = 5.0,
        phrase_time_limit: float = 15.0,
    ) -> tuple[bool, str]:
        """Escucha una frase del micrófono y la transcribe a español."""
        status = self.get_status()
        if not status["available"]:
            return (False, str(status["error"]))

        backend = str(status["backend"])
        cancel_event = (
            self._wake_stop_event
            if threading.current_thread() is self._wake_thread
            else None
        )
        with self._state_lock:
            self._active_listen_count += 1
        try:
            with self._audio_lock:
                if backend == "sounddevice":
                    return self._listen_with_sounddevice(
                        timeout=timeout,
                        phrase_time_limit=phrase_time_limit,
                        cancel_event=cancel_event,
                    )
                if backend == "pyaudio":
                    return self._listen_with_pyaudio(
                        timeout=timeout,
                        phrase_time_limit=phrase_time_limit,
                    )
                return (False, self._missing_libs_message())
        finally:
            with self._state_lock:
                self._active_listen_count = max(0, self._active_listen_count - 1)

    def _listen_with_sounddevice(
        self,
        timeout: float,
        phrase_time_limit: float,
        cancel_event: threading.Event | None = None,
    ) -> tuple[bool, str]:
        stt_mode = self._stt_engine_mode()
        if sd is None or np is None or (stt_mode != "local" and sr is None):
            return (False, self._missing_libs_message(prefer="sounddevice"))

        if stt_mode == "local":
            local_status = self.get_local_stt_status()
            if not local_status.get("available"):
                return (
                    False,
                    str(
                        local_status.get("error")
                        or "El STT local no está disponible. Instala faster-whisper o configura whisper.cpp."
                    ),
                )

        wav_bytes, err = self._record_wav_sounddevice(
            timeout=timeout,
            phrase_time_limit=phrase_time_limit,
            cancel_event=cancel_event,
        )
        if wav_bytes is None:
            return (False, err)

        return self._transcribe_wav_bytes(wav_bytes)

    def _input_sample_rate(self, device: int | None) -> int:
        if sd is None:
            raise RuntimeError("sounddevice no está disponible")
        try:
            sd.check_input_settings(device=device, channels=1, dtype="int16", samplerate=SAMPLE_RATE)
            return SAMPLE_RATE
        except Exception:
            info = sd.query_devices(device, "input")
            rate = int(info["default_samplerate"])
            sd.check_input_settings(device=device, channels=1, dtype="int16", samplerate=rate)
            return rate

    @staticmethod
    def _voice_level(samples: Any) -> float:
        values = np.asarray(samples, dtype=np.float32).reshape(-1)
        if not values.size:
            return 0.0
        values = values - float(values.mean())
        return float(np.sqrt(np.mean(values * values)))

    def measure_microphone(self, device_index: int, on_level: Callable[[float], None],
                           duration: float = 4.0) -> tuple[bool, str]:
        """Mide el nivel localmente sin enviar ni guardar audio."""
        if sd is None or np is None:
            return False, self._missing_libs_message()
        if not self._audio_lock.acquire(timeout=0.3):
            return False, "Detén la escucha continua antes de probar el micrófono."
        try:
            device = device_index if device_index >= 0 else None
            rate = self._input_sample_rate(device)
            block = max(1, int(rate * CHUNK_DURATION_SEC))
            peak = 0.0
            with sd.InputStream(device=device, samplerate=rate, channels=1,
                                dtype="int16", blocksize=block) as stream:
                for _ in range(max(1, int(duration / CHUNK_DURATION_SEC))):
                    data, _ = stream.read(block)
                    level = self._voice_level(data)
                    peak = max(peak, level)
                    _safe_callback(on_level, level)
            if peak < 15:
                return False, "Señal muy baja. Revisa el micrófono elegido y el volumen de entrada de Windows."
            return True, "El micrófono recibe sonido."
        except Exception as exc:
            return False, f"No se pudo abrir el micrófono. {exc}"
        finally:
            self._audio_lock.release()

    def _record_wav_sounddevice(
        self,
        timeout: float,
        phrase_time_limit: float,
        cancel_event: threading.Event | None = None,
    ) -> tuple[bytes | None, str]:
        if sd is None or np is None:
            return (None, self._missing_libs_message(prefer="sounddevice"))

        timeout = max(0.5, float(timeout))
        phrase_time_limit = max(0.5, float(phrase_time_limit))
        device = int(getattr(self.config, "microphone_device", -1))
        device = device if device >= 0 else None
        try:
            capture_rate = self._input_sample_rate(device)
        except Exception as exc:
            return (None, f"Error al capturar audio del micrófono: {exc}")
        blocksize = max(1, int(capture_rate * CHUNK_DURATION_SEC))
        max_wait_chunks = max(1, int(timeout / CHUNK_DURATION_SEC))
        max_speech_chunks = max(1, int(phrase_time_limit / CHUNK_DURATION_SEC))
        silence_chunks_limit = max(1, int(SILENCE_CUTOFF_SEC / CHUNK_DURATION_SEC))
        min_speech_chunks = max(1, int(MIN_SPEECH_SEC / CHUNK_DURATION_SEC))

        pre_roll: deque[bytes] = deque(maxlen=8)
        recorded_chunks: list[bytes] = []
        ambient_samples: deque[float] = deque(maxlen=20)
        recent_levels: deque[float] = deque(maxlen=3)
        threshold = BASE_RMS_THRESHOLD
        release_threshold = BASE_RMS_THRESHOLD
        sensitivity = getattr(self.config, "microphone_sensitivity", "alta")
        floor, multiplier, margin = {
            "normal": (55.0, 2.2, 12.0),
            "alta": (28.0, 1.7, 8.0),
            "muy_alta": (14.0, 1.45, 4.0),
        }.get(sensitivity, (28.0, 1.7, 8.0))

        speech_started = False
        wait_chunks = 0
        speech_chunks = 0
        silent_chunks = 0

        try:
            with sd.InputStream(
                device=device,
                samplerate=capture_rate,
                channels=CHANNELS,
                dtype="int16",
                blocksize=blocksize,
            ) as stream:
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        return (None, "Escucha cancelada.")

                    chunk_data, _overflowed = stream.read(blocksize)
                    arr = np.asarray(chunk_data, dtype=np.int16)
                    if arr.size == 0:
                        continue

                    rms = self._voice_level(arr)
                    raw_bytes = arr.tobytes()

                    if not speech_started:
                        recent_levels.append(rms)
                        if len(ambient_samples) < 2:
                            ambient_samples.append(rms)
                            pre_roll.append(raw_bytes)
                            wait_chunks += 1
                            continue
                        noise = float(np.percentile(list(ambient_samples), 20))
                        threshold = min(MAX_RMS_THRESHOLD, max(floor, noise * multiplier + margin))
                        release_threshold = max(floor * 0.65, noise * 1.25 + margin / 2)
                        if sum(level >= threshold for level in recent_levels) >= 2:
                            speech_started = True
                            recorded_chunks.extend(pre_roll)
                            recorded_chunks.append(raw_bytes)
                            speech_chunks = 1
                            silent_chunks = 0
                        else:
                            pre_roll.append(raw_bytes)
                            if rms < threshold:
                                ambient_samples.append(rms)
                            wait_chunks += 1
                            if wait_chunks >= max_wait_chunks:
                                return (
                                    None,
                                    "No se detectó voz dentro del tiempo de espera.",
                                )
                    else:
                        recorded_chunks.append(raw_bytes)
                        speech_chunks += 1
                        if rms < release_threshold:
                            silent_chunks += 1
                        else:
                            silent_chunks = 0

                        if (
                            speech_chunks >= min_speech_chunks
                            and silent_chunks >= silence_chunks_limit
                        ):
                            break
                        if speech_chunks >= max_speech_chunks:
                            break
        except Exception as exc:
            return (None, f"Error al capturar audio del micrófono: {exc}")

        if not recorded_chunks:
            return (None, "No se detectó voz dentro del tiempo de espera.")

        # Conserva un pequeño margen al final sin enviar todo el silencio de espera.
        if silent_chunks > 2:
            del recorded_chunks[-(silent_chunks - 2):]
        pcm_bytes = b"".join(recorded_chunks)
        if np is not None and pcm_bytes:
            samples = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32)
            if capture_rate != SAMPLE_RATE and samples.size:
                if capture_rate % SAMPLE_RATE == 0:
                    factor = capture_rate // SAMPLE_RATE
                    usable = len(samples) - len(samples) % factor
                    samples = samples[:usable].reshape(-1, factor).mean(axis=1)
                else:
                    count = int(len(samples) * SAMPLE_RATE / capture_rate)
                    positions = np.arange(count, dtype=np.float64) * capture_rate / SAMPLE_RATE
                    samples = np.interp(positions, np.arange(len(samples)), samples).astype(np.float32)
            # Eleva voces bajas y evita que los picos saturen.
            peak = float(np.max(np.abs(samples))) if samples.size else 0.0
            rms_all = float(np.sqrt(np.mean(samples * samples))) if samples.size else 0.0
            if peak > 0.0 and rms_all > 0.0:
                gain = min(8.0, 4500.0 / rms_all, 30000.0 / peak)
                if gain > 1.05:
                    samples = np.clip(samples * gain, -32768, 32767).astype(np.int16)
            pcm_bytes = samples.astype(np.int16).tobytes()
        wav_bytes = pcm16_to_wav_bytes(pcm_bytes, sample_rate=SAMPLE_RATE, channels=CHANNELS)
        return (wav_bytes, "")

    def _recognize_audio_google(self, recognizer: Any, audio: Any) -> Any:
        language = self.config.language or "es-ES"
        try:
            return recognizer.recognize_google(
                audio, language=language, show_all=True
            )
        except TypeError:
            return recognizer.recognize_google(audio, language=language)

    def _transcribe_wav_bytes_local(self, wav_bytes: bytes) -> tuple[bool, str, bool]:
        """Intenta transcribir WAV con LocalSTTEngine. Devuelve (ok, texto_o_error, disponible)."""
        try:
            engine = self._get_local_stt_engine()
            status = engine.get_status()
            if not status.get("available"):
                hint = str(
                    status.get("error")
                    or "El STT local no está disponible. Instala faster-whisper o configura whisper.cpp."
                )
                return (False, hint, False)

            with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
                pcm_bytes = wf.readframes(wf.getnframes())
                sample_rate = wf.getframerate()
                channels = wf.getnchannels()
                sample_width = wf.getsampwidth()

            text = engine.transcribe_pcm(
                pcm_bytes,
                sample_rate=sample_rate,
                channels=channels,
                sample_width=sample_width,
            ).strip()
            if not text:
                return (False, "No pude entender lo que dijiste. Intenta de nuevo.", True)
            return (True, text, True)
        except Exception as exc:
            return (False, f"Error en el STT local: {exc}", True)

    def _transcribe_wav_bytes_google(self, wav_bytes: bytes) -> tuple[bool, str]:
        if sr is None:
            return (False, self._missing_libs_message())
        try:
            recognizer = sr.Recognizer()
            recognizer.operation_timeout = 8.0
            with sr.AudioFile(io.BytesIO(wav_bytes)) as source:
                audio = recognizer.record(source)
            raw_result = self._recognize_audio_google(recognizer, audio)
            cleaned = select_best_transcript(raw_result, self._effective_wake_words())
            if not cleaned:
                return (False, "No pude entender lo que dijiste. Intenta de nuevo.")
            return (True, cleaned)
        except Exception as exc:
            return self._map_recognition_error(exc)

    def _transcribe_wav_bytes(self, wav_bytes: bytes) -> tuple[bool, str]:
        stt_mode = self._stt_engine_mode()
        if stt_mode == "local":
            ok, text_or_err, _ = self._transcribe_wav_bytes_local(wav_bytes)
            return (ok, text_or_err)
        if stt_mode == "auto":
            ok, text_or_err, _ = self._transcribe_wav_bytes_local(wav_bytes)
            if ok and text_or_err.strip():
                return (True, text_or_err)
        return self._transcribe_wav_bytes_google(wav_bytes)

    def _listen_with_pyaudio(
        self, timeout: float, phrase_time_limit: float
    ) -> tuple[bool, str]:
        if sr is None or pyaudio is None:
            return (False, self._missing_libs_message(prefer="pyaudio"))

        try:
            recognizer = sr.Recognizer()
            recognizer.operation_timeout = 8.0
            with sr.Microphone() as source:
                try:
                    recognizer.adjust_for_ambient_noise(source, duration=0.4)
                except Exception:
                    pass
                audio = recognizer.listen(
                    source,
                    timeout=timeout,
                    phrase_time_limit=phrase_time_limit,
                )
            stt_mode = self._stt_engine_mode()
            if stt_mode in {"local", "auto"} and hasattr(audio, "get_wav_data"):
                wav_bytes = audio.get_wav_data(
                    convert_rate=SAMPLE_RATE, convert_width=SAMPLE_WIDTH
                )
                return self._transcribe_wav_bytes(wav_bytes)
            raw_result = self._recognize_audio_google(recognizer, audio)
            cleaned = select_best_transcript(raw_result, self._effective_wake_words())
            if not cleaned:
                return (False, "No pude entender lo que dijiste. Intenta de nuevo.")
            return (True, cleaned)
        except Exception as exc:
            return self._map_recognition_error(exc)

    def _map_recognition_error(self, exc: Exception) -> tuple[bool, str]:
        wait_timeout_cls = getattr(sr, "WaitTimeoutError", None) if sr is not None else None
        unknown_cls = getattr(sr, "UnknownValueError", None) if sr is not None else None
        request_cls = getattr(sr, "RequestError", None) if sr is not None else None

        if wait_timeout_cls is not None and isinstance(exc, wait_timeout_cls):
            return (False, "No se detectó voz dentro del tiempo de espera.")
        if unknown_cls is not None and isinstance(exc, unknown_cls):
            return (False, "No pude entender lo que dijiste. Intenta de nuevo.")
        if request_cls is not None and isinstance(exc, request_cls):
            return (
                False,
                "No se pudo conectar con el servicio de reconocimiento de voz. "
                "Verifica tu conexión a internet.",
            )
        return (False, f"Error en el reconocimiento de voz: {exc}")

    def _read_last_spoken(
        self, last_spoken_cb: Callable[[], tuple[str, float]] | None
    ) -> tuple[str, float]:
        if last_spoken_cb is None:
            return ("", 0.0)
        try:
            text, end_time = last_spoken_cb()
            return (str(text or ""), float(end_time or 0.0))
        except Exception:
            return ("", 0.0)

    def _is_recent_echo(
        self,
        heard: str,
        last_spoken_cb: Callable[[], tuple[str, float]] | None,
        cooldown_sec: float,
    ) -> bool:
        last_text, last_end = self._read_last_spoken(last_spoken_cb)
        if last_end <= 0.0:
            return False
        now = time.monotonic()
        elapsed = now - last_end
        if 0.0 <= elapsed < max(0.0, cooldown_sec):
            return True
        return is_echo_of_last_spoken(
            heard,
            last_text,
            last_end,
            now=now,
            window_sec=DEFAULT_ECHO_TEXT_WINDOW_SEC,
        )

    def start_wake_loop(
        self,
        on_command: Callable[[str], None],
        on_status: Callable[[str], None] | None = None,
        on_wake: Callable[[], None] | None = None,
        followup_window_sec: float | None = None,
        is_speaking: Callable[[], bool] | None = None,
        get_last_spoken: Callable[[], tuple[str, float]] | None = None,
        echo_cooldown_sec: float | None = None,
    ) -> bool:
        """Inicia un hilo daemon que escucha continuamente la palabra de activación y seguimientos."""
        status = self.get_status()
        if not status["available"]:
            _safe_callback(on_status, str(status["error"]))
            return False

        speaking_cb = is_speaking if is_speaking is not None else self._is_speaking_cb
        last_spoken_cb = (
            get_last_spoken if get_last_spoken is not None else self._get_last_spoken_cb
        )
        if last_spoken_cb is None and speaking_cb is not None:
            bound_obj = getattr(speaking_cb, "__self__", None)
            if bound_obj is not None and hasattr(bound_obj, "get_last_spoken"):
                last_spoken_cb = bound_obj.get_last_spoken

        cooldown = (
            max(0.0, float(echo_cooldown_sec))
            if echo_cooldown_sec is not None
            else self._echo_cooldown_sec
        )
        window_sec = (
            max(0.0, float(followup_window_sec))
            if followup_window_sec is not None
            else self._followup_window_sec
        )

        with self._state_lock:
            self._active_followup_window_sec = window_sec
            if (
                self._wake_running
                and self._wake_thread is not None
                and self._wake_thread.is_alive()
            ):
                return True

            self._wake_stop_event.clear()
            self._wake_running = True
            self._followup_until = 0.0
            self._wake_thread = threading.Thread(
                target=self._wake_loop_worker,
                args=(
                    on_command,
                    on_status,
                    on_wake,
                    speaking_cb,
                    last_spoken_cb,
                    cooldown,
                ),
                name="voice-stt-wake-loop",
                daemon=True,
            )
            self._wake_thread.start()
        return True

    def stop_wake_loop(self) -> None:
        """Detiene el bucle continuo de escucha por palabra de activación."""
        with self._state_lock:
            self._wake_running = False
            self._followup_until = 0.0
            self._wake_stop_event.set()
            thread = self._wake_thread

        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.5)

        with self._state_lock:
            if self._wake_thread is thread:
                self._wake_thread = None

    def _wait_while_speaking(
        self,
        speaking_cb: Callable[[], bool] | None,
        last_spoken_cb: Callable[[], tuple[str, float]] | None = None,
        cooldown_sec: float = 0.0,
    ) -> bool:
        """Pausa el bucle mientras el TTS habla y durante el enfriamiento post-TTS."""
        paused = False
        was_in_followup = self.in_followup_window()

        while not self._wake_stop_event.is_set():
            if speaking_cb is not None and self._check_is_speaking(speaking_cb):
                paused = True
                self._wake_stop_event.wait(0.08)
                continue

            if last_spoken_cb is not None and cooldown_sec > 0.0:
                _, last_end = self._read_last_spoken(last_spoken_cb)
                if last_end > 0.0:
                    remaining = cooldown_sec - (time.monotonic() - last_end)
                    if remaining > 0.0:
                        paused = True
                        self._wake_stop_event.wait(min(0.1, remaining))
                        continue
            break

        if paused and was_in_followup and not self._wake_stop_event.is_set():
            # Renueva la ventana de seguimiento al terminar de hablar el asistente.
            self.notify_interaction()
        return paused

    def _wake_loop_worker(
        self,
        on_command: Callable[[str], None],
        on_status: Callable[[str], None] | None,
        on_wake: Callable[[], None] | None,
        speaking_cb: Callable[[], bool] | None,
        last_spoken_cb: Callable[[], tuple[str, float]] | None,
        cooldown_sec: float,
    ) -> None:
        _safe_callback(on_status, "Escuchando palabra de activación...")
        last_error = ""
        try:
            while not self._wake_stop_event.is_set():
                self._wait_while_speaking(speaking_cb, last_spoken_cb, cooldown_sec)
                if self._wake_stop_event.is_set():
                    break

                ok, heard = self.listen_once(
                    timeout=3.0,
                    phrase_time_limit=10.0,
                )
                if self._wake_stop_event.is_set():
                    break

                # Descarta cualquier captura ocurrida mientras el TTS habló o durante enfriamiento/eco.
                if self._check_is_speaking(speaking_cb):
                    continue

                if not ok or not heard.strip():
                    if heard.startswith(("Error al capturar", "No se pudo conectar", "Error en el reconocimiento")):
                        if heard != last_error:
                            _safe_callback(on_status, heard)
                            last_error = heard
                        self._wake_stop_event.wait(1.0)
                    else:
                        self._wake_stop_event.wait(0.12)
                    continue

                last_error = ""

                if self._is_recent_echo(heard, last_spoken_cb, cooldown_sec):
                    continue

                wake_words = self._effective_wake_words()
                detected, command = extract_wake_command(heard, wake_words)

                if not detected:
                    if self.in_followup_window():
                        followup_cmd = heard.strip()
                        _safe_callback(on_status, f"Seguimiento detectado: {followup_cmd}")
                        _safe_callback(on_command, followup_cmd)
                        self.notify_interaction()
                        if not self._wake_stop_event.is_set():
                            _safe_callback(
                                on_status, "Te sigo escuchando (ventana de seguimiento)..."
                            )
                    else:
                        _safe_callback(on_status, f"Escuché «{heard.strip()}». Di la palabra de activación para continuar.")
                    continue

                if command:
                    _safe_callback(on_status, f"Comando detectado: {command}")
                    _safe_callback(on_command, command)
                    self.notify_interaction()
                    if not self._wake_stop_event.is_set():
                        _safe_callback(on_status, "Escuchando palabra de activación...")
                    continue

                # Solo se escuchó la palabra de activación: avisar y esperar el comando siguiente.
                _safe_callback(on_wake)
                _safe_callback(on_status, "Te escucho... di tu comando.")
                self._wait_while_speaking(speaking_cb, last_spoken_cb, cooldown_sec)
                if self._wake_stop_event.is_set():
                    break

                cmd_ok, cmd_text = self.listen_once(
                    timeout=6.0,
                    phrase_time_limit=12.0,
                )
                if self._wake_stop_event.is_set():
                    break
                if self._check_is_speaking(speaking_cb):
                    continue

                if cmd_ok and cmd_text.strip():
                    if self._is_recent_echo(cmd_text, last_spoken_cb, cooldown_sec):
                        continue
                    again_detected, cleaned_cmd = extract_wake_command(
                        cmd_text, wake_words
                    )
                    final_command = (
                        cleaned_cmd if (again_detected and cleaned_cmd) else cmd_text.strip()
                    )
                    _safe_callback(on_status, f"Comando detectado: {final_command}")
                    _safe_callback(on_command, final_command)
                    self.notify_interaction()
                else:
                    _safe_callback(
                        on_status,
                        "No se recibió comando tras la activación. Volviendo a espera...",
                    )

                if not self._wake_stop_event.is_set():
                    _safe_callback(on_status, "Escuchando palabra de activación...")
        finally:
            with self._state_lock:
                self._wake_running = False
                self._followup_until = 0.0
            _safe_callback(on_status, "Escucha continua detenida.")
