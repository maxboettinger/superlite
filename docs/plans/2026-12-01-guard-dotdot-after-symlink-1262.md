# B390: the coordinator guard follows an existing link before a `..` (#1262)

**Goal:** a Bash write path is judged where the kernel lands: each existing link before a `..` is followed first, so `echo y > S/e/../x.txt` with `S/e` a link into the project is judged as a project write; a link the same call made counts the same way; a `..` after a folder the guard cannot read is unknown.
**Architecture:** one new pair of helpers in guard_judge.py (`_land`, `_lands`) replaces the lexical `_real(_clean(x))` at the write-judging sites; `_via_alias` walks the path one `..` at a time; `_alias_record` keeps `..` in link sources and adds the kernel's place as a key.
**Tech stack:** Python 3.10+ (stdlib only), pytest via `sl run_tests`.
**Spec:** issue #1262 (What is wrong: "`guard_judge._clean` folds `..` with `os.path.normpath` before any link is resolved, and `_judge_path0` then resolves the already-folded path with `_real`." Expected: "A path is judged where the shell would write it: every existing link before a `..` is followed first, and a write that lands in the project is judged as a project write." Suggested fix: "In `_judge_path0` (and `_via_alias`), resolve the longest existing prefix before each `..` component with `realpath` and fold `..` only after that; a prefix that cannot be read stays unknown. Add regression tests for a relative and an absolute path through such a link.")
**Detail:** full
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/guard_judge.py, tests/scripts/test_guard_dotdot_symlink_1262.py, docs/hooks.md (one bullet; no open batch lists it). Never edit guard_tools.py (batch B389 owns it), fleet_placement.py (B387) or findings.py (B388).
- Every verdict is old OR new: a write whose kernel place and lexical place differ passes only when both pass; no command that blocked before may pass after.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b390-guard-dotdot-after-symlink/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

## Design

Today `_judge_path0` computes `full = _clean(base + "/" + p)` (os.path.normpath) and `real = _real(full)`: the `..` is folded before realpath sees the link, so the guard climbs from the link's name while the kernel climbs from its target. os.path.realpath on the unfolded path already walks parts in order and follows each link before the `..` after it, which is the kernel's rule; the fix feeds it the unfolded path.

Ruling: judge both places: `_lands(p)` returns the kernel's real path first, then the lexical fold's real path when it differs, and each site blocks when either form blocks (because a link the same call removes or re-points can move the write back to the lexical place, and the guard fails closed; cost if wrong: a write through a project link to an outside folder, `src/o/../x`, stays blocked as before) (lead's ruling).
Ruling: a `..` after a folder the guard cannot read is the whole command unknown: `_land` stats the unfolded prefix before the last `..`; FileNotFoundError and NotADirectoryError keep the old fold (the shell's write fails there too), any other OSError (EACCES, ELOOP, ENAMETOOLONG) raises `_Unknown("unread")`, and `judge` names it "a `..` after a folder the guard cannot read" (the issue: "a prefix that cannot be read stays unknown") (lead's ruling).
Ruling: [scope] adjacent fix: the same fold sits in the three sibling sites that decide inside/outside from a raw path (the lone-dot-glob folder check, the outside-destination list of ln, `_link_escape`'s source) and in `_alias_record` (a link source with `..` after a link, the link's kernel place as alias key); all four take `_lands`/`_land` in this batch, since they are guard_judge.py lines of the same defect and need no new decision (lead's ruling).
Ruling: Edit/Write tool paths (`_owns_ok`) and script runs (`_run_script`, `_disk_script`) keep their lexical fold: they are not shell writes and the issue names neither (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  W["write target (raw path)"] --> J0["_judge_path0"]
  J0 --> L["_lands: kernel place, lexical place"]
  L --> V["_judge_real per place"]
  J0 -- "None and aliases" --> VA["_via_alias: walk one `..` per round"]
  VA --> H["_alias_hit: longest destination key"]
  H --> J0
  LN["ln / code links"] --> AR["_alias_record: raw source, kernel-place key"]
  AR --> H
```

## File structure

- skills/subagent-driven-development/scripts/guard_judge.py: `_land`, `_lands`, `_judge_real` (split out of `_judge_path0`), `_alias_hit` (split out of `_via_alias`), the edited sites.
- tests/scripts/test_guard_dotdot_symlink_1262.py: the regression tests below.
- docs/hooks.md: one `block-coordinator-edits` bullet after the #1242/#1249 one.

## Task graph

```mermaid
flowchart LR
  T1[guard follows links before dotdot]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 guard follows links before dotdot :t1, 0, 270s
```

critical path: T1 (4.5 min) · peak width 1 · predicted build 4.5 min · predicted total ≈ 13.0 min

## Guard

### T1 guard follows links before dotdot · Complexity 6 (O-1) · Est. context 60k
**Owns:** skills/subagent-driven-development/scripts/guard_judge.py, tests/scripts/test_guard_dotdot_symlink_1262.py, docs/hooks.md
**Components:** 2
**LOC owned:** 210
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 5 min (2 components, about 210 LOC, fast tests)
**Consumes:** none
**Produces:** guard_judge._land(p: str) -> str · guard_judge._lands(p: str) -> tuple
**Review Focus:** `test_dotdot_after_an_existing_link_is_judged_at_the_link_target`, `test_dotdot_through_a_link_made_in_this_call_is_judged_at_its_source`, `test_dotdot_after_an_unreadable_folder_is_unknown`, `test_lexical_place_of_a_climb_is_still_judged` (cases in the test code)
**Test code (verbatim):** new file tests/scripts/test_guard_dotdot_symlink_1262.py:
```python
"""#1262: a `..` after an existing link climbs from the link's target, as the kernel does; the guard judges the write there, and where `..` folds lexically too."""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))

from guard_judge import judge  # noqa: E402

S = ".superlite/scratch"


@pytest.fixture
def P(tmp_path):
    p = (tmp_path / "p").resolve()
    for d in ("src/sub", "docs/plans", S, ".superlite/o/u"):
        (p / d).mkdir(parents=True)
    (p / "src" / "a.py").write_text("x = 1\n")
    return str(p)


@pytest.fixture
def T(tmp_path, P):
    t = (tmp_path / "t").resolve()
    for d in ("s", "a/b"):
        (t / d).mkdir(parents=True)
    os.symlink(P + "/src/sub", t / "s" / "e")  # outside, into the project
    os.symlink(t / "a" / "b", t / "s" / "f")  # outside, to outside
    os.symlink(P + "/src/sub", Path(P, S, "e"))  # scratch, into src
    os.symlink(t / "a" / "b", Path(P, S, "f"))  # scratch, to outside
    os.symlink(P + "/.superlite/o/u", Path(P, S, "g"))  # scratch, to another .superlite folder
    os.symlink(t / "a" / "b", Path(P, "src", "o"))  # src, to outside
    return str(t)


def run(cmd, P, T):
    return judge(cmd.format(P=P, T=T, S=S), P, P, "active")


@pytest.mark.parametrize("cmd, rel", [
    ("echo y > {T}/s/e/../x.py", "src/x.py"),
    ("cd {T}/s && echo y > e/../x.py", "src/x.py"),
    ("echo y > {S}/e/../x.py", "src/x.py"),
    ("echo y > {P}/{S}/e/../../a.py", "a.py"),
    ("cp /etc/hosts {T}/s/e/../x.py", "src/x.py"),
    ("echo y | tee {T}/s/e/../x.py", "src/x.py"),
])
def test_dotdot_after_an_existing_link_is_judged_at_the_link_target(P, T, cmd, rel):
    v = run(cmd, P, T)
    assert v is not None and v.rel == rel, v


def test_unknown_name_after_a_climb_through_a_link_is_judged_in_the_project(P, T):
    v = run("python3 -c \"import sys; open(f'{T}/s/e/../{{sys.argv[1]}}.py', 'w')\" x", P, T)
    assert v is not None and v.rel.startswith("src"), v


@pytest.mark.parametrize("cmd, rel", [
    ('ln -s "{P}/src/sub" {S}/l; echo y > {S}/l/../x.py', "src/x.py"),
    ('mkdir -p {S}/d; ln -s "{P}/src/sub" {S}/l; echo y > {S}/d/../l/../x.py', "src/x.py"),
    ('ln -s "{T}/s/e/.." {S}/l; echo y > {S}/l/x.py', "src/x.py"),
    ('ln -s "{P}/src" {S}/g/../l; echo y > .superlite/o/l/a.py', "src/a.py"),
])
def test_dotdot_through_a_link_made_in_this_call_is_judged_at_its_source(P, T, cmd, rel):
    v = run(cmd, P, T)
    assert v is not None and v.rel == rel, v


def test_outside_link_whose_source_climbs_into_the_project_is_refused(P, T):
    assert run('ln -s "{T}/s/e/.." {T}/l2', P, T) is not None


@pytest.mark.skipif(getattr(os, "geteuid", lambda: 1)() == 0, reason="root reads every folder")
def test_dotdot_after_an_unreadable_folder_is_unknown(P, T):
    locked = Path(T, "locked")
    (locked / "e").mkdir(parents=True)
    locked.chmod(0)
    try:
        v = run("echo y > {T}/locked/e/../x.py", P, T)
    finally:
        locked.chmod(0o755)
    assert v is not None and v.rel == "?", v


def test_dotdot_after_a_link_loop_is_unknown(P, T):
    os.symlink(T + "/loop", T + "/loop")
    v = run("echo y > {T}/loop/../x.py", P, T)
    assert v is not None and v.rel == "?", v


@pytest.mark.parametrize("cmd", [
    "echo y > {T}/s/f/../x.txt",
    "echo y > {S}/f/../x.txt",
    "echo y > {T}/s/missing/../x.txt",
    "mkdir -p {S}/d; echo y > {S}/d/../x.txt",
    'ln -s "{T}/a" {S}/l; echo y > {S}/l/../m.txt',
])
def test_harmless_dotdot_forms_pass(P, T, cmd):
    assert run(cmd, P, T) is None


def test_lexical_place_of_a_climb_is_still_judged(P, T):
    v = run("echo y > src/o/../x.txt", P, T)
    assert v is not None and v.rel == "src/x.txt", v
```
**Steps:** 1 write the test file, 2 run it: every test but the harmless ones and `test_lexical_place_of_a_climb_is_still_judged` FAILS (report the summary line as `Red run:`), 3 implement the Notes, 4 run the file, then `--affected` for guard_judge.py: PASS, 5 add the docs/hooks.md bullet.
**Notes:**
- Helpers, beside `_real`: `_land(p)`: `parts = p.split("/")`; when `".." in parts`, `os.stat("/".join(parts[:last]) or "/")` with `last` the index of the last `..`; `except (FileNotFoundError, NotADirectoryError): pass`; `except OSError: raise _Unknown("unread") from None`; `except ValueError: raise _Unknown("path") from None`; then `return _real(p)`. `_lands(p)`: `tuple(dict.fromkeys((_land(p), _real(_clean(p)))))`. In `judge`'s `except _Unknown as e` the word becomes `{"path": "a path with a NUL", "unread": "a `..` after a folder the guard cannot read"}.get(e.args[0], "step or time budget")`.
- `_judge_path0` tail: `raw = p if p.startswith("/") else base + "/" + p`, `full = _clean(raw)`, then `for real in _lands(raw): v = _judge_real(full, real, ctx); if v is not None: return v`, then `return None`. `_judge_real(full, real, ctx)` holds the current lines from `if real.lower() in ctx.prot_abs ...` to the end, unchanged.
- `_judge_path0`'s `?` branch: loop `for real in _lands(prefix if prefix.startswith("/") else base + "/" + prefix)`: cache dir: return protected; `rel is None`: `_holds(real, ctx.projreal)` returns `_unknown(ctx, path)`, else `continue`; otherwise mark not outside and keep the two existing checks (`ctx.mentions`, the whole tree). After the loop return None only when every form was outside; else fall through as today. Its human-mode folder check takes every form of `_lands(...)` (base None and relative: `_clean(folder).lstrip("/")` as today) and returns protected when any is `.superlite`.
- Lone-dot-glob check (`up == [k] == ...`): `all(_apart(r, ctx.projreal) for r in _lands(X))` for its `_apart(_real(_clean(X)), ...)`. ln's outside-destination list (`real = _real(_clean(pre ...))`, before `_link_escape`): append when ANY form is outside (`_rel(r) is None and not ("?" in parts and _holds(r, ...))`). `_link_escape`: `for real in _lands(...)`: `rel = _rel(real, ...)`; `rel is not None`: break; `_holds`: return `_unknown(ctx, src)`; for-else `continue`; the refuse lines after it unchanged.
- `_alias_record`: `dr = d0 if d0.startswith("/") else base + "/" + d0`, `dl = _clean(dr)`, `os.path.isdir(dr)`; locs become `(loc, raw)` pairs (`(dl + "/" + nm, dr + "/" + nm)`, `(dl, dr)`); sources keep `..`: `s0` (absolute), `raw.rsplit("/", 1)[0] + "/" + s0` (relative symbolic), `base + "/" + s0` (hard); `_alias_set(key, src, ctx, raw=None)` adds `_land(raw).lower()` to its keys when raw is given.
- `_via_alias`: `parts = [x for x in p.split("/") if x not in ("", ".")]`, `climbed = ".." in parts`; loop: `up` = index of the first `..` (or len), `head = "/" + "/".join(parts[:up])`, `v = _alias_hit(path, p, (head, _real(head)), parts[up:], ctx, name, stays)`; a hit (`v is not False`) returns v unless it is None and `climbed`; no `..` left: stop; else `parts = [x for x in _real(head).split("/") if x][:-1] + parts[up + 1:]`. When `climbed`, finish with `_alias_hit(path, p, (_clean(p), _real(_clean(p))), [], ...)` (False -> None). `_alias_hit` is today's inner loop over forms and keys, with `rest = "/".join([x for x in fp[k:] if x] + tail)`, returning False when no key matched. Without a `..` the result equals today's.
- docs/hooks.md bullet after the #1242/#1249 one: "- `block-coordinator-edits`, a `..` after a link (#1262): a write is judged where the kernel lands, each existing link before a `..` followed first, and where `..` folds lexically too; links this call made count the same way (their keys, their sources, writes through them); a `..` after a folder the guard cannot read (no search right, a link loop) makes the command unknown."
- If a case is not red before the fix, or reaches a different verdict for a reason outside #1262, report it (DONE_WITH_CONCERNS) instead of weakening the assertion.

## Review Focus

Package guard (library, the coordinator guard): categories file (links, `..`, permissions), state (links the same call makes, one `..` per walk round) and deep (nested climbs, alias chains capped at 8). Specific risks: a verdict that passed before and passes now through the kernel place only (must be old OR new), an infinite `_via_alias` loop, `_land` raising on an ordinary missing folder.
**Probe entry:** none (judge takes four required arguments; the cases are named tests in T1)

## Self-review

Coverage: #1262's absolute and relative cases, `_via_alias` and the unreadable prefix map to T1's tests. No placeholders. One task, no edges. Produces are internal helpers. Plan about 12k characters.
