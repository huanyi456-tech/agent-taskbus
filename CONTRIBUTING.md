# Contributing

## Development

```bash
python -m pip install -e .
PYTHONPATH=src python -m unittest discover -s tests -v
```

## Privacy rules

- Use temporary directories and fictional agents in tests.
- Never commit SQLite databases, task exports, logs, credentials, or personal
  configuration.
- Do not add absolute home-directory paths.
- Keep example data generic and safe to publish.

## Scope

Version 0.1 focuses on task lifecycle, leases, messages, evidence, and human
approvals. Memory, knowledge bases, dashboards, sales pipelines, and automatic
agent execution are intentionally out of scope.
