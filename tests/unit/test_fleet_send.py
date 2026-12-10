"""Briefs and messages sent to fleet agents."""
import json
import os
import pytest
import re
import threading
import time
import types
from datetime import datetime
from pathlib import Path

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from helpers import make_plan, SCRIPTS
from helpers.fleet import FleetIoFakeHerdr as FakeHerdr, fleet_io_world, io, world

from unit.fleet_support import _brief, _other, prompts, research, roots, setw

from superlite.core import state
from superlite.core.stores import archive as stores_archive
from superlite.fleet import (
    cli as fleet, io as fleet_io, roles as fleet_roles, state as fleet_state, wire as fleet_wire,
)
from superlite.gitops import run_archive
from superlite.orchestrator import orchestrator


# --- fleet_brief_check_1250 -----------------------------------------------------------------------------------------
# `sl fleet brief check FILE` prints the refusal lines `fleet spawn --brief` would, writes nothing (#1250); `wait` with several --plan skips the fleet move (#1251).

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


# --- fleet_brief_constraints_635 ------------------------------------------------------------------------------------

HEAD = "# Plan\n**Goal:** test.\n\nGlobal constraints:\n- Every check runs on the build machine.\n\n"
TASKS = "### T1 first · Complexity 3 (O-1) · Est. context 40k\n**Owns:** src/a.py\n"
SECTION = "\n## Global constraints\n\nGlobal constraints:\n- Every check runs on the build machine.\n"


@pytest.fixture
def plan(tmp_path):
    p = tmp_path / "cplan.md"; p.write_text(HEAD + TASKS)
    return p


def test_with_constraints_appends_the_section(plan):
    assert fleet.with_constraints("# Brief\n", plan) == "# Brief\n" + SECTION


def test_with_constraints_keeps_a_brief_that_has_them(plan):
    text = "# Brief\n\n## Global constraints\n\nown\n"
    assert fleet.with_constraints(text, plan) == text


def test_with_constraints_no_plan_or_none_stated(tmp_path):
    assert fleet.with_constraints("x\n", None) == "x\n"
    bare = tmp_path / "bare.md"; bare.write_text("# Plan\n**Goal:** t.\n\n" + TASKS)
    assert fleet.with_constraints("x\n", bare) == "x\n"


def test_plan_file_order(tmp_path, plan):
    sd = tmp_path / "proj" / ".superlite"; sd.mkdir(parents=True)
    assert orchestrator.plan_file(sd, None) is None
    (sd / "pool.json").write_text("not json")
    assert orchestrator.plan_file(sd, str(tmp_path / "missing.md")) is None
    (sd.parent / "docs").mkdir(); (sd.parent / "docs" / "p.md").write_text(HEAD)
    (sd / "pool.json").write_text(json.dumps({"plan": "docs/p.md"}))
    assert orchestrator.plan_file(sd, None) == sd.parent / "docs" / "p.md"
    (sd / "stable.json").write_text(json.dumps({"plan": str(plan)}))
    assert orchestrator.plan_file(sd, None) == plan
    other = tmp_path / "other.md"; other.write_text(HEAD)
    assert orchestrator.plan_file(sd, str(other)) == other


def test_add_constraints_reports_change_and_survives_errors(plan, tmp_path):
    b = tmp_path / "b.md"; b.write_text("hi\n")
    assert fleet.add_constraints(str(b), plan) is True
    assert fleet.add_constraints(str(b), plan) is False
    assert fleet.add_constraints(str(tmp_path / "nope.md"), plan) is False


def test_send_brief_gains_constraints_once(world, plan, monkeypatch):
    state.plan_dir(plan).mkdir(parents=True, exist_ok=True)  # --plan needs its state folder (#707)
    got = []
    monkeypatch.setattr(fleet_io, "main", lambda argv: got.append(list(argv)) or 0)
    brief = world.proj / "b.md"; brief.write_text("# Brief\n")
    argv = ["send", "W1", "--brief", str(brief), "--plan", str(plan)]
    assert fleet.main(list(argv)) == 0
    assert brief.read_text() == "# Brief\n" + SECTION
    assert fleet.main(list(argv)) == 0
    assert brief.read_text() == "# Brief\n" + SECTION
    assert got == [argv, argv]


def test_send_survives_a_failing_plan_lookup(world, plan, monkeypatch):
    state.plan_dir(plan).mkdir(parents=True, exist_ok=True)  # --plan needs its state folder (#707)
    got = []
    monkeypatch.setattr(fleet_io, "main", lambda argv: got.append(list(argv)) or 0)
    monkeypatch.setattr(fleet, "_sd", lambda a: (_ for _ in ()).throw(RuntimeError("boom")))
    brief = world.proj / "b.md"; brief.write_text("# Brief\n")
    argv = ["send", "W1", "--brief", str(brief), "--plan", str(plan)]
    assert fleet.main(list(argv)) == 0
    assert got == [argv] and brief.read_text() == "# Brief\n"


def test_spawn_brief_gains_constraints(world, plan, monkeypatch):
    plan = world.plan  # inside the run's project, so --plan resolves its state folder
    plan.write_text(HEAD + TASKS)
    fleet.main(["on"])
    sent = []
    monkeypatch.setattr(fleet_io, "send_brief", lambda sd, wid, brief, label="", full=False: sent.append(open(brief).read()) or label)
    brief = world.proj / "b.md"; brief.write_text("do it\n")
    assert fleet.main(["spawn", "--role", "fixer", "--tier", "2", "--brief", str(brief), "--plan", str(plan)]) == 0
    assert sent == ["do it\n" + SECTION]


@pytest.mark.parametrize("note", [False, True])
def test_for_review_brief_has_constraints(world, plan, monkeypatch, note):
    plan = world.plan
    plan.write_text(HEAD + TASKS)
    fleet.main(["on"])
    (world.sd / "progress.md").write_text("- commit T1 abc1234 first\n")
    def spawn(sd_, plan_, tier, project, cfg=None, env=None, role="implementer", over=False, machine_wait=100.0):
        with fleet_state.locked(sd_):
            d = fleet_state.load(sd_); d["workers"]["W4"] = {"id": "W4", "role": role, "state": "ready"}; fleet_state.save(sd_, d)
        return {"id": "W4"}
    monkeypatch.setattr(fleet, "spawn", spawn)
    monkeypatch.setattr(fleet_io, "send_brief", lambda sd, wid, brief, label="", full=False: label)
    monkeypatch.setattr(fleet_io, "review_brief", lambda *a, **k: "REVIEW\n")
    args = ["spawn", "--for-review", "T1", "--plan", str(plan)]
    if note:
        n = world.proj / "n.md"; n.write_text("look here\n"); args += ["--note", str(n)]
    assert fleet.main(args) == 0
    text = (world.sd / "briefs" / "review-T1.md").read_text()
    assert text.startswith("REVIEW\n") and "## Global constraints" in text
    if note:
        assert text.index("## Global constraints") < text.index("## Coordinator notes")


# --- fleet_brief_outside_1015 ---------------------------------------------------------------------------------------
# fleet spawn refuses a brief naming paths outside the project, the run folder and the plugin skills folder, before any pane starts (#1015).

TAIL = "a worker cannot read them: copy each file into"


def test_outside_path_is_named(roots):
    assert fleet.outside_paths(f"Read {roots.other}/spec.md first.\n", roots.proj, roots.sd) == [f"{roots.other}/spec.md"]


def test_inside_paths_are_not_named(roots):
    text = f"Read {roots.proj}/docs/x.md, {roots.sd}/briefs/b.md and `{roots.skills}/a/SKILL.md`; also docs/x.md.\n"
    assert fleet.outside_paths(text, roots.proj, roots.sd) == []


def test_new_file_in_an_existing_outside_folder_is_named(roots):
    assert fleet.outside_paths(f"Write {roots.other}/new.md\n", roots.proj, roots.sd) == [f"{roots.other}/new.md"]


def test_prose_urls_and_commands_are_not_paths(roots):
    text = ("Run /superlite:review and /commit-merge, see https://github.com/a/b and read/write it.\n"
            "Pipe to 2>/dev/null; call /usr/bin/env python3; never /etc/hosts.\n"
            "Templates: <tree>/.build/DerivedData and Read(//<plugin root>/skills/**).\n"
            f"Gone: {roots.tmp}/missing/deep/file.md\n")
    assert fleet.outside_paths(text, roots.proj, roots.sd) == []


def test_home_and_parent_relative_paths_count(roots, monkeypatch):
    monkeypatch.setenv("HOME", str(roots.tmp))
    text = "Read ~/other/spec.md, ../other/spec.md and ../proj/docs/x.md.\n"
    assert fleet.outside_paths(text, roots.proj, roots.sd) == ["~/other/spec.md", "../other/spec.md"]


def test_file_urls_globs_and_duplicates(roots):
    text = f"[spec](file://{roots.other}/spec.md) then `{roots.other}/**` and {roots.other}/spec.md again.\n"
    assert fleet.outside_paths(text, roots.proj, roots.sd) == [f"{roots.other}/spec.md", f"{roots.other}"]


def test_skills_argument_overrides_the_default(roots, tmp_path):
    assert fleet.outside_paths(f"Read {roots.skills}/a/SKILL.md\n", roots.proj, roots.sd, skills=tmp_path / "elsewhere") == [f"{roots.skills}/a/SKILL.md"]


def test_error_names_at_most_five():
    msg = fleet.outside_error("brief", "/r/b.md", ["/a", "/b", "/c", "/d", "/e", "/f", "/g"], "/r/.superlite")
    assert msg == ("error: brief /r/b.md names paths outside the project, the run folder and the plugin skills folder: "
                   "/a, /b, /c, /d, /e and 2 more; a worker cannot read them: copy each file into /r/.superlite/briefs/ "
                   "and name the copy, or drop the path (#1015); a path the worker must not read or write may stay on a line that starts with "
                   "\"Do not touch:\" or \"Off-limits:\", and fenced code blocks are not checked (#1219)")
    assert fleet.outside_error("note", "/r/n.md", ["/a"], "/r/.superlite").startswith("error: note /r/n.md names paths outside the project, the run folder and the plugin skills folder: /a; ")


def test_spawn_refuses_brief_naming_outside_path(world, capsys, tmp_path):
    fleet.main(["on"])
    other = _other(tmp_path)
    brief = _brief(world, f"Read {other}/spec.md.\n")
    n = len(world.fh.calls)
    assert fleet.main(["spawn", "--role", "implementer", "--brief", str(brief), "--plan", str(world.sd)]) == 2
    err = capsys.readouterr().err
    assert f"error: brief {brief.resolve()} names paths outside the project, the run folder and the plugin skills folder: {other}/spec.md; {TAIL}" in err
    assert len(world.fh.calls) == n
    assert json.loads((world.sd / "fleet.json").read_text()).get("workers", {}) == {}


@pytest.mark.parametrize("role", ["implementer", "fixer", "writer", "checker", "final-reviewer"])
def test_every_worker_role_is_checked(world, capsys, tmp_path, role):
    fleet.main(["on"])
    other = _other(tmp_path)
    brief = _brief(world, f"Read {other}/spec.md.\nOutput: out.md\n")
    n = len(world.fh.calls)
    assert fleet.main(["spawn", "--role", role, "--brief", str(brief), "--plan", str(world.sd)]) == 2
    assert f"{other}/spec.md; {TAIL}" in capsys.readouterr().err
    assert len(world.fh.calls) == n


def test_spawn_with_inside_paths_still_starts(world, monkeypatch):
    fleet.main(["on"])
    brief = _brief(world, f"Read {world.proj}/src/a.py and {world.sd}/briefs/x.md.\n")
    monkeypatch.setattr(fleet, "spawn", lambda *a, **k: {"id": "W1"})
    from superlite.fleet import io as fleet_io
    monkeypatch.setattr(fleet_io, "send_brief", lambda *a, **k: None)
    assert fleet.main(["spawn", "--role", "research", "--brief", str(brief), "--plan", str(world.sd)]) == 0


def test_global_constraints_are_checked_too(world, capsys, tmp_path):
    fleet.main(["on"])
    other = _other(tmp_path)
    plan = make_plan(world.proj, [{"id": "T1", "owns": "src/a.py"}], header=f"\nGlobal constraints:\n- The spec is {other}/spec.md.\n")
    brief = _brief(world, "Answer the question.\n")
    n = len(world.fh.calls)
    assert fleet.main(["spawn", "--role", "implementer", "--brief", str(brief), "--plan", str(plan)]) == 2
    assert f"{other}/spec.md; {TAIL}" in capsys.readouterr().err
    assert len(world.fh.calls) == n


def test_brief_file_outside_is_refused(world, capsys, tmp_path):
    fleet.main(["on"])
    b = tmp_path / "b.md"; b.write_text("Answer the question.\n")
    n = len(world.fh.calls)
    assert fleet.main(["spawn", "--role", "research", "--brief", str(b), "--plan", str(world.sd)]) == 2
    assert (f"error: brief {b.resolve()} is outside the project, the run folder and the plugin skills folder; a worker cannot read it: "
            f"move it into {world.sd.resolve()}/briefs/ (#1015)") in capsys.readouterr().err
    assert len(world.fh.calls) == n


def test_review_note_naming_outside_path_is_refused(world, capsys, tmp_path):
    fleet.main(["on"])
    other = _other(tmp_path)
    note = world.proj / "note.md"; note.write_text(f"Compare with {other}/spec.md.\n")
    n = len(world.fh.calls)
    assert fleet.main(["spawn", "--for-review", "T1", "--note", str(note), "--plan", str(world.plan)]) == 2
    assert f"error: note {note.resolve()} names paths outside the project, the run folder and the plugin skills folder: {other}/spec.md; {TAIL}" in capsys.readouterr().err
    assert len(world.fh.calls) == n


def test_lead_brief_is_not_checked(world, monkeypatch, tmp_path):
    fleet.main(["on"])
    other = _other(tmp_path)
    brief = _brief(world, f"Read {other}/spec.md.\n", "lead.md")
    from superlite.fleet import lead as fleet_lead
    monkeypatch.setattr(fleet_lead, "start_plan_lead", lambda *a, **k: (0, "W1"))
    assert fleet.main(["spawn", "--role", "lead", "--plan", str(world.plan), "--brief", str(brief)]) == 0


def test_docs_name_the_refusal():
    doc = (SCRIPTS.parents[2] / "docs" / "fleet.md").read_text(encoding="utf-8")
    assert "`fleet spawn` refuses a brief that names one before any pane starts" in doc and "#1015" in doc
    assert "(#1015)" in fleet.__doc__


@pytest.mark.parametrize("fence", ["```diff", "~~~", "````"])
def test_fenced_code_blocks_are_skipped(roots, fence):
    close = "~~~" if fence.startswith("~") else fence[:3] + fence[3:].replace("diff", "")
    inner = f"+ see {roots.other}/spec.md\n"
    assert fleet.outside_paths(f"Review:\n{fence}\n{inner}{close}\n", roots.proj, roots.sd) == []
    assert fleet.outside_paths(f"{fence}\n{inner}{close}\nThen read {roots.other}/spec.md.\n", roots.proj, roots.sd) == [f"{roots.other}/spec.md"]
    assert fleet.outside_paths(f"{fence}\n{inner}", roots.proj, roots.sd) == []


def test_inline_code_spans_still_count(roots):
    assert fleet.outside_paths(f"Read `{roots.other}/spec.md`.\n", roots.proj, roots.sd) == [f"{roots.other}/spec.md"]


def test_spawn_calls_fleet_io_brief_refusal(world, capsys, monkeypatch):
    fleet.main(["on"])
    from superlite.fleet import io as fleet_io
    seen = []
    def stub(sd, brief, role="", plan=None, local=False):
        seen.append((str(sd), str(brief), role, plan))
        return "error: stub refusal (#1027)"
    monkeypatch.setattr(fleet_io, "brief_refusal", stub)
    brief = _brief(world, "Answer the question.\n")
    n = len(world.fh.calls)
    assert fleet.main(["spawn", "--role", "research", "--brief", str(brief), "--plan", str(world.plan)]) == 2
    assert "error: stub refusal (#1027)" in capsys.readouterr().err
    assert len(world.fh.calls) == n
    assert len(seen) == 1 and seen[0][1:3] == (str(brief), "research")
    assert seen[0][3] is not None and str(seen[0][3]) == str(world.plan)


def test_location_message_lives_only_in_fleet_io():
    lit = "is outside the project, the run folder and the plugin skills folder; a worker cannot read it"
    assert lit not in (SCRIPTS / "../../../src/superlite/fleet/cli.py").read_text(encoding="utf-8")
    assert (SCRIPTS / "../../../src/superlite/fleet/io.py").read_text(encoding="utf-8").count(lit) == 1


def test_brief_and_constraint_paths_share_one_line(world, capsys, tmp_path):
    fleet.main(["on"])
    other = _other(tmp_path); (other / "notes.md").write_text("n")
    plan = make_plan(world.proj, [{"id": "T1", "owns": "src/a.py"}], header=f"\nGlobal constraints:\n- The spec is {other}/spec.md.\n")
    brief = _brief(world, f"Read {other}/notes.md.\n")
    assert fleet.main(["spawn", "--role", "implementer", "--brief", str(brief), "--plan", str(plan)]) == 2
    assert f"the plugin skills folder: {other}/notes.md, {other}/spec.md; {TAIL}" in capsys.readouterr().err
    assert brief.read_text() == f"Read {other}/notes.md.\n"


# --- fleet_brief_taken_909 ------------------------------------------------------------------------------------------

TOOK_MS = 10000


def worker(world, wid):
    return json.loads((world.sd / "fleet.json").read_text())["workers"][wid]


def patch_worker(world, wid, **kw):
    p = world.sd / "fleet.json"
    d = json.loads(p.read_text())
    d["workers"][wid].update(kw)
    p.write_text(json.dumps(d))


def brief(world):
    b = world.sd / "briefs" / "b.md"
    b.parent.mkdir(parents=True, exist_ok=True)
    b.write_text("brief")
    return b


def fake_clock(monkeypatch):
    t = [1000]
    monkeypatch.setattr(fleet_wire, "now_ms", lambda: t[0])
    monkeypatch.setattr(fleet_wire, "sleep", lambda s: t.__setitem__(0, t[0] + int(s * 1000)))
    return t


def test_took_brief_late_stop_record_counts(fleet_io_world, monkeypatch):
    t = fake_clock(monkeypatch)
    monkeypatch.setattr(fleet_io_world.fh, "wait_state", lambda *a: "idle", raising=False)
    monkeypatch.setattr(fleet_wire, "latest_stop", lambda sd, wid, after, stops=None: {"t": 9} if t[0] >= 1000 + 3000 else None)
    assert io.took_brief(fleet_io_world.sd, "W1", "sl-proj-w1", 5) is True


def test_took_brief_examples(fleet_io_world, monkeypatch):
    fake_clock(monkeypatch)
    calls = []

    def run(result, stop):
        def wait_state(name, until, ms):
            calls.append((name, until, ms))
            if isinstance(result, Exception):
                raise result
            return result
        monkeypatch.setattr(fleet_io_world.fh, "wait_state", wait_state, raising=False)
        monkeypatch.setattr(fleet_wire, "latest_stop", lambda sd, wid, after, stops=None: stop)
        return io.took_brief(fleet_io_world.sd, "W1", "sl-proj-w1", 5)
    assert run(fleet_io_world.fh.HerdrError("timeout", "x"), None) is True
    assert run("idle", None) is False
    assert run("done", {"t": 6}) is True
    assert run(fleet_io_world.fh.HerdrError("missing", "x"), None) is True
    assert calls[0] == ("sl-proj-w1", ["idle", "done"], 10000)
    assert io.TOOK_MS == TOOK_MS


def test_fresh_one_turn_resent_once_then_taken(fleet_io_world, monkeypatch, capsys):
    patch_worker(fleet_io_world, "W1", one_turn=True)
    prompts, answers = [], [False, True]
    monkeypatch.setattr(fleet_wire, "_prompt", lambda name, msg, judge=None: prompts.append(name))
    monkeypatch.setattr(fleet_wire, "took_brief", lambda sd, wid, name, sent: answers.pop(0))
    assert io.send_brief(fleet_io_world.sd, "W1", str(brief(fleet_io_world)), "R1") == "R1"
    assert len(prompts) == 2
    cap = capsys.readouterr()
    assert "W1: brief not taken (the pane went idle with no turn); resending once" in cap.err
    assert "W1 R1 sent" in cap.out
    assert worker(fleet_io_world, "W1")["state"] == "busy"


def test_fresh_one_turn_never_taken_raises(fleet_io_world, monkeypatch, capsys):
    patch_worker(fleet_io_world, "W1", one_turn=True)
    monkeypatch.setattr(fleet_wire, "_prompt", lambda name, msg, judge=None: None)
    monkeypatch.setattr(fleet_wire, "took_brief", lambda *a: False)
    with pytest.raises(fleet_io_world.fh.HerdrError) as ei:
        io.send_brief(fleet_io_world.sd, "W1", str(brief(fleet_io_world)), "R1")
    assert ei.value.code == "brief_not_taken" and ei.value.message == "brief not taken after one resend"
    assert worker(fleet_io_world, "W1")["state"] != "busy"
    assert "sent" not in capsys.readouterr().out


def test_primed_or_resent_worker_not_checked(fleet_io_world, monkeypatch):
    prompts = []
    monkeypatch.setattr(fleet_wire, "_prompt", lambda name, msg, judge=None: prompts.append(name))

    def boom(*a):
        raise AssertionError("took_brief called")
    monkeypatch.setattr(fleet_wire, "took_brief", boom)
    b = str(brief(fleet_io_world))
    io.send_brief(fleet_io_world.sd, "W1", b, "R1")
    patch_worker(fleet_io_world, "W2", one_turn=True, sent=5)
    io.send_brief(fleet_io_world.sd, "W2", b, "R2")
    assert len(prompts) == 2


def test_brief_cli_prints_not_sent(world, monkeypatch, capsys):
    fleet.main(["on"])
    f = world.proj / "b.md"
    f.write_text("do it\n")

    def boom(*a, **k):
        raise fleet.hc.HerdrError("brief_not_taken", "brief not taken after one resend")
    monkeypatch.setattr(fleet_io, "send_brief", boom)
    monkeypatch.setattr(fleet_io, "hc", fleet.hc)
    monkeypatch.setattr(fleet_wire, "hc", fleet.hc)
    capsys.readouterr()
    assert fleet.main(["spawn", "--role", "research", "--brief", str(f), "--label", "R1"]) == 3
    assert "BLOCKED: W1 R1 not sent (brief not taken after one resend)" in capsys.readouterr().out


# --- fleet_dead_send_579 --------------------------------------------------------------------------------------------

def fj(w): return json.loads((w.sd / "fleet.json").read_text())["workers"]


def pool_ids(w): return [a["id"] for a in json.loads((w.sd / "pool.json").read_text())["agents"]]


def set_worker(w, wid, **kw):
    d = json.loads((w.sd / "fleet.json").read_text()); d["workers"][wid].update(kw)
    (w.sd / "fleet.json").write_text(json.dumps(d))


def test_wait_ends_a_dead_worker(fleet_io_world, capsys):
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl")
    fleet_io_world.fh.states = [{"sl-proj-w2": "working"}]; fleet_io_world.fh.gone = {"sl-proj-w1"}
    out = fleet_io.wait(fleet_io_world.sd, ["W1"], 60000)
    assert [r["status"] for r in out] == ["DEAD"]
    assert capsys.readouterr().out.splitlines()[-1].startswith("W1 T3 DEAD (its agent is gone; no report); start a fresh one: sl fleet spawn --tier sonnet --plan ")
    assert fj(fleet_io_world)["W1"]["state"] == "stopped" and fj(fleet_io_world)["W1"]["dead"] is True
    assert "W1" not in pool_ids(fleet_io_world)


def test_live_unlisted_worker_keeps_waiting(fleet_io_world, capsys):
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl")
    fleet_io_world.fh.states = [{"sl-proj-w2": "working"}]
    fleet_io.wait(fleet_io_world.sd, ["W1"], 5000)
    assert capsys.readouterr().out.splitlines()[-1].startswith("TIMEOUT W1")
    probes = [c for c in fleet_io_world.fh.calls if c[0] == "agent_state"]
    assert len(probes) <= 1
    fleet_io_world.fh.calls.clear()
    fleet_io.wait(fleet_io_world.sd, ["W1"], 25000)
    assert len([c for c in fleet_io_world.fh.calls if c[0] == "agent_state"]) <= 3


def test_listing_failure_is_no_death(fleet_io_world, capsys):
    fleet_io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl")
    fleet_io_world.fh.gone = {"sl-proj-w1"}
    def boom(): raise fleet_io_world.fh.HerdrError("x", "down")
    fleet_io_world.fh.agent_states = boom
    fleet_io.wait(fleet_io_world.sd, ["W1"], 5000)
    assert not [c for c in fleet_io_world.fh.calls if c[0] == "agent_state"]
    assert capsys.readouterr().out.splitlines()[-1].startswith("TIMEOUT W1")


def test_send_records_the_brief(fleet_io_world, tmp_path):
    b = tmp_path / "b.md"; b.write_text("do it")
    fleet_io.send_brief(fleet_io_world.sd, "W1", b)
    assert fj(fleet_io_world)["W1"]["brief"] == str(b.resolve())


def stopped_fixer(w, **kw):
    set_worker(w, "W1", role="fixer", tier="2", state="stopped", last_task="FX1", brief="/b/fix.md", **kw)


def test_send_to_stopped_fixer_names_fresh_spawn(fleet_io_world, capsys, tmp_path):
    stopped_fixer(fleet_io_world)
    want = f"error: W1 is stopped (fixer, last task FX1); start a fresh one: sl fleet spawn --role fixer --tier 2 --brief /b/fix.md --plan {fleet_io.state.resolve()}"
    b = tmp_path / "x.md"; b.write_text("x")
    for argv in (["send", "W1", "--text", "hi"], ["send", "W1", "--brief", str(b)], ["send", "W1", "T3"], ["keys", "W1", "Enter"]):
        assert fleet_io.main(argv) == 2
        assert capsys.readouterr().err.strip() == want
    assert not [c for c in fleet_io_world.fh.calls if c[0] in ("prompt", "send_keys")]


def test_send_to_dead_names_dead(fleet_io_world, capsys):
    stopped_fixer(fleet_io_world, dead=True)
    assert fleet_io.main(["send", "W1", "--text", "hi"]) == 2
    assert capsys.readouterr().err.startswith("error: W1 is dead (its agent is gone; last task FX1)")


def test_send_agent_not_found_marks_dead(fleet_io_world, capsys):
    def gone(name, text, until, timeout_ms): raise fleet_io_world.fh.HerdrError("agent_not_found", "gone")
    fleet_io_world.fh.prompt = gone
    assert fleet_io.main(["send", "W1", "--text", "hi"]) == 2
    assert capsys.readouterr().err.startswith("error: W1 is dead (its agent is gone")
    assert fj(fleet_io_world)["W1"]["state"] == "stopped" and fj(fleet_io_world)["W1"]["dead"] is True


# --- fleet_packet_footer_1693 ---------------------------------------------------------------------------------------
# #1693: constraints and coordinator notes go before a review packet's `End of packet (N lines)` footer, with the counts updated.

HEAD_PACKET_FOOTER = "## Coordinator notes"
RULE = "- Every check runs on the build machine."
SECTION_PACKET_FOOTER = f"## Global constraints\n\nGlobal constraints:\n{RULE}\n"
NOTE = "check the seam X"


def block():
    return f"{HEAD_PACKET_FOOTER}\n\n{fleet.FINAL_NOTE_INTRO}\n\n{NOTE}\n"


def packet(title="REVIEW REQUIRED", body="body"):
    """A packet as pt_review builds it: head line, body, footer."""
    text = (f"# Review packet: {title}\n"
            "This packet has {N} lines and ends with `End of packet ({N} lines)`; when one Read stops early, Read on with an offset.\n"
            f"{body}")
    n = str(text.count("\n") + 1 + 2)
    return text.replace("{N}", n) + f"\n\nEnd of packet ({n} lines)\n"


def assert_footer(text):
    n = len(text.splitlines())
    assert text.endswith(f"\n\nEnd of packet ({n} lines)\n")
    assert f"This packet has {n} lines and ends with `End of packet ({n} lines)`" in text


@pytest.fixture
def plan_packet_footer(tmp_path):
    p = tmp_path / "cplan.md"
    p.write_text(f"# Plan\n**Goal:** test.\n\nGlobal constraints:\n{RULE}\n\n"
                 "### T1 first · Complexity 3 (O-1) · Est. context 40k\n**Owns:** src/a.py\n")
    return p


def _setup(world, monkeypatch, text=None, placed=None):
    from superlite.fleet import io as fleet_io
    fleet.main(["on"])
    plan = Path(world.plan)
    plan.write_text(f"Global constraints:\n{RULE}\n\n" + plan.read_text())
    pk, note = world.proj / "packet.md", world.proj / "n.md"
    pk.write_text(packet() if text is None else text)
    note.write_text(NOTE + "\n")
    seen = {"spawn": [], "send": [], "remote": []}

    def spawn(*a, **k):
        remote = k.get("remote_brief")
        seen["remote"].append(remote)
        seen["spawn"].append(Path(remote).read_text() if remote else None)  # no local fallback: a dropped remote_brief must show
        return {"id": "W1"}

    def send_brief(sd, wid, brief, *a, **k):
        seen["send"].append(Path(brief).read_text())

    monkeypatch.setattr(fleet, "spawn", spawn)
    monkeypatch.setattr(fleet_io, "send_brief", send_brief)
    monkeypatch.setattr(fleet, "_placed", lambda *a, **k: placed)
    args = ["spawn", "--role", "final-reviewer", "--brief", str(pk), "--note", str(note), "--plan", str(plan)]
    return pk, seen, args


def test_before_footer_examples():
    t = "# Review packet: X\nThis packet has 5 lines and ends with `End of packet (5 lines)`; read on.\nbody\n\nEnd of packet (5 lines)\n"
    assert fleet.before_footer(t, "## Coordinator notes\n\nn\n") == (
        "# Review packet: X\nThis packet has 9 lines and ends with `End of packet (9 lines)`; read on.\n"
        "body\n\n## Coordinator notes\n\nn\n\nEnd of packet (9 lines)\n")
    assert fleet.before_footer("PACKET\n", "## B\n\nx\n") == "PACKET\n\n## B\n\nx\n"
    assert fleet.with_note(t, "  \n") == t


def test_with_constraints_goes_before_footer(plan_packet_footer):
    out = fleet.with_constraints(packet(), plan_packet_footer)
    assert out.index(SECTION_PACKET_FOOTER) < out.index("\nEnd of packet (")
    assert_footer(out)


def test_with_constraints_without_footer_unchanged_bytes(plan_packet_footer):
    assert fleet.with_constraints("BRIEF\n", plan_packet_footer) == "BRIEF\n\n" + SECTION_PACKET_FOOTER


def test_note_and_constraints_before_footer_counts_match(world, monkeypatch):
    _, seen, args = _setup(world, monkeypatch)
    assert fleet.main(args) == 0
    sent = seen["send"][0]
    assert 0 < sent.index("## Global constraints") < sent.index(HEAD_PACKET_FOOTER) < sent.index("\nEnd of packet (")
    assert RULE in sent and NOTE in sent
    assert_footer(sent)


def test_same_note_twice_one_block_before_footer(world, monkeypatch):
    pk, _, args = _setup(world, monkeypatch)
    assert fleet.main(args) == 0
    assert fleet.main(args) == 0
    text = pk.read_text()
    assert text.count(HEAD_PACKET_FOOTER) == 1
    assert text.count("## Global constraints") == 1
    assert re.search(re.escape(block()) + r"\nEnd of packet \(\d+ lines\)\n\Z", text)
    assert_footer(text)


def test_quoted_block_in_excerpt_does_not_count(world, monkeypatch):
    pk, _, args = _setup(world, monkeypatch)
    pk.write_text(packet(body=f"```\n{block()}```\nmore"))
    assert fleet.main(args) == 0
    text = pk.read_text()
    assert text.count(block()) == 2
    assert block() + "\nEnd of packet (" in text
    assert_footer(text)


def test_remote_brief_holds_constraints_and_note(world, monkeypatch):
    pk, seen, args = _setup(world, monkeypatch, placed="mxn")
    assert fleet.main(args) == 0
    assert seen["remote"] == [str(pk)]  # the placed spawn hands over this packet
    first = seen["spawn"][0]
    assert 0 < first.index(RULE) < first.index(NOTE) < first.index("\nEnd of packet (")
    assert_footer(first)


def test_write_failure_keeps_original_bytes(world, monkeypatch, capsys):
    pk, seen, args = _setup(world, monkeypatch)
    before = pk.read_bytes()
    real = os.replace

    def replace(src, dst, **k):
        if Path(dst).name == pk.name:
            raise PermissionError("denied")
        return real(src, dst, **k)

    monkeypatch.setattr(fleet.os, "replace", replace)
    assert fleet.main(args) == 2
    assert "error: cannot add the note to brief" in capsys.readouterr().err
    assert pk.read_bytes() == before
    assert seen["spawn"] == []
    assert not list(pk.parent.glob(".packet.md.*.tmp"))


def test_fast_path_packet_keeps_note_before_footer(world, monkeypatch):
    pk, _, args = _setup(world, monkeypatch, text=packet(title="FAST PATH"))
    assert fleet.main(args) == 0
    text = pk.read_text()
    assert text.splitlines()[0] == "# Review packet: FAST PATH"
    assert block() + "\nEnd of packet (" in text
    assert_footer(text)


# --- fleet_send_brief_outside_1024 ----------------------------------------------------------------------------------
# `fleet send Wn --brief F` refuses a brief its worker cannot read in full before any prompt, as spawn does (#1015, #1024).

def test_send_refuses_brief_naming_outside_path(fleet_io_world, capsys, tmp_path):
    other = _other(tmp_path)
    b = _brief(fleet_io_world, f"Read {other}/spec.md.\n")
    assert io.main(["send", "W1", "--brief", str(b)]) == 2
    err = capsys.readouterr().err
    assert (f"error: brief {b.resolve()} names paths outside the project, the run folder and the plugin skills folder: {other}/spec.md; "
            f"a worker cannot read them: copy each file into {fleet_io_world.sd.resolve()}/briefs/ and name the copy, or drop the path (#1015)") in err
    assert prompts(fleet_io_world) == []
    w = json.loads((fleet_io_world.sd / "fleet.json").read_text())["workers"]["W1"]
    assert (w["state"], w["task"]) == ("ready", None)


def test_send_refuses_brief_file_outside(fleet_io_world, capsys, tmp_path):
    b = tmp_path / "b.md"; b.write_text("Answer the question.\n")
    assert io.main(["send", "W1", "--brief", str(b)]) == 2
    assert (f"error: brief {b.resolve()} is outside the project, the run folder and the plugin skills folder; a worker cannot read it: "
            f"move it into {fleet_io_world.sd.resolve()}/briefs/ (#1015)") in capsys.readouterr().err
    assert prompts(fleet_io_world) == []


@pytest.mark.parametrize("role", ["implementer", "fixer", "writer", "checker", "package-reviewer", "final-reviewer"])
def test_every_worker_role_but_lead_is_checked(fleet_io_world, capsys, tmp_path, role):
    other = _other(tmp_path)
    setw(fleet_io_world, "W1", role=role)
    b = _brief(fleet_io_world, f"Read {other}/spec.md.\nOutput: out.md\n")
    assert io.main(["send", "W1", "--brief", str(b)]) == 2
    assert f"{other}/spec.md; {TAIL}" in capsys.readouterr().err
    assert prompts(fleet_io_world) == []


def test_remote_research_worker_is_still_checked(fleet_io_world, capsys, tmp_path):
    other = _other(tmp_path)
    setw(fleet_io_world, "W1", role="research", machine="mxn")
    b = _brief(fleet_io_world, f"Read {other}/spec.md.\nOutput: out.md\n")
    assert io.main(["send", "W1", "--brief", str(b)]) == 2
    assert f"{other}/spec.md; {TAIL}" in capsys.readouterr().err
    assert prompts(fleet_io_world) == []


def test_send_with_inside_paths_still_sends(fleet_io_world):
    b = _brief(fleet_io_world, f"Read {fleet_io_world.proj}/src/c.py and {fleet_io_world.sd}/briefs/x.md.\n")
    assert io.main(["send", "W1", "--brief", str(b)]) == 0
    assert str(b.resolve()) in prompts(fleet_io_world)[-1][2]


def test_lead_worker_is_not_checked(fleet_io_world, monkeypatch, tmp_path):
    other = _other(tmp_path)
    setw(fleet_io_world, "W1", role="lead")
    b = _brief(fleet_io_world, f"Read {other}/spec.md.\n", "lead.md")
    seen = []
    monkeypatch.setattr(io, "send_brief", lambda sd, wid, brief, *a, **k: seen.append((wid, brief)))
    assert io.main(["send", "W1", "--brief", str(b)]) == 0
    assert seen == [("W1", str(b))]
    out = tmp_path / "lead-outside.md"; out.write_text("x\n")
    assert io.brief_refusal(fleet_io_world.sd, out, "lead") is None


def test_global_constraints_in_the_sent_brief_are_checked(fleet_io_world, capsys, tmp_path):
    other = _other(tmp_path)
    plan = make_plan(fleet_io_world.proj, [{"id": "T1", "owns": "src/a.py"}], header=f"\nGlobal constraints:\n- The spec is {other}/spec.md.\n", name="cplan.md")
    b = _brief(fleet_io_world, "Answer the question.\n")
    assert fleet.add_constraints(str(b), plan) is True  # what fleet.main does before it hands send to fleet_io (#635)
    assert io.main(["send", "W1", "--brief", str(b)]) == 2
    assert f"{other}/spec.md; {TAIL}" in capsys.readouterr().err
    assert prompts(fleet_io_world) == []


def test_unknown_worker_still_names_the_worker(fleet_io_world, capsys):
    b = _brief(fleet_io_world, "x\n")
    assert io.main(["send", "W9", "--brief", str(b)]) == 2
    assert "error: unknown worker or task 'W9'" in capsys.readouterr().err


def test_docs_name_the_send_check():
    doc = (SCRIPTS.parents[2] / "docs" / "fleet.md").read_text(encoding="utf-8")
    assert "`fleet send Wn --brief F` runs the same check before any prompt" in doc and "#1024" in doc
    assert "(#1024)" in io.__doc__


def test_brief_refusal_reads_the_plan_constraints_when_given(fleet_io_world, tmp_path):
    other = _other(tmp_path)
    plan = make_plan(fleet_io_world.proj, [{"id": "T1", "owns": "src/a.py"}], header=f"\nGlobal constraints:\n- The spec is {other}/spec.md.\n", name="cplan.md")
    b = _brief(fleet_io_world, "Answer the question.\n")
    assert io.brief_refusal(fleet_io_world.sd, b, "research") is None
    why = io.brief_refusal(fleet_io_world.sd, b, "research", plan=plan)
    assert why is not None and f"{other}/spec.md; {TAIL}" in why
    assert io.brief_refusal(fleet_io_world.sd, b, "lead", plan=plan) is None
    assert b.read_text() == "Answer the question.\n"


def test_brief_refusal_ignores_a_broken_plan(fleet_io_world, tmp_path, monkeypatch):
    b = _brief(fleet_io_world, "Answer the question.\n")
    def boom(*a, **k):
        raise ValueError("bad plan")
    monkeypatch.setattr(fleet_io, "with_constraints", boom)
    assert io.brief_refusal(fleet_io_world.sd, b, "research", plan=tmp_path / "p.md") is None


# --- fleet_send_brief_rules_1363 ------------------------------------------------------------------------------------
# `fleet send --brief` holds a brief to the worker's fixed rules and prints every refusal (#1363).

UDID = "0A1B2C3D-0000-1111-2222-333344445555"


def refusal(world, brief, target, may, extra=""):
    return (f"error: W1 cannot write {target}: a research worker's write rule is fixed at spawn and W1 may write {may}; start one for this brief: "
            f"sl fleet spawn --role research{extra[0] if extra else ''} --brief {brief.resolve()} --plan {world.sd.resolve()}{extra[1] if extra else ''} (#1363)")


def test_send_refuses_output_without_write_rule(fleet_io_world, capsys):
    research(fleet_io_world)
    setw(fleet_io_world, "W1", tier=None)
    b = _brief(fleet_io_world, "Output: r.md\n")
    assert io.main(["send", "W1", "--brief", str(b)]) == 2
    err = capsys.readouterr().err
    assert err.splitlines() == [refusal(fleet_io_world, b, fleet_io_world.proj.resolve() / "r.md", "nothing"), fleet_roles.BRIEF_RULES]
    assert prompts(fleet_io_world) == []


def test_send_same_output_passes(fleet_io_world):
    research(fleet_io_world, fleet_io_world.proj.resolve() / "r.md")
    b = _brief(fleet_io_world, "Output: r.md\n")
    assert io.main(["send", "W1", "--brief", str(b)]) == 0
    assert str(b.resolve()) in prompts(fleet_io_world)[-1][2]


def test_send_other_output_refused(fleet_io_world, capsys):
    research(fleet_io_world, fleet_io_world.proj.resolve() / "a.md")
    setw(fleet_io_world, "W1", tier=None)
    b = _brief(fleet_io_world, "Output: b.md\n")
    assert io.main(["send", "W1", "--brief", str(b)]) == 2
    assert refusal(fleet_io_world, b, fleet_io_world.proj.resolve() / "b.md", fleet_io_world.proj.resolve() / "a.md") in capsys.readouterr().err
    assert prompts(fleet_io_world) == []


def test_send_bad_output_refused(fleet_io_world, capsys):
    research(fleet_io_world)
    b = _brief(fleet_io_world, "Output: none\n")
    assert io.main(["send", "W1", "--brief", str(b)]) == 2
    err = capsys.readouterr().err.splitlines()
    assert err[0].startswith(f"error: research brief {b.resolve()} has an Output: line without a file path: `Output: none`")
    assert err[1:] == [fleet_roles.BRIEF_RULES]
    assert prompts(fleet_io_world) == []


def test_send_spawn_line_keeps_web_and_tier(fleet_io_world, capsys):
    research(fleet_io_world, web=True, tier=2)
    b = _brief(fleet_io_world, "Output: r.md\n")
    assert io.main(["send", "W1", "--brief", str(b)]) == 2
    assert refusal(fleet_io_world, b, fleet_io_world.proj.resolve() / "r.md", "nothing", (" --tier 2", " --web")) in capsys.readouterr().err


def test_send_web_warning(fleet_io_world, capsys):
    research(fleet_io_world)
    b = _brief(fleet_io_world, "Use WebFetch on the page.\n")
    assert io.main(["send", "W1", "--brief", str(b)]) == 0
    assert ("warning: the brief asks for web access ('WebFetch') but the research worker has no WebSearch or WebFetch; "
            "spawn it with --web (#1363)") in capsys.readouterr().err
    assert prompts(fleet_io_world)


def test_send_checker_udid_preface(fleet_io_world, capsys):
    setw(fleet_io_world, "W1", role="checker")
    b = _brief(fleet_io_world, f"Check on {UDID}.\n")
    assert io.main(["send", "W1", "--brief", str(b)]) == 0
    assert prompts(fleet_io_world)[-1][2].startswith(f"Your brief names simulator {UDID}: say on your report's first line")
    assert f"note: the brief names simulator {UDID}" in capsys.readouterr().err


def test_send_prints_every_refusal(fleet_io_world, capsys, tmp_path):
    other = _other(tmp_path)
    b = tmp_path / "R1.md"
    b.write_text(f"Read {other}/spec.md. Write {fleet_io_world.sd}/fleet/reports/R1.md.\n")
    assert io.main(["send", "W1", "--brief", str(b)]) == 2
    err = capsys.readouterr().err.splitlines()
    assert len(err) == 4
    assert "is outside the project" in err[0] and f"{other}/spec.md; a worker cannot read them" in err[1]
    assert "(#1094)" in err[2] and err[3] == fleet_roles.BRIEF_RULES
    assert prompts(fleet_io_world) == []


def test_brief_refusal_location_and_paths_joined(fleet_io_world, tmp_path):
    other = _other(tmp_path)
    b = tmp_path / "b.md"
    location = (f"error: brief {b.resolve()} is outside the project, the run folder and the plugin skills folder; a worker cannot read it: "
                f"move it into {fleet_io_world.sd.resolve()}/briefs/ (#1015)")
    b.write_text("Answer.\n")
    assert io.brief_refusal(fleet_io_world.sd, b, "implementer") == location
    b.write_text(f"Read {other}/spec.md.\n")
    paths = fleet.outside_error("brief", b.resolve(), [f"{other}/spec.md"], fleet_io_world.sd.resolve())
    assert io.brief_refusal(fleet_io_world.sd, b, "implementer") == f"{location}\n{paths}"


def test_send_unreadable_outside_brief_keeps_location_line(fleet_io_world, capsys, tmp_path):
    b = tmp_path / "bin.md"
    b.write_bytes(b"\xff\xfe not utf-8\n")
    assert io.main(["send", "W1", "--brief", str(b)]) == 2
    err = capsys.readouterr().err.splitlines()
    assert "is outside the project" in err[0] and err[1:] == [fleet_roles.BRIEF_RULES]
    assert prompts(fleet_io_world) == []


# --- fleet_send_delivery_1293 ---------------------------------------------------------------------------------------
# A timed-out `fleet send` says whether the prompt landed, and a repeat of the same label is refused (#1293).

LATE = "herdr agent prompt timed out"
REFUSAL = "already has B queued or running"
UNKNOWN = f"W1 B delivery unknown (Herdr: {LATE}); a resend of B is refused until W1 reports or sl fleet stop W1"


@pytest.fixture
def no_delivery_pause(monkeypatch):
    monkeypatch.setattr(fleet_wire, "DELIVERY_MS", 0, raising=False)


def setup(world, *outcomes, state="idle", screen=""):
    """Prompt takes OUTCOMES in order, then "working"; agent_state answers STATE. Returns (prompt records, brief)."""
    records, queue = [], list(outcomes)

    def prompt(name, text, until, timeout_ms):
        records.append((name, text))
        o = queue.pop(0) if queue else "working"
        if isinstance(o, Exception):
            raise o
        return o

    def agent_state(name):
        world.fh.calls.append(("agent_state", name))
        return state

    world.fh.prompt, world.fh.agent_state, world.fh.screen = prompt, agent_state, screen
    brief = world.sd / "briefs" / "b.md"
    brief.parent.mkdir(parents=True, exist_ok=True)
    brief.write_text("brief")
    return records, brief


def late(world):
    return world.fh.HerdrError("timeout", LATE)


def worker_send_delivery(world, wid="W1"):
    return json.loads((world.sd / "fleet.json").read_text())["workers"][wid]


def setw_send_delivery(world, wid="W1", **kw):
    p = world.sd / "fleet.json"
    data = json.loads(p.read_text())
    data["workers"][wid].update(kw)
    p.write_text(json.dumps(data))


def stop_record(world, t, wid="W1", **extra):
    with (world.sd / "metrics.jsonl").open("a") as f:
        f.write(json.dumps({"ev": "stop", "t": t, "agent_id": wid, "type": "x", "transcript": "", "last": "", **extra}) + "\n")


def cli(world, brief, label="B"):
    return io.main(["send", "W1", "--brief", str(brief), "--label", label, "--plan", str(world.sd)])


@pytest.mark.usefixtures("no_delivery_pause")
def test_claim_records_pending_then_refuses_same_label(fleet_io_world):
    assert io.claim_send(fleet_io_world.sd, "W1", "B", 5000) is None
    assert worker_send_delivery(fleet_io_world)["pending"] == {"label": "B", "t": 5000}
    assert io.claim_send(fleet_io_world.sd, "W1", "B", 6000) == "W1 already has B queued or running (sent 1 s ago, no report yet): sl fleet wait W1 takes its report, sl fleet stop W1 ends it"
    assert worker_send_delivery(fleet_io_world)["pending"] == {"label": "B", "t": 5000}


@pytest.mark.usefixtures("no_delivery_pause")
def test_claim_checks_and_sets_under_one_lock(fleet_io_world, monkeypatch):
    real = io.fs.load

    def slow(sd):
        data = real(sd)
        time.sleep(0.05)
        return data

    monkeypatch.setattr(io.fs, "load", slow)
    got = []
    threads = [threading.Thread(target=lambda: got.append(io.claim_send(fleet_io_world.sd, "W1", "B", 5000))) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(got) == 4 and got.count(None) == 1


@pytest.mark.usefixtures("no_delivery_pause")
def test_claim_unknown_worker(fleet_io_world):
    with pytest.raises(KeyError):
        io.claim_send(fleet_io_world.sd, "W9", "B", 5000)


@pytest.mark.usefixtures("no_delivery_pause")
@pytest.mark.parametrize("state,screen,was_busy,word", [
    ("working", "", False, "queued"),
    ("working", "", True, "unknown"),
    ("idle", "", False, "not delivered"),
    ("done", "", False, "not delivered"),
    ("idle", "> Read the brief\n  file and answer as your report contract says\n", False, "unknown"),
    ("blocked", "", False, "unknown"),
])
def test_delivery_words(fleet_io_world, state, screen, was_busy, word):
    setup(fleet_io_world, state=state, screen=screen)
    msg = "Read   the brief file and answer as your report contract says, then stop."
    assert io.delivery(fleet_io_world.sd, "W1", "sl-proj-w1", msg, fleet_io_world.clock.t[0], was_busy) == word


@pytest.mark.usefixtures("no_delivery_pause")
def test_delivery_stop_record_means_queued_and_read_failures_mean_unknown(fleet_io_world):
    setup(fleet_io_world, state="idle")
    stop_record(fleet_io_world, fleet_io_world.clock.t[0] + 1)
    assert io.delivery(fleet_io_world.sd, "W1", "sl-proj-w1", "hello", fleet_io_world.clock.t[0]) == "queued"

    def broken(*a, **k):
        raise fleet_io_world.fh.HerdrError("exit", "no screen")

    fleet_io_world.fh.read_screen = broken
    assert io.delivery(fleet_io_world.sd, "W2", "sl-proj-w2", "hello", fleet_io_world.clock.t[0]) == "unknown"
    fleet_io_world.fh.agent_state = broken
    assert io.delivery(fleet_io_world.sd, "W2", "sl-proj-w2", "hello", fleet_io_world.clock.t[0]) == "unknown"


@pytest.mark.usefixtures("no_delivery_pause")
def test_delivery_busy_worker_with_a_stop_record_is_unknown_not_queued(fleet_io_world):
    setup(fleet_io_world, state="working")
    stop_record(fleet_io_world, fleet_io_world.clock.t[0] + 1)
    assert io.delivery(fleet_io_world.sd, "W1", "sl-proj-w1", "hello", fleet_io_world.clock.t[0], True) == "unknown"
    fleet_io_world.fh.agent_state = lambda name: "idle"
    assert io.delivery(fleet_io_world.sd, "W1", "sl-proj-w1", "hello", fleet_io_world.clock.t[0], True) == "unknown"
    assert io.delivery(fleet_io_world.sd, "W1", "sl-proj-w1", "hello", fleet_io_world.clock.t[0], False) == "queued"


@pytest.mark.usefixtures("no_delivery_pause")
def test_delivery_reads_twice_with_a_pause(fleet_io_world, monkeypatch):
    setup(fleet_io_world)
    states, slept = ["idle", "working"], []
    fleet_io_world.fh.agent_state = lambda name: states.pop(0)
    monkeypatch.setattr(fleet_wire, "DELIVERY_MS", 3000)
    monkeypatch.setattr(fleet_wire, "sleep", slept.append)
    assert io.delivery(fleet_io_world.sd, "W1", "sl-proj-w1", "hello", fleet_io_world.clock.t[0]) == "queued"
    assert slept == [3.0] and states == []


@pytest.mark.usefixtures("no_delivery_pause")
def test_queued_timeout_counts_as_sent(fleet_io_world, capsys):
    records, brief = setup(fleet_io_world, late(fleet_io_world), state="working")
    assert io.send_brief(fleet_io_world.sd, "W1", str(brief), "B") == "B"
    assert len(records) == 1
    w = worker_send_delivery(fleet_io_world)
    assert (w["state"], w["task"]) == ("busy", "B") and "pending" not in w
    out = capsys.readouterr()
    assert f"W1 B queued (Herdr: {LATE}); not resent" in out.err and "W1 B sent" in out.out


@pytest.mark.usefixtures("no_delivery_pause")
def test_not_delivered_timeout_fails_and_clears(fleet_io_world, capsys):
    records, brief = setup(fleet_io_world, late(fleet_io_world), state="idle", screen="")
    with pytest.raises(fleet_io_world.fh.HerdrError):
        io.send_brief(fleet_io_world.sd, "W1", str(brief), "B")
    assert f"W1 B not delivered (Herdr: {LATE})" in capsys.readouterr().err
    w = worker_send_delivery(fleet_io_world)
    assert w["state"] == "ready" and "pending" not in w
    assert io.send_brief(fleet_io_world.sd, "W1", str(brief), "B") == "B"
    assert len(records) == 2 and worker_send_delivery(fleet_io_world)["state"] == "busy"


@pytest.mark.usefixtures("no_delivery_pause")
def test_unknown_timeout_keeps_pending_and_refuses(fleet_io_world, capsys):
    records, brief = setup(fleet_io_world, late(fleet_io_world), state="blocked")
    with pytest.raises(fleet_io_world.fh.HerdrError):
        io.send_brief(fleet_io_world.sd, "W1", str(brief), "B")
    assert UNKNOWN in capsys.readouterr().err
    assert worker_send_delivery(fleet_io_world)["pending"] == {"label": "B", "t": fleet_io_world.clock.t[0]} and worker_send_delivery(fleet_io_world)["state"] == "ready"
    assert cli(fleet_io_world, brief) == 2
    assert capsys.readouterr().err.startswith(f"error: W1 {REFUSAL}")
    assert len(records) == 1 and worker_send_delivery(fleet_io_world)["pending"]["label"] == "B"


@pytest.mark.usefixtures("no_delivery_pause")
def test_busy_same_label_refused_until_stop(fleet_io_world, capsys):
    records, brief = setup(fleet_io_world)
    io.send_brief(fleet_io_world.sd, "W1", str(brief), "B")
    sent = worker_send_delivery(fleet_io_world)["sent"]
    fleet_io_world.clock.t[0] += 10_000
    assert cli(fleet_io_world, brief) == 2
    assert f"error: W1 {REFUSAL} (sent 10 s ago" in capsys.readouterr().err
    stop_record(fleet_io_world, sent + 1)
    assert cli(fleet_io_world, brief) == 0
    assert len(records) == 2
    sent = worker_send_delivery(fleet_io_world)["sent"]
    stop_record(fleet_io_world, sent + 1, bg=True)
    assert cli(fleet_io_world, brief) == 2
    assert len(records) == 2


@pytest.mark.usefixtures("no_delivery_pause")
def test_other_label_and_tasks(fleet_io_world, capsys):
    records, brief = setup(fleet_io_world)
    io.send_brief(fleet_io_world.sd, "W1", str(brief), "B")
    assert io.send_brief(fleet_io_world.sd, "W1", str(brief), "C") == "C"
    assert worker_send_delivery(fleet_io_world)["task"] == "C"
    assert io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl") == "T3"
    with pytest.raises(fleet_io_world.fh.HerdrError) as ei:
        io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl")
    assert ei.value.code == "send_pending" and len(records) == 3
    capsys.readouterr()
    assert io.main(["send", "W1", "T3", "--plan", str(fleet_io_world.plan)]) == 2
    assert capsys.readouterr().err.startswith("error: W1 already has T3 queued or running")


@pytest.mark.usefixtures("no_delivery_pause")
def test_default_label_is_the_brief_stem(fleet_io_world):
    records, brief = setup(fleet_io_world, late(fleet_io_world), state="blocked")
    with pytest.raises(fleet_io_world.fh.HerdrError):
        io.send_brief(fleet_io_world.sd, "W1", str(brief))
    assert worker_send_delivery(fleet_io_world)["pending"]["label"] == "b"


@pytest.mark.usefixtures("no_delivery_pause")
@pytest.mark.parametrize("state,calls,raises", [("working", 1, False), ("idle", 2, False), ("blocked", 1, True)])
def test_slow_reply_not_resent_unless_not_delivered(fleet_io_world, capsys, state, calls, raises):
    records, brief = setup(fleet_io_world, fleet_io_world.fh.HerdrError("x", io.SLOW_MSG), state=state)
    if raises:
        with pytest.raises(fleet_io_world.fh.HerdrError):
            io.send_brief(fleet_io_world.sd, "W1", str(brief), "B")
        assert worker_send_delivery(fleet_io_world)["pending"]["label"] == "B"
    else:
        assert io.send_brief(fleet_io_world.sd, "W1", str(brief), "B") == "B"
        assert worker_send_delivery(fleet_io_world)["state"] == "busy" and "pending" not in worker_send_delivery(fleet_io_world)
    assert len(records) == calls
    assert capsys.readouterr().err.count("(Herdr: ") == 1  # judged once


@pytest.mark.usefixtures("no_delivery_pause")
def test_send_text_never_refused(fleet_io_world, capsys):
    records, brief = setup(fleet_io_world, state="working")
    io.send_brief(fleet_io_world.sd, "W1", str(brief), "B")
    setw_send_delivery(fleet_io_world, pending={"label": "B", "t": fleet_io_world.clock.t[0]})
    io.send_text(fleet_io_world.sd, "W1", "go on")
    io.send_text(fleet_io_world.sd, "W1", "go on")
    assert len(records) == 3
    capsys.readouterr()

    def timeout(name, text, until, timeout_ms):
        raise late(fleet_io_world)

    fleet_io_world.fh.prompt = timeout
    with pytest.raises(fleet_io_world.fh.HerdrError):
        io.send_text(fleet_io_world.sd, "W1", "go on")
    err = capsys.readouterr().err
    assert f"W1 B delivery unknown (Herdr: {LATE})" in err and "refused" not in err


@pytest.mark.usefixtures("no_delivery_pause")
def test_send_text_queued_timeout_marks_busy(fleet_io_world, capsys):
    records, _ = setup(fleet_io_world, late(fleet_io_world), state="working")
    io.send_text(fleet_io_world.sd, "W1", "go on")
    assert len(records) == 1 and worker_send_delivery(fleet_io_world)["state"] == "busy"
    assert f"queued (Herdr: {LATE}); not resent" in capsys.readouterr().err


@pytest.mark.usefixtures("no_delivery_pause")
def test_busy_worker_timeout_on_a_new_label_is_unknown(fleet_io_world, capsys):
    records, brief = setup(fleet_io_world, "working", late(fleet_io_world), state="working")
    io.send_brief(fleet_io_world.sd, "W1", str(brief), "A")
    with pytest.raises(fleet_io_world.fh.HerdrError):
        io.send_brief(fleet_io_world.sd, "W1", str(brief), "B")
    assert UNKNOWN in capsys.readouterr().err
    assert worker_send_delivery(fleet_io_world)["task"] == "A" and worker_send_delivery(fleet_io_world)["pending"]["label"] == "B"


@pytest.mark.usefixtures("no_delivery_pause")
@pytest.mark.parametrize("code", ["agent_not_found", "brief_not_taken", "account_signed_out"])
def test_other_errors_unjudged(fleet_io_world, capsys, code):
    records, brief = setup(fleet_io_world, fleet_io_world.fh.HerdrError(code, "gone"))
    with pytest.raises(fleet_io_world.fh.HerdrError) as ei:
        io.send_brief(fleet_io_world.sd, "W1", str(brief), "B")
    assert ei.value.code == code and len(records) == 1
    assert not [c for c in fleet_io_world.fh.calls if c[0] == "agent_state"]
    assert "(Herdr: " not in capsys.readouterr().err
    assert "pending" not in worker_send_delivery(fleet_io_world)


@pytest.mark.usefixtures("no_delivery_pause")
def test_failure_before_the_prompt_clears_pending(fleet_io_world):
    records, _ = setup(fleet_io_world)
    with pytest.raises(FileNotFoundError):
        io.send_brief(fleet_io_world.sd, "W1", str(fleet_io_world.sd / "briefs" / "missing.md"), "B")
    assert records == [] and "pending" not in worker_send_delivery(fleet_io_world)


def remote(monkeypatch, outcome):
    calls = []

    def go(*a):
        calls.append(a)
        if isinstance(outcome, Exception):
            raise outcome
        return "B"

    monkeypatch.setattr(io, "_remote", lambda: types.SimpleNamespace(send_brief=go, send_task=go))
    return calls


@pytest.mark.usefixtures("no_delivery_pause")
@pytest.mark.parametrize("kind", ["brief", "tasks"])
def test_remote_timeout_is_unknown_without_a_judgement(fleet_io_world, monkeypatch, capsys, kind):
    _, brief = setup(fleet_io_world)
    setw_send_delivery(fleet_io_world, machine="mini", remote={"write": True})
    calls = remote(monkeypatch, late(fleet_io_world))
    label = "B" if kind == "brief" else "T3"
    send = (lambda: io.send_brief(fleet_io_world.sd, "W1", str(brief), "B")) if kind == "brief" else (lambda: io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl"))
    with pytest.raises(fleet_io_world.fh.HerdrError):
        send()
    assert f"W1 {label} delivery unknown (Herdr: {LATE}); a resend of {label} is refused" in capsys.readouterr().err
    assert worker_send_delivery(fleet_io_world)["pending"]["label"] == label
    assert not [c for c in fleet_io_world.fh.calls if c[0] == "agent_state"]
    with pytest.raises(fleet_io_world.fh.HerdrError) as ei:
        send()
    assert ei.value.code == "send_pending" and len(calls) == 1


@pytest.mark.usefixtures("no_delivery_pause")
@pytest.mark.parametrize("fails", [False, True])
def test_remote_success_and_other_errors_clear_pending(fleet_io_world, monkeypatch, fails):
    _, brief = setup(fleet_io_world)
    setw_send_delivery(fleet_io_world, machine="mini", remote={"write": True})
    remote(monkeypatch, OSError("push failed") if fails else None)
    if fails:
        with pytest.raises(OSError):
            io.send_brief(fleet_io_world.sd, "W1", str(brief), "B")
    else:
        assert io.send_brief(fleet_io_world.sd, "W1", str(brief), "B") == "B"
        assert io.send(fleet_io_world.sd, fleet_io_world.plan, "W1", ["T3"], "/sl/sl", "/sl") == "T3"
    assert "pending" not in worker_send_delivery(fleet_io_world)


# --- fleet_send_ended_lead_1471 -------------------------------------------------------------------------------------
# fleet send --text to a lead whose run ended starts with a reopen line (#1471).

SPAWNED = 1_764_700_000_000  # ms
START = "Your run has ended: before this work reopen it with "


def setup_send_ended_lead(w, role="lead", archive_ended=SPAWNED / 1000 + 600, orch=False):
    lsd = w.proj / "wt" / ".superlite"
    lsd.mkdir(parents=True)
    if orch:
        (lsd / "orchestrator.json").write_text("{}")
    if archive_ended is not None:
        run = lsd / "runs" / "r1"
        run.mkdir(parents=True)
        (run / "run.json").write_text(json.dumps({"ended": datetime.fromtimestamp(archive_ended).isoformat(timespec="seconds")}))
    data = json.loads((w.sd / "fleet.json").read_text())
    data["workers"]["W1"].update({"role": role, "lead_sd": str(lsd), "spawned": SPAWNED})
    (w.sd / "fleet.json").write_text(json.dumps(data))
    return lsd


def sent(w):
    return [c[2] for c in w.fh.calls if c[0] == "prompt"][-1]


def test_send_to_ended_lead_starts_with_reopen_line(fleet_io_world):
    setup_send_ended_lead(fleet_io_world)
    fleet_io.send_text(fleet_io_world.sd, "W1", "fix X")
    t = sent(fleet_io_world)
    assert t.startswith(START) and "orchestrator set ai --plan .superlite" in t and "fix X" in t


def test_send_to_open_lead_has_no_reopen_line(fleet_io_world):
    setup_send_ended_lead(fleet_io_world, orch=True)
    fleet_io.send_text(fleet_io_world.sd, "W1", "fix X")
    assert "Your run has ended" not in sent(fleet_io_world)


def test_lead_without_archive_has_no_reopen_line(fleet_io_world):
    setup_send_ended_lead(fleet_io_world, archive_ended=None)
    fleet_io.send_text(fleet_io_world.sd, "W1", "fix X")
    assert "Your run has ended" not in sent(fleet_io_world)


def test_archive_before_the_spawn_does_not_count(fleet_io_world):
    setup_send_ended_lead(fleet_io_world, archive_ended=SPAWNED / 1000 - 60)
    fleet_io.send_text(fleet_io_world.sd, "W1", "fix X")
    assert "Your run has ended" not in sent(fleet_io_world)


def test_implementer_gets_no_reopen_line(fleet_io_world):
    setup_send_ended_lead(fleet_io_world, role="implementer")
    fleet_io.send_text(fleet_io_world.sd, "W1", "fix X")
    assert "Your run has ended" not in sent(fleet_io_world)


def test_lookup_error_sends_plain_text(fleet_io_world, monkeypatch):
    setup_send_ended_lead(fleet_io_world)

    def boom(sd):
        raise RuntimeError("x")
    monkeypatch.setattr(run_archive, "run_dirs", boom)
    monkeypatch.setattr(stores_archive, "run_dirs", boom)
    fleet_io.send_text(fleet_io_world.sd, "W1", "fix X")
    assert "Your run has ended" not in sent(fleet_io_world) and "fix X" in sent(fleet_io_world)


def test_reopen_line_names_the_commands():
    t = fleet_io.reopen_line()
    assert t.startswith(START) and "finish --plan .superlite" in t and "orchestrator end --plan .superlite" in t


# --- fleet_send_kinds -----------------------------------------------------------------------------------------------
# #292: `fleet send` takes task ids, --text or --brief, never two of them.

TWO = "error: send takes task ids, --text or --brief, not two of them\n"


def brief_send_kinds(w, name="b.md"):
    p = w.sd / "briefs"; p.mkdir(exist_ok=True); (p / name).write_text("do it\n"); return p / name


def untouched(w):
    assert not any(c[0] == "prompt" for c in w.fh.calls)
    assert json.loads((w.sd / "fleet.json").read_text())["workers"]["W1"]["state"] == "ready"
    assert json.loads((w.sd / "pool.json").read_text())["agents"][0]["busy"] is False


def test_tasks_with_text_is_refused(fleet_io_world, capsys):
    assert fleet_io.main(["send", "W1", "T3", "--text", "x", "--plan", str(fleet_io_world.plan)]) == 2
    assert capsys.readouterr().err == TWO; untouched(fleet_io_world)


def test_tasks_with_brief_is_refused(fleet_io_world, capsys):
    assert fleet_io.main(["send", "W1", "T3", "--brief", str(brief_send_kinds(fleet_io_world)), "--plan", str(fleet_io_world.plan)]) == 2
    assert capsys.readouterr().err == TWO; untouched(fleet_io_world)


def test_text_with_brief_is_refused(fleet_io_world, capsys):
    assert fleet_io.main(["send", "W1", "--text", "x", "--brief", str(brief_send_kinds(fleet_io_world))]) == 2
    assert capsys.readouterr().err == TWO; untouched(fleet_io_world)


def test_all_three_is_refused(fleet_io_world, capsys):
    assert fleet_io.main(["send", "W1", "T3", "--text", "x", "--brief", str(brief_send_kinds(fleet_io_world)), "--plan", str(fleet_io_world.plan)]) == 2
    assert capsys.readouterr().err == TWO; untouched(fleet_io_world)


def test_empty_text_counts(fleet_io_world, capsys):
    assert fleet_io.main(["send", "W1", "T3", "--text", "", "--plan", str(fleet_io_world.plan)]) == 2
    assert capsys.readouterr().err == TWO; untouched(fleet_io_world)


def test_refusal_comes_before_the_brief_check(fleet_io_world, capsys):
    assert fleet_io.main(["send", "W1", "T3", "--brief", "missing.md", "--plan", str(fleet_io_world.plan)]) == 2
    assert capsys.readouterr().err == TWO


def test_single_kinds_still_send(fleet_io_world, capsys):
    assert fleet_io.main(["send", "W1", "T3", "--plan", str(fleet_io_world.plan)]) == 0
    assert "W1 T3 sent" in capsys.readouterr().out
    assert fleet_io.main(["send", "W2", "--text", "hi"]) == 0
    fl = json.loads((fleet_io_world.sd / "fleet.json").read_text()); fl["workers"]["W1"]["state"] = "ready"; fl["workers"]["W1"]["task"] = None
    (fleet_io_world.sd / "fleet.json").write_text(json.dumps(fl))
    pl = json.loads((fleet_io_world.sd / "pool.json").read_text()); pl["agents"][0]["busy"] = False
    (fleet_io_world.sd / "pool.json").write_text(json.dumps(pl))
    assert fleet_io.main(["send", "W1", "--brief", str(brief_send_kinds(fleet_io_world))]) == 0


def test_no_kind_keeps_its_error(fleet_io_world, capsys):
    assert fleet_io.main(["send", "W1"]) == 2
    assert capsys.readouterr().err == "error: send needs task ids, --text or --brief\n"
