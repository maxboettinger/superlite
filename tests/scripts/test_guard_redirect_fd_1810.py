"""The Refused command line keeps a write redirect's fd number as written (#1810)."""
import json
import sys

import pytest

from test_guard_rm_dir_421 import P, refused, run_main  # noqa: F401
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import guard_judge as gj  # noqa: E402
import guard_lex as gl  # noqa: E402
from guard_types import Redirect  # noqa: E402


def _r(text):
    return gl.split(text)[0]


@pytest.mark.parametrize("text,fd", [("a 2> b", "2"), ("a 10>b", "10"), ("a {fd}> b", "{fd}"), ("a > b", "")])
def test_lex_fd_glued(text, fd):
    seg = _r(text)
    assert seg.redirects[0].fd == fd and seg.words == ["a"]


@pytest.mark.parametrize("text,words", [("a 2 > b", ["a", "2"]), ('a "2"> b', ["a", "2"]), ("a x2> b", ["a", "x2"])])
def test_lex_fd_not_glued(text, words):
    seg = _r(text)
    assert seg.redirects[0].fd == "" and seg.words == words


@pytest.mark.parametrize("target,spaced", [("1-", False), ("1--", True), ("-", False), ("12", False), ("--", True)])
def test_redir_text_dup_target(target, spaced):
    r = Redirect(">&", target)
    assert gj._redir_text(r) == (f">& {target}" if spaced else f">&{target}")


def test_lex_fd_equality_unchanged():
    assert Redirect(">", "b", fd="2") == Redirect(">", "b")


@pytest.mark.parametrize("cmd", [
    "echo hi > src/a.py 2> err.log",
    "echo hi > src/a.py 2>&1",
    "echo hi 2>&- > src/a.py",
    "echo hi > src/a.py 2>&1-",
    "echo hi >&2 > src/a.py",
    "echo hi {fd}> src/a.py",
    "echo hi &> src/a.py",
    "echo hi > src/a.py",
])
def test_refused_line_keeps_fd(P, monkeypatch, capsys, cmd):  # noqa: F811
    rc, lines = run_main(P, monkeypatch, capsys, cmd)
    assert rc == 2 and refused(lines) == [gj.REFUSED.format(cmd)]


def test_incident_command_keeps_fd(P, monkeypatch, capsys):  # noqa: F811
    rc, _ = run_main(P, monkeypatch, capsys, "echo hi > src/a.py 2> err.log")
    rows = [json.loads(x) for x in (P / ".superlite" / "incidents.jsonl").read_text().splitlines()]
    assert rc == 2 and rows[-1]["command"] == "echo hi > src/a.py 2> err.log" and rows[-1]["target"] == "src/a.py"
