"""Sealed lead start for golden runs: a clone with no remote, issues frozen as files, one lead started in it.

    golden_seal.seal(case, src, work)      clone src into work/<id> at the case base, write state and issue files
    golden_seal.start(clone, config)       `backlog_run.py start B1` in the clone
    golden_seal.wait(clone, timeout_s)     `backlog_run.py wait` in the clone, parsed to a state
    golden_seal.row(clone)                 the last batch row of the clone's batch-costs.jsonl
    golden_seal.worktree(clone)            the lead worktree path from the clone's state
    golden_seal.suite(clone)               the newest full-mode test summary of the lead worktree, {"passed": n, "failed": n}, None when none
    golden_seal.patch(wt, base)            the lead's change against the base as one patch text, "" on failure
    golden_seal.call(cmd, ...)             run one command, (exit code, output); a set `stop` event ends its process group
    golden_seal.cleanup(clone)             stop the fleets of the clone and of its worktrees, then remove it
    golden_seal.drop_gh()                  remove the one empty gh config folder of this process
"""
from __future__ import annotations

import atexit
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from tools import ENTRY

BATCH = "B1"
START_TIMEOUT = 600  # seconds a start may take
POLL_S = 0.5  # seconds between two looks at the stop event
KILL_S = 5  # seconds a stopped group gets before SIGKILL
STOP_TIMEOUT = 120  # seconds one fleet stop may take
ABORT = threading.Event()  # set when the run is stopped: running commands end


DROP_ENV = ("SUPERLITE_STATE_DIR", "GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN", "GH_HOST", "GH_CONFIG_DIR", "SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PID")
_GH_DIR: list[str] = []  # the empty gh config folder of this process, made on first use, removed by drop_gh and at exit
_EXIT: list[int] = []  # set once the exit hook is registered


_GH_LOCK = threading.Lock()  # parallel attempts share one folder


def drop_gh() -> None:  # the empty gh config folder goes at the end of a run and at exit, never left in the temp folder
    with _GH_LOCK:
        for d in _GH_DIR:
            shutil.rmtree(d, ignore_errors=True)


def _env() -> dict[str, str]:  # the caller's state folder, session id, Claude process id, tokens and stored gh login never reach the clone's tools (#1463)
    with _GH_LOCK:
        if not _GH_DIR or not Path(_GH_DIR[0]).is_dir():
            _GH_DIR[:] = [tempfile.mkdtemp(prefix="golden-gh-")]
            if not _EXIT:
                _EXIT.append(1)
                atexit.register(drop_gh)
        gh_dir = _GH_DIR[0]
    env = {k: v for k, v in os.environ.items() if k not in DROP_ENV and not k.startswith("SUPERLITE_FLEET_")}
    env["GH_CONFIG_DIR"] = gh_dir  # an empty config folder: gh has no file login; the macOS keychain login stays readable to `gh auth token` and the seal sets no invalid token (Max's decision, #1049)
    env["SUPERLITE_FEEDBACK_FILING"] = "off"  # a sealed eval run never files feedback
    return env


def _end(p: subprocess.Popen[str]) -> None:  # the whole process group: SIGTERM, then SIGKILL
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(p.pid, sig)
        except OSError:  # the group is gone already
            pass
        try:
            p.communicate(timeout=KILL_S)
        except (OSError, subprocess.TimeoutExpired):
            pass


def call(cmd: list[str], cwd: str | Path | None = None, timeout: float | None = None, env: dict[str, str] | None = None,
         stop: threading.Event | None = None, detach: bool = False) -> tuple[int, str]:  # 124 timeout, 127 OSError, 130 stopped
    where = str(cwd) if cwd else None
    try:
        if stop is None:
            r = subprocess.run(cmd, cwd=where, capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=timeout, env=env, start_new_session=detach)
            return r.returncode, (r.stdout + r.stderr).strip()
        if stop.is_set():
            return 130, "stopped"
        p = subprocess.Popen(cmd, cwd=where, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             encoding="utf-8", errors="replace", env=env, start_new_session=True)
    except subprocess.TimeoutExpired:
        return 124, "timeout"
    except OSError as e:
        return 127, str(e)
    end = None if timeout is None else time.monotonic() + timeout
    try:
        while True:
            try:
                out, err = p.communicate(timeout=POLL_S)
                return p.wait(), (out + err).strip()  # reaped by communicate
            except subprocess.TimeoutExpired:
                if stop.is_set():
                    _end(p)
                    return 130, "stopped"
                if end is not None and time.monotonic() >= end:
                    _end(p)
                    return 124, "timeout"
    except BaseException:  # a KeyboardInterrupt too: no command outlives its waiting thread
        _end(p)
        raise


def _run(cmd: list[str], cwd: str | Path | None = None, timeout: float | None = None,
         stop: threading.Event | None = None, detach: bool = False) -> tuple[int, str]:
    return call(cmd, cwd=cwd, timeout=timeout, env=_env(), stop=stop, detach=detach)


def _git(clone: Path, *args: str) -> None:
    rc, out = _run(["git", *args], cwd=clone)
    if rc != 0:
        raise RuntimeError(f"git {' '.join(args)}: {out}")


def _scrub(clone: Path) -> None:  # only main at the base stays: no later branch, tag or object holds the hidden tests
    rc, out = _run(["git", "for-each-ref", "--format=%(refname)"], cwd=clone)
    if rc != 0:
        raise RuntimeError(f"git for-each-ref: {out}")
    for ref in out.split():
        if ref != "refs/heads/main":
            _git(clone, "update-ref", "-d", ref)
    _git(clone, "reflog", "expire", "--expire=now", "--all")
    _git(clone, "gc", "-q", "--prune=now")


def _commit_base_patch(clone: Path, text: str) -> None:  # apply the case's base patch and commit it on main: no hooks, no signing
    f = clone / ".git" / "golden-base.patch"
    f.write_text(text, encoding="utf-8", newline="\n")
    try:
        _git(clone, "apply", "--index", str(f))
    finally:
        f.unlink(missing_ok=True)
    _git(clone, "-c", "user.name=superlite golden", "-c", "user.email=golden@superlite.invalid", "-c", "commit.gpgsign=false",
         "-c", "core.hooksPath=/dev/null", "commit", "-q", "--no-verify", "-m", "golden base patch")


def sealed_base(clone: Path, case: dict[str, Any]) -> str:  # the commit the lead starts from: the base, or the base plus its base patch; never raises
    try:
        text = (Path(clone) / ".superlite" / "golden" / "base").read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        return str(case["base"])
    return text if re.fullmatch(r"[0-9a-f]{40}", text) else str(case["base"])


def seal(case: dict[str, Any], src: Path, work: Path) -> Path:
    src, work = Path(src), Path(work)
    clone: Path = work / case["id"]
    if clone.exists():
        shutil.rmtree(clone, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)
    rc, out = _run(["git", "clone", "--no-hardlinks", "-q", str(src), str(clone)])
    if rc != 0:
        raise RuntimeError(f"git clone: {out}")
    _git(clone, "checkout", "-q", "-B", "main", case["base"])
    if case.get("base_patch"):
        try:  # a patch that does not apply leaves no half-sealed copy
            _commit_base_patch(clone, str(case["base_patch"]))
        except (RuntimeError, OSError):
            shutil.rmtree(clone, ignore_errors=True)
            raise
    _git(clone, "remote", "remove", "origin")
    _scrub(clone)
    sd = clone / ".superlite"
    issue_dir = sd / "golden" / "issues"
    issue_dir.mkdir(parents=True, exist_ok=True)
    rc, head = _run(["git", "rev-parse", "HEAD"], cwd=clone)
    if rc != 0:
        raise RuntimeError(f"git rev-parse HEAD: {head}")
    (sd / "golden" / "base").write_text(head + "\n", encoding="utf-8")
    for it in case["issues"]:
        (issue_dir / f"{it['number']}.md").write_text(f"# {it['title']}\n\n{it['body']}\n", encoding="utf-8")
    state = {"repo": "", "approved_ship": None, "sealed": {"issue_dir": str(issue_dir)},
             "titles": {str(it["number"]): it["title"] for it in case["issues"]},
             "batches": [{"id": BATCH, "topic": case["topic"], "issues": [it["number"] for it in case["issues"]],
                          "state": "planned", "files": []}]}
    (sd / "backlog.json").write_text(json.dumps(state, indent=2), encoding="utf-8")
    tc = Path(src) / ".superlite" / "test-cmd.json"
    if tc.is_file():
        shutil.copyfile(tc, sd / "test-cmd.json")
    return clone


def _script(clone: Path, *args: str) -> list[str]:
    return ["python3", str(ENTRY), "backlog_run", *args]


def start(clone: Path, config: str | None = None) -> dict[str, Any]:
    cmd = _script(clone, "start", BATCH) + (["--config", config] if config else [])
    rc, out = _run(cmd, cwd=clone, timeout=START_TIMEOUT, stop=ABORT)
    ok = rc == 0 and bool(re.search(rf"^{BATCH} running\b", out, re.M)) and "BLOCKED" not in out
    m = re.search(r"lead=(\S+)", out)
    return {"ok": ok, "lead": m.group(1) if ok and m else None, "out": out}


def wait(clone: Path, timeout_s: int = 5400) -> dict[str, str]:
    rc, out = _run(_script(clone, "wait", "--timeout", str(timeout_s)), cwd=clone, timeout=timeout_s + 120, stop=ABORT)
    if rc == 130:
        return {"state": "timeout", "reason": "stopped"}
    if rc == 124 or re.search(r"^TIMEOUT\s*$", out, re.M):
        return {"state": "timeout", "reason": ""}
    m = re.search(rf"^{BATCH} parked: (.*)$", out, re.M)
    if m:
        return {"state": "parked", "reason": m.group(1).strip()}
    m = re.search(rf"^{BATCH} needs_decision(?: question=(.*))?$", out, re.M)
    if m:
        return {"state": "needs_decision", "reason": (m.group(1) or "").strip()}
    return {"state": "done" if rc == 0 else "error", "reason": out[-300:]}


def row(clone: Path) -> dict[str, Any] | None:
    try:
        lines = (Path(clone) / ".superlite" / "batch-costs.jsonl").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    last: dict[str, Any] | None = None
    for ln in lines:
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        if isinstance(d, dict) and d.get("row") == "batch":
            last = d
    return last


def lead_cost(clone: Path) -> float:  # the lead's cost so far, from the same builder that writes the batch row
    try:
        from superlite.metrics import cost as batch_cost
        data = json.loads((Path(clone) / ".superlite" / "backlog.json").read_text(encoding="utf-8"))
        b = next(x for x in data.get("batches", []) if x.get("id") == BATCH)
        return float((batch_cost.build_row(Path(clone), b, "running").get("lead") or {}).get("cost_usd") or 0)
    except Exception:  # a cost lookup never ends a run
        return 0.0


def worktree(clone: Path) -> Path | None:
    try:
        data = json.loads((Path(clone) / ".superlite" / "backlog.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    for b in data.get("batches", []):
        if b.get("id") == BATCH and b.get("worktree"):
            return Path(b["worktree"])
    return None


def suite(clone: Path) -> dict[str, int] | None:  # the newest full run_tests summary of the lead: its worktree's .superlite/ or the clone's .superlite/runs/*/, read before cleanup
    wt = worktree(clone)
    files = list(Path(wt).glob(".superlite/test-summary*.json")) if wt else []
    files += list(Path(clone).glob(".superlite/runs/*/test-summary*.json"))  # `orchestrator end` moves a run's files into the main checkout's runs/
    best, best_t = None, -1.0
    for f in files:
        try:
            d = json.loads(f.read_text(encoding="utf-8", errors="replace"))
            t = f.stat().st_mtime
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and d.get("mode") == "full" and t > best_t:  # a fast, recorded or torn summary is no suite run
            best, best_t = d, t
    if best is None:
        return None
    return {"passed": int(best.get("passed") or 0), "failed": int(best.get("failed") or 0)}


PATCH_CAP = 2 * 1024 * 1024  # bytes of a saved patch


_PATCH_ERR: dict[str, str] = {}  # worktree -> first stderr line of the git step that failed


def _fail(wt: str | Path, r: subprocess.CompletedProcess[bytes]) -> None:
    lines = r.stderr.decode("utf-8", errors="replace").strip().splitlines()
    _PATCH_ERR[str(wt)] = lines[0][:200] if lines else f"git exit {r.returncode}"


def patch_error(wt: Path) -> str:  # why the last patch of wt gave "" ("" when it did not fail)
    return _PATCH_ERR.get(str(wt), "")


def patch(wt: Path, base: str) -> str:  # the lead's change against the base, tracked and new files, never .superlite/; "" on any failure
    tmp = None
    _PATCH_ERR.pop(str(wt), None)
    try:
        tmp = tempfile.mkdtemp(prefix="golden-idx-")
        env = _env()
        env["GIT_INDEX_FILE"] = str(Path(tmp) / "index")  # a throwaway index: the clone's own stays untouched
        for cmd in (["read-tree", base], ["add", "-A"], ["rm", "-r", "-q", "--cached", "--ignore-unmatch", ".superlite"]):  # an ignored .superlite makes an exclude pathspec fail
            r = subprocess.run(["git", *cmd], cwd=str(wt), capture_output=True, env=env, timeout=120)
            if r.returncode != 0:
                _fail(wt, r)
                return ""
        r = subprocess.run(["git", "diff", "--cached", "--binary", base], cwd=str(wt), capture_output=True, env=env, timeout=120)
        if r.returncode != 0:
            _fail(wt, r)
            return ""
        raw = r.stdout
        if len(raw) > PATCH_CAP:
            raw = raw[:PATCH_CAP].rsplit(b"\n", 1)[0] + b"\n... cut\n"
        return raw.decode("utf-8", errors="replace")
    except Exception as e:  # a patch never ends a run
        _PATCH_ERR[str(wt)] = f"{type(e).__name__}: {e}"[:200]
        return ""
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)


def cleanup(clone: Path) -> None:
    from superlite.workflow.worktree import PARENT  # the function `worktree` here shadows the module name
    clone = Path(clone)
    if not clone.exists():
        return

    def stop_fleet(sd: Path) -> int:  # detached: a signal to the run's group does not cut the stop
        return _run(["python3", str(ENTRY), "fleet", "stop", "--all", "--plan", str(sd)], cwd=clone, timeout=STOP_TIMEOUT, detach=True)[0]

    own = clone / ".superlite"  # the clone's own folder, never the caller's run
    first = stop_fleet(own)
    for sd in sorted((clone / PARENT).glob("*/.superlite")):  # the lead's own fleet
        if (sd / "fleet.json").is_file():
            stop_fleet(sd)
    if first != 0:
        stop_fleet(own)
    shutil.rmtree(clone, ignore_errors=True)
