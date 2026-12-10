"""sl backlog add B <issues>: main adds issues to an unshipped batch (#1389)."""
import sys
import types

import pytest

from backlog_fixtures import batch
from test_backlog_cli import bk, cli, load  # noqa: F401
from test_backlog_ship import AG, sh, ship  # noqa: F401
import backlog as bl
import backlog_run
import backlog_state as bs
import ship_lock
from superlite.backlog import base as _backlog_base  # noqa: E402
from superlite.backlog import shipped as _backlog_shipped  # noqa: E402


@pytest.fixture(autouse=True)
def main_session(monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.delenv("SUPERLITE_FLEET_ROLE", raising=False)


def seed(bk, batches, source=None, **kw):
    def fn(d):
        d.update({"batches": batches, **kw})
        if source:
            d["source"] = {"tracker": source}
    bs.update(bs.path(bk.root), fn)


def raw(bk):
    return bs.path(bk.root).read_bytes()


def test_add_to_running_batch(bk, capsys):
    seed(bk, [batch("B1", ["a.py"], "running", issues=[5])], "github")
    rc, out = cli(capsys, "add", "b1", "#7,8")
    assert (rc, out) == (0, "added #7 #8 to B1 (running); its merge closes or moves them; its lead's brief predates them: "
                            "sl backlog tell B1 --text T tells the lead\n")
    assert bs.batch(load(bk), "B1")["issues"] == [5, 7, 8]


def test_add_single_and_planned_messages(bk):
    d = {"batches": [{"id": "B1", "state": "running", "issues": [5]}], "source": {"tracker": "github"}}
    assert bl.add_issues(d, "B1", "#7") == ("added #7 to B1 (running); its merge closes or moves it; its lead's brief predates it: "
                                            "sl backlog tell B1 --text T tells the lead")
    assert d["batches"][0]["issues"] == [5, 7]
    d = {"batches": [{"id": "B1", "state": "planned", "issues": ["PIX-1"]}], "source": {"tracker": "jira"}}
    assert bl.add_issues(d, "B1", "pix-9") == "added PIX-9 to B1 (planned); its lead brief lists it"
    assert d["batches"][0]["issues"] == ["PIX-1", "PIX-9"]


@pytest.mark.parametrize("source,argv,line", [
    ("github", ("B9", "7"), "unknown batch B9"),
    ("github", ("B2", "7"), "B2 is shipped; sl backlog plan --issues 7 --add plans the issue"),
    ("github", ("B3", "7"), "B3 already merged PR #40; sl backlog plan --issues 7 --add plans the issue"),
    ("github", ("B1", "#5"), "#5 is in B1 (running)"),
    ("github", ("B1", "9"), "#9 is skipped; sl backlog unskip 9 takes it back"),
    ("jira", ("B1", "7"), "#7 is a GitHub number, but this backlog reads Jira"),
    ("github", ("B1", "PIX-1"), "PIX-1 is a Jira key, but this backlog reads GitHub"),
    ("github", ("B1", "x!"), "not a GitHub issue number or Jira key: x!"),
    ("github", ("B1", " , "), "no issue to add"),
])
def test_add_refusals(bk, capsys, source, argv, line):
    seed(bk, [batch("B1", ["a.py"], "running", issues=[5]), batch("B2", ["b.py"], "shipped"),
              batch("B3", ["c.py"], "running", merged=True, pr=40)], source, skipped=[9])
    before = raw(bk)
    assert cli(capsys, "add", *argv) == (2, f"refused: {line}\n")
    assert raw(bk) == before


def test_add_main_only(bk, capsys, monkeypatch):
    seed(bk, [batch("B1", ["a.py"], "running", issues=[5])])
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W3")
    assert cli(capsys, "add", "B1", "7") == (2, "refused: sl backlog add runs only in the main session\n")


def test_add_drops_outside_entry(bk, capsys):
    seed(bk, [batch("B1", ["a.py"], issues=[5])], outside=[{"number": 7, "title": "t", "author": "eve"},
                                                          {"number": 8, "title": "u", "author": "eve"}])
    assert cli(capsys, "add", "B1", "7")[0] == 0
    assert [o["number"] for o in load(bk)["outside"]] == [8]


def test_added_key_is_transitioned_at_ship(sh, capsys, monkeypatch):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_WORKER"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(_backlog_base, "_root", lambda: sh.root)
    monkeypatch.setitem(sys.modules, "superlite.fleet.cli", types.SimpleNamespace(stop=lambda sd, ids: None))
    monkeypatch.setattr(_backlog_shipped, "project_cleanup", lambda *a: None)
    monkeypatch.setattr(_backlog_shipped, "_run", lambda cmd, cwd, timeout=None: (0, ""))
    bs.update(bs.path(sh.root), lambda d: (d.update({"source": {"tracker": "jira"}}),
                                           bs.batch(d, "B1").update({"issues": ["PIX-1"]})))
    assert cli(capsys, "add", "B1", "PIX-9")[0] == 0
    ship_lock.acquire(sh.lock, {"batch": "B1", "lead": "W1", "agent": AG, "repo": "o/r"}, None, 9_000)
    sh.replies = {"gh pr view": (0, "MERGED\n"),
                  "acli jira workitem view": (0, '{"fields": {"status": {"statusCategory": {"key": "new"}}}}')}
    assert ship(capsys, "B1", "done", "--pr", "5")[0] == 0
    assert ["acli", "jira", "workitem", "transition", "--key", "PIX-9", "--status", "Done", "--yes"] in sh.calls


def test_help_lists_add(capsys):
    with pytest.raises(SystemExit):
        bl.main(["--help"])
    assert "add issues to an unshipped batch" in capsys.readouterr().out


def test_add_names_only_commands_the_state_accepts():
    d = {"batches": [{"id": "B1", "state": "parked", "lead": None, "issues": [5]}]}
    assert bl.add_issues(d, "B1", "7") == "added #7 to B1 (parked); its lead brief lists it"
    d["batches"][0]["lead"] = "W1"  # tell refuses a parked batch; the next start rewrites the brief
    assert bl.add_issues(d, "B1", "8") == "added #8 to B1 (parked); its lead brief lists it"
    d["batches"][0]["state"] = "needs_decision"
    assert bl.add_issues(d, "B1", "9") == ("added #9 to B1 (needs_decision); its merge closes or moves it; its lead's brief predates it: "
                                           "sl backlog answer B1 --file F first, then sl backlog tell B1 --text T tells the lead")
