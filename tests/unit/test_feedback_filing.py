"""sl feedback: add, targets and GitHub filing."""
import json
import os
import pytest
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from hook_cmd import hook_argv

from superlite.feedback import (
    cli as feedback, github as feedback_github, privacy as feedback_privacy, target as feedback_target,
)
from superlite.hooks import stop as stop_hook
from superlite.hooks.dispatch import legacy_hooks
from helpers import ENTRY  # noqa: E402 | runs one packaged tool: [python, ENTRY, <tool>]


# --- feedback -------------------------------------------------------------------------------------------------------

POSIX_ONLY_FEEDBACK = pytest.mark.skipif(os.name == "nt", reason="fake ssh and gh are sh scripts")
SCRIPT = "feedback"  # a packaged tool: [python, ENTRY, SCRIPT]
SL_DIR = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"  # the folder of the sl launcher


def run(*args, cwd=None, env=None):
    e = dict(os.environ)
    e.update(env or {})
    return subprocess.run([sys.executable, str(ENTRY), SCRIPT, *args],
                          capture_output=True, text=True, cwd=cwd, env=e)


def inbox():
    return Path(os.environ["SUPERLITE_HOME"]) / "feedback.jsonl"


def entries():
    return [json.loads(x) for x in inbox().read_text(encoding="utf-8").splitlines()]


def triage(tmp_path, *args, issues=()):
    f = tmp_path / "issues.json"
    f.write_text(json.dumps(list(issues)), encoding="utf-8")
    r = run("triage", "--issues", str(f), *args, cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    return r.stdout


def test_add_writes_entry_with_context(tmp_path):
    proj = tmp_path / "myproj"
    (proj / ".git").mkdir(parents=True)
    (proj / "sub").mkdir()
    r = run("add", "dispatch printed the same agent twice", "--kind", "bug",
            "--plan", "docs/plans/x.md", cwd=proj / "sub",
            env={"SUPERLITE_SESSION_ID": "s1", "SUPERLITE_HARNESS": "codex"})
    assert r.returncode == 0, r.stderr
    assert "feedback logged" in r.stdout and "1 untriaged" in r.stdout
    [e] = entries()
    assert e["text"] == "dispatch printed the same agent twice"
    assert e["kind"] == "bug" and e["harness"] == "codex" and e["session"] == "s1"
    assert e["project"] == "myproj" and e["plan"] == "x.md"
    assert e["version"] and e["host"] and e["date"] and len(e["id"]) == 12


def test_add_project_of_a_linked_worktree_is_the_repo(tmp_path):
    repo = tmp_path / "realrepo"
    (repo / ".git" / "worktrees" / "wt").mkdir(parents=True)
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / ".git").write_text(f"gitdir: {repo / '.git' / 'worktrees' / 'wt'}\n", encoding="utf-8")
    assert run("add", "x y z", cwd=wt).returncode == 0
    assert entries()[0]["project"] == "realrepo"


def test_add_scrubs_private_details(tmp_path):
    text = "failed in /Users/alice/work/secret/a.py and /home/bob/x, mail bob@corp.com token ghp_abcdefghijklmnop1234"
    assert run("add", text, cwd=tmp_path).returncode == 0
    t = entries()[0]["text"]
    assert "alice" not in t and "bob" not in t and "ghp_" not in t
    assert "~/work/secret/a.py" in t and "<email>" in t and "<secret>" in t


def test_add_rejects_empty_and_bad_kind(tmp_path):
    assert run("add", "  ", cwd=tmp_path).returncode == 2
    r = run("add", "x", "--kind", "nope", cwd=tmp_path)
    assert r.returncode == 2 and "kind" in r.stderr


def test_add_truncates_long_text(tmp_path):
    run("add", "w " * 600, cwd=tmp_path)
    t = entries()[0]["text"]
    assert len(t) == 500 and t.endswith("…")


def test_triage_groups_duplicates_and_ranks_by_count(tmp_path):
    for t in ("commit_task rejects docs md update noridoc",
              "commit_task rejects the docs md update for noridoc rule",
              "commit_task rejects docs md update noridoc again",
              "lint marks draft tasks frozen"):
        assert run("add", t, cwd=tmp_path).returncode == 0
    out = triage(tmp_path)
    assert "4 untriaged entries, 2 groups" in out
    first, second = out.index("## 1. ×3"), out.index("## 2. ×1")
    assert first < second
    assert "lint marks draft tasks frozen" in out[second:]


def test_triage_matches_open_issue(tmp_path):
    run("add", "dispatch offers an agent it just evicted from the pool", cwd=tmp_path)
    out = triage(tmp_path, issues=[{"number": 46, "title": "dispatch offers an agent it just evicted"},
                                   {"number": 7, "title": "unrelated thing"}])
    assert "maybe #46" in out and "#7" not in out


def test_triage_new_group_says_new(tmp_path):
    run("add", "probe run hangs on windows", cwd=tmp_path)
    assert "issue: none (new)" in triage(tmp_path)


def test_mark_hides_entries_from_next_triage(tmp_path):
    run("add", "first problem here", cwd=tmp_path)
    run("add", "second unrelated issue there", cwd=tmp_path)
    ids = [e["id"] for e in entries()]
    r = run("mark", ids[0], cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    out = triage(tmp_path)
    assert "1 untriaged entries" in out and "first problem" not in out
    assert "first problem" in triage(tmp_path, "--all")


def test_triage_empty_inbox(tmp_path):
    assert "0 untriaged entries" in triage(tmp_path)


@POSIX_ONLY_FEEDBACK
def test_triage_merges_remote_hosts_and_skips_unreachable(tmp_path):
    run("add", "local friction one", cwd=tmp_path)
    remote = {"v": 1, "id": "abcdefabcdef", "date": "2026-10-20T10:00:00Z", "host": "mini",
              "kind": "slow", "text": "remote slowness in run_tests", "version": "1.2.5",
              "harness": "pi", "project": "p", "session": "", "plan": ""}
    fake = tmp_path / "fake-ssh"
    fake.write_text("#!/bin/sh\n"
                    f"case \"$*\" in *mini*) echo '{json.dumps(remote)}';; *) exit 255;; esac\n",
                    encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    f = tmp_path / "issues.json"
    f.write_text("[]", encoding="utf-8")
    r = run("triage", "--issues", str(f), "--host", "mini", "--host", "gone", cwd=tmp_path,
            env={"SUPERLITE_SSH": str(fake)})
    assert r.returncode == 0, r.stderr
    assert "remote slowness" in r.stdout and "local friction" in r.stdout
    assert "gone" in r.stderr


@POSIX_ONLY_FEEDBACK
def test_triage_reads_hosts_file(tmp_path):
    home = Path(os.environ["SUPERLITE_HOME"])
    home.mkdir(parents=True, exist_ok=True)
    (home / "feedback-hosts").write_text("# my macs\nnowhere\n", encoding="utf-8")
    fake = tmp_path / "fake-ssh"
    fake.write_text("#!/bin/sh\nexit 255\n", encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    f = tmp_path / "issues.json"
    f.write_text("[]", encoding="utf-8")
    r = run("triage", "--issues", str(f), cwd=tmp_path, env={"SUPERLITE_SSH": str(fake)})
    assert r.returncode == 0 and "nowhere" in r.stderr


def test_sl_launcher_runs_feedback(tmp_path):
    sl = SL_DIR / "sl"
    r = subprocess.run(["bash", str(sl), "feedback", "add", "via sl"], capture_output=True, text=True, cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    assert entries()[0]["text"] == "via sl"


def test_finish_asks_for_superlite_friction(tmp_path):
    r = subprocess.run([sys.executable, str(ENTRY), "finish", "--ledger", str(tmp_path / "none.md"),
                        "--log", str(tmp_path / "none.jsonl")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert "superlite friction this run" in r.stdout and "sl feedback add" in r.stdout


def test_add_scrubs_more_secret_shapes(tmp_path):
    text = ("ghu_abcdefghijklmnop12 ghr_abcdefghijklmnop12 glpat-abcdefghijklmnop12 AKIAABCDEFGHIJKLMNOP "
            "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.sig Bearer abcdefghijkl1234 "
            "C:\\\\Users\\\\carol\\\\x C:/Users/dave/y /root/z")
    assert run("add", text, cwd=tmp_path).returncode == 0
    t = entries()[0]["text"]
    for leak in ("ghu_", "ghr_", "glpat-", "AKIA", "eyJ", "abcdefghijkl1234", "carol", "dave", "/root"):
        assert leak not in t, (leak, t)


def test_add_project_with_relative_gitdir(tmp_path):
    repo = tmp_path / "relrepo"
    (repo / ".git" / "worktrees" / "wt").mkdir(parents=True)
    wt = repo / "trees" / "wt"
    wt.mkdir(parents=True)
    (wt / ".git").write_text("gitdir: ../../.git/worktrees/wt\n", encoding="utf-8")
    assert run("add", "x y z", cwd=wt).returncode == 0
    assert entries()[0]["project"] == "relrepo"


def test_triage_skips_malformed_inbox_lines(tmp_path):
    home = Path(os.environ["SUPERLITE_HOME"])
    home.mkdir(parents=True, exist_ok=True)
    (home / "feedback.jsonl").write_text('{"id": 5, "text": "x"}\n{"id": "a1", "text": ["y"]}\nnot json\n'
                                         '{"id": "b2", "text": "valid entry text"}\n', encoding="utf-8")
    out = triage(tmp_path)
    assert "1 untriaged entries" in out and "valid entry text" in out


def test_triage_bad_issues_file_is_unmatched_not_new(tmp_path):
    run("add", "probe run hangs on windows", cwd=tmp_path)
    bad = tmp_path / "bad.json"
    bad.write_text("{nope", encoding="utf-8")
    r = run("triage", "--issues", str(bad), cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    assert "unmatched" in r.stdout and "none (new)" not in r.stdout and "cannot read" in r.stderr


@POSIX_ONLY_FEEDBACK
def test_triage_gh_failure_is_unmatched_not_new(tmp_path):
    run("add", "probe run hangs on windows", cwd=tmp_path)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text("#!/bin/sh\necho 'gh: not logged in' >&2\nexit 4\n", encoding="utf-8")
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    r = run("triage", "--repo", "o/r", cwd=tmp_path, env={"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"})
    assert r.returncode == 0, r.stderr
    assert "unmatched" in r.stdout and "none (new)" not in r.stdout
    assert "not logged in" in r.stderr


def _ids():
    return [e["id"] for e in entries()]


def test_triage_shows_filed_by_id(tmp_path):
    run("add", "probe run hangs on windows", cwd=tmp_path)
    run("add", "totally different stale lock problem", cwd=tmp_path)
    run("add", "third separate cache complaint here", cwd=tmp_path)
    a, b, c = _ids()
    out = triage(tmp_path, issues=[{"number": 154, "title": "x", "body": f"cites {a} and {b}"}])
    assert "3 untriaged entries" in out
    assert "filed: #154" in out
    assert f"sl feedback mark {a} {b}" in out
    assert out.count("none (new)") == 1 and "third separate" in out


def test_triage_filed_via_comment(tmp_path):
    run("add", "probe run hangs on windows", cwd=tmp_path)
    (a,) = _ids()
    out = triage(tmp_path, issues=[{"number": 9, "title": "x", "body": "", "comments": [{"body": f"see {a}"}]}])
    assert "filed: #9" in out and "none (new)" not in out


def test_filed_function():
    from superlite.feedback import cli as feedback
    iss = [{"number": 154, "title": "x", "body": "cites aaaaaaaaaaaa"},
           {"number": 3, "title": "y", "body": None, "comments": [{"body": "bbbbbbbbbbbb"}]}]
    got = feedback.filed([{"id": "aaaaaaaaaaaa"}, {"id": "bbbbbbbbbbbb"}, {"id": "cccccccccccc"}], iss)
    assert got == {"aaaaaaaaaaaa": 154, "bbbbbbbbbbbb": 3}


def test_filed_requires_whole_token():
    from superlite.feedback import cli as feedback
    iss = [{"number": 1, "body": "deadbeef0123456 and 0deadbeef0123 and (deadbeef0123)"}, {"number": 2}, {"number": 3, "comments": None}]
    assert feedback.filed([{"id": "deadbeef0123"}], iss) == {"deadbeef0123": 1}
    assert feedback.filed([{"id": "deadbeef0123"}], [{"number": 1, "body": "xdeadbeef01234"}]) == {}


@POSIX_ONLY_FEEDBACK
def test_triage_requests_body(tmp_path):
    run("add", "probe run hangs on windows", cwd=tmp_path)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    log = tmp_path / "gh.log"
    gh.write_text(f"#!/bin/sh\necho \"$@\" >> {log}\necho '[]'\n", encoding="utf-8")
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    r = run("triage", "--repo", "o/r", cwd=tmp_path, env={"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"})
    assert r.returncode == 0, r.stderr
    args = log.read_text(encoding="utf-8")
    assert "number,title,body,comments" in args


def test_using_superlite_names_kinds():
    f = Path(__file__).resolve().parents[2] / "skills" / "using-superlite" / "SKILL.md"
    text = f.read_text(encoding="utf-8")
    assert "--kind bug|slow|unclear|repeat|idea" in text


# --- feedback_add_target_1646 ---------------------------------------------------------------------------------------
# `sl feedback add --target`, `targets` and `retry` (#1646): entries are filed on GitHub at once, offline ones retried.

POSIX_ONLY = pytest.mark.skipif(os.name == "nt", reason="fake gh is an env-python script")
SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
SCRIPT_ADD_TARGET = "feedback"


def home():
    h = Path(os.environ["SUPERLITE_HOME"])
    h.mkdir(parents=True, exist_ok=True)
    return h


def fake_gh(tmp_path, fail=False, delay=0.0):
    """A `gh` on PATH: `issue list` -> [], `issue create` -> an issue url; every call lands in gh.log."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    gh.write_text("#!/usr/bin/env python3\n"
                  "import sys, time\n"
                  f"open({str(tmp_path / 'gh.log')!r}, 'a').write(' '.join(sys.argv[1:3]) + '\\n')\n"
                  f"if {fail!r}:\n    print('gh: offline', file=sys.stderr); sys.exit(1)\n"
                  "a = sys.argv[1:]\n"
                  "if a[:2] == ['repo', 'view']:\n    print('PRIVATE')\n"
                  "elif a[:2] == ['issue', 'list']:\n    print('[]')\n"
                  f"elif a[:2] == ['issue', 'create']:\n    time.sleep({delay!r}); print('https://github.com/o/max-core/issues/9')\n",
                  encoding="utf-8")
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    return {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "SUPERLITE_FEEDBACK_FILING": "on"}


def creates(tmp_path):
    f = tmp_path / "gh.log"
    return f.read_text().splitlines().count("issue create") if f.exists() else 0


def run_add_target(*args, env=None, cwd=None):
    e = dict(os.environ)
    e.update(env or {})
    return subprocess.run([sys.executable, str(ENTRY), SCRIPT_ADD_TARGET, *args], capture_output=True, text=True, cwd=cwd, env=e)


def targets_file():
    (home() / "feedback-targets.json").write_text(
        json.dumps({"targets": {"max-core": {"repo": "o/max-core", "commands": ["council"]}}}), encoding="utf-8")


def pending(eid="aaaaaaaaaaaa", target="max-core", repo="o/max-core"):
    row = {"v": 1, "id": eid, "date": "2026-11-01T10:00:00Z", "host": "h", "kind": "bug", "text": "plan skips neon",
           "version": "1", "harness": "x", "project": "p", "session": "", "plan": "", "file_target": target, "file_repo": repo}
    with open(home() / "feedback.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")


@POSIX_ONLY
def test_plain_add_files_to_configured_superlite(tmp_path):
    (home() / "feedback-targets.json").write_text(json.dumps({"targets": {"superlite": {"repo": "o/superlite"}}}), encoding="utf-8")
    r = run_add_target("add", "plan skips neon", env=fake_gh(tmp_path), cwd=tmp_path)
    assert r.stdout.startswith("feedback filed: ") and creates(tmp_path) == 1
    e = json.loads((home() / "feedback.jsonl").read_text().splitlines()[0])
    assert e["file_target"] == "superlite" and e["file_repo"] == "o/superlite" and "target" not in e


@POSIX_ONLY
def test_no_repo_keeps_inbox(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SUPERLITE_FEEDBACK_FILING", "on")
    monkeypatch.setattr(feedback, "default_repo", lambda: None)
    assert feedback.main(["add", "x y z"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("feedback kept offline: no repository for superlite; set a superlite target in ")
    [e] = [json.loads(x) for x in (home() / "feedback.jsonl").read_text().splitlines()]
    assert "file_repo" not in e and not (home() / "feedback-pending").exists()


@POSIX_ONLY
def test_retry_leaves_auto_entry_alone(tmp_path):
    pending()
    row = {"v": 1, "id": "bbbbbbbbbbbb", "date": "2026-11-01T10:00:00Z", "host": "h", "kind": "auto", "text": "t r: x",
           "version": "1", "harness": "x", "project": "p", "session": "", "plan": "", "target": "x", "file_repo": "o/r"}
    with open(home() / "feedback.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")
    (home() / "feedback-triaged.json").write_text(json.dumps({"ids": ["aaaaaaaaaaaa"]}), encoding="utf-8")
    assert run_add_target("retry", env=fake_gh(tmp_path), cwd=tmp_path).stdout == ""
    assert not (tmp_path / "gh.log").exists()


@POSIX_ONLY
def test_marker_follows_pending(tmp_path):
    targets_file()
    r = run_add_target("add", "--target", "max-core", "plan skips neon", env=fake_gh(tmp_path, fail=True), cwd=tmp_path)
    assert (home() / "feedback-pending").exists()
    ok = tmp_path / "ok"
    ok.mkdir()
    run_add_target("retry", env=fake_gh(ok), cwd=tmp_path)
    assert not (home() / "feedback-pending").exists()


@POSIX_ONLY
def test_add_files_and_marks(tmp_path):
    targets_file()
    env = fake_gh(tmp_path)
    r = run_add_target("add", "--target", "council", "plan skips neon", env=env, cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    assert r.stdout.startswith("feedback filed: https://github.com/o/max-core/issues/9 (")
    eid = r.stdout.rsplit("(", 1)[1].strip(" )\n")
    side = json.loads((home() / "feedback-filing.json").read_text())
    assert side[eid]["status"] == "filed" and side[eid]["url"].endswith("/issues/9")
    assert eid in json.loads((home() / "feedback-triaged.json").read_text())["ids"]
    assert creates(tmp_path) == 1


@POSIX_ONLY
def test_unknown_target_writes_nothing(tmp_path):
    targets_file()
    r = run_add_target("add", "--target", "nope", "x y z", env=fake_gh(tmp_path), cwd=tmp_path)
    assert r.returncode == 2 and "max-core" in r.stderr
    assert not (home() / "feedback.jsonl").exists()


@POSIX_ONLY
def test_offline_then_retry(tmp_path):
    targets_file()
    r = run_add_target("add", "--target", "max-core", "plan skips neon", env=fake_gh(tmp_path, fail=True), cwd=tmp_path)
    assert r.returncode == 0 and "feedback kept offline: " in r.stdout
    ok = tmp_path / "ok"
    ok.mkdir()
    r = run_add_target("retry", env=fake_gh(ok), cwd=tmp_path)
    assert r.returncode == 0 and "feedback filed" in r.stdout
    assert creates(ok) == 1
    assert run_add_target("retry", env=fake_gh(ok), cwd=tmp_path).stdout == ""
    assert creates(ok) == 1


@POSIX_ONLY
def test_next_add_retries_older(tmp_path):
    targets_file()
    pending()
    env = fake_gh(tmp_path)
    r = run_add_target("add", "--target", "max-core", "another thing entirely", env=env, cwd=tmp_path)
    assert r.returncode == 0
    assert creates(tmp_path) == 2
    side = json.loads((home() / "feedback-filing.json").read_text())
    assert side["aaaaaaaaaaaa"]["status"] == "filed"


@POSIX_ONLY
def test_two_retries_file_once(tmp_path):
    pending()
    env = {**os.environ, **fake_gh(tmp_path, delay=1.0)}
    ps = [subprocess.Popen([sys.executable, str(ENTRY), SCRIPT_ADD_TARGET, "retry"], stdout=subprocess.PIPE, text=True, env=env, cwd=tmp_path)
          for _ in range(2)]
    for p in ps:
        p.communicate(timeout=60)
        assert p.returncode == 0
    assert creates(tmp_path) == 1


@POSIX_ONLY
def test_held_stays_untriaged(tmp_path):
    pending()
    (home() / "feedback-filing.json").write_text(json.dumps({"aaaaaaaaaaaa": {"status": "held", "why": "x"}}), encoding="utf-8")
    env = fake_gh(tmp_path)
    assert run_add_target("retry", env=env, cwd=tmp_path).stdout == ""
    assert creates(tmp_path) == 0
    (tmp_path / "i.json").write_text("[]")
    r = run_add_target("triage", "--repo", "o/max-core", "--issues", str(tmp_path / "i.json"), cwd=tmp_path)
    assert "plan skips neon" in r.stdout
    other = run_add_target("triage", "--repo", "o/superlite", "--issues", str(tmp_path / "i.json"), cwd=tmp_path)
    assert "held for o/max-core: 1 entries" in other.stdout


@POSIX_ONLY
def test_targets_lists_default(tmp_path):
    targets_file()
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")})
    subprocess.run(["git", "remote", "add", "origin", "https://github.com/o/superlite.git"], cwd=tmp_path,
                   env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")})
    out = run_add_target("targets", cwd=tmp_path).stdout.splitlines()
    assert out[0].startswith("superlite ") and out[0].endswith("(default)")
    assert "max-core o/max-core" in out


@POSIX_ONLY
def test_auto_stays_inbox(tmp_path, monkeypatch):
    env = fake_gh(tmp_path)
    monkeypatch.setenv("PATH", env["PATH"])
    monkeypatch.setenv("SUPERLITE_FEEDBACK_FILING", "on")
    assert feedback.add_auto("run_tests", "no-result", "tests/x.py", "1.5.6") is True
    assert not (tmp_path / "gh.log").exists()


@POSIX_ONLY
def test_add_with_held_lock_stays_offline(tmp_path, monkeypatch, capsys):
    import fcntl
    targets_file()
    monkeypatch.setenv("SUPERLITE_FEEDBACK_FILING", "on")
    monkeypatch.setattr(feedback, "LOCK_WAIT", 0.2)
    with open(home() / "feedback-filing.lock", "ab+") as held:
        fcntl.flock(held.fileno(), fcntl.LOCK_EX)
        assert feedback.main(["add", "--target", "max-core", "x y z"]) == 0
    out = capsys.readouterr().out
    [e] = [json.loads(x) for x in (home() / "feedback.jsonl").read_text().splitlines()]
    assert out == (f"feedback kept offline: another filing runs; the next sl feedback add or session end retries it ({e['id']})\n")
    assert (home() / "feedback-pending").exists() and not (home() / "feedback-filing.json").exists()


@POSIX_ONLY
def test_older_entries_retry_with_lost_response_check(tmp_path, monkeypatch):
    from superlite.feedback import github as feedback_github
    targets_file()
    pending()
    monkeypatch.setenv("SUPERLITE_FEEDBACK_FILING", "on")
    seen = {}

    def fake(entry, repo, prefix="", retry=False):
        seen[entry["id"]] = retry
        return feedback_github.Filing("filed", "https://github.com/o/max-core/issues/1")

    monkeypatch.setattr(feedback_github, "file_entry", fake)
    assert feedback.main(["add", "--target", "max-core", "another thing entirely"]) == 0
    assert seen.pop("aaaaaaaaaaaa") is True
    assert list(seen.values()) == [False]


@POSIX_ONLY
def test_gh_failure_stops_the_repo_in_one_run(tmp_path):
    targets_file()
    pending("aaaaaaaaaaaa")
    pending("bbbbbbbbbbbb")
    r = run_add_target("add", "--target", "max-core", "third entry here", env=fake_gh(tmp_path, fail=True), cwd=tmp_path)
    assert r.returncode == 0
    assert (tmp_path / "gh.log").read_text().splitlines() == ["issue list"]
    assert not (home() / "feedback-filing.json").exists() or len(json.loads((home() / "feedback-filing.json").read_text())) == 1
    assert len(feedback.pending_entries()) == 3


@POSIX_ONLY
def test_gh_failure_stops_the_repo_in_retry(tmp_path):
    pending("aaaaaaaaaaaa")
    pending("bbbbbbbbbbbb")
    run_add_target("retry", env=fake_gh(tmp_path, fail=True), cwd=tmp_path)
    assert (tmp_path / "gh.log").read_text().splitlines() == ["issue list"]


@POSIX_ONLY
def test_target_key_is_stored_and_prefixes_the_title(tmp_path, monkeypatch):
    from superlite.feedback import github as feedback_github
    targets_file()
    monkeypatch.setenv("SUPERLITE_FEEDBACK_FILING", "on")
    seen = {}

    def fake(entry, repo, prefix="", retry=False):
        seen.update(repo=repo, prefix=prefix)
        return feedback_github.Filing("filed", "https://github.com/o/max-core/issues/1")

    monkeypatch.setattr(feedback_github, "file_entry", fake)
    assert feedback.main(["add", "--target", "council", "plan skips neon"]) == 0
    assert seen == {"repo": "o/max-core", "prefix": "council"}
    [e] = [json.loads(x) for x in (home() / "feedback.jsonl").read_text().splitlines()]
    assert e["file_target"] == "council" and e["file_repo"] == "o/max-core"


@POSIX_ONLY
def test_add_holds_the_filing_lock_across_marker_and_append(tmp_path, monkeypatch):
    import fcntl
    from superlite.feedback import github as feedback_github
    targets_file()
    monkeypatch.setenv("SUPERLITE_FEEDBACK_FILING", "on")
    held = {}
    real = feedback.append

    def spy(path, entries):
        with open(home() / "feedback-filing.lock", "ab+") as other:
            try:
                fcntl.flock(other.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                held["append"] = False
            except OSError:
                held["append"] = True
        held["marker"] = (home() / "feedback-pending").exists()
        real(path, entries)

    monkeypatch.setattr(feedback, "append", spy)
    monkeypatch.setattr(feedback_github, "file_entry", lambda *a, **k: feedback_github.Filing("filed", "https://github.com/o/max-core/issues/1"))
    assert feedback.main(["add", "--target", "max-core", "x y z"]) == 0
    assert held == {"append": True, "marker": True}


@POSIX_ONLY
def test_timed_out_add_rewrites_the_marker_after_the_append(tmp_path, monkeypatch, capsys):
    import fcntl
    targets_file()
    monkeypatch.setenv("SUPERLITE_FEEDBACK_FILING", "on")
    monkeypatch.setattr(feedback, "LOCK_WAIT", 0.1)
    real = feedback.append

    def spy(path, entries):  # a retry empties the queue and removes the marker just before the append
        (home() / "feedback-pending").unlink(missing_ok=True)
        real(path, entries)

    monkeypatch.setattr(feedback, "append", spy)
    with open(home() / "feedback-filing.lock", "ab+") as held:
        fcntl.flock(held.fileno(), fcntl.LOCK_EX)
        assert feedback.main(["add", "--target", "max-core", "x y z"]) == 0
    assert (home() / "feedback-pending").exists() and len(feedback.pending_entries()) == 1
    assert not (home() / "feedback-filing.json").exists()


@POSIX_ONLY
def test_retry_restores_the_marker_when_an_add_lands_after_its_check(tmp_path, monkeypatch):
    targets_file()
    real = feedback.pending_entries
    calls = []

    def racing():
        got = real()
        calls.append(len(got))
        if len(calls) == 1:  # an add that timed out appends and writes its marker after the retry's check
            pending()
            (home() / "feedback-pending").write_text("1\n", encoding="utf-8")
        return got

    monkeypatch.setattr(feedback, "pending_entries", racing)
    feedback.sync_marker()
    assert calls[0] == 0 and (home() / "feedback-pending").exists()


@POSIX_ONLY
def test_path_routed_report_files_under_the_target_name(tmp_path, monkeypatch):
    from superlite.feedback import github as feedback_github
    (home() / "feedback-targets.json").write_text(json.dumps({"targets": {"max-core": {
        "repo": "o/max-core", "paths": [str(tmp_path / "proj" / "*")]}}}), encoding="utf-8")
    monkeypatch.setenv("SUPERLITE_FEEDBACK_FILING", "on")
    seen = {}

    def fake(entry, repo, prefix="", retry=False):
        seen.update(repo=repo, prefix=prefix)
        return feedback_github.Filing("filed", "https://github.com/o/max-core/issues/1")

    monkeypatch.setattr(feedback_github, "file_entry", fake)
    assert feedback.main(["add", "--target", str(tmp_path / "proj" / "sub"), "plan skips neon"]) == 0
    assert seen == {"repo": "o/max-core", "prefix": "max-core"}
    [e] = [json.loads(x) for x in (home() / "feedback.jsonl").read_text().splitlines()]
    assert e["file_target"] == "max-core" and str(tmp_path) not in json.dumps(e["file_target"])


def _locked(name):
    import fcntl
    with open(home() / name, "ab+") as other:
        try:
            fcntl.flock(other.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return False
        except OSError:
            return True


@POSIX_ONLY
def test_queue_lock_wraps_the_append_but_not_the_gh_call(tmp_path, monkeypatch):
    from superlite.feedback import github as feedback_github
    targets_file()
    monkeypatch.setenv("SUPERLITE_FEEDBACK_FILING", "on")
    seen = {}
    real = feedback.append

    def spy(path, entries):
        seen["append"] = (_locked("feedback-queue.lock"), _locked("feedback-filing.lock"))
        real(path, entries)

    def fake(entry, repo, prefix="", retry=False):
        seen["gh"] = _locked("feedback-queue.lock")
        return feedback_github.Filing("filed", "https://github.com/o/max-core/issues/1")

    monkeypatch.setattr(feedback, "append", spy)
    monkeypatch.setattr(feedback_github, "file_entry", fake)
    assert feedback.main(["add", "--target", "max-core", "x y z"]) == 0
    assert seen == {"append": (True, True), "gh": False}


@POSIX_ONLY
def test_timed_out_add_takes_only_the_queue_lock(tmp_path, monkeypatch):
    import fcntl
    targets_file()
    monkeypatch.setenv("SUPERLITE_FEEDBACK_FILING", "on")
    monkeypatch.setattr(feedback, "LOCK_WAIT", 0.1)
    seen = {}
    real = feedback.append

    def spy(path, entries):
        seen["queue"] = _locked("feedback-queue.lock")
        real(path, entries)

    monkeypatch.setattr(feedback, "append", spy)
    with open(home() / "feedback-filing.lock", "ab+") as held:
        fcntl.flock(held.fileno(), fcntl.LOCK_EX)
        assert feedback.main(["add", "--target", "max-core", "x y z"]) == 0
    assert seen == {"queue": True} and len(feedback.pending_entries()) == 1 and not _locked("feedback-queue.lock")


@POSIX_ONLY
def test_retry_checks_the_queue_under_the_queue_lock(tmp_path, monkeypatch):
    seen = []
    real = feedback.pending_entries

    def spy():
        seen.append(_locked("feedback-queue.lock"))
        return real()

    monkeypatch.setattr(feedback, "pending_entries", spy)
    assert feedback.retry_pending(quiet=True) == 0
    assert seen == [False, True, True]  # the loop's read is unlocked, the marker check and its re-read are not


@POSIX_ONLY
def test_path_shaped_command_alias_files_under_the_target_name(tmp_path, monkeypatch):
    from superlite.feedback import github as feedback_github
    (home() / "feedback-targets.json").write_text(json.dumps({"targets": {"max-core": {
        "repo": "o/max-core", "commands": ["./tools/council"]}}}), encoding="utf-8")
    monkeypatch.setenv("SUPERLITE_FEEDBACK_FILING", "on")
    seen = {}

    def fake(entry, repo, prefix="", retry=False):
        seen["prefix"] = prefix
        return feedback_github.Filing("filed", "https://github.com/o/max-core/issues/1")

    monkeypatch.setattr(feedback_github, "file_entry", fake)
    assert feedback.main(["add", "--target", "./tools/council", "plan skips neon"]) == 0
    assert seen == {"prefix": "max-core"}


@POSIX_ONLY
def test_installed_plugin_default_repo_from_package_json(tmp_path, monkeypatch):
    plugin = tmp_path / "plugin"
    plugin.mkdir()
    (plugin / "package.json").write_text(json.dumps(
        {"version": "1", "repository": {"type": "git", "url": "git+https://github.com/maxboettinger/superlite.git"}}), encoding="utf-8")
    monkeypatch.setattr(feedback, "PLUGIN_ROOT", plugin)
    assert feedback.default_repo() == "maxboettinger/superlite"
    monkeypatch.setenv("PATH", fake_gh(tmp_path)["PATH"])
    monkeypatch.setenv("SUPERLITE_FEEDBACK_FILING", "on")
    assert feedback.main(["add", "plan skips neon"]) == 0
    assert creates(tmp_path) == 1
    [e] = [json.loads(x) for x in (home() / "feedback.jsonl").read_text().splitlines()]
    assert e["file_repo"] == "maxboettinger/superlite"


@POSIX_ONLY
def test_unreadable_targets_file_keeps_entry_local(tmp_path, monkeypatch, capsys):
    (home() / "feedback-targets.json").write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(feedback, "default_repo", lambda: "o/superlite")
    monkeypatch.setenv("PATH", fake_gh(tmp_path)["PATH"])
    monkeypatch.setenv("SUPERLITE_FEEDBACK_FILING", "on")
    assert feedback.main(["add", "plan skips neon"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("feedback kept offline: ") and "feedback-targets.json" in out and "not valid JSON" in out
    assert not (tmp_path / "gh.log").exists() and not (home() / "feedback-pending").exists()
    [e] = [json.loads(x) for x in (home() / "feedback.jsonl").read_text().splitlines()]
    assert "file_repo" not in e


def comment_gh(tmp_path):
    """A `gh` whose first `issue comment` stores the comment but exits 1 (a lost response); `api` lists stored comments;
    the search listings stay empty (an index that lags)."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    gh.write_text("#!/usr/bin/env python3\n"
                  "import json, sys\n"
                  "a = sys.argv[1:]\n"
                  f"open({str(tmp_path / 'gh.log')!r}, 'a').write(' '.join(a[:2]) + '\\n')\n"
                  f"store = {str(tmp_path / 'comments.jsonl')!r}\n"
                  "if a[:2] == ['repo', 'view']:\n    print('PRIVATE')\n"
                  "elif a[:2] == ['issue', 'list']:\n"
                  "    print('[]' if '--search' in a else json.dumps([{'number': 7, 'title': 'plan skips neon', 'url': 'https://github.com/o/max-core/issues/7', 'body': '', 'comments': []}]))\n"
                  "elif a[:2] == ['issue', 'comment']:\n"
                  "    open(store, 'a').write(json.dumps(sys.stdin.read()) + '\\n')\n"
                  "    print('gh: lost', file=sys.stderr); sys.exit(1)\n"
                  "elif a[0] == 'api':\n"
                  "    print(open(store).read(), end='')\n", encoding="utf-8")
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    return {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "SUPERLITE_FEEDBACK_FILING": "on"}


@POSIX_ONLY
def test_lost_comment_response_retry_posts_nothing_new(tmp_path):
    targets_file()
    env = comment_gh(tmp_path)
    r = run_add_target("add", "--target", "max-core", "plan skips neon", env=env, cwd=tmp_path)
    assert r.returncode == 0 and "feedback kept offline: " in r.stdout
    eid = r.stdout.rsplit("(", 1)[1].split(")")[0]
    state = json.loads((home() / "feedback-filing.json").read_text())[eid]
    assert state["status"] == "posting" and state["issue"] == 7
    r = run_add_target("retry", env=env, cwd=tmp_path)
    assert r.returncode == 0 and "feedback commented: " in r.stdout
    assert (tmp_path / "gh.log").read_text().splitlines().count("issue comment") == 1
    assert json.loads((home() / "feedback-filing.json").read_text())[eid]["status"] == "commented"


@POSIX_ONLY
def test_add_redacts_a_quoted_env_secret_that_crosses_the_text_limit(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_FEEDBACK_FILING", "off")
    raw = "a" * 470 + ' GITHUB_TOKEN="' + "s3cretvalue " * 6 + 'tailword"'  # the closing quote lies past MAX_TEXT
    assert feedback.main(["add", raw]) == 0
    [e] = [json.loads(x) for x in (home() / "feedback.jsonl").read_text().splitlines()]
    assert "s3cret" not in e["text"] and "tailword" not in e["text"] and "GITHUB_TOKEN=<secret>" in e["text"]


@POSIX_ONLY
@pytest.mark.parametrize(("key", "config"), [("tools/council", {"commands": ["tools/council"]}), ("tools/council", {"paths": ["tools/*"]}),
                                             (".toolrc", {"commands": [".toolrc"]})])
def test_relative_path_key_files_under_the_target_name(tmp_path, monkeypatch, key, config):
    from superlite.feedback import github as feedback_github
    (home() / "feedback-targets.json").write_text(
        json.dumps({"targets": {"max-core": {"repo": "o/max-core", **config}}}), encoding="utf-8")
    monkeypatch.setenv("SUPERLITE_FEEDBACK_FILING", "on")
    seen = {}

    def fake(entry, repo, prefix="", retry=False):
        seen["prefix"] = prefix
        return feedback_github.Filing("filed", "https://github.com/o/max-core/issues/1")

    monkeypatch.setattr(feedback_github, "file_entry", fake)
    assert feedback.main(["add", "--target", key, "plan skips neon"]) == 0
    assert seen == {"prefix": "max-core"}
    [e] = [json.loads(x) for x in (home() / "feedback.jsonl").read_text().splitlines()]
    assert e["file_target"] == "max-core"


@POSIX_ONLY
def test_unreadable_targets_file_with_explicit_target_saves_locally(tmp_path, monkeypatch, capsys):
    (home() / "feedback-targets.json").write_text("{not json", encoding="utf-8")
    monkeypatch.setenv("PATH", fake_gh(tmp_path)["PATH"])
    monkeypatch.setenv("SUPERLITE_FEEDBACK_FILING", "on")
    assert feedback.main(["add", "--target", "council", "plan skips neon"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("feedback kept offline: ") and "feedback-targets.json" in out and "not valid JSON" in out
    assert not (tmp_path / "gh.log").exists() and not (home() / "feedback-pending").exists()
    [e] = [json.loads(x) for x in (home() / "feedback.jsonl").read_text().splitlines()]
    assert "file_repo" not in e and e["file_target"] == "council" and feedback.pending_entries() == []
    (tmp_path / "i.json").write_text("[]", encoding="utf-8")
    assert feedback.main(["triage", "--repo", "o/superlite", "--issues", str(tmp_path / "i.json")]) == 0
    out = capsys.readouterr().out
    assert "held for target council: 1 entries" in out and "## 1." not in out and e["id"] in out


# --- feedback_auto --------------------------------------------------------------------------------------------------
# Auto feedback (#140) and triage over closed issues (#182): `feedback.add_auto` logs a scrubbed entry of kind `auto`;
# triage lists an auto group only from two entries on (signature = tool + reason, the target left out), and matches entry
# ids against recently closed issues as well as open ones.

def run_auto(*args, cwd=None, env=None):
    e = dict(os.environ)
    e.update(env or {})
    return subprocess.run([sys.executable, str(ENTRY), SCRIPT_ADD_TARGET, *args], capture_output=True, text=True, cwd=cwd, env=e)


def entries_auto():
    f = Path(os.environ["SUPERLITE_HOME"]) / "feedback.jsonl"
    return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()]


def triage_auto(tmp_path, issues=()):
    f = tmp_path / "issues.json"
    f.write_text(json.dumps(list(issues)), encoding="utf-8")
    r = run_auto("triage", "--issues", str(f), cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    return r.stdout


def put(eid, text, kind="bug", date="2026-11-01T10:00:00Z"):
    """An entry written straight into the inbox, as another host's would be."""
    f = Path(os.environ["SUPERLITE_HOME"]) / "feedback.jsonl"
    f.parent.mkdir(parents=True, exist_ok=True)
    row = {"v": 1, "id": eid, "date": date, "host": "h", "kind": kind, "text": text, "version": "1.5.6",
           "harness": "claude-code", "project": "p", "session": "", "plan": ""}
    with open(f, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row) + "\n")


def day(offset):
    """UTC date `offset` days ago, ISO."""
    return time.strftime("%Y-%m-%d", time.gmtime(time.time() - offset * 86400))


def fake_gh_auto(tmp_path, closed, opened=()):
    """A `gh` on PATH answering `issue list`: `--state open` -> opened; `--state closed --search closed:>=D` -> the closed
    issues whose closedAt date is >= D (as the real search does). Every call's arguments land in gh.log."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    data = tmp_path / "gh-data.json"
    data.write_text(json.dumps({"open": list(opened), "closed": list(closed)}), encoding="utf-8")
    gh = bin_dir / "gh"
    gh.write_text("#!/usr/bin/env python3\n"
                  "import json, sys\n"
                  f"open({str(tmp_path / 'gh.log')!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
                  f"d = json.load(open({str(data)!r}))\n"
                  "a = sys.argv[1:]\n"
                  "state = a[a.index('--state') + 1]\n"
                  "if state == 'open':\n"
                  "    out = d['open']\n"
                  "else:\n"
                  "    since = a[a.index('--search') + 1].split('>=')[1]\n"
                  "    out = [i for i in d['closed'] if i['closedAt'][:10] >= since]\n"
                  "print(json.dumps([{k: v for k, v in i.items() if k != 'closedAt'} for i in out]))\n", encoding="utf-8")
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    return {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}


def test_add_auto_scrubs():
    assert feedback.add_auto("block-coordinator-edits", "rule-block for max@example.com", "/Users/x/p/src/a.py", "1.5.6") is True
    [e] = entries_auto()
    assert e["kind"] == "auto" and e["version"] == "1.5.6"
    assert e["target"] == "~/p/src/a.py" and "<email>" in e["reason"]
    assert "~/p/src/a.py" in e["text"] and "<email>" in e["text"] and "max@example.com" not in e["text"]
    assert "/Users/x" not in json.dumps(e) and "max@example.com" not in json.dumps(e)
    assert e["tool"] == "block-coordinator-edits" and e["id"] and e["host"]


def test_add_auto_twice_gives_two_entries(tmp_path):
    assert feedback.add_auto("block-coordinator-edits", "rule-block", "src/a.py", "1.5.6") is True
    assert feedback.add_auto("block-coordinator-edits", "rule-block", "src/a.py", "1.5.6") is True
    first, second = entries_auto()
    assert first["id"] != second["id"]


def test_add_auto_refuses_an_empty_tool_and_survives_an_unwritable_inbox(tmp_path, monkeypatch):
    assert feedback.add_auto("", "rule-block", "src/a.py", "1.5.6") is False
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setenv("SUPERLITE_HOME", str(blocker / "home"))  # a folder under a file cannot be made
    assert feedback.add_auto("run_tests", "no-result", "tests/x.py", "1.5.6") is False


def test_auto_groups_need_two(tmp_path):
    feedback.add_auto("block-coordinator-edits", "rule-block", "src/a.py", "1.5.6")
    put("aaaaaaaaaaaa", "probe run hangs on windows")  # a plain group of one is listed as before
    out = triage_auto(tmp_path)
    assert "2 untriaged entries, 1 groups" in out
    assert "probe run hangs on windows" in out and "block-coordinator-edits" not in out
    feedback.add_auto("block-coordinator-edits", "rule-block", "src/b.py", "1.5.6")  # same tool and reason, another target
    feedback.add_auto("run_tests", "no-result", "tests/t.py", "1.5.6")  # a different signature stays a single
    out = triage_auto(tmp_path)
    assert "4 untriaged entries, 2 groups" in out
    assert "×2 auto: block-coordinator-edits rule-block" in out
    assert "run_tests" not in out
    assert out.count("block-coordinator-edits") >= 1 and "src/b.py" in out


def test_auto_signature_leaves_the_target_out():
    a = {"kind": "auto", "tool": "t", "reason": "r", "target": "x"}
    b = {"kind": "auto", "tool": "t", "reason": "r", "target": "y"}
    c = {"kind": "auto", "tool": "t", "reason": "r2", "target": "x"}
    assert feedback.auto_sig(a) == feedback.auto_sig(b) != feedback.auto_sig(c)
    assert feedback.auto_sig({"kind": "bug", "tool": "t", "reason": "r"}) is None
    assert feedback.auto_sig({"kind": "auto", "text": "no fields"}) is None


@POSIX_ONLY
def test_triage_marks_closed_issue(tmp_path):
    put("abc123def456", "probe run hangs on windows")
    put("fff000fff000", "stale lock problem again here")
    env = fake_gh_auto(tmp_path, closed=[
        {"number": 77, "title": "probe hangs", "body": "", "comments": [{"body": "Feedback entry: abc123def456"}], "closedAt": day(3) + "T08:00:00Z"},
        {"number": 12, "title": "stale lock", "body": "Feedback entry: fff000fff000", "comments": [], "closedAt": day(40) + "T08:00:00Z"}])
    r = run_auto("triage", "--repo", "o/r", cwd=tmp_path, env=env)
    assert r.returncode == 0, r.stderr
    assert "## filed: #77" in r.stdout and "- ids: abc123def456" in r.stdout
    assert "sl feedback mark abc123def456 --repo o/r`" in r.stdout  # the filed entry alone is offered for marking
    assert "#12" not in r.stdout  # closed 40 days ago: not fetched, so its entry stays a new group
    assert "- ids: fff000fff000" in r.stdout and "none (new)" in r.stdout
    calls = (tmp_path / "gh.log").read_text(encoding="utf-8").splitlines()
    closed = [c for c in calls if "--state closed" in c]
    assert len(closed) == 1 and f"closed:>={day(30)}" in closed[0] and "number,title,body,comments" in closed[0]


@POSIX_ONLY
def test_triage_open_and_closed_issues_both_name_entries(tmp_path):
    put("aaaaaaaaaaaa", "probe run hangs on windows")
    put("bbbbbbbbbbbb", "totally different stale lock problem")
    env = fake_gh_auto(tmp_path, opened=[{"number": 5, "title": "x", "body": "cites aaaaaaaaaaaa", "comments": []}],
                  closed=[{"number": 6, "title": "y", "body": "", "comments": [{"body": "bbbbbbbbbbbb"}], "closedAt": day(1) + "T00:00:00Z"}])
    r = run_auto("triage", "--repo", "o/r", cwd=tmp_path, env=env)
    assert r.returncode == 0, r.stderr
    assert "## filed: #5" in r.stdout and "## filed: #6" in r.stdout and "2 groups" in r.stdout
    assert "sl feedback mark aaaaaaaaaaaa bbbbbbbbbbbb --repo o/r`" in r.stdout


@POSIX_ONLY
def test_closed_issue_failure_keeps_the_open_result(tmp_path):
    put("aaaaaaaaaaaa", "probe run hangs on windows")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text("#!/bin/sh\ncase \"$*\" in *closed*) echo 'gh: rate limit' >&2; exit 1;; esac\n"
                  "echo '[{\"number\": 5, \"title\": \"x\", \"body\": \"cites aaaaaaaaaaaa\", \"comments\": []}]'\n", encoding="utf-8")
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    r = run_auto("triage", "--repo", "o/r", cwd=tmp_path, env={"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"})
    assert r.returncode == 0, r.stderr
    assert "## filed: #5" in r.stdout
    assert "closed issues not matched" in r.stderr


def test_triage_issues_file_is_not_extended_by_gh(tmp_path):
    put("aaaaaaaaaaaa", "probe run hangs on windows")
    out = triage_auto(tmp_path, issues=[{"number": 3, "title": "x", "body": "aaaaaaaaaaaa"}])
    assert "## filed: #3" in out


# --- feedback_file --------------------------------------------------------------------------------------------------

@pytest.fixture
def _home_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))


def run_file(*args, cwd=None, stdin=None):
    return subprocess.run([sys.executable, str(ENTRY), SCRIPT, *args],
                          capture_output=True, text=True, cwd=cwd, input=stdin,
                          env=dict(os.environ))


def entries_file(home: Path):
    return [json.loads(x) for x in (home / "feedback.jsonl").read_text(encoding="utf-8").splitlines()]


@pytest.mark.usefixtures("_home_in_tmp")
def test_add_from_file(tmp_path):
    (tmp_path / "note.txt").write_text("slow lint", encoding="utf-8")
    r = run_file("add", "--file", "note.txt", cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    [e] = entries_file(tmp_path)
    assert e["text"] == "slow lint"


@pytest.mark.usefixtures("_home_in_tmp")
def test_add_from_stdin(tmp_path):
    r = run_file("add", "--file", "-", cwd=tmp_path, stdin="slow lint")
    assert r.returncode == 0, r.stderr
    [e] = entries_file(tmp_path)
    assert e["text"] == "slow lint"


@pytest.mark.usefixtures("_home_in_tmp")
def test_add_text_still_works(tmp_path):
    r = run_file("add", "slow lint", cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    [e] = entries_file(tmp_path)
    assert e["text"] == "slow lint"


@pytest.mark.usefixtures("_home_in_tmp")
def test_add_both_refused(tmp_path):
    (tmp_path / "note.txt").write_text("slow lint", encoding="utf-8")
    r = run_file("add", "x", "--file", "note.txt", cwd=tmp_path)
    assert r.returncode == 2
    assert "give the text or --file, not both" in r.stderr


@pytest.mark.usefixtures("_home_in_tmp")
def test_add_neither_refused(tmp_path):
    r = run_file("add", cwd=tmp_path)
    assert r.returncode == 2
    assert "feedback text is empty" in r.stderr


@pytest.mark.usefixtures("_home_in_tmp")
def test_add_empty_stdin_refused(tmp_path):
    r = run_file("add", "--file", "-", cwd=tmp_path, stdin="")
    assert r.returncode == 2
    assert "feedback text is empty" in r.stderr


@pytest.mark.usefixtures("_home_in_tmp")
def test_add_directory_refused(tmp_path):
    (tmp_path / "d").mkdir()
    r = run_file("add", "--file", "d", cwd=tmp_path)
    assert r.returncode == 2
    assert "cannot read d" in r.stderr


@pytest.mark.usefixtures("_home_in_tmp")
def test_add_undecodable_file_refused(tmp_path):
    (tmp_path / "b.bin").write_bytes(b"\xff\xfe\x00bad\x80")
    r = run_file("add", "--file", "b.bin", cwd=tmp_path)
    assert r.returncode == 2
    assert "cannot read b.bin" in r.stderr


@pytest.mark.usefixtures("_home_in_tmp")
def test_add_file_text_is_scrubbed(tmp_path):
    (tmp_path / "n.txt").write_text("failed in /Users/alice/x/a.py\ntoken ghp_abcdefghijklmnop1234", encoding="utf-8")
    assert run_file("add", "--file", "n.txt", cwd=tmp_path).returncode == 0
    [e] = entries_file(tmp_path)
    assert "alice" not in e["text"] and "ghp_" not in e["text"] and "<secret>" in e["text"]


@pytest.mark.usefixtures("_home_in_tmp")
def test_add_missing_file(tmp_path):
    r = run_file("add", "--file", "nope.txt", cwd=tmp_path)
    assert r.returncode == 2
    assert "cannot read nope.txt" in r.stderr


# --- feedback_github_1646 -------------------------------------------------------------------------------------------
# GitHub filing of one feedback entry (#1646): comment on a matching open issue, else file a new one; private text is
# held for a public repository; a gh failure or `SUPERLITE_FEEDBACK_FILING=off` leaves the entry pending.

ISSUE = {"number": 7, "title": "fleet wait hangs forever", "url": "https://github.com/o/r/issues/7"}


def entry(text, eid="abc123"):
    return {"v": 1, "id": eid, "kind": "bug", "text": text, "version": "1.5.6", "harness": "claude-code",
            "host": "h", "project": "p"}


def fake_gh_github(tmp_path, monkeypatch, issues=(), visibility="PUBLIC", list_exit=0):
    """A `gh` on PATH; every call's arguments (and stdin after `|`) land in gh.log."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text("#!/usr/bin/env python3\n"
                  "import sys\n"
                  "a = sys.argv[1:]\n"
                  f"open({str(tmp_path / 'gh.log')!r}, 'a').write(' '.join(a) + '\\n')\n"
                  "if a[:2] == ['repo', 'view']:\n"
                  f"    print({visibility!r})\n"
                  "elif a[:2] == ['issue', 'list']:\n"
                  f"    if {list_exit}:\n"
                  "        sys.stderr.write('boom\\nrate limited\\n'); sys.exit(1)\n"
                  f"    print({json.dumps(list(issues))!r})\n"
                  "elif a[:2] == ['issue', 'create']:\n"
                  f"    open({str(tmp_path / 'gh.in')!r}, 'a').write(sys.stdin.read())\n"
                  "    print('https://github.com/o/r/issues/99')\n", encoding="utf-8")
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("SUPERLITE_FEEDBACK_FILING", "on")
    return tmp_path / "gh.log"


def calls(log):
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def test_title_first_sentence():
    assert feedback_github.issue_title("sl fleet wait hangs. It never returns") == "sl fleet wait hangs"


def test_title_prefix():
    assert feedback_github.issue_title("plan skips neon", "council") == "council: plan skips neon"


def test_title_cut():
    t = feedback_github.issue_title("word " * 40)
    assert 0 < len(t) <= 80 and not t.endswith(" ") and set(t.split()) == {"word"}


def test_body_carries_id():
    lines = feedback_github.issue_body(entry("it hangs")).splitlines()
    assert lines[-1] == "Feedback ids: abc123"
    assert "Kind: bug · version 1.5.6 · harness claude-code" in lines
    assert lines[0] == "it hangs"


@POSIX_ONLY
def test_match_comments(tmp_path, monkeypatch):
    log = fake_gh_github(tmp_path, monkeypatch, [ISSUE])
    r = feedback_github.file_entry(entry("fleet wait hangs after a worker dies"), "o/r")
    assert r == feedback_github.Filing("commented", "https://github.com/o/r/issues/7")
    assert "issue comment 7 --repo o/r --body-file -" in calls(log)


@POSIX_ONLY
def test_no_match_files_new(tmp_path, monkeypatch):
    log = fake_gh_github(tmp_path, monkeypatch, [ISSUE])
    text = "plan skips neon checks"
    r = feedback_github.file_entry(entry(text), "o/r")
    assert r == feedback_github.Filing("filed", "https://github.com/o/r/issues/99")
    assert f"issue create --repo o/r --title {feedback_github.issue_title(text)} --body-file -" in calls(log)


@POSIX_ONLY
def test_private_text_public_repo_held(tmp_path, monkeypatch):
    log = fake_gh_github(tmp_path, monkeypatch, [])
    home = tmp_path / "home"
    home.mkdir()
    row = dict(entry("x"), project="secretproj")
    (home / "feedback.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    r = feedback_github.file_entry(entry("the secretproj build hangs"), "o/r")
    assert r.status == "held" and r.why and "secretproj" not in r.why
    assert not any("issue create" in c or "issue comment" in c for c in calls(log))


@POSIX_ONLY
def test_private_text_unknown_visibility_stays_pending(tmp_path, monkeypatch):
    log = fake_gh_github(tmp_path, monkeypatch, [], visibility="")
    gh = tmp_path / "bin" / "gh"
    gh.write_text(gh.read_text(encoding="utf-8").replace("if a[:2] == ['repo', 'view']:", "if a[:2] == ['repo', 'view']:\n    sys.exit(1)\nelif False:"), encoding="utf-8")
    home = tmp_path / "home"
    home.mkdir()
    (home / "feedback.jsonl").write_text(json.dumps(dict(entry("x"), project="secretproj")) + "\n", encoding="utf-8")
    r = feedback_github.file_entry(entry("the secretproj build hangs"), "o/r")
    assert r.status == "pending" and r.why == "visibility of o/r unknown"
    assert not any("issue create" in c or "issue comment" in c for c in calls(log))


@POSIX_ONLY
def test_private_text_private_repo_files(tmp_path, monkeypatch):
    fake_gh_github(tmp_path, monkeypatch, [], visibility="PRIVATE")
    home = tmp_path / "home"
    home.mkdir()
    (home / "feedback.jsonl").write_text(json.dumps(dict(entry("x"), project="secretproj")) + "\n", encoding="utf-8")
    assert feedback_github.file_entry(entry("the secretproj build hangs"), "o/r").status == "filed"


@POSIX_ONLY
def test_gh_failure_pending(tmp_path, monkeypatch):
    fake_gh_github(tmp_path, monkeypatch, list_exit=1)
    assert feedback_github.file_entry(entry("plan skips neon"), "o/r") == feedback_github.Filing("pending", why="rate limited")


@POSIX_ONLY
def test_filing_off(tmp_path, monkeypatch):
    log = fake_gh_github(tmp_path, monkeypatch, [ISSUE])
    monkeypatch.setenv("SUPERLITE_FEEDBACK_FILING", "off")
    r = feedback_github.file_entry(entry("fleet wait hangs after a worker dies"), "o/r")
    assert r == feedback_github.Filing("pending", why="filing off (SUPERLITE_FEEDBACK_FILING=off)")
    assert calls(log) == []


def test_private_names_hosts_false(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))
    (tmp_path / "feedback-hosts").write_text("me@remotebox.example.org\n", encoding="utf-8")
    monkeypatch.setattr(feedback_privacy.store, "remote_read",
                        lambda h: (_ for _ in ()).throw(AssertionError("ssh")))
    names, hosts = feedback_privacy.private_names("o/r", hosts=False)
    assert "remotebox.example.org" in hosts and "remotebox" in hosts


def test_local_names_keep_listed_hosts(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))
    (tmp_path / "feedback-hosts").write_text("me@remotebox.example.org\n", encoding="utf-8")
    monkeypatch.setattr(feedback_privacy.store, "remote_read",
                        lambda h: (_ for _ in ()).throw(AssertionError("ssh")))
    names = feedback_github.local_names("o/r")
    assert "remotebox.example.org" in names and "remotebox" in names


@POSIX_ONLY
def test_secret_variable_never_reaches_gh(tmp_path, monkeypatch):
    fake_gh_github(tmp_path, monkeypatch, [])
    r = feedback_github.file_entry(entry("deploy fails with APP_SECRET=hunter2zz set"), "o/r")
    assert r.status == "filed"
    sent = (tmp_path / "gh.in").read_text(encoding="utf-8") + "\n".join(calls(tmp_path / "gh.log"))
    assert "hunter2zz" not in sent and "APP_SECRET=<secret>" in sent


def with_id(issue, eid="abc123", where="body"):
    if where == "body":
        return dict(issue, body=f"text\n\nFeedback ids: {eid}\n", comments=[])
    return dict(issue, body="", comments=[{"body": f"Feedback ids: {eid}"}])


@POSIX_ONLY
@pytest.mark.parametrize("where", ["body", "comment"])
def test_lost_response_already_filed(tmp_path, monkeypatch, where):
    log = fake_gh_github(tmp_path, monkeypatch, [with_id(ISSUE, where=where)])
    r = feedback_github.file_entry(entry("plan skips neon checks"), "o/r", retry=True)
    assert r == feedback_github.Filing("filed", ISSUE["url"], why="already on GitHub")
    assert not any("issue create" in c or "issue comment" in c for c in calls(log))


@POSIX_ONLY
def test_lost_response_found_even_when_title_matches(tmp_path, monkeypatch):
    log = fake_gh_github(tmp_path, monkeypatch, [with_id(ISSUE)])
    r = feedback_github.file_entry(entry("fleet wait hangs after a worker dies"), "o/r", retry=True)
    assert r.why == "already on GitHub"
    assert not any("issue comment" in c for c in calls(log))


@POSIX_ONLY
def test_retry_checks_closed_issues(tmp_path, monkeypatch):
    log = fake_gh_github(tmp_path, monkeypatch, [with_id(ISSUE)])
    r = feedback_github.file_entry(entry("plan skips neon checks"), "o/r", retry=True)
    assert r.why == "already on GitHub"
    assert any("--state closed" in c and "closed:>=" in c for c in calls(log))
    assert not any("issue create" in c for c in calls(log))


@POSIX_ONLY
def test_no_retry_skips_closed_issues(tmp_path, monkeypatch):
    log = fake_gh_github(tmp_path, monkeypatch, [])
    feedback_github.file_entry(entry("plan skips neon checks"), "o/r")
    assert not any("--state closed" in c for c in calls(log))


def search_gh(tmp_path, monkeypatch, found, search_exit=0):
    """A `gh` whose capped lists are empty; only `--state all --search` returns `found`."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text("#!/usr/bin/env python3\n"
                  "import sys\n"
                  "a = sys.argv[1:]\n"
                  f"open({str(tmp_path / 'gh.log')!r}, 'a').write(' '.join(a) + '\\n')\n"
                  "if a[:2] == ['repo', 'view']:\n"
                  "    print('PUBLIC')\n"
                  "elif a[:2] == ['issue', 'list']:\n"
                  "    if '--search' in a and a[a.index('--state') + 1] == 'all':\n"
                  f"        if {search_exit}:\n"
                  "            sys.stderr.write('search down\\n'); sys.exit(1)\n"
                  f"        print({json.dumps(list(found))!r})\n"
                  "    else:\n"
                  "        print('[]')\n"
                  "elif a[:2] == ['issue', 'create']:\n"
                  "    print('https://github.com/o/r/issues/99')\n", encoding="utf-8")
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("SUPERLITE_FEEDBACK_FILING", "on")
    return tmp_path / "gh.log"


@POSIX_ONLY
def test_retry_search_finds_old_closed_issue(tmp_path, monkeypatch):
    log = search_gh(tmp_path, monkeypatch, [with_id(ISSUE)])
    r = feedback_github.file_entry(entry("plan skips neon checks"), "o/r", retry=True)
    assert r == feedback_github.Filing("filed", ISSUE["url"], why="already on GitHub")
    assert any("--state all" in c and "--search abc123" in c for c in calls(log))
    assert not any("issue create" in c or "issue comment" in c for c in calls(log))


@POSIX_ONLY
def test_retry_search_failure_stays_pending(tmp_path, monkeypatch):
    log = search_gh(tmp_path, monkeypatch, [], search_exit=1)
    r = feedback_github.file_entry(entry("plan skips neon checks"), "o/r", retry=True)
    assert r == feedback_github.Filing("pending", why="search down")
    assert not any("issue create" in c or "issue comment" in c for c in calls(log))


@POSIX_ONLY
def test_title_words_decide_match(tmp_path, monkeypatch):
    log = fake_gh_github(tmp_path, monkeypatch, [dict(ISSUE, title="fleet wait")])
    text = "plan skips neon checks. " + "The fleet wait log shows many other unrelated words here " * 3
    r = feedback_github.file_entry(entry(text), "o/r")
    assert r.status == "filed"
    assert not any("issue comment" in c for c in calls(log))


@POSIX_ONLY
def test_fresh_entry_lists_no_body_or_comments(tmp_path, monkeypatch):
    log = fake_gh_github(tmp_path, monkeypatch, [])
    feedback_github.file_entry(entry("plan skips neon checks"), "o/r")
    lists = [c for c in calls(log) if c.startswith("issue list")]
    assert lists and all("--json number,title,url " in c + " " for c in lists)
    feedback_github.file_entry(entry("plan skips neon checks"), "o/r", retry=True)
    assert any("body,comments" in c for c in calls(log))


@POSIX_ONLY
def test_prefix_is_not_a_shared_word(tmp_path, monkeypatch):
    issue = dict(ISSUE, title="council: fleet wait hangs forever")
    log = fake_gh_github(tmp_path, monkeypatch, [issue])
    r = feedback_github.file_entry(entry("council notes are lost when fleet crashes"), "o/r", prefix="council")
    assert r.status == "filed"
    assert not any("issue comment" in c for c in calls(log))


@POSIX_ONLY
def test_fallback_whole_text_comments(tmp_path, monkeypatch):
    log = fake_gh_github(tmp_path, monkeypatch, [dict(ISSUE, title="Fleet wait hangs")])
    r = feedback_github.file_entry(entry("This broke. Fleet wait hangs after a worker dies."), "o/r")
    assert r.status == "commented"
    assert "issue comment 7 --repo o/r --body-file -" in calls(log)


@POSIX_ONLY
def test_fallback_two_shared_words_files_new(tmp_path, monkeypatch):
    log = fake_gh_github(tmp_path, monkeypatch, [dict(ISSUE, title="Fleet wait hangs")])
    r = feedback_github.file_entry(entry("Plan skips neon checks. The fleet wait log shows many other unrelated words here"), "o/r")
    assert r.status == "filed"
    assert not any("issue comment" in c for c in calls(log))


def paged_gh(tmp_path, monkeypatch, bodies, api_exit=0):
    """A `gh` whose search lists issue 7 with 100 filler comments; `gh api` returns every comment body, one JSON string per line."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    capped = dict(ISSUE, body="", comments=[{"body": "filler"}] * 100)
    gh.write_text("#!/usr/bin/env python3\n"
                  "import sys\n"
                  "a = sys.argv[1:]\n"
                  f"open({str(tmp_path / 'gh.log')!r}, 'a').write(' '.join(a) + '\\n')\n"
                  "if a[:2] == ['repo', 'view']:\n"
                  "    print('PUBLIC')\n"
                  "elif a[:2] == ['issue', 'list']:\n"
                  "    if '--search' in a and a[a.index('--state') + 1] == 'all':\n"
                  f"        print({json.dumps([capped])!r})\n"
                  "    else:\n"
                  "        print('[]')\n"
                  "elif a[0] == 'api':\n"
                  f"    if {api_exit}:\n"
                  "        sys.stderr.write('page 2 down\\n'); sys.exit(1)\n"
                  "    import json\n"
                  f"    for b in {bodies!r}:\n"
                  "        print(json.dumps(b))\n"
                  "elif a[:2] in (['issue', 'create'], ['issue', 'comment']):\n"
                  "    print('https://github.com/o/r/issues/99')\n", encoding="utf-8")
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("SUPERLITE_FEEDBACK_FILING", "on")
    return tmp_path / "gh.log"


@POSIX_ONLY
def test_retry_finds_id_in_comment_150(tmp_path, monkeypatch):
    bodies = ["filler"] * 149 + ["Feedback ids: abc123"]
    log = paged_gh(tmp_path, monkeypatch, bodies)
    r = feedback_github.file_entry(entry("plan skips neon checks"), "o/r", retry=True)
    assert r == feedback_github.Filing("filed", ISSUE["url"], why="already on GitHub")
    assert any(c.startswith("api --paginate repos/o/r/issues/7/comments") for c in calls(log))
    assert not any("issue create" in c or "issue comment" in c for c in calls(log))


@POSIX_ONLY
def test_retry_failed_comment_page_stays_pending(tmp_path, monkeypatch):
    log = paged_gh(tmp_path, monkeypatch, [], api_exit=1)
    r = feedback_github.file_entry(entry("plan skips neon checks"), "o/r", retry=True)
    assert r == feedback_github.Filing("pending", why="page 2 down")
    assert not any("issue create" in c or "issue comment" in c for c in calls(log))


def posting_state(tmp_path):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    (home / "feedback-filing.json").write_text(json.dumps({"abc123": {"status": "posting", "issue": 7}}), encoding="utf-8")


@POSIX_ONLY
def test_posting_state_reads_the_issue_comments_before_any_post(tmp_path, monkeypatch):
    log = paged_gh(tmp_path, monkeypatch, ["filler", "Feedback ids: abc123"])
    posting_state(tmp_path)
    r = feedback_github.file_entry(entry("plan skips neon checks"), "o/r", retry=True)
    assert r == feedback_github.Filing("commented", "https://github.com/o/r/issues/7")
    assert not any("issue create" in c or "issue comment" in c for c in calls(log))


@POSIX_ONLY
def test_posting_state_failed_read_stays_pending(tmp_path, monkeypatch):
    log = paged_gh(tmp_path, monkeypatch, [], api_exit=1)
    posting_state(tmp_path)
    r = feedback_github.file_entry(entry("plan skips neon checks"), "o/r", retry=True)
    assert r == feedback_github.Filing("pending", why="page 2 down")
    assert not any("issue create" in c or "issue comment" in c for c in calls(log))


# --- feedback_reminder_1646 -----------------------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parents[2]
HOOK = hook_argv("feedback-reminder")
SL = ROOT / "skills" / "subagent-driven-development" / "scripts" / "sl"
_GIT_BASH = r"C:\Program Files\Git\bin\bash.exe"
BASH = _GIT_BASH if os.name == "nt" and os.path.exists(_GIT_BASH) else shutil.which("bash")
ENV_DROP = ("SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_ROLE", "SUPERLITE_HARNESS", "CLAUDE_CODE_ENTRYPOINT",
            "T3CODE_THREAD_ID")


def run_reminder(home, payload=None, env=None, raw=None):
    e = {k: v for k, v in os.environ.items() if k not in ENV_DROP}
    e.update({"SUPERLITE_HOME": str(home), **(env or {})})
    data = raw if raw is not None else json.dumps(payload if payload is not None else {})
    return subprocess.run([BASH, *HOOK], input=data, capture_output=True, text=True, env=e)


def marker(home, sid="s1"):
    return Path(home) / "telemetry" / "sessions" / f"{sid}.fbremind"


def sid_where(want):  # the first session id s<n> whose sample bucket is `want`
    return next(f"s{n}" for n in range(1000) if stop_hook.sampled(f"s{n}") is want)


QUIET, SAMPLED = sid_where(False), sid_where(True)


def use(i, name, inp, ts):
    return {"type": "assistant", "timestamp": ts, "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": f"tu{i}", "name": name, "input": inp}]}}


def result(i, text, ts, error=True):
    return {"type": "user", "timestamp": ts, "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": f"tu{i}", "is_error": error, "content": text}]}}


def transcript(tmp_path, *recs):
    f = tmp_path / "transcript.jsonl"
    with open(f, "a", encoding="utf-8") as fh:
        for r in recs:
            fh.write(json.dumps(r) + "\n")
    return f


def stop(tmp_path, sid, tr=None, env=None):
    p = {"session_id": sid, "cwd": str(tmp_path), **({"transcript_path": str(tr)} if tr else {})}
    return run_reminder(tmp_path / "home", p, env=env)


def logged(tmp_path, sid, date, kind="bug"):
    h = tmp_path / "home"
    h.mkdir(exist_ok=True)
    with open(h / "feedback.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"v": 1, "id": "e" * 12, "date": date, "kind": kind, "text": "x", "session": sid}) + "\n")


REFUSED = (use(1, "Edit", {"file_path": "a.py"}, "2026-12-11T10:00:00.100Z"),
           result(1, "PreToolUse:Edit hook error: Blocked: outside the owned files", "2026-12-11T10:00:01.200Z"))


def test_clean_stop_silent(tmp_path):  # #1951: no event and no sample, no reminder and no marker
    tr = transcript(tmp_path, use(1, "Read", {"file_path": "a.py"}, "2026-12-11T10:00:00Z"), result(1, "ok", "2026-12-11T10:00:01Z", error=False))
    r = stop(tmp_path, QUIET, tr)
    assert r.returncode == 0 and r.stdout == ""
    assert json.loads(marker(tmp_path / "home", QUIET).read_text())["reminded"] is False
    assert stop(tmp_path, QUIET).stdout == ""


def test_sampled_session_reminded_once(tmp_path):
    r = stop(tmp_path, SAMPLED)
    assert r.returncode == 0
    out = json.loads(r.stdout)
    assert out["decision"] == "block" and out["reason"].startswith("superlite: did a tool fail or confuse you this session")
    assert "sl feedback add" in out["reason"] and str(SL) in out["reason"]
    assert marker(tmp_path / "home", SAMPLED).exists()
    assert stop(tmp_path, SAMPLED).stdout == ""


def test_unlogged_refusal_blocks_once(tmp_path):
    tr = transcript(tmp_path, *REFUSED)
    out = json.loads(stop(tmp_path, QUIET, tr).stdout)
    assert out["decision"] == "block" and out["reason"].startswith("superlite: 1 tool error(s), refusal(s) or retried call(s) this session (Edit)")
    assert str(SL) + " feedback add [--target NAME]" in out["reason"]
    assert json.loads(marker(tmp_path / "home", QUIET).read_text())["reminded"] is True
    assert stop(tmp_path, QUIET, tr).stdout == ""  # the same event never reminds twice
    transcript(tmp_path, use(2, "Read", {"file_path": "b.py"}, "2026-12-11T10:05:00Z"), result(2, "File does not exist.", "2026-12-11T10:05:01Z"))
    assert "(Read)" in json.loads(stop(tmp_path, QUIET, tr).stdout)["reason"]  # a newer one does


def test_logged_event_silent(tmp_path):
    tr = transcript(tmp_path, *REFUSED)
    logged(tmp_path, QUIET, "2026-12-11T10:00:30Z")
    assert stop(tmp_path, QUIET, tr).stdout == ""


def test_entry_before_the_event_does_not_cover_it(tmp_path):
    tr = transcript(tmp_path, *REFUSED)
    logged(tmp_path, QUIET, "2026-12-11T09:59:00Z")
    logged(tmp_path, QUIET, "2026-12-11T10:30:00Z", kind="auto")  # a machine-logged entry is no agent's report
    logged(tmp_path, "other-session", "2026-12-11T10:30:00Z")
    assert json.loads(stop(tmp_path, QUIET, tr).stdout)["decision"] == "block"


def test_bash_exit_counts_only_when_retried(tmp_path):
    cmd = {"command": "sl fleet wait"}
    tr = transcript(tmp_path, use(1, "Bash", cmd, "2026-12-11T10:00:00Z"), result(1, "Exit code 1\nfailed", "2026-12-11T10:00:01Z"))
    assert stop(tmp_path, QUIET, tr).stdout == ""
    transcript(tmp_path, use(2, "Bash", cmd, "2026-12-11T10:01:00Z"), result(2, "ok", "2026-12-11T10:01:01Z", error=False))
    assert "1 tool error(s)" in json.loads(stop(tmp_path, QUIET, tr).stdout)["reason"]


def test_red_green_loop_is_no_retry(tmp_path):  # a failed test, a fix, the same test again: no retry (#1951 review)
    cmd = {"command": "uv run pytest -q tests/test_a.py"}
    tr = transcript(tmp_path, use(1, "Bash", cmd, "2026-12-11T10:00:00Z"), result(1, "Exit code 1\n1 failed", "2026-12-11T10:00:01Z"),
                    use(2, "Edit", {"file_path": "a.py", "old_string": "x", "new_string": "y"}, "2026-12-11T10:00:10Z"),
                    result(2, "The file a.py has been updated.", "2026-12-11T10:00:11Z", error=False),
                    use(3, "Bash", cmd, "2026-12-11T10:00:20Z"), result(3, "1 passed", "2026-12-11T10:00:21Z", error=False))
    assert stop(tmp_path, QUIET, tr).stdout == ""


def test_esc_stopped_call_silent(tmp_path):  # Claude Code writes an Esc-stopped call as declined, not as a tool error
    tr = transcript(tmp_path, use(1, "Bash", {"command": "make"}, "2026-12-11T10:00:00Z"),
                    result(1, "The user doesn't want to take this action right now. STOP what you are doing and wait for the user to tell you how to proceed.",
                           "2026-12-11T10:00:01Z"))
    assert stop(tmp_path, QUIET, tr).stdout == ""


HEAD = {"type": "summary", "summary": "session one", "leafUuid": "u1"}


def blank_after_head(tr):  # rewrite the file in place, first line kept: the scan sees the same file
    lines = tr.read_text(encoding="utf-8").splitlines(True)
    tr.write_text(lines[0] + "".join(" " * (len(x) - 1) + "\n" for x in lines[1:]), encoding="utf-8")


def test_scan_resumes_at_the_marker_offset(tmp_path):  # each stop reads only the lines added since the last one
    from superlite.hooks import stop as hook
    tr = transcript(tmp_path, HEAD, use(1, "Bash", {"command": "make"}, "2026-12-11T10:00:00Z"), result(1, "Exit code 2", "2026-12-11T10:00:01Z"))
    events, scan = hook.tool_events(str(tr))
    assert events == [] and scan["offset"] == tr.stat().st_size and scan["prev_err"] is True
    blank_after_head(tr)  # a rescan from 0 would find no failed call
    with open(tr, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(use(2, "Bash", {"command": "make"}, "2026-12-11T10:01:00Z")) + "\n" + '{"half": ')
    events, scan2 = hook.tool_events(str(tr), scan)
    assert events == [(hook.utc_seconds("2026-12-11T10:01:00Z"), "Bash")]  # the retry, seen through the state kept from the first scan
    assert scan2["offset"] == tr.stat().st_size - len('{"half": ')  # a half-written line waits
    assert hook.tool_events(str(tr), {**scan2, "offset": 10 ** 9})[1]["offset"] == scan2["offset"]  # a shorter file is read from its start
    d = tmp_path / "hook"
    d.mkdir()
    tr = transcript(d, HEAD, use(1, "Bash", {"command": "make"}, "2026-12-11T10:00:00Z"), result(1, "Exit code 2", "2026-12-11T10:00:01Z"))
    assert stop(d, QUIET, tr).stdout == ""
    assert json.loads(marker(d / "home", QUIET).read_text())["scan"]["offset"] == tr.stat().st_size
    blank_after_head(tr)
    transcript(d, use(2, "Bash", {"command": "make"}, "2026-12-11T10:01:00Z"))
    assert "(Bash)" in json.loads(stop(d, QUIET, tr).stdout)["reason"]  # the hook resumed from its marker
    assert stop(d, QUIET, tr).stdout == ""


def test_replaced_transcript_is_read_from_its_start(tmp_path):  # compaction or rotation: a larger file under the same path
    from superlite.hooks import stop as hook
    make = use(1, "Bash", {"command": "make"}, "2026-12-11T10:00:00Z")
    tr = transcript(tmp_path, HEAD, make, result(1, "Exit code 2", "2026-12-11T10:00:01Z"))
    _, scan = hook.tool_events(str(tr))
    new = tmp_path / "new.jsonl"
    recs = [{**HEAD, "summary": "session one, compacted"}, use(7, "Bash", {"command": "make"}, "2026-12-11T11:00:00Z"), *REFUSED,
            {"type": "user", "timestamp": "2026-12-11T11:00:02Z", "message": {"role": "user", "content": "x" * 400}}]
    new.write_text("".join(json.dumps(r) + "\n" for r in recs), encoding="utf-8")
    assert new.stat().st_size > tr.stat().st_size
    os.replace(new, tr)
    events, scan2 = hook.tool_events(str(tr), scan)
    assert events == [(hook.utc_seconds("2026-12-11T10:00:01.200Z"), "Edit")]  # the refusal before the old offset; no retry from the old state
    assert scan2["file"] != scan["file"] and scan2["offset"] == tr.stat().st_size
    _, scan3 = hook.tool_events(str(tr), scan2)
    first = tr.read_text(encoding="utf-8").splitlines(True)
    tr.write_text(first[0].replace("compacted", "rewritten"), encoding="utf-8")  # same inode, new first line
    tr.write_text(tr.read_text(encoding="utf-8") + "".join(first[1:]), encoding="utf-8")
    assert hook.tool_events(str(tr), scan3)[0] == events


def test_call_and_its_error_in_different_stops(tmp_path):  # the open call keeps its name across stops
    tr = transcript(tmp_path, use(1, "Edit", {"file_path": "a.py"}, "2026-12-11T10:00:00Z"))
    assert stop(tmp_path, QUIET, tr).stdout == ""
    assert json.loads(marker(tmp_path / "home", QUIET).read_text())["scan"]["open"]["tu1"][0] == "Edit"
    transcript(tmp_path, result(1, "PreToolUse:Edit hook error: Blocked", "2026-12-11T10:00:05Z"))
    assert "this session (Edit)" in json.loads(stop(tmp_path, QUIET, tr).stdout)["reason"]
    assert json.loads(marker(tmp_path / "home", QUIET).read_text())["scan"]["open"] == {}


def test_edge_dates_and_a_broken_marker_never_break_the_stop(tmp_path):
    from superlite.hooks import stop as hook
    for d in ("0001-01-01T00:00:00+01:00", "9999-12-31T23:59:59-01:00", "2026-13-01T00:00:00Z", "2026-12-11T10:00:00+99:99"):
        assert hook.utc_seconds(d) is None, d
    tr = transcript(tmp_path, use(1, "Edit", {"file_path": "a.py"}, "9999-12-31T23:59:59-01:00"),
                    result(1, "Blocked: no", "0001-01-01T00:00:00+01:00"))
    logged(tmp_path, QUIET, "0001-01-01T00:00:00+01:00")
    r = stop(tmp_path, QUIET, tr)
    assert r.returncode == 0 and r.stderr == "" and json.loads(r.stdout)["decision"] == "block"  # an undated event counts
    m = marker(tmp_path / "home", QUIET)
    m.write_text(json.dumps({"reminded": False, "scan": {"path": str(tr), "file": 5, "offset": "x", "open": []}}), encoding="utf-8")
    r = stop(tmp_path, QUIET, tr)
    assert r.returncode == 0 and r.stderr == ""


def test_inbox_date_with_an_offset_is_compared_in_utc(tmp_path):
    from superlite.hooks import stop as hook
    assert hook.utc_seconds("2026-12-11T11:00:30+01:00") == hook.utc_seconds("2026-12-11T10:00:30Z") == hook.utc_seconds("2026-12-11T10:00:30")
    assert hook.utc_seconds("2026-12-11T10:00:30.500Z") == hook.utc_seconds("2026-12-11T10:00:30Z") + 0.5
    assert hook.utc_seconds("yesterday") is None
    tr = transcript(tmp_path, *REFUSED)
    logged(tmp_path, QUIET, "2026-12-11T11:00:30+01:00")  # 10:00:30 UTC, after the 10:00:01 refusal: as a string it sorts earlier
    assert stop(tmp_path, QUIET, tr).stdout == ""
    tr2 = tmp_path / "t2"
    tr2.mkdir()
    logged(tr2, QUIET, "2026-12-11T10:30:00-01:00")  # 11:30 UTC, after the refusal
    assert stop(tr2, QUIET, transcript(tr2, *REFUSED)).stdout == ""
    tr3 = tmp_path / "t3"
    tr3.mkdir()
    logged(tr3, QUIET, "2026-12-11T10:30:00+01:00")  # 09:30 UTC, before the refusal: as a string it sorts later
    assert json.loads(stop(tr3, QUIET, transcript(tr3, *REFUSED)).stdout)["decision"] == "block"


def test_rejection_and_interruption_silent(tmp_path):
    tr = transcript(tmp_path, use(1, "Edit", {"file_path": "a.py"}, "2026-12-11T10:00:00Z"),
                    result(1, "The user doesn't want to proceed with this tool use. The tool use was rejected", "2026-12-11T10:00:01Z"),
                    use(2, "Bash", {"command": "make"}, "2026-12-11T10:01:00Z"),
                    result(2, "[Tool call interrupted: the session ended before this call's result was recorded", "2026-12-11T10:01:01Z"))
    assert stop(tmp_path, QUIET, tr).stdout == ""


def test_unreadable_transcript_silent(tmp_path):
    assert stop(tmp_path, QUIET, tmp_path / "missing.jsonl").stdout == ""
    assert not marker(tmp_path / "home", QUIET).exists()  # nothing read, nothing to keep
    (tmp_path / "bad.jsonl").write_text("{\n" + json.dumps(REFUSED[0])[:40] + "\n", encoding="utf-8")
    assert stop(tmp_path, QUIET, tmp_path / "bad.jsonl").stdout == ""


def test_skips_print_mode(tmp_path):
    r = stop(tmp_path, QUIET, transcript(tmp_path, *REFUSED), env={"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"})
    assert r.returncode == 0 and r.stdout == "" and not marker(tmp_path / "home", QUIET).exists()


def test_skips_worker(tmp_path):
    r = stop(tmp_path, QUIET, transcript(tmp_path, *REFUSED), env={"SUPERLITE_FLEET_WORKER": "W3"})
    assert r.returncode == 0 and r.stdout == "" and not marker(tmp_path / "home", QUIET).exists()


def test_skips_t3_child(tmp_path):
    r = stop(tmp_path, QUIET, transcript(tmp_path, *REFUSED), env={"SUPERLITE_HARNESS": "t3-child"})
    assert r.returncode == 0 and r.stdout == ""


def test_stop_hook_active(tmp_path):
    p = {"session_id": SAMPLED, "stop_hook_active": True, "transcript_path": str(transcript(tmp_path, *REFUSED))}
    r = run_reminder(tmp_path / "home", p)
    assert r.returncode == 0 and r.stdout == "" and not marker(tmp_path / "home", SAMPLED).exists()


def test_bad_input_silent(tmp_path):
    r = run_reminder(tmp_path, raw="{")
    assert r.returncode == 0 and r.stdout == ""


def test_registered_as_stop_hook():
    hooks = legacy_hooks()["hooks"]["Stop"]
    cmds = [h["command"] for e in hooks for h in e["hooks"]]
    assert any("hooks/feedback-reminder" in c for c in cmds)


# --- isolated_role_filing_1951 ---------------------------------------------------------------------------------------
# #1951 (D9 option A): SUPERLITE_FEEDBACK_FILING=off stays a sealed spawner's setting. A sealed role names --target so
# its entry waits with its repository and files on the next retry; an unsealed role's plain add files at once.

SHELL_ROLES = ("checker", "fixer-opus", "fixer-sonnet", "fixer-sonnet-high", "implementer", "implementer-haiku", "implementer-opus",
               "package-reviewer")
FILING_RULE = ("- Superlite itself (an `sl` tool, a hook, this prompt) or a tool that `<abs sl> feedback targets` lists failed or confused you: "
               "log it once with `<abs sl> feedback add [--target <name>] \"<what, where, expected>\"` and carry on; it reaches GitHub at once. "
               "In a sealed run (`SUPERLITE_FEEDBACK_FILING=off` in your environment) always name `--target <name>`, `superlite` for superlite itself: "
               "the entry then waits with its repository, and the next unsealed `sl feedback add` or `sl feedback retry` files it.")


def test_isolated_roles_name_the_filing_rule():
    for role in SHELL_ROLES:
        assert (ROOT / "agents" / f"{role}.md").read_text(encoding="utf-8").splitlines().count(FILING_RULE) == 1, role
    for role in ("final-reviewer", "writer", "researcher"):  # no shell, or a read-only one: they cannot run sl
        assert "feedback add" not in (ROOT / "agents" / f"{role}.md").read_text(encoding="utf-8"), role


@POSIX_ONLY
def test_sealed_target_add_queues_and_retry_files(tmp_path):
    targets_file()
    sealed = {**fake_gh(tmp_path), "SUPERLITE_FEEDBACK_FILING": "off"}
    r = run_add_target("add", "--target", "max-core", "plan skips neon", env=sealed, cwd=tmp_path)
    assert r.returncode == 0 and "feedback kept offline: filing off" in r.stdout
    r = run_add_target("add", "fleet wait hangs", env=sealed, cwd=tmp_path)  # without --target a sealed add only writes the inbox
    assert r.returncode == 0 and r.stdout.startswith("feedback logged: ")
    queued, plain = [json.loads(x) for x in (home() / "feedback.jsonl").read_text().splitlines()]
    assert queued["file_repo"] == "o/max-core" and "file_repo" not in plain
    assert not (tmp_path / "gh.log").exists() and (home() / "feedback-pending").exists()
    assert [e["id"] for e in feedback.pending_entries()] == [queued["id"]]
    r = run_add_target("retry", env=fake_gh(tmp_path), cwd=tmp_path)
    assert r.returncode == 0 and f"feedback filed: https://github.com/o/max-core/issues/9 ({queued['id']})" in r.stdout
    assert creates(tmp_path) == 1 and not (home() / "feedback-pending").exists()


def test_unsealed_spawner_leaves_filing_on():
    from superlite.fleet import panes
    assert panes.gh_seal_env({"HOME": "/u"}) == {}
    assert panes.gh_seal_env({"HOME": "/u", "GH_CONFIG_DIR": "/e"})["SUPERLITE_FEEDBACK_FILING"] == "off"


# --- feedback_target_1646 -------------------------------------------------------------------------------------------
# feedback_target: named feedback targets and their resolution (#1646).

EXAMPLE = '{"targets": {"max-core": {"repo": "o/max-core", "commands": ["council"]}}}'


def test_bad_repo_refused():
    with pytest.raises(feedback_target.TargetError):
        feedback_target.parse_targets('{"targets": {"a": {"repo": "no-slash"}}}')


def test_path_glob():
    targets = {"tools": feedback_target.Target("tools", "o/tools", (), ("~/src/tools/**",))}
    assert feedback_target.resolve("~/src/tools/hooks/x.sh", targets, "o/s").name == "tools"


def test_parse_example():
    assert feedback_target.parse_targets(EXAMPLE) == {"max-core": feedback_target.Target("max-core", "o/max-core", ("council",), ())}


def test_resolve_command_alias():
    got = feedback_target.resolve("council", feedback_target.parse_targets(EXAMPLE), "o/superlite")
    assert got == feedback_target.Target("max-core", "o/max-core", ("council",), ())


def test_default_superlite():
    assert feedback_target.resolve(None, {}, "o/superlite") == feedback_target.Target("superlite", "o/superlite")


def test_unknown_names_known():
    with pytest.raises(feedback_target.TargetError) as e:
        feedback_target.resolve("nope", {"a": feedback_target.Target("a", "o/a")}, "o/s")
    assert "unknown feedback target nope" in str(e.value)
    assert "a" in str(e.value)


def test_missing_file_empty(tmp_path):
    assert feedback_target.load_targets(tmp_path) == {}


def test_bad_file_warns(tmp_path, capsys):
    (tmp_path / "feedback-targets.json").write_text("{")
    assert feedback_target.load_targets(tmp_path) == {}
    assert f"feedback: ignoring {tmp_path / 'feedback-targets.json'}:" in capsys.readouterr().err


def test_no_default_repo():
    with pytest.raises(feedback_target.TargetError):
        feedback_target.resolve(None, {}, None)


def test_none_key_returns_configured_superlite():
    configured = {"superlite": feedback_target.Target("superlite", "o/own")}
    assert feedback_target.resolve(None, configured, "o/superlite") == feedback_target.Target("superlite", "o/own")
    assert feedback_target.resolve(None, configured, None) == feedback_target.Target("superlite", "o/own")


def test_none_key_other_targets_no_default():
    with pytest.raises(feedback_target.TargetError):
        feedback_target.resolve(None, {"a": feedback_target.Target("a", "o/a")}, None)


def test_read_targets_names_file_and_error(tmp_path):
    (tmp_path / "feedback-targets.json").write_text("{", encoding="utf-8")
    with pytest.raises(feedback_target.TargetError) as e:
        feedback_target.read_targets(tmp_path)
    assert "feedback-targets.json" in str(e.value) and "not valid JSON" in str(e.value)
    assert feedback_target.read_targets(tmp_path / "none") == {}


def test_deeply_nested_json_is_a_target_error():
    with pytest.raises(feedback_target.TargetError):
        feedback_target.parse_targets("[" * 100000 + "]" * 100000)  # 5000 parses on Python 3.12
