"""Soporte opcional de IA local sin API key (GGUF vía llama-cpp-python, Ollama y servidores OpenAI locales)."""

from __future__ import annotations

import atexit
import ctypes
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

from asistente_voz.config import _APP_ROOT

RECOMMENDED_GGUF_MODELS: list[dict[str, str]] = [
    {
        "id": "qwen2.5-1.5b-instruct",
        "label": "Qwen 2.5 1.5B Instruct (Q4_K_M — Recomendado, español fluido)",
        "filename": "qwen2.5-1.5b-instruct-q4_k_m.gguf",
        "url": "https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/qwen2.5-1.5b-instruct-q4_k_m.gguf",
        "size_label": "~1.0 GB",
    },
    {
        "id": "qwen2.5-0.5b-instruct",
        "label": "Qwen 2.5 0.5B Instruct (Q4_K_M — Ultraligero y rápido)",
        "filename": "qwen2.5-0.5b-instruct-q4_k_m.gguf",
        "url": "https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/main/qwen2.5-0.5b-instruct-q4_k_m.gguf",
        "size_label": "~400 MB",
    },
    {
        "id": "qwen2.5-3b-instruct",
        "label": "Qwen 2.5 3B Instruct (Q4_K_M — Mayor calidad, ~2 GB)",
        "filename": "qwen2.5-3b-instruct-q4_k_m.gguf",
        "url": "https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF/resolve/main/qwen2.5-3b-instruct-q4_k_m.gguf",
        "size_label": "~2.0 GB",
    },
]


def is_llama_cpp_available() -> bool:
    """Comprueba de forma segura si llama-cpp-python está disponible sin fallar si no existe."""
    if "llama_cpp" in sys.modules:
        return sys.modules["llama_cpp"] is not None
    try:
        return importlib.util.find_spec("llama_cpp") is not None
    except Exception:
        return False


def find_llama_server_executable() -> Path | None:
    """Busca el ejecutable llama-server.exe integrado o disponible en PATH."""
    candidates = (
        _APP_ROOT / "llama_runtime" / "llama-server.exe",
        _APP_ROOT / "runtime" / "llama" / "llama-server.exe",
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    which_path = shutil.which("llama-server")
    if which_path:
        found = Path(which_path)
        if found.is_file():
            return found
    return None


def _detect_total_ram_gb() -> float:
    if sys.platform == "win32":
        try:
            class _MemoryStatusEx(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = _MemoryStatusEx()
            stat.dwLength = ctypes.sizeof(_MemoryStatusEx)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return round(float(stat.ullTotalPhys) / (1024.0 ** 3), 1)
        except Exception:
            pass
    try:
        import psutil  # type: ignore[import-not-found]

        return round(float(psutil.virtual_memory().total) / (1024.0 ** 3), 1)
    except Exception:
        return 8.0


def _detect_vulkan_driver() -> bool:
    if sys.platform != "win32":
        return False
    try:
        ctypes.WinDLL("vulkan-1.dll")
        return True
    except OSError:
        return False


def detect_hardware_profile(
    cpu_threads: int | None = None,
    ram_gb: float | None = None,
    has_vulkan_driver: bool | None = None,
    has_vulkan_backend: bool | None = None,
) -> dict[str, Any]:
    """Detecta CPU, RAM y disponibilidad de GPU Vulkan para ajustar la IA local automáticamente."""
    threads_total = max(1, int(cpu_threads if cpu_threads is not None else (os.cpu_count() or 4)))
    total_ram = float(ram_gb if ram_gb is not None else _detect_total_ram_gb())

    if has_vulkan_driver is None:
        has_vulkan_driver = _detect_vulkan_driver()
    if has_vulkan_backend is None:
        exe = find_llama_server_executable()
        has_vulkan_backend = bool(exe is not None and (exe.parent / "ggml-vulkan.dll").is_file())

    vulkan_available = bool(has_vulkan_driver and has_vulkan_backend)

    if total_ram < 6.0 or threads_total <= 2:
        tier = "low"
        recommended_model_id = "qwen2.5-0.5b-instruct"
        n_ctx = 1536
        batch_size = 128
        threads = max(1, threads_total - 1)
    elif total_ram < 14.0 or (threads_total <= 4 and not vulkan_available):
        tier = "mid"
        recommended_model_id = "qwen2.5-1.5b-instruct"
        n_ctx = 2048
        batch_size = 256
        threads = max(2, min(6, threads_total - 1))
    else:
        tier = "high"
        recommended_model_id = "qwen2.5-3b-instruct"
        n_ctx = 4096 if vulkan_available else 3072
        batch_size = 512 if vulkan_available else 256
        threads = max(4, min(8, threads_total // 2 if threads_total >= 8 else threads_total - 1))

    gpu_layers = 99 if vulkan_available else 0
    mode_label = "GPU Vulkan + CPU" if vulkan_available else "CPU adaptativo"
    summary = (
        f"{threads_total} hilos · {total_ram:.1f} GB RAM · {mode_label} "
        f"(recomendado: {recommended_model_id})"
    )
    return {
        "cpu_threads": threads_total,
        "ram_gb": round(total_ram, 1),
        "has_vulkan_driver": bool(has_vulkan_driver),
        "has_vulkan_backend": bool(has_vulkan_backend),
        "vulkan_available": vulkan_available,
        "tier": tier,
        "recommended_model_id": recommended_model_id,
        "n_ctx": n_ctx,
        "batch_size": batch_size,
        "threads": threads,
        "gpu_layers": gpu_layers,
        "summary": summary,
    }


def get_recommended_gguf_model(
    preferred_model_id: str = "",
    profile: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Devuelve el modelo GGUF pedido si existe, o el recomendado para el hardware del PC."""
    key = (preferred_model_id or "").strip().lower()
    if key:
        for item in RECOMMENDED_GGUF_MODELS:
            if item["id"].lower() == key or item["filename"].lower() == key:
                return item
    hw = profile if profile is not None else detect_hardware_profile()
    rec_id = str(hw.get("recommended_model_id") or "").strip().lower()
    for item in RECOMMENDED_GGUF_MODELS:
        if item["id"].lower() == rec_id:
            return item
    return RECOMMENDED_GGUF_MODELS[0]


def is_local_gguf_runtime_available() -> bool:
    """Indica si existe un motor local capaz de ejecutar archivos .gguf."""
    return find_llama_server_executable() is not None or is_llama_cpp_available()


def get_default_models_dir(config_dir: Path | None = None) -> Path:
    """Devuelve la carpeta predeterminada para modelos GGUF locales (<app_root>/data/models)."""
    if config_dir is not None:
        return Path(config_dir) / "models"
    return _APP_ROOT / "data" / "models"


def list_gguf_models(models_dir: Path | None = None) -> list[Path]:
    """Lista los archivos .gguf disponibles en la carpeta de modelos."""
    target_dir = Path(models_dir) if models_dir is not None else get_default_models_dir()
    if not target_dir.is_dir():
        return []
    found: list[Path] = []
    try:
        for entry in target_dir.iterdir():
            if entry.is_file() and entry.suffix.lower() == ".gguf":
                found.append(entry)
    except OSError:
        return []
    return sorted(found, key=lambda p: p.name.lower())


def _find_recommended_model(model_id: str) -> dict[str, str]:
    key = (model_id or "").strip().lower()
    for item in RECOMMENDED_GGUF_MODELS:
        if item["id"].lower() == key or item["filename"].lower() == key:
            return item
    raise ValueError(f"Modelo GGUF recomendado desconocido: {model_id}")


def download_gguf_model(
    model_id: str,
    dest_dir: Path | None = None,
    on_progress: Callable[[int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> Path:
    """Descarga un modelo GGUF recomendado con escritura atómica en archivo temporal y renombrado."""
    entry = _find_recommended_model(model_id)
    target_dir = Path(dest_dir) if dest_dir is not None else get_default_models_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    final_path = target_dir / entry["filename"]

    req = urllib.request.Request(
        entry["url"],
        headers={"User-Agent": "Jarvis-VoiceAssistant/1.0"},
        method="GET",
    )

    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=target_dir,
            prefix=f".{entry['filename']}.",
            suffix=".tmp",
            delete=False,
        ) as temp_file:
            temp_path = Path(temp_file.name)
            with urllib.request.urlopen(req, timeout=30.0) as resp:
                raw_len = resp.headers.get("Content-Length") if resp.headers else None
                try:
                    total_bytes = int(raw_len) if raw_len else 0
                except (TypeError, ValueError):
                    total_bytes = 0

                downloaded = 0
                if on_progress is not None:
                    on_progress(downloaded, total_bytes)

                chunk_size = 256 * 1024
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        raise InterruptedError("Descarga cancelada por el usuario.")
                    chunk = resp.read(chunk_size)
                    if not chunk:
                        break
                    temp_file.write(chunk)
                    downloaded += len(chunk)
                    if on_progress is not None:
                        on_progress(downloaded, total_bytes)

            temp_file.flush()
            try:
                os.fsync(temp_file.fileno())
            except OSError:
                pass

        os.replace(temp_path, final_path)
        temp_path = None
        return final_path
    finally:
        if temp_path is not None and temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass


def _normalize_ollama_root(base_url: str) -> str:
    cleaned = (base_url or "http://127.0.0.1:11434").strip().rstrip("/")
    if cleaned.lower().endswith("/v1"):
        cleaned = cleaned[:-3].rstrip("/")
    return cleaned or "http://127.0.0.1:11434"


def detect_ollama_models(
    base_url: str = "http://127.0.0.1:11434", timeout: float = 2.5
) -> list[str]:
    """Consulta /api/tags en Ollama y devuelve los nombres de modelos instalados ([] si falla)."""
    root = _normalize_ollama_root(base_url)
    url = f"{root}/api/tags"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Jarvis-VoiceAssistant/1.0"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw_body = resp.read().decode("utf-8", errors="replace")
        parsed = json.loads(raw_body)
    except Exception:
        return []

    if not isinstance(parsed, dict):
        return []
    raw_models = parsed.get("models")
    if not isinstance(raw_models, list):
        return []

    seen: set[str] = set()
    names: list[str] = []
    for item in raw_models:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or item.get("model") or "").strip()
        if name and name not in seen:
            seen.add(name)
            names.append(name)
    return names


def detect_openai_server_models(base_url: str, timeout: float = 2.5) -> list[str]:
    """Consulta /models en un servidor OpenAI-compatible local ([] si falla)."""
    cleaned = (base_url or "").strip().rstrip("/")
    if not cleaned:
        return []
    url = f"{cleaned}/models"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Jarvis-VoiceAssistant/1.0"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw_body = resp.read().decode("utf-8", errors="replace")
        parsed = json.loads(raw_body)
    except Exception:
        return []

    if not isinstance(parsed, dict):
        return []

    seen: set[str] = set()
    names: list[str] = []
    raw_data = parsed.get("data")
    if isinstance(raw_data, list):
        for item in raw_data:
            if not isinstance(item, dict):
                continue
            model_id = str(item.get("id") or "").strip()
            if model_id and model_id not in seen:
                seen.add(model_id)
                names.append(model_id)
    elif isinstance(parsed.get("models"), list):
        for item in parsed["models"]:
            if not isinstance(item, dict):
                continue
            model_id = str(item.get("name") or item.get("id") or "").strip()
            if model_id and model_id not in seen:
                seen.add(model_id)
                names.append(model_id)
    return names


class LocalGGUFEngine:
    """Cargador thread-safe y cacheado de modelos GGUF con llama-cpp-python."""

    def __init__(
        self,
        model_path: Path | str = "",
        n_ctx: int = 2048,
        n_threads: int | None = None,
    ) -> None:
        self._lock = threading.Lock()
        self._default_model_path: str = str(model_path).strip() if model_path else ""
        self._loaded_path: str = ""
        self._n_ctx = int(n_ctx)
        self._n_threads = n_threads
        self._llm: Any = None

    def _resolve_target_path(self, model_path: Path | str | None) -> str:
        raw = str(model_path).strip() if model_path is not None else self._default_model_path
        if not raw:
            raise FileNotFoundError("No se especificó la ruta del modelo .gguf.")
        candidate = Path(raw)
        if not candidate.is_file():
            raise FileNotFoundError(f"No se encontró el archivo de modelo GGUF: {candidate}")
        return str(candidate.resolve())

    def _ensure_loaded_locked(self, model_path: Path | str | None = None) -> Any:
        resolved = self._resolve_target_path(model_path)
        if self._llm is not None and self._loaded_path == resolved:
            return self._llm

        self._unload_locked()
        if not is_llama_cpp_available():
            raise RuntimeError(
                "llama-cpp-python no está instalado. Instálalo o utiliza Ollama como motor local."
            )

        import llama_cpp  # type: ignore[import-not-found]

        llama_cls = getattr(llama_cpp, "Llama", None)
        if llama_cls is None:
            raise RuntimeError("El módulo llama_cpp no expone la clase Llama.")

        threads = self._n_threads or int(detect_hardware_profile()["threads"])
        self._llm = llama_cls(
            model_path=resolved,
            n_ctx=self._n_ctx,
            n_threads=threads,
            verbose=False,
        )
        self._loaded_path = resolved
        return self._llm

    def _unload_locked(self) -> None:
        if self._llm is not None:
            close_fn = getattr(self._llm, "close", None)
            if callable(close_fn):
                try:
                    close_fn()
                except Exception:
                    pass
        self._llm = None
        self._loaded_path = ""

    def load(self, model_path: Path | str | None = None) -> Any:
        """Carga el modelo GGUF (solo recarga si cambia la ruta)."""
        with self._lock:
            return self._ensure_loaded_locked(model_path)

    def chat_completion(
        self,
        messages: list[dict[str, str]],
        max_tokens: int = 512,
        temperature: float = 0.3,
        model_path: Path | str | None = None,
    ) -> str:
        """Ejecuta una completación de chat local y devuelve el contenido textual."""
        with self._lock:
            llm = self._ensure_loaded_locked(model_path)
            response = llm.create_chat_completion(
                messages=messages,
                max_tokens=max_tokens,
                temperature=temperature,
            )

        if not isinstance(response, dict):
            return ""
        choices = response.get("choices")
        if not isinstance(choices, list) or not choices:
            return ""
        first = choices[0]
        if not isinstance(first, dict):
            return ""
        message = first.get("message")
        if isinstance(message, dict):
            content = message.get("content")
            if isinstance(content, str):
                return content.strip()
        text = first.get("text")
        return text.strip() if isinstance(text, str) else ""

    def unload(self) -> None:
        """Libera de memoria el modelo GGUF cargado actualmente."""
        with self._lock:
            self._unload_locked()


class ManagedLlamaServer:
    """Gestor thread-safe de un subproceso local llama-server.exe para modelos GGUF."""

    def __init__(
        self,
        model_path: Path | str = "",
        n_ctx: int | None = None,
        n_threads: int | None = None,
        startup_timeout: float = 60.0,
    ) -> None:
        self._lock = threading.Lock()
        self._default_model_path: str = str(model_path).strip() if model_path else ""
        self._n_ctx: int | None = int(n_ctx) if n_ctx is not None else None
        self._n_threads: int | None = int(n_threads) if n_threads is not None else None
        self._auto_tune: bool = n_ctx is None and n_threads is None
        self._force_cpu: bool = False
        self._startup_timeout = float(startup_timeout)
        self._proc: subprocess.Popen[bytes] | None = None
        self._port: int = 0
        self._loaded_key: tuple[str, str] | None = None
        self._stderr_tail: deque[str] = deque(maxlen=30)
        self._stderr_thread: threading.Thread | None = None

    @staticmethod
    def _pick_free_port() -> int:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            return int(sock.getsockname()[1])

    def _resolve_target_path(self, model_path: Path | str | None) -> str:
        raw = str(model_path).strip() if model_path is not None else self._default_model_path
        if not raw:
            raise FileNotFoundError("No se especificó la ruta del modelo .gguf.")
        candidate = Path(raw)
        if not candidate.is_file():
            raise FileNotFoundError(f"No se encontró el archivo de modelo GGUF: {candidate}")
        return str(candidate.resolve())

    @staticmethod
    def _drain_stderr(stream: Any, buffer: deque[str]) -> None:
        try:
            readline = getattr(stream, "readline", None)
            if not callable(readline):
                return
            while True:
                raw_line = readline()
                if not raw_line or not isinstance(raw_line, (bytes, bytearray, str)):
                    break
                if isinstance(raw_line, (bytes, bytearray)):
                    line = raw_line.decode("utf-8", errors="replace").strip()
                else:
                    line = raw_line.strip()
                if line:
                    buffer.append(line)
        except Exception:
            pass
        finally:
            close_fn = getattr(stream, "close", None)
            if callable(close_fn):
                try:
                    close_fn()
                except Exception:
                    pass

    def _start_process_locked(
        self,
        exe: Path,
        resolved_model: str,
        key: tuple[str, str],
        ctx_size: int,
        threads: int,
        batch_size: int,
        use_gpu: bool,
    ) -> int:
        port = self._pick_free_port()
        cmd = [
            str(exe),
            "--model",
            resolved_model,
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--ctx-size",
            str(ctx_size),
            "--threads",
            str(threads),
            "--batch-size",
            str(batch_size),
        ]
        if use_gpu:
            cmd.extend(["--n-gpu-layers", "99"])
        else:
            cmd.extend(["--n-gpu-layers", "0"])
            if self._force_cpu:
                cmd.extend(["--device", "none"])

        stderr_buf: deque[str] = deque(maxlen=30)
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            cwd=str(exe.parent),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

        stderr_thread: threading.Thread | None = None
        if proc.stderr is not None:
            stderr_thread = threading.Thread(
                target=self._drain_stderr,
                args=(proc.stderr, stderr_buf),
                name="llama-server-stderr",
                daemon=True,
            )
            stderr_thread.start()

        self._proc = proc
        self._port = port
        self._loaded_key = key
        self._stderr_tail = stderr_buf
        self._stderr_thread = stderr_thread

        health_url = f"http://127.0.0.1:{port}/health"
        deadline = time.monotonic() + self._startup_timeout
        ready = False
        last_poll_err = ""
        while True:
            exit_code = proc.poll()
            if exit_code is not None:
                tail = " | ".join(list(stderr_buf)[-5:])
                self._unload_locked()
                detail = f" ({tail})" if tail else ""
                raise RuntimeError(
                    f"llama-server finalizó inesperadamente (código {exit_code}) al cargar el modelo{detail}."
                )
            try:
                req = urllib.request.Request(
                    health_url,
                    headers={"User-Agent": "Jarvis-VoiceAssistant/1.0"},
                    method="GET",
                )
                with urllib.request.urlopen(req, timeout=2.0) as resp:
                    status = getattr(resp, "status", None)
                    if not isinstance(status, int) or status == 200:
                        resp.read()
                        ready = True
                        break
            except urllib.error.HTTPError as exc:
                last_poll_err = f"HTTP {exc.code}"
            except Exception as exc:
                last_poll_err = str(exc)

            if time.monotonic() >= deadline:
                break
            time.sleep(0.25)

        if not ready:
            tail = " | ".join(list(stderr_buf)[-5:])
            self._unload_locked()
            detail = f" Último estado: {last_poll_err}." if last_poll_err else ""
            if tail:
                detail += f" Detalle: {tail}"
            raise TimeoutError(
                f"Tiempo de espera agotado ({int(self._startup_timeout)}s) iniciando llama-server.{detail}"
            )

        return port

    def _ensure_started_locked(self, model_path: Path | str | None = None) -> int:
        resolved_model = self._resolve_target_path(model_path)
        exe = find_llama_server_executable()
        if exe is None:
            raise RuntimeError(
                "No se encontró llama-server.exe para ejecutar modelos GGUF locales."
            )

        key = (str(exe), resolved_model)
        if self._proc is not None and self._loaded_key == key and self._proc.poll() is None:
            return self._port

        self._unload_locked()
        profile = detect_hardware_profile()
        ctx_size = self._n_ctx if self._n_ctx is not None else int(profile["n_ctx"])
        threads = self._n_threads if self._n_threads is not None else int(profile["threads"])
        batch_size = int(profile["batch_size"])
        use_gpu = bool(profile["vulkan_available"]) and not self._force_cpu

        try:
            return self._start_process_locked(
                exe, resolved_model, key, ctx_size, threads, batch_size, use_gpu
            )
        except (RuntimeError, TimeoutError):
            if not use_gpu:
                raise
            self._force_cpu = True
            return self._start_process_locked(
                exe, resolved_model, key, ctx_size, threads, batch_size, False
            )

    def chat_completion(
        self,
        messages: list[dict[str, str]],
        max_tokens: int = 280,
        temperature: float = 0.35,
        model_path: Path | str | None = None,
    ) -> str:
        """Ejecuta una completación de chat en llama-server y devuelve el texto generado."""
        with self._lock:
            port = self._ensure_started_locked(model_path)
            url = f"http://127.0.0.1:{port}/v1/chat/completions"
            payload = {
                "model": "local",
                "messages": messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
            }
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "User-Agent": "Jarvis-VoiceAssistant/1.0",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=120.0) as resp:
                raw_body = resp.read().decode("utf-8", errors="replace")

        parsed = json.loads(raw_body)
        if not isinstance(parsed, dict):
            return ""
        choices = parsed.get("choices")
        if not isinstance(choices, list) or not choices:
            return ""
        first = choices[0]
        if not isinstance(first, dict):
            return ""
        message = first.get("message")
        if isinstance(message, dict):
            content = message.get("content")
            if isinstance(content, str):
                return content.strip()
        text = first.get("text")
        return text.strip() if isinstance(text, str) else ""

    def _unload_locked(self) -> None:
        proc = self._proc
        self._proc = None
        self._port = 0
        self._loaded_key = None
        self._stderr_thread = None
        if proc is not None:
            try:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=3.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        try:
                            proc.wait(timeout=2.0)
                        except Exception:
                            pass
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            stderr = getattr(proc, "stderr", None)
            if stderr is not None:
                try:
                    stderr.close()
                except Exception:
                    pass

    def unload(self) -> None:
        """Detiene limpiamente el subproceso llama-server activo."""
        with self._lock:
            self._unload_locked()


_SHARED_GGUF_ENGINE = LocalGGUFEngine()
_SHARED_LLAMA_SERVER = ManagedLlamaServer()


def get_shared_gguf_engine() -> LocalGGUFEngine:
    """Devuelve la instancia compartida de LocalGGUFEngine para reutilizar el modelo en memoria."""
    return _SHARED_GGUF_ENGINE


def get_shared_llama_server() -> ManagedLlamaServer:
    """Devuelve la instancia compartida de ManagedLlamaServer para reutilizar el subproceso."""
    return _SHARED_LLAMA_SERVER


def shutdown_local_llm_runtime() -> None:
    """Detiene y libera los motores GGUF locales activos (llama-server y llama-cpp-python)."""
    try:
        _SHARED_LLAMA_SERVER.unload()
    except Exception:
        pass
    try:
        _SHARED_GGUF_ENGINE.unload()
    except Exception:
        pass


atexit.register(shutdown_local_llm_runtime)
