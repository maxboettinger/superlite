"""sl backlog followups drafts each open follow-up as an issue, lints it, files it with --file and marks it (#1411)."""
import os
import stat

import pytest

from backlog_fixtures import APPROVED, batch
from test_backlog_cli import bk, cli, load  # noqa: F401
import backlog as bl
import backlog_followups as bf
import backlog_state as bs
from superlite.backlog import base as _backlog_base  # noqa: E402
import feedback_privacy as fp

REAL_CREATE = bf.create_issue
NOTHING = "; nothing filed (sl backlog followups --file files the clean drafts and marks each filed)\n"
TWO = ["Add a --json flag to owed. Main reads it.", "other repository pix: add a flag"]
BODY = "Add a --json flag to owed. Main reads it.\n\nFollow-up from superlite batch B1 (PR #12, version 1.7.40), owed item B1.f1."
DRAFT = "--- B1.f1 draft\ntitle: Add a --json flag to owed\nbody:\n" + BODY + "\n"
LEFT = "B1.f2 left out: other repository o/pix; the user files it there, then sl backlog owed --drop B1.f2 --reason TEXT\n"
REFUSED = ('B1.f1 refused: home path "/Users/someone", project "zebra-app"; file it by hand without them, '
           'then sl backlog owed --filed B1.f1=KEY, or pass --allow TEXT for a false hit\n')


@pytest.fixture(autouse=True)
def created(monkeypatch, tmp_path):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.delenv("SUPERLITE_FLEET_ROLE", raising=False)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(fp, "private_names", lambda repo: (["zebra-app"], ["devbox"]))
    calls = []

    def create(repo, title, body):
        calls.append((repo, title, body))
        return f"https://github.com/{repo}/issues/77"
    monkeypatch.setattr(bf, "create_issue", create)
    return calls


def seed(bk, *batches, **kw):
    d = {**bs.default(), "repo": "o/r", "batches": list(batches), "approved_ship": APPROVED,
         "round": [b["id"] for b in batches], **kw}
    bs.update(bs.path(bk.root), lambda cur: cur.update(d))


def shipped(followups, **kw):
    return batch("B1", ["B1.py"], "shipped", pr=12, version="1.7.40", followups=followups, **kw)


def test_two_followups_one_other_repository_print_one_draft(bk, capsys, created):
    seed(bk, shipped(TWO))
    assert cli(capsys, "followups") == (0, DRAFT + LEFT + "followups: 1 drafted, 0 refused, 1 left out" + NOTHING)
    assert created == [] and "filed" not in bs.batch(load(bk), "B1")


def test_file_creates_one_issue_and_marks_it(bk, capsys, created):
    seed(bk, shipped(TWO))
    assert cli(capsys, "followups", "--file") == (0, "filed: B1.f1 -> #77 (https://github.com/o/r/issues/77)\n"
                                                  + LEFT + "followups: 1 filed, 0 refused, 1 left out, 0 failed\n")
    assert created == [("o/r", "Add a --json flag to owed", BODY)]
    assert bs.batch(load(bk), "B1")["filed"] == {"f1": "#77"}
    assert cli(capsys, "followups", "--file") == (0, LEFT + "followups: 0 filed, 0 refused, 1 left out, 0 failed\n")
    assert len(created) == 1


def test_private_path_refused_with_lint_line(bk, capsys, created):
    seed(bk, shipped(["Fix the hook in /Users/someone/x for zebra-app."]))
    assert cli(capsys, "followups") == (2, REFUSED + "followups: 0 drafted, 1 refused, 0 left out" + NOTHING)
    assert cli(capsys, "followups", "--file") == (2, REFUSED + "followups: 0 filed, 1 refused, 0 left out, 0 failed\n")
    assert created == [] and "filed" not in bs.batch(load(bk), "B1")


def test_allow_drops_a_false_hit(bk, capsys):
    seed(bk, shipped(["Rename zebra-app in the docs"]))
    rc, out = cli(capsys, "followups", "--allow", "zebra-app")
    assert rc == 0 and out.startswith("--- B1.f1 draft\ntitle: Rename zebra-app in the docs\n")


def test_filed_and_dropped_items_are_not_drafted(bk, capsys):
    seed(bk, shipped(["fix a", "fix b", "fix c"], filed={"f1": "#5"}, dropped={"f2": "dup"}))
    rc, out = cli(capsys, "followups")
    assert rc == 0 and out.startswith("--- B1.f3 draft\n") and "B1.f1" not in out and "B1.f2" not in out


def test_none_open(bk, capsys):
    seed(bk, shipped([], unverified=["check b (#3)"]))
    assert cli(capsys, "followups") == (0, "followups: none open in this round\n")


def test_jira_backlog_still_prints_drafts(bk, capsys):
    seed(bk, shipped(["fix a"]), source={"tracker": "jira"})
    rc, out = cli(capsys, "followups")
    assert rc == 0 and out.startswith("--- B1.f1 draft\ntitle: fix a\n")


@pytest.mark.parametrize("env,kw,line", [
    ({"SUPERLITE_FLEET_WORKER": "1"}, {}, "sl backlog followups --file runs only in the main session"),
    ({}, {"source": {"tracker": "jira"}},
     "followups --file files GitHub issues; this backlog reads Jira: file each draft there, then sl backlog owed --filed ID=KEY"),
    ({}, {"repo": ""}, "no repository in backlog.json; run sl backlog plan first"),
])
def test_file_refusals(bk, capsys, created, monkeypatch, env, kw, line):
    seed(bk, shipped(TWO), **kw)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert cli(capsys, "followups", "--file") == (2, f"refused: {line}\n")
    assert created == []


def test_gh_failure_leaves_the_item_open(bk, capsys, monkeypatch):
    seed(bk, shipped(["fix a"]))

    def boom(repo, title, body):
        raise RuntimeError("gh issue create failed: boom")
    monkeypatch.setattr(bf, "create_issue", boom)
    assert cli(capsys, "followups", "--file") == (
        1, "B1.f1 not filed: gh issue create failed: boom\nfollowups: 0 filed, 0 refused, 0 left out, 1 failed\n")
    assert "filed" not in bs.batch(load(bk), "B1")


def test_unparsable_gh_output_is_not_marked(bk, capsys, monkeypatch):
    seed(bk, shipped(["fix a"]))
    monkeypatch.setattr(bf, "create_issue", lambda repo, title, body: "created")
    assert cli(capsys, "followups", "--file") == (
        1, "B1.f1 filed: created; not marked (no issue number in gh's output)\n"
           "followups: 0 filed, 0 refused, 0 left out, 1 failed\n")
    assert "filed" not in bs.batch(load(bk), "B1")


def test_marking_failure_after_filing_exits_one_with_the_url(bk, capsys, monkeypatch):
    seed(bk, shipped(["fix a"]))

    def gone(bs_, cur, marks):
        raise ValueError("B1.f1 left the round")
    monkeypatch.setattr(_backlog_base, "_mark_filed", gone)
    assert cli(capsys, "followups", "--file") == (
        1, "B1.f1 filed: https://github.com/o/r/issues/77; not marked: B1.f1 left the round\n"
           "followups: 0 filed, 0 refused, 0 left out, 1 failed\n")
    assert "filed" not in bs.batch(load(bk), "B1")


def test_title_of():
    assert bf.title_of("Add a --json flag to owed. Main reads it.") == "Add a --json flag to owed"
    assert bf.title_of("fix a") == "fix a"
    assert bf.title_of("see backlog.md for it") == "see backlog.md for it"
    long = bf.title_of("word " * 40)
    assert long.endswith("...") and len(long) <= 80 and " ..." not in long


def test_other_repository():
    assert bf.other_repository("other repository piX: add a flag") == "piX"
    assert bf.other_repository("Other Repository pix-app : x") == "pix-app"
    assert bf.other_repository("fix the other repository: x") is None


def test_draft_without_pr_or_version():
    item = {"id": "B3.f1", "batch": "B3", "kind": "follow-up", "text": "fix a", "filed": None, "done": False}
    assert bf.draft(item, {"id": "B3", "pr": None, "version": None}) == {
        "id": "B3.f1", "title": "fix a", "body": "fix a\n\nFollow-up from superlite batch B3, owed item B3.f1."}


@pytest.mark.skipif(os.name == "nt", reason="fake gh is an sh script")
def test_create_issue_runs_gh(tmp_path, monkeypatch):
    log = tmp_path / "gh.log"
    g = tmp_path / "bin" / "gh"
    g.parent.mkdir()
    g.write_text(f'#!/bin/sh\necho "$*" >> "{log}"\ncat >> "{log}"\necho https://github.com/o/r/issues/9\n', encoding="utf-8")
    g.chmod(g.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", str(g.parent) + os.pathsep + os.environ["PATH"])
    assert REAL_CREATE("o/r", "a title", "the body") == "https://github.com/o/r/issues/9"
    assert log.read_text(encoding="utf-8") == "issue create --repo o/r --title a title --body-file -\nthe body"
    g.write_text('#!/bin/sh\necho "no auth" >&2\nexit 1\n', encoding="utf-8")
    with pytest.raises(RuntimeError, match="gh issue create failed: no auth"):
        REAL_CREATE("o/r", "t", "b")
