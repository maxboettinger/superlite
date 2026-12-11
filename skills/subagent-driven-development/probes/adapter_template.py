"""PYTHON ONLY: the probe runner and this adapter (also the one `pt_review.py adapter` generates, which provides
start_server, request and close for `serve=` entries) import the project's Python code. Other languages skip the probe
stage until they have their own adapter.
Probe adapter template. Copy to .superlite/probes/adapter.py and fill in what applies.

Define only the entry kinds the project has; probes for a missing kind are skipped.

  call(text)                 library entry: feed text, return a value, or raise one of
                             EXPECTED_ERRORS to reject it. Any other exception is a crash.
  run(args, stdin)           CLI entry: return (returncode, stdout, stderr). A negative or
                             0xC000xxxx return code, or a Traceback in stderr, is a crash.
                             Runs in a scratch HOME and working folder without credential variables.
  request(method, path, body)  server entry: return (status, parsed_json_or_None). The runner
                             sets PORT after calling start_server(); body is str, bytes or None.
  start_server()             start the server on port 0 and return (port, stop) where stop is a
                             callable or None; a server object with .server_address and
                             .shutdown() is accepted too. The runner starts one per worker,
                             health-checks it after every probe, and restarts it only if it died.

Generated adapters take expected errors from the Probe entry's `raises=`; a hand-written one lists
them in EXPECTED_ERRORS. The runner measures a run= entry's start-up and sets SUPERLITE_PROBE_TIMEOUT per probe.

Optional knobs: EXPECTED_ERRORS, GOOD_INPUT, GOOD_ARGS, GOOD_STDIN, GOOD_PATH (a stateless valid
use of each entry, used by the state probes), and health() -> bool.
"""
from __future__ import annotations
import atexit
import http.client
import json
import os
import shutil
import site
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

ROOT = Path(__file__).resolve().parents[2]  # .superlite/probes/adapter.py -> the project root; the regression copy rewrites this line
SANDBOX_DROP = ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN", "GH_CONFIG_DIR", "SSH_AUTH_SOCK", "SSH_AGENT_PID", "GIT_ASKPASS", "SSH_ASKPASS", "GIT_CONFIG_GLOBAL")
_SANDBOX: list[tuple[str, str]] = []
_USER_BASE = site.getuserbase()

EXPECTED_ERRORS = (ValueError,)
GOOD_INPUT = "1"
GOOD_ARGS: list[str] = []
GOOD_STDIN = ""
GOOD_PATH = "/"

PORT = None  # set by the runner set by the runner

CLI = [sys.executable, "-m", "your_package"]  # edit: how to start the CLI; name files as str(ROOT / "..."), since run starts it in a scratch folder


def _timeout() -> float:
    # The runner sets this per probe (a run= entry's measured start-up included) so a CLI that hangs is stopped with its own children.
    return float(os.environ.get("SUPERLITE_PROBE_TIMEOUT", "5"))  # env lookup at call time


def call(text: str) -> object:
    from your_package import evaluate  # edit: the library entry point  # ty: ignore[import-not-found]  # template placeholder: each project's copy names its own package
    return evaluate(text)


def _sandbox() -> tuple[str, str]:
    if not _SANDBOX:
        box = os.environ.get("SUPERLITE_PROBE_SANDBOX")
        if box and os.path.isdir(box):
            top = tempfile.mkdtemp(prefix="run-", dir=box)  # the worker removes its folder
        else:
            top = tempfile.mkdtemp(prefix="probe-run-")
            atexit.register(shutil.rmtree, top, True)
        home, cwd = os.path.join(top, "home"), os.path.join(top, "cwd")
        os.mkdir(home)
        os.mkdir(cwd)
        _SANDBOX.append((home, cwd))
    return _SANDBOX[0]


def _sandbox_env(home: str, cwd: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in SANDBOX_DROP and k != "OLDPWD"}
    env.setdefault("PYTHONUSERBASE", _USER_BASE)  # a --user install still imports
    env.update(HOME=home, XDG_CONFIG_HOME=os.path.join(home, ".config"), XDG_CACHE_HOME=os.path.join(home, ".cache"),
               XDG_DATA_HOME=os.path.join(home, ".local", "share"), XDG_STATE_HOME=os.path.join(home, ".local", "state"),
               PWD=cwd, GIT_TERMINAL_PROMPT="0", GIT_CONFIG_NOSYSTEM="1")
    if os.name == "nt":
        env.update(USERPROFILE=home, APPDATA=os.path.join(home, "AppData", "Roaming"), LOCALAPPDATA=os.path.join(home, "AppData", "Local"))
    return env


def run(args: Sequence[str], stdin: str | bytes) -> tuple[int, str, str]:  # process spawn, in a scratch HOME and working folder without credential variables
    home, cwd = _sandbox()
    env = _sandbox_env(home, cwd)
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT / "src"), str(ROOT)] + ([os.environ["PYTHONPATH"]] if os.environ.get("PYTHONPATH") else []))
    p = subprocess.run(CLI + list(args), input=stdin if isinstance(stdin, bytes) else stdin.encode("utf-8", "surrogateescape"),
                       capture_output=True, cwd=cwd, env=env, timeout=_timeout())
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


def start_server() -> tuple[int, Callable[[], None]]:
    from your_package.server import create_server  # edit: factory that binds ("127.0.0.1", 0)  # ty: ignore[import-not-found]  # template placeholder: each project's copy names its own package
    import threading
    server = create_server(("127.0.0.1", 0))
    threading.Thread(target=server.serve_forever, daemon=True).start()  # thread spawn
    port: int = server.server_address[1]
    stop: Callable[[], None] = server.shutdown
    return port, stop


def request(method: str, path: str, body: str | bytes | None) -> tuple[int, object]:
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=_timeout())
    try:
        if isinstance(body, str):
            body = body.encode("utf-8", "surrogateescape")
        conn.request(method, path, body=body)
        resp = conn.getresponse()  # wait for server + read headers
        data = resp.read()
        try:
            parsed = json.loads(data) if data else None
        except ValueError:
            parsed = data[:200].decode("utf-8", "replace")  # capped at 200 bytes
        return resp.status, parsed
    finally:
        conn.close()
