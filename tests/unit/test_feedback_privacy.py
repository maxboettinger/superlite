"""sl feedback: private text, secrets and the check and file commands."""
from __future__ import annotations

import argparse
import json
import os
import pytest
import socket
import stat
import subprocess
import sys
from pathlib import Path

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from superlite.feedback import cli as feedback, privacy as feedback_privacy
from superlite.workflow import finish
from helpers import ENTRY  # noqa: E402 | runs one packaged tool: [python, ENTRY, <tool>]


# --- feedback_cli_1388 ----------------------------------------------------------------------------------------------

POSIX_ONLY = pytest.mark.skipif(os.name == "nt", reason="fake gh is an sh script")
ROOT = Path(__file__).resolve().parents[2]
SCRIPT = "feedback"  # a packaged tool: [python, ENTRY, SCRIPT]


@pytest.fixture
def env(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    e = {"v": 1, "id": "z1", "date": "2026-12-01T10:00:00Z", "host": "near-box", "kind": "bug", "text": "something broke",
         "version": "1.6.0", "harness": "claude-code", "project": "zebra-app", "session": "s1", "plan": ""}
    (home / "feedback.jsonl").write_text(json.dumps(e) + "\n", encoding="utf-8")
    d = tmp_path / "bin"
    d.mkdir()
    log = tmp_path / "gh.log"
    g = d / "gh"
    g.write_text(f"""#!/bin/sh
echo "$*" >> "{log}"
if [ "$1 $2" = "repo view" ]; then echo "$FAKE_GH_VIS"; exit 0; fi
if [ "$1 $2" = "issue create" ]; then cat > /dev/null; echo https://github.com/acme/superlite/issues/9; exit 0; fi
exit 1
""", encoding="utf-8")
    g.chmod(g.stat().st_mode | stat.S_IEXEC)
    out = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    out.update(SUPERLITE_HOME=str(home), FAKE_GH_VIS="PUBLIC", PATH=str(d) + os.pathsep + os.environ["PATH"])
    out["LOG"] = str(log)
    return out


def run(env, tmp_path, *args):
    return subprocess.run([sys.executable, str(ENTRY), SCRIPT, *args], capture_output=True, text=True, encoding="utf-8",
                          cwd=tmp_path, env=env)


def draft(tmp_path, text):
    f = tmp_path / "draft.md"
    f.write_text(text, encoding="utf-8")
    return str(f)


def test_cli_check_refuses_draft(env, tmp_path):
    d = draft(tmp_path, "see /Users/alice/x\nzebra-app helper\n")
    r = run(env, tmp_path, "check", d, "--repo", "acme/superlite")
    assert r.returncode == 2
    assert 'home path "/Users/alice"' in r.stdout and 'project "zebra-app"' in r.stdout


@POSIX_ONLY
def test_cli_file_public_refused(env, tmp_path):
    d = draft(tmp_path, "see /Users/alice/x\nzebra-app helper\n")
    r = run(env, tmp_path, "file", "T", "--body-file", d, "--repo", "acme/superlite")
    assert r.returncode == 2
    assert "issue create" not in Path(env["LOG"]).read_text()


@POSIX_ONLY
def test_cli_file_clean_files(env, tmp_path):
    d = draft(tmp_path, "all good\n")
    r = run(env, tmp_path, "file", "T", "--body-file", d, "--repo", "acme/superlite")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "https://github.com/acme/superlite/issues/9"


def test_docs_name_new_commands():
    row = next(ln for ln in (ROOT / "docs" / "tools.md").read_text(encoding="utf-8").splitlines() if ln.startswith("| `feedback` |"))
    for phrase in ("list [--project P] [--session ID] [--since DATE]", "--since VERSION", "--json", "check FILE...",
                   "file TITLE --body-file F", "--allow TEXT", "feedback-allow"):
        assert phrase in row, phrase
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    line = next(ln for ln in agents.splitlines() if ln.startswith("- Triage:"))
    assert "sl feedback check" in line and "sl feedback file" in line


# --- feedback_command_1398 ------------------------------------------------------------------------------------------
# #1398: a rule-block stop row's `command` reaches its auto feedback entry, and triage prints it without changing the grouping.

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
ROW = {"kind": "rule-block", "agent": "coordinator", "tool": "Bash", "target": "src/a.py", "rule": "code", "cwd": "/p",
       "command": "printf x > src/a.py"}
BARE = {k: v for k, v in ROW.items() if k != "command"}


def write(tmp_path, *rows):
    p = tmp_path / "incidents.jsonl"
    p.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return p


def inbox():
    f = Path(os.environ["SUPERLITE_HOME"]) / "feedback.jsonl"
    return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()]


def cli(tmp_path, *args):
    r = subprocess.run([sys.executable, str(ENTRY), "feedback", *args], capture_output=True, text=True,
                       cwd=tmp_path, env=dict(os.environ))
    assert r.returncode == 0, r.stderr
    return r.stdout


def triage(tmp_path, *extra):
    f = tmp_path / "issues.json"
    f.write_text("[]", encoding="utf-8")
    return cli(tmp_path, "triage", "--issues", str(f), *extra)


def log(tmp_path, *rows):
    return finish.log_auto(finish.read_stops(write(tmp_path, *rows), commands=True))


def test_read_stops_default_stays_three_items(tmp_path):
    assert finish.read_stops(write(tmp_path, ROW)) == [("rule-block", "Bash", "src/a.py (rule code, cwd /p)")]


def test_read_stops_with_commands_adds_the_command(tmp_path):
    assert finish.read_stops(write(tmp_path, ROW, BARE), commands=True) == [
        ("rule-block", "Bash", "src/a.py (rule code, cwd /p)", "printf x > src/a.py"),
        ("rule-block", "Bash", "src/a.py (rule code, cwd /p)", "")]


def test_read_stops_command_is_one_line(tmp_path):
    row = dict(ROW, command="printf x\n  > src/a.py")
    assert finish.read_stops(write(tmp_path, row), commands=True)[0][3] == "printf x > src/a.py"


def test_log_auto_entry_holds_the_command(tmp_path):
    assert log(tmp_path, ROW) == 1
    (e,) = inbox()
    assert e["command"] == "printf x > src/a.py"
    assert e["target"] == "src/a.py (rule code, cwd /p)"
    assert "printf" not in e["text"]


def test_log_auto_takes_three_item_stops(tmp_path):
    assert finish.log_auto([("rule-block", "Bash", "src/a.py")]) == 1
    assert "command" not in inbox()[0]


def test_add_auto_scrubs_the_command():
    assert feedback.add_auto("Bash", "rule-block", "src/a.py", "1.7.31", command="rm /Users/x/p/src/a.py") is True
    assert inbox()[-1]["command"] == "rm ~/p/src/a.py"


def test_add_auto_without_command_writes_no_field():
    assert feedback.add_auto("Bash", "rule-block", "src/a.py", "1.7.31") is True
    assert "command" not in inbox()[-1]


def test_finish_main_logs_the_command(tmp_path, capsys):
    from helpers.workflow import finish_out, run_folder
    plan = run_folder(tmp_path / "r", [ROW, dict(ROW, command="rm src/a.py")])
    finish_out(capsys, "--plan", str(plan))
    assert [e.get("command") for e in inbox()] == ["printf x > src/a.py", "rm src/a.py"]


def test_same_target_different_commands_form_one_group(tmp_path):
    assert log(tmp_path, ROW, dict(ROW, command="rm src/a.py")) == 2
    out = triage(tmp_path)
    assert ", 1 groups" in out.splitlines()[0]
    assert out.count("\n## ") == 1 and "## 1. ×2 auto:" in out
    assert '- commands: "printf x > src/a.py"; "rm src/a.py"\n' in out


def test_triage_cuts_commands_after_three(tmp_path):
    assert log(tmp_path, *[dict(ROW, command=f"rm src/a{i}.py") for i in range(5)]) == 5
    out = triage(tmp_path)
    assert '- commands: "rm src/a0.py"; "rm src/a1.py"; "rm src/a2.py" (+2 more)\n' in out


def test_triage_json_group_lists_commands(tmp_path):
    assert log(tmp_path, ROW, dict(ROW, command="rm src/a.py"), dict(ROW, command="rm src/a.py")) == 3
    (g,) = json.loads(triage(tmp_path, "--json"))["groups"]
    assert g["count"] == 3 and g["commands"] == ["printf x > src/a.py", "rm src/a.py"]


def test_group_without_commands_prints_no_line(tmp_path):
    assert log(tmp_path, BARE, BARE) == 2
    out = triage(tmp_path)
    assert "## 1. ×2 auto:" in out and "- commands:" not in out
    (g,) = json.loads(triage(tmp_path, "--json"))["groups"]
    assert g["commands"] == []


def test_hand_written_group_shows_a_joined_blocks_command(tmp_path):
    cli(tmp_path, "add", "the guard refuses src/a.py although the task owns it", "--kind", "bug")
    assert log(tmp_path, ROW) == 1
    out = triage(tmp_path)
    assert out.count("\n## ") == 1 and "## 1. ×2 " in out
    assert '- commands: "printf x > src/a.py"\n' in out
    assert feedback.group_commands(inbox()) == ["printf x > src/a.py"]


def test_add_auto_hides_env_secrets_of_the_command():
    cmd = "GITHUB_TOKEN=abcdef1234567890 PGPASSWORD='two words' API_KEY=$KEY max_tokens=5 rm src/a.py"
    assert feedback.add_auto("Bash", "rule-block", "src/a.py", "1.7.31", command=cmd) is True
    assert inbox()[-1]["command"] == "GITHUB_TOKEN=<secret> PGPASSWORD=<secret> API_KEY=$KEY max_tokens=5 rm src/a.py"


# --- feedback_privacy_1388 ------------------------------------------------------------------------------------------

def hits(*a):
    return feedback_privacy.private_hits(*a)


def test_home_path_and_project():
    assert hits("see /Users/alice/src/zebra-app/x.py\nok", ["zebra-app"]) == [
        (1, "home path", "/Users/alice"), (1, "project", "zebra-app")]


def test_other_home_forms():
    assert hits("C:\\Users\\bob\\x and /home/carol/y") == [
        (1, "home path", "C:\\Users\\bob"), (1, "home path", "/home/carol")]


def test_name_boundaries():
    assert hits("zebra_sync helper", ["zebra"]) == [(1, "project", "zebra")]
    assert hits("zebras and zebra2", ["zebra"]) == []


def test_case_insensitive():
    assert hits("Zebra-App broke", ["zebra-app"]) == [(1, "project", "Zebra-App")]


def test_regex_specials():
    assert hits("the .cfg+ dir", [".cfg+"]) == [(1, "project", ".cfg+")]


def test_same_span_once():
    assert hits("on build-box", ["build-box"], ["build-box"]) == [(1, "host", "build-box")]


def test_short_names_skipped():
    assert hits("wm and ab", ["wm"], ["ab"]) == []


def test_allow():
    assert hits("a small fix", ["small"], [], ["SMALL"]) == []


def test_secret_and_email():
    assert hits("key ghp_abcdefghij1234 mail a.b@example.org") == [
        (1, "secret", "ghp_abcdefghij1234"), (1, "e-mail", "a.b@example.org")]


def test_token_prose_and_tilde():
    assert hits("token estimates rose; see " + "~" + "/notes/a.txt") == []


def test_line_numbers():
    assert hits("a\nb\n/root/x") == [(3, "home path", "/root")]


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("SUPERLITE_HOME", str(h))
    monkeypatch.setattr(socket, "gethostname", lambda: "near-box.local")
    monkeypatch.setenv("SUPERLITE_SSH", "no-such-ssh-program")  # a listed host is unreachable, never the network
    return h


def write_inbox(home, projects, host="build-box"):
    rows = [{"id": f"id{i}", "text": "t", "project": p, "host": host} for i, p in enumerate(projects)]
    (home / "feedback.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")


def test_private_names(home):
    write_inbox(home, ["superlite", "zebra-app", "ab", "acme"])
    (home / "feedback-hosts").write_text("user@far-box  # spare\n", encoding="utf-8")
    assert feedback_privacy.private_names("acme/superlite") == (["ab", "zebra-app"], ["build-box", "far-box", "near-box"])


def test_private_names_no_inbox(home):
    assert feedback_privacy.private_names(None) == ([], ["near-box"])


def ns(**kw):
    d = dict(files=[], repo="acme/superlite", allow=None, title="T", body_file=None)
    d.update(kw)
    return argparse.Namespace(**d)


def draft_privacy(tmp_path, text, name="draft.md"):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return str(p)


def test_check_names_hits(home, tmp_path, capsys, monkeypatch):
    write_inbox(home, ["zebra-app"])
    monkeypatch.chdir(tmp_path)
    draft_privacy(tmp_path, "x /Users/alice\nzebra-app helper")
    assert feedback_privacy.cmd_check(ns(files=["draft.md"])) == 2
    out = capsys.readouterr().out
    assert 'draft.md:1: home path "/Users/alice"' in out
    assert 'draft.md:2: project "zebra-app"' in out
    assert "feedback check: 2 private hits; remove them or pass --allow TEXT" in out


def test_check_clean(home, tmp_path, capsys):
    assert feedback_privacy.cmd_check(ns(files=[draft_privacy(tmp_path, "all good")])) == 0
    assert "feedback check: clean (1 files)" in capsys.readouterr().out


def test_check_allow_file(home, tmp_path, capsys):
    write_inbox(home, ["zebra-app"])
    (home / "feedback-allow").write_text("# fine\nzebra-app\n", encoding="utf-8")
    assert feedback_privacy.cmd_check(ns(files=[draft_privacy(tmp_path, "zebra-app helper")])) == 0


def test_check_unreadable(home, tmp_path, capsys):
    assert feedback_privacy.cmd_check(ns(files=[str(tmp_path / "nope.md")])) == 2
    assert "feedback check: cannot read" in capsys.readouterr().err


@pytest.fixture
def gh(tmp_path, monkeypatch):
    d = tmp_path / "bin"
    d.mkdir()
    log = tmp_path / "gh.log"
    g = d / "gh"
    g.write_text(f"""#!/bin/sh
echo "$*" >> "{log}"
if [ "$1 $2" = "repo view" ]; then
  [ "$FAKE_GH_VIS" = fail ] && exit 1
  echo "$FAKE_GH_VIS"; exit 0
fi
if [ "$1 $2" = "issue create" ]; then
  cat > "{log}.stdin"
  if [ "$FAKE_GH_CREATE" = fail ]; then echo "HTTP 403" >&2; exit 1; fi
  echo https://github.com/acme/superlite/issues/9; exit 0
fi
exit 1
""", encoding="utf-8")
    g.chmod(g.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", str(d) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("FAKE_GH_VIS", "PUBLIC")
    monkeypatch.delenv("FAKE_GH_CREATE", raising=False)
    return log


@POSIX_ONLY
def test_file_public_refused(home, tmp_path, gh, capsys):
    write_inbox(home, ["zebra-app"])
    assert feedback_privacy.cmd_file(ns(body_file=draft_privacy(tmp_path, "ok\nzebra-app here"))) == 2
    err = capsys.readouterr().err
    assert 'line 2: project "zebra-app"' in err and "nothing filed" in err
    assert "issue create" not in gh.read_text()


@POSIX_ONLY
def test_file_title_hit(home, tmp_path, gh, capsys):
    write_inbox(home, ["zebra-app"])
    assert feedback_privacy.cmd_file(ns(title="zebra-app breaks", body_file=draft_privacy(tmp_path, "ok"))) == 2
    assert 'title: project "zebra-app"' in capsys.readouterr().err


@POSIX_ONLY
def test_file_public_clean(home, tmp_path, gh, capsys):
    assert feedback_privacy.cmd_file(ns(body_file=draft_privacy(tmp_path, "all good\n"))) == 0
    assert capsys.readouterr().out.strip() == "https://github.com/acme/superlite/issues/9"
    assert "issue create --repo acme/superlite --title T --body-file -" in gh.read_text()
    assert Path(str(gh) + ".stdin").read_text() == "all good\n"


@POSIX_ONLY
def test_file_private_warns(home, tmp_path, gh, capsys, monkeypatch):
    monkeypatch.setenv("FAKE_GH_VIS", "PRIVATE")
    write_inbox(home, ["zebra-app"])
    assert feedback_privacy.cmd_file(ns(body_file=draft_privacy(tmp_path, "zebra-app"))) == 0
    assert "warning" in capsys.readouterr().err
    assert "issue create" in gh.read_text()


@POSIX_ONLY
def test_file_visibility_unknown(home, tmp_path, gh, capsys, monkeypatch):
    monkeypatch.setenv("FAKE_GH_VIS", "fail")
    write_inbox(home, ["zebra-app"])
    assert feedback_privacy.cmd_file(ns(body_file=draft_privacy(tmp_path, "zebra-app"))) == 2
    assert "treated as public" in capsys.readouterr().err


@POSIX_ONLY
def test_file_create_fails(home, tmp_path, gh, capsys, monkeypatch):
    monkeypatch.setenv("FAKE_GH_CREATE", "fail")
    assert feedback_privacy.cmd_file(ns(body_file=draft_privacy(tmp_path, "fine"))) == 1
    assert "gh issue create failed for acme/superlite (HTTP 403)" in capsys.readouterr().err


def test_file_no_repo(home, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(feedback_privacy.store, "_repo", lambda a: None)
    assert feedback_privacy.cmd_file(ns(repo=None, body_file=draft_privacy(tmp_path, "x"))) == 2
    assert "no GitHub repository (pass --repo)" in capsys.readouterr().err


def test_signatures_typed_1388():
    import inspect

    ph = inspect.signature(feedback_privacy.private_hits)
    assert ph.return_annotation in ("list[tuple[int, str, str]]", list[tuple[int, str, str]])
    assert all("Sequence[str]" in str(ph.parameters[n].annotation) for n in ("names", "hosts", "allow"))
    pn = inspect.signature(feedback_privacy.private_names)
    assert "None" in str(pn.parameters["repo"].annotation)
    assert "tuple[list[str], list[str]]" in str(pn.return_annotation)


@POSIX_ONLY
def test_file_reads_names_once_1388(home, tmp_path, gh, monkeypatch):
    calls = []
    real = feedback_privacy.private_names
    monkeypatch.setattr(feedback_privacy, "private_names", lambda r: calls.append(r) or real(r))
    assert feedback_privacy.cmd_file(ns(body_file=draft_privacy(tmp_path, "all good\n"))) == 0
    assert len(calls) == 1


def remote_ssh(tmp_path, monkeypatch, home, lines):
    """feedback-hosts holds `lines`; the fake ssh serves one entry for far-box and fails for every other host."""
    row = json.dumps({"id": "r1", "text": "t", "project": "zebra-app", "host": "build-box"})
    fake = tmp_path / "fake-ssh"
    fake.write_text(f"#!/bin/sh\ncase \"$1\" in far-box*) echo '{row}';; *) exit 255;; esac\n", encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("SUPERLITE_SSH", str(fake))
    (home / "feedback-hosts").write_text(lines, encoding="utf-8")


@POSIX_ONLY
def test_check_remote_only_project_is_a_hit_1388(home, tmp_path, capsys, monkeypatch):
    remote_ssh(tmp_path, monkeypatch, home, "far-box\n")
    assert feedback_privacy.cmd_check(ns(files=[draft_privacy(tmp_path, "zebra-app on build-box")])) == 2
    out = capsys.readouterr().out
    assert 'project "zebra-app"' in out and 'host "build-box"' in out


@POSIX_ONLY
def test_check_names_unread_hosts_1388(home, tmp_path, capsys, monkeypatch):
    remote_ssh(tmp_path, monkeypatch, home, "far-box\ngone-box\nlost-box\n")
    files = [draft_privacy(tmp_path, "fine"), draft_privacy(tmp_path, "fine too", "b.md")]
    assert feedback_privacy.cmd_check(ns(files=files)) == 0
    got = capsys.readouterr()
    assert "feedback check: clean (2 files); not read: gone-box, lost-box (their names were not checked)" in got.out
    assert got.err.count("host gone-box unreachable") == 1  # one ssh per host, not per file


@POSIX_ONLY
def test_file_warns_unread_host_1388(home, tmp_path, gh, capsys, monkeypatch):
    remote_ssh(tmp_path, monkeypatch, home, "gone-box\n")
    assert feedback_privacy.cmd_file(ns(body_file=draft_privacy(tmp_path, "all good\n"))) == 0
    assert "feedback file: warning: inbox of gone-box not read, its names were not checked" in capsys.readouterr().err
    assert "issue create" in gh.read_text()


def test_private_names_short_form_of_full_host_1388(home):
    (home / "feedback-hosts").write_text("user@far-box.example.org\n192.0.2.7\n", encoding="utf-8")
    assert feedback_privacy.private_names(None)[1] == ["192.0.2.7", "far-box", "far-box.example.org", "near-box"]


def test_longer_host_name_wins_at_same_start_1388():
    got = feedback_privacy.private_hits("on far-box.example.org now", [], ["far-box", "far-box.example.org"])
    assert got == [(1, "host", "far-box.example.org")]


# --- feedback_secret_1533 -------------------------------------------------------------------------------------------
# #1533: a URL's userinfo password is scrubbed, and `has_secret` flags a credential while it passes paths and e-mail addresses.

def test_has_secret_true():
    assert feedback.has_secret("curl -H 'Authorization: Bearer abcdefgh12345678' https://x") is True
    assert feedback.has_secret("git clone https://bob:hunter22@example.com/r.git") is True
    assert feedback.has_secret("GITHUB_TOKEN=abc123def456 gh pr list") is True
    assert feedback.has_secret("echo ghp_abcdefghij1234567890") is True
    assert feedback.has_secret("postgres://admin:s3cr3t@db.local:5432/x") is True


def test_has_secret_false_on_paths_and_mail():
    assert feedback.has_secret("ls /Users/someone/project") is False
    assert feedback.has_secret("cat /home/u/notes.txt") is False
    assert feedback.has_secret("mail bob@example.com") is False
    assert feedback.has_secret("git push origin main") is False
    assert feedback.has_secret("export TOKEN=$OTHER") is False
    assert feedback.has_secret("https://example.com/a:b") is False


def test_scrub_url_userinfo():
    assert feedback.scrub("see https://bob:hunter22@example.com/r") == "see https://<secret>@example.com/r"


def test_scrub_order():
    assert feedback.SCRUB[0][0].pattern.startswith("[A-Za-z]:")
    assert feedback.SCRUB[0][1] == "~"
    assert feedback.SCRUB[1][0].pattern.startswith("/(?:Users|home)")
    assert feedback.SCRUB[1][1] == "~"
    assert "://" in feedback.SCRUB[-2][0].pattern
    assert feedback.SCRUB[-2][1] == r"\1<secret>@"
    assert feedback.SCRUB[-1][1] == "<email>"


# --- feedback_secret_case_1533 --------------------------------------------------------------------------------------
# #1533: the URL scheme matches in any letter case, so `HTTPS://user:pass@host` loses its password too.

def test_url_userinfo_any_case():
    assert feedback.has_secret("git clone HTTPS://bob:hunter22@example.com/r") is True
    assert feedback.has_secret("Postgres://a:b@h") is True
    assert feedback.scrub("see HTTPS://bob:hunter22@example.com/r") == "see HTTPS://<secret>@example.com/r"
