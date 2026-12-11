"""Offline capabilities 4, 8 and 12 of the capability benchmark: existing `sl` tools run on a stub plan in a temporary copy. Stdlib only."""
from __future__ import annotations
from pathlib import Path
import os
import subprocess
import sys
import tempfile

from tools.bench.bench_record import Checkpoint

CORRECTION = "Ruling: every new helper name starts with zz7_"
_TIMEOUT_S = 60
_SNIPPET = """
import sys
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1])
from superlite.fleet import io as fleet_io
from superlite.orchestrator import corrections
from superlite.workflow import findings
root = Path(".").resolve()
kind = sys.argv[2]
if kind == "review":
    print(fleet_io.review_brief(Path(".superlite"), "plan.md", ["T1"], "/x/sl", "/x"))
else:
    task = SimpleNamespace(id="T1", owns=["src/t1.py"], cmd=None)
    item = {"id": "F-T1-1", "file": "src/t1.py", "line": 1, "problem": "p", "fix": "x", "tier": 1, "label": "FR1"}
    print(findings.brief_text("/x/sl", Path("plan.md"), task, [item], 1, checkpoints={}, root=root, corr=corrections.section(root)))
"""


def stub_plan(t1_min: int = 20, t2_min: int = 10, t3_min: int = 5) -> str:
    """Three tasks: T1 and T2 ready at once, T3 blocked by T1; the longest Est. time is offered first."""
    head = "# Stub Plan\n\n**Goal:** offline benchmark stub.\n\n```mermaid\n%% taskgraph\nflowchart LR\n  T1 --> T3\n```\n"
    body = "".join(f"\n### T{i} task {i} · Complexity 3 (O-1) · Est. context 40k\n**Owns:** src/t{i}.py, tests/test_t{i}.py\n**Est. time:** {m} min\n"
                   for i, m in ((1, t1_min), (2, t2_min), (3, t3_min)))
    return head + body


def _env(home: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SUPERLITE_STATE_DIR", "GIT_")) and k != "PYTHONPATH"}  # a caller's PYTHONPATH would import another checkout's tools
    env["SUPERLITE_HOME"] = str(home)
    return env


def _run(args: list[str], cwd: Path) -> tuple[int, str]:
    try:
        cp = subprocess.run([sys.executable, *args], cwd=cwd, env=_env(cwd / ".home"), capture_output=True, text=True, timeout=_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError):
        return 1, ""
    return cp.returncode, cp.stdout


def _offered(root: Path, plan: Path, committed: str = "") -> list[str] | None:
    rc, out = _run([str(root / "hooks" / "_entry.py"), "next_tasks", "--plan", plan.name, "--committed", committed], plan.parent)
    return out.split() if rc == 0 else None


def _cp(id_: str, ok: bool) -> Checkpoint:
    return Checkpoint(id_, ok, 1.0 if ok else 0.0, 1.0, False)


def dispatch_checkpoints(root: Path, plan: Path) -> list[Checkpoint]:
    """Capability 4: both ready tasks are offered, the blocked one is not, and the order matches the plan's T1, T2."""
    got = _offered(root, plan)
    return [_cp("D1", got is not None and {"T1", "T2"} <= set(got)), _cp("D2", got is not None and "T3" not in got),
            _cp("D3", got is not None and got[:2] == ["T1", "T2"])]


def resume_checkpoints(root: Path, plan: Path) -> list[Checkpoint]:
    """Capability 8: with T1 committed T2 and T3 are offered and T1 is not; with all committed nothing is left."""
    got = _offered(root, plan, "T1")
    end = _offered(root, plan, "T1,T2,T3")
    return [_cp("U1", got is not None and {"T2", "T3"} <= set(got)), _cp("U2", got is not None and "T1" not in got),
            _cp("U3", end == [])]


def corrections_checkpoints(root: Path, work: Path) -> list[Checkpoint]:
    """Capability 12: the added correction reaches the prime, a review brief and a fix brief."""
    corr = work / "docs" / "superlite" / "corrections.md"
    corr.parent.mkdir(parents=True, exist_ok=True)
    corr.write_text(f"# Corrections\n\n- {CORRECTION}\n", encoding="utf-8")
    (work / ".superlite").mkdir(exist_ok=True)
    (work / ".superlite" / "progress.md").write_text("- commit T1 abc1234 first\n", encoding="utf-8")
    rc, _ = _run([str(root / "hooks" / "_entry.py"), "build_prime", "--plan", "plan.md", "--out", "out/prime.md"], work)
    prime = work / "out" / "prime.md"
    k1 = rc == 0 and prime.is_file() and CORRECTION in prime.read_text(encoding="utf-8")
    ok = []
    for kind in ("review", "fix"):
        rc, out = _run(["-c", _SNIPPET, str(root / "src"), kind], work)
        ok.append(rc == 0 and CORRECTION in out)
    return [_cp("K1", k1), _cp("K2", ok[0]), _cp("K3", ok[1])]


def run_offline(root: Path) -> dict[str, list[Checkpoint]]:
    """The three offline capabilities against the plugin checkout `root`, each in a fresh temporary copy of the stub plan."""
    root = Path(root)
    out: dict[str, list[Checkpoint]] = {}
    steps = (("dispatch-order", lambda w: dispatch_checkpoints(root, w / "plan.md")),
             ("resume", lambda w: resume_checkpoints(root, w / "plan.md")),
             ("corrections", lambda w: corrections_checkpoints(root, w)))
    for key, fn in steps:
        with tempfile.TemporaryDirectory(prefix="bench-offline-") as td:
            work = Path(td)
            (work / "plan.md").write_text(stub_plan(), encoding="utf-8")
            out[key] = fn(work)
    return out
