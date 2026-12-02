import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPT = (Path(__file__).resolve().parents[2] / "skills"
          / "subagent-driven-development" / "scripts" / "feedback.py")


def load():
    sys.path.insert(0, str(SCRIPT.parent))
    spec = importlib.util.spec_from_file_location("feedback_t2_1388", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def entry(eid, date, kind, text, project, session, version, **extra):
    return {"v": 1, "id": eid, "date": date, "host": "near-box", "kind": kind, "text": text, "version": version,
            "harness": "claude-code", "project": project, "session": session, "plan": "", **extra}


FIXTURE = [
    entry("a1", "2026-11-01T10:00:00Z", "bug", "alpha list breaks on empty inbox", "proj-a", "s1", "1.5.9"),
    entry("a2", "2026-11-20T10:00:00Z", "slow", "beta triage is slow with many hosts", "proj-b", "s2", "1.6.0"),
    entry("a3", "2026-12-01T10:00:00Z", "idea", "gamma add a json output for triage", "proj-a", "s2", "1.6.10"),
    entry("a4", "2026-12-01T11:00:00Z", "bug", "delta unknown version entry text", "proj-c", "s3", "unknown"),
]


def setup(tmp_path, entries=FIXTURE):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    if entries:
        (home / "feedback.jsonl").write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
    return home


def run(tmp_path, *args):
    env = dict(os.environ, SUPERLITE_HOME=str(tmp_path / "home"))
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True,
                          cwd=tmp_path, env=env, encoding="utf-8")


def ids_listed(out):
    return [ln.split()[0] for ln in out.splitlines()[1:] if ln.strip()]


def issues_file(tmp_path, issues=()):
    f = tmp_path / "issues.json"
    f.write_text(json.dumps(list(issues)), encoding="utf-8")
    return str(f)


def test_list_project(tmp_path):
    setup(tmp_path)
    r = run(tmp_path, "list", "--project", "proj-a")
    assert r.returncode == 0, r.stderr
    lines = r.stdout.splitlines()
    assert lines[0] == "feedback list: 2 entries"
    assert lines[1] == "a1  bug  2026-11-01  alpha list breaks on empty inbox"
    assert lines[2] == "a3  idea  2026-12-01  gamma add a json output for triage"


def test_list_same_date_sorted_by_id(tmp_path):
    same = "2026-12-01T10:00:00Z"
    setup(tmp_path, [entry("b2", same, "bug", "second", "p", "s", "1.0.0"),
                     entry("b1", same, "bug", "first", "p", "s", "1.0.0")])
    assert ids_listed(run(tmp_path, "list").stdout) == ["b1", "b2"]


def test_list_session(tmp_path):
    setup(tmp_path)
    assert ids_listed(run(tmp_path, "list", "--session", "s2").stdout) == ["a2", "a3"]


def test_list_since(tmp_path):
    setup(tmp_path)
    assert ids_listed(run(tmp_path, "list", "--since", "2026-11-15").stdout) == ["a2", "a3", "a4"]


def test_list_combined(tmp_path):
    setup(tmp_path)
    assert ids_listed(run(tmp_path, "list", "--project", "proj-a", "--session", "s2").stdout) == ["a3"]


def test_list_triaged_marked(tmp_path):
    home = setup(tmp_path)
    (home / "feedback-triaged.json").write_text(json.dumps({"ids": ["a1"]}), encoding="utf-8")
    lines = run(tmp_path, "list").stdout.splitlines()
    assert lines[1].endswith("  (triaged)")
    assert not lines[2].endswith("(triaged)")


def test_list_cuts_long_text(tmp_path):
    text = "x" * 150
    setup(tmp_path, [entry("b1", "2026-12-01T10:00:00Z", "bug", text, "proj-a", "s1", "1.6.0")])
    line = run(tmp_path, "list").stdout.splitlines()[1]
    assert line.endswith("  " + "x" * 99 + "…")


def test_list_bad_since(tmp_path):
    setup(tmp_path)
    r = run(tmp_path, "list", "--since", "yesterday")
    assert r.returncode == 2
    assert "--since takes a date YYYY-MM-DD" in r.stderr


def test_list_empty(tmp_path):
    setup(tmp_path, [])
    r = run(tmp_path, "list")
    assert r.returncode == 0
    assert r.stdout.splitlines()[0] == "feedback list: 0 entries"


def test_version_key():
    fb = load()
    assert fb.version_key("1.6.10") == (1, 6, 10)
    assert fb.version_key("v1.7.22-dev") == (1, 7, 22)
    assert fb.version_key("unknown") == ()


def triage_out(tmp_path, *args, issues=()):
    return run(tmp_path, "triage", "--issues", issues_file(tmp_path, issues), *args)


def test_triage_since(tmp_path):
    setup(tmp_path)
    r = triage_out(tmp_path, "--since", "1.6.0")
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[0] == "feedback triage: 3 untriaged entries since 1.6.0, 3 groups"
    assert "beta" in r.stdout and "gamma" in r.stdout and "delta" in r.stdout
    assert "alpha" not in r.stdout


def test_triage_since_numeric(tmp_path):
    setup(tmp_path)
    out = triage_out(tmp_path, "--since", "1.6.9").stdout
    assert "gamma" in out and "delta" in out
    assert "beta" not in out


def test_triage_since_short(tmp_path):
    setup(tmp_path)
    a = triage_out(tmp_path, "--since", "1.6").stdout.splitlines()
    b = triage_out(tmp_path, "--since", "1.6.0").stdout.splitlines()
    assert a[1:] == b[1:]
    assert "beta" in "\n".join(a) and "alpha" not in "\n".join(a)


def test_triage_since_bad(tmp_path):
    setup(tmp_path)
    r = triage_out(tmp_path, "--since", "abc")
    assert r.returncode == 2
    assert "--since takes a version such as 1.6.8" in r.stderr


def test_triage_json(tmp_path):
    setup(tmp_path)
    r = triage_out(tmp_path, "--json", issues=[{"number": 41, "title": "gamma json output triage", "body": "", "comments": []}])
    assert r.returncode == 0, r.stderr
    d = json.loads(r.stdout)
    assert d["entries"] == 4 and d["since"] is None and d["issues_read"] is True
    assert len(d["groups"]) == 4
    keys = {"rank", "count", "kinds", "versions", "text", "also", "commands", "first", "last", "harness", "projects", "hosts", "issue", "ids"}
    assert all(set(g) == keys for g in d["groups"])
    g3 = next(g for g in d["groups"] if g["ids"] == ["a3"])
    assert g3["kinds"] == ["idea"] and g3["versions"] == ["1.6.10"]
    assert g3["issue"] == {"number": 41, "title": "gamma json output triage"}
    g1 = next(g for g in d["groups"] if g["ids"] == ["a1"])
    assert g1["issue"] is None


def test_triage_json_versions_filed_held(tmp_path):
    es = [entry("c1", "2026-12-01T10:00:00Z", "bug", "omega widget crashes on start", "proj-a", "s1", "1.6.10"),
          entry("c2", "2026-12-01T11:00:00Z", "bug", "omega widget crashes on start", "proj-a", "s1", "1.6.9"),
          entry("c3", "2026-12-01T12:00:00Z", "bug", "sigma unrelated problem somewhere", "proj-a", "s1", "1.6.9"),
          entry("c4", "2026-12-01T13:00:00Z", "auto", "tool stop: x", "proj-a", "s1", "1.6.9", tool="tool", reason="stop", target="x")]
    setup(tmp_path, es)
    r = triage_out(tmp_path, "--json", issues=[{"number": 7, "title": "zzz", "body": "see c3", "comments": []}])
    assert r.returncode == 0, r.stderr
    d = json.loads(r.stdout)
    omega = next(g for g in d["groups"] if "omega" in g["text"])
    assert omega["versions"] == ["1.6.9", "1.6.10"]
    assert d["filed"] == [{"issue": 7, "ids": ["c3"]}]
    assert d["held"] == ["c4"]


def test_triage_json_empty(tmp_path):
    setup(tmp_path, [])
    r = triage_out(tmp_path, "--json")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == '{"entries": 0, "since": null, "issues_read": false, "groups": [], "filed": [], "held": []}'


def test_triage_next_names_file(tmp_path):
    setup(tmp_path)
    last = triage_out(tmp_path).stdout.strip().splitlines()[-1]
    assert "sl feedback file" in last


def test_check_file_help(tmp_path):
    for sub in ("check", "file"):
        r = run(tmp_path, sub, "--help")
        assert r.returncode == 0
        assert "--allow" in r.stdout


def test_list_reads_feedback_hosts_without_host_flag(tmp_path):
    if os.name == "nt":
        return
    home = setup(tmp_path)
    (home / "feedback-hosts").write_text("# macs\nfar-box\n", encoding="utf-8")
    remote = entry("r9", "2026-12-01T12:00:00Z", "bug", "remote zulu entry from far box", "proj-a", "s9", "1.6.10")
    data = tmp_path / "remote.jsonl"
    data.write_text(json.dumps(remote) + "\n", encoding="utf-8")
    fake = tmp_path / "fake-ssh"
    fake.write_text(f"#!/bin/sh\ncat '{data}'\n", encoding="utf-8")
    fake.chmod(0o755)
    env = dict(os.environ, SUPERLITE_HOME=str(home), SUPERLITE_SSH=str(fake))
    r = subprocess.run([sys.executable, str(SCRIPT), "list"], capture_output=True, text=True,
                       cwd=tmp_path, env=env, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    assert "r9" in ids_listed(r.stdout)
    row = next(ln for ln in (SCRIPT.parents[3] / "docs" / "tools.md").read_text(encoding="utf-8").splitlines()
               if ln.startswith("| `feedback` |"))
    assert "this machine plus the hosts of `feedback-hosts`, or each `--host H`" in row
