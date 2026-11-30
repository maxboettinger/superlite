# B364: off-limits brief lines, a lead wait that lasts, TIMEOUT lead progress, docs for #1197/#1203/#1201/#1204

**Goal:** a brief may name a path the worker must not touch on a `Do not touch:` / `Off-limits:` line without the #1015 refusal (#1219); the lead spawn hint names a background `fleet wait Wn --timeout 0` and a TIMEOUT that still waits on a lead prints the lead's progress line (#1220); docs name what #1197, #1203, #1201 and #1204 shipped (#1213).
**Architecture:** `fleet.outside_paths` (the one scanner every #1015 route reaches: `fleet_io.brief_outside` for spawn, send, `--note`, lint and placement, plus `backlog_brief.note_refs`) skips a line that `fleet.OFF_LIMITS` matches, beside its fenced-block skip; `fleet.outside_error` names both routes. `fleet_lead` prints the new hint; `fleet_io.wait` prints `status.lead_progress(wid, w)` (lazy import) after its TIMEOUT line for each pending lead. Docs gain one clause per shipped item.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** issues #1213, #1219, #1220 (quoted in Global constraints); main's ruling for #1219: documented line marker.
**Detail:** tests
**Wave0:** none
**Max chars:** 20000
**Coverage:** off

## Global constraints

- Files this batch may touch: docs/fleet.md, docs/tools.md, skills/subagent-driven-development/fleet.md, skills/subagent-driven-development/scripts/fleet.py, skills/subagent-driven-development/scripts/fleet_io.py, skills/subagent-driven-development/scripts/fleet_lead.py, tests/scripts/test_fleet_wait_brief_paths_1220.py; also (no open batch lists them) tests/scripts/test_brief_off_limits_1219.py (new), tests/scripts/test_docs_fleet_tools_1213.py (new), tests/scripts/test_fleet_brief_outside_1015.py, tests/scripts/test_fleet_plan_lead_906.py, tests/scripts/test_docs_b273_fleet.py, this plan. Never edit status.py, state.py, run_tests.py, backlog_brief.py, batch_waits.py, SKILL.md.
- `fleet.OFF_LIMITS = re.compile(r"^\s*(?:[-*+>]\s+|\d+[.)]\s+)?(?:\*\*|__)?(?:do not touch|off-limits)(?:\*\*|__)?\s*:", re.I)`. A line outside a fenced block that it matches is dropped before the path scan; only that one line (a following line counts again). Mid-line markers, a missing colon and other wordings do not count.
- `fleet.outside_error` keeps its text up to `or drop the path (#1015)` and appends exactly `; a path the worker must not read or write may stay on a line that starts with "Do not touch:" or "Off-limits:", and fenced code blocks are not checked (#1219)`.
- Lead spawn hint (fleet_lead.py), exact: `{wid} lead {wt}: progress: sl fleet status; run state: sl status --plan {wt}/.superlite; wait: sl fleet wait {wid} --timeout 0 as a background command (no time limit; returns at DONE, NEEDS_DECISION or BLOCKED); answer: sl fleet send {wid} --text T`.
- TIMEOUT: the `TIMEOUT ...` line is unchanged; right after it, for each id in `pending` (in order) whose record in a fresh `fs.load(sd)["workers"]` has `role == "lead"`, print `status.lead_progress(wid, w)` when it is not None. A load error (OSError, ValueError) prints no lead lines; an exception from one lead_progress call drops only that line. BUSY lines get no progress lines.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b364-fleet-wait-brief-paths-docs/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

Ruling: the marker check lives in fleet.outside_paths, not fleet_io.brief_outside: it is the one scanner every route reaches, backlog_brief.note_refs included, so a standing note's off-limits path is not copied for a worker either (lead's ruling).
Ruling: markers are `Do not touch:` (the word the generated task message already uses) and `Off-limits:`, case-insensitive, at line start after an optional list bullet, quote mark, number or bold; a whole-line marker cannot exempt a path a worker must read in the same sentence (lead's ruling).
Ruling: the refusal gains a clause after `(#1015)` so the existing substring pins (test_fleet_send_brief_outside_1024, test_docs_b285_tools) hold; only the whole-string pin in test_fleet_brief_outside_1015 changes (lead's ruling).
Ruling: lead progress goes on its own line after TIMEOUT (the exact `lead Wn ...` text `fleet status` prints), not appended to the TIMEOUT line: batch_waits and six tests read TIMEOUT lines by prefix or exact last line (lead's ruling).
Ruling: each task gets its own new test file so T1 and T2 run in parallel; the batch's listed test file holds #1220's tests (lead's ruling).
LAYERS: unit, headless

## Main diagram

```mermaid
flowchart LR
  B["brief / note / plan line"] --> BO["fleet_io.brief_outside"]
  N["standing note"] --> NR["backlog_brief.note_refs"]
  BO --> OP["fleet.outside_paths: skip fences and OFF_LIMITS lines"]
  NR --> OP
  OP --> OE["fleet.outside_error: names marker and fence routes"]
  FL["fleet_lead spawn"] --> H["hint: fleet wait Wn --timeout 0 in background"]
  W["fleet_io.wait TIMEOUT"] --> LP["status.lead_progress per pending lead"]
```

## File structure

- skills/subagent-driven-development/scripts/fleet.py: OFF_LIMITS, the outside_paths skip, outside_error clause, module docstring line (T1).
- tests/scripts/test_brief_off_limits_1219.py (new), tests/scripts/test_fleet_brief_outside_1015.py (one pin) (T1).
- skills/subagent-driven-development/scripts/fleet_lead.py: hint; fleet_io.py: TIMEOUT lead lines and its docstring clause (T2).
- tests/scripts/test_fleet_wait_brief_paths_1220.py (new), tests/scripts/test_fleet_plan_lead_906.py (one pin) (T2).
- docs/fleet.md, docs/tools.md, skills/subagent-driven-development/fleet.md, tests/scripts/test_docs_b273_fleet.py (one pin), tests/scripts/test_docs_fleet_tools_1213.py (new) (T3).

## Task graph

```mermaid
flowchart LR
  T1[off-limits brief lines]
  T2[lead wait hint and TIMEOUT progress]
  T3[docs name the shipped behaviour]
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
  T2 lead wait hint and TIMEOUT progress :t2, 0, 423s
  T3 docs name the shipped behaviour :t3, 423, 408s
  section lane 2
  T1 off-limits brief lines :t1, 0, 376s
```

critical path: T2 → T3 (13.9 min) · peak width 2 · predicted build 13.9 min · predicted total ≈ 26.4 min

## Brief check (#1219)

**Probe entry:** none (outside_paths needs project and run folders; every case is a named test in T1)
Package: text scanner; categories encoding, state. Risks: a marker that exempts a path on a line that also asks the worker to read it; CRLF lines; a marker inside a fence.

### T1 off-limits brief lines · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/fleet.py, tests/scripts/test_brief_off_limits_1219.py, tests/scripts/test_fleet_brief_outside_1015.py
**Components:** 1
**LOC owned:** 90
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (1 component, about 90 LOC, fast tests)
**Consumes:** none
**Produces:** fleet.OFF_LIMITS: re.Pattern
**Review Focus:** `test_marker_line_is_skipped` with a CRLF line `"Off-limits: <p>\r\n"` gives `[]`; `test_other_lines_still_count`: `"Read <p> first; do not touch: the rest"` gives `[p]`.
**Steps:** 1 write the test file below verbatim and change test_fleet_brief_outside_1015.py `test_error_names_at_most_five`'s expected string to end `... or drop the path (#1015); a path the worker must not read or write may stay on a line that starts with "Do not touch:" or "Off-limits:", and fenced code blocks are not checked (#1219)`; 2 run both files: FAIL; 3 implement per Global constraints (in outside_paths' `fence is None` branch: an OFF_LIMITS match is neither a fence nor kept); add one sentence on the marker to fleet.py's module docstring after the #1089/#1107 line; 4 run: PASS, then `sl run_tests --fast tests/scripts/test_fleet_brief_outside_1015.py tests/scripts/test_fleet_send_brief_outside_1024.py tests/scripts/test_docs_b285_tools.py tests/scripts/test_research_local_reads_1158.py tests/scripts/test_fleet_spawn_research_reads_1158.py tests/scripts/test_brief_off_limits_1219.py --task T1`.
**Notes:** keep each code line's `# O(...)` comment like the rest of fleet.py.

**Test code (verbatim):** tests/scripts/test_brief_off_limits_1219.py
```python
"""#1219: a brief line that starts with `Do not touch:` or `Off-limits:` names a path the worker must not open, so the
#1015 brief check skips it; the refusal names that route and the fenced-block exemption."""
import pytest
from test_fleet_brief_outside_1015 import roots  # noqa: F401
import fleet
import fleet_io

ROUTE = ('or drop the path (#1015); a path the worker must not read or write may stay on a line that starts with '
         '"Do not touch:" or "Off-limits:", and fenced code blocks are not checked (#1219)')


@pytest.mark.parametrize("line", [
    "Do not touch: {p}\n", "Off-limits: {p}\n", "- Do not touch: {p} (the live store)\n", "* off-limits: {p}\n",
    "> DO NOT TOUCH: {p}\n", "1. Off-limits: {p}\n", "**Do not touch:** {p}\n", "**Off-limits**: {p}\n",
    "  Do not touch : {p}\n", "Off-limits: {p}\r\n",
])
def test_marker_line_is_skipped(roots, line):
    assert fleet.outside_paths(line.format(p=f"{roots.other}/spec.md"), roots.proj, roots.sd) == []


@pytest.mark.parametrize("line", [
    "Read {p} first; do not touch: the rest\n", "Never open {p}\n", "Do not touch {p}\n", "Touch: {p}\n",
    "Off limits: {p}\n",
])
def test_other_lines_still_count(roots, line):
    p = f"{roots.other}/spec.md"
    assert fleet.outside_paths(line.format(p=p), roots.proj, roots.sd) == [p]


def test_only_the_marker_line_is_skipped(roots):
    p = f"{roots.other}/spec.md"
    assert fleet.outside_paths(f"Do not touch: {p}\nRead {p} for the schema.\n", roots.proj, roots.sd) == [p]


def test_marker_inside_a_fence_changes_nothing(roots):
    p = f"{roots.other}/spec.md"
    assert fleet.outside_paths(f"```\nDo not touch: {p}\n```\nRead {p}\n", roots.proj, roots.sd) == [p]


def test_brief_with_an_off_limits_line_is_accepted(roots):
    brief = roots.sd / "briefs" / "w.md"; brief.parent.mkdir(parents=True)
    brief.write_text(f"# Writer\nOutput: docs/x.md\nDo not touch: {roots.other}/spec.md (the live store)\n")
    assert fleet_io.brief_refusal(roots.sd, brief, role="writer") is None


def test_refusal_names_the_marker_and_fence_routes(roots):
    brief = roots.sd / "briefs" / "w.md"; brief.parent.mkdir(parents=True)
    brief.write_text(f"# Writer\nNever open {roots.other}/spec.md\n")
    err = fleet_io.brief_refusal(roots.sd, brief, role="writer")
    assert err.startswith("error: brief ") and err.endswith(ROUTE)


def test_lint_line_check_skips_the_marker(roots):
    p = f"{roots.other}/spec.md"
    assert fleet_io.brief_outside(f"- Off-limits: {p}", roots.proj, roots.sd) == []
    assert fleet_io.brief_outside(f"- Read {p}", roots.proj, roots.sd) == [p]
```

## Fleet wait (#1220)

**Probe entry:** none (wait drives Herdr; every case is a named test in T2)
Package: CLI; categories protocol, state. Risks: exact-last-line TIMEOUT pins (test_fleet_wait_once_578, test_fleet_wait_wave_683) for non-lead workers; a lead that finished during the wait; a lead_progress error ending the wait.

### T2 lead wait hint and TIMEOUT progress · Complexity 3 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/fleet_lead.py, skills/subagent-driven-development/scripts/fleet_io.py, tests/scripts/test_fleet_wait_brief_paths_1220.py, tests/scripts/test_fleet_plan_lead_906.py
**Components:** 2
**LOC owned:** 120
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Detail:** contracts
**Est. time:** 3.5 min (2 components, about 120 LOC, fast tests)
**Consumes:** none
**Produces:** none
**Review Focus:** `test_progress_error_drops_only_that_line`: lead_progress raising OSError leaves `TIMEOUT W1` the last line and wait returns normally; `test_busy_line_has_no_progress`: an `any_=True` wait that returns BUSY with a lead pending prints no `lead ` line.
**Steps:** 1 change test_fleet_plan_lead_906.py's hint assertion (around line 112) to the exact hint in Global constraints and write the tests below in tests/scripts/test_fleet_wait_brief_paths_1220.py (fixtures from test_fleet_io `world` and test_fleet_plan_lead_906; a lead record is a fleet.json worker with `role: lead`, `state: busy`, `lead_sd` an existing `<wt>/.superlite`, `worktree` `<wt>`, kept "working" in `world.fh.states`); 2 run: FAIL; 3 implement per Global constraints, and add one sentence to fleet_io.py's module docstring `wait` paragraph: after a TIMEOUT line, one `lead Wn <worktree>: ...` line (status.lead_progress) per lead still pending (#1220); 4 run: PASS, then `sl run_tests --fast tests/scripts/test_fleet_wait_brief_paths_1220.py tests/scripts/test_fleet_plan_lead_906.py tests/scripts/test_fleet_wait_once_578.py tests/scripts/test_fleet_wait_wave_683.py tests/scripts/test_fleet_dead_send_579.py tests/scripts/test_fleet_io.py tests/scripts/test_status_lead_progress_906.py --task T2`.
**Notes:** status.lead_progress(wid, w) -> str | None already exists in status.py; lazy-import it inside wait (no cycle). Check that `batch_waits.py` (around line 135) reads TIMEOUT lines by prefix so a following `lead ` line changes nothing; report it if not, never edit it. Keep the `# O(...)` comments.

**Tests (named, exact):**
- `test_lead_hint_names_a_background_unlimited_wait`: the fleet_lead spawn output holds `wait: sl fleet wait W2 --timeout 0 as a background command (no time limit; returns at DONE, NEEDS_DECISION or BLOCKED); answer: sl fleet send W2 --text T`.
- `test_timeout_prints_each_pending_leads_progress`: W1 busy lead, W2 busy implementer, both working; `status.lead_progress` patched to `lambda wid, w: f"lead {wid} X: plan: none yet; workers busy 0; question: none" if w.get("role") == "lead" else None`; `io.wait(world.sd, None, 5000)`: the last two output lines are `TIMEOUT W1 W2` and `lead W1 X: plan: none yet; workers busy 0; question: none`.
- `test_timeout_uses_the_real_lead_progress`: unpatched, empty lead run folder: last line `f"lead W1 {wt}: plan: none yet; workers busy 0; question: none"`.
- `test_timeout_without_a_lead_is_unchanged`: only W2 (implementer) pending: last line exactly `TIMEOUT W2`.
- `test_progress_error_drops_only_that_line`: as in Review Focus.
- `test_busy_line_has_no_progress`: as in Review Focus.

## Docs (#1213, #1219, #1220)

**Probe entry:** none (docs)
Package: docs; categories none. Risks: byte-exact pins on neighbouring rows and bullets (test_docs_b67_tools row end, test_docs_tools_1106/1130/1145 row order, test_fleet_stop_wait_1170 paragraph end, test_docs_b72_backlog next line, test_docs_checker_600 role order).

### T3 docs name the shipped behaviour · Complexity 2 (O-1) · Est. context 50k
**Owns:** docs/fleet.md, docs/tools.md, skills/subagent-driven-development/fleet.md, tests/scripts/test_docs_b273_fleet.py, tests/scripts/test_docs_fleet_tools_1213.py
**Components:** 2
**LOC owned:** 70
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (2 components, about 70 LOC, fast tests)
**Consumes:** fleet.OFF_LIMITS: re.Pattern (T1)
**Produces:** none
**Review Focus:** `test_each_clause_is_in_its_doc`: every clause below is found verbatim in its file.
**Steps:** 1 write tests/scripts/test_docs_fleet_tools_1213.py: one test per clause below asserting it is a substring of its file, plus one asserting docs/fleet.md's lead-hint bullet holds the exact fleet_lead hint text with `Wn`/`<worktree>` for `{wid}`/`{wt}`; update test_docs_b273_fleet.py's BULLETS entry for that bullet; 2 run: FAIL; 3 edit the docs, verifying each quoted string against the code (fleet_io.py test_result and module docstring, run_tests.py record_lines, pt_review.py REMOVED_NOTES and contract --ledger, plan_tools.py WARNING: REMOVES, fleet.py outside_error, fleet_lead.py hint); 4 run: PASS, then `sl run_tests --fast tests/scripts/test_docs_*.py tests/scripts/test_fleet_docs_578_579.py tests/scripts/test_fleet_stop_wait_1170.py --task T3`.
**Notes:** new docs/tools.md facts are sub-rows right after their anchor row (`| \`tool\` topic (#N) |`), never edits of a pinned row end. Clauses:
- SDD fleet.md `--tests` sentence (line ~38) and docs/fleet.md `fleet wait` bullet (before "Without worker ids"): A `run_tests --task Tn --record` summary is GREEN when it copied or removed a reference, whatever its counts, and prints its `run_tests: record:` lines (#1197); a RED run without `--record` prints `tests <summary> snapshot images: <dir> (N files)` (#1203).
- docs/tools.md sub-row after `plan_tools lint` OUTSIDE (#1086): `| \`plan_tools lint\` REMOVES (#1204) | Lint prints \`WARNING: REMOVES: <Tn> lists <name>, ...\` for a \`**Removes:**\` entry no other task's Produces declares, and for one whose producer the removing task does not depend on. |`
- docs/tools.md sub-row after `pt_review packet` cuts and fences (#1118): `| \`pt_review contract\` declarations and removals (#1201, #1204) | Function-valued keys of \`.js\`, \`.mjs\`, \`.jsx\` and \`.cjs\` objects and JS/TS class fields declare (#1201); once the removing task is committed (its \`- commit Tn\` line in the ledger \`contract --ledger\` names, default \`.superlite/progress.md\`), a name its \`**Removes:**\` line lists is skipped with \`note: part1: <Tn> Produces <name>: removed by <Tr>; not checked\` (#1204). |`
- #1219, in docs/fleet.md's #1015 text-rules bullet, SDD fleet.md's #1015 sentence and docs/tools.md's `fleet` brief checks row: A line that starts with `Do not touch:` or `Off-limits:` (after an optional list bullet, quote mark, number or bold) names a path the worker must not read or write: the check skips that line, and the refusal names this route and the fenced-block one (#1219).
- #1220, in docs/fleet.md's lead-hint bullet (the hint text from fleet_lead.py), SDD fleet.md's `TIMEOUT Wn Wm` bullet and docs/tools.md's `fleet_io` row or a sub-row after it: A TIMEOUT that still waits on a lead prints the lead's `lead Wn <worktree>: ...` progress line (`status.lead_progress`) after it (#1220).

## Review Focus

- T1: encoding (CRLF, bold, numbered bullets), state (only one line skipped, fences first).
- T2: protocol (TIMEOUT pins unchanged for non-leads), state (lead finished mid-wait, progress error).
- T3: byte-exact neighbour pins.

## Self-review

Every issue item maps to a task (#1219 T1+T3, #1220 T2+T3, #1213 T3); no two parallel tasks share a file; T3 waits for the strings it quotes.
