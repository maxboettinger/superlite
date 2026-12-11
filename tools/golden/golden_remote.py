#!/usr/bin/env python3
"""Run one golden attempt on a saved Herdr machine (`golden.py run --machine M`).

This machine pushes its commit as the plugin tree and a start commit at the case base (carrying the case JSON) to the host, starts
`golden.py attempt` there in a Herdr workspace (the host's own herdr, accounts and paths run the whole attempt), polls its output
file, then reads the row and the saved patch back. The host needs python3, git, uv, herdr, signed-in Claude accounts and the
superlite plugin installed. A remote attempt that gives no host row is one NOT RUN row (`started: False`).
"""
from __future__ import annotations

import json
import secrets
import shlex
import subprocess
import sys
import threading
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from superlite.fleet import remote as fr  # noqa: E402
from superlite.fleet import remote_worker as rw  # noqa: E402
from superlite.backends import herdr as hc  # noqa: E402
from superlite.workflow import remote_apply as ra  # noqa: E402
from superlite.core import state  # noqa: E402
from superlite.core import ship_tool  # noqa: E402
from superlite.testing import testcmd  # noqa: E402

POLL_S = 30  # seconds between two reads of the host's output file
SLACK_S = 2400  # on top of the lead's timeout: clone, the 600 s start, the 900 s hidden tests, cleanup
READ_TRIES = 5  # read errors in a row before the attempt gives up
PUSH_S = 600  # bound of a push
PATCH_CAP = 2 * 1024 * 1024  # bytes read back of a patch
ROW_CAP = 1024 * 1024  # bytes read back of the host row
PROBE_S = 120  # bound of the eval sandbox probe's polling; each read keeps fleet_remote.read's own 30 s timeout
PROBE_POLL_S = 2  # seconds between two reads of the probe output
SANDBOX_PROBE = '{ os=$(uname -s) && echo "os $os"; for t in bwrap socat; do command -v "$t" >/dev/null 2>&1 || echo "missing $t"; done; }'  # the OS name, then one line per missing tool
LAUNCH_REL = "tools/_launch.py"  # the tool launcher inside a host's plugin tree
_PLUGINS: dict[str, str] = {}  # machine label -> plugin tree on the host
_LOCK = threading.Lock()


class _NotRun(RuntimeError):  # the attempt ended with no host row
    pass


def _token() -> str:
    return secrets.token_hex(3)


def _word_spans(text: str) -> list[tuple[int, int]] | None:  # (start, end) of each shell word of `text`; None for an unterminated quote
    spans: list[tuple[int, int]] = []
    i, n = 0, len(text)
    while i < n:
        if text[i].isspace():
            i += 1
            continue
        start = i
        while i < n and not text[i].isspace():
            c = text[i]
            if c == "\\":
                i += 2
            elif c in "'\"":
                i += 1
                while i < n and text[i] != c:
                    i += 2 if (c == '"' and text[i] == "\\") else 1
                if i >= n:
                    return None
                i += 1
            else:
                i += 1
        spans.append((start, min(i, n)))
    return spans


def _portable_command(cmd: str, shims: set[str]) -> str | None:  # cmd with the shim word replaced by the ship tool's name, None when it has none or the word is not found unambiguously
    try:
        words = shlex.split(cmd)
    except ValueError:
        return None
    tool = ship_tool.name()
    i = testcmd.remote_at(words)
    if tool is None or i < 0 or words[i] not in shims:
        return None
    spans = _word_spans(cmd)
    if spans is None or len(spans) != len(words):
        return None
    for (a, b), w in zip(spans, words):
        try:
            if shlex.split(cmd[a:b]) != [w]:
                return None
        except ValueError:
            return None
    a, b = spans[i]
    if cmd[a:b] != words[i]:  # the word is written plain, with no quotes or escapes
        return None
    return cmd[:a] + tool + cmd[b:]


def shim_paths(src: Path) -> list[str]:  # the CI shim paths a config of `src` may name: src's own and its main checkout's (a seeded lead worktree)
    roots = [Path(src)]
    main = testcmd._main_checkout_root(Path(src))
    if main is not None:
        roots.append(main)
    tool = ship_tool.name()
    return [str(r / "scripts" / "ci" / tool) for r in roots] if tool else []


def portable_test_cmd(data: bytes, shims: Iterable[str]) -> bytes:  # test-cmd.json bytes for another machine: a word equal to one of the exact `shims` paths becomes the plain ship tool name
    shim_set = set(shims)
    try:
        text = data.decode("utf-8")
        cfg = json.loads(text)
    except ValueError:
        return data
    if not isinstance(cfg, dict):
        return data
    for key in ("test", "test_file"):
        value = cfg.get(key)
        new = _portable_command(value, shim_set) if isinstance(value, str) else None
        if new is None or not isinstance(value, str):
            continue
        for ascii_only in (False, True):  # the literal as the file spells it
            old_lit, new_lit = json.dumps(value, ensure_ascii=ascii_only), json.dumps(new, ensure_ascii=ascii_only)
            if text.count(old_lit) == 1:
                text = text.replace(old_lit, new_lit)
                break
    return text.encode("utf-8")


def _drop_ref(src: str | Path, ref: str) -> None:  # the local ref of the start commit; an error is ignored
    try:
        subprocess.run(["git", "-C", str(src), "update-ref", "-d", ref], capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        pass


def _plugin_tree(label: str) -> str:  # this checkout's commit on the host, pushed once per machine
    with _LOCK:
        if label not in _PLUGINS:
            _PLUGINS[label] = fr.plugin(label, rw.SUPERLITE_ROOT, PUSH_S)
        return _PLUGINS[label]


def _read_all(label: str, path: str, cap: int) -> bytes:  # a host file, read from growing offsets up to cap
    parts: list[bytes] = []
    offset = 0
    while offset <= cap:
        data = fr.read(label, path, offset)
        if not data:
            break
        parts.append(data)
        offset += len(data)
    return b"".join(parts)


def sandbox_why(out: str) -> str:  # "" when the host is not Linux or lacks no tool, else the refusal
    lines = out.splitlines()
    name = next((x[3:].strip() for x in lines if x.startswith("os ")), "")
    if not name:
        return "eval sandbox check failed: the probe printed no OS name"
    if name != "Linux":
        return ""
    tools = [x[8:].strip() for x in lines if x.startswith("missing ") and x[8:].strip()]
    if not tools:
        return ""
    return f"eval sandbox: {', '.join(tools)} not installed (claude plugin eval on Linux needs bwrap and socat)"


def sandbox(label: str) -> str:  # "" when the host has the tools Claude Code's eval sandbox needs, else why not
    ws = None
    try:
        tree = _plugin_tree(label)
        out = f"{tree}/.superlite/golden/probe-{secrets.token_hex(16)}.out"
        ws = rw.run_script(label, tree, SANDBOX_PROBE, out, "sl:golden probe")
        code, text = _poll(label, out, PROBE_S, threading.Event(), poll_s=PROBE_POLL_S, slack_s=0)
        if code != 0:
            last = (text.strip().splitlines() or [""])[-1]
            return f"eval sandbox check failed: probe exit {code}: {last}"
        return sandbox_why(text)
    except (_NotRun, fr.RemoteError, hc.HerdrError, OSError) as e:
        return f"eval sandbox check failed: {e}"
    finally:
        if ws is not None:
            rw.close_script(label, ws)


def ready(label: str) -> str:  # "" when the machine can run golden attempts, else why not
    if fr.tree_argv() is None:
        return f"no remote_tree command in {state.home() / 'machine.json'}"
    try:
        fr.target(label)
    except fr.RemoteError as e:
        return str(e)
    why = fr.check(label)
    return why or sandbox(label)


def _not_run(case: dict[str, Any], n: int, label: str, why: str, plugin: str) -> dict[str, Any]:
    return {"v": 1, "row": "golden", "case": case["id"], "attempt": n, "passed": False, "why": [f"machine {label}: {why}"], "warn": [],
            "lead_usd": 0.0, "total_usd": 0.0, "lead_turns": 0, "wall_min": 0.0, "started": False, "plugin": plugin, "machine": label}


def _poll(label: str, out: str, timeout_s: int, abort: threading.Event, poll_s: float | None = None, slack_s: int | None = None) -> tuple[int, str]:  # (exit code, output) of the host script
    poll_s = POLL_S if poll_s is None else poll_s  # read at call time, so a test may change POLL_S
    slack_s = SLACK_S if slack_s is None else slack_s
    end = time.monotonic() + timeout_s + slack_s
    errors = 0
    while True:
        try:
            res = rw.script_result(label, out)
            errors = 0
        except fr.RemoteError as e:
            errors += 1
            res = None
            if errors >= READ_TRIES:
                raise _NotRun(f"cannot read the host result: {e}") from None
        if res is not None:
            return res
        if abort.is_set():
            raise _NotRun("aborted")
        if time.monotonic() >= end:
            raise _NotRun(f"no result within {timeout_s + slack_s} s")
        abort.wait(poll_s)


def _bring_patch(label: str, tree: str, row: dict[str, Any], out_dir: str | Path | None) -> None:  # the host's patch into out_dir/golden; a gap is a warning
    name = row.get("patch")
    if not name:
        return
    row["patch"] = ""
    def warn(msg: str) -> None: row["warn"] = [*(row.get("warn") or []), f"no patch saved: {msg}"]  # noqa: E704
    if not isinstance(name, str) or name != Path(name).name or "\\" in name or not name.endswith(".patch"):
        warn(f"bad name {name}")
        return
    if out_dir is None:
        return
    try:
        data = _read_all(label, f"{tree}/.superlite/golden/{name}", PATCH_CAP)
    except fr.RemoteError as e:
        warn(f"cannot read it from {label}: {e}")
        return
    if not data:
        warn("it is empty or missing on the host")
        return
    d = Path(out_dir) / "golden"
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_bytes(data)
    row["patch"] = name


def attempt(label: str, case: dict[str, Any], src: Path, timeout_s: int, n: int, plugin: str, out_dir: str | Path | None, earlier: list[float], abort: threading.Event) -> dict[str, Any]:
    name = f"golden/{case['id']}-{n}-{_token()}"
    ref = f"refs/superlite/{name}"
    made = pushed = False
    ws = tree = None
    try:
        try:
            plugin_tree = _plugin_tree(label)
            blobs = {".superlite/golden/case.json": json.dumps(case).encode("utf-8")}
            tc = Path(src) / ".superlite" / "test-cmd.json"
            if tc.is_file():
                blobs[".superlite/test-cmd.json"] = portable_test_cmd(tc.read_bytes(), shim_paths(Path(src)))
            start = ra.start_commit(str(src), case.get("base", ""), [], blobs, ref)
            made = True
            tree = fr.push(label, str(src), name, start, [], PUSH_S)
            pushed = True
            g = f"{tree}/.superlite/golden"
            q = shlex.quote
            script = (f"python3 {q(f'{plugin_tree}/{LAUNCH_REL}')} golden attempt --case {q(g + '/case.json')} --n {n} --timeout {timeout_s} "
                      f"--out-dir {q(tree + '/.superlite')} --row {q(g + '/row.json')}")
            if earlier:
                script += f" --earlier {q(','.join(str(float(x)) for x in earlier))}"
            ws = rw.run_script(label, tree, script, f"{g}/attempt.out", f"sl:golden {case['id']}-{n}")
            code, text = _poll(label, f"{g}/attempt.out", timeout_s, abort)
            if code != 0:
                last = (text.strip().splitlines() or [""])[-1]
                raise _NotRun(f"host attempt exit {code}: {last}")
            try:
                row = json.loads(_read_all(label, f"{g}/row.json", ROW_CAP).decode("utf-8", errors="replace"))
                if not isinstance(row, dict):
                    raise ValueError("not an object")
            except ValueError as e:
                raise _NotRun(f"host row unreadable: {e}") from None
            row["plugin"], row["machine"] = plugin, label
            _bring_patch(label, tree, row, out_dir)
            return row
        except (fr.RemoteError, hc.HerdrError, RuntimeError, OSError, ValueError, KeyError) as e:
            return _not_run(case, n, label, str(e), plugin)
    finally:
        if ws is not None:
            rw.close_script(label, ws)
        if pushed:
            try:
                fr.drop(label, str(src), name)
            except fr.RemoteError as e:
                print(f"golden: tree {name} kept on {label}: {e}", file=sys.stderr)
        if made:
            _drop_ref(src, ref)
