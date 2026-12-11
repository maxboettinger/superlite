#!/usr/bin/env python3
from __future__ import annotations
import argparse
import functools
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path
from datetime import datetime, timezone
from typing import Any

HERE = str(Path(__file__).resolve().parent)
if HERE not in sys.path and "layer_store" not in sys.modules:  # tests load this file by path, so the sibling script is not importable yet; run_tests loads it first
    sys.path.insert(0, HERE)
import layer_store  # noqa: E402

SAFE_CASE = re.compile(r"[A-Za-z0-9._-]+")
LAYERS = ("unit", "headless", "tui", "evals", "bench")
KEYWORDS = ("CLAUDE_CODE_FORK_SUBAGENT", "agent_summary")
SKIP_SCAN = ("docs/plans/", "scripts/test_layers.py", "tests/scripts/")
EXCLUDED = ("evals/results/", ".superlite/")
MARKERS = ("stable.json", "prime.md", "pool.json")
MANIFESTS = (".*-plugin/*.json", "package.json")  # a version bump alone must not move a layer
VERSION = re.compile(r'"version"\s*:\s*"[^"]*"')
SL = "bash skills/subagent-driven-development/scripts/sl"
MATRIX = {
    "unit": (["skills/**/scripts/**", "hooks/**", "tests/scripts/**", "tests/bench/**", "bench/*.py", "scripts/*.py", "skills/**/*.py", "tests/**/*.py", "bench/**/*.py", "tools/**/*.py", "src/**", "pyproject.toml", "uv.lock"], []),
    "headless": (["hooks/**", "skills/**", "agents/**", "commands/**", ".claude-plugin/**", "tests/e2e/harness.py", "tests/e2e/test_headless.py"], ["skills/**/scripts/**"]),
    "tui": (["hooks/session-start", "hooks/hooks.json", "tests/e2e/tui_driver.py", "tests/e2e/test_tui.py"], []),
    "evals": (["skills/*/SKILL.md", "commands/**", "agents/**", "evals/**"], []),
    "bench": (["hooks/**", "skills/**/*.md", "agents/**", "commands/**", ".claude-plugin/**", "tools/bench/**", "bench/capabilities/**", "bench/harness.py", "bench/taskmetrics.py"], ["bench/capabilities/baseline.json"]),
}
DEFAULT_UNIT_WAIT = 540.0
NO_RESULT = re.compile(r"^tests: no result yet after (\S+) s(?: \(([^)\r\n]*)\))?; run again: (.+)$", re.M)
PID_PART = re.compile(r"\bpid (\d+) still running\b")
SESSION_LINES = 200  # transcript lines read for the session start (#914)
SESSION_BYTES = 1_000_000  # characters read for it
SESSION_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")  # an id that is safe as a file name (#1873)
KEPT_BASELINES = 20  # newest session baselines kept


def unit_command(wait: float) -> str:
    return f"{SL} run_tests --full --background && {SL} run_tests --wait --timeout {wait:g}"


COMMANDS = {
    "unit": unit_command(DEFAULT_UNIT_WAIT),
    "headless": f"{SL} run_tests --fast tests/e2e/test_headless.py",
    "tui": f"{SL} run_tests --fast tests/e2e/test_tui.py",
    "evals": "bash scripts/evals.sh",
    "bench": f"{SL} bench run --tier light --reps 1",
}


@functools.lru_cache(maxsize=None)  # each glob compiles once: matches() runs per file and layer
def to_regex(pattern: str) -> re.Pattern[str]:
    parts = re.split(r"(\*\*|\*)", pattern)
    body = "".join(".*" if p == "**" else "[^/]*" if p == "*" else re.escape(p) for p in parts)
    return re.compile(body + r"\Z")


def matches(layer: str, path: str) -> bool:
    if path.startswith(EXCLUDED):
        return False
    include, exclude = MATRIX[layer]
    return any(to_regex(g).match(path) for g in include) and not any(to_regex(g).match(path) for g in exclude)


def layers_for(paths: list[str], diffs: dict[str, str] | None = None) -> list[str]:
    hit = set()
    for path in paths:
        path = path.replace("\\", "/")
        hit.update(layer for layer in LAYERS if matches(layer, path))
        if diffs and any(k in diffs.get(path, "") for k in KEYWORDS):
            hit.add("tui")
    return [layer for layer in LAYERS if layer in hit]


def repo_files(root: Path) -> list[str]:
    out = []
    for args in (["ls-files", "-z"], ["ls-files", "-z", "--others", "--exclude-standard"]):
        r = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)
        out += [p for p in r.stdout.split("\0") if p]
    return sorted({p.replace("\\", "/") for p in out if not p.startswith(EXCLUDED)})


def read_text(path: Path) -> str:
    try:
        return path.read_bytes()[:1_000_000].decode("utf-8", "ignore")
    except OSError:
        return ""


def existing_files(root: Path) -> list[str]:  # the repository's files that exist on disk: one listing shared by every layer of one check
    return [p for p in repo_files(root) if (root / p).is_file()]


def layer_files(layer: str, root: Path, files: list[str] | None = None) -> list[str]:
    files = existing_files(root) if files is None else files
    chosen = [p for p in files if matches(layer, p)]
    if layer == "tui":
        extra = [p for p in files if p not in chosen and not p.startswith(SKIP_SCAN) and any(k in read_text(root / p) for k in KEYWORDS)]
        chosen = sorted(chosen + extra)
    return chosen


def is_manifest(path: str) -> bool:
    return any(to_regex(g).match(path) for g in MANIFESTS)


def content_digest(path: str, data: bytes, keyword_lines: bool = False) -> str:
    if keyword_lines:
        text = data[:1_000_000].decode("utf-8", "ignore")
        lines = [line for line in text.splitlines() if any(k in line for k in KEYWORDS)]
        return hashlib.sha256("\n".join(lines).encode("utf-8", "surrogateescape")).hexdigest()
    if is_manifest(path):
        data = VERSION.sub('"version": ""', data.decode("utf-8", "surrogateescape")).encode("utf-8", "surrogateescape")
    return hashlib.sha256(data).hexdigest()


def file_digest(path: str, root: Path, keyword_lines: bool = False) -> str:
    if keyword_lines:
        try:
            return content_digest(path, (root / path).read_bytes(), True)
        except OSError:
            return content_digest(path, b"", True)
    return content_digest(path, (root / path).read_bytes())


def layer_digests(layer: str, root: Path, files: list[str] | None = None) -> dict[str, str]:
    root = Path(root)
    return {p: file_digest(p, root, layer == "tui" and not matches(layer, p)) for p in layer_files(layer, root, files)}


def hash_digests(digests: dict[str, str]) -> str:
    digest = hashlib.sha256()
    for path, value in sorted(digests.items()):
        digest.update(path.encode() + b"\0" + value.encode() + b"\0")
    return digest.hexdigest()


def layer_hash(layer: str, root: Path) -> str:
    return hash_digests(layer_digests(layer, root))


def checkout_key(root: Path) -> str:
    return str(Path(root).resolve())


def stale_detail(state: Path, layer: str, digests: dict[str, str], checkout: str | None = None) -> str:
    changed = layer_store.changed_files(state, layer, digests, checkout=checkout) if layer_store.has_manifest(state, layer, checkout=checkout) else []
    return names_detail(changed)


def names_detail(changed: list[str]) -> str:
    if not changed:
        return "no green stamp"
    return ", ".join(changed[:5]) + (f" (+{len(changed) - 5} more)" if len(changed) > 5 else "")


def stamp_detail(digest: str, rec: dict[str, Any]) -> str:
    red = rec.get("red")
    names = ", ".join(str(r) for r in red) if isinstance(red, list) and red else "none"
    return f"{digest[:12]} at {rec.get('at', '')}, red: {names}, ruling: {rec.get('ruling', '')}"


def red_cases(path: Path) -> list[str]:
    data = layer_store.read_json(path)
    data = data if isinstance(data, dict) else {}
    suite, cases = data.get("suite"), data.get("cases")
    threshold = suite.get("threshold", 1.0) if isinstance(suite, dict) else 1.0
    threshold = threshold if isinstance(threshold, (int, float)) and not isinstance(threshold, bool) else 1.0
    out = []
    for case in cases if isinstance(cases, list) else []:
        agg = case.get("aggregates") if isinstance(case, dict) else None
        score = agg.get("score") if isinstance(agg, dict) else None
        if isinstance(case, dict) and (not isinstance(score, (int, float)) or isinstance(score, bool) or score < threshold):
            out.append(str(case.get("name")))
    return out


def evals_red(results: Path) -> list[str]:
    last = results / "last.json"
    out = []
    for name in red_cases(last):
        retry = results / f"retry-{name}.json"
        try:
            fresh = bool(SAFE_CASE.fullmatch(name)) and retry.is_file() and retry.stat().st_mtime >= last.stat().st_mtime
        except OSError:
            fresh = False
        data = layer_store.read_json(retry) if fresh else None
        cases = data.get("cases") if isinstance(data, dict) else None
        listed = isinstance(cases, list) and any(isinstance(c, dict) and str(c.get("name")) == name for c in cases)
        if not (listed and name not in red_cases(retry)):
            out.append(name)
    return out


def git_out(root: Path, *args: str) -> str | None:
    try:
        r = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)
    except OSError:
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def default_pin(root: Path) -> tuple[str, str] | None:  # the default branch's remote ref and its commit
    named = git_out(root, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD")
    for ref in ([named] if named else []) + ["origin/main", "origin/master"]:
        commit = git_out(root, "rev-parse", "--verify", "-q", f"{ref}^{{commit}}")
        if commit:
            return ref, commit
    return None


def default_ref(root: Path) -> str | None:
    pin = default_pin(Path(root))
    return pin[0] if pin else None


def ref_digests(root: Path, commit: str, layer: str, paths: list[str]) -> dict[str, str | None]:  # a path git was not asked about or could not answer is left out
    asked = [p for p in paths if "\n" not in p and "\r" not in p]
    if not asked:
        return {}
    stdin = b"".join(f"{commit}:{p}\n".encode("utf-8", "surrogateescape") for p in asked)
    try:
        r = subprocess.run(["git", "cat-file", "--batch"], cwd=root, input=stdin, capture_output=True)
    except OSError:
        return {}
    if r.returncode != 0:
        return {}
    out, pos = r.stdout, 0
    got: dict[str, str | None] = {}
    for path in asked:
        end = out.find(b"\n", pos)
        head = out[pos:end].split(b" ") if end >= 0 else []
        if end < 0 or len(head) < 2:
            break
        if head[-1] == b"missing":
            got[path] = None
            pos = end + 1
            continue
        if len(head) != 3 or not head[2].isdigit():
            break
        size = int(head[2])
        data = out[end + 1:end + 1 + size]
        if len(data) < size:
            break
        pos = end + 1 + size + 1
        if head[1] != b"blob":
            got[path] = None
            continue
        keyword = layer == "tui" and not matches(layer, path)
        digest = content_digest(path, data, keyword)
        has_line = any(k in data[:1_000_000].decode("utf-8", "ignore") for k in KEYWORDS) if keyword else True
        got[path] = digest if has_line else None
    return got


def main_equal(root: Path, layer: str, digests: dict[str, str], changed: list[str], ref: str | None) -> list[str]:  # the changed files whose content is the default branch's
    if ref is None or not changed:
        return []
    there = ref_digests(Path(root), ref, layer, changed)
    return [p for p in changed if p in there and (there[p] == digests[p] if p in digests else there[p] is None)]


def split_changed(root: Path, state: Path, layer: str, digests: dict[str, str], checkout: str, pins: dict[str, Any]) -> tuple[list[str], list[str], list[str]]:  # changed files, those equal to the default branch, the rest
    if not layer_store.has_manifest(state, layer, checkout=checkout):
        return [], [], []
    changed = layer_store.changed_files(state, layer, digests, checkout=checkout)
    if not changed:
        return [], [], []
    if "pin" not in pins:
        pins["pin"] = default_pin(Path(root))
    pin = pins["pin"]
    equal = set(main_equal(root, layer, digests, changed, pin[1] if pin else None))
    return changed, [p for p in changed if p in equal], [p for p in changed if p not in equal]


def layer_states(root: Path, state: Path) -> list[tuple[str, str, str]]:
    out = []
    checkout = checkout_key(root)
    files = existing_files(Path(root))  # one git listing for all layers
    pins: dict[str, Any] = {}
    for layer in LAYERS:
        digests = layer_digests(layer, Path(root), files)
        digest = hash_digests(digests)
        if not digests:
            out.append((layer, "none", ""))
        elif layer_store.is_green(state, layer, digest):
            rec = layer_store.stamp_of(state, layer, digest)
            out.append((layer, "green", digest[:12]) if rec is None else (layer, "stamped", stamp_detail(digest, rec)))
        elif layer_store.running(state, layer, digest):
            out.append((layer, "running", "run in progress"))
        else:
            changed, equal, rest = split_changed(root, state, layer, digests, checkout, pins)
            if equal and not rest:
                base = hash_digests(layer_store.manifest_of(layer_store.layer_entry(state, layer), checkout))
                rec = layer_store.stamp_of(state, layer, base)
                note = f"({len(equal)} files as on {pins['pin'][0]})"
                out.append((layer, "green", f"{base[:12]} {note}") if rec is None else (layer, "stamped", f"{stamp_detail(base, rec)} {note}"))
            else:
                out.append((layer, "stale", names_detail(rest if equal else changed)))
    return out


def stale_changes(root: Path, state: Path) -> dict[str, list[str]]:  # each stale layer's files changed since this checkout's last green run, all its files without one (#914)
    checkout = checkout_key(root)
    out = {}
    files = existing_files(Path(root))  # one git listing for all layers
    pins: dict[str, Any] = {}
    for layer in LAYERS:
        digests = layer_digests(layer, Path(root), files)
        digest = hash_digests(digests)
        if not digests or layer_store.is_green(state, layer, digest) or layer_store.running(state, layer, digest):
            continue
        changed, equal, rest = split_changed(root, state, layer, digests, checkout, pins)
        if equal and not rest:
            continue
        out[layer] = rest or sorted(digests)
    return out


def stale_layers(root: Path, state: Path) -> list[str]:
    return list(stale_changes(root, state))


def session_start(transcript: object) -> float | None:  # epoch of the first timestamp in the Stop input's transcript, None when unknown (#914)
    if not isinstance(transcript, str) or not transcript:
        return None
    try:
        with open(transcript, encoding="utf-8", errors="ignore") as fh:
            read = 0
            for _ in range(SESSION_LINES):
                line = fh.readline(SESSION_BYTES - read)
                if not line:
                    return None
                read += len(line)
                try:
                    entry = json.loads(line)
                except ValueError:
                    entry = None
                ts = entry.get("timestamp") if isinstance(entry, dict) else None
                if isinstance(ts, str):
                    return iso_epoch(ts)
                if read >= SESSION_BYTES:  # readline(0) would read without a limit
                    return None
    except OSError:
        return None
    return None


def iso_epoch(ts: str) -> float | None:
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).timestamp()


def changed_since(root: Path, paths: list[str], start: float) -> bool:  # a path written, moved or removed at or after start; a removed one through its nearest existing folder (#914)
    root = Path(root)
    for path in paths:
        p = root / path
        try:
            while not p.exists() and p != root and p.parent != p:
                p = p.parent
            st = p.stat()
        except OSError:
            return True
        if max(st.st_mtime, st.st_ctime) >= start:
            return True
    return False


def baseline_path(state: Path, sid: object) -> Path | None:  # None for an id that is no safe file name
    if not isinstance(sid, str) or not SESSION_ID.fullmatch(sid):
        return None
    return state.parent / "sessions" / f"{sid}.json"


def raw_digest(root: Path, path: str) -> str | None:  # None when the file is gone; any other read error raises
    try:
        return hashlib.sha256((root / path).read_bytes()).hexdigest()[:16]
    except (FileNotFoundError, NotADirectoryError, IsADirectoryError):  # a file replaced by a folder is gone from the layer too
        return None


def mtime_or_zero(path: Path) -> float:  # a file a concurrent prune unlinked sorts oldest
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def record_baseline(root: Path, state: Path, sid: object) -> None:  # the content of every repository file at the session's start, so one in no layer now, as after a dropped tui keyword, still compares equal; written once per session id (#1873)
    path = baseline_path(state, sid)
    if path is None or path.exists():
        return
    try:  # a read or write error or a concurrent prune leaves the session without a baseline, never a crashed hook
        layer_store.write_json(path, {"root": checkout_key(root), "files": {p: raw_digest(root, p) for p in existing_files(root)}})
        others = sorted((p for p in path.parent.glob("*.json") if p != path), key=mtime_or_zero, reverse=True)
        for old in others[KEPT_BASELINES - 1:]:
            old.unlink(missing_ok=True)
    except OSError:
        return


def changed_from_baseline(root: Path, state: Path, sid: object, paths: list[str]) -> bool | None:  # whether a path's content differs from the session's baseline, None without a readable one for this checkout
    path = baseline_path(state, sid)
    if path is None:
        return None
    try:
        data = layer_store.read_json(path)
        files = data.get("files")
        if data.get("root") != checkout_key(root) or not isinstance(files, dict):
            return None
        return any(raw_digest(root, p) != files.get(p) for p in set(paths))
    except Exception:  # the mtime rule decides, never silence
        return None


def write_stamp(root: Path, state: Path, layer: str, digests: dict[str, str] | None = None, stamp: dict[str, Any] | None = None) -> None:  # digests taken before a run keep a file changed during it unstamped
    digests = layer_digests(layer, Path(root)) if digests is None else digests
    layer_store.record_green(state, layer, hash_digests(digests), digests, checkout=checkout_key(root), stamp=stamp)


def toplevel(cwd: str) -> Path:
    r = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=cwd, capture_output=True, text=True)
    return Path(r.stdout.strip() or cwd)


def cmd_check(args: argparse.Namespace, root: Path, state: Path) -> int:
    if not args.hook:
        stale = [f"{layer} stale: {detail}" for layer, status, detail in layer_states(root, state) if status == "stale"]
        print("\n".join(stale)) if stale else None
        return 2 if stale else 0
    try:
        return hook_check(args)
    except Exception:
        return 0


def hook_check(args: argparse.Namespace) -> int:
    try:
        data = {} if sys.stdin.isatty() else json.loads(sys.stdin.read(1_000_000) or "{}")
        data = data if isinstance(data, dict) else {}
    except ValueError:
        data = {}
    if data.get("stop_hook_active") or os.environ.get("SUPERLITE_TEST_LAYERS") == "off" or os.environ.get("SUPERLITE_FLEET_WORKER"):  # a fleet worker is tested by its coordinator (#919)
        return 0
    root = Path(args.root) if args.root else toplevel(str(data.get("cwd") or os.getcwd()))
    state = Path(args.state) if args.state else layer_store.store_path(root)
    if any((root / ".superlite" / m).exists() for m in MARKERS):
        return 0
    if data.get("hook_event_name") == "SessionStart":
        if data.get("source") in ("startup", "clear"):  # a resumed or compacted session has already changed files
            record_baseline(root, state, data.get("session_id"))
        return 0
    changes = stale_changes(root, state)
    if not changes:
        return 0
    paths = [p for found in changes.values() for p in found]
    changed = changed_from_baseline(root, state, data.get("session_id"), paths)
    if changed is None:  # no baseline: the file times decide
        start = session_start(data.get("transcript_path"))
        changed = start is None or changed_since(root, paths, start)
    if not changed:
        return 0  # the session changed no file of a stale layer: a reviewer is not gated on earlier changes (#914)
    names = " ".join(changes)
    reason = f"{names} not run since the last change: run `python3 scripts/test_layers.py run {names}` or `stamp <layer> --ruling \"<why>\"` (status: python3 scripts/test_layers.py status)"
    print(json.dumps({"decision": "block", "reason": reason}))
    return 0


def still_running(output: str) -> tuple[int | None, str, str] | None:
    m = NO_RESULT.search(output)
    if m is None:
        return None
    pid = PID_PART.search(m.group(2) or "")
    return (int(pid.group(1)) if pid else None, str(m.group(1)), str(m.group(3)))


def unit_wait(args: argparse.Namespace) -> float:
    if args.wait is not None:
        return float(args.wait)
    try:
        env = float(os.environ.get("SUPERLITE_UNIT_WAIT", ""))
    except ValueError:
        return DEFAULT_UNIT_WAIT
    return env if env > 0 else DEFAULT_UNIT_WAIT


def pending_wait(state: Path, layer: str, before: str) -> dict[str, Any] | None:  # the newest unit run record still pending for these exact digests, with its wait command
    if layer != "unit":
        return None
    found = [r for r in layer_store.runs(state, layer) if r.get("digest") == before and layer_store.resumable(r)]
    return found[-1] if found else None


POLL_S = 1.0


def live_holder(state: Path, layer: str, before: str) -> int | None:  # the pid of another live run of this layer recorded with these exact digests and no wait, oldest first
    if layer == "unit":
        return None
    for rec in layer_store.runs(state, layer):
        pid = rec.get("pid")
        if rec.get("digest") != before or "wait" in rec:
            continue
        if isinstance(pid, int) and not isinstance(pid, bool) and pid > 0 and pid != os.getpid() and layer_store.pid_alive(pid):
            return pid
    return None


def holds_run(state: Path, layer: str, before: str, pid: int) -> bool:  # a run record of the layer still names this pid and these digests
    return any(r.get("pid") == pid and r.get("digest") == before for r in layer_store.runs(state, layer))


def wait_for_exit(state: Path, layer: str, before: str, pid: int, wait: float) -> bool:  # True once the pid is gone or its lock record for the layer is, False at the deadline
    deadline = time.monotonic() + wait
    while layer_store.pid_alive(pid) and holds_run(state, layer, before, pid):
        left = deadline - time.monotonic()
        if left <= 0:
            return False
        time.sleep(min(POLL_S, left))
    return True


def cmd_run(args: argparse.Namespace, root: Path, state: Path) -> int:
    override = dict(item.split("=", 1) for item in (args.command_override or []))
    code, running = 0, False
    for layer in args.layers:
        if layer not in LAYERS:
            print(f"{layer}: unknown layer", file=sys.stderr)
            code = 1
            continue
        env = {**os.environ, **({"SUPERLITE_E2E": "1"} if layer in ("headless", "tui") else {})}
        digests = layer_digests(layer, root)
        before = hash_digests(digests)
        resumed = pending_wait(state, layer, before)
        was_green = layer_store.is_green(state, layer, before)  # read before the holder lookup: a stamp the holder writes after it is its own
        holder = None if resumed else live_holder(state, layer, before)
        if holder:
            print(f"{layer}: waiting on the run started earlier (pid {holder})", file=sys.stderr)
            secs = unit_wait(args)
            if not wait_for_exit(state, layer, before, holder, secs):
                print(f"{layer}: running (pid {holder} started earlier still runs after {secs:g} s; run `python3 scripts/test_layers.py run {layer}` again to wait on it)")
                running = True
            elif layer_store.is_green(state, layer, before):
                print(f"{layer}: green ({'green before' if was_green else 'stamped by'} the run of pid {holder} started earlier)")
            else:
                print(f"{layer}: red (the run of pid {holder} started earlier ended without a green stamp; run again to start a new run)")
                code = 1
            continue
        layer_store.start_run(state, layer, before, os.getpid())
        command = override.get(layer, unit_command(unit_wait(args)) if layer == "unit" else COMMANDS[layer])
        if resumed:
            print(f"{layer}: waiting on the run started earlier: {resumed['wait']}", file=sys.stderr)
            command = f"{resumed['wait']} --timeout {unit_wait(args):g}"
        try:
            r = subprocess.run(command, shell=True, cwd=root, env=env, capture_output=True, text=True)
            if r.returncode == 0:
                write_stamp(root, state, layer, digests)
        finally:
            layer_store.end_run(state, layer)
        wait = None if r.returncode == 0 else still_running(r.stdout + r.stderr)
        kept = wait[0] if wait else None  # the pid a still-running result records
        if wait and wait[0]:
            layer_store.start_run(state, layer, before, wait[0], wait=wait[2])  # publish the replacement before the resumed record goes, so a reader always finds a resumable one
        if resumed and resumed.get("pid") != kept:  # a resumed record stays visible until the result is known
            layer_store.end_run(state, layer, resumed.get("pid"))
        if r.returncode == 0:
            print(f"{layer}: green")
            continue
        text = r.stdout + r.stderr
        if wait:
            _pid, secs, rerun = wait
            print(f"{layer}: running (no result after {secs} s; run `python3 scripts/test_layers.py run {layer}` again to wait on this run and stamp it; see it: {rerun})")
            running = True
            continue
        print(f"{layer}: red")
        print("\n".join(text.splitlines()[-20:]), file=sys.stderr)
        code = 1
    return code or (4 if running else 0)


def cmd_stamp(args: argparse.Namespace, root: Path, state: Path) -> int:
    if args.layer not in LAYERS:
        print(f"{args.layer}: unknown layer", file=sys.stderr)
        return 1
    red = args.red if args.red is not None else evals_red(root / "evals" / "results") if args.layer == "evals" else []
    ruling = " ".join(args.ruling.split())
    write_stamp(root, state, args.layer, stamp={"ruling": ruling, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "red": red})
    progress = root / ".superlite" / "progress.md"
    progress.parent.mkdir(parents=True, exist_ok=True)
    with progress.open("a") as f:
        f.write(f"Ruling: skip {args.layer} - {args.ruling}\n")
    print(f"{args.layer}: stamped (red: {', '.join(red) if red else 'none'})")
    return 0


def cmd_status(args: argparse.Namespace, root: Path, state: Path) -> int:
    for layer, status, detail in layer_states(root, state):
        print(f"{layer} none" if status == "none" else f"{layer} {status} " + (f"({detail})" if status == "stale" else detail))
    return 0


def main(argv: list[str] | None = None) -> int:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root")
    common.add_argument("--state")
    parser = argparse.ArgumentParser(description="Map changes to test layers and stamp green runs.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", parents=[common]).add_argument("--hook", action="store_true")
    sub.add_parser("status", parents=[common])
    run = sub.add_parser("run", parents=[common])
    run.add_argument("layers", nargs="+")
    run.add_argument("--command-override", nargs="+")
    run.add_argument("--wait", type=float)
    stamp = sub.add_parser("stamp", parents=[common])
    stamp.add_argument("layer")
    stamp.add_argument("--ruling", required=True)
    stamp.add_argument("--red", nargs="*")
    args = parser.parse_args(argv)
    root = Path(args.root) if args.root else toplevel(os.getcwd())
    state = Path(args.state) if args.state else layer_store.store_path(root)
    return {"check": cmd_check, "status": cmd_status, "run": cmd_run, "stamp": cmd_stamp}[args.cmd](args, root, state)


if __name__ == "__main__":
    sys.exit(main())
