"""#1178: run_tests from a reviewer's mutation tree runs in that tree and keeps its state there."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills/subagent-driven-development/scripts"
sys.path.insert(0, str(SCRIPTS))

import run_tests as rt  # noqa: E402
from helpers import make_plan  # noqa: E402
from test_run_tests_plan_fallback import RUN_TESTS, git  # noqa: E402
from helpers.runner import OUT  # noqa: E402

RED = "Executed 2 tests, with 1 failure (0 unexpected) in 0.1 (0.1) seconds"
FILES = ("src/a.py", "src/b.py")
ROOT_TOOLS = (Path(__file__).resolve().parents[2] / "docs/tools.md").read_text(encoding="utf-8")
LINE = "run_tests: mutation tree .superlite/mutate/rev-T1: runs in place, no worker tree; state in .superlite/mutate/rev-T1/.superlite"


def command(script):
    return f"{sys.executable} -c \"{script}\""


def printing(out=OUT, code=0, before=""):
    return command(f"{before}print({out!r});raise SystemExit({code})")


def set_command(root, cmd):
    data = {"language": "swift", "test": cmd, "test_file": cmd, "isolate": True}
    (root / ".superlite/test-cmd.json").write_text(json.dumps(data), encoding="utf-8")


def repo(tmp_path, cmd=None, extra=()):
    x = tmp_path / "x"
    for f in (*FILES, *extra):
        p = x / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("{}" if f.endswith(".json") else "base", encoding="utf-8")
    (x / ".gitignore").write_text(".superlite/\nnode_modules\n", encoding="utf-8")
    (x / "docs").mkdir()
    plan = make_plan(x / "docs", [{"id": "T1", "owns": "src/a.py"}], name="p.md")
    (x / ".superlite").mkdir()
    set_command(x, cmd or printing())
    git(x, "init", "-q")
    git(x, "add", "-A")
    git(x, "commit", "-q", "-m", "init")
    tree = x / ".superlite/mutate/rev-T1"
    git(x, "worktree", "add", "-q", "--detach", str(tree), "HEAD")
    return x, tree, plan


def fleet_env(x):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_FLEET_") and k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    env.update(SUPERLITE_FLEET_WORKER="W3", SUPERLITE_FLEET_AGENT="sl:x-W3", SUPERLITE_FLEET_ROLE="package-reviewer",
               SUPERLITE_STATE_DIR=str(x / ".superlite"), PYTHONIOENCODING="utf-8")
    return env


def go(x, cwd, plan, *args):
    cp = subprocess.run([sys.executable, str(RUN_TESTS), "--plan", str(plan), *args], capture_output=True, cwd=cwd, env=fleet_env(x), timeout=120)
    cp.out, cp.err = cp.stdout.decode("utf-8"), cp.stderr.decode("utf-8")
    return cp


def project_state(x):
    sd = x / ".superlite"
    return {p.relative_to(sd).as_posix(): p.read_bytes() for p in sd.rglob("*")
            if p.is_file() and p.relative_to(sd).parts[0] != "mutate"}


def worktrees(x):
    out = subprocess.run(["git", "-C", str(x), "worktree", "list", "--porcelain"], capture_output=True, text=True, check=True,
                         env={k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}).stdout
    return sorted(Path(ln.split(" ", 1)[1]).resolve() for ln in out.splitlines() if ln.startswith("worktree "))


def seed_state(x):
    sd = x / ".superlite"
    stale = {"file": "src/b.py", "line": 0, "context": "stale red", "kind": "test-failure", "status": "open", "agent": "run_tests"}
    (sd / "incidents.jsonl").write_text(json.dumps(stale) + "\n", encoding="utf-8")
    (sd / "progress.md").write_text("- commit T1 5e9dd8b464 x\n", encoding="utf-8")


def test_mutate_tree_runs_in_place(tmp_path):
    x, tree, plan = repo(tmp_path)
    cp = go(x, tree, plan, "--fast", "src/b.py", "--worker", "rev-T1")
    assert cp.returncode == 0, cp.err
    assert not (tree / ".superlite/trees").exists()
    assert not (x / ".superlite/trees").exists()
    assert worktrees(x) == sorted([x.resolve(), tree.resolve()])
    assert cp.err.splitlines().count(LINE) == 1


def test_mutate_tree_reads_project_test_cmd(tmp_path):
    x, tree, plan = repo(tmp_path, cmd=printing(before="open('ran.txt','w').write('ran');"))
    cp = go(x, tree, plan, "--fast", "src/b.py")
    assert cp.returncode == 0, cp.err
    assert (tree / "ran.txt").read_text(encoding="utf-8") == "ran"
    assert not (x / "ran.txt").exists()
    assert (tree / ".superlite/test-cmd.json").read_bytes() == (x / ".superlite/test-cmd.json").read_bytes()


def test_mutate_keeps_the_trees_own_test_cmd_and_never_copies_the_seed(tmp_path):
    x, tree, plan = repo(tmp_path, cmd=printing(RED, 1))
    (x / ".superlite/test-cmd.seeded").write_bytes((x / ".superlite/test-cmd.json").read_bytes())
    (tree / ".superlite").mkdir()
    set_command(tree, printing())
    own = (tree / ".superlite/test-cmd.json").read_bytes()
    cp = go(x, tree, plan, "--fast", "src/b.py")
    assert cp.returncode == 0, cp.err
    assert (tree / ".superlite/test-cmd.json").read_bytes() == own
    assert not (tree / ".superlite/test-cmd.seeded").exists()


def test_mutate_red_run_keeps_project_state(tmp_path):
    x, tree, plan = repo(tmp_path, cmd=printing(RED, 1))
    seed_state(x)
    before = project_state(x)
    cp = go(x, tree, plan, "--fast", "src/b.py", "--background")
    assert cp.returncode == 0, cp.err
    summary = Path(next(ln for ln in cp.out.splitlines() if ln.startswith("summary: "))[len("summary: "):])
    assert summary.parent == (tree / ".superlite").resolve()
    waited = go(x, tree, plan, "--wait", str(summary))
    assert waited.returncode == 1, waited.err
    ledger, incidents = tree / ".superlite/progress.md", tree / ".superlite/incidents.jsonl"
    deadline = time.monotonic() + 60  # --wait returns at the summary; finish_run writes incidents and the ledger line after it
    while time.monotonic() < deadline and not (incidents.is_file() and ledger.is_file() and "- tests fast" in ledger.read_text(encoding="utf-8")):
        time.sleep(0.1)
    assert project_state(x) == before
    assert "- tests fast" in ledger.read_text(encoding="utf-8")
    assert incidents.is_file()


def test_mutate_green_run_closes_no_project_failure(tmp_path):
    x, tree, plan = repo(tmp_path)
    seed_state(x)
    before = project_state(x)
    cp = go(x, tree, plan, "--full")
    assert cp.returncode == 0, cp.err
    assert project_state(x) == before
    assert (tree / ".superlite/test-summary.json").is_file()


def test_mutate_bare_wait_finds_the_trees_pointer(tmp_path):
    x, tree, plan = repo(tmp_path)
    cp = go(x, tree, plan, "--fast", "src/b.py", "--background")
    assert cp.returncode == 0, cp.err
    assert (tree / ".superlite/test-summary.latest").is_file()
    waited = go(x, tree / "src", plan, "--wait")
    assert waited.returncode == 0, waited.err
    assert str((tree / ".superlite").resolve()) in waited.out
    assert not (x / ".superlite/test-summary.latest").exists()


def test_mutate_tree_from_subfolder(tmp_path):
    x, tree, plan = repo(tmp_path, cmd=printing(before="open('ran.txt','w').write('ran');"))
    cp = go(x, tree / "src", plan, "--fast", "b.py")
    assert cp.returncode == 0, cp.err
    assert (tree / "ran.txt").is_file()
    assert not (x / ".superlite/trees").exists()
    assert not (tree / ".superlite/trees").exists()


def test_mutate_tree_builds_in_itself(tmp_path):
    script = "import os;open('dd.txt','w').write(os.environ.get('SUPERLITE_DERIVED_DATA_PATH',''));"
    x, tree, plan = repo(tmp_path, cmd=printing(before=script))
    cp = go(x, tree, plan, "--fast", "src/b.py")
    assert cp.returncode == 0, cp.err
    assert Path((tree / "dd.txt").read_text(encoding="utf-8")) == tree.resolve() / ".build/DerivedData"


def test_mutate_tree_links_the_projects_node_modules(tmp_path):
    x, tree, plan = repo(tmp_path, extra=("package.json", "web/package.json"))
    for d in ("node_modules", "web/node_modules"):
        (x / d).mkdir(parents=True)
    cp = go(x, tree, plan, "--fast", "src/b.py")
    assert cp.returncode == 0, cp.err
    for d in ("node_modules", "web/node_modules"):
        assert (tree / d).is_symlink()
        assert (tree / d).resolve() == (x / d).resolve()


def test_mutate_full_run_uses_no_stamp(tmp_path, monkeypatch):
    x, tree, plan = repo(tmp_path)

    def used(*_args):
        raise AssertionError("a mutation tree used a stamp")

    monkeypatch.setattr(rt, "stamp_hit", used)
    monkeypatch.setattr(rt, "unit_snapshot", used)
    for key in [k for k in os.environ if k.startswith("SUPERLITE_FLEET_")]:
        monkeypatch.delenv(key)
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(x / ".superlite"))
    monkeypatch.chdir(tree)
    assert rt.main(["--full", "--plan", str(plan)]) == 0


def test_mutate_main_leaves_the_callers_state_dir(tmp_path, monkeypatch):
    x, tree, plan = repo(tmp_path)
    for key in [k for k in os.environ if k.startswith("SUPERLITE_FLEET_")]:
        monkeypatch.delenv(key)
    monkeypatch.delenv("SUPERLITE_STATE_DIR", raising=False)
    monkeypatch.chdir(tree)
    assert rt.main(["--full", "--plan", str(plan)]) == 0
    assert "SUPERLITE_STATE_DIR" not in os.environ
    monkeypatch.setenv("SUPERLITE_STATE_DIR", str(x / ".superlite"))
    assert rt.main(["--full", "--plan", str(plan)]) == 0
    assert os.environ["SUPERLITE_STATE_DIR"] == str(x / ".superlite")


def test_mutate_links_the_superlite_scripts_the_test_cmd_names(tmp_path):
    x, tree, plan = repo(tmp_path, cmd="sh .superlite/run.sh")
    (x / ".superlite/run.sh").write_text(f"echo ran > ran.txt\n{printing()}\n", encoding="utf-8")
    cp = go(x, tree, plan, "--fast", "src/b.py")
    assert cp.returncode == 0, cp.err
    assert (tree / "ran.txt").read_text(encoding="utf-8").strip() == "ran"
    assert (tree / ".superlite/run.sh").resolve() == (x / ".superlite/run.sh").resolve()
    assert not (tree / ".superlite").is_symlink()
    assert (tree / ".superlite/test-summary.json").is_file()
    assert not (x / ".superlite/test-summary.json").exists()
