from __future__ import annotations

import json
import copy
import os
import re
import sqlite3
import threading
import tempfile
import unicodedata
from contextlib import contextmanager
from functools import wraps
from datetime import datetime
from pathlib import Path
from typing import Any


def _strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def normalize_memory_key(text: str) -> str:
    """Normaliza una frase para indexar y comparar reglas aprendidas."""
    cleaned = _strip_accents((text or "").lower())
    cleaned = re.sub(r"[¡!¿?.,;:()\"'`]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


_MAX_USER_NICKNAME_LEN = 40
_MAX_NICKNAMES = 8
_MAX_RECURRING_TOPICS = 8
_MAX_TOPIC_LEN = 60
_VALID_REGISTERS = {"", "cercano", "directo", "neutro", "formal"}
_REGISTER_SYNONYMS = {
    "informal": "cercano",
    "breve": "directo",
    "serio": "formal",
    "profesional": "formal",
}


def _clean_text(text: Any, max_len: int) -> str:
    cleaned = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].strip()
    return cleaned


def _normalize_register(raw: Any) -> str:
    norm = normalize_memory_key(str(raw or ""))
    if not norm:
        return ""
    norm = _REGISTER_SYNONYMS.get(norm, norm)
    return norm if norm in _VALID_REGISTERS else ""


def _default_light_memory() -> dict[str, Any]:
    return {
        "user_nickname": "",
        "nicknames": {},
        "recurring_topics": [],
        "preferred_register": "",
    }


def _default_memory_payload() -> dict[str, Any]:
    return {
        "learned_phrases": {},
        "facts": [],
        "preferences": {},
        "web_knowledge": {},
        "light_memory": _default_light_memory(),
    }


def _defer_memory_write(method: Any) -> Any:
    """Registra operaciones que cambiaron la memoria durante un turno preparado."""
    @wraps(method)
    def wrapped(self: Any, *args: Any, **kwargs: Any) -> Any:
        state = getattr(self._deferred, "state", None)
        version = state["version"] if state is not None else 0
        result = method(self, *args, **kwargs)
        if state is not None and state["version"] != version:
            state["operations"].append((method.__name__, args, kwargs))
        return result
    return wrapped


class JarvisMemoryStore:
    """Almacén local de aprendizaje y memoria persistente (JSON + SQLite ligero)."""

    def __init__(self, base_dir: Path | str) -> None:
        self.base_dir = Path(base_dir)
        self.memory_file = self.base_dir / "jarvis_memory.json"
        self.history_db = self.base_dir / "jarvis_history.db"
        self._lock = threading.RLock()
        self._deferred = threading.local()
        self._db_initialized = False

    @contextmanager
    def defer_changes(self):
        """Prepara cambios privados al hilo hasta que se presente la respuesta."""
        if getattr(self._deferred, "state", None) is not None:
            raise RuntimeError("Ya hay un turno de memoria preparado.")
        with self._lock:
            snapshot = self._load_memory_unlocked()
        state = {"data": snapshot, "version": 0, "operations": []}
        self._deferred.state = state
        try:
            yield state["operations"]
        finally:
            del self._deferred.state

    def apply_changes(self, operations: list[Any]) -> None:
        """Reaplica los cambios sobre la memoria actual, conservando ediciones posteriores."""
        with self._lock:
            for name, args, kwargs in operations:
                getattr(self, name)(*args, **kwargs)

    def _connect(self) -> sqlite3.Connection:
        self.base_dir.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.history_db), check_same_thread=False)
        if not self._db_initialized:
            try:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS interactions (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        created_at TEXT NOT NULL,
                        user_text TEXT NOT NULL,
                        resolved_text TEXT NOT NULL,
                        intent_kind TEXT NOT NULL,
                        assistant_reply TEXT NOT NULL,
                        ok INTEGER NOT NULL
                    )
                    """
                )
                conn.commit()
                self._db_initialized = True
            except Exception:
                conn.close()
                raise
        return conn

    def _load_memory_unlocked(self) -> dict[str, Any]:
        state = getattr(self._deferred, "state", None)
        if state is not None:
            return copy.deepcopy(state["data"])
        payload = _default_memory_payload()
        if not self.memory_file.exists():
            return payload

        try:
            raw = self.memory_file.read_text(encoding="utf-8-sig")
            data = json.loads(raw)
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            return payload

        if not isinstance(data, dict):
            return payload

        raw_phrases = data.get("learned_phrases")
        if isinstance(raw_phrases, dict):
            cleaned_phrases: dict[str, dict[str, Any]] = {}
            for key, val in raw_phrases.items():
                if not isinstance(key, str) or not isinstance(val, dict):
                    continue
                norm_k = normalize_memory_key(key)
                cmd = str(val.get("command") or "").strip()
                trig = str(val.get("trigger") or key).strip()
                if norm_k and cmd:
                    try:
                        uses = int(val.get("uses") or 0)
                    except (TypeError, ValueError):
                        uses = 0
                    cleaned_phrases[norm_k] = {
                        "trigger": trig,
                        "command": cmd,
                        "uses": max(0, uses),
                        "updated_at": str(val.get("updated_at") or ""),
                    }
            payload["learned_phrases"] = cleaned_phrases

        raw_facts = data.get("facts")
        if isinstance(raw_facts, list):
            cleaned_facts: list[dict[str, Any]] = []
            for idx, item in enumerate(raw_facts, start=1):
                if not isinstance(item, dict):
                    continue
                text = str(item.get("text") or "").strip()
                if not text:
                    continue
                try:
                    fact_id = int(item.get("id") or idx)
                except (TypeError, ValueError):
                    fact_id = idx
                cleaned_facts.append(
                    {
                        "id": fact_id,
                        "text": text,
                        "created_at": str(item.get("created_at") or ""),
                    }
                )
            payload["facts"] = cleaned_facts

        raw_prefs = data.get("preferences")
        if isinstance(raw_prefs, dict):
            payload["preferences"] = dict(raw_prefs)

        raw_knowledge = data.get("web_knowledge")
        if isinstance(raw_knowledge, dict):
            payload["web_knowledge"] = {
                str(key): value for key, value in raw_knowledge.items()
                if isinstance(key, str) and isinstance(value, dict)
            }

        raw_light = data.get("light_memory")
        if isinstance(raw_light, dict):
            light = _default_light_memory()
            light["user_nickname"] = _clean_text(
                raw_light.get("user_nickname"), _MAX_USER_NICKNAME_LEN
            )
            light["preferred_register"] = _normalize_register(
                raw_light.get("preferred_register")
            )

            raw_nicks = raw_light.get("nicknames")
            if isinstance(raw_nicks, dict):
                cleaned_nicks: dict[str, dict[str, str]] = {}
                for key, val in raw_nicks.items():
                    if not isinstance(key, str) or not isinstance(val, dict):
                        continue
                    alias = _clean_text(val.get("alias") or key, _MAX_USER_NICKNAME_LEN)
                    target = _clean_text(val.get("target"), _MAX_USER_NICKNAME_LEN)
                    norm_alias = normalize_memory_key(alias)
                    if not norm_alias or not target:
                        continue
                    if norm_alias in cleaned_nicks:
                        del cleaned_nicks[norm_alias]
                    cleaned_nicks[norm_alias] = {
                        "alias": alias,
                        "target": target,
                        "updated_at": str(val.get("updated_at") or ""),
                    }
                while len(cleaned_nicks) > _MAX_NICKNAMES:
                    oldest_key = min(
                        cleaned_nicks.items(),
                        key=lambda item: str(item[1].get("updated_at") or ""),
                    )[0]
                    del cleaned_nicks[oldest_key]
                light["nicknames"] = cleaned_nicks

            raw_topics = raw_light.get("recurring_topics")
            if isinstance(raw_topics, list):
                merged_topics: dict[str, dict[str, Any]] = {}
                for item in raw_topics:
                    if not isinstance(item, dict):
                        continue
                    topic = _clean_text(item.get("topic"), _MAX_TOPIC_LEN)
                    norm_topic = normalize_memory_key(topic)
                    if not norm_topic:
                        continue
                    try:
                        count = int(item.get("count") or 1)
                    except (TypeError, ValueError):
                        count = 1
                    count = max(1, count)
                    last_seen = str(item.get("last_seen") or "")
                    existing = merged_topics.get(norm_topic)
                    if existing is None:
                        merged_topics[norm_topic] = {
                            "topic": topic,
                            "count": count,
                            "last_seen": last_seen,
                        }
                    else:
                        existing["count"] += count
                        if last_seen >= existing["last_seen"]:
                            existing["last_seen"] = last_seen
                sorted_topics = sorted(
                    merged_topics.values(),
                    key=lambda item: (int(item["count"]), str(item["last_seen"])),
                    reverse=True,
                )
                light["recurring_topics"] = sorted_topics[:_MAX_RECURRING_TOPICS]

            payload["light_memory"] = light

        return payload

    def _save_memory_unlocked(self, payload: dict[str, Any]) -> None:
        state = getattr(self._deferred, "state", None)
        if state is not None:
            state["data"] = copy.deepcopy(payload)
            state["version"] += 1
            return
        self.base_dir.mkdir(parents=True, exist_ok=True)
        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="\n",
                dir=self.base_dir,
                prefix=f".{self.memory_file.name}.",
                suffix=".tmp",
                delete=False,
            ) as temp_file:
                json.dump(payload, temp_file, ensure_ascii=False, indent=2)
                temp_file.write("\n")
                temp_file.flush()
                os.fsync(temp_file.fileno())
                temp_path = Path(temp_file.name)
            os.replace(temp_path, self.memory_file)
        finally:
            if temp_path is not None and temp_path.exists():
                try:
                    temp_path.unlink()
                except OSError:
                    pass

    @_defer_memory_write
    def learn_phrase(self, trigger: str, command: str) -> bool:
        """Guarda o actualiza una regla aprendida trigger -> command."""
        trig_clean = (trigger or "").strip()
        cmd_clean = (command or "").strip()
        norm_key = normalize_memory_key(trig_clean)
        if not norm_key or not cmd_clean:
            return False
        if norm_key == normalize_memory_key(cmd_clean):
            return False

        with self._lock:
            data = self._load_memory_unlocked()
            existing = data["learned_phrases"].get(norm_key)
            uses = int(existing.get("uses", 0)) if isinstance(existing, dict) else 0
            data["learned_phrases"][norm_key] = {
                "trigger": trig_clean,
                "command": cmd_clean,
                "uses": uses,
                "updated_at": _now_iso(),
            }
            self._save_memory_unlocked(data)
            return True

    @_defer_memory_write
    def forget_phrase(self, trigger_or_query: str) -> bool:
        """Elimina una regla aprendida que coincida exactamente o por subcadena."""
        norm_q = normalize_memory_key(trigger_or_query)
        if not norm_q:
            return False

        with self._lock:
            data = self._load_memory_unlocked()
            phrases = data["learned_phrases"]
            if norm_q in phrases:
                del phrases[norm_q]
                self._save_memory_unlocked(data)
                return True

            for key in list(phrases.keys()):
                if norm_q in key or key in norm_q:
                    del phrases[key]
                    self._save_memory_unlocked(data)
                    return True
            return False

    @_defer_memory_write
    def match_learned_phrase(self, text: str) -> tuple[str, str] | None:
        """Busca una regla aprendida que coincida de forma segura sin falsos positivos."""
        norm_in = normalize_memory_key(text)
        if not norm_in:
            return None

        with self._lock:
            data = self._load_memory_unlocked()
            phrases = data["learned_phrases"]
            if not phrases:
                return None

            # 1) Coincidencia exacta
            if norm_in in phrases:
                entry = phrases[norm_in]
                entry["uses"] = int(entry.get("uses", 0)) + 1
                entry["updated_at"] = _now_iso()
                self._save_memory_unlocked(data)
                return entry["trigger"], entry["command"]

            # 2) Coincidencia de prefijo exacto de regla (>= 2 palabras o límite claro)
            for key in sorted(phrases.keys(), key=len, reverse=True):
                if len(key) < 4:
                    continue
                if norm_in.startswith(key + " "):
                    entry = phrases[key]
                    suffix = norm_in[len(key) :].strip()
                    resolved_cmd = f"{entry['command']} {suffix}".strip()
                    entry["uses"] = int(entry.get("uses", 0)) + 1
                    entry["updated_at"] = _now_iso()
                    self._save_memory_unlocked(data)
                    return entry["trigger"], resolved_cmd

            return None

    @_defer_memory_write
    def remember_fact(self, fact: str) -> dict[str, Any]:
        """Guarda un hecho o preferencia recordada por el usuario."""
        fact_clean = (fact or "").strip()
        if not fact_clean:
            return {}

        norm_new = normalize_memory_key(fact_clean)
        with self._lock:
            data = self._load_memory_unlocked()
            facts = data["facts"]

            for existing in facts:
                if normalize_memory_key(existing.get("text", "")) == norm_new:
                    return dict(existing)

            next_id = max((int(item.get("id", 0)) for item in facts), default=0) + 1
            record = {
                "id": next_id,
                "text": fact_clean,
                "created_at": _now_iso(),
            }
            facts.append(record)
            self._save_memory_unlocked(data)
            return dict(record)

    @_defer_memory_write
    def forget_fact(self, query_or_id: str | int) -> bool:
        """Elimina un recuerdo por ID numérico o coincidencia de texto."""
        with self._lock:
            data = self._load_memory_unlocked()
            facts = data["facts"]
            if not facts:
                return False

            target_id: int | None = None
            if isinstance(query_or_id, int):
                target_id = query_or_id
            elif isinstance(query_or_id, str) and query_or_id.strip().isdigit():
                target_id = int(query_or_id.strip())

            if target_id is not None:
                for idx, item in enumerate(facts):
                    if int(item.get("id", -1)) == target_id:
                        facts.pop(idx)
                        self._save_memory_unlocked(data)
                        return True

            norm_q = normalize_memory_key(str(query_or_id or ""))
            if not norm_q:
                return False

            for idx, item in enumerate(facts):
                norm_item = normalize_memory_key(str(item.get("text", "")))
                if norm_q == norm_item or norm_q in norm_item:
                    facts.pop(idx)
                    self._save_memory_unlocked(data)
                    return True
            return False

    @_defer_memory_write
    def set_preference(self, key: str, value: Any) -> None:
        """Guarda una preferencia detectada en jarvis_memory.json."""
        clean_key = (key or "").strip()
        if not clean_key:
            return
        with self._lock:
            data = self._load_memory_unlocked()
            data["preferences"][clean_key] = value
            self._save_memory_unlocked(data)

    @_defer_memory_write
    def save_web_knowledge(self, topic: str, sources: list[dict[str, str]]) -> None:
        key = normalize_memory_key(topic)
        if not key or not sources:
            return
        with self._lock:
            data = self._load_memory_unlocked()
            entries = data["web_knowledge"]
            entries[key] = {"topic": topic, "sources": sources[:3], "updated_at": _now_iso()}
            while len(entries) > 50:
                del entries[next(iter(entries))]
            self._save_memory_unlocked(data)

    def get_web_knowledge(self, query: str = "") -> list[dict[str, Any]]:
        with self._lock:
            entries = list(self._load_memory_unlocked()["web_knowledge"].values())
        if not query:
            return copy.deepcopy(entries)
        normalized = normalize_memory_key(query)
        return copy.deepcopy([entry for entry in entries if normalize_memory_key(str(entry.get("topic", ""))) in normalized][-3:])

    @_defer_memory_write
    def refresh_web_knowledge(self, topic: str, previous_date: str, sources: list[dict[str, str]]) -> None:
        key = normalize_memory_key(topic)
        with self._lock:
            data = self._load_memory_unlocked()
            entry = data["web_knowledge"].get(key)
            if entry and entry.get("updated_at") == previous_date and sources:
                entry.update(sources=sources[:3], updated_at=_now_iso())
                self._save_memory_unlocked(data)

    @_defer_memory_write
    def forget_web_knowledge(self, topic: str) -> bool:
        key = normalize_memory_key(topic)
        with self._lock:
            data = self._load_memory_unlocked()
            if key not in data["web_knowledge"]:
                return False
            del data["web_knowledge"][key]
            self._save_memory_unlocked(data)
            return True

    @_defer_memory_write
    def set_user_nickname(self, nickname: str) -> str:
        """Limpia y guarda el apodo preferido del usuario (máx. 40 caracteres)."""
        cleaned = _clean_text(nickname, _MAX_USER_NICKNAME_LEN)
        with self._lock:
            data = self._load_memory_unlocked()
            light = data["light_memory"]
            if light["user_nickname"] != cleaned:
                light["user_nickname"] = cleaned
                self._save_memory_unlocked(data)
            return cleaned

    @_defer_memory_write
    def set_nickname(self, alias: str, target: str) -> bool:
        """Guarda un apodo o referencia (máx. 8 entradas; descarta la más antigua)."""
        clean_alias = _clean_text(alias, _MAX_USER_NICKNAME_LEN)
        clean_target = _clean_text(target, _MAX_USER_NICKNAME_LEN)
        norm_alias = normalize_memory_key(clean_alias)
        if not norm_alias or not clean_target:
            return False

        with self._lock:
            data = self._load_memory_unlocked()
            nicknames = data["light_memory"]["nicknames"]
            if norm_alias in nicknames:
                del nicknames[norm_alias]
            nicknames[norm_alias] = {
                "alias": clean_alias,
                "target": clean_target,
                "updated_at": _now_iso(),
            }
            while len(nicknames) > _MAX_NICKNAMES:
                oldest_key = min(
                    nicknames.items(),
                    key=lambda item: str(item[1].get("updated_at") or ""),
                )[0]
                del nicknames[oldest_key]
            self._save_memory_unlocked(data)
            return True

    @_defer_memory_write
    def record_recurring_topic(self, topic: str) -> dict[str, Any]:
        """Registra o incrementa un tema recurrente (máx. 60 chars, top 8)."""
        clean_topic = _clean_text(topic, _MAX_TOPIC_LEN)
        norm_topic = normalize_memory_key(clean_topic)
        if not norm_topic:
            return {}

        now = _now_iso()
        with self._lock:
            data = self._load_memory_unlocked()
            topics = data["light_memory"]["recurring_topics"]
            target_entry: dict[str, Any] | None = None
            for idx, existing in enumerate(topics):
                if normalize_memory_key(str(existing.get("topic") or "")) == norm_topic:
                    existing["count"] = int(existing.get("count") or 0) + 1
                    existing["last_seen"] = now
                    target_entry = topics.pop(idx)
                    topics.insert(0, target_entry)
                    break
            if target_entry is None:
                target_entry = {
                    "topic": clean_topic,
                    "count": 1,
                    "last_seen": now,
                }
                topics.insert(0, target_entry)

            topics.sort(
                key=lambda item: (int(item.get("count") or 0), str(item.get("last_seen") or "")),
                reverse=True,
            )
            data["light_memory"]["recurring_topics"] = topics[:_MAX_RECURRING_TOPICS]
            self._save_memory_unlocked(data)
            return dict(target_entry)

    @_defer_memory_write
    def set_preferred_register(self, register: str) -> str:
        """Guarda el registro preferido o lo limpia si se pasa cadena vacía."""
        raw_clean = str(register or "").strip()
        if not raw_clean:
            normalized = ""
        else:
            normalized = _normalize_register(raw_clean)
            if not normalized:
                return ""

        with self._lock:
            data = self._load_memory_unlocked()
            light = data["light_memory"]
            if light["preferred_register"] != normalized:
                light["preferred_register"] = normalized
                self._save_memory_unlocked(data)
            return normalized

    def get_light_memory(self) -> dict[str, Any]:
        """Devuelve una copia profunda y segura de la memoria ligera."""
        with self._lock:
            data = self._load_memory_unlocked()
            return copy.deepcopy(data["light_memory"])

    @_defer_memory_write
    def forget_light_memory(self, query: str) -> bool:
        """Elimina coincidencias en apodo, nicknames, temas recurrentes o registro."""
        norm_q = normalize_memory_key(query)
        if not norm_q:
            return False

        with self._lock:
            data = self._load_memory_unlocked()
            light = data["light_memory"]
            changed = False

            user_nick = light.get("user_nickname", "")
            norm_user_nick = normalize_memory_key(user_nick)
            if user_nick and (
                norm_q in {"apodo", "mi apodo", "nickname", "user nickname"}
                or norm_q == norm_user_nick
                or (len(norm_q) >= 2 and norm_q in norm_user_nick)
            ):
                light["user_nickname"] = ""
                changed = True

            pref_reg = light.get("preferred_register", "")
            if pref_reg and (
                norm_q in {"registro", "registro preferido", "tono", "estilo", "forma de hablar"}
                or _normalize_register(norm_q) == pref_reg
            ):
                light["preferred_register"] = ""
                changed = True

            nicknames = light.get("nicknames", {})
            if norm_q in {"apodos", "nicknames"} and nicknames:
                light["nicknames"] = {}
                changed = True
            elif nicknames:
                for key in list(nicknames.keys()):
                    target_norm = normalize_memory_key(str(nicknames[key].get("target") or ""))
                    if (
                        norm_q == key
                        or (len(norm_q) >= 2 and (norm_q in key or norm_q in target_norm))
                        or (len(key) >= 2 and key in norm_q)
                    ):
                        del nicknames[key]
                        changed = True

            topics = light.get("recurring_topics", [])
            if norm_q in {"temas", "temas recurrentes", "intereses"} and topics:
                light["recurring_topics"] = []
                changed = True
            elif topics:
                remaining = []
                for item in topics:
                    norm_topic = normalize_memory_key(str(item.get("topic") or ""))
                    if norm_q == norm_topic or (len(norm_q) >= 2 and norm_q in norm_topic):
                        changed = True
                    else:
                        remaining.append(item)
                light["recurring_topics"] = remaining

            if changed:
                self._save_memory_unlocked(data)
            return changed

    def log_turn(
        self,
        user_text: str,
        resolved_text: str,
        intent_kind: str,
        assistant_reply: str,
        ok: bool,
    ) -> None:
        """Registra una interacción en SQLite de forma thread-safe."""
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO interactions
                    (created_at, user_text, resolved_text, intent_kind, assistant_reply, ok)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        _now_iso(),
                        str(user_text or ""),
                        str(resolved_text or ""),
                        str(intent_kind or ""),
                        str(assistant_reply or ""),
                        1 if ok else 0,
                    ),
                )
                conn.commit()
            finally:
                conn.close()

    def get_recent_turns(self, limit: int = 8) -> list[dict[str, str]]:
        """Devuelve los últimos turnos en formato OpenAI [{'role': ..., 'content': ...}]."""
        if limit <= 0:
            return []
        with self._lock:
            if not self.history_db.exists():
                return []
            conn = self._connect()
            try:
                rows = conn.execute(
                    """
                    SELECT user_text, assistant_reply
                    FROM interactions
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (int(limit),),
                ).fetchall()
            except sqlite3.Error:
                return []
            finally:
                conn.close()

        turns: list[dict[str, str]] = []
        for user_text, assistant_reply in reversed(rows):
            if isinstance(user_text, str) and user_text.strip():
                turns.append({"role": "user", "content": user_text.strip()})
            if isinstance(assistant_reply, str) and assistant_reply.strip():
                turns.append({"role": "assistant", "content": assistant_reply.strip()})
        return turns

    def _count_turns_unlocked(self) -> int:
        if not self.history_db.exists():
            return 0
        conn = self._connect()
        try:
            row = conn.execute("SELECT COUNT(*) FROM interactions").fetchone()
            return int(row[0]) if row else 0
        except sqlite3.Error:
            return 0
        finally:
            conn.close()

    def get_summary(self) -> dict[str, Any]:
        """Devuelve rutas locales, conteos y contenido aprendido."""
        with self._lock:
            data = self._load_memory_unlocked()
            phrases_list = [
                {
                    "key": k,
                    "trigger": v.get("trigger", k),
                    "command": v.get("command", ""),
                    "uses": int(v.get("uses", 0)),
                    "updated_at": v.get("updated_at", ""),
                }
                for k, v in data["learned_phrases"].items()
            ]
            facts_list = [dict(f) for f in data["facts"]]
            turns_count = self._count_turns_unlocked()

            return {
                "memory_file": str(self.memory_file),
                "history_db": str(self.history_db),
                "phrases_count": len(phrases_list),
                "facts_count": len(facts_list),
                "turns_count": turns_count,
                "phrases": phrases_list,
                "facts": facts_list,
                "preferences": dict(data["preferences"]),
                "light_memory": copy.deepcopy(data["light_memory"]),
            }

    def get_prompt_context(self) -> dict[str, Any]:
        """Resumen compacto para incluir en el prompt único de la IA."""
        with self._lock:
            data = self._load_memory_unlocked()
            phrases = {
                str(v.get("trigger") or k): str(v.get("command") or "")
                for k, v in list(data["learned_phrases"].items())[:20]
            }
            facts = [str(item.get("text") or "") for item in data["facts"][-20:]]
            context: dict[str, Any] = {
                "learned_phrases": phrases,
                "remembered_facts": facts,
                "preferences": dict(data["preferences"]),
            }

            light = data["light_memory"]
            compact_light: dict[str, Any] = {}
            if light.get("user_nickname"):
                compact_light["user_nickname"] = light["user_nickname"]
            if light.get("nicknames"):
                sorted_nicks = sorted(
                    light["nicknames"].values(),
                    key=lambda item: str(item.get("updated_at") or ""),
                    reverse=True,
                )[:5]
                nick_map = {
                    str(item["alias"]): str(item["target"])
                    for item in sorted_nicks
                    if item.get("alias") and item.get("target")
                }
                if nick_map:
                    compact_light["nicknames"] = nick_map
            if light.get("recurring_topics"):
                topics = light["recurring_topics"]
                frequent = [item for item in topics if int(item.get("count") or 0) >= 2][:5]
                if frequent:
                    topic_list = [str(item["topic"]) for item in frequent if item.get("topic")]
                else:
                    recent = sorted(
                        topics,
                        key=lambda item: str(item.get("last_seen") or ""),
                        reverse=True,
                    )[:3]
                    topic_list = [str(item["topic"]) for item in recent if item.get("topic")]
                if topic_list:
                    compact_light["recurring_topics"] = topic_list
            if light.get("preferred_register"):
                compact_light["preferred_register"] = light["preferred_register"]
            if compact_light:
                context["light_memory"] = compact_light

            return context

    def clear_all(self) -> None:
        """Limpia reglas, recuerdos e historial SQLite."""
        with self._lock:
            if self.memory_file.exists():
                self._save_memory_unlocked(_default_memory_payload())
            if self.history_db.exists():
                conn = self._connect()
                try:
                    conn.execute("DELETE FROM interactions")
                    conn.commit()
                finally:
                    conn.close()
