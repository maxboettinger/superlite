# B398: fleet spawn --note text, concurrent fleet on, `../` prose tokens (#1309, #1311, #1322)

**Goal:** `fleet spawn --help` and the not-found error say `--note` takes a file path (#1309); two runs of one session that turn fleet on at once never pick one session folder, and a spawn whose worker record vanished ends in one BLOCKED line, no traceback (#1311); a `../x` token that names no existing file is text, not an outside path (#1322).
**Architecture:** per-session claim lock and `Gone` error in `fleet_state.py` (T1); argparse help, error text, `outside_paths` rule and the spawn BLOCKED handler in `fleet.py`, plus doc bullets in `docs/fleet.md` (T2).
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** GitHub issues #1309, #1311, #1322 (rulings below).
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/fleet.py, skills/subagent-driven-development/scripts/fleet_state.py, docs/fleet.md (append-only: add lines, never reorder, rewrite or delete existing ones), the new tests each task owns, this plan. Never edit fleet_io.py, fleet_lead.py, fleet_remote_worker.py, fleet_layer.py, backlog_brief.py, state.py or any other file (other batches own several of them).
- Every code line in `skills/subagent-driven-development/scripts/*.py` carries the trailing `# O(...)` complexity comment the existing lines carry; stdlib only; follow each file's existing import pattern (lazy imports where the file already imports lazily).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b398-fleet-spawn-and-state/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Ruling: #1309 (main's ruling: help and error text only): `--note` gets `metavar="FILE"` and the help `path to a notes file appended as ## Coordinator notes to the review brief (--for-review or --package); inline text is not accepted`; the not-found error keeps its head `error: note not found: <abs path>` and adds `; --note takes the path of a notes file, not inline text: write the notes to a file (for example under .superlite/briefs/) and pass its path`. `--note` with `--for-dispatch` stays refused; no `--note-text`.
Ruling: #1311 (lead's): `fleet_state.claim(sid)` flocks `<superlite home>/sessions/<sid>.fleet.lock` (touched on each claim, so state's 14-day sweep of `sessions/` never takes a lock in use) from the live-link check through `new_home`, the adopt save and link, to the save that marks the fleet on; `_adopt` takes the claim itself unless its caller holds it (`claimed=True`), so `follow`'s adopt is covered too. A second concurrent `fleet on` then sees the first folder on and takes `<sid>-2`, as `new_home` already rules for a session whose first fleet is on. Rejected: linking the second run to the first run's fleet under the claim; that copies `follow`'s rules (leads, owner, target on) into `set_on`.
Ruling: #1311 (lead's): `set_state` on a missing worker raises `fleet_state.Gone(wid, file)`, a `KeyError` subclass (callers outside this batch keep working); `fleet spawn` turns it into one stdout line `BLOCKED: fleet spawn: <wid> has no record in <file> any more; another run may share or have replaced this fleet file (#1311): run sl fleet status --plan <run folder>, then rerun the spawn; <wid> pane closed`, exit 3, nothing on stderr from it (no traceback).
Ruling: #1322 (lead's): `fleet.outside_paths` counts a token that starts with `../` only when the path it resolves to exists; `/`, `~/` and `file://` tokens keep B279's existing-parent rule (a new file in an existing outside folder still counts). `fleet spawn --brief` already passes such prose since B313 (`fleet_io.brief_outside` drops missing paths); this aligns the shared function, which `backlog_brief` note refs call directly.
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  ON["fleet on (fleet.py)"] --> SO["fleet_state.set_on"]
  SO --> CL["claim(sid): sessions/sid.fleet.lock"]
  CL --> NH["new_home + _adopt save + link"]
  NH --> MK["save on=True"]
  SP["fleet spawn"] --> SS["fleet_state.set_state"]
  SS -- "record missing" --> GO["Gone(KeyError)"]
  GO --> BL["one BLOCKED line, pane closed, exit 3"]
  BR["brief / note / standing note"] --> OP["fleet.outside_paths: ../x only when it exists"]
```

## File structure

- skills/subagent-driven-development/scripts/fleet_state.py: `claim`, `_adopt(claimed=)`, `set_on` under the claim, `Gone`, `set_state` raising it (T1).
- skills/subagent-driven-development/scripts/fleet.py: `--note` help and error, `outside_paths` `../` rule, spawn `Gone` handler, `_stopped_line` tail (T2).
- docs/fleet.md: three appended bullets (T2).

## Task graph

```mermaid
flowchart LR
  T1[claim lock and Gone]
  T2[spawn texts outside paths docs]
  %% taskgraph
  T1 -->|hard| T2
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 claim lock and Gone :t1, 0, 527s
  T2 spawn texts outside paths docs :t2, 527, 564s
```

critical path: T1 → T2 (18.2 min) · peak width 1 · predicted build 18.2 min · predicted total ≈ 32.7 min

## fleet_state (#1311)

**Probe entry:** none (session-folder state behind a file lock; the cases are named tests in T1)

### T1 claim lock and Gone · Complexity 4 · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/fleet_state.py, tests/scripts/test_fleet_claim_1311.py
**Components:** 2
**LOC owned:** 140
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 3 min (2 components, about 140 LOC, fast tests)
**Consumes:** none
**Produces:** fleet_state.claim(sid: str) -> contextmanager · fleet_state.Gone(KeyError) · fleet_state.Gone.wid: str · fleet_state.Gone.file: Path
  e.g. str(Gone("W8", Path("/h/fleets/s1/fleet.json"))) -> "W8 has no record in /h/fleets/s1/fleet.json any more"
  e.g. fs.set_state(A, "W8", "ready") on a fleet without W8 -> raises Gone with .wid "W8" and .file == fs.path(A)
**Review Focus:** state: the claim is held from the live-link check in `set_on` until its on-save, and `_adopt(claimed=True)` takes no second flock (a second `open`+`flock` of the same file in one process blocks itself); concurrency: lock order is always claim, then `locked(sd)`, never the reverse; regression: `follow` (#580, #786) and `set_on` without a session id behave as today.
**Test code (tests):** tests/scripts/test_fleet_claim_1311.py, fixtures as tests/scripts/test_fleet_session_folder_786.py:12-27 (`SUPERLITE_SESSION_ID=s1`, `run(tmp_path, name)`, `home(name)`); every `join` and `Event.wait` has a timeout (10 s) so a broken lock fails, never hangs.
- `test_concurrent_set_on_takes_two_folders`: wrap `fs.save` so that in the thread named "A" its first call whose target lies under `state.home() / "fleets"` sets Event `paused`, then waits on Event `go`. Start thread A `fs.set_on(A, "a", [])`; wait `paused`; start thread B `fs.set_on(B, "b", [])`; `B.join(1)`; set `go`; join both. Then `{fs.path(A).parent.name, fs.path(B).parent.name} == {"s1", "s1-2"}`, `fs.load(A)["label"] == "a"`, `fs.load(B)["label"] == "b"`, both `fs.is_on`. (Before the fix both link to `s1` and B's label reads "a".)
- `test_claim_blocks_the_same_session_only`: thread X holds `with fs.claim("s1")` until Event `free`; a thread entering `fs.claim("s1")` sets no `entered` within 0.5 s; `with fs.claim("s2")` enters at once in the main thread; after `free`, the waiting thread enters within 5 s.
- `test_claim_lock_lives_with_the_session_pointer`: after `fs.set_on(A, "x", [])`, `(state.home() / "sessions" / "s1.fleet.lock").is_file()`.
- `test_set_on_without_session_id`: delenv `SUPERLITE_SESSION_ID`; `fs.set_on(A, "x", [])` leaves `A / "fleet.json"` a plain file, `fs.is_on(A)`, and no `*.fleet.lock` under `state.home() / "sessions"`.
- `test_set_state_missing_worker_raises_gone`: `fs.set_on(A, "x", [])`; `fs.set_state(A, "W8", "ready")` raises `fs.Gone`; it is a `KeyError`; `.wid == "W8"`; `.file == fs.path(A)`; `str(e) == f"W8 has no record in {fs.path(A)} any more"`.
- `test_set_state_existing_worker_unchanged`: `fs.add_worker(A, "W1", "p1", "claude1", "implementer", "sonnet")`; `fs.set_state(A, "W1", "ready", "T3")` returns the record with state "ready" and task "T3".
**Steps:** 1 write the tests, 2 run: FAIL (`sl run_tests --fast tests/scripts/test_fleet_claim_1311.py --task T1`), 3 implement as Notes say, 4 run: PASS, then also run tests/scripts/test_fleet_state.py test_fleet_session_folder_786.py test_fleet_follow_580.py test_fleet_follow_cli_580.py test_fleet_owner_495.py.
**Notes:**
- `claim(sid)`: `p = state.home() / "sessions" / f"{sid}.fleet.lock"` (`pointer_path(sid)`'s folder); `mkdir(parents=True, exist_ok=True)`; open with "a"; `os.utime(p)`; `fcntl.flock(LOCK_EX)`; yield; the `with open` close releases it.
- `_adopt(sd, sid, check=None, claimed=False)`: the body from `new_home` to `link` runs under `claim(sid)` unless `claimed`; `follow` keeps calling it without `claimed`.
- `set_on`: with a session id, one `with claim(sid):` covers the live-link test, `_adopt(sd, sid, claimed=True)` and the `locked(sd)` on-save block; `remember` and `prune` stay after it. Without a session id: today's code path, no claim.
- `Gone.__init__(self, wid, file)`: `super().__init__(wid)`, set `.wid`, `.file = Path(file)`; `__str__` returns the e.g. text (a plain `KeyError` str would quote it). `set_state` raises `Gone(wid, path(sd))` where it raises `KeyError(wid)` today.

## fleet.py and docs (#1309, #1311, #1322)

**Probe entry:** none (a CLI that starts Herdr panes; the cases are named tests in T2)

### T2 spawn texts outside paths docs · Complexity 4 · Est. context 55k
**Owns:** skills/subagent-driven-development/scripts/fleet.py, docs/fleet.md, tests/scripts/test_fleet_note_help_1309.py, tests/scripts/test_outside_parent_1322.py, tests/scripts/test_fleet_spawn_gone_1311.py
**Components:** 3
**LOC owned:** 130
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 3.5 min (3 components, about 130 LOC, fast tests)
**Consumes:** fleet_state.Gone(KeyError) (T1) · fleet_state.Gone.wid: str (T1) · fleet_state.Gone.file: Path (T1)
**Produces:** fleet.outside_paths(text: str, project: Path, sd: Path, skills: Path | None = None) -> list[str]
  e.g. outside_paths("no ../package.json at x line 18\n", proj, sd) with no package.json beside proj -> []
  e.g. the same after writing proj.parent / "package.json" -> ["../package.json"]
**Review Focus:** error-path: inline `--note` text exits 2 with the new tail, before any pane; the Gone handler sits before the generic `except Exception` and prints no traceback; regression: B279's absolute and `~/` rules, fenced blocks, `Do not touch:` lines and the main-checkout pass (#1067, #1219) unchanged; `_stopped_line` still says `left blocked` for a worker whose record exists.
**Test code (tests):**
- tests/scripts/test_fleet_note_help_1309.py, `world` fixture as tests/scripts/test_fleet_writer_note_604.py:88-102:
  - `test_spawn_help_says_note_is_a_file`: `fleet.main(["spawn", "--help"])` raises `SystemExit` with code 0; in `" ".join(out.split())` of stdout: `--note FILE` and `path to a notes file appended as ## Coordinator notes to the review brief (--for-review or --package); inline text is not accepted`.
  - `test_inline_note_text_error_says_file`: `fleet.main(["spawn", "--for-review", "T1", "--note", "check the X", "--plan", str(world.sd)]) == 2`; stderr holds `error: note not found: {Path("check the X").resolve()}; --note takes the path of a notes file, not inline text: write the notes to a file (for example under .superlite/briefs/) and pass its path`; no Herdr call.
- tests/scripts/test_outside_parent_1322.py, `roots` fixture as tests/scripts/test_fleet_brief_outside_1015.py:13-20:
  - `test_parent_token_naming_no_file_is_text`: the first e.g. above with `roots.proj`, `roots.sd` -> `[]`.
  - `test_parent_token_naming_a_file_counts`: write `roots.tmp / "package.json"`; the second e.g. -> `["../package.json"]`.
  - `test_parent_token_naming_a_folder_counts`: `outside_paths("see ../other/\n", ...) == ["../other"]` (roots.other exists).
  - `test_new_file_in_parent_folder_is_text`: `outside_paths("write ../other/new.md\n", ...) == []`.
  - `test_absolute_new_file_still_counts`: `outside_paths(f"write {roots.other}/new.md\n", ...) == [f"{roots.other}/new.md"]`.
- tests/scripts/test_fleet_spawn_gone_1311.py, `world` fixture of tests/scripts/test_fleet.py:
  - `test_gone_record_is_one_blocked_line`: monkeypatch `fleet._spawn_cmd` to raise `fleet_state.Gone("W8", Path("/x/fleet.json"))`; the shortest spawn argv that reaches `_spawn_cmd` (read `fleet.main`'s spawn branch); exit 3; stdout is exactly one line `BLOCKED: fleet spawn: W8 has no record in /x/fleet.json any more; another run may share or have replaced this fleet file (#1311): run sl fleet status --plan {world.sd}, then rerun the spawn` (`--plan` names the run folder as `main` resolved it; use that value); stderr holds no `Traceback`.
  - `test_stopped_line_names_closed_pane_of_gone_worker`: `fleet._INFLIGHT.update(sd=world.sd, wid="W9", pane="p9")` with no W9 record; `hc.close_pane` recorded; `fleet._stopped_line(None, 0, "fleet spawn: x") == 3`; stdout `BLOCKED: fleet spawn: x; W9 pane closed`; `close_pane` called with "p9".
  - `test_stopped_line_existing_worker_left_blocked`: as above for a W1 record that exists: stdout ends `; W1 left blocked` and W1's state is "blocked".
**Steps:** 1 write the tests, 2 run: FAIL (`sl run_tests --fast tests/scripts/test_fleet_note_help_1309.py tests/scripts/test_outside_parent_1322.py tests/scripts/test_fleet_spawn_gone_1311.py --task T2`), 3 implement as Notes say, 4 run: PASS, then also run tests/scripts/test_fleet_writer_note_604.py test_fleet_brief_outside_1015.py test_backlog_note_refs_1067.py test_outside_root_1067.py test_brief_off_limits_1219.py test_fleet_spawn_stop_783.py test_fleet.py, and every `tests/scripts/test_docs*fleet*.py`.
**Notes:**
- `outside_paths`: note `rel = p.startswith("../")` before the join; the skip test becomes `if not (os.path.exists(p) or (not rel and parent != "/" and os.path.isdir(parent)))`; extend the def line's comment with `(#1322: a ../ token only when it exists)`.
- Spawn: in `main`'s spawn `try`, add `except fs.Gone as e:` before `except Exception`: `restore()`, then `return _stopped_line(None, 0, f"fleet spawn: {e}; another run may share or have replaced this fleet file (#1311): run sl fleet status --plan {sd}, then rerun the spawn")`.
- `_stopped_line`: today's suppressed `set_state(..., "blocked")` becomes a `try` whose `except fs.Gone` sets the tail `; <wid> pane closed` (other exceptions: suppressed, tail `; <wid> left blocked` as today); the pane still closes.
- docs/fleet.md: add three bullets right after the `fleet off` bullet (the last one of the command list), changing no existing line: (1) `--note FILE` is a file path, never inline text: `--help` says so, and a value naming no file exits 2 with the not-found line and its `--note takes the path of a notes file` tail (#1309); (2) `fleet on` holds the session's claim lock (`sessions/<sid>.fleet.lock` in the superlite home, the folder of `sessions/<sid>.fleet`) from picking the session folder until its fleet is saved on, so two runs turning fleet on at once never share a folder by accident, the second takes `<sid>-2`; a spawn whose worker record vanished prints the one `BLOCKED: fleet spawn: Wn has no record in <file> any more; ...` line, closes the pane, exit 3 (#1311); (3) a `../x` token counts as an outside path only when it exists; `/`, `~/` and `file://` tokens keep the existing-parent rule (#1322).

## Review Focus

- T1: concurrency of the claim (two threads, two sessions), the re-entry rule, Gone's text and type.
- T2: CLI text (help wrapping, the error tail), the BLOCKED line without traceback, outside_paths regressions.

## Self-review

Coverage: #1309 T2; #1311 T1 (claim, Gone) and T2 (spawn line, docs); #1322 T2. No placeholders; T2 consumes only T1's `Gone`; the edge is hard because T2's tests raise the real `Gone`.
