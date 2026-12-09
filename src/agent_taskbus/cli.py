"""Command-line interface for Agent Taskbus."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from .storage import TaskBus, default_root
from .models import TaskBusError


def emit(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True))


def parse_json_object(value: str | None) -> dict[str, Any] | None:
    if value is None:
        return None
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as exc:
        raise TaskBusError(f"Invalid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise TaskBusError("JSON value must be an object.")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agent-taskbus",
        description="Local-first task coordination for coding agents.",
    )
    parser.add_argument(
        "--root",
        default=str(default_root()),
        help="State directory (default: AGENT_TASKBUS_HOME or ~/.agent-taskbus).",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("init", help="Create the database and schema.")
    commands.add_parser("status", help="Show task and message counts.")
    commands.add_parser("agents", help="List registered agents.")

    register = commands.add_parser("register-agent", help="Register or update an agent.")
    register.add_argument("--id", required=True)
    register.add_argument("--name", required=True)
    register.add_argument("--kind", default="cli")
    register.add_argument("--transport", default="")
    register.add_argument("--capability", action="append", default=[])

    create = commands.add_parser("create", help="Create a task.")
    create.add_argument("--title", required=True)
    create.add_argument("--goal", required=True)
    create.add_argument("--created-by", required=True)
    create.add_argument("--project", default="default")
    create.add_argument("--owner")
    create.add_argument("--priority", type=int, default=3)
    create.add_argument("--risk", choices=("L0", "L1", "L2", "L3"), default="L1")
    create.add_argument("--input", action="append", default=[])
    create.add_argument("--constraint", action="append", default=[])
    create.add_argument("--acceptance", action="append", default=[])

    list_cmd = commands.add_parser("list", help="List tasks.")
    list_cmd.add_argument("--status")
    list_cmd.add_argument("--owner")
    list_cmd.add_argument("--project")
    list_cmd.add_argument("--limit", type=int, default=50)

    show = commands.add_parser("show", help="Show one task and its history.")
    show.add_argument("task_id")

    claim = commands.add_parser("claim", help="Claim an inbox task.")
    claim.add_argument("task_id")
    claim.add_argument("--agent", required=True)
    claim.add_argument("--lease-seconds", type=int, default=1800)

    claim_next = commands.add_parser("claim-next", help="Claim the next eligible task.")
    claim_next.add_argument("--agent", required=True)
    claim_next.add_argument("--project")
    claim_next.add_argument("--lease-seconds", type=int, default=1800)

    heartbeat = commands.add_parser("heartbeat", help="Renew a task lease.")
    heartbeat.add_argument("task_id")
    heartbeat.add_argument("--agent", required=True)
    heartbeat.add_argument("--lease-seconds", type=int, default=1800)

    release = commands.add_parser("release", help="Return a task to the inbox.")
    release.add_argument("task_id")
    release.add_argument("--agent", required=True)

    commands.add_parser("watchdog", help="Block tasks whose leases have expired.")

    update = commands.add_parser("update", help="Update task status or result.")
    update.add_argument("task_id")
    update.add_argument("--agent", required=True)
    update.add_argument(
        "--status",
        choices=("in_progress", "blocked", "review", "done", "cancelled"),
    )
    update.add_argument("--result-json")

    evidence = commands.add_parser("evidence", help="Record task evidence.")
    evidence.add_argument("task_id")
    evidence.add_argument("--agent", required=True)
    evidence.add_argument("--kind", required=True, choices=("artifact", "commit", "file", "note", "url"))
    evidence.add_argument("--uri", default="")
    evidence.add_argument("--digest", default="")
    evidence.add_argument("--note", default="")

    message = commands.add_parser("message", help="Send a task message.")
    message.add_argument("task_id")
    message.add_argument("--sender", required=True)
    message.add_argument("--to", default="user")
    message.add_argument("--body", required=True)

    inbox = commands.add_parser("inbox", help="List unread messages.")
    inbox.add_argument("--agent", required=True)
    inbox.add_argument("--limit", type=int, default=50)

    ack = commands.add_parser("ack", help="Acknowledge messages.")
    ack.add_argument("--agent", required=True)
    ack.add_argument("--up-to", type=int)

    request = commands.add_parser("approval-request", help="Request human approval.")
    request.add_argument("task_id")
    request.add_argument("--agent", required=True)
    request.add_argument("--action", required=True)
    request.add_argument("--reason", default="")

    decide = commands.add_parser("approval-decide", help="Decide an approval as the human user.")
    decide.add_argument("approval_id")
    decide.add_argument("--approve", action="store_true")
    decide.add_argument("--reject", action="store_true")
    decide.add_argument("--note", default="")

    approvals = commands.add_parser("approvals", help="List approvals.")
    approvals.add_argument("--status", choices=("pending", "approved", "rejected"))
    return parser


def run(args: argparse.Namespace, bus: TaskBus) -> Any:
    if args.command == "init":
        return bus.init()
    if args.command == "status":
        return bus.status()
    if args.command == "agents":
        return bus.list_agents()
    if args.command == "register-agent":
        return bus.register_agent(
            args.id,
            args.name,
            kind=args.kind,
            transport=args.transport,
            capabilities=args.capability,
        )
    if args.command == "create":
        return bus.create_task(
            title=args.title,
            goal=args.goal,
            created_by=args.created_by,
            project=args.project,
            owner=args.owner,
            priority=args.priority,
            risk_level=args.risk,
            inputs=args.input,
            constraints=args.constraint,
            acceptance=args.acceptance,
        )
    if args.command == "list":
        return bus.list_tasks(
            status=args.status,
            owner=args.owner,
            project=args.project,
            limit=args.limit,
        )
    if args.command == "show":
        return bus.get_task(args.task_id, include_detail=True)
    if args.command == "claim":
        return bus.claim_task(args.task_id, args.agent, args.lease_seconds)
    if args.command == "claim-next":
        return bus.claim_next_task(
            args.agent, project=args.project, lease_seconds=args.lease_seconds
        )
    if args.command == "heartbeat":
        return bus.heartbeat(args.task_id, args.agent, args.lease_seconds)
    if args.command == "release":
        return bus.release_task(args.task_id, args.agent)
    if args.command == "watchdog":
        return bus.watchdog()
    if args.command == "update":
        return bus.update_task(
            args.task_id,
            args.agent,
            status=args.status,
            result=parse_json_object(args.result_json),
        )
    if args.command == "evidence":
        return bus.record_evidence(
            args.task_id,
            args.agent,
            kind=args.kind,
            uri=args.uri,
            digest=args.digest,
            note=args.note,
        )
    if args.command == "message":
        return bus.message_task(args.task_id, args.sender, args.body, args.to)
    if args.command == "inbox":
        return bus.inbox(args.agent, args.limit)
    if args.command == "ack":
        return bus.ack_messages(args.agent, args.up_to)
    if args.command == "approval-request":
        return bus.request_approval(args.task_id, args.agent, args.action, args.reason)
    if args.command == "approval-decide":
        if args.approve == args.reject:
            raise TaskBusError("Choose exactly one of --approve or --reject.")
        return bus.decide_approval(args.approval_id, "user", args.approve, args.note)
    if args.command == "approvals":
        return bus.list_approvals(args.status)
    raise TaskBusError(f"Unsupported command: {args.command}")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    bus = TaskBus(args.root)
    try:
        if args.command != "init":
            bus.init()
        emit(run(args, bus))
        return 0
    except TaskBusError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
