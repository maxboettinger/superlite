"""`--role researcher` is `research`; an unknown role is refused before any brief check (#1574)."""
import json
import pytest
from helpers.fleet import world  # noqa: F401
import fleet  # noqa: E402
import fleet_io  # noqa: E402
import fleet_roles  # noqa: E402

_REAL = fleet.brief_problems
UNKNOWN = "error: unknown role writter; use implementer, fixer, package-reviewer, final-reviewer, research, checker, writer"


def _brief(world, tmp_path):
    other = tmp_path / "other"; other.mkdir(exist_ok=True); (other / "spec.md").write_text("s")
    b = world.sd / "briefs" / "R1.md"; b.parent.mkdir(exist_ok=True)
    b.write_text(f"Read {other}/spec.md.\n")
    return b


def _spawn(world, role, b, monkeypatch, capsys):
    monkeypatch.setattr(fleet_io, "send_brief", lambda *a, **k: None)
    problems = []
    real = _REAL
    monkeypatch.setattr(fleet, "brief_problems", lambda *a, **k: problems.append(a[2]) or real(*a, **k))
    code = fleet.main(["spawn", "--role", role, "--brief", str(b), "--plan", str(world.sd)])
    c = capsys.readouterr()
    return code, c.out, c.err, problems


def test_researcher_alias_spawn_matches_research(world, tmp_path, monkeypatch, capsys):
    fleet.main(["on"]); capsys.readouterr()
    b = _brief(world, tmp_path)
    seen = []
    monkeypatch.setattr(fleet, "spawn", lambda *a, **k: seen.append(k["role"]) or {"id": "W1"})
    r1 = _spawn(world, "researcher", b, monkeypatch, capsys)
    r2 = _spawn(world, "research", b, monkeypatch, capsys)
    assert r1[0] == r2[0] == 0 and r1[3] == r2[3] == ["research"] and "brief rules" not in r1[2]
    assert seen == ["research", "research"]


def test_spawn_researcher_stores_research_role(world, tmp_path, monkeypatch, capsys):
    fleet.main(["on"]); capsys.readouterr()
    b = _brief(world, tmp_path)
    monkeypatch.setattr(fleet_io, "send_brief", lambda *a, **k: None)
    monkeypatch.setattr(fleet, "_placed", lambda *a, **k: None)
    assert fleet.main(["spawn", "--role", "researcher", "--brief", str(b), "--plan", str(world.sd)]) == 0
    workers = json.loads((world.sd / "fleet.json").read_text())["workers"]
    assert [w["role"] for w in workers.values()] == ["research"]


def test_brief_check_researcher_alias(world, tmp_path, capsys):
    b = _brief(world, tmp_path)
    code = fleet.main(["brief", "check", str(b), "--role", "researcher", "--plan", str(world.sd)])
    c = capsys.readouterr()
    assert code == 0 and c.out == f"brief ok: {b.resolve()} (role research)\n"


def test_unknown_role_refused_before_brief_check(world, tmp_path, monkeypatch, capsys):
    fleet.main(["on"]); capsys.readouterr()
    b = _brief(world, tmp_path)
    code, out, err, problems = _spawn(world, "writter", b, monkeypatch, capsys)
    assert code == 2 and err.splitlines()[0] == UNKNOWN and "brief rules (#1363)" not in err and problems == [] and out == ""


def test_role_error_matches_launch():
    with pytest.raises(ValueError) as e:
        fleet_roles.launch("x", None, {})
    assert fleet_roles.role_error("x") == "error: " + str(e.value)
    assert fleet_roles.role_error("writter") == UNKNOWN
    assert fleet_roles.role_error("research") is None and fleet_roles.role_error("lead") is None


def test_canon_role_values():
    assert fleet_roles.ROLE_ALIASES == {"researcher": "research"}
    assert [fleet_roles.canon_role(r) for r in ("researcher", "research", "lead")] == ["research", "research", "lead"]
