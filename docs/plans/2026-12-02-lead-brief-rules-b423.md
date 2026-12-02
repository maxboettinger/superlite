# B423: lead brief rules, run-folder host exclusion, disk floor pin and re-measure (#1368, #1374)

**Goal:** the lead brief carries decision answers whole and rules for host bans, refusing gates, merge-conflict claims, red or cancelled PR checks and acceptance steps that need a deploy (#1368); placement honours an exclusion written into the run folder through `sl fleet placement exclude` (#1368); a lead cannot lower the disk floor below the one main started it with, and the disk gate re-measures once before it refuses and says when `sl trees clean` has nothing to remove (#1374).
**Architecture:** five tasks. T1 backlog_brief.py text (constants and the answer limit). T2 fleet_placement.py reads `<sd>/placement.json` and fleet.py gains `placement exclude`. T3 trees.py: `floor_of`, the floor pin in `disk_levels`, the re-measure and the nothing-to-clean line in `disk_gate`, `cleanable`. T4 fleet_lead.py: `lead_env` pins the floor, `plan_brief` carries T1's rules. T5 docs/fleet.md.
**Tech stack:** Python 3.10+ (stdlib only), pytest via `sl run_tests`.
**Spec:** issues #1368 and #1374 (quoted in the Design section).
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/backlog_brief.py, fleet.py, fleet_lead.py, trees.py, fleet_placement.py (all under skills/subagent-driven-development/scripts/), tests/scripts/conftest.py, tests/scripts/_fixtures.py, docs/fleet.md, and tests under tests/scripts/. Never edit skills/subagent-driven-development/scripts/run_tests.py (batch B438 holds it), pyproject.toml (B416) or skills/subagent-driven-development/backlog.md (B448).
- An existing test that pins text or a dict this batch changes may be updated in the task that changes it; name each such test in your report.
- Every code line in these scripts ends with a `# O(...)` complexity comment, as the file around it does. `uv run ty check` stays clean.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b423-lead-brief-rules/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

## Design

#1368 asks: (1) the brief carries the full answer (test: a 600 character answer appears whole); (2) a run- or batch-level host exclusion placement honours and backlog start can set for a lead (test: with the host excluded in the run folder, spawn without --machine never picks it); (3) a rule for red or cancelled CI checks: fix in the batch or park, rerun only for infrastructure cancels or crashes, the lead checks capacity itself and the question only asks permission; (4) before reporting a merge-conflict risk run `git merge-tree --write-tree <main> HEAD` and report its result; (5) with ship approved, an acceptance step that needs a deploy, production data or the user's device ships with Refs and Unverified lines, no question.
#1374 asks: (a) a fleet session that lowers the disk floor is refused (or recorded), and the lead brief says a gate is passed only by fixing its cause or asking main (test: role lead with floor 8); (b) the gate re-measures once after a short wait before it refuses (test: free 19.9 then 42 passes), and its message says when a clean has nothing to remove.

Ruling: decision questions are kept up to 300 characters (the question.json limit) and answers up to 2000 (the answer limit), in both `Max's decisions` and `Main's rulings` (lead's ruling).
Ruling: [scope] #1368 host bans: no new `backlog start` flag; `sl fleet placement exclude L` writes `<sd>/placement.json`, which placement now reads beside the project's and the main checkout's; main running it in the main checkout writes the file every lead worktree already reads (#1096), and a lead runs it for its own run, as the new HOST_RULE says - a start flag would duplicate that file (lead's ruling).
Ruling: no `include` or `--clear` for `placement exclude`; the file stays editable by hand (lead's ruling).
Ruling: #1374 (a) is a refusal by clamp: `lead_env` pins `SUPERLITE_DISK_FLOOR_MIN_GB` to the floor main's environment gives; inside the lead a lower `SUPERLITE_DISK_FLOOR_GB` is ignored with one stderr line and the pinned floor gates; a floor main itself lowered reaches the lead as its pin, so main's choice stands (lead's ruling).
Ruling: only lead sessions get the pin; workers do not, since a worker's env also reaches remote hosts whose own floor must stay theirs (lead's ruling).
Ruling: #1374 (b) re-measures once after `SUPERLITE_DISK_REMEASURE_S` seconds (default 5; the tests set 0) and keeps the larger reading; `diskutil info -plist` reports no purgeable figure (APFSContainerFree equals `shutil.disk_usage`, measured 239 ms), so purgeable space is not read (lead's ruling).
Ruling: backlog.md's Acceptance bullet (running batch B448 holds the file) stays as is in this batch: a Follow-up line asks for the deploy default there; the other new brief rules live only in the brief (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  BB["backlog_brief.lead_brief"] --> R["HOST, GATE, CONFLICT, CI rules; full answers; deploy acceptance"]
  FL["fleet_lead.plan_brief"] --> R
  CLI["sl fleet placement exclude L"] --> PJ["run folder placement.json"]
  PJ --> EX["fleet_placement.excluded(project, sd)"]
  EX --> CH["choose / machine_refusal"]
  LE["fleet_lead.lead_env"] -- "SUPERLITE_DISK_FLOOR_MIN_GB" --> DL["trees.disk_levels clamp"]
  DL --> DG["trees.disk_gate: re-measure, cleanable line"]
```

## File structure

- scripts/backlog_brief.py: QUESTION_LIMIT, ANSWER_LIMIT, HOST_RULE, GATE_RULE, CONFLICT_RULE, CI_RULE, ACCEPT_ASK, ACCEPT_DEPLOY (T1).
- scripts/fleet_placement.py: config_files, excluded, machine_refusal take sd; add_excluded (T2).
- scripts/fleet.py: `placement exclude`, sd passed (T2).
- scripts/trees.py, tests/scripts/conftest.py, tests/scripts/_fixtures.py: floor_of, pin, re-measure, cleanable (T3).
- scripts/fleet_lead.py: lead_env pin, plan_brief rules (T4).
- docs/fleet.md: two bullets (T5).

## Task graph

```mermaid
flowchart LR
  T1[brief rules]
  T2[run folder exclusion]
  T3[disk floor pin and re-measure]
  T4[lead env pin and plan brief]
  T5[fleet docs]
  %% taskgraph
  T1 --> T4
  T3 --> T4
  T2 --> T5
  T3 --> T5
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T2 run folder exclusion :t2, 0, 265s
  T5 fleet docs :t5, 265, 182s
  section lane 2
  T1 brief rules :t1, 0, 224s
  T4 lead env pin and plan brief :t4, 224, 198s
  section lane 3
  T3 disk floor pin and re-measure :t3, 0, 224s
```

critical path: T2 → T5 (7.5 min) · peak width 3 · predicted build 7.5 min · predicted total ≈ 16.0 min

## Lead brief

### T1 brief rules · Complexity 3 (O-1) · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/backlog_brief.py, tests/scripts/test_backlog_brief_rules_1368.py, tests/scripts/test_backlog_brief_jira_208.py
**Components:** 1
**LOC owned:** 150
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4 min (1 component, about 150 LOC, fast tests)
**Consumes:** none
**Produces:** backlog_brief.QUESTION_LIMIT: int · backlog_brief.ANSWER_LIMIT: int · backlog_brief.HOST_RULE: str · backlog_brief.GATE_RULE: str · backlog_brief.CONFLICT_RULE: str · backlog_brief.CI_RULE: str · backlog_brief.ACCEPT_ASK: str · backlog_brief.ACCEPT_DEPLOY: str
**Review Focus:** `test_600_char_answer_whole`, `test_rules_in_every_phase`, `test_ci_rule_only_with_ship`, `test_acceptance_by_approval`
**Test code:** new file tests/scripts/test_backlog_brief_rules_1368.py (build the brief as test_backlog_brief.py does):
- `test_600_char_answer_whole`: a batch with answers {q300: a600} (q300 = "Q" * 299 + "?", a600 = "word " * 120, stripped) answered_by user, and one answered by main: the brief holds `- {q300}: {a600}` under `Max's decisions:` and the main one whole under the main head; a 2100 character answer is cut to its first 2000 characters.
- `test_rules_in_every_phase`: for phase None, "plan" and "build", the brief holds HOST_RULE.format(sl=SL), GATE_RULE.format(sl=SL) and CONFLICT_RULE, each once, right after the CODE_RULE line in that order.
- `test_ci_rule_only_with_ship`: with ctx["approved"] the brief holds CI_RULE.format(sl=SL, bid="B7") right after the `Ship: allowed` line; without approval it holds no `PR checks:` text; the plan phase holds none.
- `test_acceptance_by_approval`: approved: the brief holds ACCEPT_DEPLOY and not ACCEPT_ASK; not approved: ACCEPT_ASK and not ACCEPT_DEPLOY.
- `test_rule_texts`: "git merge-tree --write-tree" in CONFLICT_RULE; "fleet placement exclude" in HOST_RULE; "SUPERLITE_DISK_FLOOR_GB" in GATE_RULE; "gh run rerun" and "release --park" in CI_RULE; "`Unverified: <step> (#N)`" and "`Refs #N`" in ACCEPT_DEPLOY.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS, 5 update the golden brief in test_backlog_brief_jira_208.py and any other brief pin the new lines break.
**Notes:** Exact texts (constants; `{sl}` and `{bid}` are format fields):
- QUESTION_LIMIT = 300, ANSWER_LIMIT = 2000; the two `Max's decisions` / main-rulings list comprehensions use `clean(q, QUESTION_LIMIT)` and `clean(a, ANSWER_LIMIT)`.
- HOST_RULE = "Host bans: a machine your standing note or an issue bans is kept out only by placement config, never by brief text: before your first spawn run `{sl} fleet placement exclude <label> --plan .superlite` (`{sl} fleet placement --plan .superlite` lists the labels); spawn then never places a worker there and `--machine <label>` exits 2; `{sl} fleet placement local --plan .superlite` keeps every worker on this machine."
- GATE_RULE = "Gates: a gate that refuses (the disk floor, the machine gate, a lint or test gate) is passed only by fixing its cause or by asking main, never by lowering its threshold yourself (SUPERLITE_DISK_FLOOR_GB, SUPERLITE_DISK_WARN_GB, SUPERLITE_MACHINE_FLOOR); a disk refusal: run `{sl} trees clean --plan .superlite` and remove your own build output, then rerun; still refused: ask main in .superlite/question.json."
- CONFLICT_RULE = "Merge conflicts: before you report a conflict risk with the default branch (a concern, a note, a question), run `git fetch origin` and `git merge-tree --write-tree origin/<default branch> HEAD` and report its result: exit 0 is a clean merge, so there is no risk to report; exit 1 lists the conflicting files: name them."
- CI_RULE = "PR checks: a check `merge` reports red (exit 6 RED, lock held) is fixed in this batch with fixers, also a failing test your files do not seem to touch (reproduce it with `{sl} run_tests` first), then run merge again; never ask main to rerun a red check. When its fix needs a file another started batch holds or a new decision, park the batch (`{sl} backlog ship {bid} release --park \"<check>: <cause>\"`) and end with Status: BLOCKED and that reason. A rerun is only for a check infrastructure cancelled or crashed (a cancelled run, a lost runner, a timeout or startup failure before its tests ran): check the runner queue yourself (`gh run list --status queued`), rerun it (`gh run rerun <run id> --failed`), then run merge again; when that rerun is denied, the question to main asks only for permission to rerun it, never for main to tell you when the runners are quiet."
- ACCEPT_ASK = the current Acceptance line, unchanged.
- ACCEPT_DEPLOY = "Acceptance: a step your issue's acceptance asks for that needs a deploy, production data or the user's own device ships without a question, since ship is approved: write `Refs #N` for that issue in .superlite/pr-body.md (never `Closes #N`) and one `Unverified: <step> (#N)` line in .superlite/notes.md. Any other step you cannot run (the running-app check, the project suite green) is a decision, never a follow-up: let workers finish, ask \"Ship without <step>?\" in .superlite/question.json and end with Status: NEEDS_DECISION."
- lead_brief: after `out.append(CODE_RULE.format(sl=sl))` append HOST_RULE, GATE_RULE, CONFLICT_RULE (every phase); the Acceptance line is ACCEPT_DEPLOY when `ap` else ACCEPT_ASK; CI_RULE goes right after the `Ship: allowed` line, before LATE_NOTES.

## Placement

### T2 run folder exclusion · Complexity 3 (O-1) · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/fleet_placement.py, skills/subagent-driven-development/scripts/fleet.py, tests/scripts/test_fleet_placement_run_exclude_1368.py
**Components:** 2
**LOC owned:** 160
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4.5 min (2 components, about 160 LOC, fast tests)
**Consumes:** fleet_placement.excluded(project) (existing) · fleet_placement.machine_refusal(project, machine) (existing)
**Produces:** fleet_placement.config_files(project, sd=None) -> list[Path] · fleet_placement.excluded(project, sd=None) -> tuple · fleet_placement.machine_refusal(project, machine, sd=None) -> str | None · fleet_placement.add_excluded(sd, labels: list[str]) -> tuple[Path, list[str]]
  e.g. add_excluded(sd, ["mxn"]) with no file -> (sd / "placement.json", ["mxn"])
  e.g. then add_excluded(sd, ["MXN", "studio"]) -> (sd / "placement.json", ["mxn", "studio"])
  e.g. add_excluded(sd, ["x"]) when the file holds "not json" -> raises ValueError("<file>: not JSON"), file unchanged
**Review Focus:** `test_run_folder_exclusion_never_placed`, `test_explicit_machine_refused_by_run_file`, `test_cli_exclude_writes_and_shows`, `test_cli_exclude_errors`
**Test code:** new file tests/scripts/test_fleet_placement_run_exclude_1368.py (fake room and machine config as test_fleet_placement_exclude_1096.py does):
- `test_run_folder_exclusion_never_placed`: a git repo with run folder `<repo>/app/.superlite` (not `<repo>/.superlite`) whose placement.json is {"exclude": ["mxn"]}, room giving mxn the most room: `choose(sd, "implementer", repo)` never returns "mxn" (returns None or another label); without the file it returns "mxn".
- `test_explicit_machine_refused_by_run_file`: `machine_refusal(repo, "mxn.tail", sd)` names the run file and "(#1096)"; `machine_refusal(repo, "local", sd)` is None.
- `test_add_excluded_merges_and_refuses_malformed`: the three e.g. lines above; a label matching case-insensitively by its part before the first dot is not added twice.
- `test_cli_exclude_writes_and_shows`: `fleet.main(["placement", "exclude", "mxn", "studio", "--plan", sd])` exits 0 and prints `placement: excluded mxn, studio (<sd>/placement.json)`; then `fleet.main(["placement", "--plan", sd])` prints an `excluded: mxn, studio (` line naming the run file.
- `test_cli_exclude_errors`: `placement exclude` with no label exits 2 with `error: fleet placement exclude needs at least one machine label`; `placement local mxn` exits 2 with `error: machine labels go only with exclude`; a malformed run file exits 2 with `error: <file>: ...; fix or remove it first` and leaves it unchanged.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS.
**Notes:** config_files adds `Path(sd) / "placement.json"` after the project's and the main checkout's files when sd is given and its resolved path is not already listed. excluded and machine_refusal pass sd through; choose calls `excluded(project, sd)`; fleet.py passes `sd` to machine_refusal (~line 1622) and to the `excluded:` line (~line 1833). add_excluded validates like excluded (not JSON, not an object, exclude not a list of non-empty names -> ValueError naming the file and why), keeps the file's other keys, appends new labels in order and writes through `_write`. The `placement` parser: mode choices ("spread", "local", "exclude") and `labels` nargs="*"; existing `placement local|spread` output is unchanged (test_fleet_spawn_exclude_1096.py and test_fleet_placement_spawn.py must pass).

## Disk gate

### T3 disk floor pin and re-measure · Complexity 4 (O-1) · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/trees.py, tests/scripts/conftest.py, tests/scripts/_fixtures.py, tests/scripts/test_trees_disk_gate_1374.py
**Components:** 1
**LOC owned:** 150
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4 min (1 component, about 150 LOC, fast tests)
**Consumes:** trees.is_busy(root, key) (existing) · trees._orphan_tree(workspace) (existing)
**Produces:** trees.DEFAULT_FLOOR_GB: float · trees.floor_of(env) -> float · trees.cleanable(root) -> int · trees.remeasure_s() -> float
  e.g. floor_of({}) -> 20.0
  e.g. floor_of({"SUPERLITE_DISK_FLOOR_GB": "8"}) -> 8.0
  e.g. floor_of({"SUPERLITE_DISK_FLOOR_GB": "x"}) -> 20.0
**Review Focus:** `test_lowered_floor_clamped_in_lead`, `test_transient_low_reading_passes`, `test_still_low_refuses_with_old_line`, `test_nothing_to_clean_line`
**Test code:** new file tests/scripts/test_trees_disk_gate_1374.py (monkeypatch env, `trees.free_gb` and `trees.time.sleep`):
- `test_floor_of`: the three e.g. lines.
- `test_lowered_floor_clamped_in_lead`: env SUPERLITE_FLEET_ROLE=lead, SUPERLITE_DISK_FLOOR_MIN_GB=20, SUPERLITE_DISK_FLOOR_GB=8, WARN=50: `disk_levels()` is (20.0, 50.0) and stderr holds `disk: SUPERLITE_DISK_FLOOR_GB=8 ignored: this fleet session keeps the 20 GB floor it started with; pass a gate by fixing its cause or asking main (#1374)` once over two calls; with free 15 `disk_gate(tmp)` refuses. Without the MIN variable, floor 8 stays 8.
- `test_pin_zero_and_higher_floor`: MIN=0 keeps floor 8; MIN=20 with FLOOR=30 gives 30.
- `test_transient_low_reading_passes`: FLOOR=20, WARN=0, REMEASURE=5, free_gb returns 19.9 then 42: `disk_gate(tmp)` is ("ok", "") and sleep was called once with 5.0.
- `test_still_low_refuses_with_old_line`: free 19.9 twice, one idle tree folder `<tmp>/.superlite/trees/T1`: refuse with the existing line `disk: 19.9 GB free on <tmp>, below the 20 GB floor; run sl trees clean (trees, orphaned Xcode DerivedData) and free space, then rerun`.
- `test_nothing_to_clean_line`: free 19.9 twice, no trees, empty DerivedData home: refuse with `disk: 19.9 GB free on <tmp>, below the 20 GB floor; sl trees clean has nothing to remove here (no idle trees, no orphaned Xcode DerivedData): free space outside superlite, then rerun`.
- `test_cleanable_counts`: no folder -> 0; one idle tree -> 1; that tree marked busy by a live pid -> 0; plus one orphaned DerivedData folder (as sweep_derived_data would remove) -> 1.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS.
**Notes:** disk_levels: floor = floor_of(os.environ); when SUPERLITE_DISK_FLOOR_MIN_GB parses as a number and floor < it, the floor is the pin and the stderr line above prints once per process. remeasure_s reads SUPERLITE_DISK_REMEASURE_S at call time (default 5.0; unparsable or negative -> 5.0). disk_gate: below the floor, sleep remeasure_s() once, read free_gb again (an OSError keeps the first reading) and keep the larger reading; still below: the existing refuse line when cleanable(path) > 0, else the nothing-to-remove line; above: fall through to warn/ok with that reading. cleanable(root) counts the folders under root/.superlite/trees that are not busy plus the DerivedData folders sweep_derived_data would remove, removing nothing. tests/scripts/conftest.py sets SUPERLITE_DISK_REMEASURE_S=0 per test beside the floor; _fixtures.py adds "SUPERLITE_DISK_REMEASURE_S": "0" to DISK_FREE and "SUPERLITE_DISK_FLOOR_MIN_GB" to HOST_VARS, so a lead running the suite (its env holds the pin) still runs tests with floor 0. Pins: test_trees_cleanup_574.py, test_run_tests_disk_574.py, test_dispatch_disk_574.py, test_backlog_run_disk_sims_672.py must pass.

## Lead wiring and docs

### T4 lead env pin and plan brief · Complexity 2 (O-1) · Est. context 35k
**Owns:** skills/subagent-driven-development/scripts/fleet_lead.py, tests/scripts/test_fleet_lead_floor_1374.py, tests/scripts/test_fleet_lead.py
**Components:** 1
**LOC owned:** 60
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2 min (1 component, about 60 LOC, fast tests)
**Consumes:** trees.floor_of(env) -> float (T3) · backlog_brief.HOST_RULE: str (T1) · backlog_brief.GATE_RULE: str (T1) · backlog_brief.CONFLICT_RULE: str (T1)
**Produces:** none (wires T1 and T3 into the lead's env and plan brief)
**Review Focus:** `test_lead_env_pins_main_floor`, `test_plan_brief_carries_rules`
**Test code:** new file tests/scripts/test_fleet_lead_floor_1374.py:
- `test_lead_env_pins_main_floor`: `lead_env(m, l, "W2", "/u/.claude", {"HOME": "/u"}, [])["SUPERLITE_DISK_FLOOR_MIN_GB"] == "20"`; with base {"SUPERLITE_DISK_FLOOR_GB": "12"} it is "12"; with "0" it is "0".
- `test_plan_brief_carries_rules`: `plan_brief(plan, wt, SL)` holds HOST_RULE.format(sl=SL), GATE_RULE.format(sl=SL) and CONFLICT_RULE right after the CODE_RULE line.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS, 5 add the new key to the exact dict in test_fleet_lead.py:14 (and tests/scripts/test_fleet.py:110 if it pins the dict).
**Notes:** lead_env sets `env["SUPERLITE_DISK_FLOOR_MIN_GB"] = f"{trees.floor_of(base_env):g}"`; import trees lazily or at the top as fleet_lead does for its other script modules.

### T5 fleet docs · Complexity 1 (O-1) · Est. context 25k
**Owns:** docs/fleet.md
**Components:** 1
**LOC owned:** 6
**Tests:** fast cmd=grep -q 'SUPERLITE_DISK_REMEASURE_S' docs/fleet.md && grep -q 'sl fleet placement exclude' docs/fleet.md && grep -q 'SUPERLITE_DISK_FLOOR_MIN_GB' docs/fleet.md
**Kind:** mechanical
**Model:** haiku
**Est. time:** 1 min (docs, 6 lines)
**Consumes:** none (documents T2 and T3)
**Produces:** none (docs)
**Review Focus:** none (docs)
**Test code:** the cmd= grep check above.
**Steps:** 1 append the two sentences to the Disk gate bullet, 2 add the placement bullet, 3 run the check.
**Notes:** In docs/fleet.md, append to the end of the bullet starting `- Disk gate:` (about line 199): " Below the floor the gate reads the free space once more after `SUPERLITE_DISK_REMEASURE_S` seconds (5) and refuses only when that reading is low too; when `sl trees clean` has nothing to remove (no idle trees, no orphaned Xcode DerivedData) the refusal says so. A lead starts with `SUPERLITE_DISK_FLOOR_MIN_GB`, the floor main's environment gives: a lower `SUPERLITE_DISK_FLOOR_GB` inside the lead is ignored with one stderr line (#1374)." Right after the bullet starting `- A project keeps machines out of its fleet` (about line 221) insert the bullet: "- `sl fleet placement exclude <label> [<label> ...]` adds labels to the run folder's `placement.json` (created when missing; a malformed file is refused, exit 2) and prints `placement: excluded <labels> (<file>)`; placement reads that file beside the project's and the main checkout's, also for a run folder that is not `<project>/.superlite` (#1368)." Change no other line.

## Review Focus

App type: CLI scripts and generated brief text; no running app. Categories: text contracts (brief lines, stderr lines, exit codes) and state (placement.json merge, env pin).
**Probe entry:** none (no runnable entry beyond the unit tests; the tests drive `fleet.main`, `trees.disk_gate` and `backlog_brief.lead_brief` directly).

## Self-review

Coverage: #1368 items 1-5 -> T1 (1, 3, 4, 5, host rule), T2 (2), T4 (plan brief); #1374 (a) -> T3, T4, T1 (gate rule); (b) -> T3. Docs -> T5. No placeholders; Consumes match Produces; T1, T2, T3 share no file.
