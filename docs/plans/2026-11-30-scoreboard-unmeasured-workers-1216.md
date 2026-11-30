# B367: scoreboard rows with unmeasured worker cost have no total_usd (#1216)

**Goal:** a batch row whose worker cost was not measured gives no `total_usd` to `sl scoreboard` (so the baseline median and the release gate skip it), while its lead metrics still count; a worker whose transcript is missing or cannot be read marks its row unmeasured instead of adding 0.
**Architecture:** `batch_grade.workers` counts, per role, the workers it could not price (`unmeasured`); `batch_cost.build_row` sums them into `workers_total.unmeasured`; `scoreboard.metrics` sets `total_usd` to None for a row with `workers_total.unmeasured > 0`, or (older rows) `n > 0` with `cost_usd` 0 or missing; `board` skips None in the cost outlier check; the text header names the count.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** issue #1216 (Expected: "A row with workers but no measured worker cost has no `total_usd` (None), so `_vals` skips it for that metric; lead metrics still count it. A worker whose transcript cannot be read marks its row unmeasured instead of adding 0.").
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/batch_cost.py, skills/subagent-driven-development/scripts/batch_grade.py, skills/subagent-driven-development/scripts/scoreboard.py, tests/scripts/test_scoreboard_unmeasured_1216.py. Every other file belongs to another batch or stays unchanged.
- Keep each script's `# O(...)` complexity comment on every new code line, as the files do today.
- Field name: `unmeasured` (an int count of workers) in each `batch_grade.workers` role slot and in the batch row's `workers_total`.
- Scoreboard text header suffix: `f", {u} unmeasured"` when u > 0 rows of `shipped(rows)` have `total_usd` None, inserted after `window {w}` and before ` (not enough rows)`.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b367-scoreboard-unmeasured-workers/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Measured (researcher R1) on `<main>/.superlite/batch-costs.jsonl`: 15 of 200 shipped rows have `workers_total.n > 0` and `cost_usd` 0 (B159-B171 at 1.5.174-179, B214-B231 at 1.5.232-240). In the newest 15 archived runs, 95 of 107 non-lead workers have a readable stop transcript, 0 have a transcript path whose file is missing, and 12 (in 5 runs) have no stop event with a transcript at all; `metrics.session_usage` returns an empty result for a missing file, so its `except` path in `batch_grade.workers` never fires for one.

Ruling: [scope] a counted worker with no stop transcript is unmeasured too, not only one whose transcript cannot be read: R1 found 0 unreadable and 12 transcript-less workers in the newest 15 runs, so the narrower rule would mark no row; with it 5 of those 15 rows lose total_usd and 10 keep it (lead's ruling).
Ruling: older rows (no `unmeasured` key) with `workers_total.n > 0` and `cost_usd` 0 or missing have no total_usd; a row without `n` keeps lead plus worker cost, as hand-made rows and old test rows do (lead's ruling).
Ruling: a transcript file that opens but holds no assistant turn counts as measured at 0 (the worker ran no turn); only a path that does not open (missing, a folder, no permission) or a `session_usage` exception is unmeasured (lead's ruling).
Ruling: the scoreboard text header names the count (`, N unmeasured`); the `--json` board dict and the release gate keep their shape (tests/scripts/test_scoreboard.py pins the empty board) (lead's ruling).
Ruling: skills/subagent-driven-development/metrics.md stays unchanged (it names `workers_total` without its fields; the batch_grade and scoreboard docstrings name the new field), so only the unit layer runs (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  M["metrics.jsonl stop events + fleet.json"] --> W["batch_grade.workers: per role n, cost_usd, unmeasured"]
  W --> S["batch_cost.build_row: workers_total.unmeasured = sum"]
  S --> R["batch-costs.jsonl row"]
  R --> SB["scoreboard.metrics: total_usd None when unmeasured"]
  SB --> B["board: medians skip None, outliers skip None"]
  B --> G["release gate flags, CLI header"]
```

## File structure

- skills/subagent-driven-development/scripts/batch_grade.py: `workers()` counts `unmeasured` per role; `_readable(path)` (T1).
- skills/subagent-driven-development/scripts/batch_cost.py: `build_row` sums `workers_total.unmeasured` (T1).
- skills/subagent-driven-development/scripts/scoreboard.py: `metrics()` None total, `board()` outlier skip, `main()` header (T1).
- tests/scripts/test_scoreboard_unmeasured_1216.py: T1's tests.

## Task graph

```mermaid
flowchart LR
  T1[unmeasured worker cost in rows and scoreboard]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 unmeasured worker cost in rows and sc :t1, 0, 343s
```

critical path: T1 (5.7 min) · peak width 1 · predicted build 5.7 min · predicted total ≈ 16.2 min

## Rows and scoreboard

**Probe entry:** none (row fields and one header line; T1's named tests pin them).

### T1 unmeasured worker cost in rows and scoreboard · Complexity 2 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/batch_grade.py, skills/subagent-driven-development/scripts/batch_cost.py, skills/subagent-driven-development/scripts/scoreboard.py, tests/scripts/test_scoreboard_unmeasured_1216.py
**Components:** 2
**LOC owned:** 150
**Tests:** fast
**Model:** sonnet
**Est. time:** 4 min (2 components, about 150 LOC, fast tests)
**Consumes:** none
**Produces:** batch_grade.workers(sd, prices=None) -> dict · batch_grade._readable(path) -> bool · scoreboard.metrics(row: dict) -> dict
  e.g. scoreboard.metrics({"lead": {"cost_usd": 3.0, "turns": 60}, "workers_total": {"n": 3, "cost_usd": 1.0, "unmeasured": 1}}) -> {"lead_usd": 3.0, "total_usd": None, "lead_turns": 60.0, "points": None, "first_pass": None}
  e.g. scoreboard.metrics({"lead": {"cost_usd": 3.0}, "workers_total": {"n": 15, "cost_usd": 0.0}})["total_usd"] -> None
  e.g. scoreboard.metrics({"lead": {"cost_usd": 3.0}, "workers_total": {"n": 2, "cost_usd": 1.0, "unmeasured": 0}})["total_usd"] -> 4.0
**Review Focus:** `test_board_baseline_median_skips_unmeasured`: the +67% total_usd flag the old code raises is gone, base median 4.0; `test_outlier_skips_unmeasured_row`: an unmeasured now-row with lead 20.0 is no cost outlier and raises nothing
**Test code (contracts):** tests/scripts/test_scoreboard_unmeasured_1216.py. Imports: `from test_plan_tools import SCRIPTS`, `sys.path.insert(0, str(SCRIPTS))`, `import scoreboard as sb`, `import batch_grade`, and `from test_batch_cost_680 import bc, _root, TOK0` (the `bc` fixture fakes batch_grade.snapshot with a `marker.json` reader). Helper `row(n, lead=3.0, wt=None)` returns `{"row": "batch", "batch": f"B{n}", "end": "shipped", "lead": {"cost_usd": lead, "turns": 60}, "workers_total": wt if wt is not None else {"n": 2, "cost_usd": 1.0, "unmeasured": 0}, "grade": {"points": 1, "tasks": 4, "first_time_pass": 4, "letter": "A"}}`. `LEGACY = {"n": 8, "cost_usd": 0.0}`. Helper `transcript(p)` writes one assistant line as test_batch_grade_workers_682's `_transcript` does (sidechain, usage input 4, cache_read 1000, cache_creation 200, output 50). Helper `stops(sd, items)` writes `metrics.jsonl` with one `{"ev": "stop", "t": i + 1, "agent_id": wid, "type": "fleet:superlite:implementer", "transcript": path}` line per `(wid, path)` item.
- `test_metrics_unmeasured_count_has_no_total`: the first two Produces examples hold exactly; lead_usd stays 3.0.
- `test_metrics_legacy_zero_or_missing_cost`: `workers_total` `{"n": 15}` -> total_usd None; `{"n": 0, "cost_usd": 0.0}` -> 3.0; `{"cost_usd": 1.0}` (no n) -> 4.0; the third Produces example -> 4.0.
- `test_board_baseline_median_skips_unmeasured`: rows = 16 x `row(i, wt=LEGACY)` + 15 x `row(i + 16)` + 15 x `row(i + 31, wt={"n": 2, "cost_usd": 2.0, "unmeasured": 0})`; `b = sb.board(rows)`: `b["metrics"]["total_usd"] == {"base": 4.0, "now": 5.0}`, `b["metrics"]["lead_usd"] == {"base": 3.0, "now": 3.0}`, `b["baseline"] == 31`, and no flag starts with `total_usd`.
- `test_outlier_skips_unmeasured_row`: rows = 15 x `row(i)` + 14 x `row(i + 15)` + `row(99, lead=20.0, wt={"n": 3, "cost_usd": 1.0, "unmeasured": 1})`: `sb.board(rows)["outliers"]` holds no string starting `B99 cost`; the lead_usd median of now stays 3.0.
- `test_cli_header_names_unmeasured(tmp_path, capsys)`: write the 46 rows of the median test to `tmp_path/.superlite/batch-costs.jsonl`; `sb.main(["--root", str(tmp_path)]) == 0`; stdout's first line == `scoreboard: 15 now, 31 baseline, window 15, 16 unmeasured`; with 46 measured rows the first line is `scoreboard: 15 now, 31 baseline, window 15`.
- `test_workers_counts_missing_and_unreadable_transcripts(tmp_path)`: `sd/fleet.json` workers W1, W2 implementer, W3 fixer, W4 implementer; W1 stops with a real transcript (via `transcript`), W2 with `str(tmp_path / "gone.jsonl")` (never created), W4 with `str(tmp_path)` (a folder); W3 has no stop. `w = batch_grade.workers(sd)`: implementer `n == 3`, `unmeasured == 2`, `tokens["cache_read"] == 1000`, `cost_usd > 0`; fixer `n == 1`, `unmeasured == 1`, `cost_usd == 0.0`.
- `test_workers_session_usage_error_is_unmeasured(tmp_path, monkeypatch)`: one implementer W1 with a real transcript; `monkeypatch.setattr(batch_grade.metrics, "session_usage", <raises RuntimeError>)`: implementer `n == 1`, `unmeasured == 1`, `cost_usd == 0.0`.
- `test_workers_empty_transcript_is_measured(tmp_path)`: W1's transcript file exists and is empty: implementer `unmeasured == 0`, `cost_usd == 0.0`; `batch_grade._readable(str(tmp_path / "nope"))` is False and `_readable(str(tmp_path))` is False.
- `test_build_row_sums_unmeasured(bc, tmp_path)`: `root = _root(tmp_path)`; write `root/.superlite/backlog/B1.snapshot.json` = `{"workers": {"implementer": {"n": 2, "tokens": dict(TOK0), "cost_usd": 0.4, "unmeasured": 1}, "fixer": {"n": 1, "tokens": dict(TOK0), "cost_usd": 0.0, "unmeasured": 1}}, "tests": {}, "quality": {}}`; `row = bc.build_row(root, {"id": "B1", "lead": "W3", "worktree": str(tmp_path / "gone")}, "shipped")`: `row["workers_total"]["unmeasured"] == 2`, `["n"] == 3`, `["cost_usd"] == 0.4`, and `sb.metrics(row)["total_usd"] is None`; a snapshot whose slots lack `unmeasured` (B2) gives `workers_total["unmeasured"] == 0`.
**Steps:** 1 write the tests, 2 run: FAIL (`sl run_tests --fast tests/scripts/test_scoreboard_unmeasured_1216.py --task T1 --plan .superlite`), 3 implement as Notes say, 4 run: PASS, then `sl run_tests --fast tests/scripts/test_scoreboard.py tests/scripts/test_batch_grade_workers_682.py tests/scripts/test_batch_cost_680.py tests/scripts/test_batch_grade_archive_843.py tests/scripts/test_release.py --task T1 --plan .superlite`: PASS.
**Notes:**
- batch_grade.py: each role slot starts `{"n": 0, "tokens": ..., "cost_usd": 0.0, "unmeasured": 0}`. In the per-worker loop after `slot["n"] += 1`: no entry in `trs` -> `unmeasured += 1`, next worker; `_readable(path)` False -> `unmeasured += 1`, next; `session_usage` raises -> `unmeasured += 1`, next (replace the old comment). `_readable(path)`: True when `open(path, "rb")` succeeds (close it), False on OSError (a folder raises IsADirectoryError). Module docstring line for `workers` gains `"unmeasured"` and one sentence: a worker with no stop transcript, a transcript that does not open, or a session_usage error counts in n and unmeasured, never at 0 cost (#1216).
- batch_cost.py `build_row`: `total` gains `"unmeasured": sum(v.get("unmeasured", 0) for v in workers.values())`, as `n` is summed.
- scoreboard.py `metrics`: `wcost = _num(workers.get("cost_usd"))`; unmeasured when `(_num(workers.get("unmeasured")) or 0) > 0` or `(_num(workers.get("n")) or 0) > 0 and not wcost`; then `total_usd` None, else `lead_usd + (wcost or 0.0)`. `board`'s outlier loop skips a None total. `main` computes `u` over `shipped(rows)` and adds the header suffix (Global constraints). Module docstring: one sentence that such a row has no total_usd and the header names the count (#1216).
