"""`fleet send --brief` holds a brief to the worker's fixed rules and prints every refusal (#1363)."""
from helpers.fleet import io, fleet_io_world as world  # noqa: F401  (world is a fixture)
from test_fleet_send_brief_outside_1024 import _brief, _other, prompts, setw
import fleet  # noqa: E402
import fleet_roles  # noqa: E402

UDID = "0A1B2C3D-0000-1111-2222-333344445555"


def research(world, output=None, web=False, tier=None):
    argv = ["claude", *fleet_roles.research_tail(str(output) if output else None, web)]
    kw = {"tier": tier} if tier else {}
    setw(world, "W1", role="research", launch={"argv": argv}, **kw)


def refusal(world, brief, target, may, extra=""):
    return (f"error: W1 cannot write {target}: a research worker's write rule is fixed at spawn and W1 may write {may}; start one for this brief: "
            f"sl fleet spawn --role research{extra[0] if extra else ''} --brief {brief.resolve()} --plan {world.sd.resolve()}{extra[1] if extra else ''} (#1363)")


def test_send_refuses_output_without_write_rule(world, capsys):
    research(world)
    setw(world, "W1", tier=None)
    b = _brief(world, "Output: r.md\n")
    assert io.main(["send", "W1", "--brief", str(b)]) == 2
    err = capsys.readouterr().err
    assert err.splitlines() == [refusal(world, b, world.proj.resolve() / "r.md", "nothing"), fleet_roles.BRIEF_RULES]
    assert prompts(world) == []


def test_send_same_output_passes(world):
    research(world, world.proj.resolve() / "r.md")
    b = _brief(world, "Output: r.md\n")
    assert io.main(["send", "W1", "--brief", str(b)]) == 0
    assert str(b.resolve()) in prompts(world)[-1][2]


def test_send_other_output_refused(world, capsys):
    research(world, world.proj.resolve() / "a.md")
    setw(world, "W1", tier=None)
    b = _brief(world, "Output: b.md\n")
    assert io.main(["send", "W1", "--brief", str(b)]) == 2
    assert refusal(world, b, world.proj.resolve() / "b.md", world.proj.resolve() / "a.md") in capsys.readouterr().err
    assert prompts(world) == []


def test_send_bad_output_refused(world, capsys):
    research(world)
    b = _brief(world, "Output: none\n")
    assert io.main(["send", "W1", "--brief", str(b)]) == 2
    err = capsys.readouterr().err.splitlines()
    assert err[0].startswith(f"error: research brief {b.resolve()} has an Output: line without a file path: `Output: none`")
    assert err[1:] == [fleet_roles.BRIEF_RULES]
    assert prompts(world) == []


def test_send_spawn_line_keeps_web_and_tier(world, capsys):
    research(world, web=True, tier=2)
    b = _brief(world, "Output: r.md\n")
    assert io.main(["send", "W1", "--brief", str(b)]) == 2
    assert refusal(world, b, world.proj.resolve() / "r.md", "nothing", (" --tier 2", " --web")) in capsys.readouterr().err


def test_send_web_warning(world, capsys):
    research(world)
    b = _brief(world, "Use WebFetch on the page.\n")
    assert io.main(["send", "W1", "--brief", str(b)]) == 0
    assert ("warning: the brief asks for web access ('WebFetch') but the research worker has no WebSearch or WebFetch; "
            "spawn it with --web (#1363)") in capsys.readouterr().err
    assert prompts(world)


def test_send_checker_udid_preface(world, capsys):
    setw(world, "W1", role="checker")
    b = _brief(world, f"Check on {UDID}.\n")
    assert io.main(["send", "W1", "--brief", str(b)]) == 0
    assert prompts(world)[-1][2].startswith(f"Your brief names simulator {UDID}: say on your report's first line")
    assert f"note: the brief names simulator {UDID}" in capsys.readouterr().err


def test_send_prints_every_refusal(world, capsys, tmp_path):
    other = _other(tmp_path)
    b = tmp_path / "R1.md"
    b.write_text(f"Read {other}/spec.md. Write {world.sd}/fleet/reports/R1.md.\n")
    assert io.main(["send", "W1", "--brief", str(b)]) == 2
    err = capsys.readouterr().err.splitlines()
    assert len(err) == 4
    assert "is outside the project" in err[0] and f"{other}/spec.md; a worker cannot read them" in err[1]
    assert "(#1094)" in err[2] and err[3] == fleet_roles.BRIEF_RULES
    assert prompts(world) == []


def test_brief_refusal_location_and_paths_joined(world, tmp_path):
    other = _other(tmp_path)
    b = tmp_path / "b.md"
    location = (f"error: brief {b.resolve()} is outside the project, the run folder and the plugin skills folder; a worker cannot read it: "
                f"move it into {world.sd.resolve()}/briefs/ (#1015)")
    b.write_text("Answer.\n")
    assert io.brief_refusal(world.sd, b, "implementer") == location
    b.write_text(f"Read {other}/spec.md.\n")
    paths = fleet.outside_error("brief", b.resolve(), [f"{other}/spec.md"], world.sd.resolve())
    assert io.brief_refusal(world.sd, b, "implementer") == f"{location}\n{paths}"


def test_send_unreadable_outside_brief_keeps_location_line(world, capsys, tmp_path):
    b = tmp_path / "bin.md"
    b.write_bytes(b"\xff\xfe not utf-8\n")
    assert io.main(["send", "W1", "--brief", str(b)]) == 2
    err = capsys.readouterr().err.splitlines()
    assert "is outside the project" in err[0] and err[1:] == [fleet_roles.BRIEF_RULES]
    assert prompts(world) == []
