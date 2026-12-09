"""Shared models and validation rules."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

TASK_STATUSES = (
    "inbox",
    "claimed",
    "in_progress",
    "blocked",
    "review",
    "done",
    "cancelled",
)
ACTIVE_STATUSES = ("claimed", "in_progress")
TERMINAL_STATUSES = ("done", "cancelled")
RISK_LEVELS = ("L0", "L1", "L2", "L3")
ALLOWED_TRANSITIONS = {
    "inbox": {"cancelled"},
    "claimed": {"in_progress", "blocked", "review", "cancelled"},
    "in_progress": {"blocked", "review", "cancelled"},
    "blocked": {"in_progress", "review", "cancelled"},
    "review": {"in_progress", "done", "cancelled"},
    "done": set(),
    "cancelled": set(),
}
EVIDENCE_KINDS = ("artifact", "commit", "file", "note", "url")
APPROVAL_STATUSES = ("pending", "approved", "rejected")


class TaskBusError(RuntimeError):
    """Raised when a task-bus operation violates a contract."""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def json_loads(value: str | None, fallback: Any) -> Any:
    if not value:
        return fallback
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return fallback


def validate_task_status(status: str) -> None:
    if status not in TASK_STATUSES:
        raise TaskBusError(
            f"Unknown task status {status!r}. Expected one of: {', '.join(TASK_STATUSES)}."
        )


def validate_risk_level(risk_level: str) -> None:
    if risk_level not in RISK_LEVELS:
        raise TaskBusError(
            f"Unknown risk level {risk_level!r}. Expected one of: {', '.join(RISK_LEVELS)}."
        )
