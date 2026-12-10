"""plan-lint setup: the fixture's test command. `.superlite/` is git-ignored, so `start/` cannot carry it; the runner calls this after the first commit."""
from __future__ import annotations

import json
from pathlib import Path

CONFIG = {"language": "python", "test": "python3 -m pytest", "test_file": "python3 -m pytest {files}", "pythonpath": ["src"]}


def setup(work: Path) -> None:
    dest = work / ".superlite" / "test-cmd.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(CONFIG, indent=2) + "\n", encoding="utf-8")
