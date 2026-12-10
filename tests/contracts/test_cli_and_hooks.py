"""Black-box contract of the plugin's two public faces: `sl <tool>` and the hook commands of hooks/hooks.json.

Every case runs real processes in a throwaway home and git project, with fake `herdr`, `gh`, `ssh`, `t3`, `codex` and
`claude` on PATH and an empty PYTHONPATH. What a case prints, its exit code and the state files it leaves are compared
with tests/contracts/golden/. The cases know nothing about the code behind them, so they hold while it is rewritten.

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
GOLDEN = Path(__file__).resolve().parent / "golden"
RECORD = os.environ.get("SUPERLITE_CONTRACT_RECORD") == "1"
BASH = shutil.which("bash") or "bash"
FAKES = ("herdr", "gh", "ssh", "t3", "codex", "claude")
SESSION = "contract-session-1"
HOOKS = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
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


def commands_for(event: str, tool: str) -> list[str]:
    """The hook commands Claude Code runs for the event: every group whose matcher fits the tool name, in file order."""
    out = []
    for group in HOOKS.get(event, []):
        matcher = group.get("matcher", "")
        if event in ("PreToolUse", "PostToolUse", "PermissionRequest") and matcher and not re.fullmatch(matcher, tool):
            continue
        out += [h["command"] for h in group["hooks"]]
    return out


def play(world: World, step: dict) -> list[dict]:
    env = {k: str(world.fill(v)) for k, v in step["env"].items()}
    if "run" in step:
        argv = [str(world.fill(a)) for a in step["run"]]
        return [{"step": " ".join(["sl", *argv[2:]]), **world.run(argv, step["stdin"], env)}]
    payload = {"session_id": SESSION, "transcript_path": str(world.home / "transcript.jsonl"), "cwd": str(world.proj),
               "hook_event_name": step["event"], **world.fill(step["payload"])}
    env = {"CLAUDE_PROJECT_DIR": str(world.proj), **env}
    results = []
    for command in commands_for(step["event"], str(payload.get("tool_name", ""))):
        name = command.rsplit("/", 1)[-1].strip('"')
        r = world.run([BASH, "-c", command], json.dumps(payload), env)
        results.append({"step": f"{step['event']} {name}", **r})
    return results


def run_case(tmp: Path, name: str) -> dict:
    world = World(tmp)
    steps = [r for step in CASES[name] for r in play(world, step)]
    return {"steps": steps, "files": world.files()}


def _golden(name: str) -> Path:
    return GOLDEN / "cases" / f"{name}.json"


@pytest.mark.parametrize("name", sorted(CASES))
def test_case(name, tmp_path):
    got = run_case(tmp_path / "a", name)
    path = _golden(name)
    if RECORD and not path.exists():
        again = run_case(tmp_path / "b", name)  # a case that differs between two runs cannot be a contract
        assert got == again, f"{name} is not stable between two runs"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(got, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    assert path.exists(), f"no recorded result for {name}: record it with SUPERLITE_CONTRACT_RECORD=1"
    assert got == json.loads(path.read_text(encoding="utf-8"))


def test_every_hook_event_has_a_case():
    played = {step["event"] for steps in CASES.values() for step in steps if "event" in step}
    assert played == set(HOOKS)
    commands = {c for event in HOOKS for g in HOOKS[event] for h in g["hooks"] for c in [h["command"]]}
    reached = {c for steps in CASES.values() for step in steps if "event" in step
               for c in commands_for(step["event"], str(step["payload"].get("tool_name", "")))}
    assert reached == commands


def test_no_recorded_case_was_dropped():
    recorded = {p.stem for p in (GOLDEN / "cases").glob("*.json")}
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
    path = GOLDEN / "cli_surface.json"
    if RECORD and not path.exists():
        path.write_text(json.dumps(now, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    old = json.loads(path.read_text(encoding="utf-8"))
    gone = [f"tool {t}" for t in old if t not in now]
    gone += [line for t in old if t in now for line in _missing(old[t], now[t], f"sl {t}")]
    assert not gone, "the command surface lost:\n  " + "\n  ".join(gone)


def test_tool_list_only_grows():
    """`sl version` still lists every recorded tool name."""
    names = set(subprocess.run([BASH, str(SL), "version"], capture_output=True, text=True, check=True).stdout.split("tools: ")[1].split())
    path = GOLDEN / "tools.txt"
    if RECORD and not path.exists():
        path.write_text("\n".join(sorted(names)) + "\n", encoding="utf-8")
    assert set(path.read_text(encoding="utf-8").split()) <= names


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
    """hooks/block-coordinator-edits starts the judge as `python -I -X utf8 hooks/_entry.py guard_judge`: a consumer
    checkout's own `superlite` package and flat guard modules, in the working directory or on PYTHONPATH, never load."""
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
    hook_cmd = [BASH, str(ROOT / "hooks" / "block-coordinator-edits")]

    def call(command: str) -> dict:
        payload = {"session_id": SESSION, "transcript_path": str(world.home / "transcript.jsonl"), "cwd": str(world.proj),
                   "hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}}
        return world.run(hook_cmd, json.dumps(payload), env)

    blocked = call("echo x > src/app.py")
    assert blocked["exit"] == 2, blocked
    assert "Blocked target: src/app.py" in blocked["stderr"] and "poisoned" not in blocked["stderr"]
    allowed = call("echo x > .superlite/scratch/note.txt")
    assert allowed == {"exit": 0, "stdout": "", "stderr": ""}
    runs = [line for line in log.read_text(encoding="utf-8").splitlines() if "guard_judge" in line]
    assert len(runs) == 2, runs
    for line in runs:
        assert line.startswith(f"-I -X utf8 -W ignore {ROOT / 'hooks' / '_entry.py'} guard_judge --mode human "), line
    incidents = world.proj / ".superlite" / "incidents.jsonl"
    assert "guard-error" not in (incidents.read_text(encoding="utf-8") if incidents.exists() else "")
