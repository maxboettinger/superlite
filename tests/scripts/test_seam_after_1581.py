"""#1581: `contract --after Tn` closes the seam incidents that await Tn once its tests pass; commit_task launches it."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS.parents[2] / "src" / "superlite" / "workflow" / f"{name}.py")  # both moved there (W3.9)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


pt_review = _load("pt_review")
commit_task = _load("commit_task")

PLAN = textwrap.dedent("""\
    # trend plan

    ```mermaid
    flowchart LR
    %% taskgraph
    T2 --> T6
    ```

    ### T2 base · Complexity 2
    **Owns:** pkg/base.py
    **Produces:** none

    ### T6 trend view · Complexity 3
    **Owns:** tests/test_trend.py
    **Consumes:** none (T2)

    ### T7 runner trend · Complexity 3
    **Owns:** pkg/runner.py
    **Produces:** pkg.runner.Runner.trend(self, days: int) -> list[float]
""")

TREND_TEST = "from pkg.runner import Runner\n\n\ndef test_trend():\n    assert Runner().trend(3) == [1.0]\n"
OLD_RUNNER = "class Runner:\n    pass\n"
NEW_RUNNER = "class Runner:\n    def trend(self, days):\n        return [1.0]\n"
LOC = "tests/test_trend.py"


@pytest.fixture()
def proj(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    root = tmp_path / "proj"
    (root / "pkg").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / ".superlite").mkdir()
    (root / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (root / "pkg" / "base.py").write_text("VALUE = 1\n", encoding="utf-8")
    (root / "pkg" / "runner.py").write_text(NEW_RUNNER, encoding="utf-8")
    (root / LOC).write_text(TREND_TEST, encoding="utf-8")
    (root / "plan.md").write_text(PLAN, encoding="utf-8")
    ledger(root, "T2", "T6", "T7")
    return root


def ledger(root: Path, *tasks: str) -> None:
    (root / ".superlite" / "progress.md").write_text("".join(f"- commit {t} abc123{i}\n" for i, t in enumerate(tasks)), encoding="utf-8")


def waiter(awaits: str = "T7", task: str = "T6", line: int = 5) -> dict:
    return {"file": LOC, "line": line, "context": f"seam {awaits}↔{task}: tests fail, not committed yet", "agent": "pt_review",
            "kind": "exception", "resolution": "open", "task": task, "awaits": awaits, "epoch": time.time() - 100}


def write_log(root: Path, *entries: dict) -> None:
    (root / ".superlite" / "incidents.jsonl").write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")


def log_of(root: Path) -> list[dict]:
    p = root / ".superlite" / "incidents.jsonl"
    return [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()] if p.is_file() else []


def after(root: Path, task: str = "T7") -> int:
    return pt_review.main(["contract", "--plan", str(root / "plan.md"), "--root", str(root), "--after", task,
                           "--ledger", str(root / ".superlite" / "progress.md"), "--timeout", "60"])


def test_after_closes_a_passing_incident(proj: Path, capsys):
    write_log(proj, waiter())
    assert after(proj) == 0
    log = log_of(proj)
    assert len(log) == 2
    fixed = log[-1]
    assert (fixed["file"], fixed["line"], fixed["resolution"]) == (LOC, 5, "fixed")
    assert fixed["context"].startswith("fixed: T7 committed")
    assert f"PASS: {LOC}:5 closed: T7 committed" in capsys.readouterr().out
    assert after(proj) == 0
    assert "no incident awaits it" in capsys.readouterr().out


def test_after_keeps_a_failing_one_open(proj: Path, capsys):
    (proj / "pkg" / "runner.py").write_text(OLD_RUNNER, encoding="utf-8")
    write_log(proj, waiter())
    assert after(proj) == 1
    log = log_of(proj)
    assert len(log) == 2
    assert log[-1]["resolution"] == "open" and "awaits" not in log[-1]
    assert not any(e["resolution"] == "fixed" for e in log)
    assert "FAIL:" in capsys.readouterr().out
    assert after(proj) == 0  # the open entry no longer awaits T7: nothing is rerun twice


def test_after_skipped_rerun_stays_open(proj: Path, capsys):
    (proj / LOC).write_text("VALUE = 1\n", encoding="utf-8")  # collects no tests
    write_log(proj, waiter())
    assert after(proj) == 1
    assert "SKIP:" in capsys.readouterr().out
    (proj / LOC).unlink()  # owns no existing test file
    assert after(proj) == 1
    assert "SKIP:" in capsys.readouterr().out
    assert len(log_of(proj)) == 1


def test_awaiting_ignores_a_closed_waiter(tmp_path: Path):
    log = tmp_path / "incidents.jsonl"
    log.write_text(json.dumps(waiter()) + "\n", encoding="utf-8")
    assert commit_task.awaiting(log, "T7") is True
    assert commit_task.awaiting(log, "T8") is False
    assert commit_task.awaiting(tmp_path / "missing.jsonl", "T7") is False
    closed = {"file": LOC, "line": 5, "context": "fixed: T7 committed", "agent": "pt_review", "kind": "exception", "resolution": "fixed"}
    log.write_text(json.dumps(waiter()) + "\n" + json.dumps(closed) + "\n", encoding="utf-8")
    assert commit_task.awaiting(log, "T7") is False


def test_seam_rechecks_when_the_producer_committed_meanwhile(proj: Path, monkeypatch):
    (proj / "pkg" / "runner.py").write_text(OLD_RUNNER, encoding="utf-8")
    ledger(proj, "T2", "T6")
    real = pt_review.append_log

    def hook(path, entry):
        real(path, entry)
        if entry.get("awaits"):  # T7 commits and lands its method while the seam run is writing
            ledger(proj, "T2", "T6", "T7")
            (proj / "pkg" / "runner.py").write_text(NEW_RUNNER, encoding="utf-8")

    monkeypatch.setattr(pt_review, "append_log", hook)
    rc = pt_review.main(["contract", "--plan", str(proj / "plan.md"), "--root", str(proj), "--seam", "T2,T6",
                         "--ledger", str(proj / ".superlite" / "progress.md"), "--timeout", "60"])
    assert rc == 1
    log = log_of(proj)
    assert log[0]["awaits"] == "T7"
    assert log[-1]["resolution"] == "fixed" and log[-1]["context"].startswith("fixed: T7 committed")


def test_after_with_nothing_awaiting(proj: Path, capsys):
    assert after(proj) == 0
    assert capsys.readouterr().out.strip() == "after T7: no incident awaits it"


def test_after_and_seam_exclude_each_other(proj: Path, capsys):
    rc = pt_review.main(["contract", "--plan", str(proj / "plan.md"), "--root", str(proj), "--seam", "T2,T6", "--after", "T7"])
    assert rc == 2


def spawned(monkeypatch, pairs):
    seen: list[list[str]] = []
    monkeypatch.setattr(commit_task, "spawn_background", lambda cmd: seen.append(list(cmd)))
    monkeypatch.setattr(commit_task, "seams", lambda plan: pairs)
    return seen


def test_launch_starts_after_run(proj: Path, monkeypatch):
    log = proj / ".superlite" / "incidents.jsonl"
    write_log(proj, waiter())
    seen = spawned(monkeypatch, [])
    ledger_path = proj / ".superlite" / "progress.md"
    assert commit_task.launch_seam_checks(proj / "plan.md", "T7", ledger_path, log) == ["after T7"]
    (cmd,) = seen
    assert "--after" in cmd and "T7" in cmd and "--ledger" in cmd and str(ledger_path) in cmd


def test_seam_launch_passes_the_ledger(proj: Path, monkeypatch):
    seen = spawned(monkeypatch, [("T2", "T6")])
    ledger_path = proj / ".superlite" / "progress.md"
    commit_task.launch_seam_checks(proj / "plan.md", "T6", ledger_path, proj / ".superlite" / "incidents.jsonl")
    (cmd,) = seen
    assert cmd[cmd.index("--ledger") + 1] == str(ledger_path)
    assert "--after" not in cmd


def test_long_output_line_keeps_the_blame(proj: Path, monkeypatch):
    (proj / "pkg" / "runner.py").write_text(OLD_RUNNER, encoding="utf-8")
    ledger(proj, "T2", "T6")
    out = "E   AttributeError: 'Runner' object has no attribute 'trend'\n" + "x" * 400 + "\n"
    fake = subprocess.CompletedProcess([], 1, stdout=out, stderr="")
    monkeypatch.setattr(pt_review.pyrun, "run_tree", lambda *a, **k: fake)
    pt_review.main(["contract", "--plan", str(proj / "plan.md"), "--root", str(proj), "--seam", "T2,T6",
                    "--ledger", str(proj / ".superlite" / "progress.md"), "--timeout", "60"])
    (entry,) = log_of(proj)
    assert entry["context"].endswith("comes from T7, not committed yet")
    assert len(entry["context"]) <= 200
