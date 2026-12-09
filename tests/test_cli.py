from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from agent_taskbus.cli import main


class CliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def run_cli(self, *args: str) -> tuple[int, str, str]:
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["--root", str(self.root), *args])
        return code, out.getvalue(), err.getvalue()

    def test_cli_task_flow(self) -> None:
        code, out, _ = self.run_cli(
            "register-agent",
            "--id",
            "codex",
            "--name",
            "Codex",
        )
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["id"], "codex")

        code, out, _ = self.run_cli(
            "create",
            "--title",
            "Example",
            "--goal",
            "Run a dry test.",
            "--created-by",
            "codex",
        )
        self.assertEqual(code, 0)
        task_id = json.loads(out)["id"]

        code, out, _ = self.run_cli(
            "claim", task_id, "--agent", "codex", "--lease-seconds", "60"
        )
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["status"], "claimed")


if __name__ == "__main__":
    unittest.main()
