"""Black-box contract of the plugin's two public faces: `sl <tool>` and the hook commands of hooks/hooks.json.

Every case runs real processes in a throwaway home and git project, with fake `herdr`, `gh`, `ssh`, `t3`, `codex` and
`claude` on PATH and an empty PYTHONPATH. What a case prints, its exit code and the state files it leaves are compared
with tests/contracts/golden.json (one entry per case name, plus the
`legacy-hooks`, `cli_surface` and `tools` records). The cases know nothing about the code behind them, so they hold while it is rewritten.

The file is append-only while the runtime moves into src/superlite: add cases, never edit or drop a recorded one.
A new case is recorded with `SUPERLITE_CONTRACT_RECORD=1 pytest tests/contracts`; a recorded case is never rewritten
that way.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import doc_contract_parsers as dcp

ROOT = Path(__file__).resolve().parents[2]
SL = ROOT / "skills" / "subagent-driven-development" / "scripts" / "sl"
GOLDEN = Path(__file__).resolve().parent / "golden.json"
RECORDS = ("legacy-hooks", "cli_surface", "tools")  # the entries of GOLDEN that are not cases
RECORD = os.environ.get("SUPERLITE_CONTRACT_RECORD") == "1"
BASH = shutil.which("bash") or "bash"
FAKES = ("herdr", "gh", "ssh", "t3", "codex", "claude")
SESSION = "contract-session-1"
# The recorded steps name one hook script each. hooks/hooks.json now sends every event to hooks/dispatch, which runs the
# same checks; the frozen per-script registration (`legacy-hooks`) replays each recorded step as
# `hooks/dispatch --only <check>`, and test_dispatch_merges_the_legacy_steps runs the real hooks.json against the merge.


def _golden() -> dict:
    return json.loads(GOLDEN.read_text(encoding="utf-8"))


def _record(key: str, value: object) -> None:
    """Add one entry and leave the recorded ones as they are."""
    GOLDEN.write_text(json.dumps({**_golden(), key: value}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


HOOKS = _golden()["legacy-hooks"]["hooks"]
DISPATCH = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
VERSION = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))["version"]
TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:?\d\d)?|\b\d\d:\d\d:\d\d\b|(?<=\"epoch\": )[\d.]+")  # a date and time, a clock time, an epoch value

PLAN = (ROOT / "tests" / "scripts" / "fixtures" / "run_plan" / "plan.md").read_text(encoding="utf-8")  # six tasks and a taskgraph


def sl(*args: str, stdin: str = "", env: dict[str, str] | None = None) -> dict:
    return {"run": [BASH, str(SL), *args], "stdin": stdin, "env": env or {}}


def hook(event: str, env: dict[str, str] | None = None, **payload: object) -> dict:
    return {"event": event, "payload": payload, "env": env or {}}


def bash_call(command: str, **extra: object) -> dict:
    return hook("PreToolUse", tool_name="Bash", tool_input={"command": command}, **extra)


def edit_call(path: str, **extra: object) -> dict:
    return hook("PreToolUse", tool_name="Edit", tool_input={"file_path": path, "old_string": "a", "new_string": "b"}, **extra)


WORKER = {"SUPERLITE_FLEET_WORKER": "1", "SUPERLITE_FLEET_AGENT": "w1"}

# name -> the steps of one case, run in order in one fresh home and project. Append-only.
CASES: dict[str, list[dict]] = {
    # the launcher
    "sl-version": [sl("version")],
    "sl-no-tool": [sl()],
    "sl-unknown-tool": [sl("no_such_tool")],
    "sl-near-miss": [sl("plan_tool")],
    "sl-root-missing": [sl("-C", "no/such/dir", "state", "where")],
    "sl-root-option": [sl("--root", "docs", "state", "where")],
    # state
    "state-where": [sl("state", "where")],
    "state-where-plan": [sl("state", "where", "--plan", "docs/plans/demo.md")],
    "state-where-session": [sl("state", "where", env={"SUPERLITE_SESSION_ID": SESSION})],
    "state-where-env": [sl("state", "where", env={"SUPERLITE_STATE_DIR": "{proj}/.superlite"})],
    # orchestrator and its gate
    "orchestrator-status-empty": [sl("orchestrator", "status")],
    "orchestrator-set-ai": [sl("orchestrator", "set", "ai", env={"SUPERLITE_SESSION_ID": SESSION}),
                            sl("orchestrator", "status", env={"SUPERLITE_SESSION_ID": SESSION}),
                            sl("state", "where", env={"SUPERLITE_SESSION_ID": SESSION})],
    "orchestrator-set-human": [sl("orchestrator", "set", "human", env={"SUPERLITE_SESSION_ID": SESSION}),
                               sl("orchestrator", "status", env={"SUPERLITE_SESSION_ID": SESSION})],
    # plan tools
    "plan-lint": [sl("plan_tools", "lint", "--plan", "docs/plans/demo.md")],
    "plan-lint-missing": [sl("plan_tools", "lint", "--plan", "docs/plans/none.md")],
    "plan-taskgraph": [sl("plan_tools", "taskgraph", "--plan", "docs/plans/demo.md")],
    "next-tasks-no-run": [sl("next_tasks")],
    "next-tasks-plan": [sl("next_tasks", "--plan", "docs/plans/demo.md")],
    "pool-list-no-run": [sl("pool", "list")],
    "incident-summary-empty": [sl("incident", "summary")],
    "incident-add": [sl("incident", "add", "--file", "src/a.py", "--line", "3", "--context", "parse fails on empty input", "--kind", "flaky"),
                     sl("incident", "summary"), sl("incident", "hotspots")],
    "routing-plan": [sl("routing", "--plan", "docs/plans/demo.md")],
    "fleet-status-off": [sl("fleet", "status")],
    "backlog-status-empty": [sl("backlog", "status")],
    "testcmd-detect": [sl("testcmd")],
    "run-config-show": [sl("run_config", "show")],
    "budget-plan": [sl("budget", "--plan", "docs/plans/demo.md")],
    "plan-schedule": [sl("plan_tools", "schedule", "--plan", "docs/plans/demo.md")],
    "predict-plan": [sl("predict", "--plan", "docs/plans/demo.md")],
    "metrics-no-run": [sl("metrics")],
    "status-no-run": [sl("status")],
    "probe-run-no-args": [sl("probe_run")],
    # hooks, one event each, then the guards' decisions
    "hook-session-start": [hook("SessionStart", source="startup")],
    "hook-session-start-worker": [hook("SessionStart", env=WORKER, source="startup")],
    "hook-session-end": [hook("SessionEnd", reason="clear")],
    "hook-pre-compact": [hook("PreCompact", trigger="auto")],
    "hook-subagent-stop": [hook("SubagentStop", agent_type="superlite:implementer", stop_hook_active=False)],
    "hook-stop": [hook("Stop", stop_hook_active=False)],
    "hook-stop-failure": [hook("StopFailure", error="rate_limit")],
    "hook-prompt": [hook("UserPromptSubmit", prompt="hello")],
    "hook-prompt-approve": [sl("orchestrator", "set", "human", env={"SUPERLITE_SESSION_ID": SESSION}),
                            hook("UserPromptSubmit", prompt="approve")],
    "hook-prompt-slash-small": [hook("UserPromptSubmit", prompt="/superlite:small fix the typo")],
    "hook-permission": [hook("PermissionRequest", tool_name="Bash", tool_input={"command": "ls"})],
    "hook-permission-worker": [hook("PermissionRequest", env=WORKER, tool_name="Bash", tool_input={"command": "ls"})],
    "hook-post-agent": [hook("PostToolUse", tool_name="Agent",
                             tool_input={"subagent_type": "superlite:implementer", "description": "T1", "prompt": "do T1"},
                             tool_response={"status": "completed"})],
    "hook-post-ask": [hook("PostToolUse", tool_name="AskUserQuestion", tool_input={"questions": []},
                           tool_response={"answers": {"Proceed?": "approve"}})],
    "hook-skill-small": [hook("PreToolUse", tool_name="Skill", tool_input={"skill": "superlite:small"})],
    "guard-bash-plain": [bash_call("ls -la")],
    "guard-kill-all": [bash_call("kill -9 -1")],
    "guard-pkill-node": [bash_call("pkill -f node")],
    "guard-killall-powershell": [hook("PreToolUse", tool_name="PowerShell", tool_input={"command": "Stop-Process -Name node -Force"})],
    "guard-kill-own-pid": [bash_call("kill 12345")],
    "guard-pytest": [bash_call("pytest -q")],
    "guard-idle-edit": [edit_call("{proj}/src/app.py")],
    "guard-human-edit-source": [sl("orchestrator", "set", "human", env={"SUPERLITE_SESSION_ID": SESSION}),
                                edit_call("{proj}/src/app.py")],
    "guard-human-edit-review-plan": [sl("orchestrator", "set", "human", env={"SUPERLITE_SESSION_ID": SESSION}),
                                     edit_call("{proj}/docs/plans/demo.review.md")],
    "guard-human-bash-redirect": [sl("orchestrator", "set", "human", env={"SUPERLITE_SESSION_ID": SESSION}),
                                  bash_call("echo x > src/app.py")],
    "guard-human-bash-fd-redirect": [sl("orchestrator", "set", "human", env={"SUPERLITE_SESSION_ID": SESSION}),
                                     bash_call("ls 2>&1 >/dev/null")],
    "guard-human-rm-untracked": [sl("orchestrator", "set", "human", env={"SUPERLITE_SESSION_ID": SESSION}),
                                 bash_call("rm -rf build")],
    "guard-human-powershell-write": [sl("orchestrator", "set", "human", env={"SUPERLITE_SESSION_ID": SESSION}),
                                     hook("PreToolUse", tool_name="PowerShell", tool_input={"command": "Set-Content src/app.py x"})],
    "guard-researcher-write": [hook("PreToolUse", tool_name="Write", agent_type="superlite:researcher",
                                    tool_input={"file_path": "{proj}/src/app.py", "content": "x"})],
    "guard-researcher-bash-read": [bash_call("git log --oneline", agent_type="superlite:researcher")],
    "guard-researcher-bash-write": [bash_call("rm src/app.py", agent_type="superlite:researcher")],
    "guard-researcher-fleet-role": [hook("PreToolUse", env={"SUPERLITE_FLEET_ROLE": "research"}, tool_name="NotebookEdit",
                                         tool_input={"notebook_path": "{proj}/a.ipynb"})],
}


def _git(cwd: Path, *args: str) -> None:
    env = {"PATH": os.environ["PATH"], "HOME": str(cwd), "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.com", "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z"}
    subprocess.run(["git", "-c", "init.defaultBranch=main", *args], cwd=cwd, env=env, check=True, capture_output=True)


class World:
    """One case's home, project and environment."""

    def __init__(self, tmp: Path) -> None:
        self.tmp, self.home, self.proj, self.bin = tmp, tmp / "home", tmp / "proj", tmp / "bin"
        for d in (self.home, self.proj / "src", self.proj / "docs" / "plans", self.bin):
            d.mkdir(parents=True)
        (self.proj / "src" / "app.py").write_text("a = 1\n", encoding="utf-8")
        (self.proj / "docs" / "plans" / "demo.md").write_text(PLAN, encoding="utf-8")
        _git(self.proj, "init", "-q")
        _git(self.proj, "add", "-A")
        _git(self.proj, "commit", "-q", "-m", "init")
        for name in FAKES:  # a case that reaches one shows it in its output; none reaches the network
            fake = self.bin / name
            fake.write_text(f'#!/bin/sh\necho "fake {name}: $*" >&2\nexit 97\n', encoding="utf-8")
            fake.chmod(0o755)
        path = os.pathsep.join([str(self.bin), *(p for p in os.environ["PATH"].split(os.pathsep) if p)])
        self.env = {
            "PATH": path, "HOME": str(self.home), "TMPDIR": str(tmp), "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "PYTHONPATH": "",
            "SUPERLITE_HOME": str(self.home / ".superlite"), "SUPERLITE_CACHE_DIR": str(self.home / "cache"),
            "SUPERLITE_PYTHON": sys.executable, "SUPERLITE_USER_TEST_CMD": str(self.home / "test-cmd.json"),
            "SUPERLITE_FEEDBACK_FILING": "off", "SUPERLITE_MCP_CHECK": "0", "SUPERLITE_MACHINE_LIMIT": "0",
            "SUPERLITE_MACHINE_FLOOR": "0", "SUPERLITE_DISK_FLOOR_GB": "0", "SUPERLITE_DISK_WARN_GB": "0",
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "NO_COLOR": "1",
            "CLAUDE_PLUGIN_ROOT": str(ROOT), "PWD": str(self.proj),
        }

    def fill(self, value: object) -> object:
        """`{proj}` and `{home}` in a case's strings name this world's folders."""
        if isinstance(value, str):
            return value.replace("{proj}", str(self.proj)).replace("{home}", str(self.home))
        if isinstance(value, dict):
            return {k: self.fill(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.fill(v) for v in value]
        return value

    def clean(self, text: str) -> str:
        """Machine-specific text out: this world's folders, the checkout, the interpreter, the plugin version, timestamps."""
        pairs = [(str(self.proj), "<PROJ>"), (str(self.home), "<HOME>"), (str(self.tmp), "<TMP>"), (str(ROOT), "<ROOT>"),
                 (sys.executable, "<PYTHON>")]
        for real in (self.proj, self.home, self.tmp, ROOT):  # macOS: /var is a link to /private/var
            pairs.append((str(real.resolve()), pairs[[p for p, _ in pairs].index(str(real))][1]))
        for raw, name in sorted(pairs, key=lambda p: -len(p[0])):
            text = text.replace(raw, name)
        return TIME.sub("<TIME>", text.replace(VERSION, "<VERSION>"))

    def run(self, argv: list[str], stdin: str, extra: dict[str, str]) -> dict:
        r = subprocess.run(argv, cwd=self.proj, env={**self.env, **extra}, input=stdin, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=120)
        return {"exit": r.returncode, "stdout": self.clean(r.stdout), "stderr": self.clean(r.stderr)}

    def files(self) -> list[str]:
        """The state files a case left, by name."""
        out = []
        for base, label in ((self.proj / ".superlite", "<PROJ>/.superlite"), (self.home / ".superlite", "<HOME>/.superlite")):
            out += [f"{label}/{p.relative_to(base).as_posix()}" for p in base.rglob("*") if p.is_file()]
        return sorted(out)


def commands_for(event: str, tool: str, table: dict | None = None) -> list[str]:
    """The hook commands Claude Code runs for the event: every group whose matcher fits the tool name, in file order."""
    out = []
    for group in (HOOKS if table is None else table).get(event, []):
        matcher = group.get("matcher", "")
        if event in ("PreToolUse", "PostToolUse", "PermissionRequest") and matcher and not re.fullmatch(matcher, tool):
            continue
        out += [h["command"] for h in group["hooks"]]
    return out


def play(world: World, step: dict, real: bool = False) -> list[dict]:
    env = {k: str(world.fill(v)) for k, v in step["env"].items()}
    if "run" in step:
        argv = [str(world.fill(a)) for a in step["run"]]
        return [{"step": " ".join(["sl", *argv[2:]]), **world.run(argv, step["stdin"], env)}]
    payload = {"session_id": SESSION, "transcript_path": str(world.home / "transcript.jsonl"), "cwd": str(world.proj),
               "hook_event_name": step["event"], **world.fill(step["payload"])}
    env = {"CLAUDE_PROJECT_DIR": str(world.proj), **env}
    results = []
    for command in commands_for(step["event"], str(payload.get("tool_name", "")), DISPATCH if real else None):
        name = command.rsplit("/", 1)[-1].strip('"')
        if not real and name != "session-start":  # a recorded script is one check of hooks/dispatch
            command = command.replace(f'/hooks/{name}"', f'/hooks/dispatch" --only {name}')
        r = world.run([BASH, "-c", command], json.dumps(payload), env)
        results.append({"step": f"{step['event']} {name.split(' ')[0].strip(chr(34))}", **r})
    return results


def run_case(tmp: Path, name: str, real: bool = False) -> dict:
    world = World(tmp)
    steps = [r for step in CASES[name] for r in play(world, step, real)]
    return {"steps": steps, "files": world.files()}


@pytest.mark.parametrize("name", sorted(CASES))
def test_case(name, tmp_path):
    got = run_case(tmp_path / "a", name)
    if RECORD and name not in _golden():
        again = run_case(tmp_path / "b", name)  # a case that differs between two runs cannot be a contract
        assert got == again, f"{name} is not stable between two runs"
        _record(name, got)
    golden = _golden()
    assert name in golden, f"no recorded result for {name}: record it with SUPERLITE_CONTRACT_RECORD=1"
    assert got == golden[name]


def test_every_hook_event_has_a_case():
    played = {step["event"] for steps in CASES.values() for step in steps if "event" in step}
    assert played == set(HOOKS)
    commands = {c for event in HOOKS for g in HOOKS[event] for h in g["hooks"] for c in [h["command"]]}
    reached = {c for steps in CASES.values() for step in steps if "event" in step
               for c in commands_for(step["event"], str(step["payload"].get("tool_name", "")))}
    assert reached == commands


def test_no_recorded_case_was_dropped():
    recorded = set(_golden()) - set(RECORDS)
    assert recorded <= set(CASES), f"recorded cases without a case: {sorted(recorded - set(CASES))}"


def _missing(old: dict, new: dict, where: str) -> list[str]:
    """What the recorded parser tree has and the current one lacks: flags, choices, subcommands."""
    out = [f"{where}: flag {f}" for f in old["flags"] if f not in new["flags"]]
    for flag, choices in old["choices"].items():
        out += [f"{where}: {flag} choice {c}" for c in choices if c not in new["choices"].get(flag, [])]
    for sub, node in old["subs"].items():
        out += _missing(node, new["subs"][sub], f"{where} {sub}") if sub in new["subs"] else [f"{where}: subcommand {sub}"]
    return out


def test_cli_surface_only_grows():
    """Every tool, subcommand, flag and choice of the recorded command surface still exists."""
    now = {k: v for k, v in dcp.parser_trees()["tools"].items() if v is not None}
    if RECORD and "cli_surface" not in _golden():
        _record("cli_surface", json.loads(json.dumps(now, sort_keys=True)))
    old = _golden()["cli_surface"]
    gone = [f"tool {t}" for t in old if t not in now]
    gone += [line for t in old if t in now for line in _missing(old[t], now[t], f"sl {t}")]
    assert not gone, "the command surface lost:\n  " + "\n  ".join(gone)


def test_tool_list_only_grows():
    """`sl version` still lists every recorded tool name."""
    names = set(subprocess.run([BASH, str(SL), "version"], capture_output=True, text=True, check=True).stdout.split("tools: ")[1].split())
    if RECORD and "tools" not in _golden():
        _record("tools", sorted(names))
    assert set(_golden()["tools"]) <= names


def test_entry_is_isolated_from_the_environment(tmp_path):
    """hooks/_entry.py under `python -I` answers like `sl`, with a poisoned PYTHONPATH and working directory."""
    world = World(tmp_path)
    for folder in (tmp_path / "poison", world.proj):  # a `superlite` and a `state` that must never be imported
        (folder / "superlite").mkdir(parents=True)
        (folder / "superlite" / "__init__.py").write_text("raise SystemExit('poisoned superlite')\n", encoding="utf-8")
        (folder / "state.py").write_text("raise SystemExit('poisoned state')\n", encoding="utf-8")
    env = {"PYTHONPATH": str(tmp_path / "poison")}
    entry = world.run([sys.executable, "-I", "-X", "utf8", str(ROOT / "hooks" / "_entry.py"), "state", "where"], "", env)
    assert entry == {"exit": 0, "stdout": "<PROJ>/.superlite (current directory)\n", "stderr": ""}
    assert world.run([BASH, str(SL), "state", "where"], "", {"PYTHONPATH": ""}) == entry
    unknown = world.run([sys.executable, "-I", str(ROOT / "hooks" / "_entry.py"), "no_such_tool"], "", env)
    assert unknown["exit"] == 2 and "unknown tool 'no_such_tool'" in unknown["stderr"]


def test_guard_judge_runs_isolated_from_a_consumer_checkout(tmp_path):
    """hooks/dispatch starts the hook checks (the guard judge among them) as `python -I -X utf8 hooks/_entry.py hook
    PreToolUse`: a consumer checkout's own `superlite` package and flat guard modules, in the working directory or on
    PYTHONPATH, never load."""
    world = World(tmp_path)
    poison = tmp_path / "poison"
    for folder in (poison, world.proj):
        (folder / "superlite").mkdir(parents=True)
        (folder / "superlite" / "__init__.py").write_text("raise SystemExit('poisoned superlite')\n", encoding="utf-8")
        for name in ("guard_judge", "guard_lex", "guard_tools", "plan_tools"):
            (folder / f"{name}.py").write_text(f"raise SystemExit('poisoned {name}')\n", encoding="utf-8")
    log = tmp_path / "python-argv.log"
    shim = world.bin / "logged-python"  # the interpreter the hook finds, logging how it is called
    shim.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{log}"\nexec "{sys.executable}" "$@"\n', encoding="utf-8")
    shim.chmod(0o755)
    env = {"PYTHONPATH": str(poison), "SUPERLITE_PYTHON": str(shim), "CLAUDE_PROJECT_DIR": str(world.proj)}
    world.run([BASH, str(SL), "orchestrator", "set", "human"], "", {**env, "SUPERLITE_SESSION_ID": SESSION})
    hook_cmd = [BASH, str(ROOT / "hooks" / "dispatch"), "PreToolUse"]

    def call(command: str) -> dict:
        payload = {"session_id": SESSION, "transcript_path": str(world.home / "transcript.jsonl"), "cwd": str(world.proj),
                   "hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}}
        return world.run(hook_cmd, json.dumps(payload), env)

    blocked = call("echo x > src/app.py")
    assert blocked["exit"] == 2, blocked
    assert "Blocked target: src/app.py" in blocked["stderr"] and "poisoned" not in blocked["stderr"]
    allowed = call("echo x > .superlite/scratch/note.txt")
    assert allowed == {"exit": 0, "stdout": "", "stderr": ""}
    runs = [line for line in log.read_text(encoding="utf-8").splitlines() if "_entry.py hook" in line]  # sl runs it too
    assert len(runs) == 2, runs
    for line in runs:
        assert line == f"-I -X utf8 {ROOT / 'hooks' / '_entry.py'} hook PreToolUse", line
    incidents = world.proj / ".superlite" / "incidents.jsonl"
    assert "guard-error" not in (incidents.read_text(encoding="utf-8") if incidents.exists() else "")


# --- hooks/dispatch: one process per event, the merge, the paths that hold without Python ----------------------------------

def _hook_cases() -> list[str]:
    return sorted(n for n, steps in CASES.items() if any(s.get("event", "SessionStart") != "SessionStart" for s in steps))


@pytest.mark.parametrize("name", _hook_cases())
def test_dispatch_merges_the_legacy_steps(name, tmp_path):
    """The real hooks.json (one hooks/dispatch per event) answers each recorded hook step as the merge of its recorded
    per-check results, and leaves the same state files."""
    from superlite.hooks.dispatch import Result, merge
    recorded = _golden()[name]
    real = run_case(tmp_path, name, real=True)
    assert real["files"] == recorded["files"]
    want, got = iter(recorded["steps"]), iter(real["steps"])
    for step in CASES[name]:
        if "run" in step:
            assert next(got) == next(want)
            continue
        tool = str(step["payload"].get("tool_name", ""))
        legacy = [next(want) for _ in commands_for(step["event"], tool)]
        reals = [next(got) for _ in commands_for(step["event"], tool, DISPATCH)]
        if step["event"] == "SessionStart":
            assert reals == legacy
            continue
        merged = merge(step["event"], [Result(r["exit"], r["stdout"], r["stderr"]) for r in legacy])
        assert len(reals) == 1 or (not reals and merged == Result(0, "", "")), (step, reals)
        if reals:
            assert (reals[0]["exit"], reals[0]["stdout"], reals[0]["stderr"]) == tuple(merged), step
    assert next(got, None) is None


def _dispatch(world: World, args: list[str], payload: dict, env: dict[str, str] | None = None) -> dict:
    base = {"session_id": SESSION, "transcript_path": str(world.home / "transcript.jsonl"), "cwd": str(world.proj)}
    return world.run([BASH, str(ROOT / "hooks" / args[0]), *args[1:]], json.dumps({**base, **payload}),
                     {"CLAUDE_PROJECT_DIR": str(world.proj), **(env or {})})


def _active_run(world: World) -> None:
    world.run([BASH, str(SL), "orchestrator", "set", "ai"], "", {"SUPERLITE_SESSION_ID": SESSION})
    (world.proj / ".superlite").mkdir(exist_ok=True)
    (world.proj / ".superlite" / "pool.json").write_text("{}", encoding="utf-8")


def test_kill_guard_isolation(tmp_path):
    """bench/harness.py KILL_GUARD runs hooks/block-unsafe-kill alone: it blocks kills by name and nothing else, so a
    coordinator's edit passes even while a superlite run is active."""
    world = World(tmp_path)
    _active_run(world)
    edit = {"hook_event_name": "PreToolUse", "tool_name": "Edit", "tool_input": {"file_path": str(world.proj / "src" / "app.py")}}
    assert _dispatch(world, ["dispatch", "PreToolUse"], edit)["exit"] == 2  # the full event blocks it
    assert _dispatch(world, ["block-unsafe-kill"], edit) == {"exit": 0, "stdout": "", "stderr": ""}
    kill = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "pkill -f node"}}
    r = _dispatch(world, ["block-unsafe-kill"], kill)
    assert r["exit"] == 2 and r["stderr"].startswith("Blocked: this command kills processes by name or pattern")
    ps = {"hook_event_name": "PreToolUse", "tool_name": "PowerShell", "tool_input": {"command": "Stop-Process -Name node"}}
    assert _dispatch(world, ["block-unsafe-kill"], ps)["exit"] == 2


def test_dispatch_joins_pretooluse_denials(tmp_path):
    """Two checks that deny one call: one exit 2 with both messages, in hooks.json order (the kill check first)."""
    world = World(tmp_path)
    call = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "agent_type": "superlite:researcher", "agent_id": "a1",
            "tool_input": {"command": "pkill -f node"}}
    kill = _dispatch(world, ["dispatch", "--only", "block-unsafe-kill"], call)
    research = _dispatch(world, ["dispatch", "--only", "researcher-bash"], call)
    assert kill["exit"] == research["exit"] == 2
    both = _dispatch(world, ["dispatch", "PreToolUse"], call)
    assert both == {"exit": 2, "stdout": "", "stderr": kill["stderr"] + research["stderr"]}


def test_dispatch_merge_rules():
    """Stop joins block reasons with "; ", UserPromptSubmit joins additionalContext with a blank line, a block wins."""
    from superlite.hooks.dispatch import Result, merge
    a = Result(0, '{"decision":"block","reason":"first"}\n', "")
    b = Result(0, '{"decision":"block","reason":"second"}\n', "")
    assert merge("Stop", [a, Result(0, "", "")]) == a  # one block passes as written
    assert merge("Stop", [a, b]) == Result(0, '{"decision":"block","reason":"first; second"}\n', "")
    c1 = Result(0, '{"hookSpecificOutput":{"hookEventName":"UserPromptSubmit","additionalContext":"one"}}\n', "")
    c2 = Result(0, '{"additionalContext":"two"}\n', "")
    assert merge("UserPromptSubmit", [c1]) == c1
    assert json.loads(merge("UserPromptSubmit", [c1, c2]).out) == {
        "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": "one\n\ntwo"}}
    assert json.loads(merge("UserPromptSubmit", [c2, c1]).out) == {"additionalContext": "two\n\none"}
    deny, allow = Result(2, "", "Blocked: x\n"), Result(0, '{"hookSpecificOutput":{"permissionDecision":"allow"}}\n', "")
    assert merge("PreToolUse", [allow, deny, Result(2, "", "Blocked: y\n")]) == Result(2, "", "Blocked: x\nBlocked: y\n")


def _no_python(world: World) -> dict[str, str]:
    """A PATH with bash, git and the core tools but no python, py or uv."""
    nopy = world.tmp / "nopy"
    nopy.mkdir(exist_ok=True)
    for tool in ("bash", "git", "mkdir", "mv", "rm", "cat", "ps", "date", "tr"):
        found = shutil.which(tool)
        if found and not (nopy / tool).exists():
            (nopy / tool).symlink_to(found)
    return {"PATH": str(nopy), "SUPERLITE_PYTHON": ""}


def test_pretooluse_skips_only_the_two_legacy_web_calls():
    legacy = {tool for group in HOOKS["PreToolUse"] for tool in group["matcher"].split("|")}
    web = {"WebSearch", "WebFetch"}
    assert web <= legacy
    for tool in legacy:
        assert len(commands_for("PreToolUse", tool, DISPATCH)) == (0 if tool in web else 1), tool


@pytest.mark.parametrize("runtime", ["python", "missing", "crashed"])
def test_direct_web_calls_pass_but_notebook_edits_stay_blocked(tmp_path, runtime):
    world = World(tmp_path)
    env = _no_python(world) if runtime == "missing" else {}
    if runtime == "crashed":
        broken = world.bin / "broken-python"
        broken.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        broken.chmod(0o755)
        env["SUPERLITE_PYTHON"] = str(broken)
    researcher = {"agent_type": "superlite:researcher", "agent_id": "a1"}
    silent = {"exit": 0, "stdout": "", "stderr": ""}
    for tool in ("WebSearch", "WebFetch"):
        call = {"tool_name": tool, "tool_input": {}}
        assert _dispatch(world, ["dispatch", "PreToolUse"], call, env) == silent
        for args in (["dispatch", "PreToolUse"], ["dispatch", "--only", "researcher-bash"]):
            assert _dispatch(world, args, {**call, **researcher}, env) == silent
    # A truncated payload still identifies the sensitive tool and the researcher.
    raw = json.dumps({**researcher, "tool_name": "NotebookEdit"})[:-1]
    r = world.run([BASH, str(ROOT / "hooks" / "dispatch"), "PreToolUse"], raw, env)
    assert r["exit"] == 2 and "NotebookEdit is refused" in r["stderr"]


def test_dispatch_without_python(tmp_path):
    """No Python 3.10+: a worker's PermissionRequest is still denied, a kill by name is still blocked, a researcher call
    fails closed, and the coordinator guard fails open after a guard-error incident."""
    world = World(tmp_path)
    _active_run(world)
    env = _no_python(world)
    perm = {"hook_event_name": "PermissionRequest", "tool_name": "Bash", "tool_input": {"command": "ls"}}
    r = _dispatch(world, ["dispatch", "PermissionRequest"], perm, {**env, **WORKER})
    assert r["exit"] == 0 and json.loads(r["stdout"])["hookSpecificOutput"]["decision"]["behavior"] == "deny"
    assert _dispatch(world, ["dispatch", "PermissionRequest"], perm, env) == {"exit": 0, "stdout": "", "stderr": ""}
    kill = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "echo a && killall node"}}
    assert _dispatch(world, ["dispatch", "PreToolUse"], kill, env)["exit"] == 2
    assert _dispatch(world, ["block-unsafe-kill"], kill, env)["exit"] == 2
    own = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "pkill -P $$ sleep"}}
    assert _dispatch(world, ["block-unsafe-kill"], own, env)["exit"] == 0
    research = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "agent_type": "superlite:researcher", "agent_id": "a1",
                "tool_input": {"command": "ls"}}
    r = _dispatch(world, ["dispatch", "PreToolUse"], research, env)
    assert r["exit"] == 2 and "fail closed" in r["stderr"]
    edit = {"hook_event_name": "PreToolUse", "tool_name": "Edit", "tool_input": {"file_path": str(world.proj / "src" / "app.py")}}
    assert _dispatch(world, ["dispatch", "PreToolUse"], edit, env) == {"exit": 0, "stdout": "", "stderr": ""}
    rows = [json.loads(x) for x in (world.proj / ".superlite" / "incidents.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(x["kind"], x["agent"], x["tool"]) for x in rows] == [("guard-error", "coordinator", "Edit")]


def test_hook_latency_sanity(tmp_path):
    """The Bash-only paths start no Python and stay fast; one PreToolUse that needs the checks starts Python once."""
    import time
    world = World(tmp_path)

    def best(args: list[str], payload: dict, env: dict[str, str] | None = None) -> float:
        times = []
        for _ in range(5):
            t = time.perf_counter()
            _dispatch(world, args, payload, env)
            times.append(time.perf_counter() - t)
        return min(times)

    perm = {"hook_event_name": "PermissionRequest", "tool_name": "Bash", "tool_input": {"command": "ls"}}
    quiet = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "ls -la"}}
    edit = {"hook_event_name": "PreToolUse", "tool_name": "Edit", "tool_input": {"file_path": str(world.proj / "src" / "app.py")}}
    fast, idle, full = best(["dispatch", "PermissionRequest"], perm, WORKER), best(["dispatch", "PreToolUse"], quiet), \
        best(["dispatch", "PreToolUse"], edit)
    print(f"hook latency, best of 5 with process start: worker PermissionRequest {fast * 1000:.1f} ms, "
          f"quiet Bash PreToolUse {idle * 1000:.1f} ms, Edit PreToolUse (Python) {full * 1000:.1f} ms")
    assert fast < 0.25 and idle < 0.5 and full < 2.0
