"""Timers, alarms, Pomodoro sessions, and Windows notifications."""

from __future__ import annotations

import base64
import re
import subprocess
import threading
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Callable

CREATE_NO_WINDOW: int = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_STANDALONE_DURATION_PHRASES: tuple[tuple[re.Pattern[str], int], ...] = (
    (re.compile(r"\btres\s+cuartos\s+de\s+hora\b"), 2700),
    (re.compile(r"\b(?:un\s+)?cuarto\s+de\s+hora\b"), 900),
    (re.compile(r"\bmedia\s+hora\b"), 1800),
    (re.compile(r"\bmedio\s+minuto\b"), 30),
)

_SPANISH_UNITS: dict[str, int] = {
    "cero": 0,
    "un": 1,
    "uno": 1,
    "una": 1,
    "dos": 2,
    "tres": 3,
    "cuatro": 4,
    "cinco": 5,
    "seis": 6,
    "siete": 7,
    "ocho": 8,
    "nueve": 9,
    "diez": 10,
    "once": 11,
    "doce": 12,
    "trece": 13,
    "catorce": 14,
    "quince": 15,
    "dieciseis": 16,
    "diecisiete": 17,
    "dieciocho": 18,
    "diecinueve": 19,
    "veinte": 20,
    "veintiun": 21,
    "veintiuno": 21,
    "veintiuna": 21,
    "veintidos": 22,
    "veintitres": 23,
    "veinticuatro": 24,
    "veinticinco": 25,
    "veintiseis": 26,
    "veintisiete": 27,
    "veintiocho": 28,
    "veintinueve": 29,
}

_SPANISH_TENS: dict[str, int] = {
    "treinta": 30,
    "cuarenta": 40,
    "cincuenta": 50,
    "sesenta": 60,
    "setenta": 70,
    "ochenta": 80,
    "noventa": 90,
}

_COMPOUND_TENS_RE = re.compile(
    r"\b(" + "|".join(_SPANISH_TENS.keys()) + r")\s+y\s+(un|uno|una|dos|tres|cuatro|cinco|seis|siete|ocho|nueve)\b"
)
_SINGLE_WORD_NUM_RE = re.compile(
    r"\b("
    + "|".join(
        sorted(
            list(_SPANISH_UNITS.keys()) + list(_SPANISH_TENS.keys()),
            key=len,
            reverse=True,
        )
    )
    + r")\b"
)

_UNIT_MULTIPLIERS: dict[str, int] = {
    "h": 3600,
    "hr": 3600,
    "hrs": 3600,
    "hora": 3600,
    "horas": 3600,
    "m": 60,
    "min": 60,
    "mins": 60,
    "minuto": 60,
    "minutos": 60,
    "s": 1,
    "seg": 1,
    "segs": 1,
    "segundo": 1,
    "segundos": 1,
}

_DURATION_PART_RE = re.compile(
    r"(?<!\w)(\d+(?:[.,]\d+)?)\s*(horas?|hrs?|h|minutos?|mins?|m|segundos?|segs?|s)\b"
    r"(?:\s+y\s+(medi[oa]|cuarto))?"
)


def _normalize(text: str) -> str:
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFKD", text)
    no_accents = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", no_accents.lower()).strip()


def _replace_spanish_numbers(norm_text: str) -> str:
    def _compound_sub(match: re.Match[str]) -> str:
        tens = _SPANISH_TENS[match.group(1)]
        unit = _SPANISH_UNITS[match.group(2)]
        return str(tens + unit)

    text = _COMPOUND_TENS_RE.sub(_compound_sub, norm_text)

    def _single_sub(match: re.Match[str]) -> str:
        word = match.group(1)
        if word in _SPANISH_TENS:
            return str(_SPANISH_TENS[word])
        return str(_SPANISH_UNITS[word])

    return _SINGLE_WORD_NUM_RE.sub(_single_sub, text)


def parse_spanish_duration(text: str) -> int | None:
    """Parse a Spanish duration expression into total seconds, or None if invalid."""
    norm = _normalize(text)
    if not norm:
        return None

    total_seconds = 0.0

    # Handle standalone fractional phrases first and remove them to avoid double counting.
    working = norm
    for pattern, secs in _STANDALONE_DURATION_PHRASES:
        if pattern.search(working):
            total_seconds += secs
            working = pattern.sub(" ", working)

    working = _replace_spanish_numbers(working)

    for match in _DURATION_PART_RE.finditer(working):
        raw_num = match.group(1).replace(",", ".")
        unit = match.group(2)
        fraction = match.group(3)
        multiplier = _UNIT_MULTIPLIERS[unit]
        total_seconds += float(raw_num) * multiplier
        if fraction:
            if fraction.startswith("medi"):
                total_seconds += multiplier * 0.5
            elif fraction == "cuarto":
                total_seconds += multiplier * 0.25

    result = int(round(total_seconds))
    return result if result > 0 else None


def format_duration_spanish(seconds: int) -> str:
    """Format a positive number of seconds in natural Spanish."""
    total = max(0, int(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    parts: list[str] = []
    if hours:
        parts.append("1 hora" if hours == 1 else f"{hours} horas")
    if minutes:
        parts.append("1 minuto" if minutes == 1 else f"{minutes} minutos")
    if secs or not parts:
        parts.append("1 segundo" if secs == 1 else f"{secs} segundos")
    if len(parts) == 1:
        return parts[0]
    if len(parts) == 2:
        return f"{parts[0]} y {parts[1]}"
    return f"{parts[0]}, {parts[1]} y {parts[2]}"


def _escape_ps_single_quoted(value: str) -> str:
    return value.replace("'", "''")


def send_windows_notification(title: str, message: str) -> bool:
    """Show a native Windows balloon notification without external dependencies."""
    safe_title = _escape_ps_single_quoted(title or "Jarvis")
    safe_msg = _escape_ps_single_quoted(message or "")
    ps_script = (
        "Add-Type -AssemblyName System.Windows.Forms; "
        "Add-Type -AssemblyName System.Drawing; "
        "$n = New-Object System.Windows.Forms.NotifyIcon; "
        "$n.Icon = [System.Drawing.SystemIcons]::Information; "
        "$n.BalloonTipTitle = '" + safe_title + "'; "
        "$n.BalloonTipText = '" + safe_msg + "'; "
        "$n.Visible = $true; "
        "$n.ShowBalloonTip(5000); "
        "Start-Sleep -Milliseconds 1500; "
        "$n.Dispose()"
    )
    encoded = base64.b64encode(ps_script.encode("utf-16-le")).decode("ascii")
    try:
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-EncodedCommand", encoded],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=6,
            creationflags=CREATE_NO_WINDOW,
        )
        return completed.returncode == 0
    except Exception:
        return False


@dataclass
class _TimerEntry:
    id: str
    kind: str  # "timer" | "alarm"
    label: str
    duration_seconds: int
    trigger_at: datetime
    timer: threading.Timer


@dataclass
class _PomodoroState:
    work_min: int
    break_min: int
    cycles: int
    current_cycle: int
    phase: str  # "work" | "break"
    trigger_at: datetime
    timer: threading.Timer


class TimerManager:
    """Manages countdown timers, wall-clock alarms, and Pomodoro sessions."""

    def __init__(
        self,
        on_notify: Callable[[str, str], None] | None = None,
        notify_windows: bool = True,
        now_provider: Callable[[], datetime] | None = None,
    ) -> None:
        self._on_notify = on_notify
        self._notify_windows = notify_windows
        self._now_provider = now_provider or datetime.now
        self._lock = threading.RLock()
        self._entries: dict[str, _TimerEntry] = {}
        self._counter = 0
        self._pomodoro: _PomodoroState | None = None

    def _next_id(self, prefix: str) -> str:
        self._counter += 1
        return f"{prefix}-{self._counter}"

    def _dispatch_notification(self, title: str, spoken_message: str) -> None:
        if self._notify_windows:
            try:
                send_windows_notification(title, spoken_message)
            except Exception:
                pass
        if self._on_notify is not None:
            try:
                self._on_notify(title, spoken_message)
            except Exception:
                pass

    def add_timer(self, seconds: int, label: str = "") -> str:
        """Schedule a countdown timer for `seconds` seconds."""
        if seconds <= 0:
            return "La duración del temporizador debe ser mayor a cero."

        clean_label = (label or "").strip()
        now = self._now_provider()
        trigger_at = now + timedelta(seconds=seconds)

        with self._lock:
            entry_id = self._next_id("timer")
            timer = threading.Timer(seconds, self._on_timer_fired, args=(entry_id,))
            timer.daemon = True
            self._entries[entry_id] = _TimerEntry(
                id=entry_id,
                kind="timer",
                label=clean_label,
                duration_seconds=int(seconds),
                trigger_at=trigger_at,
                timer=timer,
            )
            timer.start()

        duration_text = format_duration_spanish(seconds)
        if clean_label:
            return f"Temporizador '{clean_label}' de {duration_text} configurado."
        return f"Temporizador de {duration_text} configurado."

    def _on_timer_fired(self, entry_id: str) -> None:
        with self._lock:
            entry = self._entries.pop(entry_id, None)
        if entry is None:
            return

        if entry.kind == "alarm":
            title = f"Alarma: {entry.label}" if entry.label else "Alarma"
            spoken = (
                f"¡Alarma! {entry.label}."
                if entry.label
                else "¡Sonó tu alarma!"
            )
        else:
            title = f"Temporizador: {entry.label}" if entry.label else "Temporizador"
            spoken = (
                f"¡Tiempo cumplido! Terminó el temporizador de {entry.label}."
                if entry.label
                else "¡Tiempo cumplido! Terminó tu temporizador."
            )
        self._dispatch_notification(title, spoken)

    def add_alarm(self, hhmm: str, label: str = "") -> str:
        """Schedule an alarm for a given HH:MM time (today or tomorrow if passed)."""
        parsed = self._parse_hhmm(hhmm)
        if parsed is None:
            return f"No entendí la hora '{hhmm}'. Usa el formato HH:MM, por ejemplo 07:30."

        hour, minute = parsed
        now = self._now_provider()
        target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        is_tomorrow = False
        if target <= now:
            target = target + timedelta(days=1)
            is_tomorrow = True

        delay = max(1, int(round((target - now).total_seconds())))
        clean_label = (label or "").strip()

        with self._lock:
            entry_id = self._next_id("alarm")
            timer = threading.Timer(delay, self._on_timer_fired, args=(entry_id,))
            timer.daemon = True
            self._entries[entry_id] = _TimerEntry(
                id=entry_id,
                kind="alarm",
                label=clean_label,
                duration_seconds=delay,
                trigger_at=target,
                timer=timer,
            )
            timer.start()

        hhmm_formatted = f"{hour:02d}:{minute:02d}"
        when = " de mañana" if is_tomorrow else ""
        if clean_label:
            return f"Alarma '{clean_label}' configurada para las {hhmm_formatted}{when}."
        return f"Alarma configurada para las {hhmm_formatted}{when}."

    @staticmethod
    def _parse_hhmm(hhmm: str) -> tuple[int, int] | None:
        raw = _normalize(hhmm)
        match = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?\b", raw)
        if not match:
            return None
        hour = int(match.group(1))
        minute = int(match.group(2)) if match.group(2) is not None else 0
        meridiem = match.group(3)
        if meridiem:
            if hour < 1 or hour > 12:
                return None
            if meridiem.startswith("p") and hour != 12:
                hour += 12
            elif meridiem.startswith("a") and hour == 12:
                hour = 0
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            return None
        return hour, minute

    def start_pomodoro(
        self, work_min: int = 25, break_min: int = 5, cycles: int = 4
    ) -> str:
        """Start a multi-cycle Pomodoro session."""
        if work_min <= 0 or break_min <= 0 or cycles <= 0:
            return "Los minutos de trabajo, descanso y ciclos deben ser mayores a cero."

        with self._lock:
            if self._pomodoro is not None:
                self._pomodoro.timer.cancel()
                self._pomodoro = None

            work_seconds = work_min * 60
            trigger_at = self._now_provider() + timedelta(seconds=work_seconds)
            timer = threading.Timer(work_seconds, self._on_pomodoro_phase_complete)
            timer.daemon = True
            self._pomodoro = _PomodoroState(
                work_min=work_min,
                break_min=break_min,
                cycles=cycles,
                current_cycle=1,
                phase="work",
                trigger_at=trigger_at,
                timer=timer,
            )
            timer.start()

        return (
            f"Pomodoro iniciado: {cycles} ciclos de {work_min} minutos de trabajo "
            f"y {break_min} minutos de descanso. ¡Comienza el bloque 1!"
        )

    def _on_pomodoro_phase_complete(self) -> None:
        title = "Pomodoro"
        spoken = ""
        with self._lock:
            state = self._pomodoro
            if state is None:
                return

            if state.phase == "work":
                if state.current_cycle >= state.cycles:
                    self._pomodoro = None
                    title = "Pomodoro completado"
                    spoken = (
                        f"¡Felicidades! Completaste los {state.cycles} ciclos de Pomodoro."
                    )
                else:
                    break_seconds = state.break_min * 60
                    trigger_at = self._now_provider() + timedelta(seconds=break_seconds)
                    timer = threading.Timer(
                        break_seconds, self._on_pomodoro_phase_complete
                    )
                    timer.daemon = True
                    self._pomodoro = _PomodoroState(
                        work_min=state.work_min,
                        break_min=state.break_min,
                        cycles=state.cycles,
                        current_cycle=state.current_cycle,
                        phase="break",
                        trigger_at=trigger_at,
                        timer=timer,
                    )
                    timer.start()
                    title = "Pomodoro: descanso"
                    spoken = (
                        f"¡Buen trabajo! Terminaste el bloque {state.current_cycle} de "
                        f"{state.cycles}. Descansa {state.break_min} minutos."
                    )
            else:
                next_cycle = state.current_cycle + 1
                work_seconds = state.work_min * 60
                trigger_at = self._now_provider() + timedelta(seconds=work_seconds)
                timer = threading.Timer(work_seconds, self._on_pomodoro_phase_complete)
                timer.daemon = True
                self._pomodoro = _PomodoroState(
                    work_min=state.work_min,
                    break_min=state.break_min,
                    cycles=state.cycles,
                    current_cycle=next_cycle,
                    phase="work",
                    trigger_at=trigger_at,
                    timer=timer,
                )
                timer.start()
                title = "Pomodoro: trabajo"
                spoken = (
                    f"¡Fin del descanso! Comienza el bloque {next_cycle} de "
                    f"{state.cycles} ({state.work_min} minutos)."
                )

        if spoken:
            self._dispatch_notification(title, spoken)

    def stop_pomodoro(self) -> str:
        """Stop the active Pomodoro session if running."""
        with self._lock:
            if self._pomodoro is None:
                return "No hay ninguna sesión de Pomodoro activa."
            self._pomodoro.timer.cancel()
            self._pomodoro = None
        return "Sesión de Pomodoro detenida."

    def cancel_timer(self, label_or_all: str = "") -> str:
        """Cancel a specific timer/alarm by label/id, or all if empty/'all'/'todos'."""
        query = _normalize(label_or_all)
        cancel_all = query in ("", "all", "todo", "todos", "todas")

        with self._lock:
            if cancel_all:
                count = len(self._entries)
                for entry in self._entries.values():
                    entry.timer.cancel()
                self._entries.clear()
                had_pomodoro = self._pomodoro is not None
                if self._pomodoro is not None:
                    self._pomodoro.timer.cancel()
                    self._pomodoro = None
                if count == 0 and not had_pomodoro:
                    return "No había temporizadores ni alarmas activos para cancelar."
                return "Todos los temporizadores y alarmas fueron cancelados."

            matched_ids = [
                entry_id
                for entry_id, entry in self._entries.items()
                if query == _normalize(entry.id)
                or (entry.label and query in _normalize(entry.label))
            ]
            if not matched_ids:
                return f"No encontré ningún temporizador o alarma con '{label_or_all}'."

            for entry_id in matched_ids:
                entry = self._entries.pop(entry_id)
                entry.timer.cancel()

        if len(matched_ids) == 1:
            return f"Temporizador '{label_or_all}' cancelado."
        return f"Se cancelaron {len(matched_ids)} temporizadores que coinciden con '{label_or_all}'."

    def list_active(self) -> list[dict[str, Any]]:
        """Return metadata dictionaries for all active timers, alarms, and Pomodoro."""
        now = self._now_provider()
        items: list[dict[str, Any]] = []
        with self._lock:
            for entry in self._entries.values():
                remaining = max(0, int(round((entry.trigger_at - now).total_seconds())))
                items.append(
                    {
                        "id": entry.id,
                        "kind": entry.kind,
                        "label": entry.label,
                        "remaining_seconds": remaining,
                        "trigger_at": entry.trigger_at.isoformat(timespec="seconds"),
                    }
                )
            if self._pomodoro is not None:
                remaining = max(
                    0, int(round((self._pomodoro.trigger_at - now).total_seconds()))
                )
                items.append(
                    {
                        "id": "pomodoro",
                        "kind": "pomodoro",
                        "label": f"Pomodoro ({self._pomodoro.phase})",
                        "phase": self._pomodoro.phase,
                        "current_cycle": self._pomodoro.current_cycle,
                        "cycles": self._pomodoro.cycles,
                        "remaining_seconds": remaining,
                        "trigger_at": self._pomodoro.trigger_at.isoformat(
                            timespec="seconds"
                        ),
                    }
                )
        return items

    def format_active_spanish(self) -> str:
        """Return a natural Spanish summary of all active timers, alarms, and Pomodoro."""
        items = self.list_active()
        if not items:
            return "No hay temporizadores ni alarmas activos."

        parts: list[str] = []
        for item in items:
            rem_text = format_duration_spanish(item["remaining_seconds"])
            if item["kind"] == "pomodoro":
                phase_es = "trabajo" if item.get("phase") == "work" else "descanso"
                parts.append(
                    f"Pomodoro en fase de {phase_es} "
                    f"(ciclo {item['current_cycle']} de {item['cycles']}, "
                    f"faltan {rem_text})"
                )
            elif item["kind"] == "alarm":
                hhmm = item["trigger_at"][11:16]
                label = f" '{item['label']}'" if item["label"] else ""
                parts.append(f"Alarma{label} a las {hhmm} (faltan {rem_text})")
            else:
                label = f" '{item['label']}'" if item["label"] else ""
                parts.append(f"Temporizador{label} (faltan {rem_text})")

        return "Activos: " + "; ".join(parts) + "."

    def shutdown(self) -> None:
        """Cancel all pending timers, alarms, and Pomodoro sessions."""
        with self._lock:
            for entry in self._entries.values():
                entry.timer.cancel()
            self._entries.clear()
            if self._pomodoro is not None:
                self._pomodoro.timer.cancel()
                self._pomodoro = None
