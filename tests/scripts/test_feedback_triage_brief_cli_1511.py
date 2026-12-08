import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
SCRIPT = SCRIPTS / "feedback.py"
FLEET = SCRIPTS / "fleet.py"
GIT_VARS = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")


def entry(eid, text, kind="bug", **extra):
    return {"v": 1, "id": eid, "date": "2026-12-01T10:00:00Z", "host": "near-box", "kind": kind, "text": text,
            "version": "1.6.10", "harness": "claude-code", "project": "proj-a", "session": "s1", "plan": "", **extra}


FIXTURE = [entry("a1", "alpha list breaks on empty inbox"),
           entry("a2", "beta triage is slow with many hosts"),
           entry("a3", "gamma add a json output for triage"),
           entry("a4", "delta reads /Users/someone/x badly", command="ls /Users/someone/y")]


def setup(tmp_path, entries=FIXTURE):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    (home / "feedback.jsonl").write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
    return home


def env_for(tmp_path, **extra):
    env = {k: v for k, v in os.environ.items() if k not in GIT_VARS and k != "SUPERLITE_STATE_DIR"}
    return env | {"SUPERLITE_HOME": str(tmp_path / "home")} | extra


def run(tmp_path, *args, **extra):
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True,
                          cwd=tmp_path, env=env_for(tmp_path, **extra), encoding="utf-8")


def issues_file(tmp_path, issues=()):
    f = tmp_path / "issues.json"
    f.write_text(json.dumps(list(issues)), encoding="utf-8")
    return str(f)


def plan(tmp_path):
    return str(tmp_path / ".superlite")


def folders(tmp_path):
    root = tmp_path / ".superlite" / "feedback-triage"
    return sorted(root.iterdir()) if root.is_dir() else []


def brief(tmp_path, n="2", issues=()):
    return run(tmp_path, "triage", "--brief", n, "--issues", issues_file(tmp_path, issues), "--plan", plan(tmp_path))


# Review Focus

def test_brief_needs_issues(tmp_path):
    setup(tmp_path)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text("#!/bin/sh\necho 'gh: broken' >&2\nexit 1\n")
    gh.chmod(0o755)
    r = run(tmp_path, "triage", "--brief", "2", "--repo", "acme/x", "--plan", plan(tmp_path),
            PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    assert r.returncode == 2
    assert "feedback triage: --brief needs the open issues; pass --issues FILE or --repo OWNER/NAME" in r.stderr
    assert folders(tmp_path) == []


def test_brief_zero_refused(tmp_path):
    setup(tmp_path)
    r = brief(tmp_path, n="0")
    assert r.returncode == 2
    assert "feedback triage: --brief takes a number from 1 on" in r.stderr
    assert folders(tmp_path) == []


def test_brief_and_json_exclusive(tmp_path):
    setup(tmp_path)
    r = run(tmp_path, "triage", "--brief", "2", "--json", "--issues", issues_file(tmp_path), "--plan", plan(tmp_path))
    assert r.returncode == 2
    assert "not allowed with" in r.stderr
    r = run(tmp_path, "triage", "--merge", str(tmp_path), "--json")
    assert r.returncode == 2
    assert "not allowed with" in r.stderr  # a folder without assign.json exits 2 as well


def test_merge_empty_dir_refused(tmp_path):
    setup(tmp_path)
    r = run(tmp_path, "triage", "--merge", "", "--issues", issues_file(tmp_path))
    assert r.returncode == 2, r.stdout
    assert r.stderr.splitlines() == ["feedback triage: --merge takes a --brief folder"]
    assert r.stdout == ""


def test_brief_without_plan_names_absolute_paths(tmp_path):
    setup(tmp_path)
    r = run(tmp_path, "triage", "--brief", "1", "--issues", issues_file(tmp_path),
            CLAUDE_CODE_SESSION_ID="", SUPERLITE_SESSION_ID="", PWD=str(tmp_path))
    assert r.returncode == 0, r.stderr
    (folder,) = folders(tmp_path)  # the run folder is ./.superlite here
    (b,) = json.loads((folder / "assign.json").read_text())["briefs"]
    assert os.path.isabs(b["brief"]) and os.path.isabs(b["output"]), b  # a worker or --merge may run in another folder


def test_brief_nothing_to_brief(tmp_path):
    setup(tmp_path, FIXTURE[:1])
    r = brief(tmp_path, issues=[{"number": 5, "title": "t", "body": "see a1", "comments": []}])
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines() == ["feedback triage: no group or held-back entry to brief",
                                     "filed already: `sl feedback mark a1`"]
    assert folders(tmp_path) == []


def test_brief_passes_fleet_check(tmp_path):
    setup(tmp_path)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, env=env_for(tmp_path))
    r = brief(tmp_path)
    assert r.returncode == 0, r.stderr
    (folder,) = folders(tmp_path)
    briefs = sorted(folder.glob("brief-*.md"))
    assert len(briefs) == 2
    for b in briefs:
        c = subprocess.run([sys.executable, str(FLEET), "brief", "check", str(b), "--role", "research", "--plan", plan(tmp_path)],
                           capture_output=True, text=True, cwd=tmp_path, env=env_for(tmp_path), encoding="utf-8")
        assert c.returncode == 0, c.stderr


# the rest

def test_brief_end_to_end(tmp_path):
    setup(tmp_path)
    r = brief(tmp_path, issues=[{"number": 8, "title": "beta slow", "body": "", "comments": []}])
    assert r.returncode == 0, r.stderr
    (folder,) = folders(tmp_path)
    lines = r.stdout.splitlines()
    assert lines[0] == f"feedback triage: 4 groups, 0 held back, 0 filed -> 2 briefs in {folder}"
    assert lines[-1].endswith(f"then `sl feedback triage --merge {folder}`")
    entries = json.loads((folder / "entries.json").read_text())
    a4 = next(e for e in entries if e["id"] == "a4")
    assert "/Users/someone" not in a4["text"] and "/Users/someone" not in a4["command"]
    assert json.loads((folder / "issues.json").read_text()) == {
        "open": [{"number": 8, "title": "beta slow", "body": "", "comments": []}], "closed": []}
    assign = json.loads((folder / "assign.json").read_text())
    verdicts = [{"verdict": "drop", "why": "noise"}, {"verdict": "covered", "issue": 8},
                {"verdict": "new", "title": "T", "body": "B"}]
    for b in assign["briefs"]:
        items = [{"ids": [x]} | verdicts[i % 3] for i, x in enumerate(b["ids"])]
        Path(b["output"]).write_text(json.dumps({"brief": b["k"], "items": items}), encoding="utf-8")
    m = run(tmp_path, "triage", "--merge", str(folder))
    assert m.returncode == 0, m.stderr
    assert m.stdout.startswith("feedback triage merge: 2 proposals, 4 ids:")
    assert json.loads((folder / "merged.json").read_text())["mark"] == ["a1", "a2", "a3", "a4"]


def test_brief_records_repo_and_hosts(tmp_path):
    setup(tmp_path)
    ssh = tmp_path / "ssh"
    ssh.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    ssh.chmod(0o755)
    r = run(tmp_path, "triage", "--brief", "1", "--issues", issues_file(tmp_path), "--repo", "acme/x",
            "--host", "h1", "--plan", plan(tmp_path), SUPERLITE_SSH=str(ssh))
    assert r.returncode == 0, r.stderr
    (folder,) = folders(tmp_path)
    assign = json.loads((folder / "assign.json").read_text())
    assert assign["repo"] == "acme/x"
    assert assign["hosts"] == ["h1"]


def test_merge_errors_exit_2(tmp_path):
    setup(tmp_path)
    brief(tmp_path)
    (folder,) = folders(tmp_path)
    r = run(tmp_path, "triage", "--merge", str(folder))
    assert r.returncode == 2
    assert r.stderr.splitlines()[0] == f"feedback triage merge: brief 1: no proposal at {folder / 'proposal-1.json'}"
    assert not (folder / "merged.json").exists()


def test_brief_nothing_to_brief_mark_keeps_hosts(tmp_path):
    # F-T2-2: an id filed already that only an explicit --host holds needs that --host on its mark command
    setup(tmp_path, [])
    ssh = tmp_path / "ssh"
    ssh.write_text("#!/bin/sh\ncat <<'X'\n" + json.dumps(FIXTURE[0]) + "\nX\n", encoding="utf-8")
    ssh.chmod(0o755)
    r = run(tmp_path, "triage", "--brief", "1", "--issues", issues_file(tmp_path, [{"number": 5, "title": "t", "body": "see a1", "comments": []}]),
            "--host", "far box", "--plan", plan(tmp_path), SUPERLITE_SSH=str(ssh))
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines() == ["feedback triage: no group or held-back entry to brief",
                                     "filed already: `sl feedback mark a1 --host 'far box'`"]
