"""Fleet roles, role rules and what briefs tell each role."""
import json
import os
import pytest
import re
import types
from pathlib import Path

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from helpers import make_plan, ROOT, SCRIPTS
from helpers.fleet import acc, FakeHerdr, fleet, fleet_io_world, REAL, world

from unit.fleet_support import _start, roots

from superlite.backlog import brief as backlog_brief
from superlite.core import state
from superlite.fleet import brief_rules as fleet_brief_rules, cli as fleet_cli, io as fleet_io, roles as fleet_roles
from superlite.orchestrator import routing
from superlite.workflow import findings


# --- brief_off_limits_1219 ------------------------------------------------------------------------------------------
# #1219: a brief line that starts with `Do not touch:` or `Off-limits:` names a path the worker must not open, so the
# #1015 brief check skips it; the refusal names that route and the fenced-block exemption.

ROUTE = ('or drop the path (#1015); a path the worker must not read or write may stay on a line that starts with '
         '"Do not touch:" or "Off-limits:", and fenced code blocks are not checked (#1219)')


@pytest.mark.parametrize("line", [
    "Do not touch: {p}\n", "Off-limits: {p}\n", "- Do not touch: {p} (the live store)\n", "* off-limits: {p}\n",
    "> DO NOT TOUCH: {p}\n", "1. Off-limits: {p}\n", "**Do not touch:** {p}\n", "**Off-limits**: {p}\n",
    "  Do not touch : {p}\n", "Off-limits: {p}\r\n",
])
def test_marker_line_is_skipped(roots, line):
    assert fleet_cli.outside_paths(line.format(p=f"{roots.other}/spec.md"), roots.proj, roots.sd) == []


@pytest.mark.parametrize("line", [
    "Read {p} first; do not touch: the rest\n", "Never open {p}\n", "Do not touch {p}\n", "Touch: {p}\n",
    "Off limits: {p}\n",
])
def test_other_lines_still_count(roots, line):
    p = f"{roots.other}/spec.md"
    assert fleet_cli.outside_paths(line.format(p=p), roots.proj, roots.sd) == [p]


def test_only_the_marker_line_is_skipped(roots):
    p = f"{roots.other}/spec.md"
    assert fleet_cli.outside_paths(f"Do not touch: {p}\nRead {p} for the schema.\n", roots.proj, roots.sd) == [p]


def test_marker_inside_a_fence_changes_nothing(roots):
    p = f"{roots.other}/spec.md"
    assert fleet_cli.outside_paths(f"```\nDo not touch: {p}\n```\nRead {p}\n", roots.proj, roots.sd) == [p]


def test_brief_with_an_off_limits_line_is_accepted(roots):
    brief = roots.sd / "briefs" / "w.md"; brief.parent.mkdir(parents=True)
    brief.write_text(f"# Writer\nOutput: docs/x.md\nDo not touch: {roots.other}/spec.md (the live store)\n")
    assert fleet_io.brief_refusal(roots.sd, brief, role="writer") is None


def test_refusal_names_the_marker_and_fence_routes(roots):
    brief = roots.sd / "briefs" / "w.md"; brief.parent.mkdir(parents=True)
    brief.write_text(f"# Writer\nNever open {roots.other}/spec.md\n")
    err = fleet_io.brief_refusal(roots.sd, brief, role="writer")
    assert err.startswith("error: brief ") and err.endswith(ROUTE)


def test_lint_line_check_skips_the_marker(roots):
    p = f"{roots.other}/spec.md"
    assert fleet_io.brief_outside(f"- Off-limits: {p}", roots.proj, roots.sd) == []
    assert fleet_io.brief_outside(f"- Read {p}", roots.proj, roots.sd) == [p]


# --- brief_quoted_text_1089 -----------------------------------------------------------------------------------------
# The #1015 brief check reads quoted text and missing paths as text; research may name the outside paths the standing note lists (#1089).

def F(quote=None, fp=None, tier=1):
    d = {"id": "F-1", "file": "a.py", "line": 3, "problem": "p", "fix": "f", "tier": tier, "label": "R1"}
    return findings.finding_line({**d, **({"quote": quote} if quote else {}), **({"fp": fp} if fp else {})})


@pytest.fixture
def r(tmp_path, monkeypatch):
    tmp = tmp_path.resolve(); home = tmp / "home"; home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(fleet_roles, "SKILLS", tmp / "plug" / "skills")
    proj = tmp / "proj"; sd = proj / ".superlite"; sd.mkdir(parents=True)
    other = home / "github" / "other"; (other / "src").mkdir(parents=True); (other / "src" / "a.py").write_text("a\n")
    (home / ".local" / "share").mkdir(parents=True)
    return types.SimpleNamespace(home=home, proj=proj, sd=sd, other=other)


def test_unquoted_blanks_the_standing_note_block():
    text = f"x\n{backlog_brief.NOTE_HEAD}\n    Read /o/a.md\n    and /o/b.md\ny\n"
    assert findings.unquoted(text) == "x\n\n\n\ny\n"


def test_unquoted_empties_a_finding_quote_span():
    assert findings.unquoted(F("x = '~/github/other' `y`", "ab12")) == "- F-1 a.py:3 -  (tier 1, from R1) quote: `` fp: ab12"
    assert findings.unquoted(F("see ~/github/other", tier=2)) == "- F-1 a.py:3 -  (tier 2, from R1) quote: ``"


def test_unquoted_leaves_other_text_alone():
    text = "Read ~/github/other/src/a.py\n```\n/o/x\n```\n"
    assert findings.unquoted(text) == text


def test_local_path_expands_and_joins():
    assert fleet_io.local_path("~/x/../y.md", "/p") == os.path.expanduser("~/y.md")
    assert fleet_io.local_path("../o/a.md", "/p/w") == "/p/o/a.md"
    assert fleet_io.local_path("//abs/x", "/p") == "/abs/x"


def test_existing_outside_path_is_still_named(r):
    assert fleet_io.brief_outside(f"Read {r.other}/src/a.py\n", r.proj, r.sd) == [f"{r.other}/src/a.py"]


def test_missing_paths_are_text(r):
    text = "Deploy to ~/app and ~/.local/share/app/db.sqlite on the host.\n"
    assert fleet_io.brief_outside(text, r.proj, r.sd) == []


def test_note_block_and_quote_pass(r):
    text = f"{backlog_brief.NOTE_HEAD}\n    Reference: {r.other}/src/a.py read-only\n\nFindings:\n{F(f'ROOT = {r.other!s}')}\n"
    assert fleet_io.brief_outside(text, r.proj, r.sd) == []


def test_research_may_name_paths_the_note_lists(r, monkeypatch):
    monkeypatch.setattr(fleet_brief_rules, "research_reads", lambda sd: [str(r.other)])
    text = f"Read {r.other}/src/a.py and {r.home}/github\n"
    assert fleet_io.brief_outside(text, r.proj, r.sd, role="research") == [f"{r.home}/github"]
    assert fleet_io.brief_outside(text, r.proj, r.sd, role="implementer") == [f"{r.other}/src/a.py", f"{r.home}/github"]


def test_brief_refusal_uses_the_text_rules(r):
    brief = r.sd / "briefs" / "fix.md"; brief.parent.mkdir()
    brief.write_text(f"{backlog_brief.NOTE_HEAD}\n    Reference: {r.other}/src/a.py\nDeploy to ~/app.\n")
    assert fleet_io.brief_refusal(r.sd, brief, "fixer") is None
    brief.write_text(f"Read {r.other}/src/a.py\n")
    assert fleet_io.brief_refusal(r.sd, brief, "fixer").startswith("error: brief ")


# --- brief_trims_914 ------------------------------------------------------------------------------------------------
# #914: the task message counts other tasks' files for non-haiku tiers; the review brief lists its files once.

TASKS = [{"id": "T1", "owns": "a.py"}, {"id": "T2", "owns": "b.py, c.py"}, {"id": "T3", "owns": "d.py"}]


def test_task_message_counts_other_files(tmp_path):
    plan = make_plan(tmp_path, TASKS)
    lines = fleet_io.task_message(plan, ["T1"], "/sl/sl", "/sl").splitlines()
    assert "Do not touch: any other file (3 files belong to other tasks; the prime's task list names their owners)" in lines
    assert not any(f in "\n".join(lines) for f in ("b.py", "c.py", "d.py"))


def test_task_message_haiku_keeps_the_list(tmp_path):
    plan = make_plan(tmp_path, TASKS)
    assert "Do not touch: b.py, c.py, d.py" in fleet_io.task_message(plan, ["T1"], "/sl/sl", "/sl", tier="haiku").splitlines()


def test_task_message_alone_unchanged(tmp_path):
    plan = make_plan(tmp_path, TASKS[:1])
    assert "Do not touch: (nothing else is owned)" in fleet_io.task_message(plan, ["T1"], "/sl/sl", "/sl").splitlines()


def test_review_brief_lists_files_once(tmp_path):
    sd = tmp_path / ".superlite"; sd.mkdir()
    plan = make_plan(tmp_path, TASKS)
    out = fleet_io.review_brief(sd, plan, ["T2"], "/sl/sl", "/sl")
    assert "Files in scope: b.py, c.py" in out.splitlines()
    assert "Incident hotspots (`/sl/sl incident hotspots --files <the files in scope, comma-joined>`):" in out.splitlines()
    assert out.count("b.py") == 1


# --- fleet_md_writer_733 --------------------------------------------------------------------------------------------

ROOT_MD_WRITER = Path(__file__).resolve().parents[2]


def _blocked_roles():
    text = (ROOT_MD_WRITER / "skills/subagent-driven-development/fleet.md").read_text(encoding="utf-8")
    line = next(l for l in text.splitlines() if "never call `Agent` for a superlite role" in l)
    m = re.search(r"never call `Agent` for a superlite role \(([^)]*)\); a hook blocks it", line)
    assert m, line
    return [r.strip() for r in m.group(1).split(",")]


def _hook_arms():
    from superlite.hooks.coordinator import FLEET_ROLES  # the agent types the guard sends to the fleet
    return set(FLEET_ROLES)


def _covers(role, arm):
    return arm == role or arm.startswith(role + "-")


def test_fleet_md_blocked_roles_name_writer():
    assert "writer" in _blocked_roles()


def test_each_listed_role_has_a_hook_arm():
    arms = _hook_arms()
    for role in _blocked_roles():
        name = role.replace(" ", "-")
        assert any(_covers(name, a) for a in arms), (role, sorted(arms))


def test_each_hook_arm_is_listed_in_fleet_md():
    names = [r.replace(" ", "-") for r in _blocked_roles()]
    for arm in _hook_arms():
        assert any(_covers(n, arm) for n in names), (arm, names)


# --- fleet_note_rules_1107 ------------------------------------------------------------------------------------------
# spawn's --note check applies fleet_io.brief_outside, the one text rule of the brief checks (#1107).

def _other(tmp_path):
    other = tmp_path / "other"; other.mkdir(); (other / "x.md").write_text("s")
    return other


def _spawn(world, note):
    return fleet_cli.main(["spawn", "--for-review", "T1", "--note", str(note), "--plan", str(world.plan)])


def test_note_copying_standing_note_passes(world, capsys, tmp_path):
    fleet_cli.main(["on"])
    other = _other(tmp_path)
    note = world.proj / "note.md"
    note.write_text(f"Fenced:\n```\ncat {other}/x.md\n```\nF1 bug quote: `see {other}/x.md here`\n")
    _spawn(world, note)
    assert "names paths outside" not in capsys.readouterr().err


def test_note_naming_missing_path_passes(world, capsys):
    fleet_cli.main(["on"])
    note = world.proj / "note.md"; note.write_text("Deploy lives in /nonexistent-host/srv/app today.\n")
    _spawn(world, note)
    assert "names paths outside" not in capsys.readouterr().err


def test_note_naming_existing_outside_path_still_refused(world, capsys, tmp_path):
    fleet_cli.main(["on"])
    other = _other(tmp_path)
    note = world.proj / "note.md"; note.write_text(f"Compare with {other}/x.md.\n")
    assert _spawn(world, note) == 2
    err = capsys.readouterr().err
    assert f"error: note {note.resolve()} names paths outside" in err and f"{other}/x.md" in err


def test_note_check_calls_brief_outside():
    src = (SCRIPTS / "../../../src/superlite/fleet/cli.py").read_text()
    assert "brief_outside(" in src and not re.search(r"outside_paths\(note", src)


# --- fleet_owns_research_b54 ----------------------------------------------------------------------------------------
# Fleet task message: own files never under Do not touch (#364); research workers default to sonnet (#374).

def test_own_files_never_in_do_not_touch(tmp_path):
    plan = make_plan(tmp_path, [{"id": "T1", "owns": "src/guard.py, tests/test_t1.py"}, {"id": "T2", "owns": "src/guard.py, tests/test_t2.py"},
                                {"id": "T3", "owns": "src/c.py, tests/test_t1.py"}], edges=[("T1", "T2")])
    lines = fleet_io.task_message(plan, ["T2"], "/sl/sl", "/sl", tier="haiku").splitlines()
    assert "Owns: src/guard.py, tests/test_t2.py" in lines
    assert "Do not touch: tests/test_t1.py, src/c.py" in lines


def test_batch_owns_cover_every_member(tmp_path):
    plan = make_plan(tmp_path, [{"id": "T1", "owns": "src/a.py"}, {"id": "T2", "owns": "src/b.py, src/a.py"}, {"id": "T3", "owns": "src/a.py, src/b.py"}])
    assert "Do not touch: (nothing else is owned)" in fleet_io.task_message(plan, ["T1", "T2"], "/sl/sl", "/sl").splitlines()


def test_research_defaults_to_sonnet_and_refuses_haiku():
    r = fleet_roles.launch("research", None, routing.load_cfg())
    assert r["model"] == "sonnet" and r["argv"][:4] == ["--agent", "superlite:researcher", "--model", "sonnet"]
    with pytest.raises(ValueError, match="research tier must be"):
        fleet_roles.launch("research", "haiku", routing.load_cfg())


# --- fleet_private_project_1088 -------------------------------------------------------------------------------------
# A fleet spawned from a session's private state folder starts its workers in the launch folder's project (#1088).

@pytest.fixture
def priv(tmp_path, monkeypatch):
    home = tmp_path / "home"; psd = home / "sessions" / "s1.d" / ".superlite"; psd.mkdir(parents=True)
    proj = tmp_path / "proj"; (proj / ".git").mkdir(parents=True); (proj / "src").mkdir(); (proj / "src" / "a.py").write_text("x")
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    for v in ("CLAUDE_PROJECT_DIR", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.chdir(proj / "src")
    return types.SimpleNamespace(home=home, psd=psd, proj=proj, tmp=tmp_path)


def test_private_folder_takes_the_launch_git_root(priv):
    assert state.private(priv.psd) is True
    assert state.project(priv.psd).resolve() == priv.proj.resolve()


def test_claude_project_dir_wins_over_the_cwd(priv, monkeypatch):
    other = priv.tmp / "other"; (other / ".git").mkdir(parents=True); (other / "sub").mkdir()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(other / "sub"))
    assert state.project(priv.psd).resolve() == other.resolve()


def test_launch_folder_outside_git_is_the_project(priv, monkeypatch):
    plain = priv.tmp / "plain"; plain.mkdir(); monkeypatch.chdir(plain)
    assert state.project(priv.psd).resolve() == plain.resolve()


def test_home_inside_a_git_checkout_still_takes_the_launch_project(priv):
    (priv.home / ".git").mkdir()
    assert state.project(priv.psd).resolve() == priv.proj.resolve()


def test_project_folder_keeps_git_root_or_parent(priv):
    a = priv.tmp / "a"; (a / ".git").mkdir(parents=True); (a / "app" / ".superlite").mkdir(parents=True)
    assert state.private(a / "app" / ".superlite") is False
    assert state.project(a / "app" / ".superlite") == a
    b = priv.tmp / "b" / ".superlite"; b.mkdir(parents=True)
    assert state.project(b) == priv.tmp / "b"


def test_outside_paths_judges_a_private_folder_against_its_project(priv):
    assert fleet_cli.outside_paths(f"Read {priv.proj}/src/a.py.\n", priv.psd.parent, priv.psd) == []
    other = priv.tmp / "other"; other.mkdir(); (other / "x.md").write_text("x")
    assert fleet_cli.outside_paths(f"Read {other}/x.md.\n", priv.psd.parent, priv.psd) == [f"{other}/x.md"]


def test_spawn_from_private_folder_starts_in_the_project(world, tmp_path, monkeypatch):
    home = tmp_path / "home"; psd = home / "sessions" / "s1.d" / ".superlite"; psd.mkdir(parents=True)
    monkeypatch.setenv("SUPERLITE_HOME", str(home)); monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    (world.proj / ".git").mkdir(); (world.proj / "src").mkdir(); (world.proj / "src" / "a.py").write_text("x")
    assert fleet_cli.main(["on", "--plan", str(psd)]) == 0
    brief = psd / "briefs" / "R1.md"; brief.parent.mkdir(); brief.write_text(f"Read {world.proj}/src/a.py and answer.\n")
    seen = {}

    def fake_spawn(sd, plan, tier, project, **k):
        seen["project"] = Path(project)
        return {"id": "W1"}
    monkeypatch.setattr(fleet_cli, "spawn", fake_spawn)
    monkeypatch.setattr(fleet_io, "send_brief", lambda *a, **k: None)
    assert fleet_cli.main(["spawn", "--role", "research", "--brief", str(brief), "--plan", str(psd)]) == 0
    assert seen["project"].resolve() == world.proj.resolve()


def test_fleet_takes_every_project_from_state_project():
    src = (SCRIPTS / "../../../src/superlite/fleet/cli.py").read_text(encoding="utf-8")
    assert "state.git_root(sd) or sd.parent" not in src
    assert src.count("state.project(sd)") >= 10
    assert "(#1088)" in fleet_cli.__doc__


# --- fleet_private_rules_1117 ---------------------------------------------------------------------------------------
# A private state folder outside the project gets Read/Edit rules, not --add-dir, so no trust dialog shows (#1117).

def _list(argv):
    i = argv.index("--allowedTools") + 1
    j = i
    while j < len(argv) and not argv[j].startswith("--"):
        j += 1
    return argv[i:j]


@pytest.mark.skipif(REAL, reason="argv is read from the in-process fake")
def test_state_rules_examples():
    assert fleet.state_rules(["--agent", "a", "--disallowedTools", "AskUserQuestion"], Path("/h/sessions/s1.d/.superlite"), "implementer") == [
        "--agent", "a", "--allowedTools", "Read(//h/sessions/s1.d/.superlite/**)", "Edit(//h/sessions/s1.d/.superlite/**)", "--disallowedTools", "AskUserQuestion"]
    assert fleet.state_rules(["--permission-mode", "default", "--allowedTools", "Edit(//p/out.md)", "--disallowedTools", "Bash"], Path("/h/s"), "writer") == [
        "--permission-mode", "default", "--allowedTools", "Edit(//p/out.md)", "Read(//h/s/**)", "--disallowedTools", "Bash"]


@pytest.mark.skipif(REAL, reason="argv is read from the in-process fake")
def test_state_rules_is_idempotent():
    a = ["--agent", "a", "--allowedTools", "Bash(ls)", "--disallowedTools", "X"]
    sd = Path("/h/s")
    assert fleet.state_rules(fleet.state_rules(a, sd, "fixer"), sd, "fixer") == fleet.state_rules(a, sd, "fixer")


@pytest.mark.skipif(REAL, reason="argv is read from the in-process fake")
def test_private_state_folder_gets_rules_not_add_dir(world, tmp_path, monkeypatch):
    monkeypatch.setattr(fleet.state, "private", lambda sd: True)
    fleet.main(["on"]); other = tmp_path / "elsewhere"; other.mkdir()
    fleet.spawn(world.sd, world.plan, None, other, role="implementer")
    argv = _start(world)[2]
    base = f"/{world.sd.resolve().as_posix()}/**"
    assert "--add-dir" not in argv
    assert {f"Read({base})", f"Edit({base})"} <= set(_list(argv))


@pytest.mark.skipif(REAL, reason="argv is read from the in-process fake")
def test_private_research_and_writer_get_read_only(world, tmp_path, monkeypatch):
    monkeypatch.setattr(fleet.state, "private", lambda sd: True)
    fleet.main(["on"]); other = tmp_path / "elsewhere"; other.mkdir()
    base = f"/{world.sd.resolve().as_posix()}/**"
    fleet.spawn(world.sd, world.plan, None, other, role="research")
    out = other / "out.md"
    fleet.spawn(world.sd, world.plan, None, other, role="writer", output=str(out))
    for i in (0, 1):
        argv = _start(world, i)[2]
        assert "--add-dir" not in argv
        assert f"Read({base})" in _list(argv) and f"Edit({base})" not in argv


@pytest.mark.skipif(REAL, reason="argv is read from the in-process fake")
def test_worktree_state_folder_keeps_add_dir(world, tmp_path, monkeypatch):
    monkeypatch.setattr(fleet.state, "private", lambda sd: False)
    fleet.main(["on"]); other = tmp_path / "elsewhere"; other.mkdir()
    fleet.spawn(world.sd, world.plan, None, other, role="research")
    argv = _start(world)[2]
    assert argv[argv.index("--add-dir") + 1] == str(world.sd.resolve())
    assert f"Read(/{world.sd.resolve().as_posix()}/**)" not in argv


# --- fleet_role_alias_1574 ------------------------------------------------------------------------------------------
# `--role researcher` is `research`; an unknown role is refused before any brief check (#1574).

_REAL = fleet_cli.brief_problems
UNKNOWN = "error: unknown role writter; use implementer, fixer, package-reviewer, final-reviewer, research, checker, writer"


def _brief(world, tmp_path):
    other = tmp_path / "other"; other.mkdir(exist_ok=True); (other / "spec.md").write_text("s")
    b = world.sd / "briefs" / "R1.md"; b.parent.mkdir(exist_ok=True)
    b.write_text(f"Read {other}/spec.md.\n")
    return b


def _spawn_role_alias(world, role, b, monkeypatch, capsys):
    monkeypatch.setattr(fleet_io, "send_brief", lambda *a, **k: None)
    problems = []
    real = _REAL
    monkeypatch.setattr(fleet_cli, "brief_problems", lambda *a, **k: problems.append(a[2]) or real(*a, **k))
    code = fleet_cli.main(["spawn", "--role", role, "--brief", str(b), "--plan", str(world.sd)])
    c = capsys.readouterr()
    return code, c.out, c.err, problems


def test_researcher_alias_spawn_matches_research(world, tmp_path, monkeypatch, capsys):
    fleet_cli.main(["on"]); capsys.readouterr()
    b = _brief(world, tmp_path)
    seen = []
    monkeypatch.setattr(fleet_cli, "spawn", lambda *a, **k: seen.append(k["role"]) or {"id": "W1"})
    r1 = _spawn_role_alias(world, "researcher", b, monkeypatch, capsys)
    r2 = _spawn_role_alias(world, "research", b, monkeypatch, capsys)
    assert r1[0] == r2[0] == 0 and r1[3] == r2[3] == ["research"] and "brief rules" not in r1[2]
    assert seen == ["research", "research"]


def test_spawn_researcher_stores_research_role(world, tmp_path, monkeypatch, capsys):
    fleet_cli.main(["on"]); capsys.readouterr()
    b = _brief(world, tmp_path)
    monkeypatch.setattr(fleet_io, "send_brief", lambda *a, **k: None)
    monkeypatch.setattr(fleet_cli, "_placed", lambda *a, **k: None)
    assert fleet_cli.main(["spawn", "--role", "researcher", "--brief", str(b), "--plan", str(world.sd)]) == 0
    workers = json.loads((world.sd / "fleet.json").read_text())["workers"]
    assert [w["role"] for w in workers.values()] == ["research"]


def test_brief_check_researcher_alias(world, tmp_path, capsys):
    b = _brief(world, tmp_path)
    code = fleet_cli.main(["brief", "check", str(b), "--role", "researcher", "--plan", str(world.sd)])
    c = capsys.readouterr()
    assert code == 0 and c.out == f"brief ok: {b.resolve()} (role research)\n"


def test_unknown_role_refused_before_brief_check(world, tmp_path, monkeypatch, capsys):
    fleet_cli.main(["on"]); capsys.readouterr()
    b = _brief(world, tmp_path)
    code, out, err, problems = _spawn_role_alias(world, "writter", b, monkeypatch, capsys)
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


# --- fleet_roles ----------------------------------------------------------------------------------------------------

CFG = routing.load_cfg()
TAIL = fleet_roles.TAIL


def test_implementer_keeps_model_and_prime_and_gets_effort():
    assert fleet_roles.launch("implementer", "sonnet", CFG) == {
        "role": "implementer", "agent": "superlite:implementer", "model": "sonnet", "effort": "medium",
        "argv": ["--agent", "superlite:implementer", "--model", "sonnet", "--effort", "medium"] + TAIL,
        "prime": True, "pool": True, "one_turn": False}
    h = fleet_roles.launch("implementer", "haiku", CFG)
    assert h["argv"][:6] == ["--agent", "superlite:implementer-haiku", "--model", "haiku", "--effort", "high"]
    assert fleet_roles.launch("implementer", None, CFG)["model"] == "sonnet"


@pytest.mark.parametrize("tier,agent,model,effort", [
    (None, "superlite:fixer-sonnet", "sonnet", "medium"), ("1", "superlite:fixer-sonnet", "sonnet", "medium"),
    ("2", "superlite:fixer-sonnet-high", "sonnet", "high"), ("sonnet-high", "superlite:fixer-sonnet-high", "sonnet", "high"),
    ("3", "superlite:fixer-opus", "opus", "high"), ("opus", "superlite:fixer-opus", "opus", "high")])
def test_fixer_tiers_follow_fixing_md(tier, agent, model, effort):
    r = fleet_roles.launch("fixer", tier, CFG)
    assert (r["agent"], r["model"], r["effort"]) == (agent, model, effort)
    assert r["argv"] == ["--agent", agent, "--effort", effort] + TAIL and not r["prime"] and not r["pool"] and r["one_turn"]


def test_reviewers_take_frontmatter_model_without_model_flag():
    f = fleet_roles.launch("final-reviewer", None, CFG)
    assert (f["agent"], f["model"], f["effort"]) == ("superlite:final-reviewer", "opus", "high") and "--model" not in f["argv"]
    p = fleet_roles.launch("package-reviewer", None, CFG)
    assert p["argv"] == ["--agent", "superlite:package-reviewer", "--effort", "medium"] + TAIL and p["model"] == "sonnet"


def test_research_runs_the_read_only_researcher():
    r = fleet_roles.launch("research", None, CFG)
    assert r["argv"] == ["--agent", "superlite:researcher", "--model", "sonnet", "--effort", "low"] + fleet_roles.RESEARCH_TAIL and r["model"] == "sonnet" and r["one_turn"]
    s = fleet_roles.launch("research", "sonnet", CFG)
    assert s["argv"][:4] == ["--agent", "superlite:researcher", "--model", "sonnet"] and s["model"] == "sonnet"


@pytest.mark.parametrize("role,tier", [("lead", None), ("fixer", "haiku"), ("fixer", "4"), ("final-reviewer", "opus"), ("package-reviewer", "sonnet")])
def test_bad_role_or_tier_is_value_error(role, tier):
    with pytest.raises(ValueError):
        fleet_roles.launch(role, tier, CFG)


def test_unknown_role_message_lists_the_roles():
    with pytest.raises(ValueError, match="unknown role lead; use implementer, fixer, package-reviewer, final-reviewer, research"):
        fleet_roles.launch("lead", None, CFG)


def test_env_names_role_and_turns_off_prompt_suggestions():
    assert fleet_roles.env("fixer") == {"SUPERLITE_FLEET_ROLE": "fixer", "CLAUDE_CODE_ENABLE_PROMPT_SUGGESTION": "0"}
    assert fleet_roles.env("implementer")["SUPERLITE_FLEET_ROLE"] == "implementer"


def test_missing_agent_file_drops_effort(tmp_path):
    r = fleet_roles.launch("final-reviewer", None, CFG, agents_dir=tmp_path)
    assert r["argv"] == ["--agent", "superlite:final-reviewer"] + TAIL and r["effort"] is None and r["model"] is None


def test_researcher_agent_is_read_only():
    text = (ROOT / "agents" / "researcher.md").read_text(encoding="utf-8")
    fm = text.split("---")[1]
    assert "name: researcher" in fm and "model: sonnet" in fm and "effort: low" in fm and "tools: Read, Grep, Glob, Bash, Write, Edit, WebSearch, WebFetch\n" in fm
    assert "absolute" in text and "read-only commands" in text and "$SL" not in text


# --- #669: brief-only implementer, tier text ---
def test_launch_brief_only_implementer():
    assert fleet_roles.launch("implementer", None, CFG, brief=True) == {
        "role": "implementer", "agent": "superlite:implementer", "model": "sonnet", "effort": "medium",
        "argv": ["--agent", "superlite:implementer", "--model", "sonnet", "--effort", "medium"] + TAIL,
        "prime": False, "pool": False, "one_turn": True}


def test_launch_brief_ignored_for_other_roles():
    for role, tier in (("fixer", "1"), ("research", None), ("package-reviewer", None)):
        assert fleet_roles.launch(role, tier, CFG, brief=True) == fleet_roles.launch(role, tier, CFG)


@pytest.mark.parametrize("role", ["package-reviewer", "final-reviewer", "checker"])
def test_tier_refusal_names_tier_roles(role):
    with pytest.raises(ValueError, match=r"^%s takes no --tier \(its agent file sets the model\); --tier works for implementer, fixer, research and writer$" % role):
        fleet_roles.launch(role, "opus", CFG)


def test_brief_only_text():
    assert fleet_roles.BRIEF_ONLY.startswith("No prime and no plan run: this brief is your whole task")
    assert "plain `git add <files>` and `git commit`" in fleet_roles.BRIEF_ONLY


_skip_real = pytest.mark.skipif(REAL, reason="calls are read from the in-process fake")


def _brief_roles(world):
    f = world.proj / "b.md"; f.write_text("do it\n"); return f


def _prompts(world):
    return [c[2] for c in world.fh.calls if c[0] == "prompt"]


@_skip_real
def test_spawn_brief_only_implementer_without_prime(world, monkeypatch):
    from superlite.fleet import io as fleet_io
    from superlite.fleet import wire as _fleet_wire; monkeypatch.setattr(fleet_io, "hc", world.fh); monkeypatch.setattr(_fleet_wire, "hc", world.fh); monkeypatch.setattr(_fleet_wire, "took_brief", lambda *a, **k: True)
    fleet.main(["on"]); (world.sd / "prime.md").unlink(); F = _brief_roles(world)
    assert fleet.main(["spawn", "--role", "implementer", "--brief", str(F), "--plan", str(world.sd)]) == 0
    ps = _prompts(world)
    assert not any("prime.md" in p for p in ps)
    hits = [p for p in ps if p.startswith(fleet_roles.BRIEF_ONLY)]
    assert len(hits) == 1 and f"Read {F.resolve()}" in hits[0]
    pj = world.sd / "pool.json"
    assert not pj.exists() or json.loads(pj.read_text())["agents"] == []
    rec = json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]
    assert rec["one_turn"] is True and rec["brief_only"] is True


@_skip_real
def test_spawn_implementer_with_prime_and_brief_keeps_prime(world, monkeypatch):
    from superlite.fleet import io as fleet_io
    from superlite.fleet import wire as _fleet_wire; monkeypatch.setattr(fleet_io, "hc", world.fh); monkeypatch.setattr(_fleet_wire, "hc", world.fh)
    fleet.main(["on"]); F = _brief_roles(world)
    assert fleet.main(["spawn", "--role", "implementer", "--brief", str(F), "--plan", str(world.sd)]) == 0
    ps = _prompts(world)
    assert "prime.md" in ps[0]
    assert not any(fleet_roles.BRIEF_ONLY in p for p in ps)
    assert json.loads((world.sd / "pool.json").read_text())["agents"][0]["id"] == "W1"


@_skip_real
def test_spawn_implementer_no_prime_no_brief_blocked(world, capsys):
    fleet.main(["on"]); (world.sd / "prime.md").unlink(); world.fh.calls.clear()
    with pytest.raises(SystemExit) as e:
        fleet.main(["spawn", "--role", "implementer", "--plan", str(world.sd)])
    assert e.value.code == 3
    assert capsys.readouterr().out.strip() == f"BLOCKED: no {world.sd.resolve()}/prime.md; run build_prime --plan PLAN first, or pass --brief FILE for a brief-only task outside a plan run"
    assert "start_agent" not in [c[0] for c in world.fh.calls]


# --- fleet_roles_brief_1363 -----------------------------------------------------------------------------------------

UDID = "0A1B2C3D-0000-1111-2222-333344445555"


@pytest.mark.parametrize("line,path", [
    ("Output: a.md\n", "a.md"), ("- Output: a.md", "a.md"), ("* Output: a.md", "a.md"), ("1. Output: a.md", "a.md"),
    ("> Output: a.md", "a.md"), ("**Output:** a.md", "a.md"), ("**Output**: a.md", "a.md"), ("__Output:__ a.md", "a.md"),
    ("- **Output:** `docs/r.md` (the answer)\n", "docs/r.md"), ("Output: \"docs/r.md\"", "docs/r.md"),
    ("Output: docs/r.md, then stop", "docs/r.md"), ("Output: docs/r.md.", "docs/r.md"), ("Output: /p/r.md (note)", "/p/r.md")])
def test_output_line_forms(line, path):
    assert fleet_roles.output_line(line) == (path, None)


@pytest.mark.parametrize("line", ["Output:", "Output: none", "Output: docs/", "Output: ..", "**Output:** a table"])
def test_output_line_bad_lines(line):
    assert fleet_roles.output_line(line + "\n") == (None, line.strip())


def test_output_line_is_line_local():
    assert fleet_roles.output_line("Output:\na.md\n") == (None, "Output:")


def test_output_line_first_label_wins():
    assert fleet_roles.output_line("Output: a.md\nOutput: b.md\n") == ("a.md", None)
    assert fleet_roles.output_line("Output:\nOutput: b.md\n") == (None, "Output:")


def test_output_line_lowercase_is_no_label():
    assert fleet_roles.output_line("output: a.md\n") == (None, None)
    assert fleet_roles.output_line("no label\n") == (None, None)


def test_argv_rules_reads_allowed_slice_only():
    argv = ["claude", "--allowedTools", "Read", "--disallowedTools", "Edit(//x)", "WebSearch"]
    assert fleet_roles.argv_rules(argv) == (None, False)


def test_argv_rules_examples():
    assert fleet_roles.argv_rules(["claude", *fleet_roles.research_tail("/p/r.md", True)]) == ("/p/r.md", True)
    assert fleet_roles.argv_rules(["claude", *fleet_roles.research_tail()]) == (None, False)
    assert fleet_roles.argv_rules([]) == (None, False)


@pytest.mark.parametrize("text", ["Use WebSearch", "use webfetch", "do web research", "WEB SEARCH it", "official docs", "Official Documentation"])
def test_web_warning_terms(text):
    got = fleet_roles.brief_warnings(text, "research", False)
    assert len(got) == 1 and "--web (#1363)" in got[0]
    assert fleet_roles.brief_warnings(text, "research", True) == []
    assert fleet_roles.brief_warnings(text, "checker", False) == [] and fleet_roles.brief_warnings(text, "implementer", False) == []


def test_web_warning_text():
    assert fleet_roles.brief_warnings("Use WebSearch for the docs.", "research", False) == [
        "warning: the brief asks for web access ('WebSearch') but the research worker has no WebSearch or WebFetch; spawn it with --web (#1363)"]


def test_udid_warning_and_preface():
    assert fleet_roles.brief_warnings(f"Check on {UDID}.", "checker", False) == [
        f"note: the brief names simulator {UDID}; informational only, no brief wording turns it off: a checker uses only its own "
        "sl-check-<ROOT folder name> simulator, never one with another name (agents/checker.md, Simulators), so a brief can ask for "
        "a device type, launch arguments or a URL, not that device or its state; the checker names the device it used on its "
        "report's first line (#1363)"]
    assert fleet_roles.checker_preface(f"Check on {UDID}.") == (
        f"Your brief names simulator {UDID}: say on your report's first line which device you checked on and, if it is not that one, why (#1363).")
    assert fleet_roles.checker_preface("no device") == ""


def test_udid_lowercase_is_no_simulator():
    t = "session 0a1b2c3d-0000-1111-2222-333344445555"
    assert fleet_roles.brief_warnings(t, "checker", False) == [] and fleet_roles.checker_preface(t) == ""


def test_two_udids_one_warning():
    other = "FFFFFFFF-0000-1111-2222-333344445555"
    got = fleet_roles.brief_warnings(f"{UDID} and {other} and {UDID}", "checker", False)
    assert len(got) == 1 and f"simulator {UDID}, {other};" in got[0]


def test_brief_rules_text():
    assert fleet_roles.BRIEF_RULES == (
        "brief rules (#1363): the brief file lies in the project, the run folder or the plugin skills folder; it names no existing path outside them, "
        "except in a fenced code block, on a line that starts with \"Do not touch:\" or \"Off-limits:\", in the copied standing note or as a shared "
        "machine-wide path the lead brief lists; it never names the worker's report file (<run folder>/fleet/reports/<label>.md or .json); a writer's "
        "or research worker's one writable file is the brief's Output: <file> line, inside the project or the run folder, fixed when the worker is "
        "spawned; a research worker has WebSearch and WebFetch only when spawned with --web.")


# --- fleet_roles_checker_600 ----------------------------------------------------------------------------------------
# #600: the checker fleet role runs superlite:checker as a one-turn brief worker; it takes no --tier.

def test_checker_launch_reads_its_agent_file(tmp_path):
    (tmp_path / "checker.md").write_text("---\nname: checker\nmodel: sonnet\neffort: high\n---\nbody\n", encoding="utf-8")
    r = fleet_roles.launch("checker", None, CFG, agents_dir=tmp_path)
    assert r == {"role": "checker", "agent": "superlite:checker", "model": "sonnet", "effort": "high",
                 "argv": ["--agent", "superlite:checker", "--effort", "high"] + TAIL,
                 "prime": False, "pool": False, "one_turn": True}


@pytest.mark.parametrize("tier", ["sonnet", "opus", "1"])
def test_checker_takes_no_tier(tier):
    with pytest.raises(ValueError, match="checker takes no --tier"):
        fleet_roles.launch("checker", tier, CFG)


def test_unknown_role_lists_checker():
    assert fleet_roles.ROLES[-2:] == ("checker", "writer")
    with pytest.raises(ValueError, match="^unknown role lead; use implementer, fixer, package-reviewer, final-reviewer, research, checker, writer$"):
        fleet_roles.launch("lead", None, CFG)


def test_checker_env_names_the_role():
    assert fleet_roles.env("checker")["SUPERLITE_FLEET_ROLE"] == "checker"


# --- fleet_roles_docs -----------------------------------------------------------------------------------------------

def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def test_fixing_md_routes_fleet_fixes():
    t = read("skills/subagent-driven-development/fixing.md")
    for s in ("(fleet off only)", "fresh fixer worker"):
        assert s in t, s
    assert 'bash "$SL"' not in t


def test_docs_fleet_md_covers_roles():
    t = read("docs/fleet.md")
    for s in ("--role", "fixer", "package-reviewer", "final-reviewer", "research", "--effort", ".superlite/briefs/",
              "auto mode", "CLAUDE_CODE_ENABLE_PROMPT_SUGGESTION=0", "findings=", "fleet run --layer",
              "APPROVED", "CHANGES_REQUESTED", "fleet off", "agents/researcher.md"):
        assert s in t, s
    assert "Reviewers, fixers and the final reviewer stay in-process" not in t
    assert "only implementer tasks of a taskgraph plan run in panes" not in t


def test_docs_fleet_md_keeps_earlier_contract_words():
    t = read("docs/fleet.md")
    for s in ("before the first dispatch", "sl-<repo>-<worktree>-w", "implementer", "in-process", "report BLOCKED",
              "never fall back to in-process", "4 panes", "20 rows", "fleet/agents"):
        assert s in t, s


SAFE_AGENTS = ("agents/fixer-opus.md", "agents/fixer-sonnet-high.md", "agents/fixer-sonnet.md", "agents/package-reviewer.md")
SAFE_EDITS = [
    "- Edits: change source files with exact-match `Edit` calls only; never a bulk regex, `sed -i` or script rewrite of a source file (a broad pattern can match an earlier, similar string and delete code). An `Edit` call fails when its old text is missing or not unique, so skip a routine read-back: read the changed lines back only after an ambiguous edit (a short old text, or similar code nearby), an edit with `replace_all` or several sites, or when the file may have changed since you read it. A `Reviewed version:` line in the brief names the checkpoint holding the reviewed files: `git show <sha>:<path>` prints a file as reviewed.",
    "- Wording or rename fix: prove it with a `grep` that shows zero matches of the old text and say so on its report line (`- grep: 0 matches`). A `run_tests --fast` run over docs-only files that matched no test is no pass; never report it as one.",
    "- Waiting: wait for a background command through its completion notice or by its PID (`wait <pid>` in the shell that started it), never with `pgrep -f` on a string the waiting command line itself contains: the pattern matches the waiting shell, so the wait never ends.",
    "- Experiments: run a diagnosis experiment that changes code in a mutation tree, never edited and reverted in the shared tree: `<abs sl> mutate start <sha> --name NAME` from `Root:`, `cd` into the printed `tree:`, then `cd` back to `Root:` before `<abs sl> mutate end NAME`; never `git checkout --`, `git restore` or `git stash` in the shared tree, where other workers have uncommitted edits. Before your report, `git diff` of the files you touched holds only your fix; the report says `shared tree: only the fix`.",
]
OUTSIDE_RUN = "- Outside a run (the brief names no task id `Tn` and no plan, or says outside a run): commit only the files you changed (your fixes and their regression tests) with plain `git add <files>` and `git commit` in the brief's folder once their focused tests pass; leave every other file as it is, and a fix that needs a file outside the brief's folder or scope stays open (`out of scope: ...`). Inside a run every rule above stays; this rule is the one exception to the `git add` and `commit` ban."
FIXING_LINE = "Safe edits (agents/fixer-*.md, agents/package-reviewer.md): exact-match `Edit` only with no routine read-back (only an ambiguous, multi-site or stale edit is read back), a `grep` with zero matches proves a wording fix, waits by completion notice or PID (never a self-matching `pgrep -f`), experiments in a mutation tree (`sl mutate start`), never `git checkout --` in the shared tree; each fix brief's `Reviewed version:` line names the checkpoint of the reviewed files."


def test_safe_edit_block_in_fixers_and_reviewer():
    for f in SAFE_AGENTS:
        lines = read(f).splitlines()
        for b in SAFE_EDITS:
            assert lines.count(b) == 1, (f, b[:30])
        i = next(n for n, l in enumerate(lines) if l.startswith("- Formatting: only when the project names a format command"))
        assert lines[i + 1:i + 5] == SAFE_EDITS, f


def test_safe_edit_rules_name_the_hazards():
    for f in SAFE_AGENTS:
        t = read(f)
        assert "re-read the changed lines after each edit" not in t, f  # #1950: no routine read-back
        for s in ("exact-match `Edit`", "skip a routine read-back", "zero matches", "`pgrep -f`", "mutate start <sha> --name NAME`",
                  "mutation tree", "mutate end NAME`", "never `git checkout --`", "shared tree: only the fix"):
            assert s in t, (f, s)


def test_package_reviewer_commits_outside_a_run():
    t = read("agents/package-reviewer.md")
    assert OUTSIDE_RUN in t.splitlines()
    desc = next(l for l in t.splitlines() if l.startswith("description:"))
    assert "outside a run" in desc.lower()
    never = next(l for l in t.splitlines() if l.startswith("- Never run `git add`"))
    assert "The coordinator commits" in never


def test_fixing_md_names_safe_edits():
    t = read("skills/subagent-driven-development/fixing.md")
    assert FIXING_LINE in t.split("\n\n")
    assert t.index(FIXING_LINE) < t.index("**After the run:**")


# --- fleet_roles_git_deny_784 ---------------------------------------------------------------------------------------
# #784: every fleet worker role is denied git checkout, git restore and git stash in the shared tree.

DENY = ["Bash(git checkout *)", "Bash(git restore *)", "Bash(git stash)", "Bash(git stash *)"]


@pytest.mark.parametrize("role,tier", [("implementer", "sonnet"), ("implementer", "haiku"), ("fixer", "2"),
                                       ("package-reviewer", None), ("final-reviewer", None), ("checker", None),
                                       ("research", None)])
def test_every_worker_role_denies_git_tree_commands(role, tier):
    argv = fleet_roles.launch(role, tier, CFG)["argv"]
    i = argv.index("--disallowedTools")
    assert argv[i + 1] == "AskUserQuestion"
    assert all(d in argv[i + 1:] for d in DENY)
    assert argv.count("--disallowedTools") == 1


def test_writer_keeps_its_own_deny_list(tmp_path):
    argv = fleet_roles.launch("writer", None, CFG, output=str(tmp_path / "x.md"))["argv"]
    assert argv[-4:] == ["--disallowedTools", "AskUserQuestion", "Bash", "NotebookEdit"]
    assert argv.count("--disallowedTools") == 1


def test_lean_argv_keeps_each_deny_name_once():
    argv = fleet_cli.lean_argv(fleet_roles.launch("implementer", "sonnet", CFG)["argv"], None, ["Bash(git stash)"])
    assert all(argv.count(d) == 1 for d in DENY)


# --- fleet_roles_remote_1385 ----------------------------------------------------------------------------------------

TXT = ("warning: the brief asks for a remote read ('{m}') but a {r} worker cannot read a remote system (no ssh; a query to another "
       "host or a remote data store is refused); fetch the data yourself and put it, or a local file holding it, into the brief (#1385)")


@pytest.mark.parametrize("text, role, hit", [
    ("ssh mac2 cat /var/log/x", "research", "ssh"),
    ("Run SSH mac2 uptime", "checker", "SSH"),
    ("query the Remote Host db", "research", "Remote Host"),
    ("open ssh://mac2/x", "checker", "ssh"),
    ("read the .ssh/config file", "research", None),
    ("sshd logs", "research", None),
    ("ssh-agent socket", "checker", None),
    ("pass --ssh to it", "research", None),
    ("ssh mac2 ls", "implementer", None),
    ("ssh mac2 ls", "writer", None),
])
def test_remote_terms(text, role, hit):
    out = [w for w in fleet_roles.brief_warnings(text, role, True) if "(#1385)" in w]
    assert out == ([TXT.format(m=hit, r=role)] if hit else [])


def test_remote_text():
    assert fleet_roles.brief_warnings("ssh mac2 cat /var/log/x", "research", False)[-1] == TXT.format(m="ssh", r="research")


def test_remote_after_existing():
    out = fleet_roles.brief_warnings("check on 0A1B2C3D-0A1B-0A1B-0A1B-0A1B2C3D4E5F after ssh mac2", "checker", False)
    assert len(out) == 2 and "(#1363)" in out[0] and out[1] == TXT.format(m="ssh", r="checker")


@pytest.fixture
def no_path(monkeypatch):
    monkeypatch.setattr(fleet_roles.shutil, "which", lambda n, *a, **k: None)


@pytest.mark.parametrize("text, hit", [
    ("Read the log over ssh on mxn.", "ssh"),
    ("Fetch it via SSH.", "SSH"),
    ("ssh into mxn and read the log", "ssh"),
    ("SSH to the build host first.", "SSH"),
    ("Then ssh max@mxn uptime.", "ssh"),
    ("Read x on ssh <host>.", "ssh"),
    ("Read the log (`ssh mxn cat /var/log/x`).", "ssh"),
    ("- ssh mxn 'cat /var/log/x'", "ssh"),
    ("```bash\nssh mxn uptime\n```", "ssh"),
])
def test_ssh_instruction_warns(no_path, text, hit):
    assert [w for w in fleet_roles.brief_warnings(text, "research", True) if "(#1385)" in w] == [TXT.format(m=hit, r="research")]
    assert fleet_roles.remote_ask(text) == hit


@pytest.mark.parametrize("text", [
    "Count tool output by kind (web, ssh, git/gh).",
    "Kinds: web, ssh, git/gh, sl output, other.",
    "Group the ssh output by host.",
    "The brief named ssh only as a noun.",
    "You have no ssh, so read local files.",
    "Do not use ssh.",
    "- ssh output: 4000 characters",
    "ssh, git and web results",
    "The `ssh` category is large.",
])
@pytest.mark.parametrize("role", ["research", "checker"])
def test_ssh_noun_is_quiet(text, role):
    assert [w for w in fleet_roles.brief_warnings(text, role, True) if "(#1385)" in w] == []
    assert fleet_roles.remote_ask(text) is None


@pytest.mark.parametrize("text", ["Please ssh mxn and read the log.", "ssh mxn uptime", "First ssh mxn, then read /var/log/x."])
def test_ssh_plain_host_instruction_warns(no_path, text):
    assert fleet_roles.remote_ask(text) == "ssh"


@pytest.mark.parametrize("text", [
    "SSH output was truncated.",
    "- ssh output by host",
    "The `ssh output` category grew.",
    "ssh sessions are counted per host.",
    "Sum the ssh calls.",
])
def test_ssh_compound_noun_is_quiet(text):
    assert fleet_roles.remote_ask(text) is None


@pytest.mark.parametrize("text", [
    "Count tool output by kind (web, ssh, git/gh).",
    "Group the ssh output by host.",
    "The brief named ssh only as a noun.",
    "SSH output was truncated.",
])
def test_ssh_noun_brief_has_no_warning_at_all(monkeypatch, text):
    monkeypatch.setattr(fleet_roles.shutil, "which", lambda n, *a, **k: "/usr/bin/" + n if n in {"ssh", "git", "ls"} else None)
    assert fleet_roles.brief_warnings(text, "research", False) == []


def test_remote_ask_is_linear_on_one_long_line():
    import time

    def best(t):
        b = None
        for _ in range(3):
            t0 = time.perf_counter()
            assert fleet_roles.remote_ask(t) == "ssh"
            d = time.perf_counter() - t0
            b = d if b is None else min(b, d)
        return b

    make = lambda n: "web, ssh, git/gh, the ssh output, " * n + "then ssh mac2"  # noqa: E731
    t1, t2 = best(make(5000)), best(make(10000))
    assert t2 < 3 * t1 + 0.05 and t2 < 10.0, (t1, t2)


@pytest.mark.parametrize("text", [
    "Compare the categories: ssh and git.",
    "- ssh and git",
    "Kinds: ssh or git.",
    "ssh plus git results",
])
def test_ssh_list_conjunction_is_no_host(text):
    assert fleet_roles.remote_ask(text) is None


def test_ssh_bare_host_after_colon_still_warns():
    assert fleet_roles.remote_ask("Then: ssh mxn uptime") == "ssh"


# --- fleet_roles_skill ----------------------------------------------------------------------------------------------

SDD = ROOT / "skills" / "subagent-driven-development"
LINE = 'Fleet mode (user asks): `"$SL" fleet on` before the first dispatch, then `fleet.md`: every role a worker, never in-process; missing or BLOCKED: report BLOCKED.'


def read_roles_skill(name):
    return (SDD / name).read_text(encoding="utf-8")


def test_sdd_fleet_line_sends_every_role_to_fleet():
    sdd = read_roles_skill("SKILL.md")
    assert LINE in sdd.splitlines() and "with the Agent calls" not in sdd


def test_fleet_md_names_each_role_and_its_command():
    t = read_roles_skill("fleet.md")
    for s in ("fleet spawn --for-dispatch", "briefs/wave0.md", "--role package-reviewer", "--role final-reviewer",
              "review-packet.md", "findings route", "--role fixer --tier", "--role research", "fleet send Wn --brief",
              ".superlite/briefs/", "fleet run --layer", "scripts/test_layers.py", "findings=", "UNKNOWN",
              "never call `Agent` for a superlite role", "stopped by `fleet wait`", "fleet send Wn --text"):
        assert s in t, s


def test_fleet_md_keeps_earlier_contract_words():
    t = read_roles_skill("fleet.md")
    for s in ("before the first dispatch", "sl-<repo>-<worktree>-w", "implementer", "in-process", "report BLOCKED",
              "never fall back to in-process", "one taskgraph plan in one checkout", "in addition", "fleet stop --all"):
        assert s in t, s
    assert "Reviewers, fixers and the final reviewer stay in-process" not in t


# --- fleet_roles_spawn ----------------------------------------------------------------------------------------------

def _env(world):
    return next(c for c in world.fh.calls if c[0] == "create_workspace")[2]


def _workers(world):
    return json.loads((world.sd / "fleet.json").read_text())["workers"]


def _killed(*a):
    raise KeyboardInterrupt  # the caller's own pane closes with the workspace


@pytest.mark.skipif(REAL, reason="argv and calls are read from the in-process fake")
def test_final_reviewer_skips_prime_and_pool(world, capsys):
    fleet.main(["on"])
    r = fleet.spawn(world.sd, world.plan, None, world.proj, role="final-reviewer")
    assert r == {"id": "W1", "account": "claude3", "pane_id": "w6:p1", "agent": "superlite:final-reviewer", "model": "opus", "role": "final-reviewer"}
    argv = _start(world)[2]
    assert argv[:4] == ["--agent", "superlite:final-reviewer", "--effort", "high"] and "--model" not in argv
    assert not any(c[0] == "prompt" for c in world.fh.calls)
    w = _workers(world)["W1"]
    assert (w["state"], w["role"], w["one_turn"]) == ("ready", "final-reviewer", True)
    pool = world.sd / "pool.json"
    assert not pool.exists() or json.loads(pool.read_text())["agents"] == []
    assert "W1 account=claude3 pane=w6:p1 agent=superlite:final-reviewer role=final-reviewer" in capsys.readouterr().out


@pytest.mark.skipif(REAL, reason="argv and calls are read from the in-process fake")
def test_fixer_env_names_role_and_turns_off_suggestions(world):
    fleet.main(["on"]); fleet.spawn(world.sd, world.plan, "2", world.proj, role="fixer")
    env = _env(world)
    assert env["SUPERLITE_FLEET_ROLE"] == "fixer" and env["CLAUDE_CODE_ENABLE_PROMPT_SUGGESTION"] == "0"
    assert env["SUPERLITE_FLEET_AGENT"] == "superlite:fixer-sonnet-high" and env["SUPERLITE_FINAL_REVIEW"] == "off"
    assert _start(world)[2][:4] == ["--agent", "superlite:fixer-sonnet-high", "--effort", "high"]


@pytest.mark.skipif(REAL, reason="argv and calls are read from the in-process fake")
def test_implementer_keeps_prime_pool_and_line(world, capsys):
    fleet.main(["on"]); r = fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert r["role"] == "implementer" and any(c[0] == "prompt" and "prime.md" in c[2] for c in world.fh.calls)
    assert _start(world)[2][:6] == ["--agent", "superlite:implementer", "--model", "sonnet", "--effort", "medium"]
    assert json.loads((world.sd / "pool.json").read_text())["agents"][0]["id"] == "W1"
    out = capsys.readouterr().out
    assert "W1 account=claude3 pane=w6:p1 agent=superlite:implementer\n" in out and "role=" not in out
    assert _env(world)["SUPERLITE_FLEET_ROLE"] == "implementer"


@pytest.mark.skipif(REAL, reason="argv and calls are read from the in-process fake")
def test_state_dir_outside_the_project_is_added(world, tmp_path):
    fleet.main(["on"]); other = tmp_path / "elsewhere"; other.mkdir()
    fleet.spawn(world.sd, world.plan, None, other, role="research")
    argv = _start(world)[2]
    assert argv[argv.index("--add-dir") + 1] == str(world.sd.resolve())
    fleet.spawn(world.sd, world.plan, None, world.proj, role="research")
    assert "--add-dir" not in _start(world, 1)[2]


@pytest.mark.skipif(REAL, reason="argv and calls are read from the in-process fake")
def test_unknown_role_is_exit_2(world, capsys):
    fleet.main(["on"])
    assert fleet.main(["spawn", "--role", "bogus"]) == 2
    assert "unknown role bogus" in capsys.readouterr().err and not world.fh.calls


@pytest.mark.skipif(REAL, reason="argv and calls are read from the in-process fake")
def test_lead_role_without_plan_is_exit_2(world, capsys):
    fleet.main(["on"])
    assert fleet.main(["spawn", "--role", "lead"]) == 2
    assert "--role lead needs --plan P" in capsys.readouterr().err and not world.fh.calls


@pytest.mark.skipif(REAL, reason="argv and calls are read from the in-process fake")
def test_choose_account_and_open_pane_examples(world):
    fleet.main(["on"])
    assert fleet.choose_account(world.sd, "sonnet", {"HOME": "/u"}) == ("claude3", "/u/.claude-account3", "claude3")
    pane = fleet.open_pane(world.sd, "W1", str(world.proj), {"CLAUDE_CONFIG_DIR": "/u/.claude-account3"},
                           {"role": "layer", "state": "busy", "task": "layer-headless"})
    data = json.loads((world.sd / "fleet.json").read_text())
    assert pane == "w6:p1" and data["workspace_id"] == "w6"
    assert data["workers"]["W1"] == {"role": "layer", "state": "busy", "task": "layer-headless", "pane_id": "w6:p1"}


@pytest.mark.skipif(REAL, reason="argv and calls are read from the in-process fake")
def test_choose_account_without_headroom_blocks(world, monkeypatch, capsys):
    fleet.main(["on", "--accounts", "claude1"])
    monkeypatch.setattr(fleet.ac, "read_usage", lambda env=None: {"accounts": [acc("claude1", 1, session=99)]})
    with pytest.raises(SystemExit) as e:
        fleet.choose_account(world.sd, "sonnet", {"HOME": "/u"})
    assert e.value.code == 3 and "BLOCKED: no account with headroom" in capsys.readouterr().out


@pytest.mark.skipif(REAL, reason="argv and calls are read from the in-process fake")
def test_off_from_inside_the_workspace_writes_state_first(world, capsys):
    fleet.main(["on"]); fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    world.fh.close_workspace = _killed
    with pytest.raises(KeyboardInterrupt):
        fleet.main(["off"])
    assert not (world.sd / "fleet.json").exists() and "fleet: off" in capsys.readouterr().out


@pytest.mark.skipif(REAL, reason="argv and calls are read from the in-process fake")
def test_stop_of_the_last_worker_clears_the_workspace_first(world):
    fleet.main(["on"]); fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    world.fh.close_workspace = _killed
    with pytest.raises(KeyboardInterrupt):
        fleet.stop(world.sd, ["W1"])
    data = json.loads((world.sd / "fleet.json").read_text())
    assert data["workspace_id"] is None and data["workers"]["W1"]["state"] == "stopped"


@pytest.mark.skipif(REAL, reason="argv and calls are read from the in-process fake")
def test_run_is_delegated_to_fleet_layer(world, monkeypatch):
    seen = []
    from superlite.fleet import layer as fleet_layer
    monkeypatch.setattr(fleet_layer, "main", lambda argv: seen.append(argv) or 0)
    assert fleet.main(["run", "--layer", "headless", "--plan", str(world.plan)]) == 0
    assert seen == [["--layer", "headless", "--plan", str(world.plan)]]


@pytest.mark.skipif(REAL, reason="argv and calls are read from the in-process fake")
def test_status_names_non_implementer_roles(world, capsys):
    fleet.main(["on"]); fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    fleet.spawn(world.sd, world.plan, None, world.proj, role="package-reviewer")
    capsys.readouterr(); fleet.main(["status"])
    lines = capsys.readouterr().out.splitlines()
    assert lines[1].startswith("W1 ready") and "role=" not in lines[1]
    assert lines[2].startswith("W2 ready") and lines[2].endswith(" role=package-reviewer")


# --- fleet_roles_writer_1702 ----------------------------------------------------------------------------------------
# A writer brief that asks its worker to run a command warns at brief check, spawn and send; the writer reads the command for its limits (#1702).

HEAD = "warning: the brief asks for commands a writer cannot run: "
TAIL_ROLES_WRITER = ("; a writer has no shell, so write the limits any check among them enforces (such as a line length or a banned word) "
        "into the brief, and run that check yourself on its Output file after it reports (#1702)")


def warn(text, sd=None):
    return [w for w in fleet_roles.brief_warnings(text, "writer", False, sd=sd) if "(#1702)" in w]


@pytest.mark.usefixtures("no_path")
@pytest.mark.parametrize("text,cmds", [
    ("Fix the sentence in tools/pool.md; it must pass `scripts/lint-notes tools/pool.md`.", ["scripts/lint-notes tools/pool.md"]),
    ("Run `scripts/lint-notes tools/pool.md` and `markdownlint tools/pool.md` on the result.",
     ["scripts/lint-notes tools/pool.md", "markdownlint tools/pool.md"]),
    ("Lint it with `scripts/lint-notes`.", ["scripts/lint-notes"]),
    ("Make it pass `scripts/lint-notes`, then run `git diff`.", ["scripts/lint-notes", "git diff"]),
    ("Then run tests/scripts/check.sh on the file.", ["tests/scripts/check.sh"]),
    ("Run pytest -q tests/a.py.", ["pytest -q tests/a.py"]),
    ("Run `scripts/lint-notes` twice: run `scripts/lint-notes`.", ["scripts/lint-notes"]),
    ("Write this line: `sl run_tests --full` runs the unit layer.", []),
    ("The doc quotes `python3 tools/x.py --dry-run` as an example.", []),
    ("Add the example with python3 tools/x.py to the note.", []),
    ("```bash\nscripts/lint-notes x.md\n```\nCopy the block above into the note.", []),
    ("~~~\nrun `scripts/lint-notes`\n~~~", []),
    ("Do not run `git commit`; never run scripts/x.sh.", []),
    ("Read `docs/fleet.md` and `fleet_roles.py:353`.", []),
    ("Run `--help`.", []),
    ("an `unclosed span and run", []),
    ("It must pass `lint x`.\r\nRun `git diff`.\r\n", ["lint x", "git diff"]),
])
def test_writer_commands(text, cmds):
    assert fleet_roles.writer_commands(text) == cmds


@pytest.mark.usefixtures("no_path")
def test_warning_text():
    assert warn("It must pass `scripts/lint-notes tools/pool.md`; run `git diff` after.") == [
        HEAD + "`scripts/lint-notes tools/pool.md`, `git diff`" + TAIL_ROLES_WRITER]


@pytest.mark.usefixtures("no_path")
def test_warning_caps_at_five():
    got = warn(" ".join("Run `lint-%d x`." % i for i in range(7)))
    assert len(got) == 1 and got[0].count("`lint-") == 5 and "`lint-4 x`, and 2 more;" in got[0]


@pytest.mark.usefixtures("no_path")
def test_no_warning_without_a_command():
    assert warn("Output: /tmp/x.md\nWrite one sentence about the pool; quote `sl fleet status` in it.") == []


@pytest.mark.usefixtures("no_path")
@pytest.mark.parametrize("role", ["implementer", "research", "checker", "fixer", "package-reviewer", "final-reviewer"])
def test_other_roles_get_no_writer_warning(role):
    assert [w for w in fleet_roles.brief_warnings("Lint it with `scripts/lint-notes`.", role, True) if "(#1702)" in w] == []


@pytest.mark.usefixtures("no_path")
def test_copied_standing_note_and_worker_rules_are_skipped(tmp_path):
    from superlite.backlog import brief as bb
    sd = tmp_path / ".superlite"
    (sd / "briefs").mkdir(parents=True)
    rule = "Simulators: run `xcrun simctl erase <udid>` first; copy this sentence into every worker brief."
    (sd / "briefs" / "lead.md").write_text(
        "\n".join(["# Lead", bb.NOTE_HEAD, "    Run `python3 scripts/test_layers.py run unit` for the unit layer.", rule, ""]))
    brief = "\n".join(["Run `python3 scripts/test_layers.py run unit` for the unit layer.", rule, "It must pass `scripts/lint-notes`."])
    assert "`python3 scripts/test_layers.py run unit`" in warn(brief)[0]
    got = warn(brief, sd=sd)
    assert len(got) == 1 and "`scripts/lint-notes`" in got[0] and "python3" not in got[0] and "xcrun" not in got[0]


@pytest.mark.usefixtures("no_path")
@pytest.mark.parametrize("text,cmds", [
    ("Run scripts/lint-notes tools/pool.md.", ["scripts/lint-notes tools/pool.md"]),
    ("Then execute ./lint --strict on the note.", ["./lint --strict"]),
    ("Invoke tools/check-notes <file> after the edit.", ["tools/check-notes <file>"]),
    ("Then run tests/scripts/check.sh on the file.", ["tests/scripts/check.sh"]),
    ("Run docs/fleet.md through the review.", []),
    ("Do not run scripts/lint-notes on other files.", []),
    ("Do not lint it with `scripts/lint-notes`.", []),
    ("Never run the command `scripts/lint-notes x.md`.", []),
    ("Write this line in a fence:\n```\nRun `sl run_tests --full` before shipping.\n```", []),
])
def test_writer_commands_plan_pass(text, cmds):
    assert fleet_roles.writer_commands(text) == cmds


@pytest.mark.usefixtures("no_path")
@pytest.mark.parametrize("text,cmds", [
    ("Run scripts/lint-notes `x` docs/a.md afterwards.", ["scripts/lint-notes"]),
    ("Run scripts/lint-notes tools/pool.md.\r\nRun ./lint.\r\n", ["scripts/lint-notes tools/pool.md", "./lint"]),
])
def test_writer_path_step_next_to_span_and_crlf(text, cmds):
    assert fleet_roles.writer_commands(text) == cmds


@pytest.mark.usefixtures("no_path")
@pytest.mark.parametrize("text,cmds", [
    ("Run `markdownlint` docs/notes on the result.", ["markdownlint"]),
    ("Run `ruff check` scripts/lint-notes next.", ["ruff check"]),
])
def test_path_after_a_code_span_is_no_run_step(text, cmds):
    assert fleet_roles.writer_commands(text) == cmds


@pytest.mark.usefixtures("no_path")
@pytest.mark.parametrize("text,cmds", [
    ("Run `scripts/lint-notes` with `tools/pool.md`.", ["scripts/lint-notes"]),
    ("Run `scripts/lint-notes` with `x.json`.", ["scripts/lint-notes"]),
    ("Run `scripts/lint-notes` with `strict`.", ["scripts/lint-notes"]),
    ("Lint `docs/a.md` with `scripts/lint-notes`.", ["scripts/lint-notes"]),
    ("Run `tools/pool.md` through `scripts/lint-notes`.", ["scripts/lint-notes"]),
    ("Run `python3.11 tools/x.py` with `tools/pool.md`.", ["python3.11 tools/x.py"]),
    ("Do not run `foo` but run `bar`.", ["bar"]),
    ("Don't run `foo`, but then run `bar` and `baz`.", ["bar", "baz"]),
    ("Do not run `foo` but `bar`.", []),
    ("Run `markdownlint` scripts/lint.py.", ["markdownlint"]),
    ("Run `markdownlint` pytest.", ["markdownlint"]),
    ("Run `markdownlint` tests.", ["markdownlint"]),
    ("Run pytest/check.sh --strict.", ["pytest/check.sh --strict"]),
    ("Run pytest -q tests/a.py; run python3 scripts/x.py.", ["pytest -q tests/a.py", "python3 scripts/x.py"]),
    ("Run python3 `scripts/x.py`.", ["python3 scripts/x.py"]),
])
def test_writer_commands_review_pass(text, cmds):
    assert fleet_roles.writer_commands(text) == cmds


@pytest.mark.usefixtures("no_path")
def test_research_commands_unchanged_by_the_writer_fixes():
    assert fleet_roles.brief_commands("Run `markdownlint` scripts/lint.py.") == ["scripts/lint.py", "markdownlint"]
    assert fleet_roles.brief_commands("Run pytest/check.sh --strict.") == ["pytest"]


@pytest.mark.usefixtures("no_path")
def test_rewrapped_standing_note_path_step_is_skipped(tmp_path):
    from superlite.backlog import brief as bb
    sd = tmp_path / ".superlite"
    (sd / "briefs").mkdir(parents=True)
    (sd / "briefs" / "lead.md").write_text(
        "\n".join(["# Lead", bb.NOTE_HEAD, "    Before you finish,", "    run scripts/lint-notes on the note.", ""]))
    assert warn("Before you finish, run scripts/lint-notes on the note.", sd=sd) == []


@pytest.mark.usefixtures("no_path")
def test_research_negation_unchanged():
    assert fleet_roles.brief_commands("Never run the command `pytest -q x`.") == ["pytest -q x"]


@pytest.mark.usefixtures("no_path")
def test_writer_commands_is_linear():
    from unit.fleet_support import _assert_linear
    _assert_linear(fleet_roles.writer_commands, lambda n: "It must pass `lint x`, run scripts/lint-notes a/b and read `a.py`. " * n + "\n", 10000)
    _assert_linear(fleet_roles.writer_commands, lambda n: "`" * n + " lint " + "``" * n + "\n", 5000)
    _assert_linear(fleet_roles.writer_commands, lambda n: "`" * n + "\n" + "\n" * n, 200000)  # a long unclosed fence, many short lines


def _writer_brief(sd, out):
    (sd / "briefs").mkdir(exist_ok=True)
    b = sd / "briefs" / "W1.md"
    b.write_text(f"Output: {out}\nFix one sentence; it must pass `scripts/lint-notes x.md`.\n")
    return b


@pytest.mark.usefixtures("no_path")
def test_spawn_brief_warns_for_writer(world, capsys, monkeypatch):  # noqa: F811
    from superlite.fleet import cli as fleet
    from superlite.fleet import io as fleet_io
    fleet.main(["on"])
    capsys.readouterr()
    sent = []
    monkeypatch.setattr(fleet, "_spawn", lambda *a, **k: {"id": "W1"})
    monkeypatch.setattr(fleet.ml, "gate", lambda *a, **k: None)
    monkeypatch.setattr(fleet_io, "send_brief", lambda *a, **k: sent.append(a))
    b = _writer_brief(world.sd, world.sd / "briefs" / "W1-out.md")
    assert fleet.main(["spawn", "--brief", str(b), "--role", "writer", "--plan", str(world.sd)]) == 0
    assert HEAD + "`scripts/lint-notes x.md`" + TAIL_ROLES_WRITER in capsys.readouterr().err
    assert len(sent) == 1


@pytest.mark.usefixtures("no_path")
def test_send_brief_warns_for_writer(fleet_io_world, capsys):
    from helpers.fleet import io
    from unit.fleet_support import setw
    out = fleet_io_world.proj.resolve() / ".superlite" / "briefs" / "W1-out.md"
    setw(fleet_io_world, "W1", role="writer", argv=["claude", *fleet_roles.launch("writer", None, {}, output=str(out))["argv"]])
    b = _writer_brief(fleet_io_world.sd, out)
    assert io.main(["send", "W1", "--brief", str(b)]) == 0
    assert HEAD + "`scripts/lint-notes x.md`" + TAIL_ROLES_WRITER in capsys.readouterr().err


@pytest.mark.usefixtures("no_path")
def test_brief_check_cli_warns_for_writer(world, capsys):  # noqa: F811
    from superlite.fleet import cli as fleet
    b = world.sd / "briefs" / "W1.md"
    b.parent.mkdir(exist_ok=True)
    b.write_text(f"Output: {world.sd}/briefs/W1-out.md\nFix one sentence; it must pass `scripts/lint-notes x.md`.\n")
    assert fleet.main(["brief", "check", str(b), "--role", "writer", "--plan", str(world.sd)]) == 0
    assert HEAD + "`scripts/lint-notes x.md`" + TAIL_ROLES_WRITER in capsys.readouterr().err


@pytest.mark.usefixtures("no_path")
def test_writer_agent_reads_the_named_command():
    text = (fleet_roles.AGENTS / "writer.md").read_text(encoding="utf-8")
    assert "(#1702)" in text and "Read or Grep" in text


@pytest.mark.usefixtures("no_path")
def test_docs_fleet_names_writer_commands():
    from pathlib import Path
    doc = (Path(fleet_roles.__file__).resolve().parents[3] / "docs" / "fleet.md").read_text(encoding="utf-8")
    assert "Writer commands (#1702)" in doc and "warning: the brief asks for commands a writer cannot run" in doc


# --- fleet_roles_writer_604 -----------------------------------------------------------------------------------------
# #604: the writer fleet role may write only the one file its brief's Output: line names.

def test_writer_argv_limits_writes_to_output():
    assert fleet_roles.launch("writer", None, CFG, output="/r/docs/plans/x.md") == {
        "role": "writer", "agent": "superlite:writer", "model": "sonnet", "effort": "medium",
        "argv": ["--agent", "superlite:writer", "--model", "sonnet", "--effort", "medium", "--permission-mode", "default",
                 "--allowedTools", "Edit(//r/docs/plans/x.md)", "--disallowedTools", "AskUserQuestion", "Bash", "NotebookEdit"],
        "prime": False, "pool": False, "one_turn": True}


def test_writer_tier_pins_model():
    assert fleet_roles.launch("writer", "opus", CFG, output="/r/a.md")["argv"][:4] == ["--agent", "superlite:writer", "--model", "opus"]


def test_writer_without_output_or_bad_tier_is_value_error():
    with pytest.raises(ValueError, match=r"writer needs an output file \(the brief's Output: line\)"):
        fleet_roles.launch("writer", None, CFG)
    with pytest.raises(ValueError, match="writer tier must be sonnet, opus or haiku"):
        fleet_roles.launch("writer", "2", CFG, output="/r/a.md")


def test_other_roles_ignore_output():
    assert fleet_roles.launch("fixer", "1", CFG, output="/r/a.md") == fleet_roles.launch("fixer", "1", CFG)


def test_roles_tuple_ends_with_writer():
    assert fleet_roles.ROLES == ("implementer", "fixer", "package-reviewer", "final-reviewer", "research", "checker", "writer")


def test_writer_agent_file():
    text = (ROOT_MD_WRITER / "agents" / "writer.md").read_text(encoding="utf-8")
    head, body = text.split("---\n", 2)[1:]
    lines = head.splitlines()
    for line in ("name: writer", "model: sonnet", "effort: medium", "tools: Read, Grep, Glob, Write, Edit"):
        assert line in lines
    for s in ("Output:", "absolute `sl` path", "no shell", "every other write is refused"):
        assert s in body
    assert "$SL" not in text


def test_skills_and_agents_lists_writer():
    lines = (ROOT_MD_WRITER / "docs" / "skills-and-agents.md").read_text(encoding="utf-8").splitlines()
    assert any(x.startswith("- `writer` (sonnet, medium)") for x in lines)


# --- fleet_writer_note_604 ------------------------------------------------------------------------------------------
# fleet spawn: the writer role needs a brief with an Output: line; --note adds coordinator notes to a review brief (#604).

def test_writer_output_examples(tmp_path):
    root, sd = tmp_path / "r", tmp_path / "r" / ".superlite"
    sd.mkdir(parents=True)
    b = tmp_path / "b.md"
    b.write_text("Write the plan.\nOutput: `docs/plans/x.md`\n")
    assert fleet_cli.writer_output(str(b), root, sd) == root / "docs/plans/x.md"
    b.write_text("Write the plan.\n")
    with pytest.raises(ValueError) as e:
        fleet_cli.writer_output(str(b), root, sd)
    assert str(e.value) == f"writer brief {b.resolve()} names no Output: <file> line"
    b.write_text("Output: /etc/x\n")
    with pytest.raises(ValueError) as e:
        fleet_cli.writer_output(str(b), root, sd)
    assert str(e.value) == f"writer output /etc/x is outside {root} and {sd}"


def test_writer_output_inside_state_dir_is_allowed(tmp_path):
    root, sd = tmp_path / "r", tmp_path / "r" / ".superlite"
    sd.mkdir(parents=True)
    b = tmp_path / "b.md"
    b.write_text(f"Output: {sd}/out/a.md\n")
    assert fleet_cli.writer_output(str(b), root, sd) == sd / "out/a.md"


def test_writer_spawn_needs_brief(world, capsys):
    fleet_cli.main(["on"])
    n = len(world.fh.calls)
    assert fleet_cli.main(["spawn", "--role", "writer", "--plan", str(world.sd)]) == 2
    assert "error: --role writer needs --brief naming its Output: file" in capsys.readouterr().err
    assert len(world.fh.calls) == n


def test_writer_spawn_passes_output(world, monkeypatch):
    fleet_cli.main(["on"])
    brief = world.proj / "brief.md"
    brief.write_text("Do it.\nOutput: out.md\n")
    got = {}
    monkeypatch.setattr(fleet_cli, "spawn", lambda *a, **k: (got.update(k), {"id": "W1"})[1])
    from superlite.fleet import io as fleet_io
    monkeypatch.setattr(fleet_io, "send_brief", lambda *a, **k: None)
    assert fleet_cli.main(["spawn", "--role", "writer", "--brief", str(brief), "--plan", str(world.sd)]) == 0
    assert got["output"] == str(world.proj.resolve() / "out.md")


def test_writer_spawn_bad_output_is_exit_2(world, capsys):
    fleet_cli.main(["on"])
    brief = world.proj / "brief.md"
    brief.write_text("Output: /etc/x\n")
    n = len(world.fh.calls)
    assert fleet_cli.main(["spawn", "--role", "writer", "--brief", str(brief), "--plan", str(world.sd)]) == 2
    assert "error: writer output /etc/x is outside" in capsys.readouterr().err
    assert len(world.fh.calls) == n


def _review_stubs(world, monkeypatch):
    from superlite.fleet import io as fleet_io
    monkeypatch.setattr(fleet_io, "ledger_commits", lambda p: {"T1": "abc"})
    monkeypatch.setattr(fleet_io, "review_brief", lambda *a, **k: "BRIEF\n")
    monkeypatch.setattr(fleet_io, "send_brief", lambda *a, **k: None)
    monkeypatch.setattr(fleet_cli, "spawn", lambda *a, **k: {"id": "W1"})
    monkeypatch.setattr(fleet_io, "stop", lambda *a, **k: [])
    fleet_cli.fs.save(world.sd, {**fleet_cli.fs.load(world.sd), "workers": {"W1": {"state": "ready"}}})


def test_note_appends_coordinator_notes(world, monkeypatch):
    fleet_cli.main(["on"])
    _review_stubs(world, monkeypatch)
    assert fleet_cli.for_review(world.sd, world.plan, world.proj, ["T1"], note="check X\n") == 0
    text = (world.sd / "briefs" / "review-T1.md").read_text()
    assert text == "BRIEF\n\n## Coordinator notes\n\nThese notes add to the review above; review every task and file it lists all the same.\n\ncheck X\n"


def test_empty_note_adds_nothing(world, monkeypatch):
    fleet_cli.main(["on"])
    _review_stubs(world, monkeypatch)
    fleet_cli.for_review(world.sd, world.plan, world.proj, ["T1"], note="  \n")
    assert (world.sd / "briefs" / "review-T1.md").read_text() == "BRIEF\n"


def test_note_needs_review_form(world, capsys):
    fleet_cli.main(["on"])
    note = world.proj / "n.md"; note.write_text("x")
    n = len(world.fh.calls)
    assert fleet_cli.main(["spawn", "--note", str(note), "--plan", str(world.sd)]) == 2
    assert "error: --note is for --for-review, --package or --role final-reviewer --brief F" in capsys.readouterr().err
    assert len(world.fh.calls) == n


def test_note_missing_file_is_exit_2(world, capsys):
    fleet_cli.main(["on"])
    n = len(world.fh.calls)
    miss = world.proj / "nope.md"
    assert fleet_cli.main(["spawn", "--for-review", "T1", "--note", str(miss), "--plan", str(world.sd)]) == 2
    assert f"error: note not found: {miss.resolve()}" in capsys.readouterr().err
    assert len(world.fh.calls) == n


def test_writer_output_rejects_symlink_escape(tmp_path):
    root, sd = tmp_path / "r", tmp_path / "r" / ".superlite"
    sd.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "link").symlink_to(outside, target_is_directory=True)
    b = tmp_path / "b.md"
    b.write_text("Output: link/a.md\n")
    with pytest.raises(ValueError):
        fleet_cli.writer_output(str(b), root, sd)


# --- reviewer_brief_sl_513 ------------------------------------------------------------------------------------------

PLAN_TEXT = """# Plan
**Goal:** x.

```mermaid
%% taskgraph
flowchart LR
  T1 --> T2
```

## Package: tools

### T1 resume · Complexity 3 · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/orchestrator.py, skills/subagent-driven-development/scripts/status.py, tests/scripts/test_status.py

### T2 docs · Complexity 2 · Est. context 30k
**Owns:** docs/tools.md

### T3 probe · Complexity 2 · Est. context 30k
**Owns:** ./skills/subagent-driven-development/probes/probe_run.py
"""
SCRIPTS_REL = Path("skills/subagent-driven-development/scripts")


@pytest.fixture
def world_reviewer_brief_sl(tmp_path):
    proj = tmp_path / "wt"; sd = proj / ".superlite"; sd.mkdir(parents=True)
    (proj / ".git").write_text("gitdir: elsewhere\n")  # a linked worktree's .git file
    (proj / SCRIPTS_REL).mkdir(parents=True)
    (proj / SCRIPTS_REL / "sl").write_text("#!/usr/bin/env bash\n")
    plan = proj / "plan.md"; plan.write_text(PLAN_TEXT, encoding="utf-8")
    (sd / "progress.md").write_text("- commit T1 abc1234 a\n- commit T2 def5678 b\n- commit T3 0123abc c\n", encoding="utf-8")
    main = tmp_path / "main"; (main / SCRIPTS_REL).mkdir(parents=True)
    return type("W", (), {"proj": proj, "sd": sd, "plan": str(plan), "main": main, "main_sl": str(main / SCRIPTS_REL / "sl")})


def worktree_lines(out):
    return [ln for ln in out.splitlines() if ln.startswith("Worktree sl")]


def test_brief_names_worktree_sl_for_the_tools_the_tasks_change(world_reviewer_brief_sl):
    out = fleet_io.review_brief(world_reviewer_brief_sl.sd, world_reviewer_brief_sl.plan, ["T1"], world_reviewer_brief_sl.main_sl, str(world_reviewer_brief_sl.main))
    lines = out.splitlines()
    wt_sl = str(world_reviewer_brief_sl.proj.resolve() / SCRIPTS_REL / "sl")
    assert worktree_lines(out) == [
        f"Worktree sl (live checks of the tools these tasks add or change: orchestrator, status; type it literally): {wt_sl}",
    ]
    i = lines.index(f"sl (type it literally in every command): {world_reviewer_brief_sl.main_sl}")
    assert lines[i + 1] == worktree_lines(out)[0]
    assert lines[i + 2] == "Every other command (task, incident, run_tests, commit_task) stays on the sl above: it holds the run's state."
    # run bookkeeping stays on the main checkout's sl
    assert f"Spec slice: `{world_reviewer_brief_sl.main_sl} task T1 --plan {Path(world_reviewer_brief_sl.plan).resolve()}`" in lines


def test_probe_tools_count_and_dot_slash_owns_are_read(world_reviewer_brief_sl):
    out = fleet_io.review_brief(world_reviewer_brief_sl.sd, world_reviewer_brief_sl.plan, ["T1", "T3"], world_reviewer_brief_sl.main_sl, str(world_reviewer_brief_sl.main))
    assert worktree_lines(out)[0].startswith(
        "Worktree sl (live checks of the tools these tasks add or change: orchestrator, status, probe_run; type it literally): ")


def test_no_line_when_the_tasks_change_no_tool(world_reviewer_brief_sl):
    out = fleet_io.review_brief(world_reviewer_brief_sl.sd, world_reviewer_brief_sl.plan, ["T2"], world_reviewer_brief_sl.main_sl, str(world_reviewer_brief_sl.main))
    assert worktree_lines(out) == []
    assert "Every other command" not in out


def test_no_line_when_the_review_runs_in_the_superlite_checkout_itself(world_reviewer_brief_sl):
    sl = str(world_reviewer_brief_sl.proj / SCRIPTS_REL / "sl")
    out = fleet_io.review_brief(world_reviewer_brief_sl.sd, world_reviewer_brief_sl.plan, ["T1"], sl, str(world_reviewer_brief_sl.proj))
    assert worktree_lines(out) == []


def test_no_line_when_root_holds_no_sl_launcher(world_reviewer_brief_sl):
    (world_reviewer_brief_sl.proj / SCRIPTS_REL / "sl").unlink()
    out = fleet_io.review_brief(world_reviewer_brief_sl.sd, world_reviewer_brief_sl.plan, ["T1"], world_reviewer_brief_sl.main_sl, str(world_reviewer_brief_sl.main))
    assert worktree_lines(out) == []


def test_worktree_sl_helper_is_pure_over_root_and_files(world_reviewer_brief_sl):
    files = ["skills/subagent-driven-development/scripts/orchestrator.py", "README.md",
             "skills/subagent-driven-development/scripts/orchestrator.py"]
    assert fleet_io.worktree_sl(world_reviewer_brief_sl.proj, world_reviewer_brief_sl.main, files) == (
        str(world_reviewer_brief_sl.proj.resolve() / SCRIPTS_REL / "sl"), ["orchestrator"])
    assert fleet_io.worktree_sl(world_reviewer_brief_sl.proj, world_reviewer_brief_sl.main, ["README.md"]) is None
    assert fleet_io.worktree_sl(world_reviewer_brief_sl.proj, world_reviewer_brief_sl.proj, files) is None
