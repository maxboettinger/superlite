"""fleet spawn --web and a research brief's Output: line (#1252)."""
import pytest
from test_fleet import SCRIPTS  # noqa: F401
from helpers.fleet import world, FakeHerdr  # noqa: F401
import fleet  # noqa: E402
import fleet_io  # noqa: E402
import fleet_state  # noqa: E402
import fleet_remote_worker as frw  # noqa: E402
import fleet_roles  # noqa: E402


def test_spawn_web_other_role_exits_2(world, capsys):
    fleet.main(["on"])
    n = len(world.fh.calls)
    brief = world.proj / "b.md"
    brief.write_text("Do it.\n")
    for argv in (["--role", "implementer", "--brief", str(brief)], ["--for-dispatch"], ["--role", "research", "--for-dispatch"],
                 ["--role", "research", "--for-review", "T1"], ["--role", "research", "--package"], ["--role", "research", "--package", "P1"]):
        capsys.readouterr()
        if argv[-1] == "--package":
            argv = argv[:-1] + ["--package", ""]
        assert fleet.main(["spawn", *argv, "--web", "--plan", str(world.sd)]) == 2, argv
        assert capsys.readouterr().err == "error: --web works for --role research only\n", argv
    assert len(world.fh.calls) == n


def _brief(tmp_path, text):
    b = tmp_path / "b.md"
    b.write_text(text)
    return str(b)


def test_research_output_examples(tmp_path):
    p, sd = tmp_path / "p", tmp_path / "p" / ".superlite"
    sd.mkdir(parents=True)
    assert fleet.research_output(_brief(tmp_path, "Look it up.\n"), p, sd) is None
    assert fleet.research_output(_brief(tmp_path, "Output: notes/r.md\n"), p, sd) == p.resolve() / "notes/r.md"
    assert fleet.research_output(_brief(tmp_path, "Output: `notes/r.md`\n"), p, sd) == p.resolve() / "notes/r.md"
    with pytest.raises(ValueError) as e:
        fleet.research_output(_brief(tmp_path, "Output: /etc/x.md\n"), p, sd)
    assert str(e.value) == f"research output /etc/x.md is outside {p} and {sd}"
    outside = tmp_path / "outside"
    outside.mkdir()
    (p / "link").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError):
        fleet.research_output(_brief(tmp_path, "Output: link/r.md\n"), p, sd)


def test_brief_problems_research_output(world):
    root = fleet.state.project(world.sd)
    brief = world.proj / "brief.md"
    brief.write_text("Do it.\nOutput: /etc/x.md\n")
    assert f"error: research output /etc/x.md is outside {root} and {world.sd}" in fleet.brief_problems(world.sd, str(brief), "research")
    brief.write_text("Do it.\nOutput: notes/r.md\n")
    drop = "error: a research brief with an Output: line runs on this machine; drop --machine m1 (#1252)"
    assert drop in fleet.brief_problems(world.sd, str(brief), "research", machine="m1")
    for m in (None, "local"):
        assert not any("#1252" in x for x in fleet.brief_problems(world.sd, str(brief), "research", machine=m))
    brief.write_text("Do it.\n")
    for m in ("local", "m1"):
        assert not any("research" in x and "output" in x.lower() for x in fleet.brief_problems(world.sd, str(brief), "research", machine=m))
    assert f"error: writer brief {brief.resolve()} names no Output: <file> line" in fleet.brief_problems(world.sd, str(brief), "writer")
    brief.write_text("Output: /etc/x\n")
    assert f"error: writer output /etc/x is outside {root} and {world.sd}" in fleet.brief_problems(world.sd, str(brief), "writer", machine="m1")


def _capture(monkeypatch):
    got, placed = [], []
    monkeypatch.setattr(fleet, "_spawn", lambda *a, **k: (got.append(k), {"id": "W1"})[1])
    monkeypatch.setattr(fleet, "_placed", lambda *a, **k: placed.append(a) or None)
    monkeypatch.setattr(fleet.ml, "gate", lambda *a, **k: None)
    monkeypatch.setattr(fleet_io, "send_brief", lambda *a, **k: None)
    return got, placed


def test_spawn_research_passes_output_and_web(world, monkeypatch):
    fleet.main(["on"])
    got, placed = _capture(monkeypatch)
    brief = world.proj / "brief.md"
    brief.write_text("Look.\nOutput: notes/r.md\n")
    assert fleet.main(["spawn", "--role", "research", "--brief", str(brief), "--web", "--plan", str(world.sd)]) == 0
    assert got[0]["output"] == str(world.proj.resolve() / "notes/r.md") and got[0]["web"] is True
    assert placed == []
    brief.write_text("Look.\n")
    assert fleet.main(["spawn", "--role", "research", "--brief", str(brief), "--plan", str(world.sd)]) == 0
    assert "output" not in got[1] and "web" not in got[1]


def test_research_output_spawn_stays_local(world, monkeypatch):
    fleet.main(["on"])
    got, placed = _capture(monkeypatch)
    monkeypatch.setattr(fleet, "_placed", lambda *a, **k: pytest.fail("placed"))
    brief = world.proj / "brief.md"
    brief.write_text("Output: notes/r.md\n")
    assert fleet.main(["spawn", "--role", "research", "--brief", str(brief), "--plan", str(world.sd)]) == 0
    assert got[0]["output"] == str(world.proj.resolve() / "notes/r.md")


def test_spawn_local_passes_to_launch(world, monkeypatch):
    seen = []

    class Done(Exception):
        pass

    def launch(*a, **k):
        seen.append(k)
        raise Done
    monkeypatch.setattr(fleet_roles, "launch", launch)
    with pytest.raises(Done):
        fleet._spawn(world.sd, world.plan, None, world.proj, {"x": 1}, {}, "research", None, output="/p/r.md", web=True)
    assert seen == [{"output": "/p/r.md", "web": True}]


def test_spawn_brief_only_relaunch_keeps_web(world, monkeypatch):
    seen = []

    class Done(Exception):
        pass

    def launch(*a, **k):
        seen.append(k)
        if len(seen) == 2:
            raise Done
        return {"agent": "x", "model": "sonnet", "prime": True}
    monkeypatch.setattr(fleet_roles, "launch", launch)
    (world.sd / "prime.md").unlink()
    with pytest.raises(Done):
        fleet._spawn(world.sd, world.plan, None, world.proj, {"x": 1}, {}, "research", None, output="/p/r.md", brief=True, web=True)
    assert seen[1] == {"output": "/p/r.md", "brief": True, "web": True}


def test_remote_branch_passes_web(world, monkeypatch):
    seen = []
    monkeypatch.setattr(frw, "spawn", lambda *a, **k: (seen.append(k), {"id": "W1"})[1])
    fleet.spawn(world.sd, world.plan, None, world.proj, role="research", machine="m1", web=True)
    fleet.spawn(world.sd, world.plan, None, world.proj, role="research", machine="m1")
    assert seen == [{"web": True}, {}]


def test_remote_research_passes_web(world, monkeypatch):
    seen = []

    class Done(Exception):
        pass

    def launch(*a, **k):
        seen.append(k)
        raise Done
    monkeypatch.setattr(fleet_roles, "launch", launch)
    monkeypatch.setattr(frw.fr, "check", lambda *a, **k: None)
    with pytest.raises(Done):
        frw.spawn(world.sd, "research", None, world.proj, "m1", {"x": 1}, web=True)
    assert seen[0]["web"] is True


def test_retry_after_failed_remote_send_passes_web(world, monkeypatch):
    fleet.main(["on"])
    seen = []

    def spawn(*a, **k):
        seen.append(k)
        wid = f"W{len(seen)}"
        fleet_state.add_worker(world.sd, wid, "p%d" % len(seen), "claude1", "research", "sonnet")
        return {"id": wid, "pane_id": "p%d" % len(seen)}

    def send(sd, wid, *a, **k):
        if wid == "W1":
            raise OSError("boom")
    monkeypatch.setattr(fleet, "spawn", spawn)
    monkeypatch.setattr(fleet, "_placed", lambda *a, **k: "m1")
    monkeypatch.setattr(fleet_io, "stop", lambda *a, **k: [])
    monkeypatch.setattr(fleet, "_unavailable", lambda *a, **k: None)
    monkeypatch.setattr(fleet_io, "send_brief", send)
    brief = world.proj / "brief.md"
    brief.write_text("Look.\n")
    assert fleet.main(["spawn", "--role", "research", "--brief", str(brief), "--web", "--plan", str(world.sd)]) == 0
    assert len(seen) == 2 and seen[0]["web"] is True and seen[1]["web"] is True
    assert seen[0]["machine"] == "m1" and "machine" not in seen[1]
    assert "output" in seen[1] and seen[1]["output"] is None
