"""#1472: spawn and brief check warn on a missing run-folder copy; the outside-path refusal names the other checkout."""
import pytest

from test_fleet import SCRIPTS  # noqa: F401
from helpers.fleet import world  # noqa: F401
from test_fleet_brief_outside_1015 import _brief, _other, roots  # noqa: F401
import fleet  # noqa: E402
import fleet_io  # noqa: E402


def warning(named, sd):
    return f"warning: the brief names {named}, which does not exist under {sd}/briefs/: create the copy before the worker needs it, or drop the path (#1472)"


@pytest.fixture
def stub(monkeypatch):
    monkeypatch.setattr(fleet, "spawn", lambda *a, **k: {"id": "W1"})
    monkeypatch.setattr(fleet_io, "send_brief", lambda *a, **k: None)


def spawn(world, brief):
    return fleet.main(["spawn", "--role", "research", "--brief", str(brief), "--plan", str(world.sd)])


def test_spawn_warns_on_a_missing_copy(world, stub, capsys):
    fleet.main(["on"])
    sd = world.sd.resolve()
    brief = _brief(world, f"Read {sd}/briefs/ctx.md first, then {sd}/briefs/ctx.md.\n")
    assert spawn(world, brief) == 0
    assert capsys.readouterr().err.count(warning(f"{sd}/briefs/ctx.md", sd)) == 1


def test_relative_copy_warns(world, stub, capsys):
    fleet.main(["on"])
    brief = _brief(world, "Read .superlite/briefs/ctx.md.\n")
    assert spawn(world, brief) == 0
    assert warning(".superlite/briefs/ctx.md", world.sd.resolve()) in capsys.readouterr().err


def test_silent_cases(world, stub, capsys):
    fleet.main(["on"])
    sd = world.sd.resolve()
    _brief(world, "x", "have.md")
    brief = _brief(world, f"Output: {sd}/briefs/out.md\nWrite your notes to {sd}/briefs/out.md.\nRead {sd}/briefs/have.md.\n"
                          f"```\n{sd}/briefs/fenced.md\n```\nDo not touch: {sd}/briefs/off.md\n"
                          f"Template: {sd}/briefs/<label>.md and <sd>/briefs/<label>.md\nSee {sd}/reports/r.md.\n")
    assert spawn(world, brief) == 0
    assert "which does not exist under" not in capsys.readouterr().err


def test_missing_copies_values(tmp_path):
    sd = tmp_path / ".superlite"; (sd / "briefs").mkdir(parents=True)
    text = f"Read {sd}/briefs/ctx.md first."
    assert fleet.missing_copies(text, sd, tmp_path) == [f"{sd}/briefs/ctx.md"]
    (sd / "briefs" / "ctx.md").write_text("x")
    assert fleet.missing_copies(text, sd, tmp_path) == []
    both = f"Read .superlite/briefs/c.md.\nOutput: {sd}/briefs/out.md"
    assert fleet.missing_copies(both, sd, tmp_path) == [".superlite/briefs/c.md"]


def test_brief_check_warns_and_passes(world, capsys):
    brief = _brief(world, "Read .superlite/briefs/ctx.md.\n")
    assert fleet.main(["brief", "check", str(brief), "--role", "research", "--plan", str(world.sd)]) == 0
    c = capsys.readouterr()
    assert warning(".superlite/briefs/ctx.md", world.sd.resolve()) in c.err and "brief ok:" in c.out


def test_refusal_names_the_other_checkout(world, capsys, tmp_path):
    fleet.main(["on"])
    other = _other(tmp_path).resolve(); (other / ".git").mkdir(); (other / "a.md").write_text("a")
    brief = _brief(world, f"Read {other}/a.md.\n")
    assert fleet.main(["spawn", "--role", "implementer", "--brief", str(brief), "--plan", str(world.sd)]) == 2
    err = capsys.readouterr().err
    assert f"lies in the git checkout {other}" in err and f"sl fleet spawn --plan {other}/.superlite" in err


def test_hint_text(tmp_path):
    o = (tmp_path / "o").resolve(); (o / ".git").mkdir(parents=True)
    sd = tmp_path / "r" / ".superlite"; sd.mkdir(parents=True)
    assert fleet.checkout_hint([f"{o}/a.md"], sd) == (f"; {o}/a.md lies in the git checkout {o}: brief a worker there with sl fleet on --plan {o}/.superlite, "
                                                      f"the brief under {o}/.superlite/briefs/ and sl fleet spawn --plan {o}/.superlite (#1472)")


def test_refusal_without_checkout_is_unchanged():
    assert fleet.outside_error("brief", "/x", ["/a"], "/r/.superlite").endswith("fenced code blocks are not checked (#1219)")


def test_main_checkout_gets_no_hint(tmp_path):
    main = (tmp_path / "main").resolve(); gitdir = main / ".git" / "worktrees" / "wt"; gitdir.mkdir(parents=True)
    (gitdir / "commondir").write_text("../..\n")
    wt = tmp_path / "wt"; sd = wt / ".superlite"; sd.mkdir(parents=True)
    (wt / ".git").write_text(f"gitdir: {gitdir}\n")
    assert fleet.main_checkout(wt) == main
    assert fleet.checkout_hint([f"{main}/a.md", f"{wt}/b.md"], sd) == ""
