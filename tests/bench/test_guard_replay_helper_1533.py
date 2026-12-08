"""Research helper crash of the guard replay (#1533, D6). Synthetic commands only."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bench"))

from guard_replay import replay  # noqa: E402
from guard_replay.corpus import ROOT, Fixture, fixture_for  # noqa: E402

TRACEBACK = "echo 'Traceback (most recent call last):' >&2"


def fake_root(tmp_path: Path, sl_body: str) -> Path:
    root = tmp_path / "fake"
    (root / "hooks").mkdir(parents=True, exist_ok=True)
    command = 'bash "${CLAUDE_PLUGIN_ROOT}/hooks/researcher-bash"'
    entry = {"matcher": "Bash", "hooks": [{"type": "command", "command": command}]}
    (root / "hooks" / "hooks.json").write_text(json.dumps({"hooks": {"PreToolUse": [entry]}}))
    (root / "hooks" / "researcher-bash").write_text("#!/usr/bin/env bash\ncat >/dev/null\nexit 0\n")
    scripts = root / "skills" / "subagent-driven-development" / "scripts"
    scripts.mkdir(parents=True, exist_ok=True)
    (scripts / "sl").write_text("#!/usr/bin/env bash\ncat >/dev/null\n" + sl_body + "\n")
    return root


def researcher() -> Fixture:
    return fixture_for("research-bash", None, None, "Bash", "touch x")


def helper_run(outcome):
    return next(run for run in outcome.runs if run.hook == "researcher-bash helper")


def test_helper_crash_is_crash(tmp_path: Path):
    root = fake_root(tmp_path, TRACEBACK + "\nexit 1")
    out = replay.replay(researcher(), root=root)
    assert out.crash == "researcher-bash helper: exit 1"
    run = helper_run(out)
    assert run.refused is False
    assert run.exit == 1
    assert [r.hook for r in out.runs] == ["researcher-bash", "researcher-bash helper"]


def test_helper_traceback_exit_0(tmp_path: Path):
    root = fake_root(tmp_path, TRACEBACK + "\nexit 0")
    out = replay.replay(researcher(), root=root)
    assert out.crash == "researcher-bash helper: traceback"


def test_helper_refusal_is_no_crash(tmp_path: Path):
    root = fake_root(tmp_path, "exit 2")
    out = replay.replay(researcher(), root=root)
    assert out.crash is None
    assert helper_run(out).exit == 2
    assert out.refused is False


def test_helper_runs_only_for_researcher_bash(tmp_path: Path):
    marker = tmp_path / "marker"
    root = fake_root(tmp_path, f"touch '{marker}'\nexit 0")
    plain = replay.replay(Fixture(tool="Bash", command="touch x"), root=root)
    monitor = replay.replay(fixture_for("research-bash", None, None, "Monitor", "touch x"), root=root)
    assert not marker.exists()
    assert all(r.hook != "researcher-bash helper" for r in plain.runs + monitor.runs)
    replay.replay(researcher(), root=root)
    assert marker.exists()


def test_real_helper():
    out = replay.replay(fixture_for("research-bash", None, None, "Bash", "touch probe.txt"), root=ROOT)
    assert out.crash is None
    assert helper_run(out).exit == 2
