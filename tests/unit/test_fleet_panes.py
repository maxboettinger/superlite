"""Fleet panes, titles, names, status and stop."""
import hashlib
import json
import os
import pytest
import re
import shlex
import subprocess
from pathlib import Path

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from _fixtures import FIXTURES
from backlog_fixtures import batch
from helpers import SCRIPTS
from helpers.fleet import FakeHerdr, fleet, fleet_io_world, io, REAL, world

from unit.fleet_support import Pane, run_world
from unit.reporting_support import fake

from superlite.backends import herdr as herdr_client
from superlite.backlog import state as backlog_state
from superlite.core import git as core_git, state
from superlite.fleet import (
    cli as fleet_cli, io as fleet_io, layer as fleet_layer, lead as fleet_lead, lead_view as fleet_lead_view,
    panes as fleet_panes, report as fleet_report, state as fleet_state, waits as fleet_waits,
)
from superlite.reporting import status


# --- exit_agent_930 -------------------------------------------------------------------------------------------------

FAKE = FIXTURES / "fleet" / "herdr"


@pytest.fixture
def fake_exit_agent(tmp_path, monkeypatch):
    log = tmp_path / "herdr.log"
    monkeypatch.setenv("SUPERLITE_HERDR_BIN", str(FAKE)); monkeypatch.setenv("FAKE_HERDR_LOG", str(log))
    monkeypatch.delenv("FAKE_HERDR_REPLY", raising=False)
    return lambda: [json.loads(l) for l in log.read_text().splitlines()] if log.exists() else []


def test_exit_lean_sends_nothing(fake_exit_agent):
    assert herdr_client.exit_agent("sl-x-w1") is None
    assert fake_exit_agent() == []


def test_exit_lean_explicit_sends_nothing(fake_exit_agent):
    herdr_client.exit_agent("sl-x-w1", slash=False)
    assert fake_exit_agent() == []


def test_exit_lean_ignores_a_failing_herdr(fake_exit_agent, monkeypatch):
    monkeypatch.setenv("FAKE_HERDR_FAIL", "agent prompt")
    herdr_client.exit_agent("sl-x-w1")
    assert fake_exit_agent() == []


def test_exit_slash_keeps_exit_and_wait(fake_exit_agent):
    herdr_client.exit_agent("sl-x-w1", slash=True)
    assert [c[:4] for c in fake_exit_agent()] == [["agent", "prompt", "sl-x-w1", "/exit"], ["agent", "wait", "sl-x-w1", "--until"]]


# --- fleet_layer ----------------------------------------------------------------------------------------------------

def test_run_opens_a_shell_pane_with_the_account_and_no_superlite_env(run_world):
    base = {"HOME": "/u", "SUPERLITE_STATE_DIR": "/x", "SUPERLITE_FLEET_WORKER": "W9", "CLAUDE_CODE_PLUGIN_CACHE_DIR": "/u/.claude/plugins"}
    r = fleet_layer.run(run_world.sd, "headless", run_world.root, env=base)
    wid, cwd, env, record = run_world.seen["open"]
    assert wid == "W5" and cwd == str(run_world.root) and run_world.seen["choose"] == (run_world.sd, None)
    assert env == {"CLAUDE_CONFIG_DIR": "/u/.claude-account3", "CLAUDE_CODE_PLUGIN_CACHE_DIR": "/u/.claude/plugins"}
    assert {k: record[k] for k in ("role", "layer", "account", "state", "task", "one_turn")} == {
        "role": "layer", "layer": "headless", "account": "claude3", "state": "busy", "task": "layer-headless", "one_turn": True}
    assert isinstance(record["sent"], int) and record["sent"] > 10 ** 12
    (pane, command), = run_world.pane.calls
    log = run_world.sd / "fleet" / "layers" / "W5-headless.log"; ex = run_world.sd / "fleet" / "layers" / "W5-headless.exit"
    assert pane == "w6:p2" and "-u scripts/test_layers.py run headless" in command and "echo $?" in command
    assert str(log) in command and str(ex) in command and command.startswith("echo $$ > %s; cd " % shlex.quote(str(log.with_suffix(".pid"))))
    assert r == {"id": "W5", "account": "claude3", "pane_id": "w6:p2", "layer": "headless", "log": str(log), "exit": str(ex)}


def test_main_lines_and_refusals(run_world, monkeypatch, capsys):
    monkeypatch.setattr(fleet_layer.state, "resolve", lambda plan=None: str(run_world.sd))
    monkeypatch.setattr(fleet_layer.state, "git_root", lambda p: str(run_world.root))
    assert fleet_layer.main(["--layer", "tui"]) == 0
    assert capsys.readouterr().out.strip() == "W5 layer-tui started account=claude3 pane=w6:p2"
    assert fleet_layer.main(["--layer", "unit"]) == 2 and "unknown layer unit (headless, tui, evals, bench)" in capsys.readouterr().err
    (run_world.root / "scripts" / "test_layers.py").unlink()
    assert fleet_layer.main(["--layer", "headless"]) == 2 and "no scripts/test_layers.py" in capsys.readouterr().err


def test_blocked_account_choice_opens_nothing(run_world, monkeypatch):
    def blocked(sd_, model, env):
        print("BLOCKED: no account with headroom"); raise SystemExit(3)
    monkeypatch.setattr(fleet_layer.panes, "choose_account", blocked, raising=False)
    with pytest.raises(SystemExit) as e:
        fleet_layer.run(run_world.sd, "headless", run_world.root, env={"HOME": "/u"})
    assert e.value.code == 3 and not run_world.pane.calls and "open" not in run_world.seen


def test_result_reads_exit_file_and_last_line(tmp_path):
    sd = tmp_path / ".superlite"; d = sd / "fleet" / "layers"; d.mkdir(parents=True)
    w = {"role": "layer", "layer": "headless"}
    assert fleet_layer.result(sd, "W5", w) is None
    (d / "W5-headless.log").write_text("headless: green\n\n"); (d / "W5-headless.exit").write_text("")
    assert fleet_layer.result(sd, "W5", w) is None
    (d / "W5-headless.exit").write_text("0\n")
    assert fleet_layer.result(sd, "W5", w) == {"status": "GREEN", "exit": 0, "last": "headless: green", "log": str(d / "W5-headless.log")}
    (d / "W5-headless.log").write_text("headless: red\n" + "x\n" * 30 + "FAILED tests/e2e/test_headless.py::test_x - assert 1 == 2\n")
    (d / "W5-headless.exit").write_text("1\n")
    assert fleet_layer.result(sd, "W5", w) == {"status": "RED", "exit": 1, "last": "FAILED tests/e2e/test_headless.py::test_x - assert 1 == 2",
                                      "log": str(d / "W5-headless.log")}
    (d / "W5-headless.log").unlink()
    assert fleet_layer.result(sd, "W5", w)["last"] == "(no log)"


def test_run_in_pane_argv(fake):
    assert herdr_client.run_in_pane("w6:p2", "cd /r && echo hi") == '{"result": {"type": "ok"}}\n'
    assert fake()[0] == ["pane", "run", "w6:p2", "cd /r && echo hi"]


def test_herdr_failure_prints_blocked_and_frees_the_worker(run_world, monkeypatch, capsys):
    def boom(pane_id, command): raise herdr_client.HerdrError("not_found", "pane gone")
    monkeypatch.setattr(run_world.pane, "run_in_pane", boom)
    with pytest.raises(SystemExit) as e:
        fleet_layer.run(run_world.sd, "evals", run_world.root, env={"HOME": "/u"})
    assert e.value.code == 3 and capsys.readouterr().out.strip() == "BLOCKED: W5 layer evals not_found: pane gone"
    assert json.loads((run_world.sd / "fleet.json").read_text())["workers"]["W5"]["state"] == "blocked"


def test_fleet_layer_accepts_bench():
    assert "bench" in fleet_layer.LAYERS


def test_fleet_md_lists_bench():
    text = (Path(__file__).resolve().parents[2] / "docs" / "fleet.md").read_text()
    assert text.count("headless|tui|evals|bench") == 2


def test_skill_fleet_md_lists_bench():
    text = (Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "fleet.md").read_text()
    assert "--layer headless|tui|evals|bench" in text


# --- fleet_layer_pid_577 --------------------------------------------------------------------------------------------
# #577: the layer shell records its pid so a restore can tell a dead layer run.

def test_command_records_shell_pid(run_world):
    pid = run_world.sd / "fleet" / "layers" / "W5-headless.pid"
    pid.parent.mkdir(parents=True, exist_ok=True)
    pid.write_text("1")
    fleet_layer.run(run_world.sd, "headless", run_world.root, env={"HOME": "/u"})
    (_, command), = run_world.pane.calls
    assert command.startswith("echo $$ > %s; " % shlex.quote(str(pid)))
    assert not pid.exists()


def test_alive_examples(tmp_path):
    d = tmp_path / "fleet" / "layers"
    d.mkdir(parents=True)
    w = {"layer": "headless"}
    assert fleet_layer.alive(tmp_path, "W3", w) is None
    f = d / "W3-headless.pid"
    f.write_text(str(os.getpid()))
    assert fleet_layer.alive(tmp_path, "W3", w) is True
    f.write_text("999999")
    assert fleet_layer.alive(tmp_path, "W3", w) is False
    f.write_text("garbage")
    assert fleet_layer.alive(tmp_path, "W3", w) is None


# --- fleet_names_467 ------------------------------------------------------------------------------------------------

PAT = r"[a-z][a-z0-9_-]{0,31}"


def _repo(tmp_path, name="superlite"):
    r = tmp_path / name; (r / ".git").mkdir(parents=True); (r / ".superlite").mkdir()
    return r


def _worktree(repo, folder, admin=None):
    wt = repo / ".claude" / "worktrees" / folder; (wt / ".superlite").mkdir(parents=True)
    gd = repo / ".git" / "worktrees" / (admin or folder); gd.mkdir(parents=True)
    (wt / ".git").write_text(f"gitdir: {gd}\n", encoding="utf-8")
    return wt


def _h(p):
    return hashlib.sha1(str(Path(p).resolve()).encode()).hexdigest()[:4]


def test_main_checkout_is_repo_and_main(tmp_path):
    r = _repo(tmp_path)
    assert fleet_state.run_names(r) == ("superlite", "main")
    assert fleet_state.full_name(r / ".superlite", "final-reviewer") == "sl:superlite-main-final-reviewer"
    assert fleet_state.full_name(r / ".superlite") == "sl:superlite-main"


def test_worktree_drops_the_repo_prefix(tmp_path):
    wt = _worktree(_repo(tmp_path), "superlite-b81-fleet-wait")
    assert fleet_state.run_names(wt) == ("superlite", "b81-fleet-wait")
    assert fleet_state.full_name(wt / ".superlite", "T3") == "sl:superlite-b81-fleet-wait-T3"


def test_worktree_without_the_prefix_keeps_its_folder_name(tmp_path):
    assert fleet_state.run_names(_worktree(_repo(tmp_path), "hotfix", admin="hotfix1")) == ("superlite", "hotfix")


def test_relative_gitdir_and_a_subfolder_root(tmp_path):
    r = _repo(tmp_path); (r / ".git" / "worktrees" / "wt-x").mkdir(parents=True)
    wt = tmp_path / "wt-x"; (wt / "pkg").mkdir(parents=True)
    (wt / ".git").write_text("gitdir: ../superlite/.git/worktrees/wt-x\n", encoding="utf-8")
    assert fleet_state.run_names(wt / "pkg") == ("superlite", "wt-x")


def test_bare_repo_worktree(tmp_path):
    bare = tmp_path / "tool.git"; gd = bare / "worktrees" / "tool-feat"; gd.mkdir(parents=True)
    wt = tmp_path / "tool-feat"; wt.mkdir(); (wt / ".git").write_text(f"gitdir: {gd}\n", encoding="utf-8")
    assert fleet_state.run_names(wt) == ("tool", "feat")


def test_no_git_falls_back_to_the_folder_and_main(tmp_path):
    p = tmp_path / "proj"; p.mkdir()
    assert fleet_state.run_names(p) == ("proj", "main")


def test_unreadable_git_file_falls_back(tmp_path):
    p = tmp_path / "proj"; p.mkdir(); (p / ".git").write_text("garbage\n", encoding="utf-8")
    assert fleet_state.run_names(p) == ("proj", "main")


def test_submodule_counts_as_its_own_main_checkout(tmp_path):
    sup = _repo(tmp_path, "super"); m = sup / ".git" / "modules" / "lib"; m.mkdir(parents=True)
    sub = sup / "lib"; sub.mkdir(); (sub / ".git").write_text(f"gitdir: {m}\n", encoding="utf-8")
    assert fleet_state.run_names(sub) == ("lib", "main")


def test_slug_lowercases_and_turns_odd_characters_into_one_dash():
    assert fleet_state.slug("sl:Super Lite-main-W1", "W1") == "sl-super-lite-main-w1"
    assert fleet_state.slug("sl:a..b--c-W2", "W2") == "sl-a-b-c-w2"
    assert fleet_state.slug("sl:superlite-main-W1", "W1") == "sl-superlite-main-w1"


def test_slug_never_starts_with_a_non_letter():
    assert fleet_state.slug("9lives") == "sl-9lives"
    assert fleet_state.slug("") == "sl"
    assert re.fullmatch(PAT, fleet_state.slug(":::-_x"))


def test_slug_cut_keeps_the_identifier_whole():
    assert fleet_state.slug("sl:superlite-b102-agent-naming-W3", "W3") == "sl-superlite-b102-agent-namin-w3"
    assert fleet_state.slug("sl:superlite-b102-agent-naming-lead", "lead") == "sl-superlite-b102-agent-nam-lead"
    assert fleet_state.slug("sl:abcdefghijklmnopqrstuvwxy-z-W1", "W1") == "sl-abcdefghijklmnopqrstuvwxy-w1"


def test_slug_cuts_an_overlong_identifier_and_a_missing_one():
    n = fleet_state.slug("sl:repo-main-" + "x" * 40, "x" * 40)
    assert len(n) <= 32 and re.fullmatch(PAT, n) and n.startswith("sl-") and n.endswith("x" * 28)
    assert fleet_state.slug("sl:" + "a" * 40, "zz") == ("sl-" + "a" * 40)[:32]


def test_agent_name_is_the_slug_of_the_full_name(tmp_path):
    r = _repo(tmp_path)
    assert fleet_state.agent_name(r / ".superlite", "W1") == "sl-superlite-main-w1"
    wt = _worktree(r, "superlite-b102-agent-naming")
    assert fleet_state.agent_name(wt / ".superlite", "W3") == "sl-superlite-b102-agent-namin-w3"


def test_lead_is_named_by_its_worktree(tmp_path):
    r = _repo(tmp_path); wt = _worktree(r, "superlite-b102-agent-naming")
    assert fleet_state.agent_name(r / ".superlite", "W5", root=wt, ident="lead") == "sl-superlite-b102-agent-nam-lead"
    taken = {"sl-superlite-b102-agent-nam-lead"}
    assert fleet_state.agent_name(r / ".superlite", "W5", root=wt, ident="lead", taken=taken) == f"sl-superlite-b102-agen-{_h(wt)}-lead"


def test_a_taken_name_gets_the_run_hash(tmp_path):
    r = _repo(tmp_path); sd = r / ".superlite"
    plain = fleet_state.agent_name(sd, "W1")
    assert fleet_state.agent_name(sd, "W1", taken={plain}) == f"sl-superlite-main-{_h(r)}-w1"
    assert fleet_state.agent_name(sd, "W1", taken={"sl-other-main-w1"}) == plain


def test_worktrees_with_a_long_shared_prefix_stay_apart_when_taken(tmp_path):
    """Spike S1: worktrees ...-phase-2 and -phase-3 cut to one readable name; the second start sees it taken."""
    r = _repo(tmp_path)
    a, b = _worktree(r, "superlite-fleet-leads-phase-2"), _worktree(r, "superlite-fleet-leads-phase-3")
    na = fleet_state.agent_name(a / ".superlite", "W1")
    assert na == fleet_state.agent_name(b / ".superlite", "W1") == "sl-superlite-fleet-leads-phas-w1"
    nb = fleet_state.agent_name(b / ".superlite", "W1", taken={na})
    assert nb != na and re.fullmatch(PAT, nb) and nb.endswith("-w1")
    assert fleet_state.agent_name(Path("/u/a/superlite/.superlite"), "W1", taken={"sl-superlite-main-w1"}) != \
        fleet_state.agent_name(Path("/u/b/superlite/.superlite"), "W1", taken={"sl-superlite-main-w1"})


# --- fleet_names_wiring_467 -----------------------------------------------------------------------------------------

def _starts(world):
    return [c[1] for c in world.fh.calls if c[0] == "start_agent"]


@pytest.fixture
def reg(tmp_path, monkeypatch):
    monkeypatch.setattr(fleet.fs, "_registry", lambda: tmp_path / "reg")


@pytest.mark.skipif(REAL, reason="names are read from the in-process fake")
def test_fleet_on_labels_the_workspace_with_the_run_name(world, reg):
    fleet.main(["on", "--accounts", "claude1,claude3"])
    assert json.loads((world.sd / "fleet.json").read_text())["label"] == "sl:proj-main"
    fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert next(c for c in world.fh.calls if c[0] == "create_workspace")[1] == "sl:proj-main"


@pytest.mark.skipif(REAL, reason="names are read from the in-process fake")
def test_spawn_names_the_worker_by_repo_worktree_and_id(world, reg):
    fleet.main(["on", "--accounts", "claude1,claude3"])
    fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert _starts(world) == ["sl-proj-main-w1"]
    assert json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]["name"] == "sl-proj-main-w1"


@pytest.mark.skipif(REAL, reason="names are read from the in-process fake")
def test_spawn_adds_the_run_hash_when_the_name_is_taken(world, reg):
    fleet.main(["on", "--accounts", "claude1,claude3"])
    world.fh.agent_rows = [{"name": "sl-proj-main-w1", "agent_status": "idle", "pane_id": "w1:p1"}]
    fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    h = hashlib.sha1(str(world.proj.resolve()).encode()).hexdigest()[:4]
    assert _starts(world) == [f"sl-proj-main-{h}-w1"]


@pytest.mark.skipif(REAL, reason="names are read from the in-process fake")
def test_no_agent_list_keeps_the_readable_name(world, reg, monkeypatch):
    fleet.main(["on", "--accounts", "claude1,claude3"])
    def boom():
        raise world.fh.HerdrError("server_unavailable", "no server")
    monkeypatch.setattr(world.fh, "agents", boom)
    fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    assert _starts(world) == ["sl-proj-main-w1"]


@pytest.mark.skipif(REAL, reason="names are read from the in-process fake")
def test_lead_is_named_by_its_worktree_names_wiring(world, tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    repo = tmp_path / "superlite"; gd = repo / ".git" / "worktrees" / "superlite-b81-fleet-wait"; gd.mkdir(parents=True)
    wt = repo / ".claude" / "worktrees" / "superlite-b81-fleet-wait"; wt.mkdir(parents=True)
    (wt / ".git").write_text(f"gitdir: {gd}\n", encoding="utf-8")
    fleet.main(["on", "--accounts", "claude1,claude3"])
    r = fleet_lead.spawn_lead(world.sd, wt, "opus", env={"HOME": "/u"})
    assert r["name"] == "sl-superlite-b81-fleet-wait-lead" == _starts(world)[0]


@pytest.mark.skipif(REAL, reason="names are read from the in-process fake")
def test_fleet_name_prints_the_full_name(world, capsys):
    fleet.main(["name", "T3"])
    assert capsys.readouterr().out == "sl:proj-main-T3\n"
    fleet.main(["name", "final-reviewer", "--plan", str(world.sd)])
    assert capsys.readouterr().out == "sl:proj-main-final-reviewer\n"
    fleet.main(["name"])
    assert capsys.readouterr().out == "sl:proj-main\n"


# --- fleet_not_run_807 ----------------------------------------------------------------------------------------------

def recs(world):
    return json.loads((world.sd / "fleet.json").read_text())["workers"]


def set_role(world, wid, role):
    p = world.sd / "fleet.json"
    d = json.loads(p.read_text())
    d["workers"][wid]["role"] = role
    p.write_text(json.dumps(d))


def finish(world, wid, label, text):
    w = recs(world)[wid]
    w["task"] = label
    return io._finish(world.sd, wid, w, text, "transcript")


@pytest.mark.parametrize("text,want", [
    ("Not run: iOS simulator check - no simulator\nStatus: DONE", ["iOS simulator check - no simulator"]),
    ("- **Not run:** Mac launch - app did not build\nStatus: DONE", ["Mac launch - app did not build"]),
    ("Not run:\n- simulator check\n- Mac launch\nStatus: DONE", ["simulator check", "Mac launch"]),
    ("not run: `sl run_tests --full` - out of scope\r\nStatus: DONE", ["sl run_tests --full - out of scope"]),
    ("Not run: none.\nStatus: DONE", []),
    ("```\nNot run: inside a fence\n```\nStatus: DONE", []),
    ("The test did not run before the fix.\nStatus: DONE", []),
    (None, []),
])
def test_not_run_lines(text, want):
    assert fleet_report.not_run(text) == want


def test_done_with_unrun_check_becomes_done_with_concerns(fleet_io_world, capsys):
    set_role(fleet_io_world, "W1", "package-reviewer")
    r = finish(fleet_io_world, "W1", "rev-T3", "Reviewed T3.\nNot run: iOS simulator check - no simulator booted\nStatus: DONE")
    out = capsys.readouterr().out
    assert r["status"] == "DONE_WITH_CONCERNS" and "W1 rev-T3 DONE_WITH_CONCERNS findings=0 not_run=1 " in out
    rep = json.loads((fleet_io_world.sd / "fleet" / "reports" / "rev-T3.json").read_text())
    assert rep["status"] == "DONE_WITH_CONCERNS" and rep["status_reported"] == "DONE"
    assert rep["not_run"] == ["iOS simulator check - no simulator booted"]
    assert not io.wave_failure(r)


def test_approved_with_unrun_check_is_partial(fleet_io_world, capsys):
    set_role(fleet_io_world, "W1", "final-reviewer")
    r = finish(fleet_io_world, "W1", "FR1", "Not run: packet section 4 - file missing\nVerdict: APPROVED")
    assert r["status"] == "APPROVED" and r.get("partial") is True
    assert " findings=0 not_run=1 partial " in capsys.readouterr().out
    assert io.wave_failure(r)


def test_other_statuses_keep_their_word(fleet_io_world, capsys):
    set_role(fleet_io_world, "W1", "package-reviewer")
    r = finish(fleet_io_world, "W1", "rev-T4", "Not run: Mac launch - no GUI session\nStatus: BLOCKED")
    assert r["status"] == "BLOCKED" and "W1 rev-T4 BLOCKED findings=0 not_run=1 " in capsys.readouterr().out
    assert "status_reported" not in json.loads((fleet_io_world.sd / "fleet" / "reports" / "rev-T4.json").read_text())


@pytest.mark.parametrize("role", ["research", "writer"])
def test_research_and_writer_ignore_not_run_lines(fleet_io_world, capsys, role):
    set_role(fleet_io_world, "W1", role)
    r = finish(fleet_io_world, "W1", "R1", "Not run: nothing I could run here - read only\nStatus: DONE")
    assert r["status"] == "DONE" and "not_run" not in capsys.readouterr().out


def test_report_without_not_run_lines_is_unchanged(fleet_io_world, capsys):
    r = finish(fleet_io_world, "W1", "T3", "Status: DONE")
    out = capsys.readouterr().out
    assert r["status"] == "DONE" and " not_run=" not in out and "W1 T3 DONE findings=0 " in out
    rep = json.loads((fleet_io_world.sd / "fleet" / "reports" / "T3.json").read_text())
    assert "not_run" not in rep and "status_reported" not in rep


def test_package_reviewer_texts_carry_the_rule(fleet_io_world):
    set_role(fleet_io_world, "W1", "package-reviewer")
    assert io.report_contract(recs(fleet_io_world)["W1"]) == fleet_report.WORK + " " + fleet_report.NOT_RUN
    assert io.report_contract(recs(fleet_io_world)["W2"]) == fleet_report.WORK
    assert fleet_report.brief_message("package-reviewer", "/r/b.md") == f"Read /r/b.md and do what it says. {fleet_report.WORK} {fleet_report.NOT_RUN}"
    assert fleet_report.brief_message("fixer", "/r/b.md") == f"Read /r/b.md and do what it says. {fleet_report.WORK}"
    assert "`Not run: <check> - <why>`" in fleet_report.NOT_RUN and fleet_report.NOT_RUN.endswith("never DONE.")


# --- fleet_owner_495 ------------------------------------------------------------------------------------------------

SL = str(SCRIPTS / "sl")


@pytest.fixture
def d(tmp_path, monkeypatch):
    for k in list(os.environ):
        if k.startswith("SUPERLITE_FLEET_"):
            monkeypatch.delenv(k)
    for k in ("SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PID"):
        monkeypatch.delenv(k, raising=False)
    p = tmp_path / "proj" / ".superlite"
    p.mkdir(parents=True)
    return p


def test_owner_reads_session_and_pid(d, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "s1")
    monkeypatch.setenv("CLAUDE_PID", "42")
    assert fleet_state.owner() == {"owner_session": "s1", "owner_pid": 42}


def test_owner_empty_without_env(d):
    assert fleet_state.owner() == {}


def test_owner_skips_non_digit_pid(d, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "abc")
    monkeypatch.setenv("CLAUDE_PID", "12a")
    assert fleet_state.owner() == {"owner_session": "abc"}


def test_set_on_records_owner(d, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "s1")
    monkeypatch.setenv("CLAUDE_PID", "42")
    fleet_state.set_on(d, "sl:x", [])
    data = fleet_state.load(d)
    assert data["on"] is True and data["owner_session"] == "s1" and data["owner_pid"] == 42


def test_set_on_again_takes_over(d, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "s1")
    monkeypatch.setenv("CLAUDE_PID", "42")
    fleet_state.set_on(d, "sl:x", [])
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "s2")
    monkeypatch.delenv("CLAUDE_PID")
    fleet_state.set_on(d, "sl:y", [])
    data = fleet_state.load(d)
    assert data["owner_session"] == "s2" and "owner_pid" not in data and data["label"] == "sl:y"


def test_set_on_without_session_drops_owner(d, monkeypatch):
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "s1")
    monkeypatch.setenv("CLAUDE_PID", "42")
    fleet_state.set_on(d, "sl:x", [])
    monkeypatch.delenv("SUPERLITE_SESSION_ID")
    monkeypatch.delenv("CLAUDE_PID")
    fleet_state.set_on(d, "sl:x", [])
    data = fleet_state.load(d)
    assert "owner_session" not in data and "owner_pid" not in data


def test_sl_fleet_on_records_owner(d):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    env.update(SUPERLITE_SESSION_ID="s9", CLAUDE_PID="7")
    r = subprocess.run([SL, "fleet", "on", "--plan", str(d)], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    data = json.loads((d / "fleet.json").read_text())
    assert data["owner_session"] == "s9" and data["owner_pid"] == 7


# --- fleet_status_579 -----------------------------------------------------------------------------------------------

def put(sd, workers, pool_ids=()):
    (sd / "fleet.json").write_text(json.dumps({"on": True, "accounts": [], "workers": workers}))
    (sd / "pool.json").write_text(json.dumps({"agents": [{"id": i, "tier": "sonnet", "state": "busy"} for i in pool_ids]}))


def wk(name, **kw):
    return {"name": name, "pane_id": "w6:p1", "account": "claude3", "agent": "superlite:implementer", "tier": "sonnet", "state": "ready", "task": None, **kw}


def stop_line(sd, t, wid="W1", **kw):
    with (sd / "metrics.jsonl").open("a") as f:
        f.write(json.dumps({"ev": "stop", "t": t, "agent_id": wid, **kw}) + "\n")


def fj(sd):
    return json.loads((sd / "fleet.json").read_text())["workers"]


@pytest.mark.skipif(REAL, reason="scripted agent state needs the in-process fake")
def test_agent_gone_true_on_agent_not_found(world):
    world.fh.gone = {"sl-a"}
    assert fleet.agent_gone("sl-a") is True
    assert fleet.agent_gone("sl-b") is False
    world.fh.state_error = "timeout"
    assert fleet.agent_gone("sl-b") is False
    other = type(world.fh)(); other.gone = {"sl-z"}
    assert fleet.agent_gone("sl-z", other) is True and fleet.agent_gone("sl-a", other) is False


def test_mark_dead_stops_and_drops_from_pool(world):
    put(world.sd, {"W1": wk("sl-a", state="busy", task="T3")}, ["W1"])
    fleet.mark_dead(world.sd, "W1")
    w = fj(world.sd)["W1"]
    assert (w["state"], w["dead"], w["task"], w["last_task"]) == ("stopped", True, None, "T3")
    assert not [a for a in json.loads((world.sd / "pool.json").read_text())["agents"] if a["id"] == "W1"]
    assert not [c for c in world.fh.calls if c[0] == "close_pane"]


def test_respawn_hint_shapes(world):
    sd = Path("/r/.superlite")
    ws = {"W5": {"role": "fixer", "tier": "2", "brief": "/r/.superlite/briefs/fix-1.md"}, "W1": {"role": "implementer", "tier": "sonnet"},
          "W7": {"role": "final-reviewer", "tier": "opus", "brief": "/r/.superlite/review-packet.md"}}
    (world.sd / "fleet.json").write_text(json.dumps({"on": True, "workers": ws}))
    sd = world.sd
    assert fleet.respawn_hint(sd, "W5") == f"sl fleet spawn --role fixer --tier 2 --brief /r/.superlite/briefs/fix-1.md --plan {sd}"
    assert fleet.respawn_hint(sd, "W1") == f"sl fleet spawn --tier sonnet --plan {sd}"
    assert fleet.respawn_hint(sd, "W7", ".superlite") == "sl fleet spawn --role final-reviewer --brief /r/.superlite/review-packet.md --plan .superlite"
    with pytest.raises(KeyError):
        fleet.respawn_hint(sd, "W9")


@pytest.mark.skipif(REAL, reason="scripted agent state needs the in-process fake")
def test_status_shows_dead_and_persists(world, capsys):
    put(world.sd, {"W1": wk("sl-a")}, ["W1"]); world.fh.gone = {"sl-a"}
    assert fleet.main(["status"]) == 0
    out = capsys.readouterr().out
    assert any(l.startswith("W1 dead account=") for l in out.splitlines())
    assert f"dead: W1 (its agent is gone); start a fresh one: sl fleet spawn --tier sonnet --plan {world.sd}" in out.splitlines()
    w = fj(world.sd)["W1"]
    assert w["state"] == "stopped" and w["dead"] is True
    fleet.main(["status"])
    assert "W1" not in capsys.readouterr().out
    fleet.main(["status", "--all"])
    assert "W1 dead" in capsys.readouterr().out


def test_status_shows_reported_for_ended_turn(world, capsys):
    put(world.sd, {"W1": wk("sl-a", state="busy", task="T3", sent=5000)}); stop_line(world.sd, 5010, last="Status: DONE")
    fleet.main(["status"])
    out = capsys.readouterr().out
    assert any(l.startswith("W1 reported account=") for l in out.splitlines())
    assert f"reported: W1; collect: sl fleet wait W1 --plan {world.sd}" in out.splitlines()
    assert fj(world.sd)["W1"]["state"] == "busy"


def test_status_busy_without_stop_stays_busy(world, capsys):
    put(world.sd, {"W1": wk("sl-a", state="busy", task="T3", sent=5000)})
    fleet.main(["status"])
    out = capsys.readouterr().out
    assert "W1 busy account=" in out and "reported:" not in out


def test_status_herdr_error_keeps_stored_state(world, capsys):
    put(world.sd, {"W1": wk("sl-a")}); world.fh.state_error = "timeout"
    before = (world.sd / "fleet.json").read_text()
    fleet.main(["status"])
    assert "W1 ready account=" in capsys.readouterr().out
    assert (world.sd / "fleet.json").read_text() == before


def test_status_does_not_probe_layer_or_starting(world, capsys):
    put(world.sd, {"W2": wk("sl-b", role="layer", state="busy"), "W3": wk("sl-c", state="starting")}); world.fh.gone = {"sl-b", "sl-c"}
    fleet.main(["status"])
    ws = fj(world.sd)
    assert ws["W2"]["state"] == "busy" and ws["W3"]["state"] == "starting" and not ws["W2"].get("dead") and not ws["W3"].get("dead")


def test_report_reads_an_uncollected_turn(world, capsys):
    tr = world.sd / "t.jsonl"
    tr.write_text(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "Status: DONE\nFiles: a.py"}]}}) + "\n")
    put(world.sd, {"W1": wk("sl-a", state="busy", task="T3", sent=5000)}); stop_line(world.sd, 5010, transcript=str(tr))
    assert fleet.main(["report", "W1"]) == 0
    c = capsys.readouterr()
    assert c.out == "Status: DONE\nFiles: a.py\n"
    assert "W1 T3: turn ended, not collected yet" in c.err
    assert not list((world.sd / "fleet" / "reports").glob("*")) if (world.sd / "fleet" / "reports").exists() else True
    assert fj(world.sd)["W1"]["state"] == "busy"


def test_report_busy_still_working_refuses(world, capsys):
    put(world.sd, {"W1": wk("sl-a", state="busy", task="T3", sent=5000)})
    assert fleet.main(["report", "W1"]) == 1
    assert "is busy on T3" in capsys.readouterr().err


def test_report_dead_worker_prints_last_report(world, capsys):
    put(world.sd, {"W1": wk("sl-a", state="busy", task="T3")}, ["W1"])
    fleet.mark_dead(world.sd, "W1")
    (world.sd / "fleet" / "reports").mkdir(parents=True); (world.sd / "fleet" / "reports" / "T3.md").write_text("Status: DONE\n")
    assert fleet.main(["report", "W1"]) == 0
    assert capsys.readouterr().out == "Status: DONE\n"


def test_respawn_hint_keeps_research_tier(world):
    (world.sd / "fleet.json").write_text(json.dumps({"on": True, "workers": {"W3": {"role": "research", "tier": "opus"}}}))
    assert fleet.respawn_hint(world.sd, "W3") == f"sl fleet spawn --role research --tier opus --plan {world.sd}"


# --- fleet_status_backlog_487 ---------------------------------------------------------------------------------------

@pytest.fixture
def mroot(tmp_path, monkeypatch):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)
    root = tmp_path / "m"; (root / ".superlite").mkdir(parents=True)
    monkeypatch.setattr(backlog_state, "main_root", lambda cwd: root)
    monkeypatch.setattr(core_git, "main_root", lambda cwd: root)
    return root


def put_fleet_status_backlog(root, *bs_):
    backlog_state.update(backlog_state.path(root), lambda d: d.update({"batches": list(bs_)}))


def test_backlog_hint_examples(mroot, tmp_path, monkeypatch):
    sd = tmp_path / "run"
    assert fleet_lead.backlog_hint(sd, mroot) is None
    put_fleet_status_backlog(mroot, batch("B7", ["a"], "running", lead="W3"), batch("B8", ["b"], "shipped", lead="W2"), batch("B9", ["c"], "needs_decision", lead="W4"))
    assert fleet_lead.backlog_hint(sd, mroot) == f"backlog: 2 leads run in {mroot}/.superlite (B7 W3, B9 W4); sl backlog status lists them, sl backlog tell B --text T messages one"
    assert fleet_lead.backlog_hint(mroot / ".superlite", mroot) is None
    put_fleet_status_backlog(mroot, batch("B7", ["a"], "running", lead="W3"))
    assert fleet_lead.backlog_hint(sd, mroot) == f"backlog: 1 lead runs in {mroot}/.superlite (B7 W3); sl backlog status lists it, sl backlog tell B --text T messages it"
    put_fleet_status_backlog(mroot, batch("B8", ["b"], "shipped", lead="W2"), batch("B9", ["c"], "running"))
    assert fleet_lead.backlog_hint(sd, mroot) is None
    put_fleet_status_backlog(mroot, batch("B7", ["a"], "running", lead="W3"))
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W1")
    assert fleet_lead.backlog_hint(sd, mroot) is None
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER")
    def boom(cwd): raise RuntimeError("no")
    monkeypatch.setattr(backlog_state, "main_root", boom)
    monkeypatch.setattr(core_git, "main_root", boom)
    assert fleet_lead.backlog_hint(sd, mroot) is None


def test_no_backlog_json(mroot, tmp_path):
    assert fleet_lead.backlog_hint(tmp_path / "run", mroot) is None


@pytest.mark.parametrize("hint,out", [("backlog: x", "fleet: off\nbacklog: x\n"), (None, "fleet: off\n")])
def test_status_prints_the_hint(tmp_path, monkeypatch, capsys, hint, out):
    monkeypatch.setattr(fleet_cli, "_sd", lambda a: tmp_path)
    monkeypatch.setattr(fleet_cli.fs, "is_on", lambda sd: False)
    monkeypatch.setattr(fleet_lead, "backlog_hint", lambda sd, cwd: hint)
    assert fleet_cli.main(["status"]) == 0
    assert capsys.readouterr().out == out


def test_status_with_plan_prints_no_hint(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(fleet_cli, "_sd", lambda a: tmp_path)
    monkeypatch.setattr(fleet_cli.fs, "is_on", lambda sd: False)
    monkeypatch.setattr(fleet_lead, "backlog_hint", lambda sd, cwd: "backlog: x")
    (tmp_path / "docs" / ".superlite").mkdir(parents=True)  # --plan needs its state folder (#707)
    assert fleet_cli.main(["status", "--plan", str(tmp_path / "docs" / "new-plan.md")]) == 0
    assert capsys.readouterr().out == "fleet: off\n"


# --- fleet_status_drift_b508 ----------------------------------------------------------------------------------------

ARGV = ["claude", "--agent", "superlite:implementer", "--strict-mcp-config"]


def arm(world, monkeypatch, answer, machine=None, listed=True, extra=None):  # one ready W1 with a launch argv; _drift answers ANSWER and logs its calls
    from superlite.fleet import io as fleet_io
    fleet.main(["on"])
    fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    data = json.loads((world.sd / "fleet.json").read_text())
    w = data["workers"]["W1"]
    w["launch"] = {"argv": list(ARGV)}
    if machine:
        w["machine"] = machine
    for k, v in (extra or {}).items():
        w[k] = v
    (world.sd / "fleet.json").write_text(json.dumps(data))
    calls = []
    answers = list(answer) if isinstance(answer, tuple) else [answer]
    monkeypatch.setattr(fleet_io, "_drift", lambda pane, a: calls.append((pane, list(a))) or (answers.pop(0) if len(answers) > 1 else answers[0]))
    name = data["workers"]["W1"]["name"]
    world.fh.agent_rows = [{"name": name, "pane_id": "p1"}] if listed else []
    return calls


def test_status_names_restore_for_a_resumed_worker(world, monkeypatch, capsys):
    calls = arm(world, monkeypatch, ["--strict-mcp-config"])
    capsys.readouterr()
    fleet.main(["status"])
    out = capsys.readouterr().out
    assert f"W1 RESUMED (Herdr resumed its session without its launch argv: missing --strict-mcp-config); run sl fleet restore --plan {world.sd}" in out
    assert calls == [("p1", ARGV)] and out.count("RESUMED") == 1


def test_status_quiet_when_argv_whole_or_unknown(world, monkeypatch, capsys):
    arm(world, monkeypatch, [])
    capsys.readouterr()
    fleet.main(["status"])
    assert "RESUMED" not in capsys.readouterr().out
    arm(world, monkeypatch, None)
    capsys.readouterr()
    fleet.main(["status"])
    assert "RESUMED" not in capsys.readouterr().out


@pytest.mark.parametrize("kw", [{"machine": "box"}, {"listed": False}, {"extra": {"role": "layer"}}, {"extra": {"launch": {}}}])
def test_status_skips_remote_and_unlisted_workers(world, monkeypatch, capsys, kw):
    calls = arm(world, monkeypatch, ["--x"], **kw)
    capsys.readouterr()
    fleet.main(["status"])
    assert calls == [] and "RESUMED" not in capsys.readouterr().out


def test_status_skips_a_t3_worker(world, monkeypatch, capsys):  # a T3 worker has a launch argv and a Herdr row of the same name, yet no pane to check
    from superlite.backends import t3 as t3_client
    calls = arm(world, monkeypatch, ["--x"], extra={"backend": "t3", "thread": "th1"})
    monkeypatch.setattr(t3_client, "thread_list", lambda project: [{"threadId": "th1"}])
    capsys.readouterr()
    fleet.main(["status"])
    assert calls == [] and "RESUMED" not in capsys.readouterr().out


def test_status_lists_agents_once(world, monkeypatch, capsys):
    arm(world, monkeypatch, [])
    fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    data = json.loads((world.sd / "fleet.json").read_text())
    data["workers"]["W2"]["launch"] = {"argv": list(ARGV)}
    (world.sd / "fleet.json").write_text(json.dumps(data))
    n = []
    world.fh.agents = lambda: n.append(1) or []
    fleet.main(["status"])
    assert n == [1]


# --- fleet_status_other_fleets_1471 ---------------------------------------------------------------------------------
# #1471: a plain `fleet status` names the session's other fleets that hold workers not stopped.

@pytest.fixture
def _sid(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("SUPERLITE_SESSION_ID", "s1")
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.delenv("SUPERLITE_STATE_DIR", raising=False)


def run(tmp_path, name):
    d = tmp_path / name / ".superlite"; d.mkdir(parents=True); (d / "stable.json").write_text("{}"); return d


def home(name="s1"):
    return (state.home() / "fleets" / name).resolve()


def put_other_fleets(sd, workers):
    with fleet_state.locked(sd):
        d = fleet_state.load(sd); d["workers"].update(workers); fleet_state.save(sd, d)


def worker(st, sd=None):
    return {"state": st, **({"state_dir": str(sd)} if sd else {})}


def two(tmp_path, states=("busy", "ready"), state_dir=True):
    A, B = run(tmp_path, "A"), run(tmp_path, "B")
    fleet_state.set_on(A, "a", [])
    put_other_fleets(A, {"W1": worker("busy", A)})
    fleet_state.set_on(B, "b", [])
    assert fleet_state.path(B) == home("s1-2") / "fleet.json"
    put_other_fleets(B, {w: worker(s, B if state_dir else None) for w, s in zip(("W3", "W4"), states)})
    return A, B


def line(run_dir):
    return f"other fleet of this session: {run_dir} has 2 live workers (W3 busy, W4 ready); sl fleet status --plan {run_dir}"


@pytest.fixture
def stubbed(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(fleet_panes, "agent_gone", lambda *a, **k: False)
    monkeypatch.setattr(fleet_cli, "_follow", lambda *a, **k: None)
    monkeypatch.setattr(fleet_lead, "backlog_hint", lambda sd, cwd: None)

    def point(sd):
        monkeypatch.setattr(fleet_cli, "_sd", lambda a: sd.resolve())
    return point


def others(out):
    return [l for l in out.splitlines() if l.startswith("other fleet")]


@pytest.mark.usefixtures("_sid")
def test_session_fleets_numeric_and_owned(tmp_path):
    for name, on, owner in (("s1", True, "s1"), ("s1-2", False, "s1"), ("s1-10", True, "s1"), ("s1-3", True, "s1"), ("s1-4", True, "s2")):
        home(name).mkdir(parents=True)
        fleet_state.save(home(name), {**fleet_state.default(), "on": on, "owner_session": owner})
    assert [p.resolve() for p in fleet_state.session_fleets("s1")] == [home("s1"), home("s1-3"), home("s1-10")]


@pytest.mark.usefixtures("_sid")
def test_session_fleets_without_a_fleets_folder(tmp_path):
    assert fleet_state.session_fleets("s1") == []


@pytest.mark.usefixtures("_sid")
def test_other_fleet_lines_names_the_run(tmp_path):
    A, B = two(tmp_path)
    assert fleet_cli.other_fleet_lines(A, "s1") == [line(B.resolve())]


@pytest.mark.usefixtures("_sid")
def test_plain_status_names_the_other_fleet(tmp_path, stubbed, capsys):
    A, B = two(tmp_path)
    stubbed(A)
    assert fleet_cli.main(["status"]) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0] == "fleet: on" and others(out) == [line(B.resolve())]
    fleet_state.set_off(A)
    assert fleet_cli.main(["status"]) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0].startswith("fleet: off") and others(out) == [line(B.resolve())]


@pytest.mark.usefixtures("_sid")
def test_status_with_plan_has_no_other_fleet_line(tmp_path, stubbed, capsys):
    A, _ = two(tmp_path)
    stubbed(A)
    assert fleet_cli.main(["status", "--plan", str(A)]) == 0
    out = capsys.readouterr().out
    assert "fleet: on" in out and "other fleet" not in out


@pytest.mark.usefixtures("_sid")
def test_own_and_foreign_fleets_are_not_named(tmp_path):
    A = run(tmp_path, "A")
    fleet_state.set_on(A, "a", [])
    put_other_fleets(A, {"W1": worker("busy", A)})
    home("s1-3").mkdir(parents=True)
    fleet_state.save(home("s1-3"), {**fleet_state.default(), "on": True, "owner_session": "s2", "workers": {"W2": worker("busy")}})
    assert fleet_cli.other_fleet_lines(A, "s1") == []


@pytest.mark.usefixtures("_sid")
def test_stopped_workers_only_is_not_named(tmp_path):
    A, _ = two(tmp_path, ("stopped", "stopped"))
    assert fleet_cli.other_fleet_lines(A, "s1") == []


@pytest.mark.usefixtures("_sid")
def test_no_session_id_gives_no_lines(tmp_path, monkeypatch):
    A, _ = two(tmp_path)
    monkeypatch.delenv("SUPERLITE_SESSION_ID")
    assert fleet_cli.other_fleet_lines(A) == []


@pytest.mark.usefixtures("_sid")
def test_run_folder_falls_back_to_the_home(tmp_path):
    A, _ = two(tmp_path, state_dir=False)
    assert fleet_cli.other_fleet_lines(A, "s1") == [line(home("s1-2"))]


# --- fleet_status_titles_1384 ---------------------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parents[2]
TITLE = "  1/3 parser (T1, checkpointed)"
LEAD = "lead W1 x: plan: none yet; workers busy 0; question: none"


@pytest.fixture
def env(tmp_path, monkeypatch):
    for v in ("SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(v, raising=False)
    a, b = tmp_path / "a", tmp_path / "b"
    (a / ".git").mkdir(parents=True)
    (a / ".superlite").mkdir()
    (b / ".superlite").mkdir(parents=True)
    fleet_state.save(a / ".superlite", {**fleet_state.default(), "on": True, "workers": {
        "W1": {"name": "sl-l", "role": "lead", "state": "busy", "lead_sd": str(b / ".superlite"), "pane_id": "p"}}})
    monkeypatch.chdir(a)
    monkeypatch.setattr(fleet_lead_view, "lead_progress", lambda wid, w, full=False: LEAD, raising=False)
    monkeypatch.setattr(fleet_waits, "suffixes", lambda sd, ws: {})


def test_titles_prints_task_lines_under_the_lead(env, monkeypatch, capsys):
    monkeypatch.setattr(fleet_lead_view, "task_title_lines", lambda wid, w: [TITLE], raising=False)
    assert fleet_cli.main(["status", "--titles"]) == 0
    lines = capsys.readouterr().out.splitlines()
    i = lines.index(LEAD)
    assert lines[i + 1] == TITLE


def test_status_without_titles_is_unchanged(env, monkeypatch, capsys):
    def boom(wid, w):
        raise AssertionError("task_title_lines called")
    monkeypatch.setattr(fleet_lead_view, "task_title_lines", boom, raising=False)
    assert fleet_cli.main(["status"]) == 0
    assert TITLE not in capsys.readouterr().out


def test_docs_row_names_titles():
    rows = [l for l in (ROOT / "docs" / "tools.md").read_text(encoding="utf-8").splitlines() if l.startswith("| `fleet` |")]
    assert rows and "status --titles" in rows[0]


def test_docs_status_row_and_review_gap_row():
    rows = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8").splitlines()
    st = [l for l in rows if l.startswith("| `status` |")][0]
    assert "backlog: <counts>; next: sl backlog status --plan <sd>" in st
    assert "commits after the last final review (<sha7>)" in st
    rg = [l for l in rows if l.startswith("| `review_gap` |")]
    assert rg and "final-review.json" in rg[0] and "send_brief" in rg[0]


# --- fleet_status_worktree_904 --------------------------------------------------------------------------------------

@pytest.fixture
def two_worktree(tmp_path, monkeypatch):
    for v in ("SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(fleet_panes, "agent_gone", lambda *a, **k: False)
    monkeypatch.setattr(fleet_cli, "_follow", lambda *a, **k: None)
    monkeypatch.setattr(fleet_lead, "backlog_hint", lambda sd, cwd: None)
    S = tmp_path / "session" / ".superlite"; S.mkdir(parents=True)
    top = tmp_path / "wt"; W = top / ".superlite"; W.mkdir(parents=True)
    monkeypatch.setattr(state, "worktree_top", lambda path=".": top)
    monkeypatch.setattr(fleet_cli, "_sd", lambda a: S.resolve())
    return S.resolve(), W.resolve(), top


def wt_lines(out):
    return [l for l in out.splitlines() if l.startswith("worktree: ")]


def test_status_on_names_worktree_off(two_worktree, capsys):
    S, W, _ = two_worktree
    fleet_state.save(S, {**fleet_state.default(), "on": True})
    assert fleet_cli.main(["status"]) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[:2] == ["fleet: on", f"worktree: fleet is off in {W}, the folder fleet spawn --plan {W} checks (this status read {S}); run sl fleet on --plan {W} first"]


def test_status_off_names_worktree_on(two_worktree, capsys):
    S, W, _ = two_worktree
    fleet_state.save(W, {**fleet_state.default(), "on": True})
    assert fleet_cli.main(["status"]) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[:2] == ["fleet: off", f"worktree: fleet is on in {W}, the folder fleet spawn --plan {W} uses (this status read {S}); sl fleet status --plan {W} shows its workers"]


def test_status_both_on_prints_no_worktree_line(two_worktree, capsys):
    S, W, _ = two_worktree
    fleet_state.save(S, {**fleet_state.default(), "on": True}); fleet_state.save(W, {**fleet_state.default(), "on": True})
    assert fleet_cli.main(["status"]) == 0
    assert wt_lines(capsys.readouterr().out) == []


def test_status_both_off_is_unchanged(two_worktree, capsys):
    assert fleet_cli.main(["status"]) == 0
    assert capsys.readouterr().out == "fleet: off\n"


def test_status_reading_the_worktree_folder_prints_no_line(two_worktree, monkeypatch, capsys):
    S, W, _ = two_worktree
    fleet_state.save(S, {**fleet_state.default(), "on": True})
    monkeypatch.setattr(fleet_cli, "_sd", lambda a: W)
    assert fleet_cli.main(["status"]) == 0
    assert capsys.readouterr().out == "fleet: off\n"


def test_status_outside_a_worktree_prints_no_line(two_worktree, monkeypatch, capsys):
    S, W, _ = two_worktree
    fleet_state.save(S, {**fleet_state.default(), "on": True})
    monkeypatch.setattr(state, "worktree_top", lambda path=".": None)
    assert fleet_cli.main(["status"]) == 0
    assert wt_lines(capsys.readouterr().out) == []


def test_status_worktree_without_superlite_prints_no_line(two_worktree, capsys):
    S, W, _ = two_worktree
    fleet_state.save(S, {**fleet_state.default(), "on": True})
    W.rmdir()
    assert fleet_cli.main(["status"]) == 0
    assert wt_lines(capsys.readouterr().out) == []


def test_status_with_plan_prints_no_worktree_line(two_worktree, capsys):
    S, W, _ = two_worktree
    fleet_state.save(S, {**fleet_state.default(), "on": True})
    assert fleet_cli.main(["status", "--plan", str(S)]) == 0
    assert wt_lines(capsys.readouterr().out) == []


def test_worktree_line_never_says_fleet_colon(two_worktree):
    S, W, _ = two_worktree
    for on in (True, False):
        fleet_state.save(W, {**fleet_state.default(), "on": not on})
        line = fleet_cli.worktree_line(S, on)
        assert line is not None and "fleet: " not in line


# --- fleet_stop_slash_930 -------------------------------------------------------------------------------------------

def rec(world):
    seen = []
    world.fh.exit_agent = lambda name, slash=False: seen.append((name, slash))
    return seen


def put_stop_slash(world, wid, **w):
    d = fleet_cli.fs.load(world.sd); d["on"] = True
    d["workers"][wid] = {"name": f"sl-p-{wid.lower()}", "pane_id": f"w6:{wid}", "state": "ready", **w}
    fleet_cli.fs.save(world.sd, d)


@pytest.mark.skipif(REAL, reason="call list is read from the in-process fake")
@pytest.mark.parametrize("w,slash", [
    ({"role": "implementer", "launch": {"argv": ["--model", "sonnet", "--disable-slash-commands"]}}, False),
    ({"role": "lead", "launch": {"argv": ["--model", "opus", "--permission-mode", "auto"]}}, True),
    ({"role": "lead", "launch": {"argv": ["--disable-slash-commands"]}}, False),
    ({"role": "research"}, False),
    ({"role": "lead"}, True),
    ({}, False),
])
def test_slash_commands(w, slash):
    assert fleet_cli.slash_commands(w) is slash


@pytest.mark.skipif(REAL, reason="call list is read from the in-process fake")
def test_stop_spawned_worker_is_lean(world):
    fleet_cli.main(["on"]); fleet_cli.spawn(world.sd, world.plan, "sonnet", world.proj)
    seen = rec(world)
    assert fleet_cli.stop(world.sd, ["W1"]) == ["W1"]
    assert seen == [(fleet_cli.fs.agent_name(world.sd, "W1"), False)]
    assert any(c[0] == "close_pane" for c in world.fh.calls)


@pytest.mark.skipif(REAL, reason="call list is read from the in-process fake")
def test_stop_lead_keeps_slash(world):
    put_stop_slash(world, "W2", role="lead", launch={"argv": ["--model", "opus", "--permission-mode", "auto"]})
    seen = rec(world)
    assert fleet_cli.stop(world.sd, ["W2"]) == ["W2"]
    assert seen == [("sl-p-w2", True)]
    assert ("close_pane", "w6:W2") in world.fh.calls


# --- fleet_titles_467 -----------------------------------------------------------------------------------------------

def _workers(world, **ws):
    fleet.fs.save(world.sd, {**fleet.fs.default(), "on": True, "workers": ws})


@pytest.mark.skipif(REAL, reason="titles are pure")
def test_pane_title_is_the_full_name_and_worker(world):
    _workers(world, W1={"name": "n", "pane_id": "w6:p1", "state": "ready"})
    assert fleet_io.pane_title(world.sd, "W1", "T3") == "sl:proj-main-T3 W1"
    assert fleet_io.pane_title(world.sd, "W1", "T3,T4", "BLOCKED-UI") == "sl:proj-main-T3,T4 W1 BLOCKED-UI"


@pytest.mark.skipif(REAL, reason="titles are pure")
def test_lead_title_uses_its_worktree(world, tmp_path):
    wt = tmp_path / "wt"; wt.mkdir()
    _workers(world, W2={"name": "n", "pane_id": "w6:p2", "state": "busy", "role": "lead", "worktree": str(wt)})
    assert fleet_io.pane_title(world.sd, "W2", "B102", "reported, waiting for coordinator") == "sl:wt-main-B102 W2 reported, waiting for coordinator"


@pytest.mark.skipif(REAL, reason="titles are pure")
def test_unknown_worker_title_uses_the_run(world):
    assert fleet_io.pane_title(world.sd, "W9", "T1") == "sl:proj-main-T1 W9"
