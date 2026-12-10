"""commit_task --fix: a fixer's checkpoint carries its finding ids and a fix subject (#1605)."""
import json
import shlex
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from test_commit_scope_batch import commit, entries  # noqa: E402
from test_commit_task_claims_1212_1214 import repo_with  # noqa: E402
from helpers import SCRIPTS  # noqa: E402
from helpers.run_scripts import ENV, git, write  # noqa: E402
from helpers.fleet import BRIEF, built, checkpoint_mode, done, fixed, fixer, entries as remote_entries  # noqa: E402,F401
from helpers.fleet import env, frc  # noqa: E402,F401

sys.path.insert(0, str(SCRIPTS))
import autocommit  # noqa: E402
import commit_task  # noqa: E402
import findings  # noqa: E402

PROBLEM = "a breaks on empty input"


def ledger(repo, *rows):
    write(repo, ".superlite/findings.jsonl", "".join(json.dumps(r) + "\n" for r in rows))


def row(fid="F-T1-1", problem=PROBLEM, state="routed"):
    return {"id": fid, "problem": problem, "state": state}


def fix_repo(tmp_path, rows=True):
    repo = repo_with(tmp_path)
    if rows:
        ledger(repo, row())
    write(repo, "src/a.py", "A = 1\n")
    return repo


def test_fix_mark_examples(tmp_path):
    sd = tmp_path / "sd"
    sd.mkdir()
    assert commit_task.fix_mark(sd, ["F-T1-1", "F-T1-2"]) == autocommit.FixMark(("F-T1-1", "F-T1-2"), "")
    (sd / "findings.jsonl").write_text(json.dumps(row(problem="old")) + "\n" + json.dumps(row()) + "\n")
    assert commit_task.fix_mark(sd, ["F-T1-1"]) == autocommit.FixMark(("F-T1-1",), PROBLEM)


def test_fix_checkpoint_carries_mark_and_subject(tmp_path):
    repo = fix_repo(tmp_path)
    r = commit(repo, "T1", "--fix", "F-T1-1")
    assert r.returncode == 0, r.stdout + r.stderr
    e = entries(repo)[-1]
    assert e["fix"] == {"ids": ["F-T1-1"], "summary": PROBLEM}
    assert e["title"] == f"T1: fix: {PROBLEM}"


def test_fix_without_ledger_row_uses_ids(tmp_path):
    repo = fix_repo(tmp_path, rows=False)
    assert commit(repo, "T1", "--fix", "F-T1-1").returncode == 0
    assert entries(repo)[-1]["title"] == "T1: fix: F-T1-1"


@pytest.mark.parametrize("args", [("--fix", "F-T1-1,F-T1-2"), ("--fix", "F-T1-1", "--fix", "F-T1-2")])
def test_fix_forms_agree(tmp_path, args):
    repo = fix_repo(tmp_path)
    assert commit(repo, "T1", *args).returncode == 0
    assert entries(repo)[-1]["fix"]["ids"] == ["F-T1-1", "F-T1-2"]


def test_fix_accepts_coordinator_id(tmp_path):
    repo = fix_repo(tmp_path)
    assert commit(repo, "T1", "--fix", "F-C-1").returncode == 0
    assert entries(repo)[-1]["fix"]["ids"] == ["F-C-1"]


def test_fix_refuses_two_tasks(tmp_path):
    repo = fix_repo(tmp_path)
    write(repo, "src/b.py", "B = 1\n")
    r = commit(repo, "T1", "T2", "--fix", "F-T1-1")
    assert r.returncode == 2, r.stdout + r.stderr
    assert not (repo / ".superlite" / "checkpoints.json").exists()


def test_fix_refuses_bad_id(tmp_path):
    repo = fix_repo(tmp_path)
    r = commit(repo, "T1", "--fix", "T1")
    assert r.returncode == 2 and "F-T3-1" in r.stderr


@pytest.mark.parametrize("bad", ["F-typo-1", "F-t1-1", "F-T1-x", "F-1-1", "F-TTTT1-1"])
def test_fix_refuses_malformed_task_part(tmp_path, bad):
    repo = fix_repo(tmp_path)
    r = commit(repo, "T1", "--fix", bad)
    assert r.returncode == 2 and "F-T3-1" in r.stderr, r.stdout + r.stderr
    assert not (repo / ".superlite" / "checkpoints.json").exists()


@pytest.mark.parametrize("fid", ["F-T1-1", "F-C-12", "F-AB3-2", "F-ABC10-1", "F-T4b-3"])
def test_fix_accepts_task_id_forms(fid):
    assert commit_task.fix_ids([fid]) == [fid]


def test_fix_and_claim_refused(tmp_path):
    repo = fix_repo(tmp_path)
    r = commit(repo, "T1", "--fix", "F-T1-1", "--claim", "x.py", "--ruling", "r")
    assert r.returncode == 2, r.stdout + r.stderr


def test_fix_autocommit_on_subject(tmp_path):
    repo = fix_repo(tmp_path)
    r = commit(repo, "T1", "--fix", "F-T1-1", env=ENV)  # ENV: SUPERLITE_AUTOCOMMIT=1
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "log", "-1", "--format=%s") == f"T1: fix: {PROBLEM}"


def test_routed_brief_commit_line_runs(tmp_path):
    repo = repo_with(tmp_path)
    sd = repo / ".superlite"
    write(repo, "src/a.py", "TOTAL = sum([1, 2, 3, 4])\n")
    rp = sd / "fleet" / "reports" / "FR1.json"
    rp.parent.mkdir(parents=True, exist_ok=True)
    item = {"file": "src/a.py", "line": 1, "problem": PROBLEM, "fix": "guard it", "tier": 1, "quote": "TOTAL = sum([1, 2, 3, 4])"}
    rp.write_text(json.dumps({"id": "W4", "label": "FR1", "status": "CHANGES_REQUESTED", "findings": [item], "valid": True}))
    lines = findings.route(sd, repo / "plan.md", [str(rp)], "/sl/sl")
    assert lines, lines
    brief = next((sd / "briefs").glob("fix-F-T1-1.md")).read_text()
    cmd = next(ln for ln in brief.splitlines() if ln.startswith("Commit: `"))[len("Commit: `"):-1]
    argv = shlex.split(cmd.replace("/sl/sl", str(SCRIPTS / "sl"), 1))
    import subprocess
    r = subprocess.run(argv, cwd=repo, capture_output=True, text=True, env={**ENV, "SUPERLITE_AUTOCOMMIT": "0"})
    assert r.returncode == 0, r.stdout + r.stderr
    e = entries(repo)[-1]
    assert e["fix"]["ids"] == ["F-T1-1"] and e["fix"]["summary"] == PROBLEM


def test_remote_recheckpoint_passes_fix(env):
    built(env)
    start, snap = fixed(env, {"src/a.py": "A = 2\n"})
    fixer(env, start, snap, BRIEF + "Commit: `sl commit_task T1 --fix F-T1-1 --plan .superlite`\n")
    out = frc.collect(env.sd, "W2", done())
    assert out["concerns"] == []
    assert remote_entries(env)[-1]["fix"]["ids"] == ["F-T1-1"]


def test_remote_recheckpoint_without_fix_has_no_mark(env):
    built(env)
    start, snap = fixed(env, {"src/a.py": "A = 2\n"})
    fixer(env, start, snap)
    frc.collect(env.sd, "W2", done())
    assert "fix" not in remote_entries(env)[-1]


def test_remote_recheckpoint_reads_fix_only_from_commit_line(env):
    built(env)
    start, snap = fixed(env, {"src/a.py": "A = 2\n"})
    brief = BRIEF.replace("fix it", "do not run `sl commit_task T1 --fix F-T1-8 --plan x` here")
    fixer(env, start, snap, brief + "Commit: `sl commit_task T1 --fix F-T1-9 --plan .superlite`\n")
    out = frc.collect(env.sd, "W2", done())
    assert out["concerns"] == []
    assert remote_entries(env)[-1]["fix"]["ids"] == ["F-T1-9"]
