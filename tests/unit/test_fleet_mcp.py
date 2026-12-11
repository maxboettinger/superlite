"""MCP servers, agent tool lists and skill reads of fleet agents."""
from __future__ import annotations

import json
import os
import pytest
import sys
import time
from pathlib import Path

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from helpers import SCRIPTS
from helpers.fleet import fleet, REAL, world

from unit.fleet_support import git, repos

from superlite.fleet import cli as fleet_cli, mcp as fleet_mcp, roles as fleet_roles, mcp_check
from superlite.workflow import previews as workflow_previews


# --- agent_mcp_tools ------------------------------------------------------------------------------------------------
# Implementer, fixer and package-reviewer agents inherit the session's MCP tools (S1 spike, #98).

ROOT = Path(__file__).resolve().parents[2]
AGENTS = ["implementer", "implementer-haiku", "implementer-opus", "fixer-sonnet", "fixer-sonnet-high", "fixer-opus", "package-reviewer",
          "checker"]
DISALLOWED = ("disallowedTools: Agent, Task, Workflow, AskUserQuestion, SendMessage, EnterWorktree, ExitWorktree, "
              "EnterPlanMode, ExitPlanMode, CronCreate, CronDelete, ScheduleWakeup, RemoteTrigger, PushNotification, "
              "TaskCreate, TaskUpdate, TaskStop, mcp__t3-code__delegate_task, mcp__t3-code__t3_thread_launch, "
              "mcp__t3-code__create_threads, mcp__t3-code__t3_thread_send, mcp__t3-code__t3_thread_send_attachments, "
              "mcp__t3-code__pull_request_merge, mcp__t3-code__watch_pull_request, Artifact, ArtifactComments, ArtifactData")


def frontmatter(name):
    lines = (ROOT / "agents" / f"{name}.md").read_text(encoding="utf-8").splitlines()
    assert lines[0] == "---"
    return lines[1:lines.index("---", 1)]


def test_agents_admit_mcp_tools():
    """No `tools:` allow-list (it hides every MCP tool); the exact deny-list instead; final-reviewer stays read-only."""
    for name in AGENTS:
        fm = frontmatter(name)
        assert not any(line.startswith("tools:") for line in fm), name
        assert fm.count(DISALLOWED) == 1, name
    assert "tools: Read, Grep, Glob" in frontmatter("final-reviewer")


def test_agents_deny_lean_artifact_tools():
    """In-process subagents drop the Artifact schemas fleet workers already deny through LEAN_DENY (#1680)."""
    names = [t.strip() for t in DISALLOWED.split(":", 1)[1].split(",")]
    artifact = tuple(n for n in fleet_cli.LEAN_DENY if n.startswith("Artifact"))
    assert artifact == ("Artifact", "ArtifactComments", "ArtifactData")
    assert [n for n in artifact if n not in names] == []


def test_agents_never_get_agent_tool():
    """No agent file admits `Agent`: either no allow-list entry for it or it is on the deny-list."""
    for path in sorted((ROOT / "agents").glob("*.md")):
        fm = frontmatter(path.stem)
        allow = [line.split(":", 1)[1] for line in fm if line.startswith("tools:")]
        deny = [line.split(":", 1)[1] for line in fm if line.startswith("disallowedTools:")]
        for line in allow:
            assert "Agent" not in [t.strip() for t in line.split(",")], path.name
        if not allow:
            assert deny and "Agent" in [t.strip() for t in deny[0].split(",")], path.name


def test_plans_may_name_mcp_checks():
    """writing-plans: an MCP-only check is a task step only when the project configures that server."""
    t = (ROOT / "skills/writing-plans/probe-plan.md").read_text(encoding="utf-8")
    line = next((x for x in t.splitlines() if "RenderPreview" in x), "")
    assert "MCP-only check" in line and "task step" in line and "needs that MCP server" in line
    assert "coordinator's step" in line


def test_sdd_names_inherited_mcp_tools():
    """subagent-driven-development: agents inherit the session's MCP tools; approve project servers before dispatch."""
    t = (ROOT / "skills/subagent-driven-development/SKILL.md").read_text(encoding="utf-8")
    line = next((x for x in t.splitlines() if "inherit the session's MCP tools" in x), "")
    assert "approved before dispatch" in line and "background agents" in line


# --- fleet_mcp_576 --------------------------------------------------------------------------------------------------
# fleet_mcp: servers a fleet worker keeps and the generated config (#576).

DOCS = {"command": "npx", "args": ["-y", "docs-mcp"]}


@pytest.fixture
def private_home(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERLITE_USER_TEST_CMD", str(tmp_path / "no-user-cfg.json"))


def project(tmp_path, cfg=None, mcp=None):
    p = tmp_path / "proj"
    (p / ".superlite").mkdir(parents=True)
    if cfg is not None:
        (p / ".superlite" / "test-cmd.json").write_text(json.dumps(cfg))
    if mcp is not None:
        (p / ".mcp.json").write_text(mcp if isinstance(mcp, str) else json.dumps(mcp))
    return p


@pytest.mark.usefixtures("private_home")
def test_research_gets_nothing(tmp_path):
    p = project(tmp_path, {"test": "pytest", "mcp": ["docs"]}, {"mcpServers": {"docs": DOCS}})
    assert fleet_mcp.servers("research", p, tmp_path / "j.json") == ({}, [])


@pytest.mark.usefixtures("private_home")
def test_named_server_from_project_file(tmp_path):
    p = project(tmp_path, {"test": "pytest", "mcp": ["docs"]}, {"mcpServers": {"docs": DOCS, "other": {"command": "x"}}})
    assert fleet_mcp.servers("implementer", p, tmp_path / "j.json") == ({"docs": DOCS}, [])


@pytest.mark.usefixtures("private_home")
@pytest.mark.skipif(sys.platform != "darwin", reason="xcode default is macOS only")
def test_xcode_default(tmp_path):
    p = project(tmp_path)
    (p / "App.xcodeproj").mkdir()
    assert fleet_mcp.servers("fixer", p, tmp_path / "missing.json") == (
        {"xcode": {"type": "stdio", "command": "xcrun", "args": ["mcpbridge"]}}, [])


@pytest.mark.usefixtures("private_home")
def test_no_default_off_macos(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    p = project(tmp_path)
    (p / "App.xcodeproj").mkdir()
    assert fleet_mcp.servers("fixer", p, None) == ({}, [])


@pytest.mark.usefixtures("private_home")
def test_local_scope_beats_project_file(tmp_path):
    p = project(tmp_path, {"test": "t", "mcp": ["docs"]}, {"mcpServers": {"docs": {"command": "proj"}}})
    j = tmp_path / "j.json"
    j.write_text(json.dumps({"projects": {str(p.resolve()): {"mcpServers": {"docs": {"command": "local"}}}}}))
    assert fleet_mcp.servers("implementer", p, j) == ({"docs": {"command": "local"}}, [])


@pytest.mark.usefixtures("private_home")
def test_user_scope_used_last(tmp_path):
    p = project(tmp_path, {"test": "t", "mcp": ["docs"]})
    j = tmp_path / "j.json"
    j.write_text(json.dumps({"mcpServers": {"docs": DOCS}}))
    assert fleet_mcp.servers("package-reviewer", p, j) == ({"docs": DOCS}, [])


@pytest.mark.usefixtures("private_home")
def test_malformed_files_count_as_empty(tmp_path):
    p = project(tmp_path, {"test": "t", "mcp": ["docs"]}, "{not json")
    j = tmp_path / "j.json"
    j.write_text("[]")
    got, notes = fleet_mcp.servers("implementer", p, j)
    assert got == {} and len(notes) == 1 and notes[0].startswith("mcp: docs left out: no definition")


@pytest.mark.usefixtures("private_home")
def test_unknown_name_note(tmp_path):
    p = project(tmp_path, {"test": "t", "mcp": ["nope"]})
    j = tmp_path / "j.json"
    assert fleet_mcp.servers("implementer", p, j) == (
        {}, [f"mcp: nope left out: no definition in {p}/.mcp.json, {j} or the built-in list"])


@pytest.mark.usefixtures("private_home")
@pytest.mark.skipif(sys.platform != "darwin", reason="xcode default is macOS only")
def test_bad_mcp_value_falls_back(tmp_path, capsys):
    p = project(tmp_path, {"test": "t", "mcp": "xcode"})
    (p / "App.xcodeproj").mkdir()
    got, notes = fleet_mcp.servers("implementer", p, None)
    assert list(got) == ["xcode"] and notes == []
    assert fleet_mcp.BAD_MCP in capsys.readouterr().err


@pytest.mark.usefixtures("private_home")
def test_empty_list_turns_default_off(tmp_path):
    p = project(tmp_path, {"test": "t", "mcp": []})
    (p / "App.xcodeproj").mkdir()
    assert fleet_mcp.servers("implementer", p, None) == ({}, [])


@pytest.mark.usefixtures("private_home")
def test_write_config_is_content_addressed(tmp_path):
    a = fleet_mcp.write_config(tmp_path, {"docs": DOCS})
    assert a.parent == tmp_path / "fleet" and a.name.startswith("mcp-") and a.suffix == ".json"
    assert len(a.stem) == len("mcp-") + 10
    assert json.loads(a.read_text()) == {"mcpServers": {"docs": DOCS}}
    assert fleet_mcp.write_config(tmp_path, {"docs": DOCS}) == a
    assert fleet_mcp.write_config(tmp_path, {"docs": {"command": "x"}}) != a
    assert fleet_mcp.write_config(tmp_path, {}) is None


@pytest.mark.usefixtures("private_home")
def test_deny_and_note():
    assert fleet_mcp.deny(["docs", "xcode"]) == ["mcp__xcode__XcodeOpenWorkspace", "mcp__xcode__XcodeCloseWorkspace"]
    assert fleet_mcp.deny(["docs"]) == []
    assert fleet_mcp.usage_note(["xcode"]) == fleet_mcp.XCODE_NOTE
    assert fleet_mcp.usage_note(["docs"]) == ""
    assert not any(c in fleet_mcp.XCODE_NOTE for c in "`'\"$!#\n")


@pytest.mark.usefixtures("private_home")
def test_write_config_replaces_atomically(tmp_path, monkeypatch):
    calls = []
    real = fleet_mcp.os.replace
    monkeypatch.setattr(fleet_mcp.os, "replace", lambda a, b: (calls.append(b), real(a, b))[1])
    a = fleet_mcp.write_config(tmp_path, {"docs": DOCS})
    assert calls == [a] and sorted(q.name for q in a.parent.iterdir()) == [a.name]


@pytest.mark.usefixtures("private_home")
def test_write_config_takes_servers_keyword(tmp_path):
    assert fleet_mcp.write_config(tmp_path, servers={"docs": DOCS}) == fleet_mcp.write_config(tmp_path, {"docs": DOCS})


@pytest.mark.usefixtures("private_home")
def test_signatures_match_the_plan():
    import typing

    assert typing.get_type_hints(fleet_mcp.servers)["return"] in (tuple[dict, list[str]], tuple[dict[str, typing.Any], list[str]])
    assert typing.get_type_hints(fleet_mcp.deny) == {"names": list[str], "return": list[str]}


# --- fleet_mcp_worktree_910 -----------------------------------------------------------------------------------------
# fleet_mcp.worktree_previews: the main checkout when a linked worktree's workers get the xcode server (#910).

XCODE_CFG = {"test": "pytest", "mcp": ["xcode"]}


def cfg(p, d):
    (p / ".superlite").mkdir(parents=True, exist_ok=True)
    (p / ".superlite" / "test-cmd.json").write_text(json.dumps(d))


@pytest.mark.usefixtures("private_home")
def test_linked_worktree_with_xcode_gives_main(repos):
    main, wt = repos
    cfg(wt, XCODE_CFG)
    assert fleet_mcp.worktree_previews(wt) == main.resolve()
    assert fleet_mcp.worktree_previews(str(wt)) == main.resolve()


@pytest.mark.usefixtures("private_home")
def test_main_checkout_gives_none(repos):
    main, _ = repos
    cfg(main, XCODE_CFG)
    assert fleet_mcp.worktree_previews(main) is None


@pytest.mark.usefixtures("private_home")
def test_no_xcode_gives_none(repos):
    _, wt = repos
    cfg(wt, {"test": "pytest", "mcp": []})
    assert fleet_mcp.worktree_previews(wt) is None


@pytest.mark.usefixtures("private_home")
def test_no_git_gives_none(tmp_path):
    p = tmp_path / "plain"
    cfg(p, XCODE_CFG)
    assert fleet_mcp.worktree_previews(p) is None


@pytest.mark.usefixtures("private_home")
def test_bad_mcp_is_quiet(repos, monkeypatch, capsys):
    _, wt = repos
    cfg(wt, {"test": "pytest", "mcp": "xcode"})
    monkeypatch.setattr(fleet_mcp.sys, "platform", "linux")
    assert fleet_mcp.worktree_previews(wt) is None
    assert capsys.readouterr().err == ""


@pytest.mark.usefixtures("private_home")
def test_git_failure_gives_none(repos, monkeypatch):
    _, wt = repos
    cfg(wt, XCODE_CFG)
    monkeypatch.setattr(workflow_previews, "_main_key", lambda p: (_ for _ in ()).throw(OSError("x")))
    assert fleet_mcp.worktree_previews(wt) is None


@pytest.mark.usefixtures("private_home")
def test_note_names_worktree_rule():
    note = fleet_mcp.XCODE_NOTE
    assert "unless your checkout is a linked git worktree" in note
    assert "RenderPreview" in note
    assert not any(c in note for c in "`'\"$!#\n")


# --- fleet_skills_read_905 ------------------------------------------------------------------------------------------

fake_only = pytest.mark.skipif(REAL, reason="argv is read from the in-process fake")


def _start(world, i=0):
    return [c for c in world.fh.calls if c[0] == "start_agent"][i][2]


def _rule():
    return "Read(/" + fleet_roles.SKILLS.as_posix() + "/**)"


def test_skills_is_the_plugin_skills_folder():
    assert (fleet_roles.SKILLS / "writing-plans" / "SKILL.md").is_file()


def test_rule_joins_the_existing_allow_list():
    argv = ["--permission-mode", "default", "--allowedTools", "Edit(//r/x.md)", "--disallowedTools", "Bash"]
    assert fleet_roles.skills_read(argv, "/p/skills") == ["--permission-mode", "default", "--allowedTools", "Edit(//r/x.md)",
                                                 "Read(//p/skills/**)", "--disallowedTools", "Bash"]
    assert argv == ["--permission-mode", "default", "--allowedTools", "Edit(//r/x.md)", "--disallowedTools", "Bash"]


def test_rule_gets_its_own_list_before_the_deny_list():
    assert fleet_roles.skills_read(["--agent", "a", "--disallowedTools", "X"], "/p/skills/") == [
        "--agent", "a", "--allowedTools", "Read(//p/skills/**)", "--disallowedTools", "X"]


def test_rule_goes_last_without_either_list():
    assert fleet_roles.skills_read(["--agent", "a"], "/p/skills") == ["--agent", "a", "--allowedTools", "Read(//p/skills/**)"]


def test_rule_is_added_once():
    once = fleet_roles.skills_read(["--agent", "a", "--disallowedTools", "X"], "/p/skills")
    assert fleet_roles.skills_read(once, "/p/skills") == once


def test_skills_inside_the_project_add_nothing(tmp_path):
    (tmp_path / "skills").mkdir()
    argv = ["--agent", "a", "--disallowedTools", "X"]
    assert fleet_roles.skills_read(argv, tmp_path / "skills", project=tmp_path) == argv
    assert "--allowedTools" in fleet_roles.skills_read(argv, tmp_path / "skills", project=tmp_path / "proj")


def test_default_skills_is_read_at_call_time(monkeypatch, tmp_path):
    monkeypatch.setattr(fleet_roles, "SKILLS", tmp_path / "plug" / "skills")
    assert fleet_roles.skills_read(["--agent", "a"]) == ["--agent", "a", "--allowedTools", "Read(/" + (tmp_path / "plug" / "skills").as_posix() + "/**)"]


@fake_only
def test_spawn_writer_has_one_allow_list(world):
    fleet.main(["on"])
    out = world.proj / "out.md"
    fleet.spawn(world.sd, world.plan, None, world.proj, role="writer", output=str(out))
    argv = _start(world)
    i = argv.index("--allowedTools")
    assert argv.count("--allowedTools") == 1
    assert argv[i + 1:i + 3] == ["Edit(/" + out.as_posix() + ")", _rule()]
    assert json.loads((world.sd / "fleet.json").read_text())["workers"]["W1"]["launch"]["argv"] == argv


@fake_only
def test_spawn_implementer_reads_plugin_skills(world):
    fleet.main(["on"])
    fleet.spawn(world.sd, world.plan, "sonnet", world.proj)
    argv = _start(world)
    i = argv.index("--allowedTools")
    assert argv[i + 1] == _rule() and i < argv.index("--disallowedTools")


@fake_only
def test_spawn_in_the_plugin_root_adds_no_rule(world, monkeypatch):
    (world.proj / "skills").mkdir()
    monkeypatch.setattr(fleet_roles, "SKILLS", (world.proj / "skills").resolve())
    fleet.main(["on"])
    fleet.spawn(world.sd, world.plan, None, world.proj, role="research")
    assert _rule() not in _start(world)


# --- mcp_check_576 --------------------------------------------------------------------------------------------------
# mcp_check: GUI session and tools/list handshake for fleet worker MCP servers (#576).

STUB_SRC = r'''
import json, sys
flag = sys.argv[1] if len(sys.argv) > 1 else ""
counter = sys.argv[2] if len(sys.argv) > 2 else ""
if counter:
    with open(counter, "a") as f:
        f.write("x\n")
def send(obj):
    print(json.dumps(obj), flush=True)
for line in sys.stdin:
    try:
        msg = json.loads(line)
    except ValueError:
        continue
    if flag == "silent":
        continue
    if flag == "noise":
        print("loading plugins...", flush=True)
    if msg.get("id") == 1:
        send({"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": "2025-06-18", "capabilities": {}, "serverInfo": {"name": "stub", "version": "1"}}})
    elif msg.get("id") == 2:
        if flag == "error":
            send({"jsonrpc": "2.0", "id": 2, "error": {"message": "nope"}})
        else:
            send({"jsonrpc": "2.0", "id": 2, "result": {"tools": [{"name": "ping", "inputSchema": {"type": "object"}}]}})
'''


@pytest.fixture
def stub(tmp_path):
    path = tmp_path / "stub.py"
    path.write_text(STUB_SRC)

    def make(flag="", counter=None):
        args = [str(path), flag] + ([str(counter)] if counter else [])
        return {"command": sys.executable, "args": args}
    return make


@pytest.fixture
def probing(monkeypatch):
    monkeypatch.delenv("SUPERLITE_MCP_CHECK", raising=False)


def test_probe_ok(stub):
    assert mcp_check.probe(stub()) is None


def test_probe_exit_before_answer():
    d = {"command": sys.executable, "args": ["-c", "import sys; sys.exit(3)"]}
    assert mcp_check.probe(d) == "exited before answering tools/list (exit 3)"


def test_command_not_found(probing, tmp_path):
    assert mcp_check.check("docs", {"command": "no-such-cmd-576"}, tmp_path) == "command no-such-cmd-576 not found"


def test_stdout_noise_is_skipped(stub):
    assert mcp_check.probe(stub("noise")) is None


def test_silent_server_times_out(stub):
    t0 = time.monotonic()
    assert mcp_check.probe(stub("silent"), timeout=1) == "did not answer tools/list in 1 s"
    assert time.monotonic() - t0 < 5


def test_silent_server_process_is_gone(stub, tmp_path, monkeypatch):
    killed = []
    real = mcp_check.subprocess.Popen

    class Spy(real):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            killed.append(self)
    monkeypatch.setattr(mcp_check.subprocess, "Popen", Spy)
    mcp_check.probe(stub("silent"), timeout=1)
    assert killed and killed[0].poll() is not None


def test_tools_list_error(stub):
    assert mcp_check.probe(stub("error")) == "tools/list error: nope"


def test_http_not_probed(probing, tmp_path):
    assert mcp_check.check("web", {"type": "http", "url": "http://127.0.0.1:9"}, tmp_path) is None


def test_gui_background_reason(probing, monkeypatch, tmp_path):
    monkeypatch.setattr(mcp_check.sys, "platform", "darwin")
    monkeypatch.setattr(mcp_check.gui_session, "session_kind", lambda *a, **k: "Background")
    d = {"type": "stdio", "command": "xcrun", "args": ["mcpbridge"]}
    assert mcp_check.check("xcode", d, tmp_path) == "no macOS GUI session (launchctl managername: Background, not Aqua)"


def test_gui_aqua_passes_to_probe(probing, stub, monkeypatch, tmp_path):
    monkeypatch.setattr(mcp_check.sys, "platform", "darwin")
    monkeypatch.setattr(mcp_check.gui_session, "session_kind", lambda *a, **k: "Aqua")
    assert mcp_check.check("xcode", stub(), tmp_path) is None


def test_cache_skips_second_start(probing, stub, tmp_path):
    counter = tmp_path / "count"
    d = stub(counter=counter)
    sd = tmp_path / "sd"
    assert mcp_check.check("docs", d, sd) is None
    assert mcp_check.check("docs", d, sd) is None
    assert counter.read_text().count("x") == 1
    d2 = stub("", counter)
    d2["env"] = {"A": "1"}
    assert mcp_check.check("docs", d2, sd) is None
    assert counter.read_text().count("x") == 2
    cache = sd / "fleet" / "mcp-check.json"
    data = json.loads(cache.read_text())
    for v in data.values():
        v["at"] = time.time() - 601
    cache.write_text(json.dumps(data))
    assert mcp_check.check("docs", d, sd) is None
    assert counter.read_text().count("x") == 3


def test_cache_not_object_counts_empty(probing, stub, tmp_path):
    sd = tmp_path / "sd"
    (sd / "fleet").mkdir(parents=True)
    (sd / "fleet" / "mcp-check.json").write_text("[1]")
    assert mcp_check.check("docs", stub(), sd) is None


def test_check_off(stub, tmp_path, monkeypatch):
    counter = tmp_path / "count"
    monkeypatch.setenv("SUPERLITE_MCP_CHECK", "0")
    assert mcp_check.check("docs", stub(counter=counter), tmp_path / "sd") is None
    assert not counter.exists()


@pytest.mark.skipif(os.name == "nt", reason="process groups are POSIX only")
def test_wrapper_grandchild_is_stopped(tmp_path):
    pidfile = tmp_path / "grandchild.pid"
    code = (
        "import subprocess, sys, time\n"
        "g = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        f"open({str(pidfile)!r}, 'w').write(str(g.pid))\n"
        "time.sleep(60)\n"
    )
    t0 = time.monotonic()
    assert mcp_check.probe({"command": sys.executable, "args": ["-c", code]}, timeout=1) == "did not answer tools/list in 1 s"
    assert time.monotonic() - t0 < 8
    pid = int(pidfile.read_text())
    gone = False
    for _ in range(40):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            gone = True
            break
        time.sleep(0.1)
    if not gone:
        os.kill(pid, 9)
    assert gone
