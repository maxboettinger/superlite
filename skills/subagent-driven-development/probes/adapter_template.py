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
# Complexity notation:
#   n = length of the input text/body/stdin, o = bytes of output returned, E = cost of the project's own entry point
from __future__ import annotations  # O(1)
import atexit  # O(1)
import http.client  # O(1)
import json  # O(1)
import os  # O(1)
import shutil  # O(1)
import site  # O(1)
import subprocess  # O(1)
import sys  # O(1)
import tempfile  # O(1)
from pathlib import Path  # O(1)
from typing import TYPE_CHECKING  # O(1)

if TYPE_CHECKING:  # O(1)
    from collections.abc import Callable, Sequence  # O(1)

ROOT = Path(__file__).resolve().parents[2]  # O(1) .superlite/probes/adapter.py -> the project root; the regression copy rewrites this line
SANDBOX_DROP = ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN", "GH_CONFIG_DIR", "SSH_AUTH_SOCK", "SSH_AGENT_PID", "GIT_ASKPASS", "SSH_ASKPASS", "GIT_CONFIG_GLOBAL")  # O(1)
_SANDBOX: list[tuple[str, str]] = []  # O(1) (home, cwd) made once per process
_USER_BASE = site.getuserbase()  # O(1)

EXPECTED_ERRORS = (ValueError,)  # O(1)
GOOD_INPUT = "1"  # O(1)
GOOD_ARGS: list[str] = []  # O(1)
GOOD_STDIN = ""  # O(1)
GOOD_PATH = "/"  # O(1)

PORT = None  # O(1) set by the runner set by the runner

CLI = [sys.executable, "-m", "your_package"]  # O(1) edit: how to start the CLI; name files as str(ROOT / "..."), since run starts it in a scratch folder


def _timeout() -> float:  # O(1)
    # The runner sets this per probe (a run= entry's measured start-up included) so a CLI that hangs is stopped with its own children.
    return float(os.environ.get("SUPERLITE_PROBE_TIMEOUT", "5"))  # O(1) env lookup at call time


def call(text: str) -> object:  # O(E(n))
    from your_package import evaluate  # O(1) edit: the library entry point  # ty: ignore[import-not-found]  # template placeholder: each project's copy names its own package
    return evaluate(text)  # O(E(n))


def _sandbox() -> tuple[str, str]:  # O(1) first call, then O(1)
    if not _SANDBOX:  # O(1)
        box = os.environ.get("SUPERLITE_PROBE_SANDBOX")  # O(1)
        if box and os.path.isdir(box):  # O(1)
            top = tempfile.mkdtemp(prefix="run-", dir=box)  # O(1) the worker removes its folder
        else:  # O(1)
            top = tempfile.mkdtemp(prefix="probe-run-")  # O(1)
            atexit.register(shutil.rmtree, top, True)  # O(1)
        home, cwd = os.path.join(top, "home"), os.path.join(top, "cwd")  # O(1)
        os.mkdir(home)  # O(1)
        os.mkdir(cwd)  # O(1)
        _SANDBOX.append((home, cwd))  # O(1)
    return _SANDBOX[0]  # O(1)


def _sandbox_env(home: str, cwd: str) -> dict[str, str]:  # O(e) environment size
    env = {k: v for k, v in os.environ.items() if k not in SANDBOX_DROP and k != "OLDPWD"}  # O(e)
    env.setdefault("PYTHONUSERBASE", _USER_BASE)  # O(1) a --user install still imports
    env.update(HOME=home, XDG_CONFIG_HOME=os.path.join(home, ".config"), XDG_CACHE_HOME=os.path.join(home, ".cache"),  # O(1)
               XDG_DATA_HOME=os.path.join(home, ".local", "share"), XDG_STATE_HOME=os.path.join(home, ".local", "state"),  # O(1)
               PWD=cwd, GIT_TERMINAL_PROMPT="0", GIT_CONFIG_NOSYSTEM="1")  # O(1)
    if os.name == "nt":  # O(1)
        env.update(USERPROFILE=home, APPDATA=os.path.join(home, "AppData", "Roaming"), LOCALAPPDATA=os.path.join(home, "AppData", "Local"))  # O(1)
    return env  # O(1)


def run(args: Sequence[str], stdin: str | bytes) -> tuple[int, str, str]:  # O(n + o) + process spawn, in a scratch HOME and working folder without credential variables
    home, cwd = _sandbox()  # O(1)
    env = _sandbox_env(home, cwd)  # O(e)
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT / "src"), str(ROOT)] + ([os.environ["PYTHONPATH"]] if os.environ.get("PYTHONPATH") else []))  # O(1)
    p = subprocess.run(CLI + list(args), input=stdin if isinstance(stdin, bytes) else stdin.encode("utf-8", "surrogateescape"),  # O(n + o) + process spawn
                       capture_output=True, cwd=cwd, env=env, timeout=_timeout())  # O(1)
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")  # O(o)


def start_server() -> tuple[int, Callable[[], None]]:  # O(1) + thread spawn
    from your_package.server import create_server  # O(1) edit: factory that binds ("127.0.0.1", 0)  # ty: ignore[import-not-found]  # template placeholder: each project's copy names its own package
    import threading  # O(1)
    server = create_server(("127.0.0.1", 0))  # O(1)
    threading.Thread(target=server.serve_forever, daemon=True).start()  # O(1) thread spawn
    port: int = server.server_address[1]  # O(1)
    stop: Callable[[], None] = server.shutdown  # O(1)
    return port, stop  # O(1)


def request(method: str, path: str, body: str | bytes | None) -> tuple[int, object]:  # O(n + o) + network round trip
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=_timeout())  # O(1)
    try:  # O(1)
        if isinstance(body, str):  # O(1)
            body = body.encode("utf-8", "surrogateescape")  # O(n)
        conn.request(method, path, body=body)  # O(n) send
        resp = conn.getresponse()  # O(o) wait for server + read headers
        data = resp.read()  # O(o)
        try:  # O(1)
            parsed = json.loads(data) if data else None  # O(o)
        except ValueError:  # O(1)
            parsed = data[:200].decode("utf-8", "replace")  # O(1) capped at 200 bytes
        return resp.status, parsed  # O(1)
    finally:  # O(1)
        conn.close()  # O(1)
