"""#1282: a lead adds notes after its merge with `sl backlog ship B notes --add`; the record, B.notes.md, the summary and wait's shipped line show them."""
import sys, types
import pytest
from helpers.backlog import sh, ship, b1, locked  # noqa: F401
from helpers.backlog import backlog_run_bk as bk, run, running  # noqa: F401
from helpers import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import backlog_ship as bsh  # noqa: E402
import backlog_state as bs  # noqa: E402

ROOT = SCRIPTS.parents[2]


def merged(sh, capsys, notes="Ruling: x\nFollow-up: y\n"):
    locked(sh, capsys)
    (sh.wt / ".superlite").mkdir(exist_ok=True); (sh.wt / ".superlite" / "notes.md").write_text(notes)
    sh.replies = {"maxapp ship": (0, "merged #201 as abc\n")}
    assert ship(capsys, "B1", "merge")[0] == 0


def test_add_appends_to_the_notes_and_the_record(sh, capsys):
    merged(sh, capsys)
    rc, out = ship(capsys, "B1", "notes", "--add", "Release: v1.2.0 tagged, store build 45 uploaded",
                   "--add", "Left undone: main runs this: maxapp release --store")
    assert rc == 0 and out == ("B1 note added: Release: v1.2.0 tagged, store build 45 uploaded\n"
                               "B1 note added: Left undone: main runs this: maxapp release --store\n")
    assert (sh.sd / "backlog" / "B1.notes.md").read_text() == (
        "Ruling: x\nFollow-up: y\nRelease: v1.2.0 tagged, store build 45 uploaded\nLeft undone: main runs this: maxapp release --store\n")
    rec = b1(sh)
    assert rec["followups"] == ["y"] and rec["undone"] == ["main runs this: maxapp release --store"]
    assert rec["late"] == ["Release: v1.2.0 tagged, store build 45 uploaded"]


def test_add_rewrites_the_summary(sh, capsys, monkeypatch):
    merged(sh, capsys)
    seen = []
    monkeypatch.setitem(sys.modules, "superlite.backlog.brief", types.SimpleNamespace(
        summary=lambda b, notes: seen.append(notes) or f"S {b['pr']}\n", scope_rulings=lambda n: []))
    assert ship(capsys, "B1", "notes", "--add", "Ruling: [scope] gate run by hand")[0] == 0
    assert seen == ["Ruling: x\nFollow-up: y\nRuling: [scope] gate run by hand\n"]
    assert (sh.sd / "backlog" / "B1.md").read_text() == "S 201\n"
    assert b1(sh)["scope"] == ["gate run by hand"] and b1(sh)["late"] == ["Ruling: [scope] gate run by hand"]


def test_add_without_earlier_notes_creates_the_file(sh, capsys):
    locked(sh, capsys); sh.replies = {"maxapp ship": (0, "merged #201 as abc\n")}
    assert ship(capsys, "B1", "merge")[0] == 0
    assert ship(capsys, "B1", "notes", "--add", "Follow-up: tag v2 by hand")[0] == 0
    assert (sh.sd / "backlog" / "B1.notes.md").read_text() == "Follow-up: tag v2 by hand\n"
    assert b1(sh)["followups"] == ["tag v2 by hand"] and b1(sh).get("late", []) == []


def test_add_after_notes_without_a_final_newline(sh, capsys):
    merged(sh, capsys, notes="Ruling: x")
    assert ship(capsys, "B1", "notes", "--add", "Release:\n  gate green")[0] == 0
    assert (sh.sd / "backlog" / "B1.notes.md").read_text() == "Ruling: x\nRelease: gate green\n"


def test_add_refusals(sh, capsys, monkeypatch):
    assert ship(capsys, "B1", "notes", "--add", "x") == (2, "refused: B1 is not merged yet: write the line into .superlite/notes.md; merge reads it\n")
    merged(sh, capsys)
    assert ship(capsys, "B1", "notes", "--add", "Kind: design") == (2, "refused: a Kind: design line acts only before the merge; nothing written\n")
    assert ship(capsys, "B1", "notes", "--add", " \x07 ") == (2, "refused: --add needs text\n")
    assert ship(capsys, "B1", "lock", "--add", "x") == (2, "refused: --add goes only with notes\n")
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W2")
    assert ship(capsys, "B1", "notes", "--add", "x") == (2, "refused: sl backlog ship B1 notes --add runs only in its lead W1\n")
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W1")
    bs.update(bs.path(sh.root), lambda d: bs.batch(d, "B1").update({"state": "shipped"}))
    assert ship(capsys, "B1", "notes", "--add", "x") == (2, "refused: B1 is shipped and its wait line is out; nothing written\n")
    assert (sh.sd / "backlog" / "B1.notes.md").read_text() == "Ruling: x\nFollow-up: y\n"


def test_plain_notes_still_prints_for_anyone(sh, capsys, monkeypatch):
    merged(sh, capsys)
    assert ship(capsys, "B1", "notes", "--add", "Release: done")[0] == 0
    monkeypatch.delenv("SUPERLITE_FLEET_ROLE")
    assert ship(capsys, "B1", "notes") == (0, "Ruling: x\nFollow-up: y\nRelease: done\n")


def test_shipped_line_shows_late_notes(bk, capsys, monkeypatch):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)
    running(bk, merged=True, pr=201, version="1.5.8", followups=["file docs"], late=["Release: v1.5.8 tagged", "Ruling: gate green"])
    bk.stops["W1"] = {"t": 2000, "last": "Status: DONE"}
    s = bk.sd / "backlog" / "B1.md"
    assert run(capsys, "wait", "--timeout", "0") == (0, f"B1 shipped PR #201 1.5.8 summary={s} followups=1 late=2\n"
                                                       "B1 follow-up: file docs\nB1 late note: Release: v1.5.8 tagged\n"
                                                       "B1 late note: Ruling: gate green\n")


def _raises(exc):
    def f(start):
        raise exc
    return f


@pytest.mark.parametrize("exc", [FileNotFoundError(2, "gone"), RuntimeError("not in a git repository")])
def test_root_falls_back_to_the_parent_run(tmp_path, monkeypatch, exc):
    import backlog_state
    main_sd = tmp_path / "main" / ".superlite"; main_sd.mkdir(parents=True)
    monkeypatch.setattr(backlog_state, "main_root", _raises(exc))
    monkeypatch.setenv("SUPERLITE_FLEET_PARENT_DIR", str(main_sd))
    with pytest.raises(type(exc)):
        bsh._root()
    (main_sd / "backlog.json").write_text("{}")
    assert bsh._root() == (tmp_path / "main").resolve()
    monkeypatch.delenv("SUPERLITE_FLEET_PARENT_DIR")
    with pytest.raises(type(exc)):
        bsh._root()


def test_docs_name_notes_add():
    tools = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8")
    assert "| `backlog_ship` notes --add (#1282) |" in tools
    main_md = (SCRIPTS.parent / "backlog-main.md").read_text(encoding="utf-8")
    assert "`B late note: <text>`" in main_md and "` late=N`" in main_md
