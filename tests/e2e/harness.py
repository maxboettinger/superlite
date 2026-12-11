"""Headless Claude Code harness: run claude -p with the plugin, parse stream-json."""
import json
import os
import subprocess
from dataclasses import dataclass, field
from collections.abc import Sequence
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRUB = ("CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_MESSAGING_SOCKET", "CLAUDE_CODE_MESSAGING_TOKEN",
         "CLAUDE_CODE_BRIDGE_SESSION_ID", "CLAUDE_CODE_CHILD_SESSION", "CLAUDE_CODE_ENTRYPOINT",
         "CLAUDE_CODE_PLUGIN_DIRS", "SUPERLITE_SESSION_ID", "SUPERLITE_STATE_DIR", "CLAUDE_ENV_FILE",
         "T3CODE_THREAD_ID", "T3CODE_CLI_PATH")


class HarnessError(RuntimeError):
    pass


@dataclass
class Session:
    init: dict = field(default_factory=dict)
    hooks: list = field(default_factory=list)
    events: list = field(default_factory=list)
    result: dict = field(default_factory=dict)
    cost_usd: float = 0.0
    text: str = ""
    skipped: int = 0

    def hook_outputs(self, event: str) -> list:
        return [h.get("output", "") for h in self.hooks if h.get("hook_event") == event]


def scrubbed_env(extra: dict | None = None) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in SCRUB}
    env.update(extra or {})
    return env


def parse_stream(lines: list, stderr: str = "") -> Session:
    s = Session()
    for line in lines:
        try:
            ev = json.loads(line)
        except ValueError:
            s.skipped += 1
            continue
        if not isinstance(ev, dict):
            s.skipped += 1
            continue
        s.events.append(ev)
        if ev.get("type") == "system" and ev.get("subtype") == "init":
            s.init = ev
        elif ev.get("type") == "system" and ev.get("subtype") == "hook_response":
            s.hooks.append(ev)
        elif ev.get("type") == "result":
            s.result = ev
    if not s.result:
        raise HarnessError("no result event; stderr tail: " + stderr[-500:])
    s.cost_usd = float(s.result.get("total_cost_usd") or 0)
    s.text = s.result.get("result") or ""
    return s


def run_headless(prompt: str, *, cwd: Path, model: str = "haiku", allowed_tools: Sequence[str] = (),
                 settings: dict | None = None, env: dict | None = None, max_turns: int = 6,
                 timeout: int = 300) -> Session:
    cmd = ["claude", "-p", prompt, "--output-format", "stream-json", "--verbose",
           "--include-hook-events", "--setting-sources", "", "--plugin-dir", str(REPO_ROOT),
           "--model", model, "--max-turns", str(max_turns)]
    if settings is not None:
        path = Path(cwd) / ".e2e-settings.json"
        path.write_text(json.dumps(settings))
        cmd += ["--settings", str(path)]
    if allowed_tools:
        cmd += ["--allowedTools", *allowed_tools]
    p = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                       timeout=timeout, cwd=cwd, env=scrubbed_env(env))
    return parse_stream(p.stdout.splitlines(), p.stderr)
