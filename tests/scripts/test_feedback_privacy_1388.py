import argparse
import json
import os
import socket
import stat
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))
import feedback_privacy as fp  # noqa: E402

POSIX_ONLY = pytest.mark.skipif(os.name == "nt", reason="fake gh is an sh script")


def hits(*a):
    return fp.private_hits(*a)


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
    assert fp.private_names("acme/superlite") == (["ab", "zebra-app"], ["build-box", "far-box", "near-box"])


def test_private_names_no_inbox(home):
    assert fp.private_names(None) == ([], ["near-box"])


def ns(**kw):
    d = dict(files=[], repo="acme/superlite", allow=None, title="T", body_file=None)
    d.update(kw)
    return argparse.Namespace(**d)


def draft(tmp_path, text, name="draft.md"):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return str(p)


def test_check_names_hits(home, tmp_path, capsys, monkeypatch):
    write_inbox(home, ["zebra-app"])
    monkeypatch.chdir(tmp_path)
    draft(tmp_path, "x /Users/alice\nzebra-app helper")
    assert fp.cmd_check(ns(files=["draft.md"])) == 2
    out = capsys.readouterr().out
    assert 'draft.md:1: home path "/Users/alice"' in out
    assert 'draft.md:2: project "zebra-app"' in out
    assert "feedback check: 2 private hits; remove them or pass --allow TEXT" in out


def test_check_clean(home, tmp_path, capsys):
    assert fp.cmd_check(ns(files=[draft(tmp_path, "all good")])) == 0
    assert "feedback check: clean (1 files)" in capsys.readouterr().out


def test_check_allow_file(home, tmp_path, capsys):
    write_inbox(home, ["zebra-app"])
    (home / "feedback-allow").write_text("# fine\nzebra-app\n", encoding="utf-8")
    assert fp.cmd_check(ns(files=[draft(tmp_path, "zebra-app helper")])) == 0


def test_check_unreadable(home, tmp_path, capsys):
    assert fp.cmd_check(ns(files=[str(tmp_path / "nope.md")])) == 2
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
    assert fp.cmd_file(ns(body_file=draft(tmp_path, "ok\nzebra-app here"))) == 2
    err = capsys.readouterr().err
    assert 'line 2: project "zebra-app"' in err and "nothing filed" in err
    assert "issue create" not in gh.read_text()


@POSIX_ONLY
def test_file_title_hit(home, tmp_path, gh, capsys):
    write_inbox(home, ["zebra-app"])
    assert fp.cmd_file(ns(title="zebra-app breaks", body_file=draft(tmp_path, "ok"))) == 2
    assert 'title: project "zebra-app"' in capsys.readouterr().err


@POSIX_ONLY
def test_file_public_clean(home, tmp_path, gh, capsys):
    assert fp.cmd_file(ns(body_file=draft(tmp_path, "all good\n"))) == 0
    assert capsys.readouterr().out.strip() == "https://github.com/acme/superlite/issues/9"
    assert "issue create --repo acme/superlite --title T --body-file -" in gh.read_text()
    assert Path(str(gh) + ".stdin").read_text() == "all good\n"


@POSIX_ONLY
def test_file_private_warns(home, tmp_path, gh, capsys, monkeypatch):
    monkeypatch.setenv("FAKE_GH_VIS", "PRIVATE")
    write_inbox(home, ["zebra-app"])
    assert fp.cmd_file(ns(body_file=draft(tmp_path, "zebra-app"))) == 0
    assert "warning" in capsys.readouterr().err
    assert "issue create" in gh.read_text()


@POSIX_ONLY
def test_file_visibility_unknown(home, tmp_path, gh, capsys, monkeypatch):
    monkeypatch.setenv("FAKE_GH_VIS", "fail")
    write_inbox(home, ["zebra-app"])
    assert fp.cmd_file(ns(body_file=draft(tmp_path, "zebra-app"))) == 2
    assert "treated as public" in capsys.readouterr().err


@POSIX_ONLY
def test_file_create_fails(home, tmp_path, gh, capsys, monkeypatch):
    monkeypatch.setenv("FAKE_GH_CREATE", "fail")
    assert fp.cmd_file(ns(body_file=draft(tmp_path, "fine"))) == 1
    assert "gh issue create failed for acme/superlite (HTTP 403)" in capsys.readouterr().err


def test_file_no_repo(home, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(fp.feedback, "_repo", lambda a: None)
    assert fp.cmd_file(ns(repo=None, body_file=draft(tmp_path, "x"))) == 2
    assert "no GitHub repository (pass --repo)" in capsys.readouterr().err


def test_signatures_typed_1388():
    import inspect

    ph = inspect.signature(fp.private_hits)
    assert ph.return_annotation in ("list[tuple[int, str, str]]", list[tuple[int, str, str]])
    assert all("Sequence[str]" in str(ph.parameters[n].annotation) for n in ("names", "hosts", "allow"))
    pn = inspect.signature(fp.private_names)
    assert "None" in str(pn.parameters["repo"].annotation)
    assert "tuple[list[str], list[str]]" in str(pn.return_annotation)


@POSIX_ONLY
def test_file_reads_names_once_1388(home, tmp_path, gh, monkeypatch):
    calls = []
    real = fp.private_names
    monkeypatch.setattr(fp, "private_names", lambda r: calls.append(r) or real(r))
    assert fp.cmd_file(ns(body_file=draft(tmp_path, "all good\n"))) == 0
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
    assert fp.cmd_check(ns(files=[draft(tmp_path, "zebra-app on build-box")])) == 2
    out = capsys.readouterr().out
    assert 'project "zebra-app"' in out and 'host "build-box"' in out


@POSIX_ONLY
def test_check_names_unread_hosts_1388(home, tmp_path, capsys, monkeypatch):
    remote_ssh(tmp_path, monkeypatch, home, "far-box\ngone-box\nlost-box\n")
    files = [draft(tmp_path, "fine"), draft(tmp_path, "fine too", "b.md")]
    assert fp.cmd_check(ns(files=files)) == 0
    got = capsys.readouterr()
    assert "feedback check: clean (2 files); not read: gone-box, lost-box (their names were not checked)" in got.out
    assert got.err.count("host gone-box unreachable") == 1  # one ssh per host, not per file


@POSIX_ONLY
def test_file_warns_unread_host_1388(home, tmp_path, gh, capsys, monkeypatch):
    remote_ssh(tmp_path, monkeypatch, home, "gone-box\n")
    assert fp.cmd_file(ns(body_file=draft(tmp_path, "all good\n"))) == 0
    assert "feedback file: warning: inbox of gone-box not read, its names were not checked" in capsys.readouterr().err
    assert "issue create" in gh.read_text()


def test_private_names_short_form_of_full_host_1388(home):
    (home / "feedback-hosts").write_text("user@far-box.example.org\n192.0.2.7\n", encoding="utf-8")
    assert fp.private_names(None)[1] == ["192.0.2.7", "far-box", "far-box.example.org", "near-box"]


def test_longer_host_name_wins_at_same_start_1388():
    got = fp.private_hits("on far-box.example.org now", [], ["far-box", "far-box.example.org"])
    assert got == [(1, "host", "far-box.example.org")]
