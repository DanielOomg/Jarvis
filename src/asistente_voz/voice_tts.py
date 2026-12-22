from __future__ import annotations

import asyncio
import ctypes
import importlib
import importlib.util
import io
import logging
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import wave
from collections import OrderedDict
from collections.abc import Callable, Iterable
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any

from asistente_voz.config import AssistantConfig, resolve_voice_audio_path
from asistente_voz.streaming_bridge import stream_to_tts
from asistente_voz import voice_elevenlabs
from asistente_voz import voice_fish

POPULAR_SPANISH_VOICES: tuple[str, ...] = (
    "es-MX-JorgeNeural",
    "es-ES-AlvaroNeural",
    "es-AR-TomasNeural",
    "es-CO-GonzaloNeural",
    "es-US-AlonsoNeural",
    "es-MX-DaliaNeural",
    "es-ES-ElviraNeural",
    "es-AR-ElenaNeural",
    "es-CO-SalomeNeural",
    "es-US-PalomaNeural",
)

_DEFAULT_NEURAL_BY_LOCALE: dict[str, str] = {
    "es-mx": "es-MX-JorgeNeural",
    "es-es": "es-ES-AlvaroNeural",
    "es-ar": "es-AR-TomasNeural",
    "es-co": "es-CO-GonzaloNeural",
    "es-us": "es-US-AlonsoNeural",
}

_logger = logging.getLogger(__name__)

_OFF_MODES = {"off", "none", "disabled", "mute", "silenciado"}
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Script constante: el texto del usuario jamás se interpola en el comando;
# se entrega exclusivamente mediante variables de entorno nativas Unicode.
_SAPI_SPEAK_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$text = $env:ASISTENTE_TTS_TEXT
if ([string]::IsNullOrWhiteSpace($text)) { exit 0 }
$voicePref = $env:ASISTENTE_TTS_VOICE
$langPref = $env:ASISTENTE_TTS_LANG
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
    $installed = @()
    try {
        $installed = @($synth.GetInstalledVoices() | Where-Object { $_.Enabled })
    } catch {
        $installed = @()
    }
    $chosen = $null
    if ($voicePref -and $installed.Count -gt 0) {
        $chosen = $installed | Where-Object {
            $_.VoiceInfo.Name -ieq $voicePref -or $_.VoiceInfo.Name -like "*$voicePref*"
        } | Select-Object -First 1
    }
    if (-not $chosen -and $langPref -and $installed.Count -gt 0) {
        $chosen = $installed | Where-Object {
            $_.VoiceInfo.Culture.Name -ieq $langPref
        } | Select-Object -First 1
    }
    if (-not $chosen -and $installed.Count -gt 0) {
        $chosen = $installed | Where-Object {
            $_.VoiceInfo.Culture.Name -like 'es-*'
        } | Select-Object -First 1
    }
    if ($chosen) {
        try { $synth.SelectVoice($chosen.VoiceInfo.Name) } catch {}
    }
    $synth.Rate = 0
    $synth.Volume = 100
    $synth.Speak($text)
} finally {
    $synth.Dispose()
}
""".strip()

_SAPI_LIST_VOICES_SCRIPT = r"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
try {
    Add-Type -AssemblyName System.Speech
    $synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
    try {
        $synth.GetInstalledVoices() | Where-Object { $_.Enabled } | ForEach-Object {
            Write-Output $_.VoiceInfo.Name
        }
    } finally {
        $synth.Dispose()
    }
} catch {
    exit 0
}
""".strip()


def _has_module(module_name: str) -> bool:
    try:
        return importlib.util.find_spec(module_name) is not None
    except (ImportError, ValueError, AttributeError):
        return False


def _sanitize_tts_text(text: str) -> str:
    """Limpia caracteres nulos y espacios sobrantes antes de sintetizar."""
    if not isinstance(text, str):
        return ""
    cleaned = text.replace("\x00", " ").strip()
    return cleaned


def _sanitize_ref_transcript(text: str) -> str:
    """Elimina marcadores entre corchetes como [inaudible] de la transcripción de referencia."""
    if not isinstance(text, str):
        return ""
    cleaned = re.sub(r"\[[^\]]{1,40}\]", " ", text)
    return " ".join(cleaned.split()).strip()


def _sanitize_fish_style_tag(raw_tag: str) -> str:
    """Valida una etiqueta corta de prosodia para Fish Audio (nunca una oración)."""
    tag = str(raw_tag or "").strip()
    if tag.startswith("[") and tag.endswith("]"):
        tag = tag[1:-1].strip()
    if not tag or len(tag) > 24:
        return ""
    if re.search(r"[.!?;:\n\r,()]", tag):
        return ""
    if len(tag.split()) > 2:
        return ""
    if not re.match(r"^[A-Za-zÀ-ÿ0-9_\-\s]+$", tag):
        return ""
    return tag


def _elevenlabs_style_for_energy(energy: str) -> float:
    """Mapea la energía del perfil de voz activo al parámetro style de ElevenLabs."""
    key = str(energy or "").strip().lower()
    if key in {"baja", "low", "suave", "calma"}:
        return 0.25
    if key in {"alta", "high", "energica", "enérgica"}:
        return 0.65
    return 0.45


def _resolve_neural_voice(voice_pref: str, language: str) -> str:
    pref = (voice_pref or "").strip()
    if pref and ("neural" in pref.lower() or pref.count("-") >= 2):
        return pref
    lang_key = (language or "es-MX").strip().lower()
    if lang_key in _DEFAULT_NEURAL_BY_LOCALE:
        return _DEFAULT_NEURAL_BY_LOCALE[lang_key]
    return "es-MX-JorgeNeural"


def _run_coro_sync(coro: Any) -> Any:
    """Ejecuta una corrutina de forma segura desde cualquier hilo."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        try:
            loop.close()
        except Exception:
            pass


def _mci_send(command: str, buffer_size: int = 0) -> tuple[int, str]:
    """Invoca winmm.mciSendStringW en Windows sin abrir ventanas."""
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return (1, "")
    winmm = windll.winmm
    if buffer_size > 0:
        buf = ctypes.create_unicode_buffer(buffer_size)
        rc = int(winmm.mciSendStringW(command, buf, buffer_size - 1, 0))
        return (rc, buf.value)
    rc = int(winmm.mciSendStringW(command, None, 0, 0))
    return (rc, "")


def _mci_error_text(rc: int) -> str:
    """Traduce un código de error winmm MCI a texto legible."""
    if rc == 0:
        return ""
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return f"MCI error {rc}"
    try:
        buf = ctypes.create_unicode_buffer(256)
        ok = windll.winmm.mciGetErrorStringW(int(rc), buf, 255)
        if ok and buf.value.strip():
            return f"MCI {rc}: {buf.value.strip()}"
    except Exception:
        pass
    return f"MCI error {rc}"


def _split_tts_sentences(text: str) -> list[str]:
    """Divide textos largos por oraciones manteniendo el primer bloque corto."""
    clean = " ".join((text or "").split())
    if not clean:
        return []
    if len(clean) <= 110:
        return [clean]

    raw_parts = [
        p.strip()
        for p in re.split(r"(?<=[.!?;])\s+|\n+", (text or "").strip())
        if p and p.strip()
    ]
    if not raw_parts:
        return [clean]

    chunks: list[str] = []
    for part in raw_parts:
        part_clean = " ".join(part.split())
        if len(part_clean) <= 110:
            chunks.append(part_clean)
            continue
        remaining = part_clean
        while len(remaining) > 110:
            cut = remaining.rfind(", ", 0, 110)
            if cut < 35:
                cut = remaining.rfind(" ", 0, 110)
            if cut < 25:
                cut = 110
            head = remaining[: cut + (1 if remaining[cut : cut + 1] == "," else 0)].strip()
            if head:
                chunks.append(head)
            remaining = remaining[cut + 1 :].strip()
        if remaining:
            chunks.append(remaining)
    return chunks or [clean]


class _CombinedCancelEvent:
    """Combina un evento interno de stop() con un cancel_event externo opcional."""

    def __init__(
        self,
        primary: threading.Event,
        external: threading.Event | None = None,
    ) -> None:
        self._primary = primary
        self._external = external

    def set(self) -> None:
        self._primary.set()

    def is_set(self) -> bool:
        return self._primary.is_set() or (
            self._external is not None and self._external.is_set()
        )

    def wait(self, timeout: float | None = None) -> bool:
        if self.is_set():
            return True
        if self._external is None:
            return self._primary.wait(timeout)
        deadline = None if timeout is None else (time.monotonic() + max(0.0, timeout))
        while not self.is_set():
            remaining = (
                0.02 if deadline is None else min(0.02, deadline - time.monotonic())
            )
            if remaining <= 0:
                break
            if self._primary.wait(remaining):
                return True
        return self.is_set()


class VoiceSpeaker:
    """Síntesis de voz en español thread-safe y cancelable para Windows."""

    def __init__(self, config: AssistantConfig) -> None:
        self.config = config
        self._speak_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._generation = 0
        self._current_cancel: threading.Event | None = None
        self._active_process: subprocess.Popen[str] | None = None
        self._active_pyttsx3: Any | None = None
        self._speaking = False
        self._progress_callback: Callable[[float], None] | None = None
        self._last_progress = -1.0
        self._progress_text_length = 1
        self._fish_reference_cache: tuple[tuple[str, int, int], bytes] | None = None
        self.last_local_clone_failed = False
        self.last_elevenlabs_failed = False
        self.last_elevenlabs_error = ""
        self.last_fish_failed = False
        self.last_fish_error = ""
        self.last_error = ""
        self._sapi_voices_cache: list[str] | None = None
        self._edge_tts_cache: OrderedDict[tuple[str, str], bytes] = OrderedDict()
        self._edge_tts_cache_lock = threading.Lock()
        self.last_spoken_text: str = ""
        self.last_spoken_end_time: float = 0.0

    def is_speaking(self) -> bool:
        with self._state_lock:
            return self._speaking

    def get_last_spoken(self) -> tuple[str, float]:
        """Devuelve el último texto reproducido y el timestamp monotónico de finalización."""
        with self._state_lock:
            return (self.last_spoken_text, self.last_spoken_end_time)

    def available_engines(self) -> list[str]:
        """Devuelve la lista de motores TTS disponibles en este equipo."""
        engines: list[str] = []
        if _has_module("edge_tts") and sys.platform == "win32":
            engines.append("edge_tts")
        if self._is_sapi_available():
            engines.append("sapi")
        if _has_module("pyttsx3"):
            engines.append("pyttsx3")
        return engines

    def _is_sapi_available(self) -> bool:
        if sys.platform != "win32":
            return False
        return bool(self._powershell_executable())

    def _powershell_executable(self) -> str:
        return shutil.which("powershell") or shutil.which("powershell.exe") or "powershell.exe"

    def _discover_sapi_voices(self) -> list[str]:
        if self._sapi_voices_cache is not None:
            return list(self._sapi_voices_cache)
        if not self._is_sapi_available():
            self._sapi_voices_cache = []
            return []

        try:
            proc = subprocess.run(
                [
                    self._powershell_executable(),
                    "-NoProfile",
                    "-NonInteractive",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-Command",
                    _SAPI_LIST_VOICES_SCRIPT,
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=6.0,
                creationflags=_CREATE_NO_WINDOW,
            )
            if proc.returncode == 0 and proc.stdout:
                voices = [
                    line.strip()
                    for line in proc.stdout.splitlines()
                    if line.strip()
                ]
            else:
                voices = []
        except Exception:
            voices = []

        self._sapi_voices_cache = voices
        return list(voices)

    def list_voices(self) -> list[str]:
        """Lista voces neurales populares en español junto con las voces SAPI instaladas."""
        result: list[str] = []
        seen: set[str] = set()
        for voice in POPULAR_SPANISH_VOICES:
            if voice not in seen:
                seen.add(voice)
                result.append(voice)
        for sapi_voice in self._discover_sapi_voices():
            if sapi_voice not in seen:
                seen.add(sapi_voice)
                result.append(sapi_voice)
        return result

    def stop(self) -> None:
        """Cancela inmediatamente cualquier reproducción de voz en curso."""
        with self._state_lock:
            self._generation += 1
            cancel_event = self._current_cancel
            proc = self._active_process
            pyttsx3_engine = self._active_pyttsx3

        if cancel_event is not None:
            cancel_event.set()

        if proc is not None:
            try:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=1.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
            except Exception:
                pass

        if pyttsx3_engine is not None:
            try:
                pyttsx3_engine.stop()
            except Exception:
                pass

    def _resolve_engine_chain(self) -> list[str]:
        pref = (self.config.tts_engine or "auto").strip().lower()
        available = set(self.available_engines())

        if pref in _OFF_MODES:
            return []
        if pref == "local_clone":
            # Si Windows bloquea el módulo opcional de Qwen, aún se puede
            # escuchar una voz estándar instalada o la voz neural.
            return ["local_clone"] + [
                eng for eng in ("edge_tts", "sapi", "pyttsx3") if eng in available
            ]
        if pref == "elevenlabs":
            return ["elevenlabs"] + [
                eng for eng in ("edge_tts", "sapi", "pyttsx3") if eng in available
            ]
        if pref == "fish_free":
            # This engine must never silently fall back to a paid provider/model.
            return ["fish_free"]
        if pref in {"edge", "edge_tts", "edge-tts"}:
            order = ["edge_tts", "sapi", "pyttsx3"]
        elif pref in {"sapi", "windows", "powershell", "offline"}:
            order = ["sapi"]
        elif pref == "pyttsx3":
            order = ["pyttsx3", "sapi"]
        else:
            order = ["edge_tts", "sapi", "pyttsx3"]

        return [eng for eng in order if eng in available]

    def _report_progress(self, fraction: float) -> None:
        fraction = max(0.0, min(1.0, float(fraction)))
        if fraction < 1.0 and fraction < self._last_progress + 0.01:
            return
        self._last_progress = fraction
        callback = self._progress_callback
        if callback is not None:
            try:
                callback(fraction)
            except Exception:
                pass

    def _estimated_progress(self, started: float) -> None:
        duration = max(0.8, self._progress_text_length / 14.0)
        self._report_progress(min(0.95, (time.monotonic() - started) / duration))

    def _mci_duration(self, alias: str) -> int:
        rc, value = _mci_send(f"status {alias} length", buffer_size=64)
        try:
            return int(value) if rc == 0 else 0
        except ValueError:
            return 0

    def _mci_progress(self, alias: str, duration: int, started: float) -> None:
        if duration > 0:
            rc, value = _mci_send(f"status {alias} position", buffer_size=64)
            try:
                if rc == 0:
                    self._report_progress(min(0.99, int(value) / duration))
                    return
            except ValueError:
                pass
        self._estimated_progress(started)

    def speak(self, text: str, on_progress: Callable[[float], None] | None = None) -> bool:
        """Reproduce texto en voz alta de forma síncrona, segura y cancelable."""
        pref = (self.config.tts_engine or "auto").strip().lower()
        if pref in _OFF_MODES:
            return True

        cleaned = _sanitize_tts_text(text)
        if not cleaned:
            return True

        # Detiene cualquier locución previa y registra esta generación.
        self.stop()
        with self._state_lock:
            my_generation = self._generation

        with self._speak_lock:
            with self._state_lock:
                if self._generation != my_generation:
                    return False
                cancel_event = threading.Event()
                self._current_cancel = cancel_event
                self._speaking = True
            self._progress_callback = on_progress
            self._last_progress = -1.0
            self._progress_text_length = len(cleaned)

            chain_attempted = False
            self.last_local_clone_failed = False
            self.last_elevenlabs_failed = False
            self.last_elevenlabs_error = ""
            self.last_fish_failed = False
            self.last_fish_error = ""
            self.last_error = ""
            try:
                chain = self._resolve_engine_chain()
                if chain:
                    with self._state_lock:
                        self.last_spoken_text = cleaned
                    chain_attempted = True
                else:
                    self.last_error = "No hay ningún motor de voz disponible en este equipo."
                for engine in chain:
                    if cancel_event.is_set():
                        return False
                    if engine == "edge_tts":
                        if self._speak_edge_tts(cleaned, cancel_event):
                            self.last_error = ""
                            return True
                    elif engine == "local_clone":
                        if self._speak_local_clone(cleaned, cancel_event):
                            self.last_error = ""
                            return True
                        self.last_local_clone_failed = True
                        if len(chain) > 1:
                            _logger.warning(
                                "Clonación local falló (%s); usando motor de respaldo.",
                                self.last_error or "sin detalle",
                            )
                    elif engine == "elevenlabs":
                        if self._speak_elevenlabs(cleaned, cancel_event):
                            self.last_error = ""
                            return True
                        self.last_elevenlabs_failed = True
                        if len(chain) > 1:
                            _logger.warning(
                                "ElevenLabs falló (%s); usando motor de respaldo.",
                                self.last_elevenlabs_error or self.last_error or "sin detalle",
                            )
                    elif engine == "fish_free":
                        if self._speak_fish_free(cleaned, cancel_event):
                            self.last_error = ""
                            return True
                        self.last_fish_failed = True
                        _logger.warning(
                            "Fish Audio falló sin respaldo silencioso: %s",
                            self.last_fish_error or self.last_error or "sin detalle",
                        )
                    elif engine == "sapi":
                        if self._speak_sapi(cleaned, cancel_event):
                            self.last_error = ""
                            return True
                    elif engine == "pyttsx3":
                        if self._speak_pyttsx3(cleaned, cancel_event):
                            self.last_error = ""
                            return True
                return False
            finally:
                self._progress_callback = None
                with self._state_lock:
                    if self._current_cancel is cancel_event:
                        self._current_cancel = None
                    self._active_process = None
                    self._active_pyttsx3 = None
                    self._speaking = False
                    if chain_attempted:
                        self.last_spoken_end_time = time.monotonic()

    def speak_async(
        self, text: str, on_done: Callable[[], None] | None = None,
        on_result: Callable[[bool], None] | None = None,
        on_progress: Callable[[float], None] | None = None,
    ) -> None:
        """Reproduce texto en un hilo secundario daemon y ejecuta on_done al terminar."""

        def _worker() -> None:
            result = False
            try:
                result = self.speak(text, on_progress=on_progress)
            except Exception as exc:
                self.last_error = f"{type(exc).__name__}: {exc}"
                result = False
            finally:
                if on_result is not None:
                    try:
                        on_result(result)
                    except Exception:
                        pass
                if on_done is not None:
                    try:
                        on_done()
                    except Exception:
                        pass

        thread = threading.Thread(target=_worker, name="voice-tts-speak", daemon=True)
        thread.start()

    def _speak_with_chain(self, cleaned: str, cancel_event: Any) -> bool:
        """Ejecuta la cadena de motores TTS configurada para una frase ya saneada."""
        chain = self._resolve_engine_chain()
        if not chain:
            self.last_error = "No hay ningún motor de voz disponible en este equipo."
            return False

        self._last_progress = -1.0
        self._progress_text_length = max(1, len(cleaned))
        for engine in chain:
            if cancel_event.is_set():
                return False
            if engine == "edge_tts":
                if self._speak_edge_tts(cleaned, cancel_event):
                    self.last_error = ""
                    return True
            elif engine == "local_clone":
                if self._speak_local_clone(cleaned, cancel_event):
                    self.last_error = ""
                    return True
                self.last_local_clone_failed = True
                if len(chain) > 1:
                    _logger.warning(
                        "Clonación local falló (%s); usando motor de respaldo.",
                        self.last_error or "sin detalle",
                    )
            elif engine == "elevenlabs":
                if self._speak_elevenlabs(cleaned, cancel_event):
                    self.last_error = ""
                    return True
                self.last_elevenlabs_failed = True
                if len(chain) > 1:
                    _logger.warning(
                        "ElevenLabs falló (%s); usando motor de respaldo.",
                        self.last_elevenlabs_error or self.last_error or "sin detalle",
                    )
            elif engine == "fish_free":
                if self._speak_fish_free(cleaned, cancel_event):
                    self.last_error = ""
                    return True
                self.last_fish_failed = True
                _logger.warning(
                    "Fish Audio falló sin respaldo silencioso: %s",
                    self.last_fish_error or self.last_error or "sin detalle",
                )
            elif engine == "sapi":
                if self._speak_sapi(cleaned, cancel_event):
                    self.last_error = ""
                    return True
            elif engine == "pyttsx3":
                if self._speak_pyttsx3(cleaned, cancel_event):
                    self.last_error = ""
                    return True
        return False

    def speak_sentence_sync(
        self,
        sentence: str,
        cancel_event: Any | None = None,
    ) -> bool:
        """Reproduce una sola oración de forma síncrona sin interrumpir la generación activa."""
        pref = (self.config.tts_engine or "auto").strip().lower()
        if pref in _OFF_MODES:
            return True
        cleaned = _sanitize_tts_text(sentence)
        if not cleaned:
            return True
        effective_cancel = cancel_event if cancel_event is not None else threading.Event()
        if effective_cancel.is_set():
            return False
        return self._speak_with_chain(cleaned, effective_cancel)

    def speak_sentences_streaming(
        self,
        chunk_iter: Iterable[str],
        on_delta: Callable[[str], Any] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> str:
        """Consume un stream de texto y reproduce cada oración en cola tan pronto se completa."""
        pref = (self.config.tts_engine or "auto").strip().lower()
        if pref in _OFF_MODES:
            return stream_to_tts(
                chunk_iter,
                speak_callback=None,
                on_delta=on_delta,
                cancel_event=cancel_event,
            )

        if cancel_event is not None and cancel_event.is_set():
            return ""

        self.stop()
        with self._state_lock:
            my_generation = self._generation

        with self._speak_lock:
            with self._state_lock:
                if self._generation != my_generation:
                    return ""
                primary_cancel = threading.Event()
                self._current_cancel = primary_cancel
                self._speaking = True

            combined_cancel = _CombinedCancelEvent(primary_cancel, cancel_event)
            sentence_queue: queue.Queue[str | None] = queue.Queue()
            spoken_any = False

            self.last_local_clone_failed = False
            self.last_elevenlabs_failed = False
            self.last_elevenlabs_error = ""
            self.last_fish_failed = False
            self.last_fish_error = ""
            self.last_error = ""

            def _speaker_worker() -> None:
                nonlocal spoken_any
                while True:
                    item = sentence_queue.get()
                    try:
                        if item is None:
                            return
                        if combined_cancel.is_set():
                            continue
                        if self.speak_sentence_sync(item, cancel_event=combined_cancel):
                            spoken_any = True
                    finally:
                        sentence_queue.task_done()

            worker = threading.Thread(
                target=_speaker_worker,
                name="voice-tts-stream-worker",
                daemon=True,
            )
            worker.start()

            assembled = ""
            try:
                assembled = stream_to_tts(
                    chunk_iter,
                    speak_callback=sentence_queue.put,
                    on_delta=on_delta,
                    cancel_event=combined_cancel,
                )
            finally:
                if combined_cancel.is_set():
                    primary_cancel.set()
                sentence_queue.put(None)
                worker.join()
                with self._state_lock:
                    if self._current_cancel is primary_cancel:
                        self._current_cancel = None
                    self._active_process = None
                    self._active_pyttsx3 = None
                    self._speaking = False
                    cleaned_full = _sanitize_tts_text(assembled)
                    if cleaned_full and spoken_any:
                        self.last_spoken_text = cleaned_full
                        self.last_spoken_end_time = time.monotonic()

            return assembled

    speak_stream = speak_sentences_streaming

    def _get_cached_edge_audio(self, voice: str, chunk: str) -> bytes | None:
        if len(chunk) > 180:
            return None
        key = (voice, chunk)
        with self._edge_tts_cache_lock:
            data = self._edge_tts_cache.get(key)
            if data is not None:
                self._edge_tts_cache.move_to_end(key)
            return data

    def _put_cached_edge_audio(self, voice: str, chunk: str, data: bytes) -> None:
        if not data or len(chunk) > 180:
            return
        key = (voice, chunk)
        with self._edge_tts_cache_lock:
            self._edge_tts_cache[key] = data
            self._edge_tts_cache.move_to_end(key)
            while len(self._edge_tts_cache) > 64:
                self._edge_tts_cache.popitem(last=False)

    def _synthesize_edge_chunk(self, edge_tts_mod: Any, voice: str, chunk: str) -> bytes | None:
        cached = self._get_cached_edge_audio(voice, chunk)
        if cached is not None:
            return cached

        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                prefix="asistente_tts_", suffix=".mp3", delete=False
            ) as tmp_file:
                tmp_path = Path(tmp_file.name)

            async def _synthesize() -> None:
                communicator = edge_tts_mod.Communicate(text=chunk, voice=voice)
                await asyncio.wait_for(communicator.save(str(tmp_path)), timeout=8.0)

            _run_coro_sync(_synthesize())

            if not tmp_path.exists() or tmp_path.stat().st_size == 0:
                self.last_error = f"Edge TTS devolvió audio vacío para la voz {voice}."
                return None
            data = tmp_path.read_bytes()
            self._put_cached_edge_audio(voice, chunk, data)
            return data
        except Exception as exc:
            self.last_error = f"Edge TTS ({voice}): {type(exc).__name__}: {exc}"
            return None
        finally:
            if tmp_path is not None:
                self._safe_delete(tmp_path)

    def _play_mp3_bytes_mci(self, audio_bytes: bytes, cancel_event: threading.Event) -> bool:
        if not audio_bytes or cancel_event.is_set():
            return False
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                prefix="asistente_tts_play_", suffix=".mp3", delete=False
            ) as tmp_file:
                tmp_path = Path(tmp_file.name)
                tmp_file.write(audio_bytes)
            return self._play_mp3_mci(tmp_path, cancel_event)
        except Exception as exc:
            self.last_error = f"Error preparando MP3 temporal: {type(exc).__name__}: {exc}"
            return False
        finally:
            if tmp_path is not None:
                self._safe_delete(tmp_path)

    def _speak_edge_tts(self, text: str, cancel_event: threading.Event) -> bool:
        if sys.platform != "win32":
            return False
        try:
            edge_tts = importlib.import_module("edge_tts")
        except Exception as exc:
            self.last_error = f"No se pudo cargar edge_tts: {exc}"
            return False

        chunks = _split_tts_sentences(text)
        if not chunks or cancel_event.is_set():
            return False

        voice = _resolve_neural_voice(self.config.tts_voice, self.config.language)
        if len(chunks) == 1:
            audio_bytes = self._synthesize_edge_chunk(edge_tts, voice, chunks[0])
            if not audio_bytes or cancel_event.is_set():
                return False
            return self._play_mp3_bytes_mci(audio_bytes, cancel_event)

        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="edge-tts-prefetch") as pool:
            futures: list[Future[bytes | None]] = [
                pool.submit(self._synthesize_edge_chunk, edge_tts, voice, chunks[0]),
                pool.submit(self._synthesize_edge_chunk, edge_tts, voice, chunks[1]),
            ]
            for idx in range(len(chunks)):
                if cancel_event.is_set():
                    for fut in futures[idx:]:
                        fut.cancel()
                    return False
                if idx + 1 < len(chunks) and len(futures) <= idx + 1:
                    futures.append(
                        pool.submit(self._synthesize_edge_chunk, edge_tts, voice, chunks[idx + 1])
                    )
                try:
                    audio_bytes = futures[idx].result()
                except Exception as exc:
                    self.last_error = f"Edge TTS ({voice}): {type(exc).__name__}: {exc}"
                    audio_bytes = None
                if not audio_bytes or cancel_event.is_set():
                    for fut in futures[idx + 1 :]:
                        fut.cancel()
                    return False
                if not self._play_mp3_bytes_mci(audio_bytes, cancel_event):
                    for fut in futures[idx + 1 :]:
                        fut.cancel()
                    return False
        return not cancel_event.is_set()

    def _active_voice_profile(self) -> dict[str, Any]:
        profiles = getattr(self.config, "voice_profiles", None) or []
        active_audio = resolve_voice_audio_path(getattr(self.config, "local_voice_audio", "") or "")
        active_audio_norm = ""
        if active_audio:
            try:
                active_audio_norm = str(Path(active_audio).resolve()).lower()
            except OSError:
                active_audio_norm = active_audio.lower()
        active_voice_id = (getattr(self.config, "elevenlabs_voice_id", "") or "").strip()
        active_name = (getattr(self.config, "voice_profile_name", "") or "").strip().lower()
        for entry in profiles:
            if not isinstance(entry, dict):
                continue
            entry_audio = resolve_voice_audio_path(str(entry.get("audio") or ""))
            if active_audio_norm and entry_audio:
                try:
                    entry_audio_norm = str(Path(entry_audio).resolve()).lower()
                except OSError:
                    entry_audio_norm = entry_audio.lower()
                if entry_audio_norm == active_audio_norm:
                    return entry
            entry_vid = str(entry.get("voice_id") or "").strip()
            if active_voice_id and entry_vid == active_voice_id:
                return entry
            entry_name = str(entry.get("name") or "").strip().lower()
            if active_name and entry_name == active_name:
                return entry
        return {}

    def _speak_local_clone(self, text: str, cancel_event: threading.Event) -> bool:
        resolved_audio = resolve_voice_audio_path(self.config.local_voice_audio or "")
        audio_path = Path(resolved_audio) if resolved_audio else Path("")
        transcript = _sanitize_ref_transcript(self.config.local_voice_transcript or "")
        if not resolved_audio or not audio_path.is_file() or not transcript or cancel_event.is_set():
            if not cancel_event.is_set():
                self.last_error = "Falta el archivo de audio o la transcripción del perfil de voz local."
            return False
        try:
            qwen = importlib.import_module("qwen_tts")
            model_cls = getattr(qwen, "Qwen3TTSModel")
            if not hasattr(self, "_qwen_model") or self._qwen_model is None:
                self._qwen_model = model_cls.from_pretrained(
                    "Qwen/Qwen3-TTS-12Hz-0.6B-Base", device_map="cpu"
                )
            audio_lib = importlib.import_module("soundfile")
            wavs, sample_rate = self._qwen_model.generate_voice_clone(
                text=text, language="Spanish", ref_audio=str(audio_path),
                ref_text=transcript,
            )
            if cancel_event.is_set():
                return False
            with tempfile.NamedTemporaryFile(prefix="jarvis_local_voice_", suffix=".wav", delete=False) as tmp:
                tmp_path = Path(tmp.name)
            audio_lib.write(str(tmp_path), wavs[0], sample_rate)
            return self._play_wav_mci(tmp_path, cancel_event)
        except Exception as exc:
            self.last_error = f"Clonación local: {type(exc).__name__}: {exc}"
            return False
        finally:
            if "tmp_path" in locals() and tmp_path is not None:
                self._safe_delete(tmp_path)

    def _speak_elevenlabs(self, text: str, cancel_event: threading.Event) -> bool:
        api_key = (getattr(self.config, "elevenlabs_api_key", "") or "").strip()
        voice_id = (getattr(self.config, "elevenlabs_voice_id", "") or "").strip()
        if not api_key or not voice_id or cancel_event.is_set():
            if not api_key or not voice_id:
                self.last_elevenlabs_error = "Falta la clave API o el perfil clonado."
                self.last_error = self.last_elevenlabs_error
            return False
        tmp_path: Path | None = None
        try:
            profile = self._active_voice_profile()
            energy = str(
                getattr(self.config, "voice_energy", "")
                or profile.get("energy")
                or ""
            )
            style = _elevenlabs_style_for_energy(energy)
            audio = voice_elevenlabs.synthesize(text, voice_id, api_key, style=style)
            if cancel_event.is_set():
                return False
            with tempfile.NamedTemporaryFile(
                prefix="jarvis_elevenlabs_", suffix=".mp3", delete=False
            ) as tmp:
                tmp_path = Path(tmp.name)
                tmp.write(audio)
            return self._play_mp3_mci(tmp_path, cancel_event)
        except Exception as exc:
            self.last_elevenlabs_error = str(exc)
            self.last_error = self.last_elevenlabs_error
            return False
        finally:
            if tmp_path is not None:
                self._safe_delete(tmp_path)

    def _fish_reference_audio(self, path: Path) -> bytes:
        stat = path.stat()
        key = (str(path.resolve()), stat.st_mtime_ns, stat.st_size)
        if self._fish_reference_cache and self._fish_reference_cache[0] == key:
            return self._fish_reference_cache[1]
        raw = path.read_bytes()
        # Preprocesa WAV PCM mono 16-bit: recorte suave de silencio, remuestreo
        # con filtro anti-aliasing (FFT en numpy puro) y normalización de pico.
        try:
            np = importlib.import_module("numpy")
            with wave.open(io.BytesIO(raw), "rb") as source:
                channels = source.getnchannels()
                sampwidth = source.getsampwidth()
                rate = source.getframerate()
                nframes = source.getnframes()
                if channels == 1 and sampwidth == 2 and nframes > 0:
                    arr = np.frombuffer(source.readframes(nframes), dtype="<i2").astype(np.float64)
                    # 1. Recorte suave de silencio al inicio/final preservando ~150 ms.
                    peak_raw = float(np.max(np.abs(arr))) if arr.size else 0.0
                    if peak_raw > 1e-4:
                        thresh = max(12.0, peak_raw * 0.015)
                        active = np.flatnonzero(np.abs(arr) > thresh)
                        if active.size > 0:
                            pad = int(rate * 0.15)
                            start_idx = max(0, int(active[0]) - pad)
                            end_idx = min(arr.size, int(active[-1]) + 1 + pad)
                            arr = arr[start_idx:end_idx]
                    # 2. Remuestreo con anti-aliasing FFT si supera 24 kHz.
                    out_rate = rate
                    if rate > 24000 and arr.size > 0:
                        out_rate = 24000
                        target_count = int(round(arr.size * out_rate / rate))
                        if target_count > 1:
                            spec = np.fft.rfft(arr)
                            new_bins = target_count // 2 + 1
                            out_spec = spec[:new_bins].copy()
                            taper_start = int(new_bins * 0.92)
                            taper_len = new_bins - taper_start
                            if taper_len > 1:
                                ramp = 0.5 * (1.0 + np.cos(np.linspace(0.0, np.pi, taper_len)))
                                out_spec[taper_start:] *= ramp
                            if target_count % 2 == 0 and out_spec.size > 0:
                                out_spec[-1] = out_spec[-1].real
                            arr = np.fft.irfft(out_spec, n=target_count) * (target_count / arr.size)
                    # 3. Normalización limpia de pico (~0.89) sin clipping.
                    peak = float(np.max(np.abs(arr))) if arr.size else 0.0
                    if peak > 1e-4:
                        arr = arr * ((0.89 * 32767.0) / peak)
                    reduced = np.clip(np.round(arr), -32768.0, 32767.0).astype("<i2")
                    buffer = io.BytesIO()
                    with wave.open(buffer, "wb") as target:
                        target.setnchannels(1)
                        target.setsampwidth(2)
                        target.setframerate(out_rate)
                        target.writeframes(reduced.tobytes())
                    raw = buffer.getvalue()
        except Exception as exc:
            _logger.warning(
                "No se pudo preprocesar el audio de referencia %s: %s",
                path,
                exc,
            )
        self._fish_reference_cache = (key, raw)
        return raw

    def _stream_fish_voice(self, text: str, api_key: str, reference: bytes,
                           transcript: str, language: str,
                           cancel_event: threading.Event) -> bool | None:
        """Reproduce PCM al llegar. None indica que no se pudo abrir el dispositivo."""
        output = None
        try:
            sd = importlib.import_module("sounddevice")
            output = sd.RawOutputStream(samplerate=44100, channels=1, dtype="int16", latency="low")
            output.start()
        except Exception:
            if output is not None:
                output.close()
            return None
        received = 0
        remainder = b""
        try:
            for chunk in voice_fish.stream_pcm(text, api_key, reference, transcript, language):
                if cancel_event.is_set():
                    return False
                chunk = remainder + chunk
                size = len(chunk) - len(chunk) % 2
                remainder = chunk[size:]
                if size:
                    output.write(chunk[:size])
                    received += size
                    seconds = received / (44100 * 2)
                    self._report_progress(min(0.95, seconds / max(0.8, self._progress_text_length / 14.0)))
            if cancel_event.is_set() or not received:
                return False
            output.stop()
            self._report_progress(1.0)
            return True
        finally:
            try:
                if cancel_event.is_set():
                    output.abort()
                output.close()
            except Exception:
                pass

    def _speak_fish_free(self, text: str, cancel_event: threading.Event) -> bool:
        api_key = (getattr(self.config, "fish_api_key", "") or "").strip()
        resolved_audio = resolve_voice_audio_path(getattr(self.config, "local_voice_audio", "") or "")
        audio_path = Path(resolved_audio) if resolved_audio else Path("")
        transcript = _sanitize_ref_transcript(getattr(self.config, "local_voice_transcript", "") or "")
        if not api_key:
            self.last_fish_error = "Falta la clave API de Fish Audio."
            self.last_error = self.last_fish_error
            return False
        if not resolved_audio or not audio_path.is_file() or not transcript:
            self.last_fish_error = "Activa un perfil de voz con audio y transcripción antes de usar Fish Audio."
            self.last_error = self.last_fish_error
            return False
        tmp_path: Path | None = None
        try:
            if cancel_event.is_set():
                return False
            profile = self._active_voice_profile()
            raw_tag = str(
                getattr(self.config, "tts_style_tag", "")
                or profile.get("tts_style_tag")
                or ""
            )
            style_tag = _sanitize_fish_style_tag(raw_tag)
            spoken_text = f"[{style_tag}] {text}" if style_tag else text
            reference = self._fish_reference_audio(audio_path)
            language = (getattr(self.config, "language", "es") or "es").split("-")[0]
            streamed = self._stream_fish_voice(
                spoken_text, api_key, reference, transcript, language, cancel_event
            )
            if streamed is not None:
                return streamed
            audio = voice_fish.synthesize(
                spoken_text, api_key, reference, transcript,
                language=language,
            )
            if cancel_event.is_set():
                return False
            with tempfile.NamedTemporaryFile(prefix="jarvis_fish_free_", suffix=".mp3", delete=False) as tmp:
                tmp_path = Path(tmp.name)
                tmp.write(audio)
            return self._play_mp3_mci(tmp_path, cancel_event)
        except Exception as exc:
            self.last_fish_error = str(exc)
            self.last_error = self.last_fish_error
            return False
        finally:
            if tmp_path is not None:
                self._safe_delete(tmp_path)

    def _play_wav_mci(self, wav_path: Path, cancel_event: threading.Event) -> bool:
        if sys.platform != "win32":
            return False
        alias = f"jarvis_wav_{uuid.uuid4().hex[:10]}"
        safe_path = str(wav_path.resolve()).replace('"', "")
        opened = False
        try:
            rc, _ = _mci_send(f'open "{safe_path}" type waveaudio alias {alias}')
            if rc != 0:
                self.last_error = f"No se pudo abrir el audio WAV ({_mci_error_text(rc)})."
                return False
            opened = True
            if cancel_event.is_set():
                return False
            rc, _ = _mci_send(f"play {alias}")
            if rc != 0:
                self.last_error = f"No se pudo reproducir el audio WAV ({_mci_error_text(rc)})."
                return False
            started = time.monotonic()
            duration = self._mci_duration(alias)
            self._report_progress(0.0)
            while True:
                if cancel_event.is_set():
                    return False
                rc, status = _mci_send(f"status {alias} mode", buffer_size=64)
                if rc != 0:
                    break
                mode = status.strip().lower()
                if mode not in {"playing", "seeking"}:
                    break
                self._mci_progress(alias, duration, started)
                cancel_event.wait(0.02)
            self._report_progress(1.0)
            return not cancel_event.is_set()
        except Exception as exc:
            self.last_error = f"Error reproduciendo WAV: {type(exc).__name__}: {exc}"
            return False
        finally:
            if opened:
                _mci_send(f"stop {alias}")
                _mci_send(f"close {alias}")

    def _play_mp3_mci(self, mp3_path: Path, cancel_event: threading.Event) -> bool:
        """Reproduce un MP3 en Windows con winmm MCI desde el mismo hilo y permite stop()."""
        alias = f"asistente_tts_{uuid.uuid4().hex[:10]}"
        safe_path = str(mp3_path.resolve()).replace('"', "")
        opened = False
        try:
            rc, _ = _mci_send(f'open "{safe_path}" type mpegvideo alias {alias}')
            if rc != 0:
                self.last_error = f"No se pudo abrir el audio MP3 ({_mci_error_text(rc)})."
                return False
            opened = True

            if cancel_event.is_set():
                return False

            rc, _ = _mci_send(f"play {alias}")
            if rc != 0:
                self.last_error = f"No se pudo reproducir el audio MP3 ({_mci_error_text(rc)})."
                return False
            started = time.monotonic()
            duration = self._mci_duration(alias)
            self._report_progress(0.0)

            while True:
                if cancel_event.is_set():
                    return False
                rc, status = _mci_send(f"status {alias} mode", buffer_size=64)
                if rc != 0:
                    break
                mode = status.strip().lower()
                if mode not in {"playing", "seeking"}:
                    break
                self._mci_progress(alias, duration, started)
                cancel_event.wait(0.02)

            self._report_progress(1.0)
            return not cancel_event.is_set()
        except Exception as exc:
            self.last_error = f"Error reproduciendo MP3: {type(exc).__name__}: {exc}"
            return False
        finally:
            if opened:
                _mci_send(f"stop {alias}")
                _mci_send(f"close {alias}")

    def _speak_sapi(self, text: str, cancel_event: threading.Event) -> bool:
        """Motor offline garantizado en Windows via PowerShell System.Speech."""
        if not self._is_sapi_available():
            self.last_error = "Windows SAPI (PowerShell) no está disponible."
            return False

        # Trunca textos extremos para respetar límites de bloque de entorno Windows.
        safe_text = text[:16000]
        env = os.environ.copy()
        env["ASISTENTE_TTS_TEXT"] = safe_text
        env["ASISTENTE_TTS_VOICE"] = (self.config.tts_voice or "").replace("\x00", "")
        env["ASISTENTE_TTS_LANG"] = (self.config.language or "es-ES").replace("\x00", "")

        proc: subprocess.Popen[str] | None = None
        try:
            proc = subprocess.Popen(
                [
                    self._powershell_executable(),
                    "-NoProfile",
                    "-NonInteractive",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-Command",
                    _SAPI_SPEAK_SCRIPT,
                ],
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=_CREATE_NO_WINDOW,
            )
            with self._state_lock:
                self._active_process = proc

            started = time.monotonic()
            self._report_progress(0.0)

            while proc.poll() is None:
                if cancel_event.is_set():
                    try:
                        proc.terminate()
                        proc.wait(timeout=1.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                    except Exception:
                        pass
                    return False
                self._estimated_progress(started)
                cancel_event.wait(0.05)

            if cancel_event.is_set():
                return False
            if proc.returncode == 0:
                self._report_progress(1.0)
                return True
            detail = ""
            stderr_stream = getattr(proc, "stderr", None)
            if stderr_stream is not None:
                try:
                    raw_err = stderr_stream.read()
                    if isinstance(raw_err, str):
                        detail = " ".join(raw_err.strip().split())[:300]
                except Exception:
                    pass
            self.last_error = (
                f"Windows SAPI falló (código {proc.returncode}): {detail}"
                if detail
                else f"Windows SAPI falló (código {proc.returncode})."
            )
            return False
        except Exception as exc:
            self.last_error = f"Windows SAPI: {type(exc).__name__}: {exc}"
            return False
        finally:
            stderr_stream = getattr(proc, "stderr", None) if proc is not None else None
            if stderr_stream is not None:
                try:
                    stderr_stream.close()
                except Exception:
                    pass
            with self._state_lock:
                if self._active_process is proc:
                    self._active_process = None

    def _speak_pyttsx3(self, text: str, cancel_event: threading.Event) -> bool:
        try:
            pyttsx3 = importlib.import_module("pyttsx3")
        except Exception as exc:
            self.last_error = f"pyttsx3 no disponible: {exc}"
            return False

        engine = None
        try:
            engine = pyttsx3.init()
            with self._state_lock:
                self._active_pyttsx3 = engine

            if cancel_event.is_set():
                return False

            voice_pref = (self.config.tts_voice or "").strip().lower()
            lang_pref = (self.config.language or "es-ES").strip().lower()
            try:
                voices = engine.getProperty("voices") or []
                selected_id: str | None = None
                for v in voices:
                    name = str(getattr(v, "name", "")).lower()
                    vid = str(getattr(v, "id", ""))
                    if voice_pref and (voice_pref == name or voice_pref in name):
                        selected_id = vid
                        break
                if selected_id is None:
                    for v in voices:
                        name = str(getattr(v, "name", "")).lower()
                        vid = str(getattr(v, "id", ""))
                        if lang_pref in name or "spanish" in name or "español" in name or "es_" in vid.lower() or "es-" in vid.lower():
                            selected_id = vid
                            break
                if selected_id:
                    engine.setProperty("voice", selected_id)
            except Exception:
                pass

            engine.connect("started-word", lambda _name, location, length: self._report_progress((location + length) / max(1, len(text))))
            engine.say(text)
            self._report_progress(0.0)
            engine.runAndWait()
            if not cancel_event.is_set():
                self._report_progress(1.0)
            return not cancel_event.is_set()
        except Exception as exc:
            self.last_error = f"pyttsx3: {type(exc).__name__}: {exc}"
            return False
        finally:
            with self._state_lock:
                if self._active_pyttsx3 is engine:
                    self._active_pyttsx3 = None

    @staticmethod
    def _safe_delete(path: Path) -> None:
        for _ in range(5):
            try:
                if path.exists():
                    path.unlink()
                return
            except OSError:
                time.sleep(0.05)
