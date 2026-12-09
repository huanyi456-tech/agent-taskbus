"""Minimal MCP server for Agent Taskbus."""

from __future__ import annotations

import os
import sys
from typing import Any

from .storage import TaskBus, default_root


def build_server(bus: TaskBus):
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:
        raise RuntimeError(
            "MCP support is optional. Install with: pip install 'agent-taskbus[mcp]'"
        ) from exc

    bus.init()
    mcp = FastMCP(
        "agent-taskbus",
        instructions=(
            "Use taskbus_claim_task or taskbus_claim_next_task before working. "
            "Send concise handoffs with taskbus_message. Record metadata evidence, "
            "not secrets or full private files. Request human approval for external, "
            "destructive, account, payment, publication, or privacy-affecting actions. "
            "Only the local human can decide approvals."
        ),
    )

    @mcp.tool()
    def taskbus_status() -> dict[str, Any]:
        """Show task-bus counts and storage paths."""
        return bus.status()

    @mcp.tool()
    def taskbus_register_agent(
        agent_id: str,
        name: str,
        kind: str = "cli",
        transport: str = "",
        capabilities: list[str] | None = None,
    ) -> dict[str, Any]:
        """Register or update a local agent."""
        return bus.register_agent(agent_id, name, kind, transport, capabilities)

    @mcp.tool()
    def taskbus_list_agents() -> list[dict[str, Any]]:
        """List registered agents."""
        return bus.list_agents()

    @mcp.tool()
    def taskbus_create_task(
        title: str,
        goal: str,
        created_by: str,
        project: str = "default",
        owner: str | None = None,
        priority: int = 3,
        risk_level: str = "L1",
        inputs: list[str] | None = None,
        constraints: list[str] | None = None,
        acceptance: list[str] | None = None,
    ) -> dict[str, Any]:
        """Create a task with a goal, constraints, and acceptance criteria."""
        return bus.create_task(
            title,
            goal,
            created_by,
            project,
            owner,
            priority,
            risk_level,
            inputs,
            constraints,
            acceptance,
        )

    @mcp.tool()
    def taskbus_list_tasks(
        status: str | None = None,
        owner: str | None = None,
        project: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """List tasks filtered by status, owner, or project."""
        return bus.list_tasks(status, owner, project, limit)

    @mcp.tool()
    def taskbus_get_task(task_id: str) -> dict[str, Any]:
        """Get one task with events, evidence, and approvals."""
        return bus.get_task(task_id, include_detail=True)

    @mcp.tool()
    def taskbus_claim_task(
        task_id: str, agent: str, lease_seconds: int = 1800
    ) -> dict[str, Any]:
        """Claim an inbox task and receive a renewable lease."""
        return bus.claim_task(task_id, agent, lease_seconds)

    @mcp.tool()
    def taskbus_claim_next_task(
        agent: str, project: str | None = None, lease_seconds: int = 1800
    ) -> dict[str, Any]:
        """Claim the next eligible task for an agent."""
        return bus.claim_next_task(agent, project, lease_seconds)

    @mcp.tool()
    def taskbus_heartbeat(
        task_id: str, agent: str, lease_seconds: int = 1800
    ) -> dict[str, Any]:
        """Renew a task lease."""
        return bus.heartbeat(task_id, agent, lease_seconds)

    @mcp.tool()
    def taskbus_release_task(task_id: str, agent: str) -> dict[str, Any]:
        """Return a claimed task to the inbox."""
        return bus.release_task(task_id, agent)

    @mcp.tool()
    def taskbus_update_task(
        task_id: str,
        agent: str,
        status: str | None = None,
        result: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Update task status or result. Done tasks require evidence."""
        return bus.update_task(task_id, agent, status, result)

    @mcp.tool()
    def taskbus_record_evidence(
        task_id: str,
        agent: str,
        kind: str,
        uri: str = "",
        digest: str = "",
        note: str = "",
    ) -> dict[str, Any]:
        """Record evidence metadata such as a file, URI, commit, or note."""
        return bus.record_evidence(task_id, agent, kind, uri, digest, note)

    @mcp.tool()
    def taskbus_message(
        task_id: str, sender: str, body: str, recipient: str = "user"
    ) -> dict[str, Any]:
        """Send a concise task handoff or status message."""
        return bus.message_task(task_id, sender, body, recipient)

    @mcp.tool()
    def taskbus_inbox(agent: str, limit: int = 50) -> list[dict[str, Any]]:
        """List unread messages for an agent."""
        return bus.inbox(agent, limit)

    @mcp.tool()
    def taskbus_ack_messages(agent: str, up_to: int | None = None) -> dict[str, Any]:
        """Acknowledge messages up to a message id."""
        return bus.ack_messages(agent, up_to)

    @mcp.tool()
    def taskbus_request_approval(
        task_id: str, requested_by: str, action: str, reason: str = ""
    ) -> dict[str, Any]:
        """Request human approval for a consequential action."""
        return bus.request_approval(task_id, requested_by, action, reason)

    @mcp.tool()
    def taskbus_list_approvals(
        status: str | None = "pending",
    ) -> list[dict[str, Any]]:
        """List approval requests. Decisions are made outside the agent MCP surface."""
        return bus.list_approvals(status)

    return mcp


def main() -> int:
    root = os.environ.get("AGENT_TASKBUS_HOME", str(default_root()))
    bus = TaskBus(root)
    try:
        server = build_server(bus)
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    server.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
