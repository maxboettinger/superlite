"""One benchmark trial: a task copied into a sealed repository, the root session launched in it on an account, then
collected, scored and cleaned up. Stdlib only."""
from __future__ import annotations
from pathlib import Path
from typing import Any
import json
import os
import re
import shutil
import subprocess
import sys

from tools import ROOT, SL

sys.path.insert(0, str(ROOT / "bench"))

from superlite.core import accounts  # noqa: E402
from tools.bench import bench_collect  # noqa: E402
from tools.bench import bench_events  # noqa: E402
from tools.bench import bench_process  # noqa: E402
from tools.golden import golden_seal  # noqa: E402
import harness  # noqa: E402
from superlite.core import run_config  # noqa: E402
from tools.bench.bench_record import TrialMeta, TrialRecord, score_trial  # noqa: E402

GIT = ("git", "-c", "user.name=bench", "-c", "user.email=bench@localhost")


def _home() -> Path:
    return Path(os.environ.get("SUPERLITE_HOME") or Path.home() / ".superlite")


def _git(cwd: Path, *args: str, env: dict[str, str] | None = None) -> str:
    r = subprocess.run([*GIT, *args], cwd=cwd, env=env or golden_seal._env(), capture_output=True, text=True, check=True)  # noqa: SLF001
    return r.stdout


def make_work(task: Path, work: Path) -> Path:
    """`work/work`: a repository on `main` with the task's start files in one commit and no remote."""
    repo = Path(work) / "work"
    start = Path(task) / "start"
    if start.is_dir():
        shutil.copytree(start, repo)
    else:
        repo.mkdir(parents=True)
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "start")
    return repo


def trial_env(account_dir: str) -> dict[str, str]:
    """The sealed environment of golden runs without the caller's T3 and harness identity and the `clean_env` drops."""
    seal = golden_seal._env()  # noqa: SLF001
    dropped = set(harness.clean_env()) ^ set(os.environ)  # the keys `clean_env` removes from this process's environment
    env = {k: v for k, v in seal.items() if k not in dropped and not k.startswith("T3CODE_") and k != "SUPERLITE_HARNESS"}
    if not accounts.is_default_dir(account_dir):
        env["CLAUDE_CONFIG_DIR"] = account_dir
    return env


def _spec(task: Path) -> dict[str, Any]:
    return json.loads((Path(task) / "task.json").read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def _claude_version(env: dict[str, str]) -> str | None:
    try:
        r = subprocess.run(["claude", "--version"], env=env, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r"\d+\.\d+\.\d+\S*", r.stdout)
    return m.group(0) if m else (r.stdout.strip() or None)


def _plugin_id(plugin: Path) -> tuple[str, bool]:
    try:
        v = str(json.loads((plugin / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")).get("version", "?"))
    except (OSError, ValueError):
        v = "?"
    env = golden_seal._env()  # noqa: SLF001
    sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=plugin, env=env, capture_output=True, text=True)
    dirty = subprocess.run(["git", "status", "--porcelain"], cwd=plugin, env=env, capture_output=True, text=True)
    s = sha.stdout.strip()
    return (f"{v}+{s}" if sha.returncode == 0 and s else v), bool(dirty.returncode == 0 and dirty.stdout.strip())


def stamp(plugin: Path, task: Path) -> dict[str, Any]:
    """The stamp fields of design section 2 for one task."""
    spec = _spec(task)
    ident, dirty = _plugin_id(Path(plugin))
    return {"plugin": ident, "dirty": dirty, "models": {"root": run_config.resolve()["lead"]["model"]},
            "claude_code": _claude_version(harness.clean_env()), "backend": "pane" if spec.get("fleet") else "in-process",
            "turn_limit": spec.get("max_turns"), "time_limit_s": spec.get("time_limit_s")}


def _cmd(task: Path, plugin: Path) -> list[str]:
    spec = _spec(task)
    lead = run_config.resolve()["lead"]
    prompt = (Path(task) / "prompt.md").read_text(encoding="utf-8")
    cmd: list[str] = ["claude", "-p", prompt, "--output-format", "stream-json", "--verbose", "--include-hook-events",
           "--setting-sources", "", "--plugin-dir", str(plugin), "--max-turns", str(spec["max_turns"]),
           "--allowedTools", ",".join(spec.get("allowed_tools") or []), "--model", str(lead["model"])]
    if lead.get("effort"):
        cmd += ["--effort", str(lead["effort"])]
    return cmd


def _worktrees(work: Path, env: dict[str, str]) -> list[Path]:
    r = subprocess.run(["git", "worktree", "list", "--porcelain"], cwd=work, env=env, capture_output=True, text=True)
    found = [Path(line[len("worktree "):]) for line in r.stdout.splitlines() if line.startswith("worktree ")]
    return found or [work]


def _events(text: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for line in text.splitlines():
        try:
            e = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(e, dict):
            out.append(e)
    return out


def _invalid_reason(code: int, timed_out: bool, stream: Path, errf: Path) -> str | None:
    """`account` for a login error, `spawn` for an exit before the init event, else None. Marks count only when the root ended with an error."""
    def read(p: Path) -> str:
        try:
            return p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
    evs = _events(read(stream))
    results = [e for e in evs if e.get("type") == "result"]
    failed = code != 0 or bool(results and results[-1].get("is_error"))
    if not failed:
        return None
    texts = [str(results[-1].get("result") or "") if results else "", read(errf)]
    if any(accounts.sign_in_screen(t) for t in texts) or accounts.sign_in_screen(read(stream)):
        return "account"
    init = any(e.get("type") == "system" and e.get("subtype") == "init" for e in evs)
    return "spawn" if code != 0 and not init and not timed_out else None


def _weights(plugin: Path) -> dict[str, Any]:
    try:
        w = json.loads((plugin / "bench" / "capabilities" / "weights.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return w if isinstance(w, dict) else {}


def _invalid(run_id: str, slot: tuple[str, int, int], spec: dict[str, Any], st: dict[str, Any], reason: str) -> TrialRecord:
    name, repeat, attempt = slot
    score, status = score_trial([], reason)
    return TrialRecord(run_id=run_id, attempt=attempt, task=name, task_version=int(spec.get("version", 0)),
                       capability=int(spec.get("capability", 0)), tier=str(spec.get("tier", "")), repeat=repeat,
                       stamp=st, checkpoints=[], score=score, status=status, invalid_reason=reason, nodes=[])


def run_trial(task: Path, slot: tuple[str, int, int], run_id: str, plugin: Path, account: tuple[str, str]) -> TrialRecord:
    """Run one trial of `task` in a sealed copy on `account` (name, config folder) and return its scored record."""
    task, plugin = Path(task), Path(plugin)
    spec = _spec(task)
    name, repeat, attempt = slot
    tdir = _home() / "bench" / "runs" / run_id / f"{name}.{repeat}.{attempt}"
    shutil.rmtree(tdir, ignore_errors=True)  # a folder here has no ledger row: an interrupted attempt's leftovers
    tdir.mkdir(parents=True)
    stream, errf = tdir / "stream.jsonl", tdir / "stderr.txt"
    env = trial_env(account[1])
    st = stamp(plugin, task)
    work = tdir / "work"
    done: TrialRecord | None = None
    try:
        work = make_work(task, tdir)
        if (task / "setup.py").is_file():
            bench_events.load_module(task / "setup.py").setup(work)
        before = _worktrees(work, env)  # the trees after setup.py: one of these is never judged as the model's work
        folders = [Path(p) / ".superlite" for p in before]
        for sd in folders:
            sd.mkdir(parents=True, exist_ok=True)
        for sd in folders:
            subprocess.run([SL, "fleet", "placement", "local", "--plan", str(sd)], cwd=work, env=env,
                           capture_output=True, text=True, check=True)
        try:
            res = bench_process.run_measured(_cmd(task, plugin), env, work, float(spec["time_limit_s"]), stdout=stream, stderr=errf)
        except OSError:
            return _invalid(run_id, slot, spec, st, "spawn")
        reason = _invalid_reason(int(res["returncode"]), bool(res.get("timed_out")), stream, errf)
        if reason == "spawn":
            return _invalid(run_id, slot, spec, st, "spawn")
        cfg = None if accounts.is_default_dir(account[1]) else account[1]
        process = {k: res.get(k) for k in ("cpu_s", "peak_mem_bytes", "method")}
        meta = TrialMeta(run_id, slot, st, process, reason, str(plugin), cfg)
        rec = bench_collect.collect_trial(stream, [work / ".superlite"], work, task, meta, _weights(plugin), before)
        done = rec
        return rec
    finally:
        golden_seal.cleanup(work)  # the workspace and fleet state must still exist
        if done is not None and done.status == "success":
            shutil.rmtree(tdir, ignore_errors=True)
