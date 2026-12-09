from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from agent_taskbus.models import TaskBusError
from agent_taskbus.storage import TaskBus


class TaskBusTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.bus = TaskBus(self.root)
        self.bus.init()
        for agent_id in ("codex", "claude", "deepseek"):
            self.bus.register_agent(agent_id, agent_id.title(), capabilities=["code"])

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_claim_update_and_evidence(self) -> None:
        task = self.bus.create_task(
            "Implement retry",
            "Add bounded retry logic.",
            "codex",
            acceptance=["Tests pass"],
        )
        claimed = self.bus.claim_task(task["id"], "codex", lease_seconds=60)
        self.assertEqual(claimed["status"], "claimed")
        self.bus.heartbeat(task["id"], "codex", lease_seconds=120)
        self.bus.update_task(task["id"], "codex", status="in_progress")
        self.bus.record_evidence(
            task["id"],
            "codex",
            "commit",
            uri="commit:abc123",
            note="Unit tests pass",
        )
        self.bus.update_task(task["id"], "codex", status="review")
        done = self.bus.update_task(
            task["id"],
            "codex",
            status="done",
            result={"summary": "Retry logic implemented and tested."},
        )
        self.assertEqual(done["status"], "done")
        detail = self.bus.get_task(task["id"], include_detail=True)
        self.assertEqual(len(detail["evidence"]), 1)
        self.assertEqual(detail["result"]["summary"], "Retry logic implemented and tested.")

    def test_claim_conflict_and_release(self) -> None:
        task = self.bus.create_task("Review", "Review one patch.", "codex")
        self.bus.claim_task(task["id"], "codex", lease_seconds=60)
        with self.assertRaises(TaskBusError):
            self.bus.claim_task(task["id"], "claude", lease_seconds=60)
        released = self.bus.release_task(task["id"], "codex")
        self.assertEqual(released["status"], "inbox")
        self.assertIsNone(released["owner"])
        claimed = self.bus.claim_task(task["id"], "claude", lease_seconds=60)
        self.assertEqual(claimed["owner"], "claude")

    def test_watchdog_blocks_expired_lease(self) -> None:
        task = self.bus.create_task("Long task", "Exercise lease recovery.", "codex")
        self.bus.claim_task(task["id"], "codex", lease_seconds=0)
        blocked = self.bus.watchdog()
        self.assertEqual(len(blocked), 1)
        self.assertEqual(blocked[0]["status"], "blocked")

    def test_done_requires_evidence(self) -> None:
        task = self.bus.create_task("Finish", "Finish only with evidence.", "codex")
        self.bus.claim_task(task["id"], "codex", lease_seconds=60)
        self.bus.update_task(task["id"], "codex", status="review")
        with self.assertRaises(TaskBusError):
            self.bus.update_task(
                task["id"],
                "codex",
                status="done",
                result={"summary": "Finished."},
            )

    def test_messages_and_approval(self) -> None:
        task = self.bus.create_task("Publish", "Publish a release.", "codex")
        self.bus.claim_task(task["id"], "codex", lease_seconds=60)
        message = self.bus.message_task(
            task["id"], "codex", "Release candidate is ready.", "user"
        )
        self.assertEqual(message["recipient"], "user")
        detail = self.bus.get_task(task["id"], include_detail=True)
        self.assertEqual(detail["messages"][0]["body"], "Release candidate is ready.")
        inbox = self.bus.inbox("user")
        self.assertEqual(len(inbox), 1)
        self.bus.ack_messages("user")
        self.assertEqual(self.bus.inbox("user"), [])

        approval = self.bus.request_approval(
            task["id"], "codex", "Publish v0.1.0", "External side effect"
        )
        with self.assertRaises(TaskBusError):
            self.bus.decide_approval(approval["id"], "codex", True)
        decided = self.bus.decide_approval(
            approval["id"], "user", True, "Approved for testing"
        )
        self.assertEqual(decided["status"], "approved")

    def test_default_database_is_not_source_tree(self) -> None:
        self.assertEqual(self.bus.db_path, self.root.resolve() / "taskbus.sqlite3")
        status = self.bus.status()
        self.assertEqual(status["database"], str(self.bus.db_path))
        json.dumps(status)
        if os.name == "posix":
            self.assertEqual(self.root.stat().st_mode & 0o777, 0o700)
            self.assertEqual(self.bus.db_path.stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
