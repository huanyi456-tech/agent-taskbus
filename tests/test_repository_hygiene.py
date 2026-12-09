from __future__ import annotations

import unittest
from pathlib import Path


class RepositoryHygieneTests(unittest.TestCase):
    def test_no_runtime_state_or_absolute_home_paths(self) -> None:
        root = Path(__file__).resolve().parents[1]
        forbidden_suffixes = (".db", ".sqlite", ".sqlite3", ".sqlite3-wal", ".sqlite3-shm")
        home_prefix = "/" + "Users/"
        runtime_files: list[str] = []
        absolute_paths: list[str] = []
        for path in root.rglob("*"):
            if not path.is_file() or ".git" in path.parts:
                continue
            if path.name.endswith(forbidden_suffixes):
                runtime_files.append(str(path.relative_to(root)))
            if path.suffix in {".md", ".py", ".toml", ".json", ".yml", ".yaml"}:
                text = path.read_text(encoding="utf-8", errors="ignore")
                if home_prefix in text and path.name != Path(__file__).name:
                    absolute_paths.append(str(path.relative_to(root)))
        self.assertEqual(runtime_files, [])
        self.assertEqual(absolute_paths, [])


if __name__ == "__main__":
    unittest.main()
