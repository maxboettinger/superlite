"""#1097: package-reviewer.md runs mutation checks in a throwaway tree made by sl mutate under .superlite/, never in the shared tree."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MUTATION = "- Mutation checks: never break, revert or take out code in the shared tree to watch a test fail (a red-run proof, a fix's test run against the code before the fix): other tasks' `commit_task` calls and the coordinator's full run read those files while you work, and `commit_task` holds every changed file of your `Files in scope:` line until you report. Make a throwaway tree of the reviewed checkpoint with one command from `Root:`: `<abs sl> mutate start <sha> --name NAME --copy PATH` (NAME as for `--worker`; `<sha>` the newest one under your brief's `Commits:`, or its `Reviewed version:`; one `--copy` per test file the checkpoint lacks). It makes `.superlite/mutate/NAME` (never staged, never in `git status`) and prints its `tree:` path. Break the code there, `cd` into it and run `<abs sl> run_tests --fast PATHS --background`, then its `wait:` line in the foreground, to see the failure: run_tests runs in that tree itself and makes no worker tree. The tree's first run builds from scratch (no build output survives a copy into a new path), so on a compiled stack it takes about twice a warm run; its wait is priced for that. Then `cd` back to `Root:` and run `<abs sl> mutate end NAME`: it removes the tree with its build output and prunes git's worktree list. Never hand-run `git worktree add` or `remove` for it. The shared tree only ever holds your fix and its test."
RED = "- A `Red runs (task reports):` section in your brief names tasks whose report shows no red run. Prove each new test of those tasks can fail before you accept it: break the code it tests in a mutation worktree (the `Mutation checks:` rule), see the test fail there for the right reason, and see it pass in the shared tree, where that code stays untouched. List each such test under tests added with that red run's summary line. A test that stays green is a finding: make it fail on the defect it guards, with its own red run."


def lines():
    return (ROOT / "agents/package-reviewer.md").read_text(encoding="utf-8").splitlines()


def test_mutation_rule_once_after_experiments():
    ls = lines()
    assert ls.count(MUTATION) == 1
    i = next(n for n, line in enumerate(ls) if line.startswith("- Experiments:"))
    assert ls[i + 1] == MUTATION


def test_red_run_proof_points_to_the_mutation_rule():
    ls = lines()
    assert ls.count(RED) == 1
    assert ls.index(RED) == ls.index(MUTATION) + 1
    assert not any("put the code back" in line for line in ls)


FIXERS = ["agents/fixer-sonnet.md", "agents/fixer-sonnet-high.md", "agents/fixer-opus.md"]


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8").splitlines()


def test_fixer_red_run_uses_a_mutation_tree():
    for rel in FIXERS:
        line = next(ln for ln in read(rel) if ln.startswith("- Red run first:"))
        for word in ("mutate start", "--copy", "run_tests --fast", "mutate end", "Reviewed version:"):
            assert word in line, (rel, word)
        assert "take the fix out by hand" not in "\n".join(read(rel)), rel
        assert "keeps both the `--task Tn` and the absolute `--plan PLAN` of your verify command when it has them: run_tests then looks up that task's `cmd=` in that plan" in line, rel
        assert "keeps your verify command's `--task Tn` when it has one" not in line, rel
        assert "`cd` back to `Root:` before `<abs sl> mutate end NAME`" in line, rel


def test_no_shared_tree_experiment_recipe():
    for rel in FIXERS + ["agents/package-reviewer.md"]:
        ls = read(rel)
        assert not any("git apply -R" in ln or "dir under .build/" in ln for ln in ls), rel
        line = next(ln for ln in ls if ln.startswith("- Experiments:"))
        assert "mutate start" in line, rel
        assert "`cd` back to `Root:` before `<abs sl> mutate end NAME`" in line, rel


def test_fixing_contract_names_the_mutation_tree():
    ls = read("skills/subagent-driven-development/fixing.md")
    assert not any("taken out by hand" in ln for ln in ls)
    for head in ("- **Fixer contract:**", "Safe edits"):
        line = next(ln for ln in ls if ln.startswith(head))
        assert "mutate start" in line, head


def test_tools_rows_name_fixers():
    rows = read("docs/tools.md")
    mutate = next(ln for ln in rows if ln.startswith("| `mutate`"))
    state = next(ln for ln in rows if ln.startswith("| `state`"))
    assert "fixer" in mutate
    assert "holds its own `.superlite`" in state
    assert "a state folder outside git keeps both while the cwd lies inside git, and the private folder always keeps both" in state
    assert "a state folder outside git and the private folder keep both" not in state
