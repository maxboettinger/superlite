"""sl feedback: list, show, mark and the sessions that own entries."""
import importlib.util
import json
import os
import pytest
import stat
import subprocess
import sys
from pathlib import Path

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from superlite.feedback import cli as feedback
from superlite.fleet import cli as fleet, lead as fleet_lead
from helpers import ENTRY  # noqa: E402 | runs one packaged tool: [python, ENTRY, <tool>]


# --- feedback_list_session_alias_1601 -------------------------------------------------------------------------------

SCRIPT = "feedback"  # a packaged tool: [python, ENTRY, SCRIPT]
SOURCE = Path(__file__).resolve().parents[2] / "src" / "superlite" / "feedback" / "cli.py"  # its module, loaded by path as a private copy


def load():
    spec = importlib.util.spec_from_file_location("feedback_t2_1601", SOURCE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def entry(eid, session, **extra):
    return {"v": 1, "id": eid, "date": "2026-12-01T10:00:00Z", "host": "near-box", "kind": "bug", "text": "t " + eid,
            "version": "1.6.0", "harness": "claude-code", "project": "p", "session": session, "plan": "", **extra}


def home_of(tmp_path):
    home = tmp_path / "home"
    (home / "sessions").mkdir(parents=True, exist_ok=True)
    return home


def fsid(tmp_path, monkeypatch, sid):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    home_of(tmp_path)
    return load().session_ids(sid)


def bind(home, a, b, make=True):
    if make:
        (home / "sessions" / f"{b}.d" / ".superlite").mkdir(parents=True, exist_ok=True)
    (home / "sessions" / a).write_text(f"{home / 'sessions' / (b + '.d') / '.superlite'}\n123\n/x\n", encoding="utf-8")


def owner_file(home, b, a):
    d = home / "sessions" / f"{b}.d" / ".superlite"
    d.mkdir(parents=True, exist_ok=True)
    (d / "session").write_text(a + "\n", encoding="utf-8")


def run(tmp_path, *args):
    env = dict(os.environ, SUPERLITE_HOME=str(tmp_path / "home"))
    return subprocess.run([sys.executable, str(ENTRY), SCRIPT, *args], capture_output=True, text=True,
                          cwd=tmp_path, env=env, encoding="utf-8")


def test_session_ids_forward_binding(tmp_path, monkeypatch):
    home = home_of(tmp_path)
    bind(home, "A", "B")
    assert fsid(tmp_path, monkeypatch, "A") == {"A", "B"}


def test_session_ids_backward_owner_file(tmp_path, monkeypatch):
    owner_file(home_of(tmp_path), "B", "A")
    assert fsid(tmp_path, monkeypatch, "B") == {"B", "A"}


def test_session_ids_plain(tmp_path, monkeypatch):
    assert fsid(tmp_path, monkeypatch, "A") == {"A"}


def test_session_ids_binding_to_project_folder(tmp_path, monkeypatch):
    home = home_of(tmp_path)
    (home / "sessions" / "A").write_text("/repo/.superlite\n123\n/x\n", encoding="utf-8")
    assert fsid(tmp_path, monkeypatch, "A") == {"A"}


def test_session_ids_bad_ids_read_nothing(tmp_path, monkeypatch):
    home = home_of(tmp_path)
    (home / "sessions" / "A").write_text(f"{home / 'sessions' / '..' / 'evil.d' / '.superlite'}\n", encoding="utf-8")
    assert fsid(tmp_path, monkeypatch, "A") == {"A"}
    for bad in ("../etc", "", "a/b", "x" * 129):
        assert fsid(tmp_path, monkeypatch, bad) == {bad}


def fixture(tmp_path):
    home = home_of(tmp_path)
    bind(home, "A", "B")
    owner_file(home, "B", "A")
    return home


def test_list_session_finds_alias_entries(tmp_path):
    home = fixture(tmp_path)
    es = [entry("b1", "B"), entry("b2", "B"), entry("b3", "B"), entry("z1", "Z")]
    (home / "feedback.jsonl").write_text("".join(json.dumps(e) + "\n" for e in es), encoding="utf-8")
    for s in ("A", "B"):
        r = run(tmp_path, "list", "--session", s)
        assert r.returncode == 0, r.stderr
        assert r.stdout.splitlines()[0] == "feedback list: 3 entries"
        assert {ln.split()[0] for ln in r.stdout.splitlines()[1:] if ln.strip()} == {"b1", "b2", "b3"}


def test_list_session_alias_matches_owner_and_root(tmp_path):
    home = fixture(tmp_path)
    es = [entry("o1", "W", owner_session="B"), entry("r1", "W", root_session="B"), entry("z1", "Z")]
    (home / "feedback.jsonl").write_text("".join(json.dumps(e) + "\n" for e in es), encoding="utf-8")
    r = run(tmp_path, "list", "--session", "A")
    assert r.stdout.splitlines()[0] == "feedback list: 2 entries"


def test_session_ids_forward_needs_live_folder(tmp_path, monkeypatch):
    home = home_of(tmp_path)
    bind(home, "A", "B", make=False)
    assert fsid(tmp_path, monkeypatch, "A") == {"A"}
    (home / "sessions" / "B.d" / ".superlite").mkdir(parents=True)
    assert fsid(tmp_path, monkeypatch, "A") == {"A", "B"}
    owner_file(home, "B", "A")
    assert fsid(tmp_path, monkeypatch, "A") == {"A", "B"}
    owner_file(home, "B", "C")
    assert fsid(tmp_path, monkeypatch, "A") == {"A"}


def test_session_ids_directions_independent(tmp_path, monkeypatch):
    home = home_of(tmp_path)
    (home / "sessions" / "A").write_bytes(b"\xff\xfe")
    owner_file(home, "A", "C")
    assert fsid(tmp_path, monkeypatch, "A") == {"A", "C"}


def test_list_session_skips_non_string_fields(tmp_path):
    home = fixture(tmp_path)
    es = [entry("n1", ["A"], owner_session={"x": 1}), entry("v1", "A")]
    (home / "feedback.jsonl").write_text("".join(json.dumps(e) + "\n" for e in es), encoding="utf-8")
    r = run(tmp_path, "list", "--session", "A")
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[0] == "feedback list: 1 entries"
    assert "v1" in r.stdout


def test_session_ids_forward_rejects_unreadable_owner_file(tmp_path, monkeypatch):
    home = home_of(tmp_path)
    bind(home, "A", "B")
    (home / "sessions" / "B.d" / ".superlite" / "session").mkdir()  # exists, but read_text raises an OSError
    owner_file(home, "A", "C")  # a valid backward alias still works
    assert fsid(tmp_path, monkeypatch, "A") == {"A", "C"}


def test_session_ids_forward_with_relative_home(tmp_path, monkeypatch):
    home = home_of(tmp_path)
    bind(home, "A", "B")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SUPERLITE_HOME", "home")
    assert load().session_ids("A") == {"A", "B"}


# --- feedback_list_triage_1388 --------------------------------------------------------------------------------------

def load_list_triage():
    spec = importlib.util.spec_from_file_location("feedback_t2_1388", SOURCE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def entry_list_triage(eid, date, kind, text, project, session, version, **extra):
    return {"v": 1, "id": eid, "date": date, "host": "near-box", "kind": kind, "text": text, "version": version,
            "harness": "claude-code", "project": project, "session": session, "plan": "", **extra}


FIXTURE = [
    entry_list_triage("a1", "2026-11-01T10:00:00Z", "bug", "alpha list breaks on empty inbox", "proj-a", "s1", "1.5.9"),
    entry_list_triage("a2", "2026-11-20T10:00:00Z", "slow", "beta triage is slow with many hosts", "proj-b", "s2", "1.6.0"),
    entry_list_triage("a3", "2026-12-01T10:00:00Z", "idea", "gamma add a json output for triage", "proj-a", "s2", "1.6.10"),
    entry_list_triage("a4", "2026-12-01T11:00:00Z", "bug", "delta unknown version entry text", "proj-c", "s3", "unknown"),
]


def setup(tmp_path, entries=FIXTURE):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    if entries:
        (home / "feedback.jsonl").write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
    return home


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
    setup(tmp_path, [entry_list_triage("b2", same, "bug", "second", "p", "s", "1.0.0"),
                     entry_list_triage("b1", same, "bug", "first", "p", "s", "1.0.0")])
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
    setup(tmp_path, [entry_list_triage("b1", "2026-12-01T10:00:00Z", "bug", text, "proj-a", "s1", "1.6.0")])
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
    fb = load_list_triage()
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
    es = [entry_list_triage("c1", "2026-12-01T10:00:00Z", "bug", "omega widget crashes on start", "proj-a", "s1", "1.6.10"),
          entry_list_triage("c2", "2026-12-01T11:00:00Z", "bug", "omega widget crashes on start", "proj-a", "s1", "1.6.9"),
          entry_list_triage("c3", "2026-12-01T12:00:00Z", "bug", "sigma unrelated problem somewhere", "proj-a", "s1", "1.6.9"),
          entry_list_triage("c4", "2026-12-01T13:00:00Z", "auto", "tool stop: x", "proj-a", "s1", "1.6.9", tool="tool", reason="stop", target="x")]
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
    remote = entry_list_triage("r9", "2026-12-01T12:00:00Z", "bug", "remote zulu entry from far box", "proj-a", "s9", "1.6.10")
    data = tmp_path / "remote.jsonl"
    data.write_text(json.dumps(remote) + "\n", encoding="utf-8")
    fake = tmp_path / "fake-ssh"
    fake.write_text(f"#!/bin/sh\ncat '{data}'\n", encoding="utf-8")
    fake.chmod(0o755)
    env = dict(os.environ, SUPERLITE_HOME=str(home), SUPERLITE_SSH=str(fake))
    r = subprocess.run([sys.executable, str(ENTRY), SCRIPT, "list"], capture_output=True, text=True,
                       cwd=tmp_path, env=env, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    assert "r9" in ids_listed(r.stdout)
    row = next(ln for ln in (SOURCE.parents[3] / "docs" / "tools.md").read_text(encoding="utf-8").splitlines()
               if ln.startswith("| `feedback` |"))
    assert "this machine plus the hosts of `feedback-hosts`, or each `--host H`" in row


# --- feedback_mark --------------------------------------------------------------------------------------------------

POSIX_ONLY = pytest.mark.skipif(os.name == "nt", reason="fake ssh is an sh script")
REMOTE_ID = "abcdefabcdef"


def run_mark(*args, cwd=None, env=None):
    e = dict(os.environ)
    e.update(env or {})
    return subprocess.run([sys.executable, str(ENTRY), SCRIPT, *args],
                          capture_output=True, text=True, cwd=cwd, env=e)


def entries():
    f = Path(os.environ["SUPERLITE_HOME"]) / "feedback.jsonl"
    return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()]


def triaged_file():
    return Path(os.environ["SUPERLITE_HOME"]) / "feedback-triaged.json"


def add_two(tmp_path):
    assert run_mark("add", "first finding here", cwd=tmp_path).returncode == 0
    assert run_mark("add", "second finding there", cwd=tmp_path).returncode == 0
    a, b = (e["id"] for e in entries())
    return a, b


def fake_ssh(tmp_path, body):
    fake = tmp_path / "fake-ssh"
    fake.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    return fake


def remote_ssh(tmp_path):
    remote = {"v": 1, "id": REMOTE_ID, "date": "2026-10-20T10:00:00Z", "host": "mini",
              "kind": "slow", "text": "remote slowness in run_tests", "version": "1.2.5",
              "harness": "pi", "project": "p", "session": "", "plan": ""}
    return fake_ssh(tmp_path, f"case \"$*\" in *mini*) echo '{json.dumps(remote)}';; *) exit 255;; esac\n")


def stored():
    return json.loads(triaged_file().read_text(encoding="utf-8"))["ids"]


def test_mark_splits_a_space_joined_argument(tmp_path):
    a, b = add_two(tmp_path)
    r = run_mark("mark", f"{a} {b}", cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    assert json.loads(triaged_file().read_text(encoding="utf-8")) == {"ids": sorted([a, b])}
    assert "feedback marked: 2" in r.stdout


def test_mark_rejects_an_unknown_id(tmp_path):
    a, _ = add_two(tmp_path)
    r = run_mark("mark", a, "deadbeef0000", cwd=tmp_path)
    assert r.returncode == 2
    assert "unknown feedback id deadbeef0000" in r.stderr
    assert not triaged_file().exists()


def test_mark_typo_in_joined_argument_writes_nothing(tmp_path):
    a, b = add_two(tmp_path)
    assert run_mark("mark", a, cwd=tmp_path).returncode == 0
    r = run_mark("mark", f"{b} {b}x", cwd=tmp_path)
    assert r.returncode == 2
    assert f"{b}x" in r.stderr
    assert json.loads(triaged_file().read_text(encoding="utf-8")) == {"ids": [a]}


def test_mark_blank_argument_is_usage_error(tmp_path):
    add_two(tmp_path)
    r = run_mark("mark", "  ", cwd=tmp_path)
    assert r.returncode == 2
    assert "no feedback ids given" in r.stderr


def test_mark_again_is_idempotent(tmp_path):
    a, _ = add_two(tmp_path)
    assert run_mark("mark", a, cwd=tmp_path).returncode == 0
    assert run_mark("mark", a, cwd=tmp_path).returncode == 0
    assert json.loads(triaged_file().read_text(encoding="utf-8")) == {"ids": [a]}


def test_mark_duplicates_collapse(tmp_path):
    a, _ = add_two(tmp_path)
    r = run_mark("mark", f"{a} {a}", a, cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    assert "feedback marked: 1" in r.stdout


@POSIX_ONLY
def test_mark_accepts_an_id_from_a_host(tmp_path):
    r = run_mark("mark", REMOTE_ID, "--host", "mini", cwd=tmp_path, env={"SUPERLITE_SSH": str(remote_ssh(tmp_path))})
    assert r.returncode == 0, r.stderr
    assert stored() == [REMOTE_ID]


@POSIX_ONLY
def test_mark_reads_the_hosts_file(tmp_path):
    home = Path(os.environ["SUPERLITE_HOME"])
    home.mkdir(parents=True, exist_ok=True)
    (home / "feedback-hosts").write_text("# macs\nmini\n", encoding="utf-8")
    r = run_mark("mark", REMOTE_ID, cwd=tmp_path, env={"SUPERLITE_SSH": str(remote_ssh(tmp_path))})
    assert r.returncode == 0, r.stderr
    assert stored() == [REMOTE_ID]


@POSIX_ONLY
def test_mark_local_ids_start_no_ssh(tmp_path):
    a, _ = add_two(tmp_path)
    fake = fake_ssh(tmp_path, f"touch '{tmp_path / 'ssh-ran'}'\nexit 255\n")
    r = run_mark("mark", a, "--host", "mini", cwd=tmp_path, env={"SUPERLITE_SSH": str(fake)})
    assert r.returncode == 0, r.stderr
    assert not (tmp_path / "ssh-ran").exists()


@POSIX_ONLY
def test_mark_unreachable_host_rejects(tmp_path):
    fake = fake_ssh(tmp_path, "exit 255\n")
    r = run_mark("mark", REMOTE_ID, "--host", "gone", cwd=tmp_path, env={"SUPERLITE_SSH": str(fake)})
    assert r.returncode == 2
    assert f"unknown feedback id {REMOTE_ID}" in r.stderr and "gone" in r.stderr


def test_docstring_documents_mark_host_and_split():
    path = Path(__file__).resolve().parents[2] / "src/superlite/feedback/cli.py"
    doc = path.read_text().split('"""')[1]
    assert "feedback.py mark ID... [--host H]..." in doc
    assert "splits on whitespace" in doc and "exit 2" in doc


# --- feedback_owner_session_1424 ------------------------------------------------------------------------------------
# A fleet worker's feedback entry carries its fleet owner's session; list --session matches either (#1424).

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "subagent-driven-development" / "scripts"
SCRIPT_OWNER_SESSION = "feedback"


def run_dir(tmp_path, name, owner=None, raw=None):
    """A run folder whose fleet.json names `owner` as owner_session (`raw` text wins)."""
    d = tmp_path / name / ".superlite"
    d.mkdir(parents=True)
    data = {"on": True, "workers": {}}
    if owner is not None:
        data["owner_session"] = owner
    (d / "fleet.json").write_text(raw if raw is not None else json.dumps(data), encoding="utf-8")
    return d


def run_owner_session(tmp_path, *args, **env):
    e = dict(os.environ, SUPERLITE_HOME=str(tmp_path / "home"))
    e.update({k: str(v) for k, v in env.items()})
    return subprocess.run([sys.executable, str(ENTRY), SCRIPT_OWNER_SESSION, *args], capture_output=True, text=True,
                          cwd=tmp_path, env=e, encoding="utf-8")


def entries_owner_session(tmp_path):
    f = tmp_path / "home" / "feedback.jsonl"
    return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()]


def add(tmp_path, text, **env):
    r = run_owner_session(tmp_path, "add", text, "--kind", "bug", **env)
    assert r.returncode == 0, r.stderr
    return [e for e in entries_owner_session(tmp_path) if e["text"] == text][-1]


def test_worker_entry_carries_owner_session(tmp_path):
    main = run_dir(tmp_path, "main", owner="main-1")
    e = add(tmp_path, "worker found a bug", SUPERLITE_FLEET_WORKER="W1", SUPERLITE_STATE_DIR=main,
            SUPERLITE_SESSION_ID="wk-1")
    assert e["session"] == "wk-1"
    assert e["owner_session"] == "main-1"
    assert list(e).index("owner_session") == list(e).index("session") + 1


def test_lead_entry_names_the_parent_runs_owner(tmp_path):
    main = run_dir(tmp_path, "main", owner="main-1")
    lead = run_dir(tmp_path, "lead", owner="lead-1")
    e = add(tmp_path, "lead found a bug", SUPERLITE_FLEET_WORKER="W3", SUPERLITE_STATE_DIR=lead,
            SUPERLITE_FLEET_PARENT_DIR=main, SUPERLITE_SESSION_ID="lead-1")
    assert e["owner_session"] == "main-1"


def test_lead_worker_names_the_lead(tmp_path):
    lead = run_dir(tmp_path, "lead", owner="lead-1")
    e = add(tmp_path, "lead worker found a bug", SUPERLITE_FLEET_WORKER="W1", SUPERLITE_STATE_DIR=lead,
            SUPERLITE_SESSION_ID="wk-2")
    assert e["owner_session"] == "lead-1"


@pytest.mark.skipif(os.name == "nt", reason="symlink")
def test_owner_read_through_a_linked_fleet_file(tmp_path):
    target = tmp_path / "fleets" / "s" / "fleet.json"
    target.parent.mkdir(parents=True)
    target.write_text(json.dumps({"on": True, "owner_session": "main-2"}), encoding="utf-8")
    sd = tmp_path / "linked" / ".superlite"
    sd.mkdir(parents=True)
    (sd / "fleet.json").symlink_to(target)
    e = add(tmp_path, "linked fleet", SUPERLITE_FLEET_WORKER="W2", SUPERLITE_STATE_DIR=sd,
            SUPERLITE_SESSION_ID="wk-3")
    assert e["owner_session"] == "main-2"


@pytest.mark.parametrize("case", ["not a worker", "no state dir", "no fleet file", "no owner",
                                  "broken fleet file", "own session"])
def test_no_owner_session_key(tmp_path, case):
    env = {"SUPERLITE_FLEET_WORKER": "W1", "SUPERLITE_SESSION_ID": "wk-1"}
    if case == "not a worker":
        del env["SUPERLITE_FLEET_WORKER"]
        env["SUPERLITE_STATE_DIR"] = run_dir(tmp_path, "main", owner="main-1")
    elif case == "no fleet file":
        sd = tmp_path / "empty" / ".superlite"
        sd.mkdir(parents=True)
        env["SUPERLITE_STATE_DIR"] = sd
    elif case == "no owner":
        env["SUPERLITE_STATE_DIR"] = run_dir(tmp_path, "main")
    elif case == "broken fleet file":
        env["SUPERLITE_STATE_DIR"] = run_dir(tmp_path, "main", raw="{not json")
    elif case == "own session":
        env["SUPERLITE_STATE_DIR"] = run_dir(tmp_path, "main", owner="wk-1")
    e = add(tmp_path, f"case {case}", **env)
    assert "owner_session" not in e
    assert e["session"] == "wk-1"


def test_owner_session_helper(tmp_path, monkeypatch):
    main = run_dir(tmp_path, "main", owner="main-1")
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W1")
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(main))
    assert feedback.owner_session("wk-1") == "main-1"
    assert feedback.owner_session("main-1") == ""
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER")
    assert feedback.owner_session("wk-1") == ""


def test_auto_entry_carries_owner_session(tmp_path, monkeypatch):
    main = run_dir(tmp_path, "main", owner="main-1")
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W1")
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(main))
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "wk-1")
    assert feedback.add_auto("guard", "blocked", "x/y", "1.7.40") is True
    [e] = entries_owner_session(tmp_path)
    assert e["kind"] == "auto" and e["session"] == "wk-1" and e["owner_session"] == "main-1"


def entry_owner_session(eid, session, owner=None):
    e = {"v": 1, "id": eid, "date": f"2026-12-02T10:00:0{eid[-1]}Z", "host": "near-box", "kind": "bug",
         "text": f"text {eid}", "version": "1.7.40", "harness": "claude-code", "project": "p", "session": session,
         "plan": ""}
    if owner is not None:
        e["owner_session"] = owner
    return e


LISTED = [entry_owner_session("e1", "main-1"), entry_owner_session("e2", "wk-1", "main-1"), entry_owner_session("e3", "wk-2", "other-1"),
          entry_owner_session("e4", "lead-1", "main-1")]


@pytest.mark.parametrize("sid, want", [("main-1", ["e1", "e2", "e4"]), ("wk-1", ["e2"]), ("other-1", ["e3"]),
                                       ("lead-1", ["e4"]), ("nobody", [])])
def test_list_session_matches_session_or_owner(tmp_path, sid, want):
    home = tmp_path / "home"
    home.mkdir()
    (home / "feedback.jsonl").write_text("".join(json.dumps(e) + "\n" for e in LISTED), encoding="utf-8")
    r = run_owner_session(tmp_path, "list", "--session", sid)
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[0] == f"feedback list: {len(want)} entries"
    assert ids_listed(r.stdout) == want


def test_owner_lists_what_its_worker_logged(tmp_path):
    main = run_dir(tmp_path, "main", owner="main-1")
    e = add(tmp_path, "worker entry for main", SUPERLITE_FLEET_WORKER="W1", SUPERLITE_STATE_DIR=main,
            SUPERLITE_SESSION_ID="wk-1")
    r = run_owner_session(tmp_path, "list", "--session", "main-1")
    assert r.returncode == 0, r.stderr
    assert ids_listed(r.stdout) == [e["id"]]


def test_docs_name_the_owner_match(tmp_path):
    line = next(ln for ln in (ROOT / "docs" / "tools.md").read_text(encoding="utf-8").splitlines() if "#1424" in ln)
    assert "owner_session" in line and "--session" in line
    assert "owner_session" in feedback.__doc__
    assert "fleet" in run_owner_session(tmp_path, "list", "--help").stdout


# --- feedback_root_session_1430 -------------------------------------------------------------------------------------
# A lead's worker carries main's session: worker_env passes it, the entry stores it as root_session, list --session matches it (#1430).

AGENT = "superlite:implementer"
VAR = "SUPERLITE_FLEET_ROOT_SESSION"


def lead_worker_env(tmp_path, main_owner="main-1", raw=None):
    """The env `fleet spawn` gives a worker inside a batch lead: base = HOME plus fleet_lead.lead_env(main, lead)."""
    main = run_dir(tmp_path, "main", owner=main_owner, raw=raw)
    lead = run_dir(tmp_path, "lead", owner="lead-1")
    base = {"HOME": "/u", **fleet_lead.lead_env(main, lead, "W3", "/u/.claude", {"HOME": "/u"}, [])}
    return lead, fleet.worker_env(lead, "W1", AGENT, "/u/.claude", base)


def run_root_session(tmp_path, *args, env=None):
    e = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_FLEET_")}
    e["SUPERLITE_HOME"] = str(tmp_path / "home")
    e.update({k: str(v) for k, v in (env or {}).items()})
    return subprocess.run([sys.executable, str(ENTRY), SCRIPT_OWNER_SESSION, *args], capture_output=True, text=True,
                          cwd=tmp_path, env=e, encoding="utf-8")


def add_root_session(tmp_path, text, env):
    r = run_root_session(tmp_path, "add", text, "--kind", "bug", env=env)
    assert r.returncode == 0, r.stderr
    rows = [json.loads(x) for x in (tmp_path / "home" / "feedback.jsonl").read_text(encoding="utf-8").splitlines()]
    return [e for e in rows if e["text"] == text][-1]


def worker_add(tmp_path, text):
    """An entry `sl feedback add` writes from a lead's worker (session wk-2)."""
    _, wenv = lead_worker_env(tmp_path)
    env = {**{k: v for k, v in wenv.items() if k.startswith("SUPERLITE_")}, "SUPERLITE_SESSION_ID": "wk-2"}
    return add_root_session(tmp_path, text, env)


def test_worker_env_in_a_lead_carries_mains_session(tmp_path):
    lead, env = lead_worker_env(tmp_path)
    assert env[VAR] == "main-1"
    assert env["SUPERLITE_STATE_DIR"] == str(lead.resolve())
    assert "SUPERLITE_FLEET_PARENT_DIR" not in env


def test_main_worker_env_has_no_root_session(tmp_path):
    main = run_dir(tmp_path, "main", owner="main-1")
    env = fleet.worker_env(main, "W1", AGENT, "/u/.claude", {"HOME": "/u", "SUPERLITE_STATE_DIR": str(main)})
    assert VAR not in env


@pytest.mark.parametrize("raw", [None, "{not json", '{"on": true, "owner_session": 7}',
                                 '{"on": true, "owner_session": ""}', '{"on": true, "owner_session": "  "}', "[1, 2]"])
def test_unknown_main_owner_sets_no_root_session(tmp_path, raw):
    _, env = lead_worker_env(tmp_path, main_owner=None, raw=raw)
    assert VAR not in env


def test_missing_parent_run_sets_no_root_session(tmp_path):
    lead = run_dir(tmp_path, "lead", owner="lead-1")
    base = {"HOME": "/u", "SUPERLITE_STATE_DIR": str(lead), "SUPERLITE_FLEET_PARENT_DIR": str(tmp_path / "gone" / ".superlite")}
    assert fleet.root_session(base) == ""
    assert VAR not in fleet.worker_env(lead, "W1", AGENT, "/u/.claude", base)


def test_fleet_root_session_helper(tmp_path):
    main = run_dir(tmp_path, "main", owner="main-1")
    assert fleet.root_session({"SUPERLITE_FLEET_PARENT_DIR": str(main)}) == "main-1"
    assert fleet.root_session({"SUPERLITE_STATE_DIR": str(main)}) == ""
    assert fleet.root_session({}) == ""


def test_lead_worker_entry_stores_root_session(tmp_path):
    e = worker_add(tmp_path, "lead worker found a bug")
    assert (e["session"], e["owner_session"], e["root_session"]) == ("wk-2", "lead-1", "main-1")
    assert list(e).index("root_session") == list(e).index("owner_session") + 1


@pytest.mark.parametrize("sid", ["main-1", "lead-1", "wk-2"])
def test_list_session_finds_the_lead_workers_entry(tmp_path, sid):
    e = worker_add(tmp_path, "entry for every session up the chain")
    r = run_root_session(tmp_path, "list", "--session", sid)
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[0] == "feedback list: 1 entries"
    assert ids_listed(r.stdout) == [e["id"]]


def test_list_session_skips_other_sessions(tmp_path):
    worker_add(tmp_path, "entry nobody else owns")
    r = run_root_session(tmp_path, "list", "--session", "other-1")
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[0] == "feedback list: 0 entries"


@pytest.mark.parametrize("case", ["not a worker", "unset", "blank", "own session", "owner session"])
def test_no_root_session_key(tmp_path, case):
    lead = run_dir(tmp_path, "lead", owner="lead-1")
    root = {"blank": "  ", "own session": "wk-2", "owner session": "lead-1"}.get(case, "main-1")
    env = {"SUPERLITE_FLEET_WORKER": "W1", "SUPERLITE_STATE_DIR": lead, "SUPERLITE_SESSION_ID": "wk-2", VAR: root}
    if case == "not a worker":
        del env["SUPERLITE_FLEET_WORKER"]
    if case == "unset":
        del env[VAR]
    e = add_root_session(tmp_path, f"case {case}", env)
    assert "root_session" not in e
    assert e["session"] == "wk-2"


def test_feedback_root_session_helper(monkeypatch):
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W1")
    monkeypatch.setenv(VAR, " main-1 ")
    assert feedback.root_session("wk-1", "lead-1") == "main-1"
    assert feedback.root_session("main-1", "") == ""
    assert feedback.root_session("wk-1", "main-1") == ""
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER")
    assert feedback.root_session("wk-1", "lead-1") == ""


def test_auto_entry_stores_root_session(tmp_path, monkeypatch):
    lead = run_dir(tmp_path, "lead", owner="lead-1")
    monkeypatch.delenv("SUPERLITE_FLEET_PARENT_DIR", raising=False)
    for k, v in {"SUPERLITE_HOME": str(tmp_path / "home"), "SUPERLITE_FLEET_WORKER": "W1", "SUPERLITE_STATE_DIR": str(lead),
                 "SUPERLITE_SESSION_ID": "wk-2", VAR: "main-1"}.items():
        monkeypatch.setenv(k, v)
    assert feedback.add_auto("guard", "blocked", "x/y", "1.7.40") is True
    [e] = [json.loads(x) for x in (tmp_path / "home" / "feedback.jsonl").read_text(encoding="utf-8").splitlines()]
    assert (e["kind"], e["owner_session"], e["root_session"]) == ("auto", "lead-1", "main-1")


def test_docs_name_the_root_session(tmp_path):
    line = next(ln for ln in (ROOT / "docs" / "tools.md").read_text(encoding="utf-8").splitlines() if "#1430" in ln)
    assert "root_session" in line and VAR in line and "#1424" in line
    assert "root_session" in (feedback.__doc__ or "")
    assert "#1430" in run_root_session(tmp_path, "list", "--help").stdout


# --- feedback_show_1496 ---------------------------------------------------------------------------------------------

LONG = "start " + "word " * 60 + "the end"
HINT = ("next: 1 of 3 entries cut at 100 characters; sl feedback show <id> [<id> ...] prints an entry in full"
        " (an id prefix works)")


def entry_show(eid, text, kind="bug", **extra):
    return {"v": 1, "id": eid, "date": "2026-12-01T10:00:00Z", "host": "near-box", "kind": kind, "text": text,
            "version": "1.9.2", "harness": "claude-code", "project": "proj-a", "session": "s1", "plan": "", **extra}


FIXTURE_SHOW = [
    entry_show("aaa111000001", LONG),
    entry_show("aaa111000002", "second entry\nwith a second line", kind="idea"),
    entry_show("bbb222000003", "third entry", kind="auto", tool="guard", command="rm -rf build"),
]


def setup_show(tmp_path, entries=FIXTURE_SHOW, triaged=()):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    (home / "feedback.jsonl").write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
    if triaged:
        (home / "feedback-triaged.json").write_text(json.dumps({"ids": list(triaged)}), encoding="utf-8")
    return home


def run_show(tmp_path, *args, env=None):
    e = dict(os.environ, SUPERLITE_HOME=str(tmp_path / "home"))
    e.update(env or {})
    return subprocess.run([sys.executable, str(ENTRY), SCRIPT, *args], capture_output=True, text=True,
                          cwd=tmp_path, env=e, encoding="utf-8")


def blocks(out):
    return [ln[3:] for ln in out.splitlines() if ln.startswith("## ")]


def remote_ssh_show(tmp_path):
    remote = entry_show(REMOTE_ID, "remote slowness in run_tests", kind="slow", host="mini")
    return fake_ssh(tmp_path, f"case \"$*\" in *mini*) echo '{json.dumps(remote)}';; *) exit 255;; esac\n")


def test_show_one_id_prints_the_entry_in_full(tmp_path):
    setup_show(tmp_path, triaged=["aaa111000001"])
    r = run_show(tmp_path, "show", "aaa111000001")
    assert r.returncode == 0, r.stderr
    lines = r.stdout.splitlines()
    assert lines[0] == "feedback show: 1 entry"
    assert lines[2:7] == ["## aaa111000001", "- kind: bug", "- date: 2026-12-01T10:00:00Z", "- version: 1.9.2",
                          "- status: triaged"]
    for want in ("- host: near-box", "- harness: claude-code", "- project: proj-a", "- session: s1"):
        assert want in lines, want
    assert not any(ln.startswith("- plan:") for ln in lines)
    assert lines[-2:] == ["- text:", LONG]
    assert "…" not in r.stdout


def test_show_several_ids_keep_argument_order(tmp_path):
    setup_show(tmp_path)
    r = run_show(tmp_path, "show", "bbb222000003", "aaa111000002")
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[0] == "feedback show: 2 entries"
    assert blocks(r.stdout) == ["bbb222000003", "aaa111000002"]
    assert r.stdout.count("- status: untriaged") == 2
    assert "- tool: guard" in r.stdout.splitlines() and "- command: rm -rf build" in r.stdout.splitlines()
    assert "second entry\nwith a second line" in r.stdout


def test_show_splits_a_space_joined_argument(tmp_path):
    setup_show(tmp_path)
    r = run_show(tmp_path, "show", "aaa111000002 bbb222000003")
    assert r.returncode == 0, r.stderr
    assert blocks(r.stdout) == ["aaa111000002", "bbb222000003"]


def test_show_prefix_and_repeat_print_once(tmp_path):
    setup_show(tmp_path)
    r = run_show(tmp_path, "show", "bbb", "bbb222000003")
    assert r.returncode == 0, r.stderr
    assert blocks(r.stdout) == ["bbb222000003"]


def test_show_unknown_id(tmp_path):
    setup_show(tmp_path)
    r = run_show(tmp_path, "show", "zzz999")
    assert r.returncode == 2
    assert "feedback show: unknown feedback id zzz999" in r.stderr
    assert blocks(r.stdout) == []


def test_show_unknown_and_known(tmp_path):
    setup_show(tmp_path)
    r = run_show(tmp_path, "show", "bbb", "zzz999")
    assert r.returncode == 2
    assert blocks(r.stdout) == ["bbb222000003"]
    assert "feedback show: unknown feedback id zzz999" in r.stderr
    assert "bbb" not in r.stderr


def test_show_ambiguous_prefix(tmp_path):
    setup_show(tmp_path)
    r = run_show(tmp_path, "show", "aaa111")
    assert r.returncode == 2
    assert ("feedback show: ambiguous feedback id aaa111: matches 2 entries: aaa111000001, aaa111000002"
            in r.stderr)
    assert blocks(r.stdout) == []


def test_show_ambiguous_caps_at_five(tmp_path):
    setup_show(tmp_path, [entry_show(f"ccc00000000{i}", f"entry {i}") for i in range(1, 8)])
    r = run_show(tmp_path, "show", "ccc")
    assert r.returncode == 2
    assert ("matches 7 entries: ccc000000001, ccc000000002, ccc000000003, ccc000000004, ccc000000005 (+2 more)"
            in r.stderr)


def test_show_no_ids(tmp_path):
    setup_show(tmp_path)
    r = run_show(tmp_path, "show", " ")
    assert r.returncode == 2
    assert "feedback show: no feedback ids given" in r.stderr


@POSIX_ONLY
def test_show_reads_a_host_for_an_id_not_found_here(tmp_path):
    setup_show(tmp_path)
    r = run_show(tmp_path, "show", REMOTE_ID, "--host", "mini", env={"SUPERLITE_SSH": str(remote_ssh_show(tmp_path))})
    assert r.returncode == 0, r.stderr
    assert blocks(r.stdout) == [REMOTE_ID]
    assert "- host: mini" in r.stdout.splitlines()
    assert r.stdout.splitlines()[-1] == "remote slowness in run_tests"


@POSIX_ONLY
def test_show_local_id_starts_no_ssh(tmp_path):
    setup_show(tmp_path)
    fake = fake_ssh(tmp_path, f"touch '{tmp_path / 'ssh-ran'}'\nexit 255\n")
    r = run_show(tmp_path, "show", "bbb", "--host", "mini", env={"SUPERLITE_SSH": str(fake)})
    assert r.returncode == 0, r.stderr
    assert not (tmp_path / "ssh-ran").exists()


@POSIX_ONLY
def test_show_unknown_names_the_searched_hosts(tmp_path):
    setup_show(tmp_path)
    fake = fake_ssh(tmp_path, "exit 255\n")
    r = run_show(tmp_path, "show", "zzz999", "--host", "gone", env={"SUPERLITE_SSH": str(fake)})
    assert r.returncode == 2
    assert "feedback show: unknown feedback id zzz999 (searched hosts: gone)" in r.stderr


def test_list_hint_only_when_cut(tmp_path):
    setup_show(tmp_path)
    assert run_show(tmp_path, "list").stdout.splitlines()[-1] == HINT
    setup_show(tmp_path, [entry_show("ddd000000001", "short text")])
    out = run_show(tmp_path, "list").stdout
    assert out.splitlines()[-1].startswith("ddd000000001  ")
    assert "feedback show" not in out


def test_show_is_documented():
    doc = (Path(__file__).resolve().parents[2] / "src/superlite/feedback/cli.py").read_text(encoding="utf-8")
    assert "feedback.py show ID... [--host H]..." in doc
    r = subprocess.run([sys.executable, str(ENTRY), SCRIPT, "show", "--help"], capture_output=True, text=True)
    assert r.returncode == 0 and "--host" in r.stdout
