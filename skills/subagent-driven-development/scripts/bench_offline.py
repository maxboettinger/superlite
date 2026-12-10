"""Offline capabilities 4, 8 and 12 of the capability benchmark: existing `sl` tools run on a stub plan in a temporary copy. Stdlib only."""
# Complexity notation:
#   n = tasks of the stub plan (3), process spawn = one python child per tool call, which dominates wall time
from __future__ import annotations  # O(1)
from pathlib import Path  # O(1)
import os  # O(1)
import subprocess  # O(1)
import sys  # O(1)
import tempfile  # O(1)

from bench_record import Checkpoint  # O(1)

CORRECTION = "Ruling: every new helper name starts with zz7_"  # O(1)
_TIMEOUT_S = 60  # O(1)
_SNIPPET = """
import sys
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1])
import corrections, findings, fleet_io
root = Path(".").resolve()
kind = sys.argv[2]
if kind == "review":
    print(fleet_io.review_brief(Path(".superlite"), "plan.md", ["T1"], "/x/sl", "/x"))
else:
    task = SimpleNamespace(id="T1", owns=["src/t1.py"], cmd=None)
    item = {"id": "F-T1-1", "file": "src/t1.py", "line": 1, "problem": "p", "fix": "x", "tier": 1, "label": "FR1"}
    print(findings.brief_text("/x/sl", Path("plan.md"), task, [item], 1, checkpoints={}, root=root, corr=corrections.section(root)))
"""  # O(1)


def stub_plan(t1_min: int = 20, t2_min: int = 10, t3_min: int = 5) -> str:  # O(1)
    """Three tasks: T1 and T2 ready at once, T3 blocked by T1; the longest Est. time is offered first."""
    head = "# Stub Plan\n\n**Goal:** offline benchmark stub.\n\n```mermaid\n%% taskgraph\nflowchart LR\n  T1 --> T3\n```\n"  # O(1)
    body = "".join(f"\n### T{i} task {i} · Complexity 3 (O-1) · Est. context 40k\n**Owns:** src/t{i}.py, tests/test_t{i}.py\n**Est. time:** {m} min\n"  # O(n)
                   for i, m in ((1, t1_min), (2, t2_min), (3, t3_min)))  # O(n)
    return head + body  # O(1)


def _env(home: Path) -> dict[str, str]:  # O(env)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SUPERLITE_STATE_DIR", "GIT_")) and k != "PYTHONPATH"}  # a caller's PYTHONPATH would import another checkout's tools | O(env)
    env["SUPERLITE_HOME"] = str(home)  # O(1)
    return env  # O(1)


def _run(args: list[str], cwd: Path) -> tuple[int, str]:  # O(1) + process spawn
    try:  # O(1)
        cp = subprocess.run([sys.executable, *args], cwd=cwd, env=_env(cwd / ".home"), capture_output=True, text=True, timeout=_TIMEOUT_S)  # O(1) + spawn
    except (OSError, subprocess.SubprocessError):  # O(1)
        return 1, ""  # O(1)
    return cp.returncode, cp.stdout  # O(1)


def _offered(scripts: Path, plan: Path, committed: str = "") -> list[str] | None:  # O(1) + spawn
    rc, out = _run([str(scripts / "next_tasks.py"), "--plan", plan.name, "--committed", committed], plan.parent)  # O(1) + spawn
    return out.split() if rc == 0 else None  # O(n)


def _cp(id_: str, ok: bool) -> Checkpoint:  # O(1)
    return Checkpoint(id_, ok, 1.0 if ok else 0.0, 1.0, False)  # O(1)


def dispatch_checkpoints(scripts: Path, plan: Path) -> list[Checkpoint]:  # O(1) + spawn
    """Capability 4: both ready tasks are offered, the blocked one is not, and the order matches the plan's T1, T2."""
    got = _offered(scripts, plan)  # O(1) + spawn
    return [_cp("D1", got is not None and {"T1", "T2"} <= set(got)), _cp("D2", got is not None and "T3" not in got),  # O(n)
            _cp("D3", got is not None and got[:2] == ["T1", "T2"])]  # O(1)


def resume_checkpoints(scripts: Path, plan: Path) -> list[Checkpoint]:  # O(1) + spawn
    """Capability 8: with T1 committed T2 and T3 are offered and T1 is not; with all committed nothing is left."""
    got = _offered(scripts, plan, "T1")  # O(1) + spawn
    end = _offered(scripts, plan, "T1,T2,T3")  # O(1) + spawn
    return [_cp("U1", got is not None and {"T2", "T3"} <= set(got)), _cp("U2", got is not None and "T1" not in got),  # O(n)
            _cp("U3", end == [])]  # O(1)


def corrections_checkpoints(scripts: Path, work: Path) -> list[Checkpoint]:  # O(1) + spawn
    """Capability 12: the added correction reaches the prime, a review brief and a fix brief."""
    corr = work / "docs" / "superlite" / "corrections.md"  # O(1)
    corr.parent.mkdir(parents=True, exist_ok=True)  # O(1)
    corr.write_text(f"# Corrections\n\n- {CORRECTION}\n", encoding="utf-8")  # O(1)
    (work / ".superlite").mkdir(exist_ok=True)  # O(1)
    (work / ".superlite" / "progress.md").write_text("- commit T1 abc1234 first\n", encoding="utf-8")  # O(1)
    rc, _ = _run([str(scripts / "build_prime.py"), "--plan", "plan.md", "--out", "out/prime.md"], work)  # O(1) + spawn
    prime = work / "out" / "prime.md"  # O(1)
    k1 = rc == 0 and prime.is_file() and CORRECTION in prime.read_text(encoding="utf-8")  # O(file)
    ok = []  # O(1)
    for kind in ("review", "fix"):  # O(1)
        rc, out = _run(["-c", _SNIPPET, str(scripts), kind], work)  # O(1) + spawn
        ok.append(rc == 0 and CORRECTION in out)  # O(out)
    return [_cp("K1", k1), _cp("K2", ok[0]), _cp("K3", ok[1])]  # O(1)


def run_offline(root: Path) -> dict[str, list[Checkpoint]]:  # O(1) + spawn
    """The three offline capabilities against the scripts of `root`, each in a fresh temporary copy of the stub plan."""
    scripts = Path(root) / "skills" / "subagent-driven-development" / "scripts"  # O(1)
    out: dict[str, list[Checkpoint]] = {}  # O(1)
    steps = (("dispatch-order", lambda w: dispatch_checkpoints(scripts, w / "plan.md")),  # O(1)
             ("resume", lambda w: resume_checkpoints(scripts, w / "plan.md")),  # O(1)
             ("corrections", lambda w: corrections_checkpoints(scripts, w)))  # O(1)
    for key, fn in steps:  # O(1)
        with tempfile.TemporaryDirectory(prefix="bench-offline-") as td:  # O(1)
            work = Path(td)  # O(1)
            (work / "plan.md").write_text(stub_plan(), encoding="utf-8")  # O(1)
            out[key] = fn(work)  # O(1) + spawn
    return out  # O(1)
