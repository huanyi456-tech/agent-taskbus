# Security

Agent Taskbus is a local coordination tool. It does not provide network
authentication, multi-user authorization, or encryption at rest.

## Data handling

- The database is stored under `~/.agent-taskbus` by default.
- Set `AGENT_TASKBUS_HOME` to place state in another private directory.
- Do not write API keys, cookies, passwords, private keys, or customer data into
  task titles, goals, messages, evidence notes, or result objects.
- Evidence records should contain metadata such as a path, commit id, URL, or
  digest, not the sensitive file itself.
- Task messages are plain text in SQLite and should be treated as logs.

## Trust boundary

The MCP server can request approval but cannot decide one. The CLI exposes the
human decision command, but local process isolation is still the operator's
responsibility. Anyone who can run commands as the current user can access the
local database.

## Reporting

Do not open a public issue containing a credential or personal data. Revoke the
credential first, then report the problem through the repository's private
security contact once one is configured.
