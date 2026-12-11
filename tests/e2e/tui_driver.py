import itertools
import json
import os
import re
import shlex
import subprocess
import time
from collections.abc import Sequence
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
_COUNTER = itertools.count()
ISOLATE = ["CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_MESSAGING_SOCKET", "CLAUDE_CODE_MESSAGING_TOKEN", "CLAUDE_CODE_BRIDGE_SESSION_ID", "CLAUDE_CODE_CHILD_SESSION", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_PLUGIN_DIRS", "SUPERLITE_SESSION_ID", "SUPERLITE_STATE_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_AGENT", "CLAUDE_ENV_FILE"]
SUMMARY_KEYS = {"timer_fired": r"\[AgentSummary\] Timer fired", "forking": r"Forking for summary", "notes": r"Asking (?:\S+ )?for summary from", "stopped": r"Stopping summarization"}


class TuiError(RuntimeError):
    pass


def needs_trust(pane: str) -> bool:
    return "I trust this folder" in pane


def is_ready(pane: str) -> bool:
    prompt = re.search(r"^─{10,}\s*\n❯", pane, re.M) is not None
    return ("? for shortcuts" in pane or prompt) and not needs_trust(pane)


def summary_counts(log: str) -> dict:
    return {key: len(re.findall(pattern, log)) for key, pattern in SUMMARY_KEYS.items()}


class TuiSession:
    def __init__(self, cwd: Path, *, model: str = "haiku", allowed_tools: Sequence[str] = (), env: dict | None = None, ready_timeout: int = 90):
        self.cwd = Path(cwd)
        self.model = model
        self.allowed_tools = list(allowed_tools)
        self.env = dict(env or {})
        self.ready_timeout = ready_timeout
        self.socket = f"sl-e2e-{os.getpid()}-{next(_COUNTER)}"
        self.marker_path = self.cwd / "marker.txt"
        self.debug_path = self.cwd / "debug.log"
        self.settings_path = self.cwd / ".e2e-settings.json"

    @staticmethod
    def settings_json(marker_path: Path) -> dict:
        def hook(name: str) -> list:
            return [{"hooks": [{"type": "command", "command": f'echo {name} >> "$E2E_MARKER"'}]}]
        return {"hooks": {"Stop": hook("STOPPED"), "SubagentStop": hook("SUBAGENT_STOPPED")}}

    def _tmux(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["tmux", "-L", self.socket, *args], capture_output=True, text=True, timeout=30)

    def start(self) -> None:
        self.cwd.mkdir(parents=True, exist_ok=True)
        self.marker_path.touch()
        self.settings_path.write_text(json.dumps(self.settings_json(self.marker_path)))
        self._tmux("kill-server")
        prefix = ["env"] + [x for v in ISOLATE for x in ("-u", v)] + [f"E2E_MARKER={self.marker_path}"] + [f"{k}={v}" for k, v in self.env.items()]
        cmd = prefix + ["claude", "--model", self.model, "--plugin-dir", str(REPO_ROOT), "--setting-sources", "", "--settings", str(self.settings_path), "--debug-file", str(self.debug_path)]
        if self.allowed_tools:
            cmd += ["--allowedTools", *self.allowed_tools]
        shell = " ".join(shlex.quote(c) for c in cmd) + "; sleep 2"
        made = self._tmux("new-session", "-d", "-x", "180", "-y", "50", "-c", str(self.cwd), shell)
        if made.returncode != 0:
            raise TuiError(f"tmux new-session failed: {made.stderr}")
        deadline = time.monotonic() + self.ready_timeout
        pane = ""
        while time.monotonic() < deadline:
            pane = self.pane()
            if needs_trust(pane):
                self._tmux("send-keys", "Down")
                self._tmux("send-keys", "Enter")
            elif is_ready(pane):
                return
            time.sleep(1)
        raise TuiError(f"claude not ready after {self.ready_timeout}s; last pane:\n{pane}")

    def send(self, prompt: str) -> None:
        self._tmux("set-buffer", prompt)
        self._tmux("paste-buffer", "-p")
        time.sleep(1)
        self._tmux("send-keys", "Enter")

    def wait_marker(self, line: str, min_seconds: int = 0, timeout: int = 240) -> bool:
        begin = time.monotonic()
        while time.monotonic() - begin < timeout:
            lines = self.marker_path.read_text().splitlines() if self.marker_path.exists() else []
            if line in (x.strip() for x in lines) and time.monotonic() - begin >= min_seconds:
                return True
            time.sleep(2)
        return False

    def pane(self) -> str:
        return self._tmux("capture-pane", "-p").stdout

    def debug_log(self) -> str:
        return self.debug_path.read_text(errors="replace") if self.debug_path.exists() else ""

    def close(self) -> None:
        try:
            self._tmux("send-keys", "C-c")
            self._tmux("send-keys", "C-c")
        except Exception:
            pass
        finally:
            self._tmux("kill-server")

    def __enter__(self) -> "TuiSession":
        try:
            self.start()
        except BaseException:
            self.close()
            raise
        return self

    def __exit__(self, *exc) -> None:
        self.close()
