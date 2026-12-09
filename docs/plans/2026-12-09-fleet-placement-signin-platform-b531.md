# B531: fleet placement skips an expired login and keeps write workers on the test command's OS (#1182, #1265)

**Goal:** a worker whose account shows Claude Code's `Login expired` text counts as signed out (spawn falls back, wait says so); a placed plain spawn prints a remote worker line only once its brief landed; test-cmd.json `"platform"` keeps write workers off remote machines of another OS.
**Architecture:** three independent changes: sign-in texts in accounts.py and fleet_remote_account.py (T1); the plain spawn's held remote output in fleet.py (T2); a `platform` key and a `uname -s` line in fleet_placement's existing remote probe (T3).
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** issues #1182 and #1265, reopened; this doc's Design section.
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/accounts.py, fleet_placement.py, fleet.py (later batches B527, B536, B542 list it; no started batch holds it), fleet_remote_account.py, docs/fleet.md, docs/tools.md, docs/config.md, the tests each task names, this plan. Never edit fleet_roles.py, orchestrator.py, run_archive.py, backlog_run.py, guard_judge.py or guard_tools.py (other started batches hold them).
- Every code line in `skills/subagent-driven-development/scripts/*.py` carries the trailing `# O(...)` complexity comment the existing lines carry; stdlib only.
- An existing test that breaks is reported, not edited, unless the task's Notes name it.
- Standing note from main: This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b531-fleet-placement-signin-platform/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

## Design

#1182 reopened with two cases seen at 1.9.19. Case A: a fixer landed on a remote whose account login had expired; the pane said `Login expired`, which no sign-in check knows (accounts.SIGN_IN_MARKS, fleet_remote_account.LOGIN_MARKS and AUTH_ERRORS), so the first-turn check passed and fleet wait asked once, then reported UNKNOWN. Claude Code 2.1.340 holds two such texts: `Login expired · Please run /login` and `Login expired · Run /login to sign in again, or re-authenticate your Anthropic profile`. Case B: the plain placed spawn (fleet.py, `fleet spawn --brief` with placement) writes the remote worker line as soon as the remote spawn returns; when the first brief then fails (a sign-in stop), the worker is stopped and a local one starts, so the lead saw a worker line for a worker that is gone.

#1265 reopened: the `command -v` probe passes for `bash` or `uv` on Linux, yet a suite that needs macOS (sips, BSD `script`) fails there. The issue asks for a way to keep write workers on a machine that can run the test command, or a platform key in test-cmd.json.

Ruling: `Login expired` joins accounts.SIGN_IN_MARKS, fleet_remote_account.LOGIN_MARKS and fleet_remote_account.AUTH_ERRORS, so a start screen, a first brief turn or a wait on such a worker counts as signed out through the existing #782, #932 and #1093 paths (lead's ruling).
Ruling: no `claude auth status` run on the remote host before a spawn: the first brief turn stays the login check (B314's #1093 ruling), since an expired login shows only when a request fails, and the case B fix keeps that check out of the lead's view (lead's ruling).
Ruling: [scope] #1182 case B takes the issue's first option: the placed plain spawn holds the remote spawn's stdout and the brief send's stdout until the send returns; on a failed send both are dropped and the existing `placement: ...; local` line plus the local worker's line are all the lead sees. The pinned placement line text stays as it is (lead's ruling).
Ruling: [scope] #1265: test-cmd.json gains `"platform"`, one OS name or a list (`uname -s` names, any case; `macos` means `darwin`). For a write role (implementer, fixer, package-reviewer), placement chooses a remote only when its probed `uname -s` is in the list; a remote of another OS is skipped with `placement: <role> worker skips <label>: test-cmd.json "platform" is <names> and the machine runs <OS> (#1265)`. No automatic OS rule: superlite's own suite runs on Linux remotes (lead's ruling).
Ruling: the probe script's first command is `echo "os $(uname -s)"`, so the OS costs no extra Herdr call; probe.json entries gain `os`, and an entry without `os` is stale, so caches written before this change re-probe once. An empty OS with a platform set skips the machine (fails closed, as a failed probe does) (lead's ruling).
Ruling: a malformed `platform` (not a non-empty string, not a non-empty list of non-empty strings) keeps every write worker local with `placement: <role> worker stays local: test-cmd.json "platform" must be an OS name or a list of them, like "darwin" (#1265)`, as a malformed placement.json does (#1096) (lead's ruling).
Ruling: with no `platform` key, a fresh probe that finds another OS than this machine's (`platform.system()`) prints one stderr hint `placement: <label> runs <OS>, this machine <OS>; a test command that needs <OS> sets "platform": "<os>" in test-cmd.json (#1265)` and places as before; a cached answer prints nothing, so the hint comes at most once an hour per machine (lead's ruling).
Ruling: an explicit `--machine` is not checked against `platform`; it stays the lead's choice, as before (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  S["fleet spawn --brief (placed)"] --> C["fleet_placement.choose"]
  C --> P["probe: os line + command -v words"]
  P -- "platform mismatch or missing word" --> K["skip line, next machine or local"]
  P -- ok --> R["remote spawn, output held"]
  R --> B["send_brief (first turn = login check)"]
  B -- "sign-in stop incl. Login expired" --> F["drop held output, placement line, local spawn"]
  B -- sent --> O["print held worker line and sent line"]
```

## File structure

- skills/subagent-driven-development/scripts/accounts.py: SIGN_IN_MARKS (T1).
- skills/subagent-driven-development/scripts/fleet_remote_account.py: LOGIN_MARKS, AUTH_ERRORS (T1).
- skills/subagent-driven-development/scripts/fleet.py: the placed plain spawn's held output (T2).
- skills/subagent-driven-development/scripts/fleet_placement.py: platform key, OS probe line, hint (T3).
- docs/tools.md: the sign-in text list (T1); docs/fleet.md: the sign-in text list and the #1265 bullet, docs/config.md: the test command platform section (T3).

## Task graph

```mermaid
flowchart LR
  T1[login expired marks]
  T2[held remote spawn line]
  T3[platform key]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T3 platform key :t3, 0, 878s
  section lane 2
  T2 held remote spawn line :t2, 0, 850s
  section lane 3
  T1 login expired marks :t1, 0, 840s
```

critical path: T3 (14.6 min) · peak width 3 · predicted build 14.6 min · predicted total ≈ 40.8 min

## Sign-in

**Probe entry:** `fleet_remote_account.signed_out_stop({"last": "Login expired · Please run /login"})`.

### T1 login expired marks · Complexity 2 · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/accounts.py, skills/subagent-driven-development/scripts/fleet_remote_account.py, tests/scripts/test_login_expired_1182.py, docs/tools.md
**Components:** 1
**LOC owned:** 50
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 2 min (1 component, about 50 LOC, fast tests)
**Consumes:** accounts.sign_in_screen(screen) -> bool (existing) · fleet_remote_account.login_screen(text) -> bool (existing) · fleet_remote_account.signed_out_stop(rec) -> bool (existing)
**Produces:** accounts.SIGN_IN_MARKS: tuple · fleet_remote_account.LOGIN_MARKS: tuple · fleet_remote_account.AUTH_ERRORS: tuple
  e.g. signed_out_stop({"last": "Login expired · Please run /login"}) -> True
**Review Focus:** regression: a report that quotes `Login expired` on one line of several is no sign-in stop; the existing three texts still match
**Test code (tests):** tests/scripts/test_login_expired_1182.py (import the scripts folder as tests/scripts/test_fleet_remote_login_1093.py does):
- `test_signed_out_stop_login_expired[...]`: parametrized over `"Login expired · Please run /login"` and `"Login expired · Run /login to sign in again, or re-authenticate your Anthropic profile"`: `fra.signed_out_stop({"last": t})` is True.
- `test_login_expired_quoted_in_report_is_no_stop`: `{"last": "Done.\nLogin expired · Please run /login"}` -> False; `{"last": "Login expired"}` (no `/login`) -> False.
- `test_sign_in_screen_login_expired`: `ac.sign_in_screen("│ Login expired · Run /login to sign in again, or re-authenticate your Anthropic profile")` is True; `ac.sign_in_screen("the Login expired case")` is False.
- `test_login_screen_login_expired`: `fra.login_screen("> \nLogin expired · Run /login to sign in again")` is True.
- `test_old_marks_kept`: for each of `Login reached its time limit · Please run /login`, `Not logged in · Please run /login`, `Invalid API key · Please run /login`: signed_out_stop True and sign_in_screen True.
**Steps:** 1 write the tests, 2 run: FAIL (`sl run_tests --fast tests/scripts/test_login_expired_1182.py --task T1`), 3 implement, 4 run: PASS, then also `tests/scripts/test_fleet_remote_login_1093.py tests/scripts/test_fleet_wait_signed_out_1108.py tests/scripts/test_fleet_remote_hygiene.py tests/scripts/test_fleet_remote_account.py tests/scripts/test_accounts.py --task T1`: PASS, plus every test file that greps docs/tools.md or docs/fleet.md for these texts (`grep -rln "Invalid API key" tests/scripts`).
**Notes:**
- Append `"Login expired"` as the last entry of accounts.SIGN_IN_MARKS, fleet_remote_account.LOGIN_MARKS and fleet_remote_account.AUTH_ERRORS; update the `#1093` comment on AUTH_ERRORS to name `#1182` too.
- docs/tools.md row `fleet wait` signed out: the list `Login reached its time limit`, `Not logged in` or `Invalid API key` becomes `Login reached its time limit`, `Not logged in`, `Invalid API key` or `Login expired` (#1182). Keep every other word; run the docs pin tests that match this row. docs/fleet.md is T3's file: T3 adds `Login expired` there.

## Spawn output

**Probe entry:** `fleet.main(["spawn", "--role", "fixer", "--brief", B])` with the `pl` fixture of tests/scripts/test_fleet_placement_spawn.py.

### T2 held remote spawn line · Complexity 3 · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/fleet.py, tests/scripts/test_fleet_spawn_held_line_1182.py
**Components:** 1
**LOC owned:** 90
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 3 min (1 component, about 90 LOC, fast tests)
**Consumes:** fleet_io.send_brief(sd, wid, brief, label, **kw) (existing) · fleet._unavailable(sd, machine, why) (existing)
**Produces:** none (behaviour of `fleet spawn --brief` with placement)
**Review Focus:** state: the held text is printed exactly once, before the brief's `Wn <label> sent` line, and only for a worker whose send returned; error-path: a failed send prints neither the remote worker line nor the remote send's stdout; regression: `--machine` (forced) and unplaced spawns print as before, and a remote spawn that fails before send keeps today's output
**Test code (tests):** tests/scripts/test_fleet_spawn_held_line_1182.py, using `pl` and `_fail_send` from tests/scripts/test_fleet_placement_spawn.py (`from test_fleet_placement_spawn import pl, _fail_send` plus `world` from test_fleet); in each test monkeypatch `frw.spawn` with a wrapper around the fixture's stub that also prints `f"{wid} account=claude1 pane=p machine={label}"`, and `fio.send_brief` with one that prints `f"{wid} {label or 'b'} sent"` before returning:
- `test_signed_out_send_drops_remote_worker_line`: send raises `fleet.hc.HerdrError("account_signed_out", "the account claude1 is not signed in on box; run /login for it there")` for W1 only: exit 0; stdout has no line starting `W1 `; holds `W2 local` and one `placement:` line; the W2 sent line comes after the placement line.
- `test_placed_send_ok_prints_held_line_before_sent`: no failure: stdout lines, in order, `W1 account=claude1 pane=p machine=box` then `W1 b sent`; each exactly once.
- `test_forced_machine_prints_worker_line_at_once`: `--machine box`, no failure: `W1 account=claude1 pane=p machine=box` printed once, before `W1 b sent`.
- `test_unplaced_spawn_unchanged`: `pl.pick = None`: stdout holds `W1 local` and the sent line, no `placement:` line.
**Steps:** 1 write the tests, 2 run: FAIL (`sl run_tests --fast tests/scripts/test_fleet_spawn_held_line_1182.py --task T2`), 3 implement, 4 run: PASS, then also `tests/scripts/test_fleet_placement_spawn.py tests/scripts/test_fleet_b252.py tests/scripts/test_fleet_remote_login_1093.py tests/scripts/test_fleet_research_output_web_1252.py tests/scripts/test_fleet_wiring_b243.py --task T2`: PASS.
**Notes:**
- In `main`'s spawn path (fleet.py around 1893-1947): on a placed remote spawn that returned, keep `held = buf.getvalue()` instead of writing it. In the brief loop, while `placed`: run `fio.send_brief` under `contextlib.redirect_stdout(sent_buf)`; after it returns write `held` then `sent_buf.getvalue()` and clear `held`. On the failing-send fallback drop both. Not placed (forced `--machine`, local): unchanged.
- A placed spawn without `--brief` cannot happen (`_placed` runs only with a brief); a placed spawn whose brief loop raises `fs.Gone` or another exception that leaves `main` writes `held` first, so no worker line is lost on an unexpected exit.
- Keep `_unavailable`'s two line texts unchanged (pinned by test_docs_b259_fleet.py and test_docs_b259_tools.py).

## Placement

**Probe entry:** `fleet_placement.choose(sd, "implementer", proj, now=1.0)` with the `env` fixture of tests/scripts/test_fleet_placement.py and a stubbed `fp._probe_remote`.

### T3 platform key · Complexity 5 · Est. context 55k
**Owns:** skills/subagent-driven-development/scripts/fleet_placement.py, tests/scripts/test_fleet_placement_platform_1265.py, tests/scripts/test_fleet_placement_testcmd_1265.py, docs/config.md, docs/fleet.md
**Components:** 1
**LOC owned:** 200
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 4 min (1 component, about 200 LOC, fast tests)
**Consumes:** fleet_placement.test_cmd(sd, project) -> dict (existing) · fleet_remote_worker.run_script / script_result / close_script (existing)
**Produces:** fleet_placement.platforms(cfg: dict) -> tuple[str, ...] | None · fleet_placement._probe_remote(label, words) -> tuple[list[str], str] · fleet_placement.probe(sd, label, words, now=None, platform=None) -> str · fleet_placement.PLATFORM_LINE: str
  e.g. platforms({"platform": ["MacOS", "linux"]}) -> ("darwin", "linux"); platforms({}) -> None; platforms({"platform": 3}) raises ValueError
**Review Focus:** state: a probe.json entry without `os` is stale; a cached answer prints no hint; error-path: malformed platform keeps write roles local, never raises out of choose; regression: no platform key and the same OS places exactly as before; research and final-reviewer ignore platform
**Test code (tests):** tests/scripts/test_fleet_placement_platform_1265.py, reusing `env`, `workers`, `_cmd`, `_two_boxes` of the 1265 test file; stub `fp._probe_remote` with `fake(label, words)` returning `(missing, os)` and recording calls; monkeypatch `fp.platform.system` to return "Darwin":
- `test_platforms[...]`: `{}` -> None; `{"platform": None}` -> None; `{"platform": "Darwin"}` -> ("darwin",); `{"platform": "macos"}` -> ("darwin",); `{"platform": ["linux", "MacOS", "darwin"]}` -> ("darwin", "linux"); `{"platform": ""}`, `{"platform": []}`, `{"platform": [""]}`, `{"platform": 3}`, `{"platform": ["darwin", 1]}` raise ValueError.
- `test_platform_skips_other_os`: `{"test_file": "uv run pytest {files}", "platform": "darwin"}`, fake answers `([], "Linux")`: implementer -> None; stderr holds `placement: implementer worker skips box: test-cmd.json "platform" is darwin and the machine runs Linux (#1265)`.
- `test_platform_match_places`: same file, fake `([], "Darwin")` -> "box".
- `test_platform_without_words_still_probes`: `{"test": "./scripts/t.sh", "platform": "darwin"}` (no probe words): fake called once with `("box", [])`; `([], "Linux")` -> None.
- `test_platform_unknown_os_fails_closed`: fake `([], "")` with platform darwin -> None, stderr names `the machine runs an unknown OS`.
- `test_platform_malformed_stays_local[implementer|fixer|package-reviewer]`: `{"test": "uv x", "platform": 3}` -> None, stderr holds `fp.PLATFORM_LINE.format(role=role)`, fake never called.
- `test_platform_ignored_for_readers[research|final-reviewer]`: `{"test": "uv x", "platform": "darwin"}` -> "box", fake never called.
- `test_hint_once_per_fresh_probe`: `{"test": "uv x"}` (no platform), fake `([], "Linux")`: choose -> "box", stderr holds `placement: box runs Linux, this machine Darwin; a test command that needs Darwin sets "platform": "darwin" in test-cmd.json (#1265)`; a second choose at the same `now` returns "box" with no such line and no new fake call.
- `test_same_os_no_hint`: fake `([], "Darwin")`, no platform -> "box", stderr has no `runs Darwin` line.
- `test_cache_entry_without_os_reprobes`: probe.json holds `{"box": {"words": ["uv"], "missing": [], "error": "", "at": 1.0}}`; `fp.probe(sd, "box", ["uv"], now=2.0)` calls the fake once and the entry then has `"os": "Linux"`.
- `test_fleet_md_and_config_md`: docs/fleet.md's line holding `(#1265)` and `probe.json` also holds `"platform"`; docs/config.md holds a line with `"platform"` and `uname -s`.
**Steps:** 1 write the tests, 2 run: FAIL (`sl run_tests --fast tests/scripts/test_fleet_placement_platform_1265.py --task T3`), 3 implement, 4 run: PASS, then also `tests/scripts/test_fleet_placement_testcmd_1265.py tests/scripts/test_fleet_placement.py tests/scripts/test_fleet_placement_research_1111.py tests/scripts/test_fleet_placement_ignored_1177.py tests/scripts/test_fleet_placement_exclude_1096.py tests/scripts/test_fleet_placement_output_1400.py tests/scripts/test_fleet_placement_spawn.py --task T3`: PASS.
**Notes:**
- `import platform` at the top of fleet_placement.py; no local variable may shadow it (call the parsed tuple `plat`).
- `platforms(cfg)`: key absent or None -> None; a str becomes a one-item list; each item must be a non-empty str, lowercased, `macos` mapped to `darwin`; returns `tuple(sorted(set(...)))`; anything else raises ValueError.
- `PLATFORM_LINE = 'placement: {role} worker stays local: test-cmd.json "platform" must be an OS name or a list of them, like "darwin" (#1265)'`.
- `_probe_remote`: the script becomes `'echo "os $(uname -s)"; ' + "; ".join(checks)` (just the echo when `words` is empty); the result is `(missing words, os)` where os is the text after `os ` on the first output line starting `os `, stripped, else "". Update tests/scripts/test_fleet_placement_testcmd_1265.py: its `_fake` helper returns `(answer, "Darwin")`, `test_probe_remote_script_and_parse` expects the new script prefix and the tuple, and its probe.json expectation gains `"os"`. No other assertion of that file changes.
- `probe(sd, label, words, now=None, platform=None)`: an entry is fresh only when it also has the key `os`; the entry stores `os`. Order of answers: error, then platform mismatch (`plat` set and `os.lower()` not in it: `f'test-cmd.json "platform" is {"/".join(plat)} and the machine runs {os or "an unknown OS"}'`), then missing words, else "". When the probe ran fresh, no error, `plat` is None, os is non-empty and `os.lower() != platform.system().lower()`: print the hint line of the Design ruling to stderr.
- `choose`: in the write-role block read `plat = platforms(cfg)`; a ValueError prints PLATFORM_LINE to stderr and returns None (before room is read). The candidate loop probes when `words or plat`: `why = probe(sd, label, words, now, plat)`.
- Module docstring: one sentence after the #1265 one: test-cmd.json `"platform"` keeps a write worker off a remote whose `uname -s` is not listed (#1265).
- docs/fleet.md: append to the bullet holding `(#1265)` and `probe.json`: `` The same check prints the machine's `uname -s`: with `test-cmd.json`'s `"platform"` (an OS name or a list, `macos` meaning `darwin`) a write worker skips a remote of another OS with `placement: <role> worker skips <label>: test-cmd.json "platform" is <names> and the machine runs <OS> (#1265)`; without it a remote of another OS than this machine's gets one hint line per fresh check. ``
- docs/fleet.md line 40 (for #1182, T1's text): the list `` (`Not logged in`, `Login reached its time limit`, `Invalid API key` on its pane ...) `` gains `` `Login expired` `` as its last item, every other word kept.
- docs/config.md, after the `## Test command check` section: `## Test command platform` with: `.superlite/test-cmd.json` may set `"platform": "darwin"` (or a list such as `["darwin", "linux"]`; names as `uname -s` prints them, any case; `macos` means `darwin`) when the test command runs only there. Fleet placement then puts an implementer, fixer or package reviewer only on a remote machine whose `uname -s` is listed; a malformed value keeps them on this machine. An explicit `--machine` is not checked.

## Review Focus

- sign-in (library): regression. Cases: T1's Review Focus.
- spawn output (CLI): state, error-path, regression. Cases: T2's Review Focus.
- fleet_placement (library): state, error-path, regression. Cases: T3's Review Focus; `choose` returns None, never raises, when probe.json is unreadable.

## Self-review

Coverage: #1182 case A (the `Login expired` text) is T1; case B (the stale worker line) is T2; #1265's platform key is T3. No placeholders. No edges: the three tasks share no file. Measurable fields set.
