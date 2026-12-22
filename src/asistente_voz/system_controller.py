"""Native Windows system controls (volume, media keys, Spanish time/date) using ctypes."""

from __future__ import annotations

import ctypes
import re
import subprocess
import unicodedata
from datetime import datetime
from typing import Any, Callable

from asistente_voz.config import AssistantConfig
from asistente_voz.models import ActionResult

CREATE_NO_WINDOW: int = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Windows Virtual-Key codes for volume and media control
VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_PLAY_PAUSE = 0xB3

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002

DEFAULT_VOLUME_STEPS = 5
MAX_VOLUME_STEPS = 25

DIAS_SEMANA: tuple[str, ...] = (
    "lunes",
    "martes",
    "miércoles",
    "jueves",
    "viernes",
    "sábado",
    "domingo",
)

MESES: tuple[str, ...] = (
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)

ACTION_ALIASES: dict[str, str] = {
    "volume_up": "volume_up",
    "subir_volumen": "volume_up",
    "subir volumen": "volume_up",
    "vol_up": "volume_up",
    "volume_down": "volume_down",
    "bajar_volumen": "volume_down",
    "bajar volumen": "volume_down",
    "vol_down": "volume_down",
    "volume_mute": "volume_mute",
    "mute": "volume_mute",
    "silenciar": "volume_mute",
    "silencio": "volume_mute",
    "media_play_pause": "media_play_pause",
    "play_pause": "media_play_pause",
    "pausa": "media_play_pause",
    "reproducir": "media_play_pause",
    "media_next": "media_next",
    "next_track": "media_next",
    "siguiente": "media_next",
    "media_prev": "media_prev",
    "prev_track": "media_prev",
    "previous_track": "media_prev",
    "anterior": "media_prev",
    "time": "time",
    "hora": "time",
    "date": "date",
    "fecha": "date",
    "shutdown": "shutdown",
    "apagar": "shutdown",
    "apaga": "shutdown",
    "restart": "restart",
    "reiniciar": "restart",
    "reinicia": "restart",
    "sleep": "sleep",
    "suspender": "sleep",
    "suspende": "sleep",
    "dormir": "sleep",
    "cancel_shutdown": "cancel_shutdown",
    "cancelar_apagado": "cancel_shutdown",
    "cancela_apagado": "cancel_shutdown",
    "cancelar apagado": "cancel_shutdown",
    "cancela el apagado": "cancel_shutdown",
    "cancelar reinicio": "cancel_shutdown",
}


def _normalize(text: str) -> str:
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFKD", text)
    no_accents = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", no_accents.lower()).strip()


def format_spanish_time(now: datetime) -> str:
    """Format a datetime as natural Spanish speech/text for time of day."""
    hour = now.hour
    minute = now.minute
    minute_str = f"{minute:02d}"

    if hour == 0 and minute == 0:
        return "Son las 12:00 de la madrugada."
    if hour == 12 and minute == 0:
        return "Son las 12:00 del mediodía."

    if hour < 6:
        period = "de la madrugada"
    elif hour < 12:
        period = "de la mañana"
    elif hour < 20:
        period = "de la tarde"
    else:
        period = "de la noche"

    hour_12 = hour % 12 or 12
    verb = "Es la" if hour_12 == 1 else "Son las"
    return f"{verb} {hour_12}:{minute_str} {period}."


def format_spanish_date(now: datetime) -> str:
    """Format a datetime as natural Spanish date independent of Windows OS locale."""
    weekday = DIAS_SEMANA[now.weekday()]
    month = MESES[now.month - 1]
    return f"Hoy es {weekday} {now.day} de {month} de {now.year}."


class SystemController:
    """Executes native Windows system controls (volume, media, time, date) without external deps."""

    def __init__(
        self,
        config: AssistantConfig,
        now_provider: Callable[[], datetime] | None = None,
    ) -> None:
        self.config = config
        self._now_provider = now_provider or datetime.now

    def execute(self, action: str, value: str = "") -> ActionResult:
        """Execute a Windows system control action or time/date query."""
        norm = _normalize(action)
        canonical = ACTION_ALIASES.get(norm) or ACTION_ALIASES.get(
            norm.replace(" ", "_")
        )

        if canonical == "volume_up":
            steps = self._parse_steps(value, default=DEFAULT_VOLUME_STEPS)
            return self._send_media_action(
                canonical,
                VK_VOLUME_UP,
                steps,
                "Subiendo el volumen.",
            )

        if canonical == "volume_down":
            steps = self._parse_steps(value, default=DEFAULT_VOLUME_STEPS)
            return self._send_media_action(
                canonical,
                VK_VOLUME_DOWN,
                steps,
                "Bajando el volumen.",
            )

        if canonical == "volume_mute":
            return self._send_media_action(
                canonical,
                VK_VOLUME_MUTE,
                1,
                "Alternando silencio del volumen.",
            )

        if canonical == "media_play_pause":
            return self._send_media_action(
                canonical,
                VK_MEDIA_PLAY_PAUSE,
                1,
                "Alternando reproducción multimedia.",
            )

        if canonical == "media_next":
            return self._send_media_action(
                canonical,
                VK_MEDIA_NEXT_TRACK,
                1,
                "Pasando a la siguiente pista.",
            )

        if canonical == "media_prev":
            return self._send_media_action(
                canonical,
                VK_MEDIA_PREV_TRACK,
                1,
                "Volviendo a la pista anterior.",
            )

        if canonical == "time":
            now = self._now_provider()
            message = format_spanish_time(now)
            return ActionResult(
                ok=True,
                message=message,
                action="system_control",
                details={
                    "control": "time",
                    "time_24h": now.strftime("%H:%M"),
                    "hour": now.hour,
                    "minute": now.minute,
                },
            )

        if canonical == "date":
            now = self._now_provider()
            message = format_spanish_date(now)
            return ActionResult(
                ok=True,
                message=message,
                action="system_control",
                details={
                    "control": "date",
                    "date_iso": now.date().isoformat(),
                    "day": now.day,
                    "month": now.month,
                    "year": now.year,
                    "weekday": DIAS_SEMANA[now.weekday()],
                },
            )

        if canonical in ("shutdown", "restart", "cancel_shutdown", "sleep"):
            return self._execute_power_action(canonical)

        return ActionResult(
            ok=False,
            message=f"Control del sistema no reconocido: '{action}'.",
            action="system_control",
            details={"requested_action": action, "value": value},
        )

    def _execute_power_action(self, control_name: str) -> ActionResult:
        if control_name == "shutdown":
            return self._run_shutdown_command(
                ["shutdown", "/s", "/t", "15"],
                control_name="shutdown",
                ok_message=(
                    "¡Entendido! Apagaré el equipo en 15 segundos. "
                    "Si cambias de opinión, dime 'cancela el apagado'."
                ),
                fail_message="No pude programar el apagado del equipo en este momento.",
            )

        if control_name == "restart":
            return self._run_shutdown_command(
                ["shutdown", "/r", "/t", "15"],
                control_name="restart",
                ok_message=(
                    "¡Entendido! Reiniciaré el equipo en 15 segundos. "
                    "Puedes decirme 'cancela el apagado' para detenerlo."
                ),
                fail_message="No pude programar el reinicio del equipo en este momento.",
            )

        if control_name == "cancel_shutdown":
            return self._run_shutdown_command(
                ["shutdown", "/a"],
                control_name="cancel_shutdown",
                ok_message="¡Listo! Cancelé el apagado o reinicio programado.",
                fail_message="No había ningún apagado o reinicio pendiente por cancelar.",
            )

        # sleep
        try:
            powrprof: Any = ctypes.windll.powrprof  # type: ignore[attr-defined]
            ok = bool(powrprof.SetSuspendState(0, 1, 0))
            if ok:
                return ActionResult(
                    ok=True,
                    message="¡Hasta pronto! Suspendiendo el equipo.",
                    action="system_control",
                    details={"control": "sleep", "method": "powrprof"},
                )
        except Exception:
            pass

        try:
            completed = subprocess.run(
                ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
                creationflags=CREATE_NO_WINDOW,
            )
            if completed.returncode == 0:
                return ActionResult(
                    ok=True,
                    message="¡Hasta pronto! Suspendiendo el equipo.",
                    action="system_control",
                    details={"control": "sleep", "method": "rundll32"},
                )
            return ActionResult(
                ok=False,
                message="No pude suspender el equipo en este momento.",
                action="system_control",
                details={
                    "control": "sleep",
                    "returncode": completed.returncode,
                    "error": (completed.stderr or completed.stdout or "").strip(),
                },
            )
        except Exception as exc:
            return ActionResult(
                ok=False,
                message="No pude suspender el equipo en este momento.",
                action="system_control",
                details={"control": "sleep", "error": str(exc)},
            )

    def _run_shutdown_command(
        self,
        cmd: list[str],
        control_name: str,
        ok_message: str,
        fail_message: str,
    ) -> ActionResult:
        try:
            completed = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
                creationflags=CREATE_NO_WINDOW,
            )
        except Exception as exc:
            return ActionResult(
                ok=False,
                message=fail_message,
                action="system_control",
                details={"control": control_name, "error": str(exc)},
            )

        if completed.returncode == 0:
            return ActionResult(
                ok=True,
                message=ok_message,
                action="system_control",
                details={"control": control_name, "command": cmd},
            )

        return ActionResult(
            ok=False,
            message=fail_message,
            action="system_control",
            details={
                "control": control_name,
                "command": cmd,
                "returncode": completed.returncode,
                "error": (completed.stderr or completed.stdout or "").strip(),
            },
        )

    def _send_media_action(
        self, control_name: str, vk_code: int, repeat: int, message: str
    ) -> ActionResult:
        try:
            for _ in range(repeat):
                self._press_virtual_key(vk_code)
        except Exception as exc:
            return ActionResult(
                ok=False,
                message="No pude ejecutar ese control del sistema ahora mismo.",
                action="system_control",
                details={"control": control_name, "error": str(exc)},
            )

        return ActionResult(
            ok=True,
            message=message,
            action="system_control",
            details={"control": control_name, "vk_code": vk_code, "repeat": repeat},
        )

    @staticmethod
    def _parse_steps(value: str, default: int = DEFAULT_VOLUME_STEPS) -> int:
        raw = str(value or "").strip()
        if not raw:
            return default
        match = re.search(r"\d+", raw)
        if not match:
            return default
        parsed = int(match.group(0))
        if parsed <= 0:
            return default
        return min(parsed, MAX_VOLUME_STEPS)

    def _press_virtual_key(self, vk_code: int) -> None:
        """Press and release a Windows media/volume virtual key via user32.keybd_event."""
        user32: Any = ctypes.windll.user32  # type: ignore[attr-defined]
        user32.keybd_event(vk_code, 0, KEYEVENTF_EXTENDEDKEY, 0)
        user32.keybd_event(vk_code, 0, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0)
