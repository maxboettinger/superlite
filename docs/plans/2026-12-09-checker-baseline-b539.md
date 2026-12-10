# B539: a checker command check runs on a tree dirty only by checkpoints (#1698)

**Goal:** a checker command check starts on a run root whose only changes are checkpointed task files (autocommit off) and puts back only what its command wrote, with the task work kept.
**Architecture:** a new read-only `sl autocommit baseline --plan P` (autocommit.py) compares the tree with HEAD plus the run's checkpointed files at the newest checkpoint and prints one put-back line per differing path; agents/checker.md Command checks uses it as precheck, judge list and put-back list instead of `git status --porcelain` and `HEAD:<path>`.
**Tech stack:** Python 3 stdlib (autocommit.py), Markdown agent and docs files, pytest via `sl run_tests`, git and bash in the tests.
**Spec:** .superlite/spec-1698.md (issue #1698, quoted there).
**Detail:** tests
**Wave0:** none
**Edges:** hard
**Coverage:** off

## Global constraints

- Files this batch may touch: agents/checker.md, skills/subagent-driven-development/scripts/autocommit.py, docs/tools.md, skills/subagent-driven-development/fleet.md, tests/scripts/test_checker_command_check_1157.py and the two new test files below. Never edit a file another started batch holds: hooks/final-review-check, fleet_remote.py, run_archive.py, run-configs.json, fleet.py, fleet_lead.py, fleet_roles.py, tests/scripts/test_agent_mcp_tools.py, hooks/record-human-reply, orchestrator.py, run_tests.py.
- Standing note from main: This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b539-checker-command-check-dirty-tree/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.
- A doc you edit: run every test file under tests/scripts that names that doc (`grep -l`), so a pinned line stays whole.

## Design

Issue: the precheck `git -C <ROOT> status --porcelain` must print nothing, but with autocommit off each checkpointed task's files stay changed in the tree by design. The put-back form `cat-file --filters HEAD:<path>` would also wipe a task's checkpointed work.
Fix: a baseline. Each path counts against the newest checkpoint when a checkpoint holds it (its name, or a folder name above it, is in the union of the state's `entries[*].files`), else against HEAD. The tool compares mode and blob and prints the action that brings the path back. The checker runs it before (exit 0, else NOT REACHABLE), after (what the command changed) and after its put-back (anything still listed: `Not put back:`).

Ruling: the tool lives in autocommit.py, not commit_task.py, because autocommit.py owns `.superlite/checkpoints.json`, `held_files` and `status`; commit_task.py stays unchanged (lead's ruling).
Ruling: the tool skips what `apply` already treats as run files (`dirty_outside`): `.superlite/`, `__pycache__/`, `.pyc` and the plan's own `<stem>.*` files, since a lead's plan stays uncommitted until `sl finish` (lead's ruling).
Ruling: a state whose `plan` is not the `--plan` plan is ignored, so a stale state of an earlier run never turns HEAD files into put-back lines (lead's ruling).
Ruling: the lead brief keeps its text; the issue's other option ("say to apply first") is not needed once the checker accepts checkpointed files (lead's ruling).
Ruling: plan pass (astra, sol) on T1, as follow-up task T3: symlinks fail closed (`delete` before `restore`, a baseline symlink is a `symlink <path>` line), a staged change is a `staged <path>` line, HEAD leaves under a checkpointed folder name are candidates, every git call runs with `GIT_OPTIONAL_LOCKS=0`, a path holding a newline exits 2 (lead's ruling).
Ruling: no `--at` pin (plan-1-astra-1, plan-1-sol-1): the checker compares the post-run header with the precheck's and puts nothing back when it moved, and fleet.md sends a command check only while no worker edits the run root (lead's ruling).
Ruling: the Done-when test runs a real command from ROOT between the documented baseline calls and put-back forms; a checker agent turn is not a unit test (plan-1-astra-7, plan-1-sol-5) (lead's ruling).
LAYERS: unit headless evals
stamp: full unit run (`sl run_tests --full`) on the finished tree

## Main diagram

```mermaid
flowchart LR
  C["checker C1: run command"] --> B1["sl autocommit baseline: exit 0?"]
  B1 -->|no| N["NOT REACHABLE, names paths"]
  B1 -->|yes| R["run command, judge"]
  R --> B2["baseline lines: restore, chmod, delete"]
  B2 --> P["put back: cat-file rev:path, chmod, rm"]
  P --> B3["baseline again: still listed: Not put back"]
  S[".superlite/checkpoints.json + refs"] --> B1
  S --> B2
```

## File structure

- skills/subagent-driven-development/scripts/autocommit.py: `baseline()` and the `baseline` subcommand (T1; T3 fails it closed).
- tests/scripts/test_autocommit_baseline_1698.py: the tool's tests (T1, T3).
- docs/tools.md: one `autocommit baseline` row (T1, T3).
- agents/checker.md: Command checks bullets 2 to 4 (T2).
- skills/subagent-driven-development/fleet.md: the `- Checker command check (#1157):` bullet's clean-root clause (T2).
- tests/scripts/test_checker_command_check_1157.py: pins of the changed bullets (T2).
- tests/scripts/test_checker_baseline_1698.py: the command check run end to end on a checkpointed tree (T2).

## Task graph

```mermaid
flowchart LR
  T1[autocommit baseline]
  T2[checker uses baseline]
  T3[baseline fails closed]
  %% taskgraph
  T1 --> T3
  T3 --> T2
  T1 -->|hard| T2
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 autocommit baseline :t1, 0, 523s
  T3 baseline fails closed :t3, 523, 503s
  T2 checker uses baseline :t2, 1025, 498s
```

critical path: T1 → T3 → T2 (25.4 min) · peak width 1 · predicted build 25.4 min · predicted total ≈ 44.5 min

## Autocommit

### T1 autocommit baseline · Complexity 3 (O-n) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/autocommit.py, tests/scripts/test_autocommit_baseline_1698.py, docs/tools.md
**Components:** 1
**LOC owned:** 220
**Tests:** fast
**Model:** sonnet
**Est. time:** 4 min (1 component, about 220 LOC, fast tests)
**Covers:** 1
**Consumes:** autocommit.load_state() -> dict | None (existing) · autocommit.plan_key(plan) -> str | Path | None (existing) · autocommit.plan_stem(plan) -> str | None (existing) · plan_tools.resolve_plan(path: str) -> Path (existing)
**Produces:** autocommit.baseline(plan: str | None) -> Baseline
  e.g. clean checkpointed tree -> Baseline(header="baseline: HEAD 1a2b3c4d5e + 2 checkpointed files at 9f8e7d6c5b", actions=[])
  e.g. command wrote src/a.py and fixtures/out.json -> actions lines ["delete fixtures/out.json", "restore <full sha>:src/a.py"]
**Review Focus:** protocol: `test_extra_argument_is_usage_error`, `test_missing_checkpoint_commit_exits_2`; encoding: `test_path_with_a_space`; file: `test_mode_only_changes`, `test_command_changes_get_one_line_each`; state: `test_state_of_another_plan_is_ignored`, `test_read_only`
**Test code (verbatim):** tests/scripts/test_autocommit_baseline_1698.py
```python
"""#1698: `autocommit baseline`: the tree against HEAD plus the run's checkpointed task files."""
import json
import sys

import pytest

from test_autocommit import SCRIPTS, checkpoint, git, make_repo, run, write

sys.path.insert(0, str(SCRIPTS))
import autocommit  # noqa: E402


@pytest.fixture
def repo(tmp_path):
    r = make_repo(tmp_path)
    write(r, "src/a.py", "a = 0\n")
    write(r, "src/old.py", "old = 1\n")
    write(r, "bin/run.sh", "#!/bin/sh\necho hi\n")
    (r / "bin" / "run.sh").chmod(0o755)
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "files")
    return r


def task_t1(repo):
    write(repo, "src/a.py", "a = 1\n")
    write(repo, "tests/test_a.py", "def test_p():\n    assert 1\n")
    r = checkpoint(repo, "T1")
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads((repo / ".superlite" / "checkpoints.json").read_text())["entries"][-1]["sha"]


def baseline(repo, *args):
    r = run("autocommit", "baseline", "--plan", "plan.md", *args, cwd=repo)
    return r.returncode, r.stdout.splitlines(), r.stderr


def head(repo):
    return git(repo, "rev-parse", "HEAD")[:10]


def snap(repo):
    return (git(repo, "status", "--porcelain"), git(repo, "for-each-ref"), git(repo, "ls-files", "--stage"),
            (repo / ".superlite" / "checkpoints.json").read_bytes())


def test_no_checkpoints_clean_tree(repo):
    assert baseline(repo) == (0, [f"baseline: HEAD {head(repo)}"], "")


def test_no_checkpoints_lists_changes_against_head(repo):
    write(repo, "src/old.py", "old = 2\n")
    rc, out, _ = baseline(repo)
    assert rc == 1 and out[1:] == ["restore HEAD:src/old.py"]


def test_checkpointed_tree_is_clean(repo):
    sha = task_t1(repo)
    assert git(repo, "status", "--porcelain") != ""
    assert baseline(repo) == (0, [f"baseline: HEAD {head(repo)} + 2 checkpointed files at {sha[:10]}"], "")


def test_command_changes_get_one_line_each(repo):
    sha = task_t1(repo)
    write(repo, "src/a.py", "a = 2\n")
    write(repo, "fixtures/out.json", "{}\n")
    write(repo, "src/old.py", "old = 2\n")
    (repo / "bin" / "run.sh").unlink()
    rc, out, _ = baseline(repo)
    assert rc == 1
    assert out[1:] == ["restore HEAD:bin/run.sh", "chmod +x bin/run.sh", "delete fixtures/out.json",
                       f"restore {sha}:src/a.py", "restore HEAD:src/old.py"]


def test_checkpointed_file_deleted_after_checkpoint(repo):
    sha = task_t1(repo)
    (repo / "tests" / "test_a.py").unlink()
    rc, out, _ = baseline(repo)
    assert rc == 1 and out[1:] == [f"restore {sha}:tests/test_a.py"]


def test_mode_only_changes(repo):
    (repo / "bin" / "run.sh").chmod(0o644)
    (repo / "src" / "old.py").chmod(0o755)
    rc, out, _ = baseline(repo)
    assert rc == 1 and out[1:] == ["chmod +x bin/run.sh", "chmod -x src/old.py"]


def test_run_files_are_skipped(repo):
    task_t1(repo)
    write(repo, "plan.progress.md", "- T1 done\n")
    write(repo, ".superlite/notes.md", "x\n")
    write(repo, "src/__pycache__/a.cpython-312.pyc", "x")
    rc, out, _ = baseline(repo)
    assert rc == 0, out


def test_path_with_a_space(repo):
    write(repo, "docs/my file.txt", "x\n")
    rc, out, _ = baseline(repo)
    assert rc == 1 and out[1:] == ["delete docs/my file.txt"]


def test_state_of_another_plan_is_ignored(repo, monkeypatch):
    monkeypatch.chdir(repo)
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "0")
    write(repo, "src/a.py", "a = 1\n")
    autocommit.record("T1", "t", ["src/a.py"], "other.md")
    rc, out, _ = baseline(repo)
    assert rc == 1 and out == [f"baseline: HEAD {head(repo)}", "restore HEAD:src/a.py"]


def test_read_only(repo):
    task_t1(repo)
    write(repo, "src/a.py", "a = 2\n")
    before = snap(repo)
    baseline(repo)
    assert snap(repo) == before


def test_extra_argument_is_usage_error(repo):
    rc, _, err = baseline(repo, "extra")
    assert rc == 2 and "usage" in err


def test_missing_checkpoint_commit_exits_2(repo):
    task_t1(repo)
    st = repo / ".superlite" / "checkpoints.json"
    data = json.loads(st.read_text())
    data["entries"][-1]["sha"] = "0" * 40
    st.write_text(json.dumps(data))
    rc, _, err = baseline(repo)
    assert rc == 2 and f"baseline: checkpoint {'0' * 40} not found" in err
```
**Steps:** 1 write the test file, 2 run: FAIL, 3 implement, 4 run: PASS, 5 tools.md row, 6 run every test file that names docs/tools.md or autocommit.py.
**Notes:** `Baseline` is a frozen dataclass `(header: str, actions: list[str])`; `main` prints the header, then each action line, and returns 0 when `actions` is empty, else 1. Header: `baseline: HEAD <HEAD sha[:10]>`, plus ` + <n> checkpointed files at <newest sha[:10]>` when the state is used (n = the union of `entries[*].files`). The state is used when it has entries and, given a plan, `plan_key(state["plan"]) == plan_key(<resolved plan file>)`. Resolve `--plan` to an absolute plan file (`plan_tools.resolve_plan`; a run folder with no plan file: no plan, no stem) BEFORE main's `os.chdir(root)`. Candidates: every `git status --porcelain -z --untracked-files=all --no-renames` path not skipped by dirty_outside's rules (with that plan's stem), plus every path `git ls-tree -r -z <newest> -- <files>` lists, plus each checkpointed name that is a file on disk. Expected `(mode, blob)` from `ls-tree -r -z` of the newest checkpoint (path held by a checkpoint, as a name or under a folder name) or of HEAD (else; unborn HEAD: nothing expected); actual from `os.lstat` (100755 when the owner exec bit is set, 100644 otherwise, 120000 for a symlink with the blob of its target text) and one batched `git hash-object` for regular files. Pass names with `GIT_LITERAL_PATHSPECS=1` (#1557). Actions per path, sorted by path: expected none, actual present: `delete <path>`; actual none or blob differs: `restore <rev>:<path>` (rev `HEAD` or the newest full sha), then `chmod +x`/`chmod -x <path>` when the expected exec bit differs from the file's exec bit after `cat-file > path` (a new file is not executable); same blob, other exec bit: only the chmod line. A missing newest checkpoint commit: stderr `baseline: checkpoint <sha> not found; run sl autocommit status`, exit 2. Any argument besides `--plan P`: usage on stderr, exit 2. Read-only: no index, ref, object or state write. Add `baseline` to the module docstring and the usage string. docs/tools.md: a new row right after the `autocommit` row, `| \`autocommit baseline\` (#1698) | ... |`, naming the baseline, the skipped run files, the four line forms, exit 0/1/2 and that a checker command check uses it (agents/checker.md Command checks).

### T3 baseline fails closed · Complexity 3 (O-n) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/autocommit.py, tests/scripts/test_autocommit_baseline_1698.py, docs/tools.md
**Components:** 1
**LOC owned:** 140
**Tests:** fast
**Model:** sonnet
**Est. time:** 3 min (1 component, about 140 LOC, fast tests)
**Covers:** 1
**Consumes:** autocommit.baseline(plan: str | None) -> Baseline (T1)
**Produces:** none (two new line kinds of `autocommit baseline`: `staged <path>`, `symlink <path>`)
**Review Focus:** file: `test_symlink_over_a_file_is_deleted_first`, `test_symlink_over_a_folder`, `test_baseline_symlink_is_reported_not_restored`, `test_checkpointed_folder_child_recreated`; state: `test_staged_change_is_listed`, `test_index_bytes_unchanged`; encoding: `test_newline_in_a_path_exits_2`
**Test code (verbatim):** append to tests/scripts/test_autocommit_baseline_1698.py (add `import os` at the top)
```python
def test_symlink_over_a_file_is_deleted_first(repo, tmp_path):
    target = tmp_path / "outside.txt"
    target.write_text("keep\n")
    (repo / "src" / "old.py").unlink()
    (repo / "src" / "old.py").symlink_to(target)
    rc, out, _ = baseline(repo)
    assert rc == 1 and out[1:] == ["delete src/old.py", "restore HEAD:src/old.py"]
    assert target.read_text() == "keep\n"


def test_symlink_over_a_folder(repo, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    (other / "run.sh").write_text("#!/bin/sh\necho hi\n")
    (repo / "bin" / "run.sh").unlink()
    (repo / "bin").rmdir()
    (repo / "bin").symlink_to(other)
    rc, out, _ = baseline(repo)
    assert rc == 1 and out[1:] == ["delete bin", "restore HEAD:bin/run.sh", "chmod +x bin/run.sh"]


def test_baseline_symlink_is_reported_not_restored(repo):
    (repo / "link").symlink_to("README.md")
    git(repo, "add", "link")
    git(repo, "commit", "-q", "-m", "link")
    (repo / "link").unlink()
    rc, out, _ = baseline(repo)
    assert rc == 1 and out[1:] == ["symlink link"]


def test_staged_change_is_listed(repo):
    write(repo, "src/old.py", "old = 2\n")
    git(repo, "add", "src/old.py")
    write(repo, "src/old.py", "old = 1\n")
    rc, out, _ = baseline(repo)
    assert rc == 1 and out[1:] == ["staged src/old.py"]


def test_checkpointed_folder_child_recreated(repo, monkeypatch):
    write(repo, "src/pkg/x.py", "x = 1\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "pkg")
    (repo / "src" / "pkg" / "x.py").unlink()
    (repo / "src" / "pkg").rmdir()
    monkeypatch.chdir(repo)
    monkeypatch.setenv("SUPERLITE_AUTOCOMMIT", "0")
    autocommit.record("T1", "t", ["src/pkg"], "plan.md")
    write(repo, "src/pkg/x.py", "x = 1\n")
    rc, out, _ = baseline(repo)
    assert rc == 1 and out[1:] == ["delete src/pkg/x.py"]


def test_newline_in_a_path_exits_2(repo):
    write(repo, "bad\nname.txt", "x\n")
    rc, _, err = baseline(repo)
    assert rc == 2 and 'baseline: path with a newline: "bad\\nname.txt"' in err


def test_index_bytes_unchanged(repo):
    task_t1(repo)
    p = repo / "src" / "old.py"
    st = os.stat(p)
    os.utime(p, (st.st_atime + 10, st.st_mtime + 10))
    idx = repo / ".git" / "index"
    before = idx.read_bytes()
    baseline(repo)
    assert idx.read_bytes() == before
```
**Steps:** 1 append the tests, 2 run: FAIL, 3 implement, 4 run: PASS (the whole file), 5 tools.md row, 6 run every test file that names docs/tools.md or autocommit.py.
**Notes:** Every git call `baseline` makes runs with `GIT_OPTIONAL_LOCKS=0` in its env, so `git status` never rewrites the index. A status or ls-tree path holding a newline: stderr `baseline: path with a newline: <json.dumps(path)>`, exit 2, before any action line prints. Candidates also take every path `git ls-tree -r -z HEAD -- <checkpointed names>` lists. A path with a symlink ancestor below ROOT counts as absent (its own `os.lstat` would follow the link). Per path, in this order: an actual symlink where the baseline holds no symlink gives `delete <path>` first, then `restore`/`chmod` as for an absent file; a baseline symlink (mode 120000) that differs gives one `symlink <path>` line and nothing else for that path; `staged <path>` comes last for a path whose index entry differs from HEAD (`git diff --cached --name-only -z --no-renames HEAD`, or every `git ls-files -z` path when HEAD is unborn), the same skip rules applied. Paths stay sorted, so `delete bin` comes before `restore HEAD:bin/run.sh`. docs/tools.md `autocommit baseline` row: add the `staged` and `symlink` lines (both mean the checker cannot put the path back), `GIT_OPTIONAL_LOCKS=0` and the newline exit 2.

## Checker

### T2 checker uses baseline · Complexity 2 (O-1) · Est. context 40k
**Owns:** agents/checker.md, skills/subagent-driven-development/fleet.md, tests/scripts/test_checker_command_check_1157.py, tests/scripts/test_checker_baseline_1698.py
**Components:** 1
**LOC owned:** 120
**Tests:** fast
**Model:** sonnet
**Est. time:** 3 min (1 component, about 120 LOC, fast tests)
**Covers:** 1
**Consumes:** autocommit.baseline(plan: str | None) -> Baseline (T1)
**Produces:** none (agent rules text and tests)
**Review Focus:** file: `test_command_check_starts_on_checkpointed_tree`; protocol: `test_restore_forms_pass_the_worker_git_rule_1449` with the new forms
**Test code (verbatim):** tests/scripts/test_checker_baseline_1698.py
```python
"""#1698: a checker command check starts on a tree whose only changes are checkpointed task files."""
import os
import shlex
import subprocess
import sys
from pathlib import Path

from test_autocommit import checkpoint, git, make_repo, run, write

ROOT = Path(__file__).resolve().parents[2]
TASK_A = "def parse(t):\n    return t.split()\n"
REC = ("import os, pathlib\n"
       "pathlib.Path('fixtures').mkdir(exist_ok=True)\n"
       "pathlib.Path('fixtures/started').write_text('1')\n"
       "pathlib.Path('fixtures/load.json').write_text('{}')\n"
       "pathlib.Path('src/a.py').write_text('a = 2\\n')\n"
       "os.remove('bin/run.sh')\n")


def baseline(repo):
    r = run("autocommit", "baseline", "--plan", "plan.md", cwd=repo)
    return r.returncode, r.stdout.splitlines()


def put_back(repo, lines):  # the forms agents/checker.md Command checks names, one command per line, in order
    q = shlex.quote
    for line in lines:
        word, _, rest = line.partition(" ")
        if word == "restore":
            rev, _, path = rest.partition(":")
            subprocess.run(["bash", "-c", f"mkdir -p {q(str((repo / path).parent))}"], check=True)
            subprocess.run(["bash", "-c", f"git -C {q(str(repo))} cat-file --filters {q(rev + ':' + path)} > {q(str(repo / path))}"], check=True)
        elif word == "chmod":
            flag, _, path = rest.partition(" ")
            subprocess.run(["chmod", flag, str(repo / path)], check=True)
        else:
            assert word == "delete", line
            subprocess.run(["rm", str(repo / rest)], check=True)


def test_command_check_starts_on_checkpointed_tree(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/a.py", "a = 0\n")
    write(repo, "bin/run.sh", "#!/bin/sh\necho hi\n")
    (repo / "bin" / "run.sh").chmod(0o755)
    write(repo, "rec.py", REC)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "files")
    write(repo, "src/a.py", TASK_A)
    write(repo, "tests/test_a.py", "def test_p():\n    assert 1\n")
    assert checkpoint(repo, "T1").returncode == 0
    assert git(repo, "status", "--porcelain") != ""
    rc, out = baseline(repo)
    assert rc == 0, out
    head_line = out[0]
    ran = subprocess.run([sys.executable, "rec.py"], cwd=repo)
    assert ran.returncode == 0 and (repo / "fixtures" / "started").exists()
    rc, out = baseline(repo)
    assert rc == 1 and out[0] == head_line
    assert [x.split(" ")[0] for x in out[1:]] == ["restore", "chmod", "delete", "delete", "restore"]
    put_back(repo, out[1:])
    assert baseline(repo) == (0, [head_line])
    assert (repo / "src" / "a.py").read_text() == TASK_A
    assert os.access(repo / "bin" / "run.sh", os.X_OK)
    assert not (repo / "fixtures" / "load.json").exists()


def test_checker_md_names_the_baseline():
    text = (ROOT / "agents" / "checker.md").read_text(encoding="utf-8")
    sec = text.split("## Command checks", 1)[1].split("\n## ", 1)[0]
    for part in ("`<abs sl> autocommit baseline --plan PLAN`", "checkpoint", "NOT REACHABLE", "`restore <rev>:<path>`",
                 "`git -C <ROOT> cat-file --filters <rev>:<path> > <ROOT>/<path>`", "`chmod -x <ROOT>/<path>`",
                 "`delete <path>`", "`rm <ROOT>/<path>`", "`staged <path>`", "`symlink <path>`", "exit 2",
                 "`Not put back: <path>`"):
        assert part in sec, part
    assert "status --porcelain` must print nothing" not in sec
    fleet = (ROOT / "skills" / "subagent-driven-development" / "fleet.md").read_text(encoding="utf-8")
    line = next(x for x in fleet.splitlines() if x.startswith("- Checker command check (#1157): "))
    assert "autocommit baseline --plan $PLAN` exits 0" in line and "no busy implementer, fixer or reviewer" in line
```
**Steps:** 1 write the test file, 2 run: FAIL, 3 rewrite the text, 4 update the #1157 pins, 5 run: PASS, then every test file that names agents/checker.md or fleet.md.
**Notes:** agents/checker.md Command checks keeps bullet 1 and replaces bullets 2 to 4 with these, word for word:
"- Before each one run `<abs sl> autocommit baseline --plan PLAN`. It compares the tree and the index with HEAD plus the run's checkpointed task files at their newest checkpoint (with autocommit off, a checkpointed task's files stay changed in the tree by design) and skips `.superlite/` and the plan's own files. Its first line names that baseline; keep it. It must exit 0. Exit 1 makes that check NOT REACHABLE, naming the paths its lines list; exit 2 makes it NOT REACHABLE, quoting its error. Never put back what you did not write."
"- Run the command once from ROOT. Then run `autocommit baseline` again: its lines name each path the command changed, created or deleted. When it exits 2 or its first line differs from the precheck's, the run changed under you: put nothing back, give each path the command wrote a `Not put back: <path>` line, and run no further command check. Judge the command from its exit code, its output and those lines, against `see:`. Read a listed file for its new content; `git -C <ROOT> cat-file -p <rev>:<path>` prints its baseline content. A written file kept as evidence is copied first to `.superlite/check/C<n>-<file name>` under ROOT."
"- Then put the tree back before the next check, one command per line of that run, in order: `restore <rev>:<path>` is `git -C <ROOT> cat-file --filters <rev>:<path> > <ROOT>/<path>` (a folder the command deleted first gets `mkdir -p <ROOT>/<folder>`), `chmod +x <path>` is `chmod +x <ROOT>/<path>`, `chmod -x <path>` is `chmod -x <ROOT>/<path>` and `delete <path>` is `rm <ROOT>/<path>`. A `staged <path>` or `symlink <path>` line gets a `Not put back: <path>` line instead: you cannot unstage a file or recreate a link. Never `git checkout`, `git restore` or `git stash`: a fleet worker's git rule refuses them. Then run `autocommit baseline` once more: each path it still lists gets a `Not put back: <path>` line in your report. `status`, `diff` and `cat-file` are the only git commands you run; ignored output (`.build/`) stays."
fleet.md `- Checker command check (#1157):` bullet: replace `whenever the run root is clean:` with ``while no worker edits the run root (no busy implementer, fixer or reviewer) and `"$SL" autocommit baseline --plan $PLAN` exits 0 (no change in the run root but checkpointed task files at their checkpoint and the plan's own files, #1698):``; the rest of the line stays.
test_checker_command_check_1157.py: `RESTORE` becomes `"git -C <ROOT> cat-file --filters <rev>:<path> > <ROOT>/<path>"`; `test_checker_md_command_checks` pins `` "`<abs sl> autocommit baseline --plan PLAN`" `` instead of the status line, the new RESTORE, and `` "`delete <path>`" `` instead of `` "`??`" ``; `test_command_checks_name_no_refused_git_1449` drops the `old mode 100755` pin and adds `` "`chmod -x <ROOT>/<path>`" ``, `` "`rm <ROOT>/<path>`" ``; the two form tests replace `<rev>` with `HEAD`, and the hook test also checks `chmod -x <ROOT>/<path>`, `rm <ROOT>/<path>` and `git -C <ROOT> cat-file -p <rev>:<path>`. Line 17 of checker.md stays byte-identical.

## Review Focus

Package autocommit baseline (CLI): protocol (arguments, exit codes 0/1/2), encoding (a path with a space, literal pathspecs), file (modes, a deleted folder, a new file), state (a stale state of another plan, a missing checkpoint commit, read-only). Cases are in T1 and T3. **Probe entry:** none (autocommit's other subcommands write refs and commits; a fuzzed run is unsafe).
Package checker rules (agent text): file (the documented put-back brings a checkpointed tree back with the task work kept), protocol (each form passes block-unsafe-kill as a fleet checker). Cases are in T2. **Probe entry:** none (agent rules text, no runnable entry).

## Self-review

Coverage: #1698 (spec 1) maps to T1 (the tool), T3 (its fail-closed cases from the plan pass) and T2 (the checker uses it; the Done-when test). No placeholders. T3 edits T1's files and T2's test runs the CLI with T3's line kinds: hard edges. No shared files between the two tasks.
