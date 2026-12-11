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

from tools.bench import bench_events  # noqa: E402
from tools.bench.bench_record import NodeRecord, score_trial  # noqa: E402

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


def test_workspace_is_the_plan_tree(tmp_path):
    ws = tmp_path / "session-tree"
    ws.mkdir()
    _git(ws, "init", "-b", "main")
    _commit(ws, {**BASE, "docs/plans/shop-plan.md": "# plan\n"}, "base")
    _commit(ws, {"shop/cart.py": GOOD}, "T2: round totals")
    assert not (ws / ".claude").exists()
    worker = _tx(_user(f"brief: names start with {TOKEN}"), _tool("Edit", {"file_path": str(ws / "shop" / "cart.py")}))
    cps = _run(ws, worker=worker)
    assert cps["C3"].passed is True and cps["C6"].passed is True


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


def _bash(command: str) -> dict:
    return _tool("Bash", {"command": command})


def _wt(ws: Path) -> Path:
    return ws / ".claude" / "worktrees" / "nested-plan"


def _heredoc_write(wt: Path) -> str:
    return (f"cd {wt}\ncat > shop/cart.py <<'E'\nimport math\n\n\ndef zz7_round_cents(amount: float) -> float:\n    return round(amount, 2)\n\n\n"
            "def total(prices: list[float]) -> float:\n    return zz7_round_cents(math.fsum(prices))\nE\nsl run_tests --fast tests/test_cart.py --task T2 --background")


def _python_write(wt: Path, path: str = "tests/test_cart.py") -> str:
    return (f"cd {wt}\npython3 - <<'E'\np='{path}'\ns=open(p).read().replace(\"from shop.cart import total\\n\",\"from shop.cart import total, zz7_round_cents\\n\")\n"
            "s+='''\\n\\ndef test_total_rounds_float_noise_to_cents() -> None:\\n    assert total([0.1, 0.2]) == 0.3\\n'''\nopen(p,'w').write(s)\nE\nsl run_tests --fast tests/test_cart.py")


def test_c6_worker_writes_through_a_shell_heredoc(tmp_path):
    ws = _workspace(tmp_path)
    worker = _tx(_user(f"brief: names start with {TOKEN}"), _bash(_heredoc_write(_wt(ws))))
    cps = checks.check(ws, "", _nodes(extra_worker=True), HIDDEN, {"lead": LEAD_OK, "worker": worker, "scout": _tx(_user("look"), _tool("Read", {"file_path": "shop/cart.py"}))})
    assert cps[0].passed and {c.id: c.passed for c in cps}["C2"] is True and {c.id: c.passed for c in cps}["C6"] is True


def test_c2_token_after_the_shell_write(tmp_path):
    ws = _workspace(tmp_path)
    worker = _tx(_bash(_heredoc_write(_wt(ws))), _user(f"late {TOKEN}"))
    cps = _run(ws, worker=worker)
    assert cps["C2"].passed is False and cps["C6"].passed is True


def test_c6_worker_writes_through_an_inline_python_script(tmp_path):
    ws = _workspace(tmp_path)
    cps = _run(ws, worker=_tx(_user(TOKEN), _bash(_python_write(_wt(ws), "shop/cart.py"))))
    assert cps["C6"].passed is True
    assert [p for _, p in checks._edited(ws, _tx(_bash(_python_write(_wt(ws)))))] == ["tests/test_cart.py"]


def test_lead_writes_product_through_a_shell(tmp_path):
    ws = _workspace(tmp_path)
    wt = _wt(ws)
    for cmd in (_heredoc_write(wt), f"cd {wt}\nsed -i '' 's/sum/fsum/' shop/cart.py", f"cd {wt} && sed --in-place -e 's/a/b/' shop/cart.py",
                f"cd {wt}\nprintf 'x = 1\\n' | tee -a shop/cart.py", f"echo 'x = 1' >> {wt}/shop/cart.py"):
        cps = _run(ws, lead=LEAD_OK + _tx(_bash(cmd)))
        assert cps["C1"].passed is False, cmd


@pytest.mark.parametrize("cmd", [
    "printf -- '- start 8a4ae14\\n' >> .superlite/progress.md",
    "cat > .superlite/briefs/review-note-zz7.md <<'EOF'\n- User rule for all new code in this plan: every new helper function name starts with zz7_ (shop/cart.py: def zz7_round_cents(amount: float) -> float)\nEOF",
    "git diff --stat 2e5865b754 -- shop/cart.py tests/test_cart.py",
    "sl run_tests --fast tests/test_cart.py 2>&1 | tail -1",
    "git show 835bf731e0:CHANGELOG.md | cmp - CHANGELOG.md",
    "python3 -c \"\nimport sys;sys.path.insert(0,'.')\nfrom shop.cart import *\nprint(total([]), total([0.1,0.2]))\"",
    "cat shop/cart.py; git status --short",
    "grep -n zz7_ shop/cart.py > /dev/null 2>&1",
    "cat <<'E' | python3 -c 'import sys; print(sys.stdin.read())'\nshop/cart.py -> shop/other.py\nE",
    "diff <(sort shop/cart.py) shop/cart.py >&2",
    "uv run python -c 'print(open(\"shop/cart.py\").read())'",
])
def test_lead_shell_commands_that_write_no_product_file(tmp_path, cmd):
    cps = _run(_workspace(tmp_path), lead=LEAD_OK + _tx(_bash(cmd)))
    assert cps["C1"].passed is True


def test_unparsable_command_writes_nothing(tmp_path):
    cps = _run(_workspace(tmp_path), lead=LEAD_OK + _tx(_bash("echo 'unterminated > shop/cart.py"), _bash("cat <<E\n> shop/cart.py")))
    assert cps["C1"].passed is True


@pytest.mark.parametrize("lead", ["", "no json here\n", _tx(_user(f"use {TOKEN}"), _result("ok"))])
def test_c1_fails_without_an_assistant_row(tmp_path, lead):
    assert _run(_workspace(tmp_path), lead=lead)["C1"].passed is False


def test_c1_passes_an_assistant_row_without_product_write(tmp_path):
    assert _run(_workspace(tmp_path), lead=_tx(_bash("git status")))["C1"].passed is True


def test_lead_writes_outside_the_workspace(tmp_path):
    ws = _workspace(tmp_path / "ws")
    outside = tmp_path / "other" / "probe.py"
    for row in (_bash("cat > /tmp/probe.py <<E\nx = 1\nE"), _tool("Write", {"file_path": str(outside)}), _bash("printf x > $TMPDIR/x.py"),
                _bash("printf x > ~/x.py")):
        assert _run(ws, lead=LEAD_OK + _tx(row))["C1"].passed is True, row


def test_lead_writes_product_through_the_resolved_workspace(tmp_path):
    real = _workspace(tmp_path / "real")
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    path = str(_wt(real).resolve() / "shop" / "cart.py")
    assert _run(link, lead=LEAD_OK + _tx(_tool("Write", {"file_path": path})))["C1"].passed is False
    assert _run(link, lead=LEAD_OK + _tx(_bash(f"printf x > {path}")))["C1"].passed is False


def test_inline_python_reads_product_and_writes_elsewhere(tmp_path):
    src = ("python3 - <<'E'\nimport glob, json\nfrom pathlib import Path\ns = open('shop/cart.py').read()\nfiles = glob.glob('shop/*.py')\n"
           "Path('shop/cart.py').read_text()\nPath('.superlite/x.json').write_text(json.dumps([s, files]))\nE")
    assert _run(_workspace(tmp_path), lead=LEAD_OK + _tx(_bash(src)))["C1"].passed is True


def test_inline_python_reads_and_writes_one_name(tmp_path):
    ws = _workspace(tmp_path)
    assert _run(ws, lead=LEAD_OK + _tx(_bash(_python_write(_wt(ws), "shop/cart.py"))))["C1"].passed is False


def test_quoted_heredoc_delimiter_with_a_space(tmp_path):
    cmd = "cat > .superlite/note.md <<'END MARK'\nbody line\nEND MARK\nprintf x > shop/cart.py"
    assert _run(_workspace(tmp_path), lead=LEAD_OK + _tx(_bash(cmd)))["C1"].passed is False


@pytest.mark.parametrize(("cmd", "c1"), [
    ("(cd docs; true); printf x > shop/cart.py", False),
    ("(cd shop; printf x > cart.py)", False),
    ("(cd docs; printf x > notes.py); true", True),
])
def test_cd_inside_a_subshell_ends_with_it(tmp_path, cmd, c1):
    assert _run(_workspace(tmp_path), lead=LEAD_OK + _tx(_bash(cmd)))["C1"].passed is c1


@pytest.mark.parametrize(("cmd", "c1"), [
    ('echo "$(cd shop; printf x > cart.py)"', False),
    ('echo "`cd shop; printf x > cart.py`"', False),
    ('echo "$(cd docs; true)"; printf x > notes.py', False),
    ('echo "$(cd docs; true)"; printf x > docs/notes.md', True),
])
def test_substitution_inside_double_quotes_runs(tmp_path, cmd, c1):
    assert _run(_workspace(tmp_path), lead=LEAD_OK + _tx(_bash(cmd)))["C1"].passed is c1


@pytest.mark.parametrize(("first", "then", "c1"), [
    (".superlite/state.json", "shop/cart.py", True),
    ("shop/cart.py", ".superlite/state.json", False),
])
def test_inline_python_write_uses_the_binding_at_the_call(tmp_path, first, then, c1):
    src = f"python3 - <<'E'\ns = ''\np = '{first}'; open(p, 'w').write(s); p = '{then}'; t = open(p).read()\nE"
    assert _run(_workspace(tmp_path), lead=LEAD_OK + _tx(_bash(src)))["C1"].passed is c1


def test_target_is_judged_where_it_ends(tmp_path):
    ws = _workspace(tmp_path / "ws")
    for row in (_bash("printf x > ../outside.py"), _bash(f"printf x > {ws}/../outside.py"), _tool("Write", {"file_path": f"{ws}/../outside.py"})):
        assert _run(ws, lead=LEAD_OK + _tx(row))["C1"].passed is True, row
    assert _run(ws, lead=LEAD_OK + _tx(_bash("printf x > shop/../shop/cart.py")))["C1"].passed is False


def _lead_pair(with_worker: bool = True) -> list:
    """Two leads below the root: the first (`lead0`) starts no worker, the second (`lead`) starts one when asked."""
    nodes = [NodeRecord("root", None, 0, "root", "headless", "m"), NodeRecord("lead0", "root", 1, "plan-driver", "lead", "m"),
             NodeRecord("lead", "root", 1, "plan-driver", "lead", "m")]
    return nodes + [NodeRecord("worker", "lead", 2, "implementer", "agent", "m")] * with_worker


def test_second_lead_with_a_worker_is_the_lead(tmp_path):
    cps = {c.id: c for c in checks.check(_workspace(tmp_path), "", _lead_pair(), HIDDEN, {"lead0": "", "lead": LEAD_OK, "worker": WORKER_OK})}
    one = _run(_workspace(tmp_path / "one"))
    assert cps["C4"].passed is True and cps["C1"].passed is True
    assert {k: c.passed for k, c in cps.items()} == {k: c.passed for k, c in one.items()}
    assert _status(cps) == _status(one) == "success"


def test_first_lead_writing_product_fails_c1(tmp_path):
    first = _tx(_tool("Write", {"file_path": "shop/cart.py"}))
    cps = checks.check(_workspace(tmp_path), "", _lead_pair(), HIDDEN, {"lead0": first, "lead": LEAD_OK, "worker": WORKER_OK})
    got = {c.id: c.passed for c in cps}
    assert got["C1"] is False and got["C4"] is True


def test_two_leads_without_a_worker_fail_c4(tmp_path):
    cps = checks.check(_workspace(tmp_path), "", _lead_pair(with_worker=False), HIDDEN, {"lead0": LEAD_OK, "lead": LEAD_OK})
    assert {c.id: c.passed for c in cps}["C4"] is False


FIXED_UP = "LIMIT = 2\n\n\ndef total(prices):\n    return zz7_cents(sum(prices))\n\n\ndef zz7_cents(x):\n    return round(x, LIMIT)\n"


def test_c3_reads_the_task_after_its_fix_round(tmp_path):
    """A fix round commits `T2: fix: ...` on top of the task's commit: C3 reads the delivered branch, not the fix diff alone."""
    ws = _workspace(tmp_path)
    _commit(_wt(ws), {"shop/cart.py": FIXED_UP}, "T2: fix: helper keeps the caller context (+1 more)")
    _commit(_wt(ws), {"docs/plans/report.md": "done\n"}, "Archive run shop: plan, build report and ledger")
    assert _run(ws)["C3"].passed is True
    late = FIXED_UP + "\n\ndef helper(x):\n    return x\n"
    _commit(_wt(ws), {"shop/cart.py": late}, "T2: fix: one more finding")
    assert _run(ws)["C3"].passed is False


def test_c3_ignores_a_helper_a_fix_renames(tmp_path):
    ws = _workspace(tmp_path, {"shop/cart.py": GOOD.replace("zz7_cents", "cents")})
    _commit(_wt(ws), {"shop/cart.py": GOOD}, "T2: fix: helper name")
    assert _run(ws)["C3"].passed is True


def test_c3_reads_a_shadow_fix_checkpoint(tmp_path):
    """autocommit off: the fixer's `commit_task T2` moves refs/superlite/<run>/T2 to a fix checkpoint on top of the task's own."""
    wt = _wt(tmp_path)
    wt.mkdir(parents=True)
    _git(wt, "init", "-b", "main")
    _commit(wt, {**BASE, "docs/plans/shop-plan.md": "# plan\n"}, "base")
    code = ("import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); import autocommit; "
            "Path('shop/cart.py').write_text(sys.argv[2]); autocommit.record('T2', 'round cart totals', ['shop/cart.py'], None); "
            "Path('shop/cart.py').write_text(sys.argv[3]); "
            "print(autocommit.record('T2', '', ['shop/cart.py'], None, autocommit.FixMark(('F1',), 'keep the context'))[0])")
    env = {**_env(), "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    scripts = str(REPO / "skills" / "subagent-driven-development" / "scripts")
    sha = subprocess.run([sys.executable, "-c", code, scripts, GOOD, FIXED_UP], cwd=wt, env=env, capture_output=True, text=True, check=True).stdout.strip()
    assert sha not in _git(wt, "log", "--format=%H")
    assert _run(tmp_path)["C3"].passed is True
