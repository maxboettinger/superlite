"""Research workers: roles, bash and read rules, run steps."""
from __future__ import annotations

import json
import os
import pytest
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from helpers import make_plan, ROOT, SCRIPTS
from helpers.fleet import FakeHerdr, FleetIoFakeHerdr as FakeHerdrResearchTranscript, fleet_io_world, io, world

from unit.backlog_support import B, CTX, w
from unit.fleet_support import _assert_linear, _best_of_3, assistant, put, rec, stop, user

from superlite.backlog import brief as backlog_brief, run as backlog_run
from superlite.fleet import (
    cli as fleet, io as fleet_io, remote_worker as fleet_remote_worker, report as fleet_report, roles as fleet_roles,
    state as fleet_state, research_inproc,
)
from superlite.orchestrator import routing
from superlite.workflow import findings


# --- fleet_research_bash_809 ----------------------------------------------------------------------------------------
# The research role runs a read-only Bash allowlist under dontAsk (#809).

ROOT_RESEARCH_BASH = Path(__file__).resolve().parents[2]
READS = ["log", "show", "diff", "status", "blame", "ls-files", "rev-parse", "merge-base", "cat-file", "worktree list"]
ALLOW = (["Bash(git log *)", "Bash(git show *)", "Bash(git diff *)", "Bash(git status *)", "Bash(git blame *)",
          "Bash(git ls-files *)", "Bash(git rev-parse *)", "Bash(git merge-base *)", "Bash(git cat-file *)",
          "Bash(git worktree list *)", "Bash(git apply --check *)", "Bash(ls *)", "Bash(xcrun simctl list *)",
          "Bash(gh issue view *)", "Bash(gh issue list *)", "Bash(gh pr view *)", "Bash(gh pr list *)", "Bash(gh pr diff *)",
          "Bash(gh pr checks *)", "Bash(gh run view *)", "Bash(gh run list *)", "Bash(gh release view *)",
          "Bash(gh release list *)", "Bash(gh repo view *)", "Bash(gh search *)", "Bash(cd *)"]
         + ["Bash(git %s %s *)" % (o, s) for o in ("-C *", "-c core.quotepath=off", "--no-pager") for s in READS]
         + ["Bash(git -C * %s)" % s for s in READS])
DENY = (["Bash(git * --output*)", "Bash(git apply * --apply*)", "Bash(git apply * --build-fake-ancestor*)",
         "Bash(git apply * --no-check*)"]
        + ["Bash(git -C * * %s *)" % s for s in READS] + ["Bash(git -C * * %s)" % s for s in READS])


def test_research_bash_allowlist_exact():
    assert list(fleet_roles.RESEARCH_BASH) == ALLOW and list(fleet_roles.RESEARCH_DENY) == DENY


def test_research_argv_runs_dont_ask_with_the_allowlist():
    argv = fleet_roles.launch("research", None, {})["argv"]
    assert argv == ["--agent", "superlite:researcher", "--model", "sonnet", "--effort", "low",
                    "--permission-mode", "dontAsk", "--allowedTools", "Read", "Grep", "Glob", *ALLOW,
                    "--disallowedTools", "AskUserQuestion", *fleet_roles.GIT_DENY, *DENY, "Edit", "Write", "NotebookEdit",
                    "WebSearch", "WebFetch"]
    assert "Bash" not in argv


def test_other_roles_keep_their_tail():
    assert fleet_roles.launch("final-reviewer", None, {})["argv"][-len(fleet_roles.TAIL):] == fleet_roles.TAIL
    assert "dontAsk" not in fleet_roles.launch("fixer", None, {})["argv"]


def test_researcher_agent_lists_bash_and_the_allowlist():
    text = (ROOT_RESEARCH_BASH / "agents" / "researcher.md").read_text(encoding="utf-8")
    assert "tools: Read, Grep, Glob, Bash, Write, Edit, WebSearch, WebFetch\n" in text.split("---")[1]
    for cmd in ("`git log`", "`git show`", "`git diff`", "`git status`", "`git blame`", "`git ls-files`", "`git rev-parse`",
                "`git merge-base`", "`git cat-file`", "`git worktree list`", "`git apply --check`", "`ls`",
                "`xcrun simctl list`", "`cd <dir>`", "`git -C <dir>`", "`-c core.quotepath=off`", "`--no-pager`", "`--output`", "refused command is an answer", "fleet off"):
        assert cmd in text, cmd
    assert "other than `apply --check` and `grep` you may put" in text


# --- fleet_research_docs_b43 ----------------------------------------------------------------------------------------
# docs/fleet.md states the research worker's limits: the one writable Output: file, --web, the 300-word cap, the research path (#337, #1252).

FLEET = (ROOT_RESEARCH_BASH / "docs" / "fleet.md").read_text(encoding="utf-8")


def line_starting(prefix):
    found = [ln for ln in FLEET.splitlines() if ln.startswith(prefix)]
    assert len(found) == 1, prefix
    return found[0]


def test_research_row_names_missing_write_and_model_pin():
    row = line_starting("| `research` |")
    for s in ("read-only (Read, Grep, Glob and a read-only Bash allowlist under `--permission-mode dontAsk`", "Write and Edit only for the one file its brief's `Output:` line names", "WebSearch and WebFetch only with `--web`", "(`--tier 1\\|sonnet` the default"):
        assert s in row, s


def test_research_limits_paragraph():
    para = line_starting("Research worker limits:")
    for s in ("writes only the one file its brief's `Output:` line names", "`sl fleet spawn --role research --web`", "at most 300 words", "`<sd>/fleet/reports/<label>.md`", "brief's file name without `.md`",
              "one brief per question and one worker each", "`<sd>/briefs/<name>.md`",
              "Bash timeout 600000", "before a plan exists"):
        assert s in para, s


def test_gates_row_names_1252():
    gates = (ROOT_RESEARCH_BASH / "docs" / "gates.md").read_text(encoding="utf-8")
    rows = [ln for ln in gates.splitlines() if "`researcher-bash` hook |" in ln]
    assert len(rows) == 1
    assert "NotebookEdit and any other write stay refused" in rows[0] and "#1252" in rows[0] and "#1538" in rows[0]


def test_skill_fleet_research_bullet():
    text = (ROOT_RESEARCH_BASH / "skills" / "subagent-driven-development" / "fleet.md").read_text(encoding="utf-8")
    bullets = [ln for ln in text.splitlines() if ln.startswith("- Research:")]
    assert len(bullets) == 1
    assert "Output:" in bullets[0] and "--web" in bullets[0]


def test_doc_cap_matches_the_agent_file():
    agent = (ROOT_RESEARCH_BASH / "agents" / "researcher.md").read_text(encoding="utf-8")
    assert "at most 300 words" in agent
    assert "at most 300 words" in line_starting("Research worker limits:")


# --- fleet_research_output_web_1252 ---------------------------------------------------------------------------------
# fleet spawn --web and a research brief's Output: line (#1252).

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
    monkeypatch.setattr(fleet_remote_worker, "spawn", lambda *a, **k: (seen.append(k), {"id": "W1"})[1])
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
    monkeypatch.setattr(fleet_remote_worker.fr, "check", lambda *a, **k: None)
    with pytest.raises(Done):
        fleet_remote_worker.spawn(world.sd, "research", None, world.proj, "m1", {"x": 1}, web=True)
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


# --- fleet_research_tier_1072 ---------------------------------------------------------------------------------------

SCRIPTS_RESEARCH_TIER = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
CFG = routing.load_cfg()


@pytest.mark.parametrize("tier,model,effort", [
    (None, "sonnet", "low"), ("", "sonnet", "low"), ("1", "sonnet", "low"), ("sonnet", "sonnet", "low"),
    ("2", "sonnet", "high"), ("sonnet-high", "sonnet", "high"),
    ("3", "opus", "low"), ("opus", "opus", "low")])
def test_research_tier_maps_to_a_model(tier, model, effort):
    r = fleet_roles.launch("research", tier, CFG)
    assert (r["agent"], r["model"], r["effort"]) == ("superlite:researcher", model, effort)
    assert r["argv"] == ["--agent", "superlite:researcher", "--model", model, "--effort", effort] + fleet_roles.RESEARCH_TAIL
    assert r["one_turn"] and not r["prime"] and not r["pool"]


@pytest.mark.parametrize("tier", ["4", "0", "fast", "Opus", "claude-opus-5-5", "haiku"])
def test_research_unknown_tier_is_refused_naming_the_valid_tiers(tier):
    with pytest.raises(ValueError, match=r"^research tier must be 1, 2, 3, sonnet, sonnet-high or opus$"):
        fleet_roles.launch("research", tier, CFG)


@pytest.mark.parametrize("tier", ["1", "3", "fast", "sonnet-high"])
def test_implementer_unknown_tier_is_refused(tier):
    with pytest.raises(ValueError, match=r"^implementer tier must be haiku, opus or sonnet$"):
        fleet_roles.launch("implementer", tier, CFG)


@pytest.mark.parametrize("tier,agent,model", [(None, "superlite:implementer", "sonnet"), ("sonnet", "superlite:implementer", "sonnet"),
                                              ("haiku", "superlite:implementer-haiku", "haiku"), ("opus", "superlite:implementer-opus", "opus")])
def test_implementer_known_tiers_still_launch(tier, agent, model):
    r = fleet_roles.launch("implementer", tier, CFG)
    assert (r["agent"], r["model"]) == (agent, model) and r["argv"][2:4] == ["--model", model]


def test_fleet_md_research_row_names_the_tiers():
    row = next(x for x in (ROOT_RESEARCH_BASH / "docs" / "fleet.md").read_text(encoding="utf-8").splitlines() if x.startswith("| `research` |"))
    for part in ("`--tier 1|sonnet`", "`2|sonnet-high`", "`3|opus`", "no haiku tier", "exits 2"):
        assert part.replace("|", "\\|") in row, part


def test_spawn_research_bad_tier_exits_2_before_any_pane(world, capsys):
    fleet.main(["on"])
    b = world.sd / "briefs" / "R1.md"; b.parent.mkdir(exist_ok=True); b.write_text("Answer the question.\n")
    n = len(world.fh.calls)
    capsys.readouterr()
    assert fleet.main(["spawn", "--role", "research", "--tier", "3x", "--brief", str(b), "--plan", str(world.sd)]) == 2
    assert capsys.readouterr().err == "error: research tier must be 1, 2, 3, sonnet, sonnet-high or opus\n"
    assert len(world.fh.calls) == n
    assert json.loads((world.sd / "fleet.json").read_text()).get("workers", {}) == {}


# --- fleet_research_transcript_1444 ---------------------------------------------------------------------------------

REPORT = ('Status: DONE_WITH_CONCERNS\n```json\n{"status": "DONE_WITH_CONCERNS", "files": [], "tests": "", '
          '"findings": [], "summary": "s", "concerns": ["c1"]}\n```\n')


def iso(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat().replace("+00:00", "Z")


def stops(d, *records):
    d.mkdir(parents=True, exist_ok=True)
    (d / "metrics.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")


def shared_fleet(tmp_path, record):
    """A = the run folder, B = the session folder; both link to one session fleet file."""
    a, b = tmp_path / "checkout" / ".superlite", tmp_path / "sessions" / "S.d" / ".superlite"
    fleet = tmp_path / "fleets" / "S" / "fleet.json"
    fleet.parent.mkdir(parents=True)
    record = {"name": "sl-proj-w1", "pane_id": "w6:p1", "account": "claude1", "role": "research", "one_turn": True, "state": "ready", "task": None, **record}
    fleet.write_text(json.dumps({"on": True, "workers": {"W1": record}}), encoding="utf-8")
    for d in (a, b):
        d.mkdir(parents=True)
        (d / "fleet.json").symlink_to(fleet)
    return a, b


def sent_brief(world, tmp_path, a):
    brief = a / "R1.md"
    brief.write_text("research\n", encoding="utf-8")
    fleet_io.send_brief(a, "W1", str(brief), "R1")
    return world.clock.t[0]


def turn(path, began_ms, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    rec(path, user("go", timestamp=iso(began_ms)), assistant(text))
    return path


def set_env(tmp_path, a, **record):
    fleet = tmp_path / "fleets" / "S" / "fleet.json"
    data = json.loads(fleet.read_text())
    data["workers"]["W1"].pop("state_dir", None)
    data["workers"]["W1"].update(record)
    fleet.write_text(json.dumps(data), encoding="utf-8")


def check_report(a, b, out):
    jp = a / "fleet" / "reports" / "R1.json"
    data = json.loads(jp.read_text())
    assert (data["source"], data["valid"], data["concerns"]) == ("transcript", True, ["c1"])
    assert not (b / "fleet" / "reports" / "R1.json").exists()
    assert f"W1 R1 DONE_WITH_CONCERNS findings=0 concerns=1 {jp}" in out and "(screen)" not in out


def test_wait_from_a_session_folder_reads_the_run_stop_and_transcript(fleet_io_world, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(fleet_io, "_stop_worker", lambda sd, wid: None)
    a, b = shared_fleet(tmp_path, {})
    set_env(tmp_path, a, launch={"env": {"SUPERLITE_STATE_DIR": str(a)}})
    sent = sent_brief(fleet_io_world, tmp_path, a)
    tr = turn(tmp_path / "w1.jsonl", sent + 10, REPORT)
    stops(a, {"ev": "stop", "agent_id": "W1", "t": sent + 20, "transcript": str(tr), "last": ""})
    fleet_io_world.fh.states = [{"sl-proj-w1": "done"}]
    capsys.readouterr()
    fleet_io.wait(b, ["W1"], 60000)
    check_report(a, b, capsys.readouterr().out)


def test_wait_without_any_stop_reads_the_session_transcript(fleet_io_world, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(fleet_io, "_stop_worker", lambda sd, wid: None)
    a, b = shared_fleet(tmp_path, {})
    cfg = tmp_path / "cfg"
    set_env(tmp_path, a, session="S1", launch={"cwd": "/x/proj", "env": {"SUPERLITE_STATE_DIR": str(a), "CLAUDE_CONFIG_DIR": str(cfg)}})
    sent = sent_brief(fleet_io_world, tmp_path, a)
    turn(cfg / "projects" / fleet_io.project_dir("/x/proj") / "S1.jsonl", sent + 10, REPORT)
    fleet_io_world.fh.states = [{"sl-proj-w1": "idle"}]
    capsys.readouterr()
    fleet_io.wait(b, ["W1"], 60000)
    check_report(a, b, capsys.readouterr().out)


def test_latest_stop_reads_the_launch_env_run(tmp_path):
    a, b = tmp_path / "A", tmp_path / "B"
    put(b, {"W1": {"launch": {"env": {"SUPERLITE_STATE_DIR": str(a)}}}})
    stops(a, stop("W1", 7))
    stops(b, stop("W1", 3))
    assert fleet_io.latest_stop(b, "W1", 0)["t"] == 7
    assert fleet_io.latest_stop(b, "W1", 0, stops=[])["t"] == 7


def test_latest_stop_falls_back_to_the_waiting_run(tmp_path):
    a, b = tmp_path / "A", tmp_path / "B"
    put(b, {"W1": {"launch": {"env": {"SUPERLITE_STATE_DIR": str(a)}}}})
    stops(a, stop("W2", 7))
    stops(b, stop("W1", 3))
    assert fleet_io.latest_stop(b, "W1", 0)["t"] == 3
    assert fleet_io.latest_stop(b, "W1", 4) is None


def test_latest_stop_state_dir_wins_over_env(tmp_path):
    a, b, s = tmp_path / "A", tmp_path / "B", tmp_path / "S"
    put(b, {"W1": {"state_dir": str(s), "launch": {"env": {"SUPERLITE_STATE_DIR": str(a)}}}})
    stops(a, stop("W1", 7))
    stops(s, stop("W1", 9))
    assert fleet_io.latest_stop(b, "W1", 0)["t"] == 9


def test_lead_stop_reads_the_parent_dir(tmp_path):
    a, b, p = tmp_path / "A", tmp_path / "B", tmp_path / "P"
    put(b, {"W1": {"launch": {"env": {"SUPERLITE_FLEET_PARENT_DIR": str(p), "SUPERLITE_STATE_DIR": str(a)}}}})
    stops(a, stop("W1", 7))
    stops(p, stop("W1", 5))
    assert fleet_io.latest_stop(b, "W1", 0)["t"] == 5


def test_report_dir_uses_the_launch_env_run(tmp_path):
    a, b = tmp_path / "A", tmp_path / "B"
    a.mkdir()
    b.mkdir()
    w = {"launch": {"env": {"SUPERLITE_STATE_DIR": str(a)}}}
    assert fleet_io.report_dir(b, w) == a / "fleet" / "reports"
    shutil.rmtree(a)
    assert fleet_io.report_dir(b, w) == b / "fleet" / "reports"
    assert fleet_io.report_dir(b, {"launch": {"env": {"SUPERLITE_STATE_DIR": str(b)}}}) == b / "fleet" / "reports"


def test_session_transcript_from_the_record(tmp_path):
    cfg = tmp_path / "cfg"
    w = {"session": "S1", "launch": {"cwd": "/x/proj", "env": {"CLAUDE_CONFIG_DIR": str(cfg)}}}
    assert fleet_io.session_transcript(w) is None
    path = cfg / "projects" / fleet_io.project_dir("/x/proj") / "S1.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text("")
    assert fleet_io.session_transcript(w) == path
    assert fleet_io.session_transcript({**w, "machine": "mxn"}) is None
    assert fleet_io.session_transcript({"launch": w["launch"]}) is None
    cwd = "/" + "a" * 229
    long = cfg / "projects" / (fleet_io.project_dir(cwd)[:200] + "-x") / "S1.jsonl"
    long.parent.mkdir(parents=True)
    long.write_text("")
    assert fleet_io.session_transcript({"session": "S1", "launch": {"cwd": cwd, "env": {"CLAUDE_CONFIG_DIR": str(cfg)}}}) == long


def test_screen_fallback_line_names_why(fleet_io_world, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(fleet_io, "_stop_worker", lambda sd, wid: None)
    fp = fleet_io_world.sd / "fleet.json"
    data = json.loads(fp.read_text())
    data["workers"]["W1"].update(role="research", one_turn=True)
    fp.write_text(json.dumps(data))
    brief = fleet_io_world.proj / "r1.md"
    brief.write_text("research\n")
    fleet_io.send_brief(fleet_io_world.sd, "W1", str(brief))
    fleet_io_world.fh.screen = "Status: DONE\n"
    fleet_io_world.fh.states = [{"sl-proj-w1": "idle"}]
    capsys.readouterr()
    fleet_io.wait(fleet_io_world.sd, ["W1"], 60000)
    assert capsys.readouterr().out.rstrip().endswith("(screen) (no transcript found)")
    assert json.loads((fleet_io_world.sd / "fleet" / "reports" / "r1.json").read_text())["screen_why"] == "no transcript found"


def test_turn_report_reasons(tmp_path):
    sd, cfg, sent = tmp_path / "sd", tmp_path / "cfg", 2_000_000
    sd.mkdir()
    w = {"session": "S1", "sent": sent, "task": "R1", "launch": {"cwd": "/x/proj", "env": {"CLAUDE_CONFIG_DIR": str(cfg)}}}
    path = cfg / "projects" / fleet_io.project_dir("/x/proj") / "S1.jsonl"
    assert fleet_io.turn_report(sd, "W1", {**w, "machine": "mxn"}) == ("", "transcript on mxn")
    turn(path, sent - 60000, REPORT)
    assert fleet_io.turn_report(sd, "W1", w) == ("", "transcript turn predates the send")
    turn(path, sent + 10, "all done")
    assert fleet_io.turn_report(sd, "W1", w) == ("", "transcript turn holds no status")
    turn(path, sent + 10, REPORT)
    assert fleet_io.turn_report(sd, "W1", w) == (REPORT, "")


def test_session_transcript_default_account_ignores_the_waiting_config_dir(tmp_path, monkeypatch):
    # the launch env leaves CLAUDE_CONFIG_DIR unset for the default account; the waiting process may run on another one
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "other"))
    path = home / ".claude" / "projects" / fleet_io.project_dir("/x/proj") / "S1.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text("")
    assert fleet_io.session_transcript({"session": "S1", "launch": {"cwd": "/x/proj", "env": {}}}) == path


def test_session_transcript_without_launch_cwd_uses_the_worktree(tmp_path):
    cfg = tmp_path / "cfg"
    path = cfg / "projects" / fleet_io.project_dir("/x/wt") / "S1.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text("")
    assert fleet_io.session_transcript({"session": "S1", "worktree": "/x/wt", "launch": {"env": {"CLAUDE_CONFIG_DIR": str(cfg)}}}) == path


# --- research_bash_check_987 ----------------------------------------------------------------------------------------
# #987: fleet_roles holds a researcher's Bash command to RESEARCH_BASH and RESEARCH_DENY.

SCRIPTS_RESEARCH_BASH_CHECK = ROOT_RESEARCH_BASH / "skills" / "subagent-driven-development" / "scripts"
_GIT_BASH = r"C:\Program Files\Git\bin\bash.exe"
BASH = _GIT_BASH if os.name == "nt" and os.path.exists(_GIT_BASH) else shutil.which("bash")
HEAD = "Blocked: the researcher runs only read-only commands (hooks/researcher-bash, #987): "
LIST = ("Allowed, alone or joined by &&, ||, ;, & or |: git log, git show, git diff, git status, git blame, "
        "git ls-files, git rev-parse, git merge-base, git cat-file, git worktree list, git apply --check, ls, "
        "xcrun simctl list, gh issue view, gh issue list, gh pr view, gh pr list, gh pr diff, gh pr checks, gh run view, "
        "gh run list, gh release view, gh release list, gh repo view, gh search, cd, gh api, grep, git grep, find; "
        "before a git subcommand other than apply --check and grep one of -C <dir>, -c core.quotepath=off or --no-pager; "
        "never --output; git apply --check only with read-only options "
        "(no --apply, --no-check, --build-fake-ancestor, --3way or --reject); gh never with --web or -w; gh api only as "
        "a GET (no -X or --method other than GET, no -f, -F, --field, --raw-field or --input); grep without --filter, "
        "--save-config, --pager, --view, -Q or --query; git grep without -O; find without actions (-exec, -execdir, -ok, "
        "-okdir, -delete, -fprint, -fprint0, -fprintf, -fls); no $(...), backticks, <(...), variables, subshells, "
        "heredocs or redirects into a file (2>/dev/null, 2>&1 and < file are fine).")
TAIL = "A refused command is an answer: say what you could not check and never retry it another way."
ALLOWED = [
    "", "git log", "git log --oneline -5", "git status --short", "git show HEAD~1:docs/hooks.md",
    "git diff main...HEAD -- hooks/", "git log --grep='a|b' -3", "git log -5 2>/dev/null", "git log -5 2>&1",
    "git log -1 &>/dev/null", "git log -1 && git status", "git log -1; ls hooks", "git diff HEAD~1 | git apply --check",
    "git apply --check < x.patch", "ls", "ls -la hooks ~", "ls src/*.py", "xcrun simctl list devices",
    "git worktree list --porcelain", "git cat-file -p HEAD", "git log -1  # why", "git log \\\n -1",
    "git log HEAD@{1}", "git log --oneline -3", "git log -- src/*.py",
    "git apply --check -p1 --stat x.patch", "git apply --check --reverse --whitespace=nowarn x.patch",
    "git apply --check -- --3way.patch",
    "git -C /repo log --oneline -8 -- .github/workflows/ci.yml", "git -C /repo ls-files", "git -C /repo rev-parse HEAD",
    "git -c core.quotepath=off ls-files --error-unmatch docs/hooks.md", "git -C /dev/null status > /dev/null",
    "git --no-pager log -1", "git -C ~/x worktree list", "git -C other log",
    "cd /repo/Packages/PixAppKit && git log --oneline -5", "cd src && ls", "cd",
]
REFUSED = [
    ("touch x", "not on the allowlist: touch x"),
    ("git log -1 && rm -rf src", "not on the allowlist: rm -rf src"),
    ("git log | head -5", "not on the allowlist: head -5"),
    ("git checkout main", "not on the allowlist: git checkout main"),
    ("FOO=1 git log", "not on the allowlist: FOO=1 git log"),
    ("git worktree add x", "not on the allowlist: git worktree add x"),
    ("git apply x.patch", "not on the allowlist: git apply x.patch"),
    ("python3 -c 'print(1)'", "not on the allowlist: python3 -c print(1)"),
    ("git diff --output=x.patch", "writes a file (--output): git diff --output=x.patch"),
    ("git log --output x HEAD", "writes a file (--output): git log --output x HEAD"),
    ("git apply --check --apply x.patch", "applies a patch (--apply): git apply --check --apply x.patch"),
    ('git show "$(rm -rf x)"', "runs a substitution: git show $(rm -rf x)"),
    ("git log `id`", "runs a substitution: git log `id`"),
    ("git diff <(cat a)", "runs a substitution: git diff <(cat a)"),
    ("git log $X", "expands a value: git log $X"),
    ("(git log)", "runs a subshell: (git log)"),
    ("git log <<EOF\nx\nEOF", "reads a heredoc or here-string: git log << EOF"),
    ("git log <<< x", "reads a heredoc or here-string: git log <<< x"),
    ("git diff > x.patch", "redirects into a file: git diff > x.patch"),
    ("git log >> log.txt", "redirects into a file: git log >> log.txt"),
    ("git log >&x.txt", "redirects into a file: git log >& x.txt"),
    ("git log 2>err.txt", "redirects into a file: git log > err.txt"),
    ("ls <> f", "redirects into a file: ls <> f"),
    ("git apply --check --ap x.patch", "applies a patch (--apply): git apply --check --ap x.patch"),
    ("git apply --check --appl=1 x.patch", "applies a patch (--apply): git apply --check --appl=1 x.patch"),
    ("git diff --outp=x", "writes a file (--output): git diff --outp=x"),
    ("git apply --check --build-fake-ancestor=idx x.patch",
     "writes a file (--build-fake-ancestor): git apply --check --build-fake-ancestor=idx x.patch"),
    ("git apply --check --build=idx x.patch", "writes a file (--build-fake-ancestor): git apply --check --build=idx x.patch"),
    ("git apply --check --no-check x.patch", "applies a patch (--no-check): git apply --check --no-check x.patch"),
    ("git apply --check --no-ch x.patch", "applies a patch (--no-check): git apply --check --no-ch x.patch"),
    ("git apply --check --3way x.patch", "git apply option off the read-only list: git apply --check --3way x.patch"),
    ("git apply --check --reject x.patch", "git apply option off the read-only list: git apply --check --reject x.patch"),
    ("git apply --check -Rv x.patch", "git apply option off the read-only list: git apply --check -Rv x.patch"),
    ("git diff *", "expands a value: git diff *"),
    ("git log {--output=x,HEAD}", "expands a value: git log {--output=x,HEAD}"),
    ("git apply --check {--apply,x.patch}", "expands a value: git apply --check {--apply,x.patch}"),
    ('git -C x commit -m "a log b"', "not on the allowlist: git -C x commit -m a log b"),
    ("git -C x commit -m log", "-C takes one word, and no later word may name a git read subcommand: git -C x commit -m log"),
    ("git -C . log -- status", "-C takes one word, and no later word may name a git read subcommand: git -C . log -- status"),
    ("git -C x apply p.diff", "not on the allowlist: git -C x apply p.diff"),
    ("git -C x apply --check p.diff", "not on the allowlist: git -C x apply --check p.diff"),
    ("git -c user.name=x commit -m y", "not on the allowlist: git -c user.name=x commit -m y"),
    ("git -c core.fsmonitor=y status", "not on the allowlist: git -c core.fsmonitor=y status"),
    ("git -C x -c core.fsmonitor=y status", "-C takes one word, and no later word may name a git read subcommand: git -C x -c core.fsmonitor=y status"),
    ("git -C x log --output=f", "writes a file (--output): git -C x log --output=f"),
    ("git --no-pager -C x log", "not on the allowlist: git --no-pager -C x log"),
    ("git --git-dir=.git log", "not on the allowlist: git --git-dir=.git log"),
    ("git -C src/* log", "expands a value: git -C src/* log"),
    ("cd $(pwd)", "runs a substitution: cd $(pwd)"), ('cd "$X"', "expands a value: cd $X"),
    ("cd x > f", "redirects into a file: cd x > f"), ("cd x && rm -rf y", "not on the allowlist: rm -rf y"),
]


def test_judge_stays_linear_on_many_paths():
    import time
    cmd = "git -C . ls-files -- " + " ".join("p%d.py" % i for i in range(2000))
    t0 = time.perf_counter()
    assert fleet_roles.research_bash_refusal(cmd) is None
    assert time.perf_counter() - t0 < 0.5


def test_inner_star_takes_one_or_more_words():
    assert fleet_roles._matches(["git", "*", "--output*"], ["git", "--output=x"]) is False
    assert fleet_roles._matches(["git", "*", "--output*"], ["git", "log", "-p", "--output=x"]) is True
    assert fleet_roles._matches(["git", "-C", "*", "log", "*"], ["git", "-C", "x", "log"]) is True
    assert fleet_roles._matches(["ls", "*"], ["ls"]) is True


def test_every_dash_c_allow_rule_has_its_one_word_deny_rule():
    dash_c = [r for r in fleet_roles.RESEARCH_BASH if r.startswith("Bash(git -C * ")]
    assert len(dash_c) == 20
    for rule in dash_c:
        assert rule.replace("Bash(git -C * ", "Bash(git -C * * ", 1) in fleet_roles.RESEARCH_DENY, rule


def payload(command, agent="superlite:researcher", tool="Bash"):
    p = {"session_id": "s1", "tool_name": tool, "tool_input": {"command": command}}
    if agent is not None:
        p["agent_type"] = agent
    return json.dumps(p)


def sl(args, text):
    return subprocess.run([BASH, str(SCRIPTS_RESEARCH_BASH_CHECK / "sl"), *args], input=text, capture_output=True, text=True)


@pytest.mark.parametrize("command", ALLOWED)
def test_allowed(command):
    assert fleet_roles.research_bash_refusal(command) is None


@pytest.mark.parametrize("command,reason", REFUSED)
def test_refused(command, reason):
    assert fleet_roles.research_bash_refusal(command) == reason


def test_lexer_error_refuses(monkeypatch):
    from superlite.guard import lex as guard_lex

    def boom(text):
        raise RuntimeError("x")

    monkeypatch.setattr(guard_lex, "split", boom)
    assert fleet_roles.research_bash_refusal("git log") == "could not read the command (RuntimeError)"


def test_hook_passes_an_allowed_command():
    assert fleet_roles.research_hook(payload("git log -1")) == (0, "")


def test_hook_blocks_with_the_reason_and_the_list():
    code, msg = fleet_roles.research_hook(payload("touch x"))
    assert code == 2
    assert msg.splitlines() == [HEAD + "not on the allowlist: touch x.", LIST, TAIL]


@pytest.mark.parametrize("text", [
    payload("rm -rf x", agent="superlite:implementer"),
    payload("rm -rf x", agent=None),
    payload("rm -rf x", agent="researcher"),
    payload("rm -rf x", tool="Read"),
    json.dumps({"agent_type": "superlite:researcher", "tool_name": "Bash", "tool_input": {"command": 5}}),
    json.dumps({"agent_type": "superlite:researcher", "tool_name": "Bash", "tool_input": "rm -rf x"}),
    json.dumps(["superlite:researcher"]),
    '{"agent_type": "superlite:researcher", ',
    "",
])
def test_hook_passes_every_other_payload(text):
    assert fleet_roles.research_hook(text) == (0, "")


def test_cli_reads_the_payload_from_stdin():
    r = sl(["fleet_roles", "research-bash"], payload("git diff > x.patch"))
    assert (r.returncode, r.stdout) == (2, "")
    assert r.stderr.splitlines()[0] == HEAD + "redirects into a file: git diff > x.patch."
    ok = sl(["fleet_roles", "research-bash"], payload("git status"))
    assert (ok.returncode, ok.stdout, ok.stderr) == (0, "", "")


def test_cli_without_the_subcommand_is_usage():
    r = sl(["fleet_roles"], "")
    assert r.returncode == 2
    assert "usage: fleet_roles.py research-bash (hook payload on stdin)" in r.stderr


ON_PATH = {"pytest", "hyperfine", "time", "t3", "python3", "xcrun", "gh", "git", "ls", "maxapp", "fakecli"}
CMD_HEAD = "warning: the brief asks for commands a research worker cannot run: "
CMD_TAIL = ("; a fleet research worker runs only git and gh reads, ls, cd and xcrun simctl list and searches with its Grep and Glob tools, "
            "so run them yourself, or spawn an implementer to run them (`sl fleet spawn --role implementer --brief <file>`; its brief names "
            "the output file), and put their output, or a file holding it, into the research brief (#1610)")


@pytest.fixture
def which(monkeypatch):
    monkeypatch.setattr(fleet_roles.shutil, "which", lambda n, *a, **k: "/usr/bin/" + n if n in ON_PATH else None)


def cmd_warning(text, sd=None):
    return [w for w in fleet_roles.brief_warnings(text, "research", True, sd=sd) if "(#1610)" in w]


@pytest.mark.parametrize("text,cmds", [
    ("Run `gh issue list --state open`, `git grep -n foo`, `pytest -x tests/a.py` and time it with `hyperfine 'sl x'`.",
     ["gh issue list --state open", "git grep -n foo", "pytest -x tests/a.py", "hyperfine 'sl x'"]),
    ("Read `t3 thread list --help`, `t3 workflow show 12 --json` and `time sl fleet status`.",
     ["t3 thread list --help", "t3 workflow show 12 --json", "time sl fleet status"]),
    ("Steps: 1. Run tests/scripts/remote_check.sh on the remote host.", ["tests/scripts/remote_check.sh"]),
    ("Execute the test script scripts/bench.py, then report.", ["scripts/bench.py"]),
    ("```bash\n$ pytest -q\n# a comment\ngit log -1\n```", ["pytest -q", "git log -1"]),
    ("~~~\npytest -q\n~~~", ["pytest -q"]),
    ("```python\nimport os\npytest -q\n```", []),
    ("Run `pytest`.", ["pytest"]),
    ("The `pytest` fixture and `scripts/x.py` file.", []),
    ("Read `skills/x/fleet_roles.py:353`, `brief_warnings`, `Status: DONE`, `--web`, `not on the allowlist`, `f(x)`.", []),
    ("Do not run `pytest -x`; never run scripts/x.sh. No `hyperfine x` either.", []),
    ("Do not edit files; run `pytest -q`.", ["pytest -q"]),
    ("Run `pytest -q` twice: `pytest -q`.", ["pytest -q"]),
    ("an `unclosed span\n```bash\npytest -q", ["pytest -q"]),
    ("Find why the CI run failed in `tests/scripts/test_x.py`.", []),
    ("The run time of `pytest` grew.", []),
    ("Run: `pytest`", ["pytest"]),
    ("Time it with `hyperfine`.", ["hyperfine"]),
])
def test_brief_commands(which, text, cmds):
    assert fleet_roles.brief_commands(text) == cmds


def test_command_warning_text(which):
    got = cmd_warning("Run `gh issue list`, `pytest -x tests/a.py` and `hyperfine 'sl x'`.")
    assert got == [CMD_HEAD + "`pytest -x tests/a.py` (not on the allowlist), `hyperfine 'sl x'` (not on the allowlist)" + CMD_TAIL]


def test_command_warning_comes_last(which):
    got = fleet_roles.brief_warnings("Use WebSearch, ssh mac2, then run `pytest -q`.", "research", False)
    assert [w[-7:] for w in got] == ["(#1363)", "(#1385)", "(#1610)"]


def test_command_warning_caps_at_five(which):
    text = " ".join("Run `pytest -k t%d`." % i for i in range(7))
    got = cmd_warning(text)
    assert len(got) == 1 and got[0].count("(not on the allowlist)") == 5 and ", and 2 more;" in got[0]


@pytest.mark.parametrize("text", [
    "Run `git log -1`, `ls hooks`, `gh pr view 5` and `git -C /repo show HEAD`.",
    "Run `git show <sha>:docs/x.md` and `git log <base>..HEAD`.",
    "Read `fleet_roles.py` and answer.",
])
def test_no_warning_for_allowed_commands(which, text):
    assert cmd_warning(text) == []


@pytest.mark.parametrize("role", ["implementer", "checker", "writer", "fixer", "lead"])
def test_other_roles_get_no_command_warning(which, role):
    assert [w for w in fleet_roles.brief_warnings("Run `pytest -q`.", role, True) if "(#1610)" in w] == []


def test_executable_absolute_path_counts(which, tmp_path):
    tool = tmp_path / "sl"
    tool.write_text("#!/bin/sh\n")
    tool.chmod(0o755)
    assert fleet_roles.brief_commands(f"Use `{tool} fleet placement` and `{tmp_path}/notes.md here`.") == [f"{tool} fleet placement"]


def test_copied_standing_note_and_worker_rules_are_skipped(which, tmp_path):
    from superlite.backlog import brief as bb
    sd = tmp_path / ".superlite"
    (sd / "briefs").mkdir(parents=True)
    rule = "Simulators: run `xcrun simctl erase <udid>` first; copy this sentence into every worker brief."
    (sd / "briefs" / "lead.md").write_text(
        "\n".join(["# Lead", bb.NOTE_HEAD, "    Run the unit layer only through `python3 scripts/test_layers.py run unit`.", rule, ""]))
    brief = "\n".join(["Run the unit layer only through `python3 scripts/test_layers.py run unit`.", rule, "Run `pytest -q`."])
    assert "`python3 scripts/test_layers.py run unit`" in cmd_warning(brief)[0]
    got = cmd_warning(brief, sd=sd)
    assert len(got) == 1 and "`pytest -q`" in got[0] and "python3" not in got[0] and "xcrun simctl erase" not in got[0]


def test_brief_commands_is_linear():
    _assert_linear(fleet_roles.brief_commands, lambda n: "Run `pytest -q x` and read `a.py`. " * n + "\n", 10000)


def test_brief_check_cli_warns_and_skips_the_note(world, capsys, which):
    from superlite.backlog import brief as bb
    from superlite.fleet import cli as fleet
    (world.sd / "briefs").mkdir(exist_ok=True)
    (world.sd / "briefs" / "lead.md").write_text("\n".join([bb.NOTE_HEAD, "    Run `fakecli workflow show 1` first.", ""]))
    b = world.sd / "briefs" / "R1.md"
    b.write_text(f"Output: {world.sd}/briefs/R1-out.md\nRun `fakecli workflow show 1` first.\nRun `fakecli thread list --json`.\n")
    assert fleet.main(["brief", "check", str(b), "--role", "research", "--plan", str(world.sd)]) == 0
    err = capsys.readouterr().err
    assert "(#1610)" in err and "`fakecli thread list --json`" in err and "workflow show" not in err


@pytest.fixture
def no_path(monkeypatch):
    monkeypatch.setattr(fleet_roles.shutil, "which", lambda n, *a, **k: None)


@pytest.mark.parametrize("text,cmds", [
    ("Run `t3 thread list --help` and `t3 workflow show 12 --json`.", ["t3 thread list --help", "t3 workflow show 12 --json"]),
    ("```bash\nt3 thread list\npytest\n```", ["t3 thread list", "pytest"]),
    ("```console\n$ t3 thread list\nthread 1 open\n```", ["t3 thread list"]),
    ("```shell-session\n$ ls\npytest results\n```", ["ls"]),
    ("Read `t3 thread list --help`.", []),
    ("Run `--web` and `f(x)`.", []),
    ("Execute check.sh, then report.", ["check.sh"]),
    ("Run the test script on the remote host.", ["Run the test script"]),
    ("Run the test suite on mxn.", ["Run the test suite"]),
    ("Run the test script tests/x.sh on mxn.", ["tests/x.sh"]),
    ("Run pytest -q tests/a.py and report.", ["pytest -q tests/a.py"]),
    ("Do not run: `pytest -q`.", []),
    ("If no baseline exists, run `pytest -q`.", ["pytest -q"]),
    ("Don't run the tests.", []),
    ("Run the command `t3 thread list`.", ["t3 thread list"]),
    ("Find why the CI run failed in `tests/scripts/test_x.py`.", []),
    ("Run `t3 a`, `t3 b`, `t3 c` and `t3 d`.", ["t3 a", "t3 b", "t3 c", "t3 d"]),
    ("Run `pytest`, `hyperfine` and `make`.", ["pytest", "hyperfine", "make"]),
    ("Do not run `pytest -q`, `hyperfine x` or `make y`.", []),
    ("Do not run `pytest -q`; run `make y`.", ["make y"]),
])
def test_brief_commands_without_path(no_path, text, cmds):
    assert fleet_roles.brief_commands(text) == cmds


@pytest.mark.parametrize("cmd", ["git grep -n foo", "grep -rn foo skills", "find . -name x", "gh api repos/o/r"])
def test_hook_only_reads_warn_for_fleet_workers(which, cmd):
    assert cmd_warning(f"Run `{cmd}`.") == [CMD_HEAD + f"`{cmd}` (not on a fleet worker's allowlist)" + CMD_TAIL]


@pytest.mark.parametrize("cmd,why", [
    ("git grep -n foo", "not on a fleet worker's allowlist: git grep -n foo"),
    ("git log -1 && ls", None),
    ("pytest -q", "not on the allowlist: pytest -q"),
    ("git diff > x.patch", "redirects into a file: git diff > x.patch"),
])
def test_fleet_research_refusal(cmd, why):
    assert fleet_roles.fleet_research_refusal(cmd) == why


def test_placeholders_stay_quiet_and_redirects_warn(which):
    assert cmd_warning("Run `git show <sha>:docs/x.md` and `git log -- <abs file>`.") == []
    assert "`git log < in.txt > out.txt` (redirects into a file)" in cmd_warning("Run `git log < in.txt > out.txt`.")[0]


def test_rewrapped_note_and_rule_without_suffix_are_skipped(which, tmp_path):
    from superlite.backlog import brief as bb
    sd = tmp_path / ".superlite"
    (sd / "briefs").mkdir(parents=True)
    (sd / "briefs" / "lead.md").write_text("\n".join([
        bb.NOTE_HEAD, "    Run the unit layer only through", "    `python3 scripts/test_layers.py run unit`.",
        "Builds: the verdict is `maxapp test x`; copy this sentence into every worker brief.", ""]))
    brief = ("Note: Run the unit layer only through `python3 scripts/test_layers.py run unit`. "
             "Builds: the verdict is `maxapp test x`. Run `pytest -q`.")
    assert "maxapp" in cmd_warning(brief)[0]
    got = cmd_warning(brief, sd=sd)
    assert len(got) == 1 and "`pytest -q`" in got[0] and "python3" not in got[0] and "maxapp" not in got[0]


def test_backtick_runs_stay_linear(which):
    fleet_roles.brief_warnings("", "research", True)
    _assert_linear(lambda t: fleet_roles.brief_warnings(t, "research", True),
                   lambda n: "`" * n + " pytest -q " + "``" * (n // 2) + "\n", 100000)


def _copied_note_brief(sd):
    from superlite.backlog import brief as bb
    (sd / "briefs").mkdir(exist_ok=True)
    (sd / "briefs" / "lead.md").write_text("\n".join([bb.NOTE_HEAD, "    Run `fakecli workflow show 1` first.", ""]))
    b = sd / "briefs" / "R1.md"
    b.write_text(f"Output: {sd}/briefs/R1-out.md\nRun `fakecli workflow show 1` first.\nRun `fakecli thread list --json`.\n")
    return b


def _one_line(err):
    lines = [ln for ln in err.splitlines() if "(#1610)" in ln]
    assert len(lines) == 1 and "`fakecli thread list --json`" in lines[0] and "workflow show" not in lines[0]


def test_spawn_brief_skips_copied_note(world, capsys, monkeypatch, which):
    from superlite.fleet import cli as fleet
    from superlite.fleet import io as fleet_io
    fleet.main(["on"])
    capsys.readouterr()
    monkeypatch.setattr(fleet, "_spawn", lambda *a, **k: {"id": "W1"})
    monkeypatch.setattr(fleet.ml, "gate", lambda *a, **k: None)
    monkeypatch.setattr(fleet_io, "send_brief", lambda *a, **k: None)
    b = _copied_note_brief(world.sd)
    assert fleet.main(["spawn", "--brief", str(b), "--role", "research", "--plan", str(world.sd)]) == 0
    _one_line(capsys.readouterr().err)


def test_send_brief_skips_copied_note(fleet_io_world, capsys, which):
    import json
    from helpers.fleet import io
    from unit.fleet_support import research
    research(fleet_io_world, fleet_io_world.proj.resolve() / ".superlite" / "briefs" / "R1-out.md")
    b = _copied_note_brief(fleet_io_world.sd)
    assert io.main(["send", "W1", "--brief", str(b)]) == 0
    _one_line(capsys.readouterr().err)
    assert json.loads((fleet_io_world.sd / "fleet.json").read_text())["workers"]["W1"]["role"] == "research"


# --- research_bash_read_1538 ----------------------------------------------------------------------------------------
# #1538: the researcher's Bash judge allows read-only gh, grep, git grep, find and git -C forms.

GH_VIEW = [
    "gh issue view 1538", "gh issue view 1538 --json title", "gh issue list --state open", "gh pr view 1538",
    "gh pr list", "gh pr diff 1538", "gh pr checks 1538", "gh run view 1538", "gh run list -L 5",
    "gh release view v1.0", "gh release list", "gh repo view", "gh search issues guard --repo o/r",
]


@pytest.mark.parametrize("command", GH_VIEW)
def test_gh_view_forms_pass(command):
    assert fleet_roles.research_bash_refusal(command) is None


@pytest.mark.parametrize("command", ["gh pr view 1 --web", "gh issue view 1 -w", "gh repo view --web=true",
                                     "gh issue view 1 -cw", "gh search issues x --web"])
def test_gh_web_refused(command):
    why = fleet_roles.research_bash_refusal(command)
    assert why is not None and why.startswith("gh opens a browser: ")


def test_gh_api_get_only():
    assert fleet_roles.research_bash_refusal("gh api repos/o/r/issues/1") is None
    assert fleet_roles.research_bash_refusal("gh api --method GET x") is None
    assert fleet_roles.research_bash_refusal("gh api -X GET x --jq .title") is None
    assert fleet_roles.research_bash_refusal("gh api -X POST repos/o/r/issues") == "gh api writes: gh api -X POST repos/o/r/issues"
    for command in ["gh api -XPOST x", "gh api --method=PATCH x", "gh api x -f a=b", "gh api x -Fa=b",
                    "gh api x --raw-field a=b", "gh api x --input f.json", "gh api graphql -f query=q",
                    "gh api x --field a=b", "gh api x -if a=b", "gh api x -X", "gh api x --method", "gh api x -iXPUT"]:
        why = fleet_roles.research_bash_refusal(command)
        assert why == "gh api writes: " + command, command


def test_grep_find_pass():
    for command in ["grep -rn foo skills", "git grep -n foo", "find skills -name '*.md'", "grep -rn x skills 2>/dev/null",
                    "find . -type f -print0", "grep -- -Q x"]:
        assert fleet_roles.research_bash_refusal(command) is None, command


FIND_ACTIONS = ["-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprint0", "-fprintf", "-fls"]


def test_write_options_refused():
    assert fleet_roles.research_bash_refusal("grep --filter=x foo .") == "grep option off the read-only list: grep --filter=x foo ."
    for command in ["grep --save-config", "grep --pager x .", "grep --view x .", "grep -Q x .", "grep -rQ x .",
                    "grep --query x .", "grep --filt=x foo ."]:
        assert fleet_roles.research_bash_refusal(command) == "grep option off the read-only list: " + command, command
    assert fleet_roles.research_bash_refusal("git grep -O foo") == "git grep option off the read-only list: git grep -O foo"
    for command in ["git grep -nO foo", "git grep --open-files-in-pager foo", "git grep --open foo"]:
        assert fleet_roles.research_bash_refusal(command) == "git grep option off the read-only list: " + command, command
    for action in FIND_ACTIONS:
        command = "find . -name x %s" % action
        assert fleet_roles.research_bash_refusal(command) == "find action off the read-only list: " + command, command
    assert (fleet_roles.research_bash_refusal("find . -name '*.py' -delete")
            == "find action off the read-only list: find . -name *.py -delete")
    assert fleet_roles.research_bash_refusal("find *") == "expands a value: find *"
    assert fleet_roles.research_bash_refusal("grep foo *") == "expands a value: grep foo *"


def test_git_dash_c():
    assert fleet_roles.research_bash_refusal("git -C /repo/x log -1") is None  # #1637 supersedes B492: -C takes one word and passes before a git read
    for command in ["git -C /tmp/x push", "git -C /tmp/x checkout main", "git -C", "git -C x grep foo"]:
        assert fleet_roles.research_bash_refusal(command) == "not on the allowlist: " + command, command


def test_unquoted_glob_refused():
    for command in ["find skills -name '*.md'", "grep -rn 'a*b' skills", "gh search issues 'a*'", "gh api 'repos/o/r?x=1'"]:
        assert fleet_roles.research_bash_refusal(command) is None, command
    for command in ["find skills -name *.md", "grep -rn foo *", "grep -rn foo -- *", "gh issue view *", "gh api repos/o/r?",
                    "find . -name [ab]"]:
        assert fleet_roles.research_bash_refusal(command) == "expands a value: " + command, command


def test_fleet_flags_gain_gh_only():
    tail = fleet_roles.research_tail()
    assert "Bash(gh issue view *)" in tail
    for rule in ["Bash(grep *)", "Bash(find *)", "Bash(gh api *)", "Bash(git -C *)", "Bash(git grep *)"]:
        assert rule not in tail
    assert set(fleet_roles.RESEARCH_READ) == {"Bash(gh api *)", "Bash(grep *)", "Bash(git grep *)", "Bash(find *)"}


def test_pipe_and_chain():
    assert fleet_roles.research_bash_refusal("grep -rn x skills | head") == "not on the allowlist: head"
    assert fleet_roles.research_bash_refusal("gh pr diff 1 | grep foo") is None
    assert fleet_roles.research_bash_refusal("git log -1 && find . -delete") == "find action off the read-only list: find . -delete"


def test_hook_message_names_the_read_forms():
    code, msg = fleet_roles.research_hook('{"agent_type": "superlite:researcher", "tool_name": "Bash", "tool_input": {"command": "touch x"}}')
    assert code == 2
    line = msg.splitlines()[1]
    assert "gh issue view, " in line and "gh api, grep, git grep, find" in line
    assert "git -C" not in line
    assert "gh api only as a GET" in line and "find without actions" in line


def test_git_grep_textconv_refused():
    for command in ["git grep --textconv foo", "git grep --text foo", "git grep --te foo", "git grep --textconv=x foo"]:
        assert fleet_roles.research_bash_refusal(command) == "git grep option off the read-only list: " + command, command
    assert fleet_roles.research_bash_refusal("git grep --no-textconv foo") is None


def test_git_grep_glob_after_dashdash():
    assert fleet_roles.research_bash_refusal("git grep needle -- '*.py'") is None
    assert fleet_roles.research_bash_refusal("git grep needle -- *.py") == "expands a value: git grep needle -- *.py"
    assert fleet_roles.research_bash_refusal("git log -- *.py") is None


def test_short_options_follow_flag_arity():
    for command in ["gh repo view --json owner -q.owner.login", "gh repo view --json owner -qw", "grep -eQ needle .",
                    "git grep -eO needle", "grep -m5Q needle ."]:
        assert fleet_roles.research_bash_refusal(command) is None, command
    for command in ["gh issue view 1 -wq x", "gh issue view 1 -cw", "grep -nQ x .", "grep -rQ x .", "git grep -nOx foo"]:
        assert fleet_roles.research_bash_refusal(command) is not None, command


# --- research_concerns_1385 -----------------------------------------------------------------------------------------

ADDED = "`concerns` holds each concern or unchecked claim, one line each; DONE_WITH_CONCERNS needs at least one."


def set_role(world, wid, role):
    p = world.sd / "fleet.json"
    d = json.loads(p.read_text())
    d["workers"][wid]["role"] = role
    p.write_text(json.dumps(d))


def finish(world, role, text):
    set_role(world, "W1", role)
    w = json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]
    w["task"] = "R1"
    return io._finish(world.sd, "W1", w, text, "transcript")


def reply(status, **extra):
    return f"Status: {status}\n```json\n" + json.dumps({"status": status, **extra}) + "\n```"


def test_research_contract():
    key = '"concerns": ["<one line per concern or unchecked claim>"], '
    assert fleet_report.WORK.count('"summary"') == 1
    want = fleet_report.WORK.replace('"summary"', key + '"summary"') + " " + ADDED
    assert fleet_report.RESEARCH_WORK == want
    assert fleet_report._brief_line("research", "/p/R1.md") == "Read /p/R1.md and do what it says. " + want


def test_other_roles_unchanged():
    work, not_run = fleet_report.WORK, fleet_report.NOT_RUN
    assert "concerns" not in work
    for role in ("implementer", "fixer", "writer"):
        assert fleet_report._brief_line(role, "/p/b.md") == f"Read /p/b.md and do what it says. {work}"
        assert io.report_contract({"role": role, "task": "T3"}) == work
    assert fleet_report._brief_line("package-reviewer", "/p/b.md") == f"Read /p/b.md and do what it says. {work} {not_run}"
    assert io.report_contract({"role": "package-reviewer"}) == f"{work} {not_run}"


def test_report_contract_research():
    assert io.report_contract({"role": "research", "task": "R1"}) == fleet_report.RESEARCH_WORK


@pytest.mark.parametrize("extra", [{}, {"concerns": []}])
def test_note_empty_concerns(fleet_io_world, capsys, extra):
    finish(fleet_io_world, "research", reply("DONE_WITH_CONCERNS", **extra))
    lines = capsys.readouterr().out.splitlines()
    at = next(i for i, x in enumerate(lines) if x.startswith("W1 R1 DONE_WITH_CONCERNS findings=0 "))
    assert lines[at + 1] == f"W1 R1 DONE_WITH_CONCERNS without concerns: read {fleet_io_world.sd}/fleet/reports/R1.md"


def test_no_note_with_concerns(fleet_io_world, capsys):
    finish(fleet_io_world, "research", reply("DONE_WITH_CONCERNS", concerns=["c1"]))
    out = capsys.readouterr().out
    assert " concerns=1 " in out and "without concerns" not in out


def assert_no_note(world, capsys, role, status):
    finish(world, role, reply(status))
    out = capsys.readouterr().out
    assert f"W1 R1 {status} " in out and "without concerns" not in out


def test_no_note_other_roles(fleet_io_world, capsys):
    assert_no_note(fleet_io_world, capsys, "implementer", "DONE_WITH_CONCERNS")


def test_no_note_done(fleet_io_world, capsys):
    assert_no_note(fleet_io_world, capsys, "research", "DONE")


# --- research_inproc_1538 -------------------------------------------------------------------------------------------
# #1538: research_inproc finds an in-process researcher's Output path from its own transcript.

def _user(text, as_blocks=False):
    content = [{"type": "text", "text": text}] if as_blocks else text
    return json.dumps({"type": "user", "message": {"role": "user", "content": content}})


def _setup(tmp_path, text, aid="a1", as_blocks=False, name=None):
    sub = tmp_path / "s1" / "subagents"
    sub.mkdir(parents=True, exist_ok=True)
    (sub / (name or f"agent-{aid}.jsonl")).write_text(_user(text, as_blocks) + "\n", encoding="utf-8")
    return {"transcript_path": str(tmp_path / "s1.jsonl"), "session_id": "s1", "agent_id": aid}


def test_output_in_prompt(tmp_path):
    assert research_inproc.inproc_output(_setup(tmp_path, "Task\nOutput: /tmp/out/R1.md\n")) == Path("/tmp/out/R1.md")


def test_brief_file_grants_nothing(tmp_path):
    brief = tmp_path / "R2.md"
    brief.write_text("Goal\nOutput: /x\n", encoding="utf-8")
    assert research_inproc.inproc_output(_setup(tmp_path, f"Read {brief}")) is None


def test_two_output_lines_none(tmp_path):
    assert research_inproc.inproc_output(_setup(tmp_path, "Output: /w/a.md\nOutput: /w/b.md")) is None


def test_two_same_output_lines(tmp_path):
    assert research_inproc.inproc_output(_setup(tmp_path, "Output: /w/a.md\nOutput: /w/a.md")) == Path("/w/a.md")


def test_output_path_with_spaces(tmp_path):
    assert research_inproc.inproc_output(_setup(tmp_path, "Output: /w/my dir/R1.md")) == Path("/w/my dir/R1.md")


def test_backticked_output(tmp_path):
    assert research_inproc.inproc_output(_setup(tmp_path, "Output: `/w/R1.md`")) == Path("/w/R1.md")


def test_content_as_text_blocks(tmp_path):
    assert research_inproc.inproc_output(_setup(tmp_path, "Output: /w/a.md", as_blocks=True)) == Path("/w/a.md")


def test_agent_transcript_path_itself(tmp_path):
    p = _setup(tmp_path, "Output: /w/a.md")
    p["transcript_path"] = str(tmp_path / "s1" / "subagents" / "agent-a1.jsonl")
    p["session_id"] = "other"
    assert research_inproc.inproc_output(p) == Path("/w/a.md")


def test_missing_transcript_none(tmp_path):
    assert research_inproc.inproc_output({"transcript_path": str(tmp_path / "s1.jsonl"), "session_id": "s1", "agent_id": "a3"}) is None


def test_bad_ids_none(tmp_path):
    p = _setup(tmp_path, "Output: /w/a.md")
    assert research_inproc.inproc_output({**p, "agent_id": "../a1"}) is None
    assert research_inproc.inproc_output({**p, "agent_id": "a/1"}) is None
    assert research_inproc.inproc_output({**p, "session_id": "../s1"}) is None


def test_relative_or_dotdot_output_none(tmp_path):
    assert research_inproc.inproc_output(_setup(tmp_path, "Output: out.md")) is None
    assert research_inproc.inproc_output(_setup(tmp_path, "Output: /a/../b.md")) is None


def test_dot_git_output_none(tmp_path):
    assert research_inproc.inproc_output(_setup(tmp_path, "Output: /w/.git/hooks/pre-commit")) is None


def test_first_user_line_only(tmp_path):
    p = _setup(tmp_path, "no output here")
    f = tmp_path / "s1" / "subagents" / "agent-a1.jsonl"
    f.write_text(f.read_text(encoding="utf-8") + _user("Output: /w/a.md") + "\n", encoding="utf-8")
    assert research_inproc.inproc_output(p) is None


def test_dotted_component_before_space_keeps_whole_path(tmp_path):
    assert research_inproc.inproc_output(_setup(tmp_path, "Output: /tmp/project.v2 notes/report.md")) == Path("/tmp/project.v2 notes/report.md")


def test_repeated_spaces_kept(tmp_path):
    assert research_inproc.inproc_output(_setup(tmp_path, "Output: /w/my  dir/R1.md")) == Path("/w/my  dir/R1.md")


def test_quoted_path_drops_trailing_prose(tmp_path):
    assert research_inproc.inproc_output(_setup(tmp_path, 'Output: "/w/R1.md" (write the report here)')) == Path("/w/R1.md")
    assert research_inproc.inproc_output(_setup(tmp_path, "Output: `/w/my  dir/R1.md`, then summarize")) == Path("/w/my  dir/R1.md")


def test_windows_native_paths():
    win = PureWindowsPath
    assert research_inproc._valid("C:\\w\\R1.md", win) == win("C:\\w\\R1.md")
    assert research_inproc._valid("\\\\host\\share\\R1.md", win) == win("\\\\host\\share\\R1.md")
    assert research_inproc._valid("C:\\w\\..\\R1.md", win) is None
    assert research_inproc._valid("C:\\w\\.git\\config", win) is None
    assert research_inproc._valid("C:\\w\\.GIT\\config", win) is None
    assert research_inproc._valid("w\\R1.md", win) is None


def test_dot_git_casefolded_on_posix():
    assert research_inproc._valid("/w/.GIT/hooks/pre-commit") is None
    assert research_inproc._valid("/w/.Git/config") is None


# --- research_local_reads_1158 --------------------------------------------------------------------------------------
# A research worker on this machine may name existing paths outside the project, read-only; the brief file stays checked (#1158).

TAIL_RESEARCH_LOCAL_READS = "a worker cannot read them: copy each file into"


def _ref(tmp_path):
    d = tmp_path / "x"; d.mkdir(); f = d / "ref.md"; f.write_text("r"); return f


def _brief_research_local_reads(world, text):
    b = world.sd / "briefs" / "R.md"; b.parent.mkdir(exist_ok=True); b.write_text(text); return b


def test_local_research_may_name_outside_path(fleet_io_world, tmp_path):
    f = _ref(tmp_path); b = _brief_research_local_reads(fleet_io_world, f"Read {f}.\n")
    assert io.brief_refusal(fleet_io_world.sd, b, "research", local=True) is None
    for why in (io.brief_refusal(fleet_io_world.sd, b, "research"), io.brief_refusal(fleet_io_world.sd, b, "implementer", local=True)):
        assert why is not None and f"{f}; {TAIL_RESEARCH_LOCAL_READS}" in why
    assert io.brief_reads(fleet_io_world.sd, b) == [str(f)]


def test_local_research_brief_file_outside_still_refused(fleet_io_world, tmp_path):
    b = tmp_path / "b.md"; b.write_text("Answer.\n")
    why = io.brief_refusal(fleet_io_world.sd, b, "research", local=True)
    assert why is not None and why.startswith(f"error: brief {b.resolve()} is outside the project")


def test_brief_reads_adds_constraint_paths(fleet_io_world, tmp_path):
    f = _ref(tmp_path); g = tmp_path / "x" / "spec.md"; g.write_text("s")
    plan = make_plan(fleet_io_world.proj, [{"id": "T1", "owns": "src/a.py"}], header=f"\nGlobal constraints:\n- The spec is {g}.\n", name="cplan.md")
    b = _brief_research_local_reads(fleet_io_world, f"Read {f}.\n")
    assert io.brief_reads(fleet_io_world.sd, b, plan=plan) == [str(f), str(g)]


def _setw(world, **kw):
    p = world.sd / "fleet.json"; data = json.loads(p.read_text()); data["workers"]["W1"].update(kw); p.write_text(json.dumps(data))


def test_send_research_local_passes_remote_refused(fleet_io_world, capsys, tmp_path, monkeypatch):
    f = _ref(tmp_path); b = _brief_research_local_reads(fleet_io_world, f"Read {f}.\n")
    seen = []
    monkeypatch.setattr(io, "send_brief", lambda sd, wid, brief, *a, **k: seen.append(wid))
    _setw(fleet_io_world, role="research")
    assert io.main(["send", "W1", "--brief", str(b)]) == 0 and seen == ["W1"]
    seen.clear(); _setw(fleet_io_world, machine="mxn")
    assert io.main(["send", "W1", "--brief", str(b)]) == 2
    assert f"{f}; {TAIL_RESEARCH_LOCAL_READS}" in capsys.readouterr().err and seen == []


# --- research_output_web_1252 ---------------------------------------------------------------------------------------
# #1252: a fleet research worker may write its brief's Output: file and, with --web, use WebSearch and WebFetch.

GATED = ["Edit", "Write", "NotebookEdit", "WebSearch", "WebFetch"]
HEAD_RESEARCH_OUTPUT_WEB = ["--permission-mode", "dontAsk", "--allowedTools", "Read", "Grep", "Glob"]
LINE1 = ("Blocked: NotebookEdit is refused for the researcher outside a fleet research worker "
         "(hooks/researcher-bash, #1252): %s.")
LINE2 = ("Only NotebookEdit is refused: the researcher may still write its brief's `Output:` file "
         "and use WebSearch and WebFetch.")
LINE3 = "A refused call is an answer: say what you could not do and never retry it another way."


def deny():
    return ["--disallowedTools", "AskUserQuestion", *fleet_roles.GIT_DENY, *fleet_roles.RESEARCH_DENY]


def payload_research_output_web(tool, agent="superlite:researcher", **tool_input):
    return json.dumps({"agent_type": agent, "tool_name": tool, "tool_input": tool_input})


def test_research_tail_output_allows_one_file():
    out = "/p/out.md"
    assert fleet_roles.research_tail(out) == [*HEAD_RESEARCH_OUTPUT_WEB, *fleet_roles.RESEARCH_BASH, "Edit(/" + Path(out).as_posix() + ")",
                                     *deny(), "NotebookEdit", "WebSearch", "WebFetch"]
    assert fleet_roles.research_tail(out)[len(HEAD_RESEARCH_OUTPUT_WEB) + len(fleet_roles.RESEARCH_BASH)] == "Edit(//p/out.md)"


def test_research_tail_default_is_research_tail():
    assert fleet_roles.research_tail() == fleet_roles.RESEARCH_TAIL
    assert fleet_roles.RESEARCH_TAIL[-5:] == GATED


def test_research_tail_web_allows_both():
    assert fleet_roles.research_tail(web=True) == [*HEAD_RESEARCH_OUTPUT_WEB, *fleet_roles.RESEARCH_BASH, "WebSearch", "WebFetch",
                                          *deny(), "Edit", "Write", "NotebookEdit"]
    both = fleet_roles.research_tail("/p/out.md", True)
    allowed = both[:both.index("--disallowedTools")]
    assert allowed[-3:] == ["Edit(//p/out.md)", "WebSearch", "WebFetch"]
    assert both == [*allowed, *deny(), "NotebookEdit"]


def test_launch_research_output_web():
    assert fleet_roles.launch("research", None, {}, output="/p/out.md", web=True)["argv"] == (
        ["--agent", "superlite:researcher", "--model", "sonnet", "--effort", "low"] + fleet_roles.research_tail("/p/out.md", True))
    argv = fleet_roles.launch("research", "opus", {}, output="/p/o.md")["argv"]
    tail = fleet_roles.research_tail("/p/o.md")
    assert argv[-len(tail):] == tail


@pytest.mark.parametrize("role,output", [("implementer", None), ("fixer", None), ("writer", "/p/o.md"),
                                         ("checker", None), ("package-reviewer", None)])
def test_launch_web_other_roles_raise(role, output):
    with pytest.raises(ValueError, match="--web works for the research role only"):
        fleet_roles.launch(role, None, {}, output=output, web=True)


def test_launch_writer_unchanged():
    assert fleet_roles.launch("writer", None, {}, output="/p/o.md")["argv"] == [
        "--agent", "superlite:writer", "--model", "sonnet", "--effort", "medium", "--permission-mode", "default",
        "--allowedTools", "Edit(//p/o.md)", "--disallowedTools", "AskUserQuestion", "Bash", "NotebookEdit"]


def test_research_hook_notebook_refused_in_process():
    text = payload_research_output_web("NotebookEdit", file_path="/p/x")
    for env in ({}, {"SUPERLITE_FLEET_ROLE": "implementer"}):
        code, msg = fleet_roles.research_hook(text, env)
        assert code == 2
        assert msg.splitlines() == [LINE1 % "NotebookEdit", LINE2, LINE3]
    assert fleet_roles.research_hook(text, {"SUPERLITE_FLEET_ROLE": "research"}) == (0, "")


@pytest.mark.parametrize("tool", ["WebSearch", "WebFetch"])
def test_research_hook_web_passes_in_process(tool):
    assert fleet_roles.research_hook(payload_research_output_web(tool, query="x"), {}) == (0, "")


@pytest.mark.parametrize("tool", ["Write", "Edit"])
def test_research_hook_write_needs_output(tool):
    code, msg = fleet_roles.research_hook(payload_research_output_web(tool, file_path="/p/x"), {})
    assert code == 2
    assert msg.splitlines()[0] == ("Blocked: the researcher writes only its brief's `Output:` file "
                                   "(hooks/researcher-bash, #1538): %s /p/x." % tool)
    assert "no `Output:` line" in msg.splitlines()[1]
    assert msg.splitlines()[2] == LINE3
    assert fleet_roles.research_hook(payload_research_output_web(tool, file_path="/p/x"), {"SUPERLITE_FLEET_ROLE": "research"}) == (0, "")


@pytest.mark.parametrize("tool", GATED)
def test_research_hook_fleet_research_worker_passes(tool, monkeypatch):
    monkeypatch.setenv("SUPERLITE_FLEET_ROLE", "research")
    assert fleet_roles.research_hook(payload_research_output_web(tool)) == (0, "")
    monkeypatch.delenv("SUPERLITE_FLEET_ROLE")
    assert fleet_roles.research_hook(payload_research_output_web(tool))[0] == (2 if tool in ("Write", "Edit", "NotebookEdit") else 0)


def test_research_hook_other_agents_and_tools_pass():
    assert fleet_roles.research_hook(payload_research_output_web("Write", agent="superlite:implementer"), {}) == (0, "")
    assert fleet_roles.research_hook(payload_research_output_web("Read"), {}) == (0, "")


def test_research_hook_bash_ignores_env():
    env = {"SUPERLITE_FLEET_ROLE": "research"}
    assert fleet_roles.research_hook(payload_research_output_web("Bash", command="rm -rf x"), env)[0] == 2
    for e in ({}, env):
        assert fleet_roles.research_hook(payload_research_output_web("Bash", command="git log -1"), e) == (0, "")


def test_skills_read_with_output_rule():
    argv = fleet_roles.skills_read(fleet_roles.launch("research", None, {}, output="/p/o.md")["argv"], "/plug/skills")
    i = argv.index("Edit(//p/o.md)")
    assert argv[i + 1:i + 3] == ["Read(//plug/skills/**)", "--disallowedTools"]
    assert argv.count("--allowedTools") == 1


def test_agent_file_tools_and_text():
    _, front, body = (ROOT_RESEARCH_BASH / "agents" / "researcher.md").read_text(encoding="utf-8").split("---", 2)
    assert "tools: Read, Grep, Glob, Bash, Write, Edit, WebSearch, WebFetch\n" in front
    for s in ("Output:", "--web", "at most 300 words"):
        assert s in body, s


# --- research_reads_1089 --------------------------------------------------------------------------------------------
# Standing-note copies: a missing path is text; the lead brief lists the outside paths research may read (#1089).

def test_missing_path_is_neither_copied_nor_named(w):
    note, lines = backlog_brief.note_refs("Deploy to ~/app and ~/app/data.db on the host.", w.wt)
    assert note == "Deploy to ~/app and ~/app/data.db on the host." and lines == []


def test_copied_and_capped_paths_are_listed_for_research(w, monkeypatch):
    monkeypatch.setattr(backlog_brief, "REF_CAP", (10, 5000))
    text = f"Read {w.other}/docs/spec.md and {w.other}/README.md; all of {w.tmp}; write {w.other}/new.md."
    _, lines = backlog_brief.note_refs(text, w.wt)
    assert lines == [backlog_brief.REF_COPIED.format(n=1, ref=w.ref),
                     backlog_brief.REF_SKIPPED.format(items=f"{w.other}/README.md (over the copy cap); {w.tmp} (holds the worktree)"),
                     backlog_brief.REF_READ.format(items=f"{w.other}/docs/spec.md; {w.other}/README.md")]


def test_research_reads_parses_the_line(w):
    (w.wt / ".superlite" / "briefs").mkdir(parents=True)
    (w.wt / ".superlite" / "briefs" / "lead.md").write_text("head\n" + backlog_brief.REF_READ.format(items="~/github/other; /opt/x") + "\ntail\n")
    assert backlog_brief.research_reads(w.wt / ".superlite") == [f"{w.home}/github/other", "/opt/x"]


def test_research_reads_without_a_lead_brief_is_empty(tmp_path):
    assert backlog_brief.research_reads(tmp_path) == []


def test_lead_brief_lists_the_note_paths_for_research(w):
    t = backlog_brief.lead_brief(B, {**CTX, "note": f"Reference: {w.other}", "worktree": str(w.wt)})
    (w.wt / ".superlite" / "briefs" / "lead.md").write_text(t)
    assert backlog_brief.research_reads(w.wt / ".superlite") == [str(w.other)]
    assert backlog_brief.REF_READ.split("{items}")[0] in t and "--machine local" not in backlog_brief.REF_READ and "(#1089, #1132)" in backlog_brief.REF_READ


def test_research_reads_parses_the_pre_1132_line(w):
    (w.wt / ".superlite" / "briefs").mkdir(parents=True)
    (w.wt / ".superlite" / "briefs" / "lead.md").write_text("head\n" + backlog_brief.REF_READ_1089.format(items="~/github/other; /opt/x") + "\ntail\n")
    assert backlog_brief.research_reads(w.wt / ".superlite") == [f"{w.home}/github/other", "/opt/x"]
    assert "--machine local" in backlog_brief.REF_READ_1089


def test_research_reads_first_line_wins(w):
    (w.wt / ".superlite" / "briefs").mkdir(parents=True)
    rows = [backlog_brief.REF_READ.format(items="/opt/new"), backlog_brief.REF_READ_1089.format(items="/opt/old")]
    (w.wt / ".superlite" / "briefs" / "lead.md").write_text("\n".join(rows) + "\n")
    assert backlog_brief.research_reads(w.wt / ".superlite") == ["/opt/new"]


def test_start_rewrites_a_stale_lead_brief(w, monkeypatch):
    briefs = w.wt / ".superlite" / "briefs"; briefs.mkdir(parents=True)
    (briefs / "lead.md").write_text(f"{backlog_brief.NOTE_HEAD}\n    Reference: {w.other}/docs/spec.md\n")
    monkeypatch.setattr(backlog_brief, "STANDING", {"note": f"Reference: {w.other}/docs/spec.md", "owned": {}})
    sd = w.tmp / "sd"; sd.mkdir()
    backlog_run._write_brief(sd, {"repo": "o/r"}, {**B, "state": "planned"}, w.wt, "b1", {"lead": {"text": "default"}}, "single", ([], 0))
    assert findings.standing_note(w.wt / ".superlite") == [backlog_brief.NOTE_HEAD, f"    Reference: {w.ref}/github/other/docs/spec.md"]


def test_write_brief_carries_the_package_review_mode_of_the_batch_config(w, monkeypatch):
    monkeypatch.setattr(backlog_brief, "STANDING", {"owned": {}})
    sd = w.tmp / "sd"; sd.mkdir()
    for lead, want in (({"text": "default"}, False), ({"text": "default", "package_reviews": "selective"}, True)):
        brief = backlog_run._write_brief(sd, {"repo": "o/r"}, {**B, "state": "planned"}, w.wt, "b1", {"lead": lead}, "single", ([], 0))
        assert (backlog_brief.PKG_SELECTIVE in brief.read_text(encoding="utf-8")) is want


# --- research_rule_1538 ---------------------------------------------------------------------------------------------
# #1538: the research rule sits in four skill files.

SK = ROOT_RESEARCH_BASH / "skills"
RULE = ("A broad or noisy research sweep or finding check (many files, a tree-wide or multi-pass search, web pages) goes to a research agent with a pointed brief (fleet on: `sl fleet spawn --role research`, `--web` for web pages; off: `superlite:researcher`; Explore only before a human orchestrator approves the plan); keep only its conclusions and its evidence (file:line, or URL and section). Read a few known files yourself.")


def _read(rel):
    return (SK / rel).read_text(encoding="utf-8")


def test_rule_in_sdd():
    text = _read("subagent-driven-development/SKILL.md")
    assert RULE in text.split("## Coordinator batching", 1)[1].split("\n## ", 1)[0]


def test_rule_in_using_superlite():
    text = _read("using-superlite/SKILL.md")
    for s in ("sweeps (2+ Greps too), noisy reads", "superlite:researcher", "--role research", "file:line"):
        assert s in text
    assert "more than 3" not in text  # #1948: sweep and noise guidance, no fixed source count
    assert ("Coordinator: sweeps (2+ Greps too), noisy reads: `superlite:researcher`, not `general-purpose` (fleet `--role research`); few known files: read yourself; cite file:line or URL+section.") in text
    assert "**" not in text
    assert len(text) < 1500


def test_rule_in_split_and_fixing():
    for rel, line in (("writing-plans/split.md", "Check each finding"), ("subagent-driven-development/fixing.md", "Check each sol finding")):
        hit = [ln for ln in _read(rel).splitlines() if line in ln]
        assert hit and "Coordinator batching" in hit[0], rel


def test_cut_red_flag_rules_live_elsewhere():
    """The four red-flag rows cut from SDD: each rule keeps a home."""
    sdd = _read("subagent-driven-development/SKILL.md")
    step2 = next(ln for ln in sdd.splitlines() if ln.startswith("2. Per line:"))
    assert "then do this task:" in step2 and "never paste the prime" in step2  # #1962: no READY turn
    assert "never offers a busy agent" in step2
    step4 = next(ln for ln in sdd.splitlines() if ln.startswith("4. Record DONE tasks"))
    assert "commit_task T3 T5 --plan $PLAN --dispatch" in step4
    for rel in ("agents/implementer.md", "agents/fixer-opus.md"):
        assert "by PID" in (ROOT_RESEARCH_BASH / rel).read_text(encoding="utf-8"), rel
    assert "Kill processes by PID only" in (ROOT_RESEARCH_BASH / "src/superlite/workflow/build_prime.py").read_text(encoding="utf-8")  # moved there (W3.9)


def test_feature_and_refactor_read_step_names_researcher():
    for rel in ("commands/feature.md", "commands/refactor.md"):
        line = next(ln for ln in (ROOT_RESEARCH_BASH / rel).read_text(encoding="utf-8").splitlines() if ln.startswith("- Read before designing:"))
        for s in ("a broad sweep (many files, a search across a tree, a search over many files that needs a second pass, Grep included) or a noisy read", "`superlite:researcher`", "never `general-purpose`", "--role research", "file:line",
                  "read a few known files yourself"):
            assert s in line, (rel, s)


# --- research_run_steps_1677 ----------------------------------------------------------------------------------------
# #1677: the research brief check finds prose run steps of interpreters and build or test tools and names who can run them.

TAIL_RESEARCH_RUN_STEPS = ("; a fleet research worker runs only git and gh reads, ls, cd and xcrun simctl list and searches with its Grep and Glob tools, "
        "so run them yourself, or spawn an implementer to run them (`sl fleet spawn --role implementer --brief <file>`; its brief names "
        "the output file), and put their output, or a file holding it, into the research brief (#1610)")
HEAD_RESEARCH_RUN_STEPS = "warning: the brief asks for commands a research worker cannot run: "
W43 = ("- A starter scanner is at /tmp/t3-subagents/ctxscan.py (`python3 ctxscan.py <files>`). Fix its category rules where they misfile; it is a sketch.\n"
       "- Tool-result characters in main by category: council round or findings files, plan-phase source reads, skill or template reads "
       "(SKILL.md, references/), orientation notes (max-core AGENTS.md, TOOLS.md, environment, workflow, stacks), web, ssh, git/gh, sl output, other.\n")


@pytest.fixture
def on_path(monkeypatch):
    monkeypatch.setattr(fleet_roles.shutil, "which", lambda n, *a, **k: "/usr/bin/" + n if n in {"python3", "ssh", "git", "ls"} else None)


@pytest.mark.parametrize("text,cmds", [
    ("Run python3 ctxscan.py on the transcript files and report the numbers.", ["python3 ctxscan.py"]),
    ("Measure the context with python3 ctxscan.py <files>.", ["python3 ctxscan.py <files>"]),
    ("Run pytest on tests/scripts and report failures.", ["pytest"]),
    ("Run pytest -q tests/scripts/test_x.py.", ["pytest -q tests/scripts/test_x.py"]),
    ("Run make test, then read the log.", ["make test"]),
    ("Run node bench.js and record the time.", ["node bench.js"]),
    ("Run bash script.sh.", ["bash script.sh"]),
    ("Execute python3 -m pytest -x.", ["python3 -m pytest -x"]),
    ("Invoke cargo test --release once.", ["cargo test --release"]),
    ("Then sh scripts/count.sh <dir> gives the totals.", ["sh scripts/count.sh <dir>"]),
    ("Run the pytest suite.", ["pytest"]),
])
def test_prose_run_steps(no_path, text, cmds):
    assert fleet_roles.brief_commands(text) == cmds


@pytest.mark.parametrize("text", [
    "The python3 interpreter and pytest are installed.",
    "Count the make targets and the node modules.",
    "Do not run pytest.",
    "Never run node bench.js.",
    "Do not run python3 x.py.",
    "The pytest run failed in CI.",
    "Read ctxscan.py and explain its python3 rules.",
    "Run each node of the graph once.",
])
def test_tool_nouns_are_not_commands(no_path, text):
    assert fleet_roles.brief_commands(text) == []


def test_w43_brief_warns_on_the_script_only(on_path):
    assert fleet_roles.brief_warnings(W43, "research", False) == [HEAD_RESEARCH_RUN_STEPS + "`python3 ctxscan.py <files>` (not on the allowlist)" + TAIL_RESEARCH_RUN_STEPS]


def test_prose_warning_names_the_implementer(no_path):
    got = fleet_roles.brief_warnings("Run python3 ctxscan.py on the files.", "research", False)
    assert got == [HEAD_RESEARCH_RUN_STEPS + "`python3 ctxscan.py` (not on the allowlist)" + TAIL_RESEARCH_RUN_STEPS]


def _best(fn, arg):
    best = None
    for _ in range(3):
        t0 = time.perf_counter()
        fn(arg)
        d = time.perf_counter() - t0
        best = d if best is None else min(best, d)
    return best


@pytest.mark.parametrize("unit,role", [
    ("Run python3 -m x.py --a <b> ./c with node d.js then ", "research"),
    ("Kinds: web, ssh, git/gh; run ssh mac2 and the ssh output.\n", "checker"),
])
def test_scans_are_linear(no_path, unit, role):
    fn = lambda t: fleet_roles.brief_warnings(t, role, True)  # noqa: E731
    t1, t2 = _best(fn, unit * 5000 + "\n"), _best(fn, unit * 10000 + "\n")
    assert t2 < 3 * t1 + 0.05 and t2 < 10.0, (t1, t2)


@pytest.mark.parametrize("text", ["Run node health checks.", "Run go fast."])
def test_ambiguous_runner_alone_is_a_noun(no_path, text):
    assert fleet_roles.brief_commands(text) == []


def test_w43_brief_warns_without_python3_on_path(no_path):
    assert fleet_roles.brief_warnings(W43, "research", False) == [HEAD_RESEARCH_RUN_STEPS + "`python3 ctxscan.py <files>` (not on the allowlist)" + TAIL_RESEARCH_RUN_STEPS]


def test_path_argument_counts_mid_clause(no_path):
    assert fleet_roles.brief_commands("Run pytest -q tests/a.py and report.") == ["pytest -q tests/a.py"]


def test_brief_check_cli_warns_on_prose_run_and_not_on_ssh_noun(world, capsys, no_path):
    from superlite.fleet import cli as fleet
    (world.sd / "briefs").mkdir(exist_ok=True)
    b = world.sd / "briefs" / "R1.md"
    b.write_text(f"Output: {world.sd}/briefs/R1-out.md\nRun python3 ctxscan.py on the transcripts.\nCount tool output by kind (web, ssh, git/gh).\n")
    assert fleet.main(["brief", "check", str(b), "--role", "research", "--plan", str(world.sd)]) == 0
    err = capsys.readouterr().err
    assert "(#1610)" in err and "`python3 ctxscan.py`" in err and "--role implementer" in err and "(#1385)" not in err


@pytest.mark.parametrize("text,cmds", [
    ("Measure with node --no-warnings bench.js.", ["node --no-warnings bench.js"]),
    ("Measure with node\tbench.js.", ["node bench.js"]),
    ("Then bun  run.ts gives the totals.", ["bun run.ts"]),
    ("Then deno --quiet main.ts gives the totals.", ["deno --quiet main.ts"]),
    ("Run node `bench.js` and record the time.", ["node bench.js"]),
    ("Run the command python3 ctxscan.py.", ["python3 ctxscan.py"]),
])
def test_interpreter_options_tabs_and_spans(no_path, text, cmds):
    assert fleet_roles.brief_commands(text) == cmds


@pytest.mark.parametrize("text", [
    "Do not run the command python3 ctxscan.py.",
    "Never execute the script python3 ctxscan.py.",
    "Read `bench.js` and explain it.",
])
def test_negated_or_standalone_file_is_quiet(no_path, text):
    assert fleet_roles.brief_commands(text) == []


def test_option_values_naming_the_interpreter_scale_linearly(no_path):
    fn = fleet_roles.brief_commands
    unit = "python3 " + "--tag=python3 " * 8
    t1, t2 = _best(fn, unit * 300 + "stop"), _best(fn, unit * 600 + "stop")
    assert t2 < 3 * t1 + 0.05, (t1, t2)
    fn2 = lambda n: fleet_roles.brief_commands("python3 " + "--tag=python3 " * n + "stop")  # noqa: E731
    u1, u2 = _best(fn2, 1000), _best(fn2, 2000)
    assert u2 < 3 * u1 + 0.05, (u1, u2)


def test_ssh_output_span_is_no_command_with_ssh_on_path(on_path):
    assert fleet_roles.brief_warnings("The `ssh output` category grew.", "research", False) == []
    assert any(w.startswith(HEAD_RESEARCH_RUN_STEPS + "`ssh mxn uptime`") for w in fleet_roles.brief_warnings("Run `ssh mxn uptime`.", "research", False))
