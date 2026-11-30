# B371: sl release stops with exit 2 when a golden lead never started (#1235)

**Goal:** `sl release minor|major` no longer counts a golden case whose lead never started (no slot, `started` false) as red: it prints `golden <case> NOT RUN: <reason>` and, when no case is red, refuses with exit 2 and `machine busy: retry sl release when a slot is free`.
**Architecture:** `release._golden` splits the final row per case into not-started rows (`started` false) and red rows (`passed` false, started); red rows and missing cases keep exit 1; only not-started rows give exit 2. Docs name the new exit 2 cause.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`; Markdown.
**Spec:** GitHub issue #1235 (body: a row with `started` false prints `golden <case> NOT RUN: <reason>` and the release refuses with a busy-machine message and its own exit code; suggested: split `bad` in `release._golden`, exit 2 with `machine busy: retry sl release when a slot is free`, update docs/release.md exit codes). Main's ruling: "Exit 2, retry later".
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/release.py, tests/scripts/test_release.py, docs/release.md, docs/tools.md (only the `| \`release\` |` row), and this plan. golden.py belongs to another batch: do not edit it.
- Keep the repo's per-line `# O(...)` complexity comment on every new code line of release.py.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b371-release-reports-unstarted-golden-ca/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

Ruling: a not-started golden case with no red case and no missing case exits 2 with `machine busy: retry sl release when a slot is free`; the release does not wait for a slot (main's ruling "Exit 2, retry later").
Ruling: a red case wins over a not-started one: exit 1, both the red and the NOT RUN lines print, no busy line; a missing case with not-started rows stays exit 1 `golden run returned too few rows` (lead's ruling: a real regression or a lost row is the stronger signal).
Ruling: `--dry-run` exits 2 the same way, since it runs the same golden batches (lead's ruling).
Ruling: the NOT RUN reason is the first line of the row's first `why` entry, as `golden run` prints its own NOT RUN line (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  RUN["golden.run rows"] --> FINAL["last row per case"]
  FINAL --> SPLIT{"started false?"}
  SPLIT -- yes --> NR["golden case NOT RUN: reason"]
  SPLIT -- "no, passed false" --> RED["golden case red: why"]
  RED --> E1["exit 1"]
  NR --> BUSY{"any red or missing case?"}
  BUSY -- yes --> E1
  BUSY -- no --> E2["machine busy line, exit 2"]
```

## File structure

- skills/subagent-driven-development/scripts/release.py: `_golden` split; module docstring exit codes (T1).
- tests/scripts/test_release.py: T1's cases and the docs pin.
- docs/release.md: step 3 and the exit code 2 line (T1).
- docs/tools.md: the `release` row (T1).

## Task graph

```mermaid
flowchart LR
  T1[release golden not-run exit 2]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 release golden not-run exit 2 :t1, 0, 375s
```

critical path: T1 (6.3 min) · peak width 1 · predicted build 6.3 min · predicted total ≈ 18.8 min

## Release

App type: CLI library. Categories: state (started, passed, missing rows), protocol (exit codes).
**Probe entry:** none (release.main with faked golden rows; every case is a named test in T1)

### T1 release golden not-run exit 2 · Complexity 2 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/release.py, tests/scripts/test_release.py, docs/release.md, docs/tools.md
**Components:** 1
**LOC owned:** 90
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Produces:** release._golden(root: Path, level: str) -> int (0 green, 1 red or missing case, 2 missing golden case dir or a not-started case with none red)
e.g. final rows small started false, typical started false -> stderr `golden small NOT RUN: lead did not start: cap: 0 (...)`, `golden typical NOT RUN: ...`, `machine busy: retry sl release when a slot is free`; returns 2
e.g. small red (started), typical started false -> `golden small red: hidden tests red`, `golden typical NOT RUN: ...`; returns 1
**Review Focus:** `test_golden_red_wins_over_not_started_exit_1`: a red case still gives exit 1 with no busy line; `test_golden_not_started_and_missing_case_exit_1`: a lost row is not hidden by a NOT RUN row; the existing `test_golden_red_stops_before_bump` (rows without a `started` key) stays exit 1.
**Steps:**
1. Append the test code below to tests/scripts/test_release.py; run the verify command: FAIL.
2. release.py `_golden`, after `final = ...`: `idle` = final rows with `not r.get("started", True)`; `bad` = final rows with `r.get("started", True)` and not `r.get("passed")`. One loop over `final.values()` in order: an idle row prints `_err(f"golden {case} NOT RUN: {first line of why[0], '' when why is empty}".rstrip())`, a bad row prints the existing `golden {case} red: ...` line. Then: `bad` or a missing case -> the existing `too few rows` line when `bad` is empty, return 1; else `idle` -> `_err("machine busy: retry sl release when a slot is free")`, return 2; else return 0.
3. release.py module docstring: replace `2 refused,` with `2 refused (also machine busy: a golden case did not start and none is red),`.
4. docs/release.md step 3: append ` A case whose lead did not start (no slot) prints \`golden <case> NOT RUN: <reason>\`; when no case is red, the release stops with exit 2 and \`machine busy: retry sl release when a slot is free\` (#1235).`; exit code line `- 2: refused` becomes `- 2: refused, also when a golden case did not start (machine busy) and none is red`.
5. docs/tools.md `| \`release\` |` row: replace `2 refused, 3` with `2 refused (also machine busy: a golden case that did not start prints \`golden <case> NOT RUN: <reason>\`, and none is red, #1235), 3`.
6. Run the verify command: PASS.
**Test code (verbatim):**
```python
NOSLOT = "lead did not start: cap: 0 (room 0 cores: 18 of 18 cores granted)\nsecond line"


def _gold(rows):
    def gold(cases, src, out, rerun=True, timeout_s=5400, seal=None):
        return [dict(rows[c["id"]], case=c["id"]) for c in cases if c["id"] in rows]
    return gold


def _noslot():
    return {"row": "golden", "attempt": 1, "passed": False, "started": False, "why": [NOSLOT]}


def _green():
    return {"row": "golden", "attempt": 1, "passed": True, "started": True, "why": []}


def _red():
    return {"row": "golden", "attempt": 2, "passed": False, "started": True, "why": ["hidden tests red"]}


def _no_publish(fx):
    return not kinds(fx, "bash") and not kinds(fx, "git", "commit") and not fx["tagcalls"] and not kinds(fx, "git", "push")


def test_golden_not_started_is_busy_exit_2(fx, monkeypatch, capsys):
    monkeypatch.setattr(release.golden, "run", _gold({"small": _noslot(), "typical": _noslot()}))
    assert go(fx, "minor") == 2
    err = capsys.readouterr().err
    assert "golden small NOT RUN: lead did not start: cap: 0 (room 0 cores: 18 of 18 cores granted)\n" in err
    assert "golden typical NOT RUN: lead did not start: cap: 0 (room 0 cores: 18 of 18 cores granted)\n" in err
    assert err.rstrip().endswith("machine busy: retry sl release when a slot is free")
    assert " red:" not in err and "second line" not in err and "too few rows" not in err
    assert _no_publish(fx)


def test_golden_one_not_started_rest_green_exit_2(fx, monkeypatch, capsys):
    monkeypatch.setattr(release.golden, "run", _gold({"small": _green(), "typical": _noslot()}))
    assert go(fx, "minor") == 2
    err = capsys.readouterr().err
    assert "golden typical NOT RUN: lead did not start" in err and "golden small" not in err
    assert "machine busy: retry sl release when a slot is free" in err
    assert _no_publish(fx)


def test_golden_red_wins_over_not_started_exit_1(fx, monkeypatch, capsys):
    monkeypatch.setattr(release.golden, "run", _gold({"small": _red(), "typical": _noslot()}))
    assert go(fx, "minor") == 1
    err = capsys.readouterr().err
    assert "golden small red: hidden tests red" in err
    assert "golden typical NOT RUN: lead did not start" in err
    assert "machine busy" not in err
    assert _no_publish(fx)


def test_golden_not_started_and_missing_case_exit_1(fx, monkeypatch, capsys):
    monkeypatch.setattr(release.golden, "run", _gold({"small": _noslot()}))
    assert go(fx, "minor") == 1
    err = capsys.readouterr().err
    assert "golden small NOT RUN: lead did not start" in err and "golden run returned too few rows" in err
    assert "machine busy" not in err


def test_golden_not_started_dry_run_exit_2(fx, monkeypatch, capsys):
    monkeypatch.setattr(release.golden, "run", _gold({"small": _noslot(), "typical": _green()}))
    assert go(fx, "minor", "--dry-run") == 2
    cap = capsys.readouterr()
    assert "machine busy: retry sl release when a slot is free" in cap.err and "would release" not in cap.out


def test_docs_name_the_busy_exit():
    root = Path(release.__file__).resolve().parents[3]
    assert "machine busy: retry sl release when a slot is free" in (root / "docs/release.md").read_text()
    assert "- 2: refused, also when a golden case did not start (machine busy) and none is red" in (root / "docs/release.md").read_text()
    assert "2 refused (also machine busy: a golden case that did not start" in (root / "docs/tools.md").read_text()
    assert "2 refused (also machine busy: a golden case did not start and none is red)" in " ".join(release.__doc__.split())
```

## Review Focus

- Release (CLI library; state, protocol): the cases in T1's Review Focus; the docs pin matches the strings the code prints.

## Self-review

Coverage: #1235 expected (NOT RUN line, busy refusal, own exit code, docs exit codes) -> T1; main's ruling (exit 2, no wait) -> T1 step 2. No placeholders. One task, no edges. T1 has Components, LOC owned, Tests, Model.
