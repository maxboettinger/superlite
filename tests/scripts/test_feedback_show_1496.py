import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = (Path(__file__).resolve().parents[2] / "skills"
          / "subagent-driven-development" / "scripts" / "feedback.py")
POSIX_ONLY = pytest.mark.skipif(os.name == "nt", reason="fake ssh is an sh script")
REMOTE_ID = "abcdefabcdef"
LONG = "start " + "word " * 60 + "the end"
HINT = ("next: 1 of 3 entries cut at 100 characters; sl feedback show <id> [<id> ...] prints an entry in full"
        " (an id prefix works)")


def entry(eid, text, kind="bug", **extra):
    return {"v": 1, "id": eid, "date": "2026-12-01T10:00:00Z", "host": "near-box", "kind": kind, "text": text,
            "version": "1.9.2", "harness": "claude-code", "project": "proj-a", "session": "s1", "plan": "", **extra}


FIXTURE = [
    entry("aaa111000001", LONG),
    entry("aaa111000002", "second entry\nwith a second line", kind="idea"),
    entry("bbb222000003", "third entry", kind="auto", tool="guard", command="rm -rf build"),
]


def setup(tmp_path, entries=FIXTURE, triaged=()):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    (home / "feedback.jsonl").write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
    if triaged:
        (home / "feedback-triaged.json").write_text(json.dumps({"ids": list(triaged)}), encoding="utf-8")
    return home


def run(tmp_path, *args, env=None):
    e = dict(os.environ, SUPERLITE_HOME=str(tmp_path / "home"))
    e.update(env or {})
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True,
                          cwd=tmp_path, env=e, encoding="utf-8")


def blocks(out):
    return [ln[3:] for ln in out.splitlines() if ln.startswith("## ")]


def fake_ssh(tmp_path, body):
    fake = tmp_path / "fake-ssh"
    fake.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    return fake


def remote_ssh(tmp_path):
    remote = entry(REMOTE_ID, "remote slowness in run_tests", kind="slow", host="mini")
    return fake_ssh(tmp_path, f"case \"$*\" in *mini*) echo '{json.dumps(remote)}';; *) exit 255;; esac\n")


def test_show_one_id_prints_the_entry_in_full(tmp_path):
    setup(tmp_path, triaged=["aaa111000001"])
    r = run(tmp_path, "show", "aaa111000001")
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
    setup(tmp_path)
    r = run(tmp_path, "show", "bbb222000003", "aaa111000002")
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[0] == "feedback show: 2 entries"
    assert blocks(r.stdout) == ["bbb222000003", "aaa111000002"]
    assert r.stdout.count("- status: untriaged") == 2
    assert "- tool: guard" in r.stdout.splitlines() and "- command: rm -rf build" in r.stdout.splitlines()
    assert "second entry\nwith a second line" in r.stdout


def test_show_splits_a_space_joined_argument(tmp_path):
    setup(tmp_path)
    r = run(tmp_path, "show", "aaa111000002 bbb222000003")
    assert r.returncode == 0, r.stderr
    assert blocks(r.stdout) == ["aaa111000002", "bbb222000003"]


def test_show_prefix_and_repeat_print_once(tmp_path):
    setup(tmp_path)
    r = run(tmp_path, "show", "bbb", "bbb222000003")
    assert r.returncode == 0, r.stderr
    assert blocks(r.stdout) == ["bbb222000003"]


def test_show_unknown_id(tmp_path):
    setup(tmp_path)
    r = run(tmp_path, "show", "zzz999")
    assert r.returncode == 2
    assert "feedback show: unknown feedback id zzz999" in r.stderr
    assert blocks(r.stdout) == []


def test_show_unknown_and_known(tmp_path):
    setup(tmp_path)
    r = run(tmp_path, "show", "bbb", "zzz999")
    assert r.returncode == 2
    assert blocks(r.stdout) == ["bbb222000003"]
    assert "feedback show: unknown feedback id zzz999" in r.stderr
    assert "bbb" not in r.stderr


def test_show_ambiguous_prefix(tmp_path):
    setup(tmp_path)
    r = run(tmp_path, "show", "aaa111")
    assert r.returncode == 2
    assert ("feedback show: ambiguous feedback id aaa111: matches 2 entries: aaa111000001, aaa111000002"
            in r.stderr)
    assert blocks(r.stdout) == []


def test_show_ambiguous_caps_at_five(tmp_path):
    setup(tmp_path, [entry(f"ccc00000000{i}", f"entry {i}") for i in range(1, 8)])
    r = run(tmp_path, "show", "ccc")
    assert r.returncode == 2
    assert ("matches 7 entries: ccc000000001, ccc000000002, ccc000000003, ccc000000004, ccc000000005 (+2 more)"
            in r.stderr)


def test_show_no_ids(tmp_path):
    setup(tmp_path)
    r = run(tmp_path, "show", " ")
    assert r.returncode == 2
    assert "feedback show: no feedback ids given" in r.stderr


@POSIX_ONLY
def test_show_reads_a_host_for_an_id_not_found_here(tmp_path):
    setup(tmp_path)
    r = run(tmp_path, "show", REMOTE_ID, "--host", "mini", env={"SUPERLITE_SSH": str(remote_ssh(tmp_path))})
    assert r.returncode == 0, r.stderr
    assert blocks(r.stdout) == [REMOTE_ID]
    assert "- host: mini" in r.stdout.splitlines()
    assert r.stdout.splitlines()[-1] == "remote slowness in run_tests"


@POSIX_ONLY
def test_show_local_id_starts_no_ssh(tmp_path):
    setup(tmp_path)
    fake = fake_ssh(tmp_path, f"touch '{tmp_path / 'ssh-ran'}'\nexit 255\n")
    r = run(tmp_path, "show", "bbb", "--host", "mini", env={"SUPERLITE_SSH": str(fake)})
    assert r.returncode == 0, r.stderr
    assert not (tmp_path / "ssh-ran").exists()


@POSIX_ONLY
def test_show_unknown_names_the_searched_hosts(tmp_path):
    setup(tmp_path)
    fake = fake_ssh(tmp_path, "exit 255\n")
    r = run(tmp_path, "show", "zzz999", "--host", "gone", env={"SUPERLITE_SSH": str(fake)})
    assert r.returncode == 2
    assert "feedback show: unknown feedback id zzz999 (searched hosts: gone)" in r.stderr


def test_list_hint_only_when_cut(tmp_path):
    setup(tmp_path)
    assert run(tmp_path, "list").stdout.splitlines()[-1] == HINT
    setup(tmp_path, [entry("ddd000000001", "short text")])
    out = run(tmp_path, "list").stdout
    assert out.splitlines()[-1].startswith("ddd000000001  ")
    assert "feedback show" not in out


def test_show_is_documented():
    doc = (Path(__file__).resolve().parents[2] / "src/superlite/feedback/cli.py").read_text(encoding="utf-8")
    assert "feedback.py show ID... [--host H]..." in doc
    r = subprocess.run([sys.executable, str(SCRIPT), "show", "--help"], capture_output=True, text=True)
    assert r.returncode == 0 and "--host" in r.stdout
