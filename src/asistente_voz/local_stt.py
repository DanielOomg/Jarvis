"""Motor opcional de reconocimiento de voz (STT) 100% local y sin conexión.

Soporta dos backends intercambiables (detección automática o explícita):
- ``faster_whisper``: importación diferida de ``faster_whisper.WhisperModel`` con caché thread-safe.
- ``whisper_cpp``: ejecución silenciosa (``CREATE_NO_WINDOW``) de ``whisper-cli.exe`` / ``main.exe``
  sobre modelos GGML ``.bin`` locales.
"""

from __future__ import annotations

import importlib.util
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import wave
from pathlib import Path
from typing import Any

from asistente_voz.config import _APP_ROOT

try:
    import numpy as np  # type: ignore[import-not-found]
except Exception:
    np = None

SAMPLE_RATE = 16000
CHANNELS = 1
SAMPLE_WIDTH = 2  # PCM int16 (2 bytes por muestra)
DEFAULT_WHISPER_MODEL = "small"
DEFAULT_SUBPROCESS_TIMEOUT = 60.0

VALID_BACKENDS: tuple[str, ...] = ("auto", "faster_whisper", "whisper_cpp")

_BACKEND_ALIASES: dict[str, str] = {
    "": "auto",
    "auto": "auto",
    "faster_whisper": "faster_whisper",
    "faster-whisper": "faster_whisper",
    "fasterwhisper": "faster_whisper",
    "whisper_cpp": "whisper_cpp",
    "whisper-cpp": "whisper_cpp",
    "whisper.cpp": "whisper_cpp",
    "whispercpp": "whisper_cpp",
}

_WHISPER_CPP_BINARIES_WIN: tuple[str, ...] = (
    "whisper-cli.exe",
    "main.exe",
    "whisper-cli",
    "main",
)
_WHISPER_CPP_BINARIES_POSIX: tuple[str, ...] = (
    "whisper-cli",
    "main",
    "whisper-cli.exe",
    "main.exe",
)

_TIMESTAMP_PREFIX_RE = re.compile(
    r"^\[\d{2}:\d{2}:\d{2}[.,]\d{3}\s*-->\s*\d{2}:\d{2}:\d{2}[.,]\d{3}\]\s*"
)
_NOISE_TOKEN_RE = re.compile(
    r"^(?:\[(?:blank_audio|silence|no_speech|inaudible|music|música|musica|applause|laughter)\]"
    r"|\((?:blank audio|silence|silencio|inaudible|music|música|musica)\))$",
    re.IGNORECASE,
)
_DIAGNOSTIC_PREFIXES: tuple[str, ...] = (
    "whisper_",
    "system_info:",
    "main:",
    "ggml_",
    "output_",
    "encode_",
)


class LocalSTTError(RuntimeError):
    """Error controlado del motor de reconocimiento de voz local."""


def _normalize_backend(backend: str | None) -> str:
    raw = (backend or "auto").strip().lower()
    return _BACKEND_ALIASES.get(raw, raw)


def _normalize_whisper_language(language: str | None) -> str | None:
    """Convierte códigos como 'es-ES' o 'es_MX' al código ISO-639-1 que espera Whisper."""
    cleaned = (language or "").strip().lower()
    if not cleaned or cleaned in {"auto", "detect", "none"}:
        return None
    primary = re.split(r"[-_]", cleaned, maxsplit=1)[0].strip()
    return primary or None


def is_faster_whisper_available() -> bool:
    """Comprueba de forma segura si faster-whisper está instalado sin importarlo."""
    if "faster_whisper" in sys.modules:
        return sys.modules["faster_whisper"] is not None
    try:
        return importlib.util.find_spec("faster_whisper") is not None
    except Exception:
        return False


def get_default_whisper_models_dir(config_dir: Path | str | None = None) -> Path:
    """Devuelve la carpeta predeterminada para modelos Whisper GGML (.bin)."""
    if config_dir is not None:
        return Path(config_dir) / "models" / "whisper"
    return _APP_ROOT / "data" / "models" / "whisper"


def list_local_whisper_models(models_dir: Path | str | None = None) -> list[str]:
    """Lista los archivos de modelo Whisper GGML (.bin) disponibles en ``models_dir``."""
    target_dir = (
        Path(models_dir) if models_dir is not None else get_default_whisper_models_dir()
    )
    if not target_dir.is_dir():
        return []
    found: list[Path] = []
    try:
        for entry in target_dir.iterdir():
            if entry.is_file() and entry.suffix.lower() == ".bin":
                found.append(entry)
    except OSError:
        return []
    found.sort(key=lambda p: p.name.lower())
    return [str(p) for p in found]


def _binary_candidates() -> tuple[str, ...]:
    if sys.platform == "win32":
        return _WHISPER_CPP_BINARIES_WIN
    return _WHISPER_CPP_BINARIES_POSIX


def find_whisper_cpp_executable(binary_path: Path | str = "") -> Path | None:
    """Busca ``whisper-cli.exe`` o ``main.exe`` en ruta configurada, runtime o junto al exe."""
    raw = str(binary_path).strip() if binary_path else ""
    names = _binary_candidates()

    if raw:
        configured = Path(raw)
        if configured.is_file():
            return configured
        if configured.is_dir():
            for name in names:
                candidate = configured / name
                if candidate.is_file():
                    return candidate
        return None

    exe_dir = Path(sys.executable).resolve().parent
    search_dirs: list[Path] = [
        _APP_ROOT / "runtime" / "whisper",
        _APP_ROOT / "whisper_runtime",
        exe_dir,
        exe_dir / "runtime" / "whisper",
    ]
    seen_dirs: set[Path] = set()
    for directory in search_dirs:
        try:
            resolved_dir = directory.resolve()
        except OSError:
            resolved_dir = directory
        if resolved_dir in seen_dirs:
            continue
        seen_dirs.add(resolved_dir)
        for name in names:
            candidate = directory / name
            if candidate.is_file():
                return candidate

    # En PATH solo buscamos whisper-cli (nunca 'main' genérico para evitar falsos positivos).
    for which_name in ("whisper-cli.exe", "whisper-cli"):
        which_path = shutil.which(which_name)
        if which_path:
            found = Path(which_path)
            if found.is_file():
                return found

    return None


def find_whisper_cpp_model(
    model: str = DEFAULT_WHISPER_MODEL,
    model_path: Path | str = "",
    models_dir: Path | str | None = None,
) -> Path | None:
    """Localiza un archivo de modelo GGML ``.bin`` para whisper.cpp."""
    raw_path = str(model_path).strip() if model_path else ""
    search_dir: Path | None = None

    if raw_path:
        configured = Path(raw_path)
        if configured.is_file():
            return configured
        if configured.is_dir():
            search_dir = configured
        else:
            return None
    else:
        search_dir = (
            Path(models_dir)
            if models_dir is not None
            else get_default_whisper_models_dir()
        )

    available = [Path(p) for p in list_local_whisper_models(search_dir)]
    if not available:
        return None

    key = (model or "").strip().lower()
    if key:
        for candidate in available:
            if candidate.name.lower() == key:
                return candidate
        for candidate in available:
            name_lower = candidate.name.lower()
            if name_lower in {f"ggml-{key}.bin", f"{key}.bin"}:
                return candidate
        for candidate in available:
            stem_lower = candidate.stem.lower()
            if stem_lower.startswith(f"ggml-{key}") or stem_lower.startswith(key):
                return candidate
        for candidate in available:
            if key in candidate.stem.lower():
                return candidate

    return available[0]


def parse_whisper_cpp_output(stdout: str) -> str:
    """Limpia la salida estándar de whisper.cpp eliminando timestamps, logs y tokens vacíos."""
    if not stdout:
        return ""

    parts: list[str] = []
    for raw_line in stdout.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        lower = line.lower()
        if any(lower.startswith(prefix) for prefix in _DIAGNOSTIC_PREFIXES):
            continue
        line = _TIMESTAMP_PREFIX_RE.sub("", line).strip()
        if not line or _NOISE_TOKEN_RE.match(line):
            continue
        parts.append(line)

    cleaned = " ".join(parts)
    return " ".join(cleaned.split()).strip()


def _write_pcm_to_temp_wav(
    pcm_bytes: bytes,
    sample_rate: int = SAMPLE_RATE,
    channels: int = CHANNELS,
    sample_width: int = SAMPLE_WIDTH,
) -> Path:
    """Guarda bytes PCM en un archivo WAV temporal y devuelve su ruta."""
    frame_size = channels * sample_width
    usable_len = len(pcm_bytes) - (len(pcm_bytes) % frame_size)
    usable_bytes = pcm_bytes[:usable_len]

    with tempfile.NamedTemporaryFile(
        prefix="jarvis_local_stt_",
        suffix=".wav",
        delete=False,
    ) as tmp_file:
        tmp_path = Path(tmp_file.name)

    try:
        with wave.open(str(tmp_path), "wb") as wav_file:
            wav_file.setnchannels(channels)
            wav_file.setsampwidth(sample_width)
            wav_file.setframerate(sample_rate)
            wav_file.writeframes(usable_bytes)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise

    return tmp_path


def _clean_transcript_text(text: str) -> str:
    cleaned = " ".join((text or "").split()).strip()
    if not cleaned or _NOISE_TOKEN_RE.match(cleaned):
        return ""
    return cleaned


class LocalSTTEngine:
    """Motor STT local offline con soporte para faster-whisper y whisper.cpp."""

    def __init__(
        self,
        backend: str = "auto",
        model: str = DEFAULT_WHISPER_MODEL,
        model_path: Path | str = "",
        binary_path: Path | str = "",
        language: str = "es",
        device: str = "cpu",
        compute_type: str = "int8",
        models_dir: Path | str | None = None,
        timeout: float = DEFAULT_SUBPROCESS_TIMEOUT,
    ) -> None:
        self.backend = _normalize_backend(backend)
        self.model = (model or DEFAULT_WHISPER_MODEL).strip() or DEFAULT_WHISPER_MODEL
        self.model_path = str(model_path).strip() if model_path else ""
        self.binary_path = str(binary_path).strip() if binary_path else ""
        self.language = (language or "es").strip()
        self.device = (device or "cpu").strip() or "cpu"
        self.compute_type = (compute_type or "int8").strip() or "int8"
        self.models_dir: Path | None = Path(models_dir) if models_dir is not None else None
        self.timeout = max(5.0, float(timeout))
        self.last_error: str = ""

        self._lock = threading.Lock()
        self._fw_model: Any = None
        self._fw_cache_key: tuple[str, str, str] | None = None

    def _effective_models_dir(self) -> Path:
        if self.model_path:
            configured = Path(self.model_path)
            if configured.is_dir():
                return configured
        if self.models_dir is not None:
            return self.models_dir
        return get_default_whisper_models_dir()

    def _faster_whisper_ready(self) -> tuple[bool, str]:
        if not is_faster_whisper_available():
            return (
                False,
                "faster-whisper no está instalado. Instálalo con 'pip install faster-whisper' "
                "o configura whisper.cpp con un modelo .bin.",
            )
        if self.model_path:
            target = Path(self.model_path)
            if not target.exists():
                return (
                    False,
                    f"No se encontró la ruta de modelo configurada para faster-whisper: {target}",
                )
            if target.is_file() and target.suffix.lower() == ".bin":
                return (
                    False,
                    "faster-whisper no carga archivos GGML .bin directamente; "
                    "usa el backend 'whisper_cpp' o indica una carpeta de modelo CTranslate2.",
                )
        return (True, "")

    def _whisper_cpp_ready(self) -> tuple[bool, Path | None, Path | None, str]:
        binary = find_whisper_cpp_executable(self.binary_path)
        model_file = find_whisper_cpp_model(
            model=self.model,
            model_path=self.model_path,
            models_dir=self.models_dir,
        )
        if binary is None and model_file is None:
            return (
                False,
                None,
                None,
                "No se encontró el ejecutable de whisper.cpp (whisper-cli.exe/main.exe) "
                "ni ningún modelo GGML (.bin) en data/models/whisper/.",
            )
        if binary is None:
            return (
                False,
                None,
                model_file,
                "No se encontró whisper-cli.exe ni main.exe en runtime/whisper/, "
                "junto al ejecutable ni en la ruta configurada.",
            )
        if model_file is None:
            return (
                False,
                binary,
                None,
                "No se encontró ningún modelo GGML (.bin) de Whisper en data/models/whisper/ "
                "ni en la ruta configurada.",
            )
        return (True, binary, model_file, "")

    def _resolve_backend(self) -> tuple[str, str]:
        if self.backend not in VALID_BACKENDS:
            return (
                "none",
                f"Backend STT local desconocido: '{self.backend}'. "
                "Usa 'auto', 'faster_whisper' o 'whisper_cpp'.",
            )

        fw_ok, fw_err = self._faster_whisper_ready()
        wcpp_ok, _, _, wcpp_err = self._whisper_cpp_ready()

        if self.backend == "faster_whisper":
            return ("faster_whisper", "") if fw_ok else ("none", fw_err)

        if self.backend == "whisper_cpp":
            return ("whisper_cpp", "") if wcpp_ok else ("none", wcpp_err)

        # Modo automático: si se configuró binario o modelo .bin, prioriza whisper_cpp.
        prefer_wcpp = bool(self.binary_path) or self.model_path.lower().endswith(".bin")
        if prefer_wcpp:
            if wcpp_ok:
                return ("whisper_cpp", "")
            if fw_ok:
                return ("faster_whisper", "")
            return ("none", wcpp_err)

        if fw_ok:
            return ("faster_whisper", "")
        if wcpp_ok:
            return ("whisper_cpp", "")

        return (
            "none",
            "No hay ningún motor STT local disponible. Instala 'faster-whisper' o coloca "
            "whisper-cli.exe en runtime/whisper/ junto a un modelo .bin en data/models/whisper/.",
        )

    def is_available(self) -> bool:
        """Indica si el motor STT local está listo para transcribir sin conexión."""
        backend, _ = self._resolve_backend()
        return backend != "none"

    def get_status(self) -> dict[str, Any]:
        """Devuelve un diagnóstico completo del STT local sin lanzar excepciones."""
        fw_ok, _ = self._faster_whisper_ready()
        wcpp_ok, wcpp_binary, wcpp_model, _ = self._whisper_cpp_ready()
        active_backend, error = self._resolve_backend()

        available_backends: list[str] = []
        if fw_ok:
            available_backends.append("faster_whisper")
        if wcpp_ok:
            available_backends.append("whisper_cpp")

        detected_models = list_local_whisper_models(self._effective_models_dir())
        if wcpp_model is not None and str(wcpp_model) not in detected_models:
            detected_models.insert(0, str(wcpp_model))

        if active_backend == "faster_whisper":
            target = self.model_path or self.model
            status_text = (
                f"STT local listo (faster-whisper · modelo {target} · "
                f"{self.device}/{self.compute_type})."
            )
        elif active_backend == "whisper_cpp":
            model_name = wcpp_model.name if wcpp_model is not None else self.model
            bin_name = wcpp_binary.name if wcpp_binary is not None else "whisper-cli"
            status_text = f"STT local listo (whisper.cpp · {bin_name} · {model_name})."
        else:
            status_text = f"STT local no disponible: {error}"

        return {
            "available": active_backend != "none",
            "backend": active_backend,
            "configured_backend": self.backend,
            "available_backends": available_backends,
            "faster_whisper_available": fw_ok,
            "whisper_cpp_available": wcpp_ok,
            "whisper_cpp_binary": str(wcpp_binary) if wcpp_binary is not None else "",
            "whisper_cpp_model": str(wcpp_model) if wcpp_model is not None else "",
            "detected_models": detected_models,
            "model": self.model,
            "model_path": self.model_path,
            "language": self.language,
            "device": self.device,
            "compute_type": self.compute_type,
            "status_text": status_text,
            "error": error,
            "last_error": self.last_error,
        }

    def _get_faster_whisper_model_locked(self) -> Any:
        target = self.model_path or self.model
        cache_key = (target, self.device, self.compute_type)
        if self._fw_model is not None and self._fw_cache_key == cache_key:
            return self._fw_model

        if not is_faster_whisper_available():
            raise LocalSTTError(
                "faster-whisper no está instalado. Instálalo o utiliza whisper.cpp."
            )

        try:
            import faster_whisper  # type: ignore[import-not-found]
        except Exception as exc:
            raise LocalSTTError(f"No se pudo importar faster-whisper: {exc}") from exc

        model_cls = getattr(faster_whisper, "WhisperModel", None)
        if model_cls is None:
            raise LocalSTTError("El módulo faster_whisper no expone la clase WhisperModel.")

        try:
            self._fw_model = model_cls(
                target,
                device=self.device,
                compute_type=self.compute_type,
            )
            self._fw_cache_key = cache_key
            return self._fw_model
        except Exception as exc:
            self._fw_model = None
            self._fw_cache_key = None
            raise LocalSTTError(
                f"No se pudo cargar el modelo local faster-whisper '{target}': {exc}"
            ) from exc

    def unload(self) -> None:
        """Libera de memoria el modelo faster-whisper en caché."""
        with self._lock:
            self._fw_model = None
            self._fw_cache_key = None

    def _transcribe_with_faster_whisper(self, audio: str | Any) -> str:
        lang = _normalize_whisper_language(self.language)
        with self._lock:
            model = self._get_faster_whisper_model_locked()
            try:
                kwargs: dict[str, Any] = {"beam_size": 1, "vad_filter": True}
                if lang is not None:
                    kwargs["language"] = lang
                try:
                    result = model.transcribe(audio, **kwargs)
                except TypeError:
                    fallback_kwargs: dict[str, Any] = {}
                    if lang is not None:
                        fallback_kwargs["language"] = lang
                    result = model.transcribe(audio, **fallback_kwargs)

                segments = result[0] if isinstance(result, tuple) else result
                chunks: list[str] = []
                for segment in segments or ():
                    if isinstance(segment, dict):
                        txt = str(segment.get("text", "")).strip()
                    elif isinstance(segment, str):
                        txt = segment.strip()
                    else:
                        txt = str(getattr(segment, "text", "")).strip()
                    if txt:
                        chunks.append(txt)
            except LocalSTTError:
                raise
            except Exception as exc:
                self.last_error = f"Error transcribiendo con faster-whisper: {exc}"
                raise LocalSTTError(self.last_error) from exc

        self.last_error = ""
        return _clean_transcript_text(" ".join(chunks))

    def _transcribe_with_whisper_cpp(self, wav_path: Path) -> str:
        ok, binary, model_file, err = self._whisper_cpp_ready()
        if not ok or binary is None or model_file is None:
            self.last_error = err
            raise LocalSTTError(err)

        cmd: list[str] = [
            str(binary),
            "-m",
            str(model_file),
            "-f",
            str(wav_path),
            "-nt",
        ]
        lang = _normalize_whisper_language(self.language)
        if lang is not None:
            cmd.extend(["-l", lang])

        try:
            completed = subprocess.run(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=str(binary.parent),
                timeout=self.timeout,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired as exc:
            self.last_error = (
                f"Tiempo de espera agotado ({int(self.timeout)}s) al transcribir con whisper.cpp."
            )
            raise LocalSTTError(self.last_error) from exc
        except OSError as exc:
            self.last_error = f"No se pudo ejecutar whisper.cpp ({binary.name}): {exc}"
            raise LocalSTTError(self.last_error) from exc

        raw_stdout = completed.stdout
        stdout_text = (
            raw_stdout.decode("utf-8", errors="replace")
            if isinstance(raw_stdout, (bytes, bytearray))
            else str(raw_stdout or "")
        )
        raw_stderr = completed.stderr
        stderr_text = (
            raw_stderr.decode("utf-8", errors="replace")
            if isinstance(raw_stderr, (bytes, bytearray))
            else str(raw_stderr or "")
        )

        if completed.returncode != 0:
            detail = " ".join(stderr_text.strip().splitlines()[-3:]).strip()
            suffix = f" ({detail})" if detail else ""
            self.last_error = (
                f"whisper.cpp falló con código {completed.returncode}{suffix}."
            )
            raise LocalSTTError(self.last_error)

        self.last_error = ""
        return parse_whisper_cpp_output(stdout_text)

    def transcribe_wav(self, wav_path: Path | str) -> str:
        """Transcribe un archivo WAV local usando el backend configurado."""
        target = Path(wav_path)
        if not target.is_file():
            self.last_error = f"No se encontró el archivo de audio WAV: {target}"
            raise FileNotFoundError(self.last_error)

        backend, err = self._resolve_backend()
        if backend == "none":
            self.last_error = err
            raise LocalSTTError(err)

        if backend == "faster_whisper":
            return self._transcribe_with_faster_whisper(str(target))
        return self._transcribe_with_whisper_cpp(target)

    def transcribe_pcm(
        self,
        pcm_bytes: bytes,
        sample_rate: int = SAMPLE_RATE,
        channels: int = CHANNELS,
        sample_width: int = SAMPLE_WIDTH,
    ) -> str:
        """Transcribe audio PCM sin cabecera (por defecto 16 kHz mono int16)."""
        if sample_rate <= 0:
            raise ValueError("La frecuencia de muestreo (sample_rate) debe ser mayor que 0.")
        if channels <= 0:
            raise ValueError("El número de canales (channels) debe ser mayor que 0.")
        if sample_width not in (1, 2, 3, 4):
            raise ValueError("El ancho de muestra (sample_width) debe ser 1, 2, 3 o 4 bytes.")

        if not pcm_bytes:
            return ""
        frame_size = channels * sample_width
        if len(pcm_bytes) < frame_size:
            return ""

        backend, err = self._resolve_backend()
        if backend == "none":
            self.last_error = err
            raise LocalSTTError(err)

        if (
            backend == "faster_whisper"
            and np is not None
            and sample_rate == SAMPLE_RATE
            and channels == 1
            and sample_width == 2
        ):
            usable_len = len(pcm_bytes) - (len(pcm_bytes) % 2)
            audio_f32 = (
                np.frombuffer(pcm_bytes[:usable_len], dtype=np.int16).astype(np.float32)
                / 32768.0
            )
            return self._transcribe_with_faster_whisper(audio_f32)

        tmp_wav = _write_pcm_to_temp_wav(
            pcm_bytes,
            sample_rate=sample_rate,
            channels=channels,
            sample_width=sample_width,
        )
        try:
            return self.transcribe_wav(tmp_wav)
        finally:
            try:
                tmp_wav.unlink(missing_ok=True)
            except OSError:
                pass
