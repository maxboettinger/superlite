"""Printed other-repository follow-ups name <owner>/<repo> (#1386)."""
import pytest

from helpers.backlog import bk as cli_bk, cli  # noqa: F401
from test_backlog_followups_1411 import created, seed, shipped  # noqa: F401
from helpers.backlog import backlog_run_bk as bk, run, running, bs  # noqa: F401
import backlog_followups as bf


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)


def test_other_slug_examples():
    repo = "maxboettinger/superlite"
    assert bf.other_slug("other repository piX: add a flag", repo) == "other repository maxboettinger/piX: add a flag"
    assert bf.other_slug("other repository acme/tool: add a flag", repo) == "other repository acme/tool: add a flag"
    assert bf.other_slug("fix the other repository: x", repo) == "fix the other repository: x"
    assert bf.other_slug("other repository piX: add a flag", "") == "other repository piX: add a flag"


def test_shipped_line_has_slug(bk, capsys):
    running(bk, merged=True, pr=201, version="1.5.8", followups=["other repository piX: add b", "plain one"])
    bs.update(bs.path(bk.root), lambda d: d.__setitem__("repo", "o/r"))
    bk.stops["W1"] = {"t": 2000, "last": "Status: DONE"}
    out = run(capsys, "wait", "--timeout", "0")[1]
    assert "B1 follow-up: other repository o/piX: add b\nB1 follow-up: plain one\n" in out
    assert bs.batch(bs.load(bs.path(bk.root)), "B1")["followups"] == ["other repository piX: add b", "plain one"]


def test_left_out_line_has_slug(cli_bk, capsys):
    seed(cli_bk, shipped(["other repository pix: add a flag"]))
    out = cli(capsys, "followups")[1]
    assert "B1.f1 left out: other repository o/pix; the user files it there, " in out


@pytest.mark.parametrize("name", ["https://github.com/acme/tool", "git@github.com:acme/tool", "the pi fork"])
def test_other_slug_leaves_a_non_name_alone(name):
    text = f"other repository {name}: add a flag"
    assert bf.other_slug(text, "o/r") == text


def test_left_out_line_leaves_a_url_alone(cli_bk, capsys):
    seed(cli_bk, shipped(["other repository https://github.com/acme/tool: add a flag"]))
    out = cli(capsys, "followups")[1]
    assert "B1.f1 left out: other repository https; the user files it there, " in out
