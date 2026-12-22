from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ActionResult:
    """Resultado estructurado de la ejecución de un comando del asistente."""

    ok: bool
    message: str
    action: str
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class Intent:
    """Intención interpretada a partir de un comando en lenguaje natural."""

    kind: str
    target: str = ""
    query: str = ""
    browser: str = ""
    engine: str = "google"
    raw_text: str = ""
    confidence: float = 1.0
    destination: str = ""
    app_context: str = ""
    index: int = 0
    amount: str = ""
    extra: dict[str, Any] = field(default_factory=dict)
