"""Test helper: point the t3 client at the fake `t3` CLI in tests/scripts/fixtures/t3."""
import json
import os
import subprocess
from pathlib import Path
from typing import Any

FAKE = Path(__file__).parent / "fixtures" / "t3" / "t3"


class T3World:
    def __init__(self, state_file: Path, log_file: Path) -> None:
        self.state_file = state_file
        self.log_file = log_file

    def state(self) -> dict[str, Any]:
        if not self.state_file.exists():
            return {"projects": {}, "threads": {}, "next_project": 0, "next_thread": 0}
        return json.loads(self.state_file.read_text())

    def _save(self, st: dict[str, Any]) -> None:
        self.state_file.write_text(json.dumps(st))

    def set_thread(self, tid: str, **fields: Any) -> None:
        st = self.state()
        st["threads"][tid].update(fields)
        self._save(st)

    def add_project(self, root: str) -> str:
        out = subprocess.run([str(FAKE), "project", "add", root, "--title", root], capture_output=True, text=True, check=True,
                             env={"FAKE_T3_STATE": str(self.state_file), "PATH": "/usr/bin:/bin"}).stdout
        return out.split()[2]

    def add_thread(self, project_root: str, title: str) -> str:
        """A running thread the test did not start itself (the lead's), in the project at project_root."""
        if not any(p["root"] == project_root for p in self.state()["projects"].values()):
            self.add_project(project_root)
        st = self.state()
        project = next(p["id"] for p in st["projects"].values() if p["root"] == project_root)
        st["next_thread"] += 1
        tid = f"thr-{st['next_thread']}"
        st["threads"][tid] = {
            "threadId": tid, "projectId": project, "title": title, "status": "running", "link": f"t3://thread/{tid}",
            "providerInstanceId": "", "latestRunId": f"run-{st['next_thread']}-1", "pendingRequestCount": 0,
            "pendingBackgroundTasks": [], "runs": 1, "messages": [], "worktreePath": None, "branch": None,
        }
        self._save(st)
        return tid

    def calls(self) -> list[list[str]]:
        if not self.log_file.exists():
            return []
        return [json.loads(line) for line in self.log_file.read_text().splitlines() if line]


def install(tmp_path: Path, monkeypatch: Any) -> T3World:
    state, log = tmp_path / "t3-state.json", tmp_path / "t3-log.jsonl"
    monkeypatch.setenv("SUPERLITE_T3_BIN", str(FAKE))
    monkeypatch.setenv("FAKE_T3_STATE", str(state))
    monkeypatch.setenv("FAKE_T3_LOG", str(log))
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    for name in ("FAKE_T3_FAIL", "FAKE_T3_BIND", "FAKE_T3_START_STATUS", "FAKE_T3_REPLY", "FAKE_T3_SWITCH_TO", "FAKE_T3_SEND_REPLY", "FAKE_T3_SEND_STATUS",
                 "FAKE_T3_NO_THREAD", "FAKE_T3_WAIT", "FAKE_T3_END_STATUS", "FAKE_T3_OUTPUT", "FAKE_T3_WAIT_DELAY",
                 "FAKE_T3_WF_END", "FAKE_T3_WF_ERROR"):
        monkeypatch.delenv(name, raising=False)
    for name in [k for k in os.environ if k.startswith("FAKE_T3_OUTPUT_")]:
        monkeypatch.delenv(name)
    return T3World(state, log)
