from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import unicodedata
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

_DEFAULT_USER_MD = """# Perfil de usuario (USER.md)

## Quién soy
<!-- Escribe aquí tu nombre, profesión, idioma o contexto personal. -->

## Cómo quiero que me hable Jarvis
<!-- Ej.: tono cercano, respuestas breves, directo al grano. -->

## Proyectos y prioridades
<!-- Ej.: proyectos actuales, metas de la semana, herramientas principales. -->

## Notas importantes
<!-- Datos útiles que Jarvis debe tener siempre presentes. -->
"""

_SKILL_STEP_PREFIX_RE = re.compile(r"^(?:\d+[.)]|[-*])\s+")

_SPANISH_MONTHS = (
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

_SPANISH_WEEKDAYS = (
    "lunes",
    "martes",
    "miércoles",
    "jueves",
    "viernes",
    "sábado",
    "domingo",
)


def _strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text or "")
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def _normalize_text(text: str) -> str:
    cleaned = _strip_accents((text or "").lower())
    cleaned = re.sub(r"[¡!¿?.,;:()\"'`]+", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _slugify(text: str, fallback: str = "item") -> str:
    norm = _strip_accents((text or "").lower())
    slug = re.sub(r"[^a-z0-9]+", "-", norm).strip("-")
    return slug or fallback


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _parse_bool(value: Any, default: bool = True) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        low = value.strip().lower()
        if low in {"true", "1", "yes", "si", "sí", "on"}:
            return True
        if low in {"false", "0", "no", "off"}:
            return False
    return default


def _normalize_hhmm(raw: str) -> str:
    match = re.match(r"^\s*(\d{1,2})\s*[:.]\s*(\d{2})\s*$", raw or "")
    if not match:
        raise ValueError(f"Hora inválida (usa formato HH:MM): {raw!r}")
    hour = int(match.group(1))
    minute = int(match.group(2))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"Hora fuera de rango (00:00-23:59): {raw!r}")
    return f"{hour:02d}:{minute:02d}"


class UserProfileStore:
    """Gestiona el archivo USER.md con el contexto personal del usuario."""

    def __init__(self, base_dir: Path | str) -> None:
        self.base_dir = Path(base_dir)
        self.file_path = self.base_dir / "USER.md"
        self._lock = threading.RLock()

    def load(self) -> str:
        with self._lock:
            if not self.file_path.exists():
                _atomic_write_text(self.file_path, _DEFAULT_USER_MD)
                return _DEFAULT_USER_MD
            try:
                return self.file_path.read_text(encoding="utf-8-sig")
            except OSError:
                return _DEFAULT_USER_MD

    def save(self, content: str) -> None:
        with self._lock:
            _atomic_write_text(self.file_path, str(content or ""))

    def get_prompt_context(self, max_chars: int = 1200) -> str:
        """Devuelve solo contenido útil de USER.md, omitiendo plantilla vacía y comentarios."""
        with self._lock:
            if not self.file_path.exists():
                return ""
            try:
                raw = self.file_path.read_text(encoding="utf-8-sig")
            except OSError:
                return ""

        without_comments = re.sub(r"<!--.*?-->", "", raw, flags=re.DOTALL)
        sections: list[str] = []
        current_heading = ""
        current_lines: list[str] = []

        def _flush() -> None:
            if not current_lines:
                return
            block = "\n".join(current_lines).strip()
            if not block:
                return
            if current_heading:
                sections.append(f"{current_heading}\n{block}")
            else:
                sections.append(block)

        for line in without_comments.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.startswith("#"):
                # Ignora el título raíz de plantilla si no hay contenido debajo
                _flush()
                current_lines = []
                current_heading = stripped if not stripped.startswith("# Perfil de usuario") else ""
            else:
                current_lines.append(stripped)
        _flush()

        result = "\n\n".join(sections).strip()
        if not result:
            return ""
        limit = max(50, int(max_chars))
        if len(result) > limit:
            return result[: limit - 1].rstrip() + "…"
        return result


@dataclass
class SkillItem:
    """Representa una skill o rutina reutilizable almacenada en Markdown."""

    slug: str
    name: str
    description: str = ""
    triggers: list[str] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)
    enabled: bool = True


class SkillStore:
    """Almacena y busca skills reutilizables en archivos Markdown dentro de skills/."""

    def __init__(self, base_dir: Path | str) -> None:
        self.base_dir = Path(base_dir)
        self.skills_dir = self.base_dir / "skills"
        self._lock = threading.RLock()
        self._ensure_defaults()

    def _ensure_defaults(self) -> None:
        with self._lock:
            if self.skills_dir.exists():
                return
            self.skills_dir.mkdir(parents=True, exist_ok=True)
            self.save_skill(
                name="Modo trabajo",
                description="Abre el navegador y muestra el resumen del día.",
                triggers=["modo trabajo", "empezar a trabajar"],
                steps=["abre el navegador", "dame mi resumen"],
                enabled=True,
                slug="modo-trabajo",
            )
            self.save_skill(
                name="Resumen del día",
                description="Consulta tus notas recientes y la hora actual.",
                triggers=["rutina diaria", "rutina de la manana"],
                steps=["qué hora es", "mis notas"],
                enabled=True,
                slug="resumen-del-dia",
            )

    @staticmethod
    def _parse_list_field(raw: str) -> list[str]:
        text = raw.strip()
        if text.startswith("[") and text.endswith("]"):
            text = text[1:-1]
        parts = [p.strip().strip("\"'") for p in text.split(",")]
        return [p for p in parts if p]

    @classmethod
    def _parse_skill_markdown(cls, slug: str, raw: str) -> SkillItem:
        name = slug.replace("-", " ").title()
        description = ""
        triggers: list[str] = []
        enabled = True
        body = raw

        fm_match = re.match(r"^\s*---\s*\n(.*?)\n---\s*\n?(.*)$", raw, flags=re.DOTALL)
        if fm_match:
            fm_text, body = fm_match.group(1), fm_match.group(2)
            for line in fm_text.splitlines():
                if ":" not in line:
                    continue
                key, val = line.split(":", 1)
                key_l = key.strip().lower()
                val_s = val.strip()
                if key_l == "name" and val_s:
                    name = val_s.strip("\"'")
                elif key_l == "description":
                    description = val_s.strip("\"'")
                elif key_l == "triggers":
                    triggers = cls._parse_list_field(val_s)
                elif key_l == "enabled":
                    enabled = _parse_bool(val_s, True)

        steps: list[str] = []
        for line in body.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            step = _SKILL_STEP_PREFIX_RE.sub("", stripped).strip()
            if step:
                steps.append(step)

        return SkillItem(
            slug=slug,
            name=name,
            description=description,
            triggers=triggers,
            steps=steps,
            enabled=enabled,
        )

    @staticmethod
    def _render_skill_markdown(item: SkillItem) -> str:
        triggers_str = ", ".join(t.strip() for t in item.triggers if t.strip())
        lines = [
            "---",
            f"name: {item.name}",
            f"description: {item.description}",
            f"triggers: {triggers_str}",
            f"enabled: {'true' if item.enabled else 'false'}",
            "---",
            "",
        ]
        for idx, step in enumerate(item.steps, start=1):
            lines.append(f"{idx}. {step}")
        return "\n".join(lines).rstrip() + "\n"

    def list_skills(self) -> list[SkillItem]:
        with self._lock:
            self._ensure_defaults()
            items: list[SkillItem] = []
            for path in sorted(self.skills_dir.glob("*.md")):
                try:
                    raw = path.read_text(encoding="utf-8-sig")
                    items.append(self._parse_skill_markdown(path.stem, raw))
                except OSError:
                    continue
            return items

    def get_skill(self, slug: str) -> SkillItem | None:
        safe_slug = _slugify(slug, "")
        if not safe_slug:
            return None
        with self._lock:
            path = self.skills_dir / f"{safe_slug}.md"
            if not path.is_file():
                return None
            try:
                return self._parse_skill_markdown(safe_slug, path.read_text(encoding="utf-8-sig"))
            except OSError:
                return None

    def save_skill(
        self,
        name: str,
        description: str = "",
        triggers: list[str] | str = (),
        steps: list[str] | str = (),
        enabled: bool = True,
        slug: str | None = None,
    ) -> SkillItem:
        clean_name = (name or "").strip() or "Nueva skill"
        clean_slug = _slugify(slug or clean_name, "skill")
        if isinstance(triggers, str):
            trigger_list = self._parse_list_field(triggers)
        else:
            trigger_list = [str(t).strip() for t in triggers if str(t).strip()]
        if isinstance(steps, str):
            step_list = [
                re.sub(r"^(?:\d+[.)]|[-*])\s+", "", s.strip())
                for s in steps.splitlines()
                if s.strip()
            ]
        else:
            step_list = [str(s).strip() for s in steps if str(s).strip()]

        item = SkillItem(
            slug=clean_slug,
            name=clean_name,
            description=(description or "").strip(),
            triggers=trigger_list,
            steps=step_list,
            enabled=bool(enabled),
        )
        with self._lock:
            self.skills_dir.mkdir(parents=True, exist_ok=True)
            _atomic_write_text(
                self.skills_dir / f"{clean_slug}.md",
                self._render_skill_markdown(item),
            )
        return item

    def delete_skill(self, slug: str) -> bool:
        safe_slug = _slugify(slug, "")
        if not safe_slug:
            return False
        with self._lock:
            path = self.skills_dir / f"{safe_slug}.md"
            if not path.is_file():
                return False
            path.unlink()
            return True

    def toggle_skill(self, slug: str, enabled: bool | None = None) -> SkillItem | None:
        with self._lock:
            item = self.get_skill(slug)
            if item is None:
                return None
            new_state = (not item.enabled) if enabled is None else bool(enabled)
            return self.save_skill(
                name=item.name,
                description=item.description,
                triggers=item.triggers,
                steps=item.steps,
                enabled=new_state,
                slug=item.slug,
            )

    def match_skill(self, text: str) -> SkillItem | None:
        """Busca una skill activa por comando explícito o trigger directo (sin acentos)."""
        norm = _normalize_text(text)
        if not norm:
            return None

        explicit_target = ""
        m = re.match(
            r"^(?:ejecuta|activa|corre|inicia|lanza|usa)(?:\s+(?:la\s+)?(?:skill|rutina))?\s+(.+)$",
            norm,
        )
        if m:
            explicit_target = m.group(1).strip()

        skills = [s for s in self.list_skills() if s.enabled]
        for skill in skills:
            norm_name = _normalize_text(skill.name)
            norm_slug = _normalize_text(skill.slug.replace("-", " "))
            norm_triggers = [_normalize_text(t) for t in skill.triggers if _normalize_text(t)]

            if explicit_target and explicit_target in {norm_name, norm_slug, *norm_triggers}:
                return skill
            if norm in norm_triggers:
                return skill
        return None


@dataclass
class ScheduledTask:
    """Representa una tarea programada diaria por hora HH:MM."""

    id: str
    name: str
    time_hhmm: str
    command: str
    enabled: bool = True
    last_run_date: str = ""


class ScheduledTaskStore:
    """Gestiona tareas programadas persistidas en scheduled_tasks.json."""

    def __init__(self, base_dir: Path | str) -> None:
        self.base_dir = Path(base_dir)
        self.file_path = self.base_dir / "scheduled_tasks.json"
        self._lock = threading.RLock()
        self._ensure_defaults()

    def _ensure_defaults(self) -> None:
        with self._lock:
            if self.file_path.exists():
                return
            default_task = ScheduledTask(
                id="resumen-manana",
                name="Resumen del día",
                time_hhmm="08:00",
                command="resumen del día",
                enabled=False,
                last_run_date="",
            )
            self._write_all([default_task])

    def _write_all(self, tasks: list[ScheduledTask]) -> None:
        payload = {"tasks": [asdict(t) for t in tasks]}
        _atomic_write_text(self.file_path, json.dumps(payload, ensure_ascii=False, indent=2))

    def list_tasks(self) -> list[ScheduledTask]:
        with self._lock:
            self._ensure_defaults()
            try:
                raw = json.loads(self.file_path.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                return []
            rows = raw.get("tasks", []) if isinstance(raw, dict) else []
            tasks: list[ScheduledTask] = []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                try:
                    hhmm = _normalize_hhmm(str(row.get("time_hhmm", "08:00")))
                except ValueError:
                    hhmm = "08:00"
                tasks.append(
                    ScheduledTask(
                        id=str(row.get("id") or uuid.uuid4().hex[:8]),
                        name=str(row.get("name") or "Tarea"),
                        time_hhmm=hhmm,
                        command=str(row.get("command") or ""),
                        enabled=bool(row.get("enabled", True)),
                        last_run_date=str(row.get("last_run_date") or ""),
                    )
                )
            return sorted(tasks, key=lambda t: (t.time_hhmm, t.name.lower()))

    def add_task(
        self,
        name: str,
        time_hhmm: str,
        command: str,
        enabled: bool = True,
        task_id: str | None = None,
    ) -> ScheduledTask:
        hhmm = _normalize_hhmm(time_hhmm)
        clean_name = (name or "").strip() or "Tarea programada"
        clean_cmd = (command or "").strip() or clean_name
        new_id = _slugify(task_id or f"{clean_name}-{uuid.uuid4().hex[:4]}", uuid.uuid4().hex[:8])
        task = ScheduledTask(
            id=new_id,
            name=clean_name,
            time_hhmm=hhmm,
            command=clean_cmd,
            enabled=bool(enabled),
            last_run_date="",
        )
        with self._lock:
            tasks = [t for t in self.list_tasks() if t.id != new_id]
            tasks.append(task)
            self._write_all(tasks)
        return task

    def toggle_task(self, task_id: str, enabled: bool | None = None) -> ScheduledTask | None:
        with self._lock:
            tasks = self.list_tasks()
            updated: ScheduledTask | None = None
            for task in tasks:
                if task.id == task_id:
                    task.enabled = (not task.enabled) if enabled is None else bool(enabled)
                    updated = task
                    break
            if updated is not None:
                self._write_all(tasks)
            return updated

    def delete_task(self, task_id: str) -> bool:
        with self._lock:
            tasks = self.list_tasks()
            remaining = [t for t in tasks if t.id != task_id]
            if len(remaining) == len(tasks):
                return False
            self._write_all(remaining)
            return True

    def mark_ran(self, task_id: str, run_date: str) -> ScheduledTask | None:
        with self._lock:
            tasks = self.list_tasks()
            updated: ScheduledTask | None = None
            for task in tasks:
                if task.id == task_id:
                    task.last_run_date = str(run_date)
                    updated = task
                    break
            if updated is not None:
                self._write_all(tasks)
            return updated

    def due_tasks(self, now: datetime | None = None) -> list[ScheduledTask]:
        current = now or datetime.now()
        hhmm = current.strftime("%H:%M")
        today = current.strftime("%Y-%m-%d")
        return [
            t
            for t in self.list_tasks()
            if t.enabled and t.time_hhmm == hhmm and t.last_run_date != today
        ]


class TaskScheduler:
    """Planificador en segundo plano que dispara tareas programadas una vez al día."""

    def __init__(
        self,
        store: ScheduledTaskStore,
        on_trigger: Callable[[ScheduledTask], Any],
        interval_s: float = 15.0,
    ) -> None:
        self.store = store
        self.on_trigger = on_trigger
        self.interval_s = max(0.05, float(interval_s))
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def is_running(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run_loop,
                name="jarvis-task-scheduler",
                daemon=True,
            )
            self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        with self._lock:
            self._stop_event.set()
            thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=timeout)
        with self._lock:
            if self._thread is thread:
                self._thread = None

    def check_now(self, now: datetime | None = None) -> list[ScheduledTask]:
        current = now or datetime.now()
        today = current.strftime("%Y-%m-%d")
        triggered: list[ScheduledTask] = []
        for task in self.store.due_tasks(current):
            self.store.mark_ran(task.id, today)
            triggered.append(task)
            try:
                self.on_trigger(task)
            except Exception:
                pass
        return triggered

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            self.check_now()
            self._stop_event.wait(self.interval_s)


class QuickNotesStore:
    """Gestiona notas rápidas persistentes en notas.json."""

    def __init__(self, base_dir: Path | str) -> None:
        self.base_dir = Path(base_dir)
        self.file_path = self.base_dir / "notas.json"
        self._lock = threading.RLock()

    def _write_all(self, notes: list[dict[str, Any]]) -> None:
        _atomic_write_text(
            self.file_path,
            json.dumps({"notes": notes}, ensure_ascii=False, indent=2),
        )

    def list_notes(self) -> list[dict[str, Any]]:
        with self._lock:
            if not self.file_path.exists():
                return []
            try:
                raw = json.loads(self.file_path.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                return []
            rows = raw.get("notes", []) if isinstance(raw, dict) else []
            return [r for r in rows if isinstance(r, dict) and str(r.get("text", "")).strip()]

    def add_note(self, text: str) -> dict[str, Any]:
        clean = (text or "").strip()
        if not clean:
            raise ValueError("La nota no puede estar vacía.")
        note = {
            "id": uuid.uuid4().hex[:8],
            "text": clean,
            "created_at": datetime.now().isoformat(timespec="seconds"),
        }
        with self._lock:
            notes = self.list_notes()
            notes.insert(0, note)
            self._write_all(notes)
        return note

    def delete_note(self, note_id: str) -> bool:
        with self._lock:
            notes = self.list_notes()
            remaining = [n for n in notes if str(n.get("id", "")) != note_id]
            if len(remaining) == len(notes):
                return False
            self._write_all(remaining)
            return True


class AutomationHub:
    """Fachada unificada de perfil USER.md, skills, tareas programadas y notas rápidas."""

    def __init__(self, base_dir: Path | str) -> None:
        self.base_dir = Path(base_dir)
        self.profile = UserProfileStore(self.base_dir)
        self.skills = SkillStore(self.base_dir)
        self.tasks = ScheduledTaskStore(self.base_dir)
        self.notes = QuickNotesStore(self.base_dir)

    def build_daily_summary(self, now: datetime | None = None) -> dict[str, Any]:
        current = now or datetime.now()
        hour = current.hour
        if hour < 12:
            greeting = "Buenos días"
        elif hour < 20:
            greeting = "Buenas tardes"
        else:
            greeting = "Buenas noches"

        weekday = _SPANISH_WEEKDAYS[current.weekday()]
        month = _SPANISH_MONTHS[current.month - 1]
        date_str = f"{weekday} {current.day} de {month}"
        time_str = current.strftime("%H:%M")

        all_tasks = self.tasks.list_tasks()
        active_tasks = [t for t in all_tasks if t.enabled]
        upcoming = [t for t in active_tasks if t.time_hhmm >= time_str]
        next_task = upcoming[0] if upcoming else (active_tasks[0] if active_tasks else None)

        recent_notes = self.notes.list_notes()[:3]
        active_skills = [s for s in self.skills.list_skills() if s.enabled]

        parts = [f"{greeting}. Hoy es {date_str} y son las {time_str}."]
        if active_tasks and next_task is not None:
            parts.append(
                f"Tienes {len(active_tasks)} tarea(s) programada(s) activa(s); "
                f"la próxima es «{next_task.name}» a las {next_task.time_hhmm}."
            )
        else:
            parts.append("No tienes tareas programadas activas.")

        if recent_notes:
            notes_preview = "; ".join(str(n["text"]) for n in recent_notes)
            parts.append(f"Tus notas recientes: {notes_preview}.")
        else:
            parts.append("No tienes notas rápidas guardadas.")

        if active_skills:
            skills_preview = ", ".join(s.name for s in active_skills[:4])
            parts.append(f"Rutinas activas: {skills_preview}.")

        return {
            "greeting": greeting,
            "date_text": date_str,
            "time_text": time_str,
            "active_tasks_count": len(active_tasks),
            "next_task": asdict(next_task) if next_task is not None else None,
            "recent_notes": recent_notes,
            "active_skills_count": len(active_skills),
            "active_skills": [s.name for s in active_skills],
            "spoken_text": " ".join(parts),
        }
