# B451: block-unsafe-kill's hint names sl fleet wait --pid (#1439)

**Goal:** the bash-mode block message of `hooks/block-unsafe-kill` names `sl fleet wait --pid <PID>` as the way to wait for a process and no longer names `caffeinate -w <PID>`.
**Architecture:** one string, BLOCK_MSG, in the hook; its pin in tests/scripts/test_block_unsafe_kill.py; one sentence in docs/hooks.md.
**Tech stack:** bash 3.2 builtins, pytest via `sl run_tests`.
**Spec:** .superlite/spec-1439.md (issue #1439, quoted in the Design).
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: hooks/block-unsafe-kill, tests/scripts/test_block_unsafe_kill.py, docs/hooks.md (no started batch holds the last two). Never edit a file another started batch holds.
- Only BLOCK_MSG's bash-mode text changes; what the hook blocks, its exit codes and the PowerShell message stay as they are.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b451-block-unsafe-kill-hint-suggests/.superlite/simulators.txt; never list one you did not create.

## Design

Issue: "`hooks/block-unsafe-kill` suggests `caffeinate -w <PID>` as the way to wait for a process, a wait another guard blocks. Since #1385 `sl fleet wait --pid N` is the sanctioned blocking wait. Expected: the hint names `sl fleet wait --pid N`."
Fix: in BLOCK_MSG the tail `leave that process to end on its own and start the next helper so it ends by itself (caffeinate -w <PID>, a loop with a deadline). Windows: taskkill /PID <PID>.` becomes `leave that process to end on its own (to wait for its end: sl fleet wait --pid <PID>) and start the next helper so it ends by itself (a loop with a deadline). Windows: taskkill /PID <PID>.`

Ruling: the PowerShell message stays (because it names no caffeinate and `sl fleet wait --pid` needs a POSIX system) (lead's ruling).
Ruling: the hint uses `<PID>`, the placeholder of the rest of the message, for the issue's `N` (lead's ruling).
Measured by the lead: `sl fleet wait --pid <PID>` waits and exits 0 inside a fleet run and in a git repository without any run.
LAYERS: unit, headless

## Main diagram

```mermaid
flowchart LR
  K["pkill -f server"] --> H["hooks/block-unsafe-kill"]
  H --> M["BLOCK_MSG: sl fleet wait --pid"]
```

## File structure

- hooks/block-unsafe-kill: BLOCK_MSG (T1).
- tests/scripts/test_block_unsafe_kill.py: the #830 pin and the #1439 tests (T1).
- docs/hooks.md: one sentence in the block-unsafe-kill line (T1).

## Task graph

```mermaid
flowchart LR
  T1[kill hint names fleet wait]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 kill hint names fleet wait :t1, 0, 365s
```

critical path: T1 (6.1 min) · peak width 1 · predicted build 6.1 min · predicted total ≈ 18.6 min

## Hook

### T1 kill hint names fleet wait · Complexity 1 (O-1) · Est. context 30k
**Owns:** hooks/block-unsafe-kill, tests/scripts/test_block_unsafe_kill.py, docs/hooks.md
**Components:** 1
**LOC owned:** 25
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 1.5 min (1 component, about 25 LOC, fast tests)
**Covers:** 1
**Consumes:** none
**Produces:** none (message text)
**Review Focus:** hook protocol: `test_block_names_fleet_wait_1439`, `test_fleet_wait_passes_the_hook_1439`
**Test code (verbatim):** in tests/scripts/test_block_unsafe_kill.py, `test_block_names_same_call_kill_830`: replace `"caffeinate -w <PID>"` by `"sl fleet wait --pid <PID>"`. Append at the end of the file:
```python
# --- #1439: the way to wait for a process is sl fleet wait --pid, not caffeinate -w


def test_block_names_fleet_wait_1439():
    for tool in ("Bash", "Monitor"):
        r = run("pkill -f server", tool)
        assert r.returncode == 2, tool
        assert "(to wait for its end: sl fleet wait --pid <PID>)" in r.stderr, tool
        assert "caffeinate" not in r.stderr, tool


def test_powershell_block_names_no_posix_wait_1439():
    r = run("Stop-Process -Name node", "PowerShell")
    assert r.returncode == 2
    assert "fleet wait" not in r.stderr and "caffeinate" not in r.stderr


def test_fleet_wait_passes_the_hook_1439():
    assert run("sl fleet wait --pid 4242 --timeout 540000").returncode == 0


def test_docs_name_fleet_wait_1439():
    text = (ROOT / "docs" / "hooks.md").read_text(encoding="utf-8")
    line = next(ln for ln in text.splitlines() if ln.startswith("- `block-unsafe-kill`: always on"))
    assert "`sl fleet wait --pid <PID>` to wait for one that ends on its own (#1439)" in line
```
**Steps:** 1 edit the tests, 2 run: FAIL, 3 edit the hook's BLOCK_MSG exactly as the Design's Fix line says and append to the docs/hooks.md line that starts with "- `block-unsafe-kill`: always on" the sentence: The bash-mode block also names `sl fleet wait --pid <PID>` to wait for one that ends on its own (#1439). 4 run: PASS
**Notes:** edit BLOCK_MSG's first (bash) assignment only; keep the file's executable bit and LF endings.

## Review Focus

Package hook (a CLI hook): protocol (message text per tool, the hinted command passes the hook). Cases are in T1. **Probe entry:** none (message text only).

## Self-review

Coverage: #1439 maps to T1. No placeholders. One task, no edges. Plan under 15k characters.
