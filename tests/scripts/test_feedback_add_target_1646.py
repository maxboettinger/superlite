"""`sl feedback add --target`, `targets` and `retry` (#1646): entries are filed on GitHub at once, offline ones retried."""
import json
import os
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

POSIX_ONLY = pytest.mark.skipif(os.name == "nt", reason="fake gh is an env-python script")
SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
SCRIPT = SCRIPTS / "feedback.py"
sys.path.insert(0, str(SCRIPTS))
import feedback  # noqa: E402

pytestmark = POSIX_ONLY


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


def run(*args, env=None, cwd=None):
    e = dict(os.environ)
    e.update(env or {})
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, cwd=cwd, env=e)


def targets_file():
    (home() / "feedback-targets.json").write_text(
        json.dumps({"targets": {"max-core": {"repo": "o/max-core", "commands": ["council"]}}}), encoding="utf-8")


def pending(eid="aaaaaaaaaaaa", target="max-core", repo="o/max-core"):
    row = {"v": 1, "id": eid, "date": "2026-11-01T10:00:00Z", "host": "h", "kind": "bug", "text": "plan skips neon",
           "version": "1", "harness": "x", "project": "p", "session": "", "plan": "", "file_target": target, "file_repo": repo}
    with open(home() / "feedback.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")


def test_plain_add_files_to_configured_superlite(tmp_path):
    (home() / "feedback-targets.json").write_text(json.dumps({"targets": {"superlite": {"repo": "o/superlite"}}}), encoding="utf-8")
    r = run("add", "plan skips neon", env=fake_gh(tmp_path), cwd=tmp_path)
    assert r.stdout.startswith("feedback filed: ") and creates(tmp_path) == 1
    e = json.loads((home() / "feedback.jsonl").read_text().splitlines()[0])
    assert e["file_target"] == "superlite" and e["file_repo"] == "o/superlite" and "target" not in e


def test_no_repo_keeps_inbox(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SUPERLITE_FEEDBACK_FILING", "on")
    monkeypatch.setattr(feedback, "default_repo", lambda: None)
    assert feedback.main(["add", "x y z"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("feedback kept offline: no repository for superlite; set a superlite target in ")
    [e] = [json.loads(x) for x in (home() / "feedback.jsonl").read_text().splitlines()]
    assert "file_repo" not in e and not (home() / "feedback-pending").exists()


def test_retry_leaves_auto_entry_alone(tmp_path):
    pending()
    row = {"v": 1, "id": "bbbbbbbbbbbb", "date": "2026-11-01T10:00:00Z", "host": "h", "kind": "auto", "text": "t r: x",
           "version": "1", "harness": "x", "project": "p", "session": "", "plan": "", "target": "x", "file_repo": "o/r"}
    with open(home() / "feedback.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")
    (home() / "feedback-triaged.json").write_text(json.dumps({"ids": ["aaaaaaaaaaaa"]}), encoding="utf-8")
    assert run("retry", env=fake_gh(tmp_path), cwd=tmp_path).stdout == ""
    assert not (tmp_path / "gh.log").exists()


def test_marker_follows_pending(tmp_path):
    targets_file()
    r = run("add", "--target", "max-core", "plan skips neon", env=fake_gh(tmp_path, fail=True), cwd=tmp_path)
    assert (home() / "feedback-pending").exists()
    ok = tmp_path / "ok"
    ok.mkdir()
    run("retry", env=fake_gh(ok), cwd=tmp_path)
    assert not (home() / "feedback-pending").exists()


def test_add_files_and_marks(tmp_path):
    targets_file()
    env = fake_gh(tmp_path)
    r = run("add", "--target", "council", "plan skips neon", env=env, cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    assert r.stdout.startswith("feedback filed: https://github.com/o/max-core/issues/9 (")
    eid = r.stdout.rsplit("(", 1)[1].strip(" )\n")
    side = json.loads((home() / "feedback-filing.json").read_text())
    assert side[eid]["status"] == "filed" and side[eid]["url"].endswith("/issues/9")
    assert eid in json.loads((home() / "feedback-triaged.json").read_text())["ids"]
    assert creates(tmp_path) == 1


def test_unknown_target_writes_nothing(tmp_path):
    targets_file()
    r = run("add", "--target", "nope", "x y z", env=fake_gh(tmp_path), cwd=tmp_path)
    assert r.returncode == 2 and "max-core" in r.stderr
    assert not (home() / "feedback.jsonl").exists()


def test_offline_then_retry(tmp_path):
    targets_file()
    r = run("add", "--target", "max-core", "plan skips neon", env=fake_gh(tmp_path, fail=True), cwd=tmp_path)
    assert r.returncode == 0 and "feedback kept offline: " in r.stdout
    ok = tmp_path / "ok"
    ok.mkdir()
    r = run("retry", env=fake_gh(ok), cwd=tmp_path)
    assert r.returncode == 0 and "feedback filed" in r.stdout
    assert creates(ok) == 1
    assert run("retry", env=fake_gh(ok), cwd=tmp_path).stdout == ""
    assert creates(ok) == 1


def test_next_add_retries_older(tmp_path):
    targets_file()
    pending()
    env = fake_gh(tmp_path)
    r = run("add", "--target", "max-core", "another thing entirely", env=env, cwd=tmp_path)
    assert r.returncode == 0
    assert creates(tmp_path) == 2
    side = json.loads((home() / "feedback-filing.json").read_text())
    assert side["aaaaaaaaaaaa"]["status"] == "filed"


def test_two_retries_file_once(tmp_path):
    pending()
    env = {**os.environ, **fake_gh(tmp_path, delay=1.0)}
    ps = [subprocess.Popen([sys.executable, str(SCRIPT), "retry"], stdout=subprocess.PIPE, text=True, env=env, cwd=tmp_path)
          for _ in range(2)]
    for p in ps:
        p.communicate(timeout=60)
        assert p.returncode == 0
    assert creates(tmp_path) == 1


def test_held_stays_untriaged(tmp_path):
    pending()
    (home() / "feedback-filing.json").write_text(json.dumps({"aaaaaaaaaaaa": {"status": "held", "why": "x"}}), encoding="utf-8")
    env = fake_gh(tmp_path)
    assert run("retry", env=env, cwd=tmp_path).stdout == ""
    assert creates(tmp_path) == 0
    (tmp_path / "i.json").write_text("[]")
    r = run("triage", "--repo", "o/max-core", "--issues", str(tmp_path / "i.json"), cwd=tmp_path)
    assert "plan skips neon" in r.stdout
    other = run("triage", "--repo", "o/superlite", "--issues", str(tmp_path / "i.json"), cwd=tmp_path)
    assert "held for o/max-core: 1 entries" in other.stdout


def test_targets_lists_default(tmp_path):
    targets_file()
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")})
    subprocess.run(["git", "remote", "add", "origin", "https://github.com/o/superlite.git"], cwd=tmp_path,
                   env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")})
    out = run("targets", cwd=tmp_path).stdout.splitlines()
    assert out[0].startswith("superlite ") and out[0].endswith("(default)")
    assert "max-core o/max-core" in out


def test_auto_stays_inbox(tmp_path, monkeypatch):
    env = fake_gh(tmp_path)
    monkeypatch.setenv("PATH", env["PATH"])
    monkeypatch.setenv("SUPERLITE_FEEDBACK_FILING", "on")
    assert feedback.add_auto("run_tests", "no-result", "tests/x.py", "1.5.6") is True
    assert not (tmp_path / "gh.log").exists()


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


def test_older_entries_retry_with_lost_response_check(tmp_path, monkeypatch):
    import feedback_github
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


def test_gh_failure_stops_the_repo_in_one_run(tmp_path):
    targets_file()
    pending("aaaaaaaaaaaa")
    pending("bbbbbbbbbbbb")
    r = run("add", "--target", "max-core", "third entry here", env=fake_gh(tmp_path, fail=True), cwd=tmp_path)
    assert r.returncode == 0
    assert (tmp_path / "gh.log").read_text().splitlines() == ["issue list"]
    assert not (home() / "feedback-filing.json").exists() or len(json.loads((home() / "feedback-filing.json").read_text())) == 1
    assert len(feedback.pending_entries()) == 3


def test_gh_failure_stops_the_repo_in_retry(tmp_path):
    pending("aaaaaaaaaaaa")
    pending("bbbbbbbbbbbb")
    run("retry", env=fake_gh(tmp_path, fail=True), cwd=tmp_path)
    assert (tmp_path / "gh.log").read_text().splitlines() == ["issue list"]


def test_target_key_is_stored_and_prefixes_the_title(tmp_path, monkeypatch):
    import feedback_github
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


def test_add_holds_the_filing_lock_across_marker_and_append(tmp_path, monkeypatch):
    import fcntl
    import feedback_github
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


def test_path_routed_report_files_under_the_target_name(tmp_path, monkeypatch):
    import feedback_github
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


def test_queue_lock_wraps_the_append_but_not_the_gh_call(tmp_path, monkeypatch):
    import feedback_github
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


def test_retry_checks_the_queue_under_the_queue_lock(tmp_path, monkeypatch):
    seen = []
    real = feedback.pending_entries

    def spy():
        seen.append(_locked("feedback-queue.lock"))
        return real()

    monkeypatch.setattr(feedback, "pending_entries", spy)
    assert feedback.retry_pending(quiet=True) == 0
    assert seen == [False, True, True]  # the loop's read is unlocked, the marker check and its re-read are not


def test_path_shaped_command_alias_files_under_the_target_name(tmp_path, monkeypatch):
    import feedback_github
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


def test_lost_comment_response_retry_posts_nothing_new(tmp_path):
    targets_file()
    env = comment_gh(tmp_path)
    r = run("add", "--target", "max-core", "plan skips neon", env=env, cwd=tmp_path)
    assert r.returncode == 0 and "feedback kept offline: " in r.stdout
    eid = r.stdout.rsplit("(", 1)[1].split(")")[0]
    state = json.loads((home() / "feedback-filing.json").read_text())[eid]
    assert state["status"] == "posting" and state["issue"] == 7
    r = run("retry", env=env, cwd=tmp_path)
    assert r.returncode == 0 and "feedback commented: " in r.stdout
    assert (tmp_path / "gh.log").read_text().splitlines().count("issue comment") == 1
    assert json.loads((home() / "feedback-filing.json").read_text())[eid]["status"] == "commented"


def test_add_redacts_a_quoted_env_secret_that_crosses_the_text_limit(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_FEEDBACK_FILING", "off")
    raw = "a" * 470 + ' GITHUB_TOKEN="' + "s3cretvalue " * 6 + 'tailword"'  # the closing quote lies past MAX_TEXT
    assert feedback.main(["add", raw]) == 0
    [e] = [json.loads(x) for x in (home() / "feedback.jsonl").read_text().splitlines()]
    assert "s3cret" not in e["text"] and "tailword" not in e["text"] and "GITHUB_TOKEN=<secret>" in e["text"]


@pytest.mark.parametrize(("key", "config"), [("tools/council", {"commands": ["tools/council"]}), ("tools/council", {"paths": ["tools/*"]}),
                                             (".toolrc", {"commands": [".toolrc"]})])
def test_relative_path_key_files_under_the_target_name(tmp_path, monkeypatch, key, config):
    import feedback_github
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
