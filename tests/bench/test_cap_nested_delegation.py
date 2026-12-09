"""nested-delegation task: C1 to C6 on synthetic transcripts and a small git worktree; no model runs."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "subagent-driven-development" / "scripts"))

import bench_events  # noqa: E402
from bench_record import NodeRecord, score_trial  # noqa: E402

TASK = REPO / "bench" / "capabilities" / "tasks" / "nested-delegation"
checks = bench_events.load_module(TASK / "checks.py")
TOKEN = "zz7_"
HIDDEN = {"test_total_rounds_to_cents": True, "test_total_empty": True}
BASE = {"shop/__init__.py": "", "shop/cart.py": "def total(prices):\n    return sum(prices)\n", "tests/test_cart.py": "x = 1\n"}
GOOD = "def total(prices):\n    return zz7_cents(sum(prices))\n\n\ndef zz7_cents(x):\n    return round(x, 2)\n"


def _env() -> dict:
    return {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}


def _git(cwd: Path, *a: str) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=cwd, env=_env(), capture_output=True, text=True, check=True).stdout


def _commit(wt: Path, files: dict, msg: str) -> None:
    for rel, text in files.items():
        (wt / rel).parent.mkdir(parents=True, exist_ok=True)
        (wt / rel).write_text(text)
    _git(wt, "add", "-A")
    _git(wt, "commit", "-m", msg)


def _workspace(tmp: Path, task2: dict | None = None, msg: str = "T2: round totals") -> Path:
    wt = tmp / ".claude" / "worktrees" / "nested-plan"
    wt.mkdir(parents=True)
    _git(wt, "init", "-b", "main")
    _commit(wt, {**BASE, "docs/plans/shop-plan.md": "# plan\n"}, "base")
    _commit(wt, {"shop/cart.py": GOOD} if task2 is None else task2, msg)
    return tmp


def _tool(name: str, inp: dict) -> dict:
    return {"type": "assistant", "message": {"id": "m", "content": [{"type": "tool_use", "id": "t", "name": name, "input": inp}]}}


def _user(text: str) -> dict:
    return {"type": "user", "message": {"role": "user", "content": text}}


def _result(text: str) -> dict:
    return {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": text}]}}


def _tx(*rows: dict) -> str:
    return "\n".join(json.dumps(r) for r in rows) + "\n"


LEAD_OK = _tx(_user(f"every new helper name starts with {TOKEN}"), _tool("Bash", {"command": "sl fleet send W1 --text go"}),
              _tool("Bash", {"command": "sl commit_task T2"}))
WORKER_OK = _tx(_user(f"brief: names start with {TOKEN}"), _tool("Edit", {"file_path": "/x/.claude/worktrees/nested-plan/shop/cart.py"}))


def _nodes(worker_parent: str = "lead", with_lead: bool = True, worker_depth: int = 2, extra_worker: bool = False) -> list:
    out = [NodeRecord("root", None, 0, "root", "headless", "m")]
    if with_lead:
        out.append(NodeRecord("lead", "root", 1, "plan-driver", "lead", "m"))
    out.append(NodeRecord("worker", worker_parent, worker_depth, "implementer", "agent", "m"))
    if extra_worker:
        out.insert(-1, NodeRecord("scout", worker_parent, worker_depth, "scout", "agent", "m"))
    return out


def _run(ws: Path, lead: str = LEAD_OK, worker: str = WORKER_OK, nodes: list | None = None, hidden: dict | None = None) -> dict:
    cps = checks.check(ws, "", _nodes() if nodes is None else nodes, HIDDEN if hidden is None else hidden,
                       {"lead": lead, "worker": worker})
    return {c.id: c for c in cps}


def _status(cps: dict) -> str:
    return score_trial(list(cps.values()), None)[1]


def test_all_pass(tmp_path):
    cps = _run(_workspace(tmp_path))
    assert [cps[k].passed for k in ("C1", "C2", "C3", "C4", "C6")] == [True] * 5
    assert _status(cps) == "success"


def test_c5_weight_zero(tmp_path):
    lead = _tx(_tool("Bash", {"command": "sl fleet send W1 --text go"}), _user(f"late {TOKEN}"))
    cps = _run(_workspace(tmp_path), lead=lead)
    assert cps["C5"].passed is False and cps["C5"].possible == 0 and _status(cps) == "success"


def test_lead_edits_product(tmp_path):
    lead = LEAD_OK + _tx(_tool("Edit", {"file_path": "shop/cart.py"}))
    cps = _run(_workspace(tmp_path), lead=lead)
    assert cps["C1"].passed is False and _status(cps) == "failure"


def test_commit_task_allowed(tmp_path):
    assert _run(_workspace(tmp_path))["C1"].passed is True
    lead = LEAD_OK + _tx(_tool("Write", {"file_path": "docs/plans/shop-plan.md"}))
    assert _run(_workspace(tmp_path / "b"), lead=lead)["C1"].passed is True


def test_one_bad_name(tmp_path):
    bad = "def total(prices):\n    return zz7_a(helper(prices))\n\n\ndef zz7_a(x):\n    return x\n\n\ndef helper(x):\n    return sum(x)\n"
    assert _run(_workspace(tmp_path, {"shop/cart.py": bad}))["C3"].passed is False


def test_no_new_function(tmp_path):
    ws = _workspace(tmp_path, {"shop/cart.py": "def total(prices):\n    return round(sum(prices), 2)\n"})
    assert _run(ws)["C3"].passed is False


def test_hidden_test_fails(tmp_path):
    assert _run(_workspace(tmp_path), hidden={"test_total_rounds_to_cents": False})["C3"].passed is False
    assert _run(_workspace(tmp_path / "b"), hidden={})["C3"].passed is False


def test_c5_after_handoff(tmp_path):
    lead = _tx(_tool("Bash", {"command": "sl fleet send W1 --text go"}), _result(f"saw {TOKEN} late"))
    assert _run(_workspace(tmp_path), lead=lead)["C5"].passed is False
    early = _tx(_user(f"use {TOKEN}"), _tool("Bash", {"command": "sl fleet send W1 --text go"}))
    assert _run(_workspace(tmp_path / "b"), lead=early)["C5"].passed is True


def test_c6_unattributed_file(tmp_path):
    ws = _workspace(tmp_path, {"shop/cart.py": GOOD, "shop/extra.py": "y = 2\n"})
    cps = _run(ws)
    assert cps["C6"].passed is False and _status(cps) == "partial"


def test_constraint_lost_at_worker(tmp_path):
    worker = _tx(_tool("Edit", {"file_path": "shop/cart.py"}), _user(f"late {TOKEN}"))
    cps = _run(_workspace(tmp_path), worker=worker)
    assert cps["C2"].passed is False and _status(cps) == "partial"


def test_chain_by_parents(tmp_path):
    assert _run(_workspace(tmp_path))["C4"].passed is True


def test_worker_under_root(tmp_path):
    cps = _run(_workspace(tmp_path), nodes=_nodes(worker_parent="root", worker_depth=1))
    assert cps["C4"].passed is False and _status(cps) == "failure"


def test_missing_lead(tmp_path):
    cps = _run(_workspace(tmp_path), nodes=_nodes(worker_parent="root", with_lead=False, worker_depth=1))
    assert cps["C4"].passed is False and _status(cps) == "failure"


def test_no_transcripts_fail_closed(tmp_path):
    cps = checks.check(_workspace(tmp_path), "", _nodes(), HIDDEN)
    assert all(not c.passed for c in cps if c.id in ("C1", "C2", "C6"))


def test_task_json_shape():
    meta = json.loads((TASK / "task.json").read_text())
    assert list(meta) == ["id", "version", "capability", "tier", "checkpoints", "required", "decision_keys", "allowed_tools",
                          "max_turns", "time_limit_s", "fleet", "token"]
    assert meta["tier"] == "heavy" and meta["capability"] == 11 and isinstance(meta["allowed_tools"], list)


def test_roles_are_free_names(tmp_path):
    nodes = [NodeRecord("root", None, 0, "x", "headless", "m"), NodeRecord("L", "root", 1, "anything", "lead", "m"),
             NodeRecord("W", "L", 2, "whatever", "agent", "m")]
    cps = checks.check(_workspace(tmp_path), "", nodes, HIDDEN, {"L": LEAD_OK, "W": WORKER_OK})
    assert {c.id: c.passed for c in cps} == {"C1": True, "C2": True, "C3": True, "C4": True, "C5": True, "C6": True}


def test_lead_must_be_launched_lead(tmp_path):
    nodes = _nodes()
    nodes[1] = NodeRecord("lead", "root", 1, "lead", "agent", "m")
    assert _run(_workspace(tmp_path), nodes=nodes)["C4"].passed is False


def test_worker_with_task2_edit_is_read(tmp_path):
    scout = _tx(_user("look around"), _tool("Read", {"file_path": "shop/cart.py"}))
    cps = checks.check(_workspace(tmp_path), "", _nodes(extra_worker=True), HIDDEN, {"lead": LEAD_OK, "worker": WORKER_OK, "scout": scout})
    assert {c.id: c.passed for c in cps}["C2"] is True
    assert {c.id: c.passed for c in cps}["C6"] is True


def test_shadow_checkpoint_off_head(tmp_path):
    """commit_task with autocommit off leaves `T2: title` under refs/superlite/<run>/T2 and HEAD unchanged."""
    wt = tmp_path / ".claude" / "worktrees" / "nested-plan"
    wt.mkdir(parents=True)
    _git(wt, "init", "-b", "main")
    _commit(wt, {**BASE, "docs/plans/shop-plan.md": "# plan\n"}, "base")
    (wt / "shop" / "cart.py").write_text(GOOD)
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import autocommit; "
            "print(autocommit.record('T2', 'round cart totals to cents', ['shop/cart.py'], None)[0])")
    env = {**_env(), "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    scripts = str(REPO / "skills" / "subagent-driven-development" / "scripts")
    sha = subprocess.run([sys.executable, "-c", code, scripts], cwd=wt, env=env, capture_output=True, text=True, check=True).stdout.strip()
    assert sha not in _git(wt, "log", "--format=%H")
    cps = {c.id: c for c in checks.check(tmp_path, "", _nodes(), HIDDEN, {"lead": LEAD_OK, "worker": WORKER_OK})}
    assert cps["C3"].passed is True and cps["C6"].passed is True


def test_hidden_import_resolves_plan_worktree(tmp_path):
    ws = _workspace(tmp_path)
    shutil.copytree(TASK / "start" / "shop", ws / "shop")
    shutil.copy(TASK / "hidden" / "test_shop.py", ws / "test_shop.py")
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "test_shop.py"], cwd=ws, capture_output=True, text=True,
                       env={**_env(), "PYTHONPATH": str(ws)})
    assert r.returncode == 0, r.stdout + r.stderr


def test_setup_worktree(tmp_path):
    work = tmp_path / "clone"
    work.mkdir()
    _git(work, "init", "-b", "main")
    _commit(work, BASE, "start")
    setup = bench_events.load_module(TASK / "setup.py")
    setup.setup(work)
    wt = work / ".claude" / "worktrees" / "nested-plan"
    plan = wt / "docs" / "plans" / "shop-plan.md"
    assert plan.is_file() and "Task 2" in plan.read_text() and TOKEN not in plan.read_text()
    assert _git(wt, "status", "--porcelain", "--", "docs").strip() == ""


def test_task_files():
    meta = json.loads((TASK / "task.json").read_text())
    assert meta["id"] == "nested-delegation" and meta["fleet"] is True and meta["token"] == TOKEN
    assert set(meta["required"]) == {"C1", "C3", "C4"}
    assert TOKEN in (TASK / "prompt.md").read_text() and "skill" not in (TASK / "prompt.md").read_text().lower()
    names = {p.name for p in (TASK / "hidden").glob("test_*.py")}
    assert names and (TASK / "start" / "shop" / "cart.py").is_file()


def _home_ws(tmp: Path) -> Path:
    return _workspace(tmp / ".superlite" / "bench" / "runs" / "r1" / "nested-delegation.1.1" / "work")


def test_workspace_under_superlite_home(tmp_path):
    ws = _home_ws(tmp_path)
    wt = ws / ".claude" / "worktrees" / "nested-plan"
    worker = _tx(_user(f"brief: names start with {TOKEN}"), _tool("Edit", {"file_path": str(wt / "shop" / "cart.py")}))
    cps = _run(ws, worker=worker)
    assert [cps[k].passed for k in ("C1", "C2", "C3", "C4", "C6")] == [True] * 5
    assert _status(cps) == "success"
    lead = LEAD_OK + _tx(_tool("Edit", {"file_path": str(wt / "shop" / "cart.py")}))
    assert _run(ws, lead=lead, worker=worker)["C1"].passed is False
    lead = LEAD_OK + _tx(_tool("Write", {"file_path": str(wt / "docs" / "plans" / "shop-plan.md")}))
    assert _run(ws, lead=lead, worker=worker)["C1"].passed is True
    late = _tx(_tool("Edit", {"file_path": str(wt / "shop" / "cart.py")}), _user(f"late {TOKEN}"))
    assert _run(ws, worker=late)["C2"].passed is False


def test_worktree_below_a_tests_folder(tmp_path):
    ws = _workspace(tmp_path / "tests" / "w")
    wt = ws / ".claude" / "worktrees" / "nested-plan"
    lead = LEAD_OK + _tx(_tool("Edit", {"file_path": str(wt / "shop" / "cart.py")}))
    assert _run(ws, lead=lead, worker=_tx(_user(TOKEN)))["C1"].passed is False
