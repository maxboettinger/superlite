import sys
from test_backlog_ship import sh, ship, b1, locked, AG  # noqa: F401
from test_backlog_ship_jira_469 import view, issues, quiet, VIEW  # noqa: F401
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import backlog_ship as bsh  # noqa: E402
import backlog_run  # noqa: E402
import backlog_undo  # noqa: E402
import ship_lock  # noqa: E402
from superlite.backlog import shipped as _backlog_shipped  # noqa: E402


def test_follow_up_only_at_line_start():
    assert bsh.note_items("Follow-up: fix a.py\nRuling: x; follow-up (outside B27's files): fix b.py\n")["followups"] == ["fix a.py"]


def test_follow_up_markers_and_batch_id():
    assert bsh.note_items("- Follow-up: one\n* follow-ups: two\nB12 follow-up: three\n**Follow-up:** four\n")["followups"] == ["one", "two", "three", "four"]


def test_continuation_stays_with_its_item():
    notes = "Follow-up: first item.\nFollow-up: second item names backlog.py\nwhich main files as one issue; follow-up for B3: keep it.\nLeft undone: main runs this: x\n"
    got = bsh.note_items(notes)
    assert got["followups"] == ["first item.", "second item names backlog.py which main files as one issue; follow-up for B3: keep it."]
    assert got["undone"] == ["main runs this: x"]


def test_blank_line_ends_continuation():
    assert bsh.note_items("Follow-up: a\n\nloose prose\n")["followups"] == ["a"]
    assert bsh.note_items("Follow-up: a\n# Heading\nmore\n")["followups"] == ["a"]
    assert bsh.note_items("Follow-up: a\nRuling: b\nmore\n")["followups"] == ["a"]


def test_wrapped_keyword_without_colon_stays_and_sibling_bullet_ends():
    """A wrapped line without `keyword:` stays; an unindented list marker ends the item (#1369)."""
    assert bsh.note_items("Follow-up: a\nruling out b\nunverified in prod\n")["followups"] == ["a ruling out b unverified in prod"]
    assert bsh.note_items("- Follow-up: a\n  - sub b\n- other\n* more\n")["followups"] == ["a - sub b"]
    assert bsh.note_items("Follow-up: a\nRuling (lead's): b\n")["followups"] == ["a"]


def test_jira_report_cases():
    assert bsh.jira_report([], ["PIX-3"], ()) == ["jira PIX-3: no step failed, but it is not Done"]
    assert bsh.jira_report(["jira PIX-2: transition failed: boom"], ["PIX-2", 7], ()) == ["jira PIX-2: transition failed: boom"]
    assert bsh.jira_report([], ["PIX-4"], ("PIX-4",)) == []


def _fail(sh, monkeypatch, transition_rc):
    def run(cmd, cwd, timeout=None):
        sh.calls.append(cmd)
        if cmd[:1] == ["maxapp"]:
            return 0, "merged #201\n"
        if cmd[:3] == ["gh", "pr", "view"]:
            return 0, "MERGED\n"
        if cmd[:4] == VIEW:
            return view("new")
        if cmd[:4] == ["acli", "jira", "workitem", "transition"]:
            return transition_rc, "boom\n" if transition_rc else ""
        return 0, ""
    monkeypatch.setattr(bsh, "_run", run)


def test_merge_stores_jira_failed(sh, capsys, quiet, monkeypatch):
    locked(sh, capsys); issues(sh, "PIX-2")
    _fail(sh, monkeypatch, 1)
    rc, out = ship(capsys, "B1", "merge")
    assert rc == 0 and out.endswith("OPEN PIX-2\njira PIX-2: transition failed: boom\n")
    assert b1(sh)["jira_failed"] == ["jira PIX-2: transition failed: boom"] and b1(sh)["open_issues"] == ["PIX-2"]


def test_merge_stores_not_done_jira_failed(sh, capsys, quiet, monkeypatch):
    locked(sh, capsys); issues(sh, "PIX-2")
    _fail(sh, monkeypatch, 0)
    assert ship(capsys, "B1", "merge")[0] == 0
    assert b1(sh)["jira_failed"] == ["jira PIX-2: no step failed, but it is not Done"]


def test_done_stores_jira_failed(sh, capsys, quiet, monkeypatch):
    import types
    monkeypatch.delenv("SUPERLITE_FLEET_ROLE", raising=False); monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.setitem(sys.modules, "superlite.fleet.cli", types.SimpleNamespace(stop=lambda sd, ids: None))
    monkeypatch.setattr(_backlog_shipped, "_run", lambda cmd, cwd, timeout=None: (0, ""))
    issues(sh, "PIX-2", state="parked")
    ship_lock.acquire(sh.lock, {"batch": "B1", "lead": "W1", "agent": AG, "repo": "o/r"}, None, 9_000)
    _fail(sh, monkeypatch, 1)
    rc, out = ship(capsys, "B1", "done", "--pr", "201")
    assert rc == 0 and b1(sh)["jira_failed"] == ["jira PIX-2: transition failed: boom"]
    assert out.count("jira PIX-2: transition failed: boom") == 1


def test_reset_clears_ship_records():
    assert "jira_failed" in backlog_undo.CLEARED and "filed" in backlog_undo.CLEARED


def test_from_main_merge_prints_jira_line_once(sh, capsys, quiet, monkeypatch):
    """merge --from-main prints a failed jira step once, not as the shipped line and again raw (#1369)."""
    import types
    monkeypatch.delenv("SUPERLITE_FLEET_ROLE", raising=False); monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.setitem(sys.modules, "superlite.fleet.cli", types.SimpleNamespace(stop=lambda sd, ids: None))
    monkeypatch.setattr(_backlog_shipped, "_run", lambda cmd, cwd, timeout=None: (0, ""))
    issues(sh, "PIX-2", state="parked")
    _fail(sh, monkeypatch, 1)
    rc, out = ship(capsys, "B1", "merge", "--from-main")
    assert out.count("jira PIX-2: transition failed: boom") == 1, out
