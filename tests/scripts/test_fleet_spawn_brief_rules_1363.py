"""fleet spawn --brief and brief check name every failing rule, parse Output: lines one way and warn on web and simulator asks (#1363)."""
import os
import subprocess
import pytest
from test_fleet import world  # noqa: F401
import fleet  # noqa: E402
import fleet_io  # noqa: E402
import fleet_roles  # noqa: E402

UDID = "0A1B2C3D-0000-1111-2222-333344445555"


def _brief(world, text, name="b.md"):
    b = world.sd / "briefs" / name
    b.parent.mkdir(exist_ok=True)
    b.write_text(text)
    return b


def _capture(monkeypatch):
    got, sent = [], []
    monkeypatch.setattr(fleet, "_spawn", lambda *a, **k: (got.append((a, k)), {"id": "W1"})[1])
    monkeypatch.setattr(fleet.ml, "gate", lambda *a, **k: None)
    monkeypatch.setattr(fleet_io, "send_brief", lambda *a, **k: sent.append((a, k)))
    return got, sent


def _spawn(world, brief, *extra):
    return fleet.main(["spawn", "--brief", str(brief), *extra, "--plan", str(world.sd)])


def test_spawn_prints_every_problem_then_rules(world, capsys, monkeypatch, tmp_path):
    fleet.main(["on"])
    capsys.readouterr()
    got, sent = _capture(monkeypatch)
    out = tmp_path / "outside"
    out.mkdir()
    x = out / "x.txt"
    x.write_text("x")
    b = out / "b.md"
    b.write_text(f"Read {x}.\nWrite {world.sd}/fleet/reports/b.md.\n")
    n = len(world.fh.calls)
    assert _spawn(world, b, "--role", "research", "--machine", "m1") == 2  # a local research brief may name outside paths (#1158)
    lines = capsys.readouterr().err.splitlines()
    assert "is outside the project" in lines[0] and f"{x}; a worker cannot read them" in lines[1]
    assert "fleet/reports/b" in lines[2] and lines[3:] == [fleet_roles.BRIEF_RULES]
    assert got == [] and len(world.fh.calls) == n


def test_brief_not_found_has_no_rules_line(world, capsys):
    fleet.main(["on"])
    capsys.readouterr()
    p = world.sd / "briefs" / "nope.md"
    assert _spawn(world, p) == 2
    assert capsys.readouterr().err == f"error: brief not found: {p.resolve()}\n"
    assert fleet.main(["brief", "check", str(p), "--plan", str(world.sd)]) == 2
    assert capsys.readouterr().err == f"error: brief not found: {p.resolve()}\n"


def test_research_bold_output_gets_edit_rule(world, monkeypatch):
    fleet.main(["on"])
    got, sent = _capture(monkeypatch)
    b = _brief(world, "Look.\n**Output:** r.md\n")
    assert _spawn(world, b, "--role", "research") == 0
    out = got[0][1]["output"]
    assert out == str(world.proj.resolve() / "r.md")
    assert f"Edit(/{out})" in fleet_roles.research_tail(out)


def test_research_bad_output_refused(world, capsys, monkeypatch):
    fleet.main(["on"])
    capsys.readouterr()
    got, sent = _capture(monkeypatch)
    b = _brief(world, "Look.\nOutput: none\n")
    assert _spawn(world, b, "--role", "research") == 2
    err = capsys.readouterr().err
    assert err.startswith("error: research brief ") and "has an Output: line without a file path" in err
    assert err.splitlines()[-1] == fleet_roles.BRIEF_RULES and got == []


def test_writer_bad_output_refused(world, capsys, monkeypatch):
    fleet.main(["on"])
    capsys.readouterr()
    got, sent = _capture(monkeypatch)
    b = _brief(world, "Write.\n**Output:** a table\n")
    assert _spawn(world, b, "--role", "writer") == 2
    err = capsys.readouterr().err
    assert err.startswith("error: writer brief ") and "has an Output: line without a file path: `**Output:** a table`" in err
    assert got == []


def test_writer_without_output_line_keeps_text(world, capsys):
    b = _brief(world, "Write.\n")
    assert fleet.main(["brief", "check", str(b), "--role", "writer", "--plan", str(world.sd)]) == 2
    assert capsys.readouterr().err == f"error: writer brief {b.resolve()} names no Output: <file> line\n{fleet_roles.BRIEF_RULES}\n"


def test_relative_output_in_linked_worktree(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    main, wt = tmp_path / "main", tmp_path / "wt"
    main.mkdir()
    for cmd in (["init", "-q"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"], ["worktree", "add", "-q", str(wt), "-b", "w"]):
        subprocess.run(["git", *cmd], cwd=main, env=env, check=True, capture_output=True)
    sd = wt / ".superlite"
    sd.mkdir()
    b = wt / "b.md"
    b.write_text("Output: docs/research/x.md\n")
    out = fleet.research_output(str(b), fleet.state.project(sd), sd)
    assert out == wt.resolve() / "docs/research/x.md"
    assert f"Edit(/{out})" in fleet_roles.research_tail(str(out))


def test_research_spawn_prints_write_and_web(world, capsys, monkeypatch):
    fleet.main(["on"])
    _capture(monkeypatch)
    b = _brief(world, "Look.\nOutput: notes/r.md\n")
    capsys.readouterr()
    assert _spawn(world, b, "--role", "research") == 0
    assert f"research worker: writes {world.proj.resolve() / 'notes/r.md'}; web: off (#1363)\n" in capsys.readouterr().err
    b = _brief(world, "Look.\n", "c.md")
    assert _spawn(world, b, "--role", "research", "--web") == 0
    assert "research worker: writes nothing; web: on (#1363)\n" in capsys.readouterr().err


def test_spawn_web_warning(world, capsys, monkeypatch):
    fleet.main(["on"])
    got, sent = _capture(monkeypatch)
    b = _brief(world, "Use WebSearch for it.\n")
    capsys.readouterr()
    assert _spawn(world, b, "--role", "research") == 0
    assert fleet_roles.brief_warnings("Use WebSearch for it.\n", "research", False)[0] in capsys.readouterr().err
    assert _spawn(world, b, "--role", "research", "--web") == 0
    assert "warning:" not in capsys.readouterr().err
    assert len(got) == 2


def test_brief_check_web_flag(world, capsys):
    b = _brief(world, "Use WebFetch for it.\n")
    base = ["brief", "check", str(b), "--role", "research", "--plan", str(world.sd)]
    assert fleet.main(base) == 0
    c = capsys.readouterr()
    assert "warning: the brief asks for web access ('WebFetch')" in c.err and c.out.startswith("brief ok:")
    assert fleet.main(base + ["--web"]) == 0
    assert capsys.readouterr().err == ""


def test_checker_udid_warning_and_preface(world, capsys, monkeypatch):
    fleet.main(["on"])
    got, sent = _capture(monkeypatch)
    text = f"Check on {UDID}.\n"
    b = _brief(world, text)
    capsys.readouterr()
    assert _spawn(world, b, "--role", "checker") == 0
    assert fleet_roles.brief_warnings(text, "checker", False)[0] in capsys.readouterr().err
    assert sent[0][1]["preface"].startswith(fleet_roles.checker_preface(text))
