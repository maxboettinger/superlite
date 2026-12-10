"""GitHub filing of one feedback entry (#1646): comment on a matching open issue, else file a new one; private text is
held for a public repository; a gh failure or `SUPERLITE_FEEDBACK_FILING=off` leaves the entry pending."""
import json
import os
import stat
import sys
from pathlib import Path

import pytest

POSIX_ONLY = pytest.mark.skipif(os.name == "nt", reason="fake gh is an env-python script")
SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import feedback_github as fg  # noqa: E402
import feedback_privacy  # noqa: E402

ISSUE = {"number": 7, "title": "fleet wait hangs forever", "url": "https://github.com/o/r/issues/7"}


def entry(text, eid="abc123"):
    return {"v": 1, "id": eid, "kind": "bug", "text": text, "version": "1.5.6", "harness": "claude-code",
            "host": "h", "project": "p"}


def fake_gh(tmp_path, monkeypatch, issues=(), visibility="PUBLIC", list_exit=0):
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
    assert fg.issue_title("sl fleet wait hangs. It never returns") == "sl fleet wait hangs"


def test_title_prefix():
    assert fg.issue_title("plan skips neon", "council") == "council: plan skips neon"


def test_title_cut():
    t = fg.issue_title("word " * 40)
    assert 0 < len(t) <= 80 and not t.endswith(" ") and set(t.split()) == {"word"}


def test_body_carries_id():
    lines = fg.issue_body(entry("it hangs")).splitlines()
    assert lines[-1] == "Feedback ids: abc123"
    assert "Kind: bug · version 1.5.6 · harness claude-code" in lines
    assert lines[0] == "it hangs"


@POSIX_ONLY
def test_match_comments(tmp_path, monkeypatch):
    log = fake_gh(tmp_path, monkeypatch, [ISSUE])
    r = fg.file_entry(entry("fleet wait hangs after a worker dies"), "o/r")
    assert r == fg.Filing("commented", "https://github.com/o/r/issues/7")
    assert "issue comment 7 --repo o/r --body-file -" in calls(log)


@POSIX_ONLY
def test_no_match_files_new(tmp_path, monkeypatch):
    log = fake_gh(tmp_path, monkeypatch, [ISSUE])
    text = "plan skips neon checks"
    r = fg.file_entry(entry(text), "o/r")
    assert r == fg.Filing("filed", "https://github.com/o/r/issues/99")
    assert f"issue create --repo o/r --title {fg.issue_title(text)} --body-file -" in calls(log)


@POSIX_ONLY
def test_private_text_public_repo_held(tmp_path, monkeypatch):
    log = fake_gh(tmp_path, monkeypatch, [])
    home = tmp_path / "home"
    home.mkdir()
    row = dict(entry("x"), project="secretproj")
    (home / "feedback.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    r = fg.file_entry(entry("the secretproj build hangs"), "o/r")
    assert r.status == "held" and r.why and "secretproj" not in r.why
    assert not any("issue create" in c or "issue comment" in c for c in calls(log))


@POSIX_ONLY
def test_private_text_unknown_visibility_stays_pending(tmp_path, monkeypatch):
    log = fake_gh(tmp_path, monkeypatch, [], visibility="")
    gh = tmp_path / "bin" / "gh"
    gh.write_text(gh.read_text(encoding="utf-8").replace("if a[:2] == ['repo', 'view']:", "if a[:2] == ['repo', 'view']:\n    sys.exit(1)\nelif False:"), encoding="utf-8")
    home = tmp_path / "home"
    home.mkdir()
    (home / "feedback.jsonl").write_text(json.dumps(dict(entry("x"), project="secretproj")) + "\n", encoding="utf-8")
    r = fg.file_entry(entry("the secretproj build hangs"), "o/r")
    assert r.status == "pending" and r.why == "visibility of o/r unknown"
    assert not any("issue create" in c or "issue comment" in c for c in calls(log))


@POSIX_ONLY
def test_private_text_private_repo_files(tmp_path, monkeypatch):
    fake_gh(tmp_path, monkeypatch, [], visibility="PRIVATE")
    home = tmp_path / "home"
    home.mkdir()
    (home / "feedback.jsonl").write_text(json.dumps(dict(entry("x"), project="secretproj")) + "\n", encoding="utf-8")
    assert fg.file_entry(entry("the secretproj build hangs"), "o/r").status == "filed"


@POSIX_ONLY
def test_gh_failure_pending(tmp_path, monkeypatch):
    fake_gh(tmp_path, monkeypatch, list_exit=1)
    assert fg.file_entry(entry("plan skips neon"), "o/r") == fg.Filing("pending", why="rate limited")


@POSIX_ONLY
def test_filing_off(tmp_path, monkeypatch):
    log = fake_gh(tmp_path, monkeypatch, [ISSUE])
    monkeypatch.setenv("SUPERLITE_FEEDBACK_FILING", "off")
    r = fg.file_entry(entry("fleet wait hangs after a worker dies"), "o/r")
    assert r == fg.Filing("pending", why="filing off (SUPERLITE_FEEDBACK_FILING=off)")
    assert calls(log) == []


def test_private_names_hosts_false(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))
    (tmp_path / "feedback-hosts").write_text("me@remotebox.example.org\n", encoding="utf-8")
    monkeypatch.setattr(feedback_privacy.feedback, "remote_read",
                        lambda h: (_ for _ in ()).throw(AssertionError("ssh")))
    names, hosts = feedback_privacy.private_names("o/r", hosts=False)
    assert "remotebox.example.org" in hosts and "remotebox" in hosts


def test_local_names_keep_listed_hosts(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path))
    (tmp_path / "feedback-hosts").write_text("me@remotebox.example.org\n", encoding="utf-8")
    monkeypatch.setattr(feedback_privacy.feedback, "remote_read",
                        lambda h: (_ for _ in ()).throw(AssertionError("ssh")))
    names = fg.local_names("o/r")
    assert "remotebox.example.org" in names and "remotebox" in names


@POSIX_ONLY
def test_secret_variable_never_reaches_gh(tmp_path, monkeypatch):
    fake_gh(tmp_path, monkeypatch, [])
    r = fg.file_entry(entry("deploy fails with APP_SECRET=hunter2zz set"), "o/r")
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
    log = fake_gh(tmp_path, monkeypatch, [with_id(ISSUE, where=where)])
    r = fg.file_entry(entry("plan skips neon checks"), "o/r", retry=True)
    assert r == fg.Filing("filed", ISSUE["url"], why="already on GitHub")
    assert not any("issue create" in c or "issue comment" in c for c in calls(log))


@POSIX_ONLY
def test_lost_response_found_even_when_title_matches(tmp_path, monkeypatch):
    log = fake_gh(tmp_path, monkeypatch, [with_id(ISSUE)])
    r = fg.file_entry(entry("fleet wait hangs after a worker dies"), "o/r", retry=True)
    assert r.why == "already on GitHub"
    assert not any("issue comment" in c for c in calls(log))


@POSIX_ONLY
def test_retry_checks_closed_issues(tmp_path, monkeypatch):
    log = fake_gh(tmp_path, monkeypatch, [with_id(ISSUE)])
    r = fg.file_entry(entry("plan skips neon checks"), "o/r", retry=True)
    assert r.why == "already on GitHub"
    assert any("--state closed" in c and "closed:>=" in c for c in calls(log))
    assert not any("issue create" in c for c in calls(log))


@POSIX_ONLY
def test_no_retry_skips_closed_issues(tmp_path, monkeypatch):
    log = fake_gh(tmp_path, monkeypatch, [])
    fg.file_entry(entry("plan skips neon checks"), "o/r")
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
    r = fg.file_entry(entry("plan skips neon checks"), "o/r", retry=True)
    assert r == fg.Filing("filed", ISSUE["url"], why="already on GitHub")
    assert any("--state all" in c and "--search abc123" in c for c in calls(log))
    assert not any("issue create" in c or "issue comment" in c for c in calls(log))


@POSIX_ONLY
def test_retry_search_failure_stays_pending(tmp_path, monkeypatch):
    log = search_gh(tmp_path, monkeypatch, [], search_exit=1)
    r = fg.file_entry(entry("plan skips neon checks"), "o/r", retry=True)
    assert r == fg.Filing("pending", why="search down")
    assert not any("issue create" in c or "issue comment" in c for c in calls(log))


@POSIX_ONLY
def test_title_words_decide_match(tmp_path, monkeypatch):
    log = fake_gh(tmp_path, monkeypatch, [dict(ISSUE, title="fleet wait")])
    text = "plan skips neon checks. " + "The fleet wait log shows many other unrelated words here " * 3
    r = fg.file_entry(entry(text), "o/r")
    assert r.status == "filed"
    assert not any("issue comment" in c for c in calls(log))


@POSIX_ONLY
def test_fresh_entry_lists_no_body_or_comments(tmp_path, monkeypatch):
    log = fake_gh(tmp_path, monkeypatch, [])
    fg.file_entry(entry("plan skips neon checks"), "o/r")
    lists = [c for c in calls(log) if c.startswith("issue list")]
    assert lists and all("--json number,title,url " in c + " " for c in lists)
    fg.file_entry(entry("plan skips neon checks"), "o/r", retry=True)
    assert any("body,comments" in c for c in calls(log))


@POSIX_ONLY
def test_prefix_is_not_a_shared_word(tmp_path, monkeypatch):
    issue = dict(ISSUE, title="council: fleet wait hangs forever")
    log = fake_gh(tmp_path, monkeypatch, [issue])
    r = fg.file_entry(entry("council notes are lost when fleet crashes"), "o/r", prefix="council")
    assert r.status == "filed"
    assert not any("issue comment" in c for c in calls(log))


@POSIX_ONLY
def test_fallback_whole_text_comments(tmp_path, monkeypatch):
    log = fake_gh(tmp_path, monkeypatch, [dict(ISSUE, title="Fleet wait hangs")])
    r = fg.file_entry(entry("This broke. Fleet wait hangs after a worker dies."), "o/r")
    assert r.status == "commented"
    assert "issue comment 7 --repo o/r --body-file -" in calls(log)


@POSIX_ONLY
def test_fallback_two_shared_words_files_new(tmp_path, monkeypatch):
    log = fake_gh(tmp_path, monkeypatch, [dict(ISSUE, title="Fleet wait hangs")])
    r = fg.file_entry(entry("Plan skips neon checks. The fleet wait log shows many other unrelated words here"), "o/r")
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
    r = fg.file_entry(entry("plan skips neon checks"), "o/r", retry=True)
    assert r == fg.Filing("filed", ISSUE["url"], why="already on GitHub")
    assert any(c.startswith("api --paginate repos/o/r/issues/7/comments") for c in calls(log))
    assert not any("issue create" in c or "issue comment" in c for c in calls(log))


@POSIX_ONLY
def test_retry_failed_comment_page_stays_pending(tmp_path, monkeypatch):
    log = paged_gh(tmp_path, monkeypatch, [], api_exit=1)
    r = fg.file_entry(entry("plan skips neon checks"), "o/r", retry=True)
    assert r == fg.Filing("pending", why="page 2 down")
    assert not any("issue create" in c or "issue comment" in c for c in calls(log))



def posting_state(tmp_path):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    (home / "feedback-filing.json").write_text(json.dumps({"abc123": {"status": "posting", "issue": 7}}), encoding="utf-8")


@POSIX_ONLY
def test_posting_state_reads_the_issue_comments_before_any_post(tmp_path, monkeypatch):
    log = paged_gh(tmp_path, monkeypatch, ["filler", "Feedback ids: abc123"])
    posting_state(tmp_path)
    r = fg.file_entry(entry("plan skips neon checks"), "o/r", retry=True)
    assert r == fg.Filing("commented", "https://github.com/o/r/issues/7")
    assert not any("issue create" in c or "issue comment" in c for c in calls(log))


@POSIX_ONLY
def test_posting_state_failed_read_stays_pending(tmp_path, monkeypatch):
    log = paged_gh(tmp_path, monkeypatch, [], api_exit=1)
    posting_state(tmp_path)
    r = fg.file_entry(entry("plan skips neon checks"), "o/r", retry=True)
    assert r == fg.Filing("pending", why="page 2 down")
    assert not any("issue create" in c or "issue comment" in c for c in calls(log))
