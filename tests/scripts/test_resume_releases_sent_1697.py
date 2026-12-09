"""resume releases a task dispatched before the stop that left no checkpoint and no changed file (#1697)."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

from test_plan_tools import make_plan, pt
from test_run_scripts import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import orchestrator  # noqa: E402
import plan_tools  # noqa: E402
import state  # noqa: E402

RELEASE = re.compile(r"^- resume: released T2 \(dispatched, no checkpoint, no changes\) at \d\d:\d\d:\d\d$")


def git(root, *args):
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def setup(tmp_path, ledger_extra=""):
    """A checkout with plan T1, T2; T1 dispatched and checkpointed, T2 dispatched only; both recorded as sent."""
    root = tmp_path / "r"
    root.mkdir()
    git(root, "init", "-q")
    git(root, "config", "user.email", "t@example.com")
    git(root, "config", "user.name", "t")
    p = make_plan(root, [{"id": "T1", "time": 2}, {"id": "T2", "time": 2}], header="**Worktree:** none")
    (root / "src" / "pkg").mkdir(parents=True)
    (root / "src" / "pkg" / "t2.py").write_text("x\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "base")
    sha = git(root, "rev-parse", "HEAD")
    sd = root / ".superlite"
    sd.mkdir(exist_ok=True)
    (sd / "progress.md").write_text(f"# Progress ledger\n\n- unblocked: dispatched T1 T2\n- commit T1 {sha[:10]}\n{ledger_extra}", encoding="utf-8")
    lint(p)
    plan_tools.record_sent(sd, str(p), ["T1", "T2"])
    return root, p, sd


def resume_cli(p):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    env["SUPERLITE_SESSION_ID"] = "new"
    return subprocess.run([sys.executable, str(SCRIPTS / "orchestrator.py"), "resume", "--plan", str(p)], capture_output=True, text=True, env=env)


def note(p, tid, text="a note"):
    line = f"**Owns:** src/pkg/{tid.lower()}.py, tests/test_{tid.lower()}.py\n"
    src = p.read_text(encoding="utf-8")
    p.write_text(src.replace(line, f"{line}**Notes:** {text}\n"), encoding="utf-8")


def lint(p):
    return pt("lint", "--stable", "--plan", p, cwd=p.parent)


def sent(sd):
    return json.loads((sd / "sent.json").read_text(encoding="utf-8"))


def test_park_resume_edit_no_frozen(tmp_path):
    root, p, sd = setup(tmp_path)
    cp = resume_cli(p)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert any(ln.startswith("resume: released T2:") for ln in cp.stdout.splitlines()), cp.stdout
    assert RELEASE.match((sd / "progress.md").read_text(encoding="utf-8").rstrip("\n").splitlines()[-1])
    assert set(sent(sd)) == {"T1"}
    note(p, "T2")
    assert "FROZEN:" not in lint(p).out
    note(p, "T2", "second")
    assert "FROZEN:" not in lint(p).out


def test_checkpointed_task_stays_frozen(tmp_path):
    root, p, sd = setup(tmp_path)
    resume_cli(p)
    note(p, "T1")
    assert "FROZEN: T1 block changed after dispatch" in lint(p).out


def test_changed_task_not_released(tmp_path):
    root, p, sd = setup(tmp_path)
    (root / "src" / "pkg" / "t2.py").write_text("changed\n", encoding="utf-8")
    cp = resume_cli(p)
    assert "resume: released" not in cp.stdout, cp.stdout
    assert "T2" in sent(sd)
    note(p, "T2")
    assert "FROZEN: T2" in lint(p).out


def test_never_dispatched_task_not_released(tmp_path):
    root, p, sd = setup(tmp_path)
    sha = git(root, "rev-parse", "HEAD")
    (sd / "progress.md").write_text(f"- unblocked: dispatched T1\n- commit T1 {sha[:10]}\n", encoding="utf-8")
    before = (sd / "progress.md").read_text(encoding="utf-8")
    cp = resume_cli(p)
    assert "resume: released" not in cp.stdout, cp.stdout
    assert (sd / "progress.md").read_text(encoding="utf-8") == before


def test_pool_held_task_not_released(tmp_path):
    root, p, sd = setup(tmp_path)
    (sd / "pool.json").write_text(json.dumps({"agents": [{"name": "a", "current": "T2"}]}), encoding="utf-8")
    ledger, rec = (sd / "progress.md").read_text(encoding="utf-8"), (sd / "sent.json").read_text(encoding="utf-8")
    assert orchestrator.release_stale(sd, ["T2"], p) == []
    assert (sd / "progress.md").read_text(encoding="utf-8") == ledger
    assert (sd / "sent.json").read_text(encoding="utf-8") == rec


def test_live_owner_releases_nothing(tmp_path, monkeypatch, capsys):
    root, p, sd = setup(tmp_path)
    monkeypatch.setattr(state, "live_owner", lambda _sd: "other")
    assert orchestrator.resume(sd, str(p)) == 0
    assert "resume: released" not in capsys.readouterr().out
    assert "T2" in sent(sd)


def test_redispatch_freezes_again(tmp_path):
    root, p, sd = setup(tmp_path)
    resume_cli(p)
    with open(sd / "progress.md", "a", encoding="utf-8") as f:
        f.write("- unblocked: dispatched T2\n")
    plan_tools.record_sent(sd, str(p), ["T2"])
    note(p, "T2")
    assert "FROZEN: T2" in lint(p).out


def test_dispatched_tasks_reads_ledger_in_order(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    led = sd / "progress.md"
    led.write_text("- unblocked: dispatched T1 T2\n- resume: released T2 (dispatched, no checkpoint, no changes) at 10:00:00\n", encoding="utf-8")
    assert plan_tools.dispatched_tasks(sd) == {"T1"}
    with open(led, "a", encoding="utf-8") as f:
        f.write("- unblocked: dispatched T2\n")
    assert plan_tools.dispatched_tasks(sd) == {"T1", "T2"}
    with open(led, "a", encoding="utf-8") as f:
        f.write("- commit T3 abc1234\n- resume: released T3 (dispatched, no checkpoint, no changes) at 10:00:01\n")
    assert "T3" in plan_tools.dispatched_tasks(sd)


def test_drop_sent_keeps_others_and_tolerates_missing(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    plan_tools.drop_sent(sd, ["T2"])
    assert not (sd / "sent.json").exists()
    (sd / "sent.json").write_text(json.dumps({"T1": {"block": "a"}, "T2": {"block": "b"}}), encoding="utf-8")
    plan_tools.drop_sent(sd, ["T2", "T9"])
    assert sent(sd) == {"T1": {"block": "a"}}


def test_resume_lines_unchanged(tmp_path):
    root, p, sd = setup(tmp_path)
    assert orchestrator.resume_lines(sd, p) == orchestrator.resume_report(sd, p)[0]


def stable_plan(sd, p):
    return json.loads((sd / "stable.json").read_text(encoding="utf-8")).get("plan")


def snap(sd):
    return (sd / "progress.md").read_text(encoding="utf-8"), (sd / "sent.json").read_text(encoding="utf-8")


def test_failed_prune_releases_nothing(tmp_path):
    root, p, sd = setup(tmp_path)
    (sd / "pool.json").write_text("{", encoding="utf-8")
    before = snap(sd)
    cp = resume_cli(p)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "pool: not pruned:" in cp.stdout
    assert "released" not in cp.stdout
    assert snap(sd) == before


def test_other_plan_releases_nothing(tmp_path):
    root, p, sd = setup(tmp_path)
    second = make_plan(root, [{"id": "T1", "time": 2}, {"id": "T2", "time": 2, "owns": "src/other/x.py"}], header="**Worktree:** none", name="second.md")
    before = snap(sd)
    cp = resume_cli(second)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "resume: released" not in cp.stdout
    lines = [ln for ln in cp.stdout.splitlines() if ln.startswith("resume: nothing released:")]
    assert lines == [f"resume: nothing released: {second} is not the run's plan {stable_plan(sd, p)}"], cp.stdout
    assert snap(sd) == before
    assert "T2" in sent(sd)


def test_external_task_not_released(tmp_path):
    root, p, sd = setup(tmp_path)
    src = p.read_text(encoding="utf-8")
    line = "**Owns:** src/pkg/t2.py, tests/test_t2.py\n"
    p.write_text(src.replace(line, f"{line}**Repo:** {tmp_path / 'shared'}\n"), encoding="utf-8")
    cp = resume_cli(p)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "resume: released" not in cp.stdout, cp.stdout


def test_also_touches_edit_not_released(tmp_path):
    root, p, sd = setup(tmp_path)
    src = p.read_text(encoding="utf-8")
    line = "**Owns:** src/pkg/t2.py, tests/test_t2.py\n"
    p.write_text(src.replace(line, f"{line}**Also-touches:** src/pkg/t1.py\n"), encoding="utf-8")
    (root / "src" / "pkg" / "t1.py").write_text("edited\n", encoding="utf-8")
    cp = resume_cli(p)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "resume: released" not in cp.stdout, cp.stdout


def test_busy_fleet_worker_not_released(tmp_path):
    root, p, sd = setup(tmp_path)
    (sd / "pool.json").write_text(json.dumps({"agents": []}), encoding="utf-8")
    (sd / "fleet.json").write_text(json.dumps({"workers": {"W9": {"state": "busy", "task": "T2"}}}), encoding="utf-8")
    assert orchestrator.release_stale(sd, ["T2"], p) == []
    assert "T2" in sent(sd)


def test_drop_failure_writes_no_release_line(tmp_path, monkeypatch, capsys):
    root, p, sd = setup(tmp_path)
    # another test file may re-register sys.modules["plan_tools"]; the lazy import then returns that copy
    import importlib.util
    spec = importlib.util.spec_from_file_location("plan_tools", SCRIPTS / "plan_tools.py")
    fresh = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fresh)
    monkeypatch.setitem(sys.modules, "plan_tools", fresh)
    for mod in {id(m): m for m in (plan_tools, fresh)}.values():
        monkeypatch.setattr(mod, "drop_sent", lambda *_a, **_k: False)
    before = snap(sd)
    assert orchestrator.release_stale(sd, ["T2"], p) == []
    assert snap(sd) == before
    assert orchestrator.resume(sd, str(p)) == 0
    assert "resume: not released T2: its sent record could not be dropped" in capsys.readouterr().out
    assert snap(sd) == before


def test_drop_sent_returns_status(tmp_path, monkeypatch):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    assert plan_tools.drop_sent(sd, ["T2"]) is True
    (sd / "sent.json").write_text(json.dumps({"T1": {"block": "a"}, "T2": {"block": "b"}}), encoding="utf-8")
    assert plan_tools.drop_sent(sd, ["T2"]) is True
    before = (sd / "sent.json").read_bytes()
    (sd / "sent.json").write_text(json.dumps({"T1": {"block": "a"}, "T2": {"block": "b"}}), encoding="utf-8")
    before = (sd / "sent.json").read_bytes()

    def boom(*_a, **_k):
        raise OSError("no")
    monkeypatch.setattr(os, "replace", boom)
    assert plan_tools.drop_sent(sd, ["T2"]) is False
    assert (sd / "sent.json").read_bytes() == before


def test_dead_worker_task_released_and_offered(tmp_path):
    root, p, sd = setup(tmp_path)
    (sd / "pool.json").write_text(json.dumps({"agents": [{"name": "a", "session": "gone", "current": "T2"}]}), encoding="utf-8")
    cp = resume_cli(p)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert any(ln.startswith("resume: released T2:") for ln in cp.stdout.splitlines()), cp.stdout
    out = lint(p).out
    assert any(ln.startswith("DISPATCH NOW:") and "T2" in ln for ln in out.splitlines()), out
    note(p, "T2")
    assert "FROZEN:" not in lint(p).out
