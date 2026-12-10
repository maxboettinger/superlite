"""A task's own **Commit:** template wins over the header's, in commit_task, apply and lint (#1380)."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from test_commit_also import OFF, commit  # noqa: E402
from helpers import make_plan  # noqa: E402
from helpers import run as run_pt  # noqa: E402
from helpers import SCRIPTS  # noqa: E402
from helpers.run_scripts import git, make_repo, run, write  # noqa: E402

sys.path.insert(0, str(SCRIPTS))
import autocommit  # noqa: E402


def plan(tmp_path, head, c1="", c2=""):
    p = tmp_path / "plan.md"
    p.write_text(f"# P\n\n{head}\n\n## Tasks\n\n### T1 base\n{c1}**Owns:** `a`\n\n### T2 speed\n{c2}**Owns:** `b`\n", encoding="utf-8")
    return str(p)


def test_task_commit_wins(tmp_path):
    p = plan(tmp_path, "**Ticket:** K-1\n**Commit:** fix(x): {ticket} {title}", c2="**Commit:** perf(x): {ticket} {title}\n")
    assert autocommit.subject("T2", "speed", p) == "perf(x): K-1 speed"
    assert autocommit.subject("T1", "base", p) == "fix(x): K-1 base"


def test_task_commit_without_header(tmp_path):
    p = plan(tmp_path, "", c1="**Commit:** chore: {title}\n")
    assert autocommit.subject("T1", "base", p) == "chore: base"
    assert autocommit.subject("T2", "speed", p) == "T2: speed"


def test_apply_uses_task_commit(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/b.py", "B = 1\n")
    r = commit(repo, "T2", env=OFF)
    assert r.returncode == 0, r.stdout + r.stderr
    p = repo / "plan.md"
    txt = p.read_text(encoding="utf-8").replace("# Fixture plan\n", "# Fixture plan\n\n**Ticket:** K-1\n**Commit:** fix(x): {ticket} {title}\n", 1)
    txt = txt.replace("### T2 · lexer · Complexity 3 · Est. context 20k · Est. time 3 min\n",
                      "### T2 · lexer · Complexity 3 · Est. context 20k · Est. time 3 min\n**Commit:** perf(x): {ticket} {title}\n", 1)
    p.write_text(txt, encoding="utf-8")
    r = run("autocommit", "apply", "--plan", "plan.md", cwd=repo, env=OFF)
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo, "log", "-1", "--format=%s") == "perf(x): K-1 lexer"


def test_lint_commit_per_task(tmp_path):
    p = make_plan(tmp_path, [{"id": "T1"}, {"id": "T2"}])
    txt = p.read_text(encoding="utf-8")
    txt = txt.replace("**Goal:** test.", "**Goal:** test.\n**Commit:** {title}", 1)
    txt = txt.replace("### T2 task t2 · Complexity 3 (O-1) · Est. context 40k\n",
                      "### T2 task t2 · Complexity 3 (O-1) · Est. context 40k\n**Commit:** {type}: {title}\n", 1)
    p.write_text(txt, encoding="utf-8")
    out = run_pt(SCRIPTS / "plan_tools.py", "lint", "--plan", p).out
    lines = [ln for ln in out.splitlines() if ln.startswith("WARNING: COMMIT:")]
    assert len(lines) == 1 and "T2" in lines[0] and "type" in lines[0] and "T1" not in lines[0]
