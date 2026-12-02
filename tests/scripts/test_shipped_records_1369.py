"""#1369: shipped lines report jira failures and drop done worktree-removal steps."""
import sys
from pathlib import Path
import pytest
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import backlog_run as br  # noqa: E402
from test_backlog_run import bk, get, run, running  # noqa: E402,F401  (bk is a fixture)


def gone_wt(tmp_path):
    return tmp_path / ".claude" / "worktrees" / "superlite-b1"


def test_removes_worktree_matches_gone_worktree(tmp_path):
    wt = gone_wt(tmp_path)
    steps = [
        f"main runs this: git worktree remove --force {wt}",
        f"main runs this: `git -C {tmp_path} worktree remove {wt}`",
        f"main runs this: rm -rf {wt}",
        f"main runs this: rm -rf {wt} && rm -rf {wt}/.build",
        "main runs this: git worktree remove .claude/worktrees/superlite-b1",
    ]
    for s in steps:
        assert br.removes_worktree(s, str(wt), str(tmp_path)) is True, s


def test_removes_worktree_matches_home_relative_target(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    wt = gone_wt(tmp_path)
    s = "main runs this: git worktree remove ~/.claude/worktrees/superlite-b1"
    assert br.removes_worktree(s, str(wt), str(tmp_path / "elsewhere")) is True


def test_removes_worktree_keeps_other_steps(tmp_path):
    wt = gone_wt(tmp_path)
    other = tmp_path / "keep"; other.mkdir()
    steps = [
        f"main runs this: git worktree remove {wt} && git push origin x",
        f"main runs this: rm -rf {wt}-2",
        "main runs this: remove the stopgap machine file (by hand)",
        f"main runs this: rm -rf {wt} {other}",
        f"main runs this: rm -rf {wt}/*",
        "main runs this: git worktree remove '<unclosed",
        "Max runs this: set the GH secret",
        f"Max runs this: rm -rf {wt}",
    ]
    for s in steps:
        assert br.removes_worktree(s, str(wt), str(tmp_path)) is False, s


def test_removes_worktree_needs_gone_worktree(tmp_path):
    wt = gone_wt(tmp_path); wt.mkdir(parents=True)
    assert br.removes_worktree(f"main runs this: git worktree remove {wt}", str(wt), str(tmp_path)) is False


def merged(bk, undone, exists=False, **kw):
    wt = running(bk, merged=True, undone=undone, **kw)
    if not exists:
        for f in sorted(wt.rglob("*"), reverse=True):
            f.rmdir() if f.is_dir() else f.unlink()
        wt.rmdir()
    bk.stops["W1"] = {"t": 2000, "last": "Status: DONE"}
    return wt


def steps_for(bk):
    wt = bk.root / ".claude" / "worktrees" / "superlite-b1-t"
    return f"main runs this: git worktree remove {wt}", "main runs this: gh secret set X"


def shipped_line(out):
    return [x for x in out.splitlines() if x.startswith("B1 shipped")][0]


def left(out):
    return [x for x in out.splitlines() if x.startswith("B1 left undone:")]


def test_shipped_drops_done_worktree_step(bk, capsys):
    rm, other = steps_for(bk)
    merged(bk, [rm, other])
    out = run(capsys, "wait")[1]
    assert shipped_line(out).endswith("undone=1")
    assert left(out) == [f"B1 left undone: {other}"]
    assert "worktree remove" not in out
    assert get(bk, "B1")["undone"] == [other]


def test_shipped_drops_only_worktree_step(bk, capsys):
    rm, _ = steps_for(bk)
    merged(bk, [rm])
    out = run(capsys, "wait")[1]
    assert "undone=" not in shipped_line(out)
    assert left(out) == []
    assert get(bk, "B1")["undone"] == []


def test_shipped_keeps_step_while_worktree_exists(bk, capsys):
    rm, other = steps_for(bk)
    merged(bk, [rm, other], exists=True)
    out = run(capsys, "wait")[1]
    assert shipped_line(out).endswith("undone=2")
    assert left(out) == [f"B1 left undone: {rm}", f"B1 left undone: {other}"]
    assert get(bk, "B1")["undone"] == [rm, other]


def test_shipped_prints_jira_failed(bk, capsys):
    merged(bk, [], exists=True, open_issues=["PIX-2"], jira_failed=["jira PIX-2: transition failed: boom"])
    lines = run(capsys, "wait")[1].splitlines()
    i = lines.index("B1 OPEN PIX-2")
    assert lines[i + 1] == "B1 jira PIX-2: transition failed: boom"


def test_shipped_prints_jira_failed_without_open_issues(bk, capsys):
    merged(bk, [], exists=True, open_issues=[], jira_failed=["jira PIX-3: no step failed, but it is not Done"])
    assert "B1 jira PIX-3: no step failed, but it is not Done" in run(capsys, "wait")[1].splitlines()


def test_removes_worktree_keeps_steps_with_more_work(tmp_path):
    wt = gone_wt(tmp_path)
    steps = [
        f"main runs this: git worktree remove {wt} then push the tag",
        f"main runs this: rm -rf {wt} and restart the daemon",
        f"main runs this: git worktree remove {wt} | tee log",
        f"main runs this: rm -rf {wt} & git push origin x",
        f"main runs this: git worktree remove {wt}\ngit push origin x",
        f"main runs this: rm -rf {wt} $HOME/.cache/superlite",
    ]
    for s in steps:
        assert br.removes_worktree(s, str(wt), str(tmp_path)) is False, s


def test_shipped_drop_renumbers_filed_undone_marks(bk, capsys):
    rm, other = steps_for(bk)
    merged(bk, [rm, other], filed={"d1": "#1", "d2": "#2", "f1": "#3"})
    run(capsys, "wait")
    assert get(bk, "B1")["filed"] == {"d1": "#2", "f1": "#3"}


def test_removes_worktree_keeps_brace_targets(tmp_path):
    wt = gone_wt(tmp_path)
    (tmp_path / "x").mkdir(); (tmp_path / "x" / "a").mkdir()
    s = f"main runs this: rm -rf {wt} {tmp_path}/x/{{a,b}}"
    assert br.removes_worktree(s, str(wt), str(tmp_path)) is False
