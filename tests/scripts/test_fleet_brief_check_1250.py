"""`sl fleet brief check FILE` prints the refusal lines `fleet spawn --brief` would, writes nothing (#1250); `wait` with several --plan skips the fleet move (#1251)."""
import json
import pytest
from test_fleet import world  # noqa: F401
from test_plan_tools import make_plan  # noqa: F401
import fleet  # noqa: E402
import fleet_io  # noqa: E402
import fleet_roles  # noqa: E402


def _brief(world, text, name="R1.md"):
    b = world.sd / "briefs" / name; b.parent.mkdir(exist_ok=True); b.write_text(text)
    return b


def _outside(tmp_path):
    d = tmp_path / "outside"; d.mkdir(exist_ok=True)
    x = d / "x.txt"; x.write_text("x")
    return d, x


def run(capsys, argv):
    code = fleet.main(argv)
    c = capsys.readouterr()
    return code, c.out, c.err


def _files(sd):
    return sorted((str(p.relative_to(sd)), p.read_bytes()) for p in sd.rglob("*") if p.is_file())


def test_check_passes_clean_brief(world, capsys):
    p = _brief(world, "Do the task.", "ok.md")
    n = len(world.fh.calls)
    code, out, err = run(capsys, ["brief", "check", str(p), "--plan", str(world.sd)])
    assert (code, out, err) == (0, f"brief ok: {p.resolve()} (role implementer)\n", "")
    assert len(world.fh.calls) == n


def test_check_missing_brief(world, capsys):
    p = world.sd / "briefs" / "nope.md"
    code, out, err = run(capsys, ["brief", "check", str(p), "--plan", str(world.sd)])
    assert code == 2 and err == f"error: brief not found: {p.resolve()}\n"


def test_check_matches_spawn_lines(world, capsys, tmp_path):
    fleet.main(["on"]); capsys.readouterr()
    d, x = _outside(tmp_path)
    a = d / "a.md"; a.write_text("Do it.\n")
    b = _brief(world, f"Read {x}.\n", "b.md")
    c = _brief(world, f"Write {world.sd}/fleet/reports/R7.md.\n", "c.md")
    for brief in (a, b, c):
        n = len(world.fh.calls)
        argv = ["--role", "research", "--label", "R7", "--plan", str(world.sd)]
        if brief is not c:
            argv = ["--role", "implementer", "--label", "R7", "--plan", str(world.sd)]
        code1, _, e1 = run(capsys, ["brief", "check", str(brief)] + argv)
        code2, _, e2 = run(capsys, ["spawn", "--brief", str(brief)] + argv)
        assert code1 == 2 and code2 == 2 and e1 == e2 and e1
        assert len(world.fh.calls) == n


def test_check_prints_every_line(world, capsys, tmp_path):
    d, x = _outside(tmp_path)
    b = _brief(world, f"Read {x} and write {world.sd}/fleet/reports/R7.md.\n")
    code, out, err = run(capsys, ["brief", "check", str(b), "--label", "R7", "--plan", str(world.sd)])
    lines = err.splitlines()
    assert code == 2 and len(lines) == 3 and lines[2] == fleet_roles.BRIEF_RULES
    assert "names paths outside the project" in lines[0] and str(x) in lines[0]
    assert "report" in lines[1] or "reports" in lines[1]


def test_check_label_defaults_to_stem(world, capsys):
    b = _brief(world, f"Write {world.sd}/fleet/reports/R8.json.\n", "R8.md")
    code, out, err = run(capsys, ["brief", "check", str(b), "--plan", str(world.sd)])
    assert code == 2 and "reports" in err and "R8" in err


def test_check_research_local(world, capsys, tmp_path):
    d, x = _outside(tmp_path)
    b = _brief(world, f"Read {x}.\n")
    base = ["brief", "check", str(b), "--role", "research", "--plan", str(world.sd)]
    assert run(capsys, base)[0] == 0
    code, out, err = run(capsys, base + ["--machine", "mxn"])
    assert code == 2 and f"{x}; a worker cannot read them" in err


def test_check_lead_not_checked(world, capsys, tmp_path):
    d, x = _outside(tmp_path)
    b = d / "lead.md"; b.write_text(f"Read {x}.\n")
    assert run(capsys, ["brief", "check", str(b), "--role", "lead", "--plan", str(world.sd)])[0] == 0


def test_check_writer_needs_output_line(world, capsys):
    b = _brief(world, "Write something.\n")
    code, out, err = run(capsys, ["brief", "check", str(b), "--role", "writer", "--plan", str(world.sd)])
    assert code == 2 and err == f"error: writer brief {b.resolve()} names no Output: <file> line\n{fleet_roles.BRIEF_RULES}\n"


def test_check_unknown_role(world, capsys):
    b = _brief(world, "Do it.\n")
    code, out, err = run(capsys, ["brief", "check", str(b), "--role", "bogus", "--plan", str(world.sd)])
    assert code == 2 and err.startswith("error: unknown role bogus; use implementer")


def test_check_fleet_off(world, capsys, tmp_path):
    d, x = _outside(tmp_path)
    b = _brief(world, f"Read {x}.\n")
    code, out, err = run(capsys, ["brief", "check", str(b), "--plan", str(world.sd)])
    assert code == 2 and f"{x}; a worker cannot read them" in err


def test_check_writes_nothing(world, capsys):
    fleet.main(["on"]); capsys.readouterr()
    (world.sd / "plan.md").write_text("# P\n\n## Global constraints\n\n- be good\n")
    b = _brief(world, "Do the task.\n", "ok.md")
    before_b, before_f, before_all = b.read_bytes(), (world.sd / "fleet.json").read_bytes(), _files(world.sd)
    n = len(world.fh.calls)
    assert run(capsys, ["brief", "check", str(b), "--plan", str(world.sd)])[0] == 0
    assert b.read_bytes() == before_b and (world.sd / "fleet.json").read_bytes() == before_f
    assert _files(world.sd) == before_all and len(world.fh.calls) == n


def test_wait_two_plans_no_follow(world, monkeypatch, tmp_path):
    sd2 = tmp_path / "proj2" / ".superlite"; sd2.mkdir(parents=True)
    follows, seen = [], []
    monkeypatch.setattr(fleet, "_follow", lambda *a, **k: follows.append(a))
    monkeypatch.setattr(fleet_io, "main", lambda argv: seen.append(list(argv)) or 0)
    argv = ["wait", "--any", "--plan", str(world.sd), "--plan", str(sd2)]
    assert fleet.main(argv) == 0
    assert follows == [] and seen == [argv]
    assert fleet.main(["wait", "--plan", str(world.sd)]) == 0
    assert len(follows) == 1


def test_wait_bad_second_plan(world, monkeypatch, capsys, tmp_path):
    seen = []
    monkeypatch.setattr(fleet_io, "main", lambda argv: seen.append(argv) or 0)
    bad = tmp_path / "nope" / ".superlite"
    code, out, err = run(capsys, ["wait", "--plan", str(world.sd), "--plan", str(bad)])
    assert code == 2 and f"error: --plan {bad}: " in err and seen == []
