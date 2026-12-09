# B490: cut process spawns in two hot hooks (#1530, #1531)

**Goal:** `hooks/compact-nudge` exits before starting Python once the session's hint marker exists (#1530); `hooks/final-review-check` reads the branch and the default branch from git's files and checks the warned file before any git call that is left (#1531). Every documented behaviour stays.
**Architecture:** bash builtins only. compact-nudge takes `session_id` with the regex the other hooks use and tests `$SL_SD/compact-hint.<sid>`. final-review-check finds the checkout with `_sl_top`, the git dir and common dir with `_sl_common` (hooks/superlite-state.sh, which gains `SL_GITDIR`), reads `<gitdir>/HEAD` and `<common>/refs/remotes/origin/HEAD` with `_sl_line`, and falls back to today's git calls for anything it cannot read.
**Tech stack:** bash hooks, pytest through `sl run_tests`.
**Spec:** docs/plans/2026-12-09-hook-spawn-cuts-b490.md (this file, section Design; issues #1530, #1531).
**Detail:** tests
**Wave0:** none

## Global constraints

- Files this batch may touch: hooks/compact-nudge, hooks/final-review-check, hooks/superlite-state.sh (no batch holds it), and the new test files the tasks own. docs/hooks.md stays as it is: no documented behaviour changes.
- Hooks stay bash builtins on the fast paths, fail open (exit 0, no output on any internal error) and keep their output byte-identical.
- Standing note from main (follow it): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b490-hook-spawn-cuts/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

## Design

Understanding: both issues come from a performance hunt. #1530: every UserPromptSubmit of a session with a run starts `compact_due.py`, which exits 1 at once when `compact-hint.<sid>` exists. #1531: every Stop of a main session runs three to five git processes before its cheap exits (default branch, warned branch).

compact-nudge: after `superlite_has_run`, `re='"session_id"[[:space:]]*:[[:space:]]*"([A-Za-z0-9_-]{1,128})"'`; when it matches and `[ -e "$SL_SD/compact-hint.${BASH_REMATCH[1]}" ]`, exit 0. For that character set `compact_due._marker_name(sid)` is `compact-hint.<sid>`; `-e` matches its `Path.exists()`. A missing or other session id leaves the check to Python as today.

final-review-check, after `cd "$proj"`:
1. `_sl_top "$PWD"`; empty: exit 0 (not in a work tree).
2. Unless `GIT_DIR` or `GIT_COMMON_DIR` is set (git's env wins over `.git`): `_sl_common "$top"`; read `$SL_GITDIR/HEAD`: `ref: refs/heads/.invalid` (a reftable stub) reads nothing; `ref: refs/heads/<b>` gives branch b; a 40 or 64 hex line is a detached HEAD: exit 0. Read `$SL_COMMON/refs/remotes/origin/HEAD`: `ref: refs/remotes/origin/<d>` gives default d.
3. No branch yet: today's `rev-parse --is-inside-work-tree` and `symbolic-ref --short -q HEAD` lines.
4. Default known and equal to the branch: exit 0. Then `sd`, then the warned-file loop (unchanged).
5. Default still unknown: today's origin/HEAD, main, master fallback, then the equality exit.
6. merge-base onward: unchanged.

`_sl_common` sets `SL_GITDIR`: `<top>/.git` for a folder, the resolved `gitdir:` path for a file, empty otherwise. No other caller reads it.

Ruling: `SL_GITDIR` is added to `_sl_common` instead of a second `gitdir:` parser in the hook (because `_sl_common` already resolves that path) - cost if wrong: one exported variable more in every hook that sources the file.
Ruling: the branch read from HEAD is the full name after `refs/heads/`; `git symbolic-ref --short` printed `heads/<b>` only when a tag of the same name made `<b>` ambiguous, so such a branch may be warned once more (because the file name is the exact branch) - cost: one extra warning per such branch.
Ruling: a HEAD that is a symlink (git before 1.5) reads as its target's SHA, so the hook treats it as detached and stays silent (because no supported git writes one) - cost: no warning in such a checkout. (superseded: T3 sends a symlinked HEAD to git)
Ruling: no `sl fleet placement exclude local`: the standing note says where compute goes, not a ban, and the machine config's `remote_margin` already sends workers to mxn while it has room.
Ruling: hyperfine is not installed on this Mac; the lead measures with timed loops of the base and the new hook, alternating, the same way before and after, plus git spawn counts through a logging `git` shim.
Ruling: plan pass (astra, sol): T3 takes the real findings: git env overrides before `_sl_top`, a symlinked HEAD, a branch or origin/HEAD target that is itself symbolic, stderr from an unreadable ref, a submodule test and a Windows skip for the sh shims.
Ruling: compact-nudge takes the first `session_id` match, as superlite_state does for the same payload: a UserPromptSubmit payload has it at the top level and a prompt is a JSON string whose quotes are escaped, so no nested key matches first.
Ruling: LAYERS stay unit and headless: scripts/test_layers.py's tui and evals globs match none of the batch's files; the standing note limits how often a layer runs, not which.
Ruling: the unit layer runs through `sl run_tests --full` as main's standing note says; #1627 sends a lead's full run to GitHub Actions on purpose.
LAYERS: unit, headless

## Coverage

| Category | State | Basis |
|---|---|---|
| Scope and success criteria | settled | #1530 and #1531 Change and Verify sections |
| Domain and data model | n/a | no data model |
| Persistence and migration | n/a | reads existing files only |
| Interfaces and contracts | ruled | hook output byte-identical; `SL_GITDIR` added (Ruling) |
| UI states | n/a | no UI |
| Concurrency and state ownership | n/a | one-shot hook calls |
| Error handling and recovery | ruled | unreadable or odd files fall back to today's git calls; fail open |
| Security and privacy | ruled | session id limited to `[A-Za-z0-9_-]{1,128}`, so no path escapes the state folder |
| Performance and limits | ruled | lead measures before and after (Ruling) |
| Observability | n/a | no new output |
| Testing strategy | settled | named tests per task with a fake python and a logging git shim |
| Compatibility | ruled | reftable, `GIT_DIR`, linked worktrees and submodules fall back or read the right git dir |
| Rollout | ruled | patch bump at ship |
| Research unknowns | n/a | none |

## Main diagram

```mermaid
flowchart LR
  UPS["UserPromptSubmit"] --> CN["compact-nudge"]
  CN -->|"marker exists"| X0["exit 0"]
  CN -->|"else"| PY["compact_due.py"]
  STOP["Stop"] --> FR["final-review-check"]
  FR --> ST["superlite-state.sh: _sl_top, _sl_common, _sl_line"]
  ST --> FILES["gitdir/HEAD, common/refs/remotes/origin/HEAD"]
  FR -->|"unreadable"| GIT["git calls as today"]
```

## File structure

- hooks/compact-nudge: the marker short-circuit (T1).
- tests/scripts/test_compact_nudge_marker_1530.py: T1's tests.
- hooks/superlite-state.sh: `_sl_common` sets `SL_GITDIR` (T2).
- hooks/final-review-check: file reads and the new order (T2).
- tests/scripts/test_final_review_check_spawns_1531.py: T2's tests.
- hooks/final-review-check, both new test modules: plan-pass edge cases (T3).

## Task graph

```mermaid
flowchart LR
  T1[compact-nudge marker short-circuit]
  T2[final-review-check reads git files]
  T3[final-review-check edge cases]
  %% taskgraph
  T1 --> T3
  T2 --> T3
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T2 final-review-check reads git files :t2, 0, 1086s
  T3 final-review-check edge cases from th :t3, 1086, 1037s
  section lane 2
  T1 compact-nudge marker short-circuit :t1, 0, 1027s
```

critical path: T2 → T3 (35.4 min) · peak width 2 · predicted build 35.4 min · predicted total ≈ 66.2 min

## Hooks

**Probe entry:** none (bash hooks; the named tests below run them)

### T1 compact-nudge marker short-circuit · Complexity 2 (O-1) · Est. context 30k
**Owns:** hooks/compact-nudge, tests/scripts/test_compact_nudge_marker_1530.py
**Components:** 1
**LOC owned:** 70
**Tests:** fast
**Model:** sonnet
**Est. time:** 2 min (1 component, about 70 LOC, fast tests)
**Covers:** Design
**Consumes:** superlite_state (existing) · superlite_has_run (existing) · compact_due._marker_name(sid: str | None) -> str (existing)
**Produces:** none (hook behaviour only)
**Review Focus:** state: `test_told_session_skips_python`, `test_other_sessions_marker_still_runs_python`, `test_sid_outside_the_set_leaves_the_check_to_python`
**Test code (verbatim):**
```python
import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOOK = ROOT / "hooks" / "compact-nudge"
BASH = shutil.which("bash")
_DROPPED = ("SUPERLITE_STATE_DIR", "CLAUDE_PLUGIN_ROOT", "SUPERLITE_NO_AUTOCOMPACT", "SUPERLITE_FLEET_WORKER",
            "SUPERLITE_FLEET_ROLE", "SUPERLITE_PYTHON", "SUPERLITE_HARNESS", "CLAUDE_CODE_ENTRYPOINT")


def _state(tmp_path):
    sl = tmp_path / ".superlite"
    sl.mkdir()
    (sl / ("orchestrator" + ".json")).write_text("{}", encoding="utf-8")
    return sl


def _run(tmp_path, sid):
    """Run the hook with a python stand-in that leaves <fake>.ran and exits 1 (not due)."""
    py = tmp_path / "fake-python"
    py.write_text('#!/bin/sh\n: > "$0.ran"\nexit 1\n', encoding="utf-8")
    py.chmod(py.stat().st_mode | stat.S_IXUSR)
    env = {k: v for k, v in os.environ.items() if k not in _DROPPED}
    env.update({"CLAUDE_PROJECT_DIR": str(tmp_path), "SUPERLITE_HOME": str(tmp_path / "home"),
                "SUPERLITE_PYTHON": str(py)})
    inp = json.dumps({"session_id": sid, "cwd": str(tmp_path), "hook_event_name": "UserPromptSubmit", "prompt": "go on"})
    r = subprocess.run([BASH, str(HOOK)], input=inp, capture_output=True, text=True, env=env, cwd=str(tmp_path))
    return r, (tmp_path / "fake-python.ran").exists()


def test_told_session_skips_python(tmp_path):
    (_state(tmp_path) / "compact-hint.s1").write_text("", encoding="utf-8")
    r, ran = _run(tmp_path, "s1")
    assert r.returncode == 0 and r.stdout == "" and not ran


def test_marker_folder_counts_as_told(tmp_path):   # compact_due checks Path.exists()
    (_state(tmp_path) / "compact-hint.s1").mkdir()
    r, ran = _run(tmp_path, "s1")
    assert r.returncode == 0 and r.stdout == "" and not ran


def test_other_sessions_marker_still_runs_python(tmp_path):
    (_state(tmp_path) / "compact-hint.s2").write_text("", encoding="utf-8")
    r, ran = _run(tmp_path, "s1")
    assert r.returncode == 0 and r.stdout == "" and ran


def test_sid_outside_the_set_leaves_the_check_to_python(tmp_path):
    (_state(tmp_path) / "compact-hint.ab").write_text("", encoding="utf-8")   # compact_due._marker_name("a.b")
    r, ran = _run(tmp_path, "a.b")
    assert r.returncode == 0 and r.stdout == "" and ran


def test_no_marker_runs_python(tmp_path):
    _state(tmp_path)
    r, ran = _run(tmp_path, "s1")
    assert r.returncode == 0 and ran
```
**Steps:** 1 write the tests, 2 run them: FAIL (keep the red summary line; the first two fail), 3 implement, 4 run them plus tests/scripts/test_compact_due.py and tests/scripts/test_hook_hosts_1046.py: PASS.
**Notes:** the check goes right after `superlite_has_run || exit 0`, before `superlite_tools`. Add one header comment clause: a session whose `compact-hint.<sid>` marker exists exits before Python starts. Nothing else in the hook changes.

### T2 final-review-check reads git files · Complexity 4 (O-1) · Est. context 40k
**Owns:** hooks/final-review-check, hooks/superlite-state.sh, tests/scripts/test_final_review_check_spawns_1531.py
**Components:** 2
**LOC owned:** 150
**Tests:** fast
**Model:** sonnet
**Est. time:** 4 min (2 components, about 150 LOC, fast tests)
**Covers:** Design
**Consumes:** _sl_top P (existing) · _sl_common TOP (existing) · _sl_line FILE (existing)
**Produces:** _sl_common TOP sets SL_GITDIR (the checkout's own git dir) besides SL_COMMON
**Review Focus:** state: `test_default_branch_spawns_no_git`, `test_warned_branch_without_origin_head_spawns_no_git`, `test_linked_worktree_reads_its_own_head_and_the_common_origin_head`; compatibility: `test_reftable_repo_asks_git`, `test_git_dir_env_asks_git`
**Test code (verbatim):**
```python
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HOOK = ROOT / "hooks" / "final-review-check"
BASH = shutil.which("bash")
GIT = shutil.which("git")


def git(cwd, *a):
    subprocess.run([GIT, "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=cwd, check=True, capture_output=True)


def commit_files(cwd, names):
    for n in names:
        p = Path(cwd) / n
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x\n")
    git(cwd, "add", "-A")
    git(cwd, "commit", "-m", "c")


def big(cwd):
    commit_files(cwd, [f"src/f{i}.py" for i in range(6)])


@pytest.fixture
def log(tmp_path):
    """A `git` first on PATH that logs each call to git.log, then runs the real git."""
    (tmp_path / "shim").mkdir()
    g = tmp_path / "shim" / "git"
    g.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{tmp_path / "git.log"}"\nexec "{GIT}" "$@"\n')
    g.chmod(0o755)
    return tmp_path / "git.log"


@pytest.fixture
def clone(tmp_path):
    up = tmp_path / "up"
    up.mkdir()
    git(up, "init", "-b", "trunk")
    commit_files(up, ["base.txt"])
    git(tmp_path, "clone", str(up), str(tmp_path / "cl"))
    return tmp_path / "cl"


def run(proj, log, env=None):
    e = {k: v for k, v in os.environ.items()
         if not k.startswith(("SUPERLITE_", "GIT_")) and k not in ("CLAUDE_PLUGIN_ROOT", "CLAUDE_CODE_ENTRYPOINT")}
    e.update({"CLAUDE_PROJECT_DIR": str(proj), "SUPERLITE_HOME": str(log.parent / "home"),
              "PATH": f"{log.parent / 'shim'}{os.pathsep}{os.environ['PATH']}", **(env or {})})
    log.unlink(missing_ok=True)
    r = subprocess.run([BASH, str(HOOK)], input="{}", capture_output=True, text=True, env=e)
    return r, (log.read_text().splitlines() if log.exists() else [])


def test_default_branch_spawns_no_git(clone, log):
    r, calls = run(clone, log)
    assert r.returncode == 0 and r.stdout == "" and calls == []


def test_warned_branch_spawns_no_git(clone, log):
    git(clone, "switch", "-c", "feat")
    big(clone)
    assert json.loads(run(clone, log)[0].stdout)["decision"] == "block"
    r, calls = run(clone, log)
    assert r.stdout == "" and calls == []


def test_warned_branch_without_origin_head_spawns_no_git(tmp_path, log):
    repo = tmp_path / "r"
    repo.mkdir()
    git(repo, "init", "-b", "main")
    commit_files(repo, ["base.txt"])
    git(repo, "switch", "-c", "feat")
    big(repo)
    assert json.loads(run(repo, log)[0].stdout)["decision"] == "block"
    r, calls = run(repo, log)
    assert r.stdout == "" and calls == []


def test_detached_head_spawns_no_git(clone, log):
    git(clone, "checkout", "--detach")
    r, calls = run(clone, log)
    assert r.stdout == "" and calls == []


def test_linked_worktree_reads_its_own_head_and_the_common_origin_head(clone, log, tmp_path):
    wt = tmp_path / "wt"
    git(clone, "worktree", "add", "-b", "side", str(wt))
    big(wt)
    assert "Branch side changes 6 files" in json.loads(run(wt, log)[0].stdout)["reason"]
    git(clone, "switch", "-c", "other")   # frees trunk for the worktree
    git(wt, "switch", "trunk")
    r, calls = run(wt, log)
    assert r.stdout == "" and calls == []


def test_reftable_repo_asks_git(tmp_path, log):
    repo = tmp_path / "rt"
    repo.mkdir()
    if subprocess.run([GIT, "init", "--ref-format=reftable", "-b", "main"], cwd=repo, capture_output=True).returncode:
        pytest.skip("git without reftable support")
    commit_files(repo, ["base.txt"])
    r, calls = run(repo, log)
    assert r.stdout == "" and calls   # HEAD holds the `.invalid` stub there: git names the branch
    git(repo, "switch", "-c", "feat")
    big(repo)
    assert "Branch feat changes" in json.loads(run(repo, log)[0].stdout)["reason"]


def test_git_dir_env_asks_git(clone, log):
    git(clone, "switch", "-c", "feat")
    big(clone)
    r, calls = run(clone, log, env={"GIT_DIR": str(clone / ".git")})
    assert json.loads(r.stdout)["decision"] == "block" and calls
```
**Steps:** 1 write the tests, 2 run them: FAIL (keep the red summary line; the four `spawns_no_git` tests and the worktree test fail), 3 implement, 4 run them plus tests/scripts/test_final_review_check.py, tests/scripts/test_t3_side_hooks.py, tests/scripts/test_hooks_contract.py, tests/scripts/test_telemetry_gates_933.py, tests/scripts/test_fleet_hooks.py, tests/scripts/test_session_state.py and tests/regression/test_state_hook_order.py: PASS.
**Notes:** follow the Design steps 1-6 exactly. `_sl_common`: `SL_GITDIR=""` at its start, `SL_GITDIR="$top/.git"` in the folder case, `SL_GITDIR="$gd"` once `gd` is resolved; extend its header comment by one clause. In final-review-check keep the header comment's list of silent cases; name the file reads in one comment line. The `[[ =~ ]]` detached test is `^[0-9a-f]{40}([0-9a-f]{24})?$`.

### T3 final-review-check edge cases from the plan pass · Complexity 3 (O-1) · Est. context 35k
**Owns:** hooks/final-review-check, tests/scripts/test_final_review_check_spawns_1531.py, tests/scripts/test_compact_nudge_marker_1530.py
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Est. time:** 3 min (1 component, about 110 LOC, fast tests)
**Covers:** Design
**Consumes:** _sl_common TOP sets SL_GITDIR (the checkout's own git dir) besides SL_COMMON (T2) · _sl_line FILE (existing)
**Produces:** none (hook behaviour only)
**Review Focus:** compatibility: `test_git_dir_outside_the_work_tree_asks_git`, `test_symlinked_head_asks_git`, `test_branch_alias_asks_git`, `test_chained_origin_head_asks_git`; protocol: `test_unreadable_head_is_silent_on_stderr`; file: `test_submodule_reads_its_own_head`
**Test code (verbatim):** in tests/scripts/test_final_review_check_spawns_1531.py delete `test_git_dir_env_asks_git` (it points GIT_DIR at the `.git` the fast path finds anyway) and add these; add `pytestmark = pytest.mark.skipif(os.name == "nt", reason="the tests put sh shims on PATH")` below the imports of both new test modules (tests/scripts/test_compact_nudge_marker_1530.py gains `import pytest`).
```python
def _repo_on_feat(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    git(repo, "init", "-b", "main")
    commit_files(repo, ["base.txt"])
    git(repo, "switch", "-c", "feat")
    big(repo)
    return repo


def test_git_dir_outside_the_work_tree_asks_git(tmp_path, log):
    repo = _repo_on_feat(tmp_path)
    gd = tmp_path / "gd"
    (repo / ".git").rename(gd)   # no `.git` above the work tree: only GIT_DIR and GIT_WORK_TREE name it
    r, calls = run(repo, log, env={"GIT_DIR": str(gd), "GIT_WORK_TREE": str(repo)})
    assert json.loads(r.stdout)["decision"] == "block" and calls


def test_symlinked_head_asks_git(tmp_path, log):
    repo = _repo_on_feat(tmp_path)
    head = repo / ".git" / "HEAD"
    head.unlink()
    head.symlink_to("refs/heads/feat")   # the core.preferSymlinkRefs layout
    r, calls = run(repo, log)
    assert "Branch feat changes" in json.loads(r.stdout)["reason"] and calls


def test_branch_alias_asks_git(tmp_path, log):
    repo = _repo_on_feat(tmp_path)
    git(repo, "symbolic-ref", "refs/heads/alias", "refs/heads/feat")
    git(repo, "symbolic-ref", "HEAD", "refs/heads/alias")
    shown = subprocess.run([GIT, "symbolic-ref", "--short", "-q", "HEAD"], cwd=repo, capture_output=True,
                           text=True).stdout.strip()
    r, calls = run(repo, log)
    assert f"Branch {shown} changes" in json.loads(r.stdout)["reason"] and calls


def test_chained_origin_head_asks_git(clone, log):
    git(clone, "symbolic-ref", "refs/remotes/origin/current", "refs/remotes/origin/trunk")
    git(clone, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/current")
    git(clone, "switch", "-c", "current")
    big(clone)
    r, calls = run(clone, log)
    assert json.loads(r.stdout)["decision"] == "block" and calls


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs file modes that bind")
def test_unreadable_head_is_silent_on_stderr(clone, log):
    head = clone / ".git" / "HEAD"
    head.chmod(0)
    try:
        r, _ = run(clone, log)
    finally:
        head.chmod(0o644)
    assert r.returncode == 0 and r.stdout == "" and r.stderr == ""


def test_submodule_reads_its_own_head(clone, log, tmp_path):
    parent = tmp_path / "p"
    parent.mkdir()
    git(parent, "init", "-b", "main")
    commit_files(parent, ["base.txt"])
    git(parent, "-c", "protocol.file.allow=always", "submodule", "add", str(tmp_path / "up"), "sub")
    sub = parent / "sub"
    r, calls = run(sub, log)
    assert r.stdout == "" and calls == []   # the submodule sits on trunk, its own default
    git(sub, "switch", "-c", "subfeat")
    big(sub)
    assert "Branch subfeat changes" in json.loads(run(sub, log)[0].stdout)["reason"]
```
**Steps:** 1 write the tests, 2 run them: FAIL (keep the red summary line; all but the submodule test fail), 3 implement, 4 run both new test modules plus tests/scripts/test_final_review_check.py and tests/scripts/test_hooks_contract.py: PASS.
**Notes:** in final-review-check: (a) the fast path runs only when `GIT_DIR`, `GIT_COMMON_DIR` and `GIT_WORK_TREE` are all unset, and `_sl_top "$PWD"` with its `exit 0` moves inside it, so with any of them set the hook goes straight to today's git lines; (b) the new `_sl_common` and `_sl_line` calls get `2>/dev/null`; (c) a HEAD for which `[ -L ]` holds reads nothing (git names the branch); (d) after HEAD gives branch b, `$SL_COMMON/refs/heads/<b>` that is a symlink or whose first line starts with `ref: ` empties the branch again (git resolves the chain); (e) the same for origin/HEAD: a symlinked origin/HEAD reads nothing, and a target `$SL_COMMON/refs/remotes/origin/<d>` that is a symlink or starts with `ref: ` empties `def`, so the later git line resolves it. Builtins only; no new spawn on the plain paths.

## Review Focus

Package hooks: app type CLI (bash hooks on stdin JSON). Categories: state (marker and warned file), file (git dir layouts: folder, linked worktree, submodule, reftable), protocol (output byte-identical, fail open). Specific risks: a session id that `_marker_name` would rewrite; a linked worktree reading the main checkout's HEAD; a reftable HEAD stub read as a branch named `.invalid`.

## Self-review

Coverage: #1530 is T1, #1531 is T2. No placeholders. No edges: T1 and T2 share no file. Measurements are the lead's, after both commits.
