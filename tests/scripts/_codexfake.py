"""Test helper: point the codex transport at the fake `codex` CLI in tests/scripts/fixtures/codex."""
import json
from pathlib import Path
from typing import Any

FAKE = Path(__file__).parent / "fixtures" / "codex" / "codex"


class CodexWorld:
    def __init__(self, log_file: Path) -> None:
        self.log_file = log_file

    def calls(self) -> list[dict[str, Any]]:
        if not self.log_file.exists():
            return []
        return [json.loads(line) for line in self.log_file.read_text().splitlines() if line]


def install(tmp_path: Path, monkeypatch: Any) -> CodexWorld:
    log = tmp_path / "codex-log.jsonl"
    monkeypatch.setenv("SUPERLITE_CODEX_BIN", str(FAKE))
    monkeypatch.setenv("FAKE_CODEX_LOG", str(log))
    for name in ("FAKE_CODEX_HANG", "FAKE_CODEX_EXIT", "FAKE_CODEX_STDERR", "FAKE_CODEX_OUTPUT",
                 "FAKE_CODEX_OUTPUT_ASTRA", "FAKE_CODEX_OUTPUT_SOL"):
        monkeypatch.delenv(name, raising=False)
    return CodexWorld(log)
