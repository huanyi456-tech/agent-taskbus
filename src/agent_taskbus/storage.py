"""SQLite-backed local task bus."""

from __future__ import annotations

import os
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

from .models import (
    ACTIVE_STATUSES,
    ALLOWED_TRANSITIONS,
    APPROVAL_STATUSES,
    EVIDENCE_KINDS,
    TASK_STATUSES,
    TERMINAL_STATUSES,
    TaskBusError,
    json_dumps,
    json_loads,
    utc_now,
    validate_risk_level,
    validate_task_status,
)


def default_root() -> Path:
    configured = os.environ.get("AGENT_TASKBUS_HOME")
    return Path(configured).expanduser() if configured else Path.home() / ".agent-taskbus"


class TaskBus:
    """A small, local-first task bus with leases, evidence, and approvals."""

    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root).expanduser().resolve() if root else default_root().resolve()
        self.db_path = self.root / "taskbus.sqlite3"

    def connect(self) -> sqlite3.Connection:
        self.root.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.root, 0o700)
        except OSError:
            pass
        con = sqlite3.connect(self.db_path, timeout=15)
        try:
            os.chmod(self.db_path, 0o600)
        except OSError:
            pass
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("PRAGMA busy_timeout=5000")
        return con

    def init(self) -> dict[str, Any]:
        with closing(self.connect()) as con, con:
            con.executescript(
                """
                CREATE TABLE IF NOT EXISTS schema_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS agents (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    kind TEXT NOT NULL DEFAULT 'cli',
                    transport TEXT NOT NULL DEFAULT '',
                    capabilities TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY,
                    project TEXT NOT NULL DEFAULT 'default',
                    title TEXT NOT NULL,
                    goal TEXT NOT NULL,
                    owner TEXT,
                    created_by TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'inbox',
                    priority INTEGER NOT NULL DEFAULT 3,
                    risk_level TEXT NOT NULL DEFAULT 'L1',
                    inputs TEXT NOT NULL DEFAULT '[]',
                    constraints TEXT NOT NULL DEFAULT '[]',
                    acceptance TEXT NOT NULL DEFAULT '[]',
                    claimed_at TEXT,
                    lease_until TEXT,
                    result TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(owner) REFERENCES agents(id),
                    FOREIGN KEY(created_by) REFERENCES agents(id)
                );

                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    message TEXT NOT NULL DEFAULT '',
                    data TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(task_id) REFERENCES tasks(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL,
                    sender TEXT NOT NULL,
                    recipient TEXT NOT NULL,
                    body TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(task_id) REFERENCES tasks(id) ON DELETE CASCADE,
                    FOREIGN KEY(sender) REFERENCES agents(id),
                    FOREIGN KEY(recipient) REFERENCES agents(id)
                );

                CREATE TABLE IF NOT EXISTS message_reads (
                    agent TEXT PRIMARY KEY,
                    last_id INTEGER NOT NULL DEFAULT 0,
                    FOREIGN KEY(agent) REFERENCES agents(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS evidence (
                    id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    uri TEXT NOT NULL DEFAULT '',
                    digest TEXT NOT NULL DEFAULT '',
                    note TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(task_id) REFERENCES tasks(id) ON DELETE CASCADE,
                    FOREIGN KEY(actor) REFERENCES agents(id)
                );

                CREATE TABLE IF NOT EXISTS approvals (
                    id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    requested_by TEXT NOT NULL,
                    action TEXT NOT NULL,
                    reason TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending',
                    decided_by TEXT,
                    decision_note TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    decided_at TEXT,
                    FOREIGN KEY(task_id) REFERENCES tasks(id) ON DELETE CASCADE,
                    FOREIGN KEY(requested_by) REFERENCES agents(id)
                );

                CREATE INDEX IF NOT EXISTS idx_tasks_status_priority
                    ON tasks(status, priority, created_at);
                CREATE INDEX IF NOT EXISTS idx_tasks_owner_status
                    ON tasks(owner, status);
                CREATE INDEX IF NOT EXISTS idx_messages_recipient
                    ON messages(recipient, id);
                CREATE INDEX IF NOT EXISTS idx_approvals_status
                    ON approvals(status, created_at);
                """
            )
            con.execute(
                "INSERT OR IGNORE INTO schema_meta(key, value) VALUES ('schema_version', '1')"
            )
            now = utc_now()
            con.execute(
                """
                INSERT OR IGNORE INTO agents(id, name, kind, transport, capabilities, created_at, updated_at)
                VALUES ('user', 'Human Owner', 'human', 'local', '[]', ?, ?)
                """,
                (now, now),
            )
        return {"root": str(self.root), "database": str(self.db_path), "schema_version": 1}

    def register_agent(
        self,
        agent_id: str,
        name: str,
        kind: str = "cli",
        transport: str = "",
        capabilities: Iterable[str] | None = None,
    ) -> dict[str, Any]:
        agent_id = self._clean_identifier(agent_id, "agent id")
        if not name.strip():
            raise TaskBusError("Agent name must not be empty.")
        now = utc_now()
        capabilities_list = [str(item) for item in (capabilities or [])]
        with closing(self.connect()) as con, con:
            con.execute(
                """
                INSERT INTO agents(id, name, kind, transport, capabilities, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name = excluded.name,
                    kind = excluded.kind,
                    transport = excluded.transport,
                    capabilities = excluded.capabilities,
                    updated_at = excluded.updated_at
                """,
                (
                    agent_id,
                    name.strip(),
                    kind.strip() or "cli",
                    transport.strip(),
                    json_dumps(capabilities_list),
                    now,
                    now,
                ),
            )
        return self.get_agent(agent_id)

    def get_agent(self, agent_id: str) -> dict[str, Any]:
        with closing(self.connect()) as con:
            row = con.execute("SELECT * FROM agents WHERE id = ?", (agent_id,)).fetchone()
        if not row:
            raise TaskBusError(f"Unknown agent: {agent_id}")
        return self._agent_row(row)

    def list_agents(self) -> list[dict[str, Any]]:
        with closing(self.connect()) as con:
            rows = con.execute("SELECT * FROM agents ORDER BY id").fetchall()
        return [self._agent_row(row) for row in rows]

    def create_task(
        self,
        title: str,
        goal: str,
        created_by: str,
        project: str = "default",
        owner: str | None = None,
        priority: int = 3,
        risk_level: str = "L1",
        inputs: Iterable[str] | None = None,
        constraints: Iterable[str] | None = None,
        acceptance: Iterable[str] | None = None,
    ) -> dict[str, Any]:
        if not title.strip():
            raise TaskBusError("Task title must not be empty.")
        if not goal.strip():
            raise TaskBusError("Task goal must not be empty.")
        if priority < 1 or priority > 5:
            raise TaskBusError("Priority must be between 1 and 5.")
        validate_risk_level(risk_level)
        task_id = self._new_id("T")
        now = utc_now()
        with closing(self.connect()) as con, con:
            self._require_agent(con, created_by)
            if owner:
                self._require_agent(con, owner)
            con.execute(
                """
                INSERT INTO tasks(
                    id, project, title, goal, owner, created_by, status, priority,
                    risk_level, inputs, constraints, acceptance, result, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'inbox', ?, ?, ?, ?, ?, '{}', ?, ?)
                """,
                (
                    task_id,
                    project.strip() or "default",
                    title.strip(),
                    goal.strip(),
                    owner,
                    created_by,
                    priority,
                    risk_level,
                    json_dumps([str(item) for item in (inputs or [])]),
                    json_dumps([str(item) for item in (constraints or [])]),
                    json_dumps([str(item) for item in (acceptance or [])]),
                    now,
                    now,
                ),
            )
            self._event(con, task_id, created_by, "created", "Task created")
        return self.get_task(task_id)

    def get_task(self, task_id: str, include_detail: bool = False) -> dict[str, Any]:
        with closing(self.connect()) as con:
            row = con.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if not row:
                raise TaskBusError(f"Unknown task: {task_id}")
            task = self._task_row(row)
            if include_detail:
                task["events"] = [
                    dict(item)
                    for item in con.execute(
                        "SELECT * FROM events WHERE task_id = ? ORDER BY id", (task_id,)
                    ).fetchall()
                ]
                task["evidence"] = [
                    dict(item)
                    for item in con.execute(
                        "SELECT * FROM evidence WHERE task_id = ? ORDER BY created_at", (task_id,)
                    ).fetchall()
                ]
                task["approvals"] = [
                    dict(item)
                    for item in con.execute(
                        "SELECT * FROM approvals WHERE task_id = ? ORDER BY created_at", (task_id,)
                    ).fetchall()
                ]
                task["messages"] = [
                    dict(item)
                    for item in con.execute(
                        "SELECT * FROM messages WHERE task_id = ? ORDER BY id", (task_id,)
                    ).fetchall()
                ]
        return task

    def list_tasks(
        self,
        status: str | None = None,
        owner: str | None = None,
        project: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        if status:
            validate_task_status(status)
        if limit < 1 or limit > 500:
            raise TaskBusError("Limit must be between 1 and 500.")
        clauses: list[str] = []
        params: list[Any] = []
        if status:
            clauses.append("status = ?")
            params.append(status)
        if owner:
            clauses.append("owner = ?")
            params.append(owner)
        if project:
            clauses.append("project = ?")
            params.append(project)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with closing(self.connect()) as con:
            rows = con.execute(
                f"""
                SELECT * FROM tasks
                {where}
                ORDER BY priority ASC, created_at ASC
                LIMIT ?
                """,
                params,
            ).fetchall()
        return [self._task_row(row) for row in rows]

    def claim_task(
        self, task_id: str, agent: str, lease_seconds: int = 1800
    ) -> dict[str, Any]:
        self._validate_lease(lease_seconds)
        with closing(self.connect()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            task = self._require_task(con, task_id)
            self._require_agent(con, agent)
            self._claim_locked(con, task, agent, lease_seconds)
        return self.get_task(task_id)

    def claim_next_task(
        self,
        agent: str,
        project: str | None = None,
        lease_seconds: int = 1800,
    ) -> dict[str, Any]:
        self._validate_lease(lease_seconds)
        with closing(self.connect()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            self._require_agent(con, agent)
            params: list[Any] = [agent]
            project_clause = ""
            if project:
                project_clause = "AND project = ?"
                params.append(project)
            row = con.execute(
                f"""
                SELECT * FROM tasks
                WHERE status = 'inbox'
                  AND (owner IS NULL OR owner = ?)
                  {project_clause}
                ORDER BY priority ASC, created_at ASC
                LIMIT 1
                """,
                params,
            ).fetchone()
            if not row:
                raise TaskBusError("No eligible inbox task is available.")
            self._claim_locked(con, row, agent, lease_seconds)
            task_id = row["id"]
        return self.get_task(task_id)

    def heartbeat(
        self, task_id: str, agent: str, lease_seconds: int = 1800
    ) -> dict[str, Any]:
        self._validate_lease(lease_seconds)
        lease_until = (
            datetime.now(timezone.utc) + timedelta(seconds=lease_seconds)
        ).isoformat(timespec="microseconds")
        with closing(self.connect()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            task = self._require_task(con, task_id)
            self._require_owner(task, agent)
            if task["status"] not in ACTIVE_STATUSES:
                raise TaskBusError("Only claimed or in-progress tasks can be renewed.")
            con.execute(
                "UPDATE tasks SET lease_until = ?, updated_at = ? WHERE id = ?",
                (lease_until, utc_now(), task_id),
            )
            self._event(con, task_id, agent, "heartbeat", "Lease renewed")
        return self.get_task(task_id)

    def release_task(self, task_id: str, agent: str) -> dict[str, Any]:
        with closing(self.connect()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            task = self._require_task(con, task_id)
            self._require_owner(task, agent)
            if task["status"] not in ACTIVE_STATUSES:
                raise TaskBusError("Only claimed or in-progress tasks can be released.")
            con.execute(
                """
                UPDATE tasks
                SET status = 'inbox', owner = NULL, claimed_at = NULL,
                    lease_until = NULL, updated_at = ?
                WHERE id = ?
                """,
                (utc_now(), task_id),
            )
            self._event(con, task_id, agent, "released", "Task returned to inbox")
        return self.get_task(task_id)

    def watchdog(self) -> list[dict[str, Any]]:
        now = utc_now()
        expired_ids: list[str] = []
        with closing(self.connect()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            rows = con.execute(
                """
                SELECT id, owner, lease_until FROM tasks
                WHERE status IN ('claimed', 'in_progress')
                  AND lease_until IS NOT NULL
                  AND lease_until < ?
                """,
                (now,),
            ).fetchall()
            for row in rows:
                expired_ids.append(row["id"])
                con.execute(
                    "UPDATE tasks SET status = 'blocked', updated_at = ? WHERE id = ?",
                    (now, row["id"]),
                )
                self._event(
                    con,
                    row["id"],
                    row["owner"] or "system",
                    "lease_expired",
                    "Task blocked because its lease expired",
                )
        return [self.get_task(task_id) for task_id in expired_ids]

    def update_task(
        self,
        task_id: str,
        agent: str,
        status: str | None = None,
        result: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if status:
            validate_task_status(status)
        if result is not None and not isinstance(result, dict):
            raise TaskBusError("Result must be a JSON object.")
        with closing(self.connect()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            task = self._require_task(con, task_id)
            self._require_owner(task, agent)
            if task["status"] in TERMINAL_STATUSES:
                raise TaskBusError("Terminal tasks cannot be updated.")
            target_status = status or task["status"]
            if target_status != task["status"]:
                allowed = ALLOWED_TRANSITIONS[task["status"]]
                if target_status not in allowed:
                    raise TaskBusError(
                        f"Invalid transition: {task['status']} -> {target_status}."
                    )
            merged_result = result if result is not None else task["result"]
            if target_status == "done":
                summary = merged_result.get("summary", "")
                if not isinstance(summary, str) or not summary.strip():
                    raise TaskBusError("Done tasks require result.summary.")
                evidence_count = con.execute(
                    "SELECT COUNT(*) FROM evidence WHERE task_id = ?", (task_id,)
                ).fetchone()[0]
                if evidence_count == 0:
                    raise TaskBusError("Done tasks require at least one evidence record.")
            now = utc_now()
            con.execute(
                """
                UPDATE tasks
                SET status = ?, result = ?, lease_until = CASE
                    WHEN ? IN ('review', 'done', 'cancelled') THEN NULL
                    ELSE lease_until
                END,
                updated_at = ?
                WHERE id = ?
                """,
                (target_status, json_dumps(merged_result), target_status, now, task_id),
            )
            self._event(
                con,
                task_id,
                agent,
                "updated",
                f"Status set to {target_status}",
                {"result": merged_result},
            )
        return self.get_task(task_id)

    def record_evidence(
        self,
        task_id: str,
        actor: str,
        kind: str,
        uri: str = "",
        digest: str = "",
        note: str = "",
    ) -> dict[str, Any]:
        if kind not in EVIDENCE_KINDS:
            raise TaskBusError(f"Evidence kind must be one of: {', '.join(EVIDENCE_KINDS)}.")
        if kind in {"artifact", "commit", "file", "url"} and not uri.strip():
            raise TaskBusError(f"Evidence kind {kind!r} requires a URI.")
        evidence_id = self._new_id("E")
        now = utc_now()
        with closing(self.connect()) as con, con:
            task = self._require_task(con, task_id)
            self._require_owner(task, actor)
            if task["status"] in TERMINAL_STATUSES:
                raise TaskBusError("Evidence cannot be added to a terminal task.")
            con.execute(
                """
                INSERT INTO evidence(id, task_id, actor, kind, uri, digest, note, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (evidence_id, task_id, actor, kind, uri.strip(), digest.strip(), note.strip(), now),
            )
            self._event(
                con,
                task_id,
                actor,
                "evidence_added",
                f"Evidence added: {kind}",
                {"evidence_id": evidence_id},
            )
        with closing(self.connect()) as con:
            row = con.execute("SELECT * FROM evidence WHERE id = ?", (evidence_id,)).fetchone()
        return dict(row)

    def message_task(
        self, task_id: str, sender: str, body: str, recipient: str = "user"
    ) -> dict[str, Any]:
        if not body.strip():
            raise TaskBusError("Message body must not be empty.")
        now = utc_now()
        with closing(self.connect()) as con, con:
            self._require_task(con, task_id)
            self._require_agent(con, sender)
            self._require_agent(con, recipient)
            cursor = con.execute(
                """
                INSERT INTO messages(task_id, sender, recipient, body, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (task_id, sender, recipient, body.strip(), now),
            )
            message_id = cursor.lastrowid
            self._event(con, task_id, sender, "message", f"Message sent to {recipient}")
        return {
            "id": message_id,
            "task_id": task_id,
            "sender": sender,
            "recipient": recipient,
            "body": body.strip(),
            "created_at": now,
        }

    def inbox(self, agent: str, limit: int = 50) -> list[dict[str, Any]]:
        if limit < 1 or limit > 500:
            raise TaskBusError("Limit must be between 1 and 500.")
        with closing(self.connect()) as con:
            self._require_agent(con, agent)
            last_id = con.execute(
                "SELECT last_id FROM message_reads WHERE agent = ?", (agent,)
            ).fetchone()
            after = last_id["last_id"] if last_id else 0
            rows = con.execute(
                """
                SELECT * FROM messages
                WHERE recipient = ? AND id > ?
                ORDER BY id ASC
                LIMIT ?
                """,
                (agent, after, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def ack_messages(self, agent: str, up_to: int | None = None) -> dict[str, Any]:
        with closing(self.connect()) as con, con:
            self._require_agent(con, agent)
            maximum = con.execute(
                "SELECT COALESCE(MAX(id), 0) FROM messages WHERE recipient = ?", (agent,)
            ).fetchone()[0]
            last_id = maximum if up_to is None else min(up_to, maximum)
            con.execute(
                """
                INSERT INTO message_reads(agent, last_id) VALUES (?, ?)
                ON CONFLICT(agent) DO UPDATE SET last_id = excluded.last_id
                """,
                (agent, last_id),
            )
        return {"agent": agent, "last_id": last_id}

    def request_approval(
        self, task_id: str, requested_by: str, action: str, reason: str = ""
    ) -> dict[str, Any]:
        if not action.strip():
            raise TaskBusError("Approval action must not be empty.")
        approval_id = self._new_id("A")
        now = utc_now()
        with closing(self.connect()) as con, con:
            task = self._require_task(con, task_id)
            self._require_owner(task, requested_by)
            if task["status"] in TERMINAL_STATUSES:
                raise TaskBusError("Approval cannot be requested for a terminal task.")
            con.execute(
                """
                INSERT INTO approvals(
                    id, task_id, requested_by, action, reason, status, created_at
                ) VALUES (?, ?, ?, ?, ?, 'pending', ?)
                """,
                (approval_id, task_id, requested_by, action.strip(), reason.strip(), now),
            )
            self._event(
                con,
                task_id,
                requested_by,
                "approval_requested",
                action.strip(),
                {"approval_id": approval_id},
            )
        return self.get_approval(approval_id)

    def get_approval(self, approval_id: str) -> dict[str, Any]:
        with closing(self.connect()) as con:
            row = con.execute(
                "SELECT * FROM approvals WHERE id = ?", (approval_id,)
            ).fetchone()
        if not row:
            raise TaskBusError(f"Unknown approval: {approval_id}")
        return dict(row)

    def decide_approval(
        self,
        approval_id: str,
        actor: str,
        approve: bool,
        note: str = "",
    ) -> dict[str, Any]:
        if actor != "user":
            raise TaskBusError("Only the local human identity 'user' can decide approvals.")
        now = utc_now()
        status = "approved" if approve else "rejected"
        with closing(self.connect()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            row = con.execute(
                "SELECT * FROM approvals WHERE id = ?", (approval_id,)
            ).fetchone()
            if not row:
                raise TaskBusError(f"Unknown approval: {approval_id}")
            if row["status"] != "pending":
                raise TaskBusError("Approval has already been decided.")
            con.execute(
                """
                UPDATE approvals
                SET status = ?, decided_by = ?, decision_note = ?, decided_at = ?
                WHERE id = ?
                """,
                (status, actor, note.strip(), now, approval_id),
            )
            self._event(
                con,
                row["task_id"],
                actor,
                "approval_decided",
                status,
                {"approval_id": approval_id},
            )
        return self.get_approval(approval_id)

    def list_approvals(self, status: str | None = None) -> list[dict[str, Any]]:
        if status and status not in APPROVAL_STATUSES:
            raise TaskBusError(
                f"Approval status must be one of: {', '.join(APPROVAL_STATUSES)}."
            )
        with closing(self.connect()) as con:
            if status:
                rows = con.execute(
                    "SELECT * FROM approvals WHERE status = ? ORDER BY created_at", (status,)
                ).fetchall()
            else:
                rows = con.execute(
                    "SELECT * FROM approvals ORDER BY created_at"
                ).fetchall()
        return [dict(row) for row in rows]

    def status(self) -> dict[str, Any]:
        with closing(self.connect()) as con:
            task_counts = {
                row["status"]: row["count"]
                for row in con.execute(
                    "SELECT status, COUNT(*) AS count FROM tasks GROUP BY status"
                ).fetchall()
            }
            for status in TASK_STATUSES:
                task_counts.setdefault(status, 0)
            return {
                "root": str(self.root),
                "database": str(self.db_path),
                "agents": con.execute("SELECT COUNT(*) FROM agents").fetchone()[0],
                "tasks": task_counts,
                "pending_approvals": con.execute(
                    "SELECT COUNT(*) FROM approvals WHERE status = 'pending'"
                ).fetchone()[0],
                "unread_messages": con.execute(
                    """
                    SELECT COUNT(*) FROM messages m
                    LEFT JOIN message_reads r ON r.agent = m.recipient
                    WHERE m.id > COALESCE(r.last_id, 0)
                    """
                ).fetchone()[0],
            }

    def _claim_locked(
        self,
        con: sqlite3.Connection,
        task: sqlite3.Row,
        agent: str,
        lease_seconds: int,
    ) -> None:
        if task["status"] != "inbox":
            raise TaskBusError("Only inbox tasks can be claimed.")
        if task["owner"] and task["owner"] != agent:
            raise TaskBusError(f"Task is assigned to {task['owner']}.")
        now_dt = datetime.now(timezone.utc)
        now = now_dt.isoformat(timespec="microseconds")
        lease_until = (now_dt + timedelta(seconds=lease_seconds)).isoformat(
            timespec="microseconds"
        )
        con.execute(
            """
            UPDATE tasks
            SET status = 'claimed', owner = ?, claimed_at = ?, lease_until = ?, updated_at = ?
            WHERE id = ?
            """,
            (agent, now, lease_until, now, task["id"]),
        )
        self._event(con, task["id"], agent, "claimed", "Task claimed")

    def _agent_row(self, row: sqlite3.Row) -> dict[str, Any]:
        result = dict(row)
        result["capabilities"] = json_loads(result.get("capabilities"), [])
        return result

    def _task_row(self, row: sqlite3.Row) -> dict[str, Any]:
        result = dict(row)
        for field, fallback in (
            ("inputs", []),
            ("constraints", []),
            ("acceptance", []),
            ("result", {}),
        ):
            result[field] = json_loads(result.get(field), fallback)
        return result

    def _require_agent(self, con: sqlite3.Connection, agent_id: str) -> sqlite3.Row:
        row = con.execute("SELECT * FROM agents WHERE id = ?", (agent_id,)).fetchone()
        if not row:
            raise TaskBusError(f"Unknown agent: {agent_id}")
        return row

    def _require_task(self, con: sqlite3.Connection, task_id: str) -> sqlite3.Row:
        row = con.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if not row:
            raise TaskBusError(f"Unknown task: {task_id}")
        return row

    def _require_owner(self, task: sqlite3.Row, agent: str) -> None:
        if task["owner"] != agent:
            raise TaskBusError(f"Task is owned by {task['owner'] or 'nobody'}, not {agent}.")

    def _event(
        self,
        con: sqlite3.Connection,
        task_id: str,
        actor: str,
        event_type: str,
        message: str,
        data: dict[str, Any] | None = None,
    ) -> None:
        con.execute(
            """
            INSERT INTO events(task_id, actor, event_type, message, data, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (task_id, actor, event_type, message, json_dumps(data or {}), utc_now()),
        )

    def _clean_identifier(self, value: str, label: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise TaskBusError(f"{label.capitalize()} must not be empty.")
        if len(cleaned) > 64:
            raise TaskBusError(f"{label.capitalize()} must be at most 64 characters.")
        return cleaned

    def _new_id(self, prefix: str) -> str:
        day = datetime.now(timezone.utc).strftime("%Y%m%d")
        return f"{prefix}-{day}-{uuid.uuid4().hex[:8].upper()}"

    def _validate_lease(self, lease_seconds: int) -> None:
        if lease_seconds < 0 or lease_seconds > 86400:
            raise TaskBusError("Lease seconds must be between 0 and 86400.")
