# Agent Taskbus

Agent Taskbus is a local-first task bus for coordinating multiple coding agents.
It lets Codex, Claude Code, DeepSeek, and other local agents share one task
ledger without giving up control of their logs, credentials, or execution
environment.

Version 0.1 intentionally stays narrow:

- Create tasks with goals, constraints, and acceptance criteria.
- Claim tasks with renewable leases.
- Hand off work through task messages.
- Record evidence before marking work done.
- Request approvals for consequential actions.
- Expose the same core over CLI and MCP.

Memory systems, knowledge bases, dashboards, sales pipelines, and automatic
agent execution are out of scope.

## Install

```bash
python -m pip install -e .
```

For the MCP server:

```bash
python -m pip install -e ".[mcp]"
```

Version 0.1 uses the MCP 1.x `FastMCP` API. MCP 2.x renamed that API and will be
supported in a later release.

The default state directory is `~/.agent-taskbus`. Override it with
`AGENT_TASKBUS_HOME`.

## Quick start

```bash
agent-taskbus init

agent-taskbus register-agent \
  --id codex \
  --name Codex \
  --capability coding \
  --capability review

agent-taskbus register-agent \
  --id claude-code \
  --name "Claude Code" \
  --capability coding

agent-taskbus create \
  --title "Add retry handling" \
  --goal "Add bounded retries to the request client." \
  --created-by codex \
  --owner claude-code \
  --acceptance "Unit tests pass" \
  --constraint "Do not change the public API"

agent-taskbus claim-next --agent claude-code
```

The `create` command prints a task id. Use it for the remaining commands:

```bash
agent-taskbus update TASK_ID --agent claude-code --status in_progress

agent-taskbus evidence TASK_ID \
  --agent claude-code \
  --kind commit \
  --uri commit:abc123 \
  --note "Unit tests pass"

agent-taskbus update TASK_ID --agent claude-code --status review
agent-taskbus update TASK_ID \
  --agent claude-code \
  --status done \
  --result-json '{"summary":"Implemented and verified."}'
```

## Handoffs and approvals

```bash
agent-taskbus message TASK_ID \
  --sender claude-code \
  --to codex \
  --body "Implementation is ready for review."

agent-taskbus inbox --agent codex
agent-taskbus ack --agent codex

agent-taskbus approval-request TASK_ID \
  --agent codex \
  --action "Publish the release" \
  --reason "External side effect"
```

An agent can request approval. The local human decides it outside the agent MCP
surface:

```bash
agent-taskbus approval-decide APPROVAL_ID --approve --note "Reviewed"
```

## MCP

Start the MCP server with:

```bash
AGENT_TASKBUS_HOME="$HOME/.agent-taskbus" taskbus-mcp
```

The server exposes task lifecycle, leases, messages, evidence, and approval
requests. It deliberately does not expose an approval-decision tool.

## Data model and privacy

- SQLite database: `~/.agent-taskbus/taskbus.sqlite3`
- The state directory is restricted to mode `0700` and the database to `0600`
  on platforms that support POSIX permissions.
- Task messages and evidence metadata are plain text.
- Never put credentials, cookies, private keys, or personal files in task data.
- The repository contains no runtime database, agent configuration, logs, or
  user-specific shared context.
- Tests use temporary directories and fictional agents.

See [SECURITY.md](SECURITY.md) for the local trust model.

## Development

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
```

## License

MIT
