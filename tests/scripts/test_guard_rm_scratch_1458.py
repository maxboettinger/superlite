"""rm of a reviewer's scratch folder with a .venv: links below are removed, never followed (#1458)."""
import os
import subprocess
import sys

from test_guard_rm_dir_421 import P, PLAN, git, gj, j, tree  # noqa: F401  P is the fixture

SCRATCH = ".build/rev-scratch"


def scratch(P):
    d = tree(P, SCRATCH, ("pyproject.toml", "uv.lock", ".venv/pyvenv.cfg",
                          ".venv/lib/python3.12/site-packages/pkg/__init__.py"))
    (d / ".venv" / "bin").mkdir()
    os.symlink(sys.executable, d / ".venv" / "bin" / "python")
    os.symlink("python", d / ".venv" / "bin" / "python3")
    os.symlink("lib", d / ".venv" / "lib64")
    os.link(P / "src" / "a.py", d / ".venv" / "h.py")
    return d


def why(P, cmd):
    v = j(P, cmd)
    assert v is not None and v.kind == "code", cmd
    return v.why


def test_rev_scratch_with_venv_links_passes(P):
    d = scratch(P)
    for cmd in (f"rm -rf {SCRATCH}", f"rm -r {SCRATCH}/", "rm -rf .build", "cd .build && rm -rf rev-scratch"):
        assert j(P, cmd) is None, cmd
    assert gj._tree_why(str(d)) == ""


def test_one_tracked_file_blocks(P):
    scratch(P)
    git(P, "add", "-f", f"{SCRATCH}/pyproject.toml")
    git(P, "commit", "-q", "-m", "t")
    assert why(P, f"rm -rf {SCRATCH}") == "tracked by git"


def test_owned_file_below_blocks(P):
    scratch(P)
    plan = P / "docs" / "plans" / "plan.md"
    plan.write_text(PLAN.replace("src/a.py, ", f"src/a.py, {SCRATCH}/keep.txt, "))
    assert why(P, f"rm -rf {SCRATCH}").startswith("owned by task")


def test_link_named_git_blocks(P):
    os.symlink("../../src", scratch(P) / ".git")
    os.symlink("../../src", tree(P, ".build/other") / "orchestrator.json")
    for rel in (SCRATCH, ".build/other"):
        assert why(P, f"rm -rf {rel}") == "not git-ignored; holds .git, .superlite or a run file", rel


def test_link_to_big_folder_not_walked(P):
    tree(P, "big", [f"f{i}" for i in range(2100)])
    os.symlink("../../big", scratch(P) / "big")
    assert j(P, f"rm -rf {SCRATCH}") is None
    tree(P, SCRATCH, [f"p{i}" for i in range(2001)])
    assert why(P, f"rm -rf {SCRATCH}") == "not git-ignored; more than 2000 entries"


def test_rm_keeps_link_targets(P):
    (P / ".git" / "info" / "exclude").write_text(".superlite/\n")
    scratch(P)
    assert j(P, f"rm -rf {SCRATCH}") is None
    subprocess.run(["rm", "-rf", SCRATCH], cwd=P, check=True)
    assert (P / "src" / "a.py").read_text() == "x = 1\n"
    assert os.path.exists(sys.executable)
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    out = subprocess.run(["git", "-C", str(P), "status", "--porcelain"], capture_output=True, text=True, check=True,
                         env=env).stdout
    assert out == ""


def test_single_hard_linked_file_still_blocks(P):
    os.link(P / "src" / "a.py", P / "stray_h.py")
    why(P, "rm stray_h.py")
