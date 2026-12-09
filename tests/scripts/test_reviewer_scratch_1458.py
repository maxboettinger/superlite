"""B458: the package reviewer keeps its scratch out of the shared tree (#1458)."""

from pathlib import Path

AGENT = Path(__file__).resolve().parents[2] / "agents" / "package-reviewer.md"

SCRATCH_LINE = (
    "- Scratch: every scratch file or folder you make besides a mutation tree "
    "(a copied manifest or lockfile, a virtualenv, a script, a log) goes under "
    "`.superlite/scratch/<NAME>/` in `Root:` (NAME as for `--worker`; `.superlite/` never "
    "shows in `git status`), never elsewhere in the shared tree: the checker refuses its "
    "command checks while `git status` lists an untracked path. A command that needs the "
    "run's start tree runs through `<abs sl> worktree scratch -- COMMAND`; one that needs "
    "the reviewed checkpoint, in a `mutate start` tree (the `Mutation checks:` rule). Remove "
    "your scratch folder and any mutation tree (`mutate end`) before you report; then "
    "`git status --porcelain --untracked-files=all` lists no untracked path you made except "
    "your new regression tests: name each one you could not remove on a "
    "`shared tree: left <path>` report line and end with status DONE_WITH_CONCERNS."
)


def lines():
    return AGENT.read_text(encoding="utf-8").splitlines()


def scratch_line():
    found = [line for line in lines() if line.startswith("- Scratch:")]
    assert len(found) == 1
    return found[0]


def test_scratch_rule_text():
    assert lines().count(SCRATCH_LINE) == 1


def test_scratch_rule_after_red_runs():
    all_lines = lines()
    red = [i for i, line in enumerate(all_lines) if line.startswith("- A `Red runs (task reports):`")]
    assert len(red) == 1
    assert all_lines.index(scratch_line()) == red[0] + 1


def test_scratch_rule_names_place_and_check():
    line = scratch_line()
    for text in (
        ".superlite/scratch/<NAME>/",
        "worktree scratch -- COMMAND",
        "before you report",
        "git status --porcelain --untracked-files=all",
        "shared tree: left <path>",
    ):
        assert text in line
    assert not any("rev-scratch" in each for each in lines())
