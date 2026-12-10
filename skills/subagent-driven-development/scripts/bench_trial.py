"""One benchmark trial: a task copied into a sealed repository, the root session launched in it on an account, then
collected, scored and cleaned up. Stdlib only."""
# Complexity notation:
#   f = files of the task's start folder, L = lines of the root's stream
from __future__ import annotations  # O(1)
from pathlib import Path  # O(1)
from typing import Any  # O(1)
import json  # O(1)
import os  # O(1)
import re  # O(1)
import shutil  # O(1)
import subprocess  # O(1)
import sys  # O(1)

HERE = Path(__file__).resolve().parent  # O(1)
sys.path.insert(0, str(HERE.parents[2] / "bench"))  # O(1)

import accounts  # noqa: E402  O(1)
import bench_collect  # noqa: E402  O(1)
import bench_events  # noqa: E402  O(1)
import bench_process  # noqa: E402  O(1)
import golden_seal  # noqa: E402  O(1)
import harness  # noqa: E402  O(1)
import run_config  # noqa: E402  O(1)
from bench_record import TrialMeta, TrialRecord, score_trial  # noqa: E402  O(1)

SL = str(HERE / "sl")  # O(1)
GIT = ("git", "-c", "user.name=bench", "-c", "user.email=bench@localhost")  # O(1)


def _home() -> Path:  # O(1)
    return Path(os.environ.get("SUPERLITE_HOME") or Path.home() / ".superlite")  # O(1)


def _git(cwd: Path, *args: str, env: dict[str, str] | None = None) -> str:  # O(git)
    r = subprocess.run([*GIT, *args], cwd=cwd, env=env or golden_seal._env(), capture_output=True, text=True, check=True)  # noqa: SLF001 | O(git)
    return r.stdout  # O(out)


def make_work(task: Path, work: Path) -> Path:  # O(f)
    """`work/work`: a repository on `main` with the task's start files in one commit and no remote."""
    repo = Path(work) / "work"  # O(1)
    start = Path(task) / "start"  # O(1)
    if start.is_dir():  # O(1)
        shutil.copytree(start, repo)  # O(f)
    else:  # O(1)
        repo.mkdir(parents=True)  # O(1)
    _git(repo, "init", "-q", "-b", "main")  # O(1)
    _git(repo, "add", "-A")  # O(f)
    _git(repo, "commit", "-q", "--allow-empty", "-m", "start")  # O(f)
    return repo  # O(1)


def trial_env(account_dir: str) -> dict[str, str]:  # O(env)
    """The sealed environment of golden runs without the caller's T3 and harness identity and the `clean_env` drops."""
    seal = golden_seal._env()  # noqa: SLF001 | O(env)
    dropped = set(harness.clean_env()) ^ set(os.environ)  # the keys `clean_env` removes from this process's environment | O(env)
    env = {k: v for k, v in seal.items() if k not in dropped and not k.startswith("T3CODE_") and k != "SUPERLITE_HARNESS"}  # O(env)
    if not accounts.is_default_dir(account_dir):  # O(1)
        env["CLAUDE_CONFIG_DIR"] = account_dir  # O(1)
    return env  # O(1)


def _spec(task: Path) -> dict[str, Any]:  # O(file)
    return json.loads((Path(task) / "task.json").read_text(encoding="utf-8"))  # type: ignore[no-any-return]  # O(file)


def _claude_version(env: dict[str, str]) -> str | None:  # O(1) plus a process
    try:  # O(1)
        r = subprocess.run(["claude", "--version"], env=env, capture_output=True, text=True, timeout=30)  # O(1)
    except (OSError, subprocess.TimeoutExpired):  # O(1)
        return None  # O(1)
    m = re.search(r"\d+\.\d+\.\d+\S*", r.stdout)  # O(len)
    return m.group(0) if m else (r.stdout.strip() or None)  # O(1)


def _plugin_id(plugin: Path) -> tuple[str, bool]:  # O(git)
    try:  # O(1)
        v = str(json.loads((plugin / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")).get("version", "?"))  # O(file)
    except (OSError, ValueError):  # O(1)
        v = "?"  # O(1)
    env = golden_seal._env()  # noqa: SLF001 | O(env)
    sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=plugin, env=env, capture_output=True, text=True)  # O(1)
    dirty = subprocess.run(["git", "status", "--porcelain"], cwd=plugin, env=env, capture_output=True, text=True)  # O(1)
    s = sha.stdout.strip()  # O(1)
    return (f"{v}+{s}" if sha.returncode == 0 and s else v), bool(dirty.returncode == 0 and dirty.stdout.strip())  # O(1)


def stamp(plugin: Path, task: Path) -> dict[str, Any]:  # O(1) plus processes
    """The stamp fields of design section 2 for one task."""
    spec = _spec(task)  # O(file)
    ident, dirty = _plugin_id(Path(plugin))  # O(git)
    return {"plugin": ident, "dirty": dirty, "models": {"root": run_config.resolve()["lead"]["model"]},  # O(1)
            "claude_code": _claude_version(harness.clean_env()), "backend": "pane" if spec.get("fleet") else "in-process",  # O(1)
            "turn_limit": spec.get("max_turns"), "time_limit_s": spec.get("time_limit_s")}  # O(1)


def _cmd(task: Path, plugin: Path) -> list[str]:  # O(file)
    spec = _spec(task)  # O(file)
    lead = run_config.resolve()["lead"]  # O(1)
    prompt = (Path(task) / "prompt.md").read_text(encoding="utf-8")  # O(file)
    cmd: list[str] = ["claude", "-p", prompt, "--output-format", "stream-json", "--verbose", "--include-hook-events",  # O(1)
           "--setting-sources", "", "--plugin-dir", str(plugin), "--max-turns", str(spec["max_turns"]),  # O(1)
           "--allowedTools", ",".join(spec.get("allowed_tools") or []), "--model", str(lead["model"])]  # O(1)
    if lead.get("effort"):  # O(1)
        cmd += ["--effort", str(lead["effort"])]  # O(1)
    return cmd  # O(1)


def _worktrees(work: Path, env: dict[str, str]) -> list[Path]:  # O(w)
    r = subprocess.run(["git", "worktree", "list", "--porcelain"], cwd=work, env=env, capture_output=True, text=True)  # O(1)
    found = [Path(line[len("worktree "):]) for line in r.stdout.splitlines() if line.startswith("worktree ")]  # O(w)
    return found or [work]  # O(1)


def _events(text: str) -> list[dict[str, Any]]:  # O(L)
    out: list[dict[str, Any]] = []  # O(1)
    for line in text.splitlines():  # O(L)
        try:  # O(1)
            e = json.loads(line)  # O(line)
        except (ValueError, RecursionError):  # O(1)
            continue  # O(1)
        if isinstance(e, dict):  # O(1)
            out.append(e)  # O(1)
    return out  # O(L)


def _invalid_reason(code: int, timed_out: bool, stream: Path, errf: Path) -> str | None:  # O(L)
    """`account` for a login error, `spawn` for an exit before the init event, else None. Marks count only when the root ended with an error."""
    def read(p: Path) -> str:  # O(file)
        try:  # O(1)
            return p.read_text(encoding="utf-8", errors="replace")  # O(file)
        except OSError:  # O(1)
            return ""  # O(1)
    evs = _events(read(stream))  # O(L)
    results = [e for e in evs if e.get("type") == "result"]  # O(L)
    failed = code != 0 or bool(results and results[-1].get("is_error"))  # O(1)
    if not failed:  # O(1)
        return None  # O(1)
    texts = [str(results[-1].get("result") or "") if results else "", read(errf)]  # O(1)
    if any(accounts.sign_in_screen(t) for t in texts) or accounts.sign_in_screen(read(stream)):  # O(L)
        return "account"  # O(1)
    init = any(e.get("type") == "system" and e.get("subtype") == "init" for e in evs)  # O(L)
    return "spawn" if code != 0 and not init and not timed_out else None  # O(1)


def _weights(plugin: Path) -> dict[str, Any]:  # O(file)
    try:  # O(1)
        w = json.loads((plugin / "bench" / "capabilities" / "weights.json").read_text(encoding="utf-8"))  # O(file)
    except (OSError, ValueError):  # O(1)
        return {}  # O(1)
    return w if isinstance(w, dict) else {}  # O(1)


def _invalid(run_id: str, slot: tuple[str, int, int], spec: dict[str, Any], st: dict[str, Any], reason: str) -> TrialRecord:  # O(1)
    name, repeat, attempt = slot  # O(1)
    score, status = score_trial([], reason)  # O(1)
    return TrialRecord(run_id=run_id, attempt=attempt, task=name, task_version=int(spec.get("version", 0)),  # O(1)
                       capability=int(spec.get("capability", 0)), tier=str(spec.get("tier", "")), repeat=repeat,  # O(1)
                       stamp=st, checkpoints=[], score=score, status=status, invalid_reason=reason, nodes=[])  # O(1)


def run_trial(task: Path, slot: tuple[str, int, int], run_id: str, plugin: Path, account: tuple[str, str]) -> TrialRecord:  # O(f + L)
    """Run one trial of `task` in a sealed copy on `account` (name, config folder) and return its scored record."""
    task, plugin = Path(task), Path(plugin)  # O(1)
    spec = _spec(task)  # O(file)
    name, repeat, attempt = slot  # O(1)
    tdir = _home() / "bench" / "runs" / run_id / f"{name}.{repeat}.{attempt}"  # O(1)
    shutil.rmtree(tdir, ignore_errors=True)  # a folder here has no ledger row: an interrupted attempt's leftovers | O(size)
    tdir.mkdir(parents=True)  # O(1)
    stream, errf = tdir / "stream.jsonl", tdir / "stderr.txt"  # O(1)
    env = trial_env(account[1])  # O(env)
    st = stamp(plugin, task)  # O(1) plus processes
    work = tdir / "work"  # O(1)
    done: TrialRecord | None = None  # O(1)
    try:  # O(1)
        work = make_work(task, tdir)  # O(f)
        if (task / "setup.py").is_file():  # O(1)
            bench_events.load_module(task / "setup.py").setup(work)  # O(setup)
        before = _worktrees(work, env)  # the trees after setup.py: one of these is never judged as the model's work | O(w)
        folders = [Path(p) / ".superlite" for p in before]  # O(w)
        for sd in folders:  # O(w)
            sd.mkdir(parents=True, exist_ok=True)  # O(1)
        for sd in folders:  # O(w)
            subprocess.run([SL, "fleet", "placement", "local", "--plan", str(sd)], cwd=work, env=env,  # O(1)
                           capture_output=True, text=True, check=True)  # O(1)
        try:  # O(1)
            res = bench_process.run_measured(_cmd(task, plugin), env, work, float(spec["time_limit_s"]), stdout=stream, stderr=errf)  # O(t)
        except OSError:  # O(1)
            return _invalid(run_id, slot, spec, st, "spawn")  # O(1)
        reason = _invalid_reason(int(res["returncode"]), bool(res.get("timed_out")), stream, errf)  # O(L)
        if reason == "spawn":  # O(1)
            return _invalid(run_id, slot, spec, st, "spawn")  # O(1)
        cfg = None if accounts.is_default_dir(account[1]) else account[1]  # O(1)
        process = {k: res.get(k) for k in ("cpu_s", "peak_mem_bytes", "method")}  # O(1)
        meta = TrialMeta(run_id, slot, st, process, reason, str(plugin), cfg)  # O(1)
        rec = bench_collect.collect_trial(stream, [work / ".superlite"], work, task, meta, _weights(plugin), before)  # O(L)
        done = rec  # O(1)
        return rec  # O(1)
    finally:  # O(1)
        golden_seal.cleanup(work)  # the workspace and fleet state must still exist | O(size)
        if done is not None and done.status == "success":  # O(1)
            shutil.rmtree(tdir, ignore_errors=True)  # O(size)
