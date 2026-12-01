# B387: fleet placement keeps write workers off machines that cannot start the test command (#1265)

**Goal:** `fleet_placement.choose` places an implementer, fixer or package reviewer on a remote machine only where the project's test command can start; otherwise the worker stays local and stderr has a `placement:` line naming why.
**Architecture:** all in `fleet_placement.py`: a `"lock": false` check before scoring, and a cached `command -v` check run on the chosen remote through the existing Herdr script helpers (`fleet_remote_worker.run_script` / `script_result` / `close_script`); one docs/fleet.md bullet; one new test file.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** issue #1265 ("Expected. A write worker is placed only where the project's test command can start; otherwise it stays local with a `placement:` line naming why. Suggested fix. Keep write roles local when test-cmd.json sets `"lock": false` (run_tests.py:264 already reads it as "its test command runs on another machine"), and probe `command -v <first word>` on the remote with its room check before choosing it.")
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/fleet_placement.py, tests/scripts/test_fleet_placement_testcmd_1265.py (new), docs/fleet.md (one new bullet), this plan. Never edit any other file (other open batches own skills/subagent-driven-development/SKILL.md, skills/subagent-driven-development/fleet.md, findings.py, guard_tools.py, guard_judge.py and their tests). An existing test that breaks is reported, not edited, unless the task's Notes name it.
- Every code line in `skills/subagent-driven-development/scripts/*.py` carries the trailing `# O(...)` complexity comment the existing lines carry; stdlib only.
- `fleet_remote_worker` imports `fleet_placement` at module level: import `fleet_remote` and `fleet_remote_worker` inside the probe function only (lazy), never at the top.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b387-fleet-placement-test-command/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Today `choose` scores machines by room only, so a write worker lands on a host where `run_tests` fails with exit 127 when test-cmd.json's command is a local wrapper CLI.

Ruling: both of the issue's suggested checks apply, to the write roles only (`WRITE_ROLES = ("implementer", "fixer", "package-reviewer")`, the tuple fleet_remote_worker.py:40 uses); research and final-reviewer never run the test command and are placed as today (lead's ruling).
Ruling: the test-cmd.json placement reads is the one a remote worker gets: `<sd>/test-cmd.json` (fleet_remote_worker CONFIG_FILES), else `<project>/.superlite/test-cmd.json`; raw JSON, no testcmd resolution, since a null or missing `test` means the host's run_tests resolves its own built-in command (lead's ruling).
Ruling: `"lock": false` (only a literal false, as testcmd reads it) keeps every write worker local, before room is read, with no probe (lead's ruling, the issue's first suggestion).
Ruling: the probed words are the first word of the `test`, `test_file` and `setup` strings (setup also runs before every test run in a tree): shell words after leading `NAME=value` assignments; no probe for a start that is shell syntax, a relative path with a slash (the tree carries it), or an absolute path inside the project, the run folder or the superlite root (the remote copy maps those paths); a `**Tests:** cmd=` task override is not probed (lead's ruling).
Ruling: the probe runs only on a remote that already won on room, best first, and moves to the next candidate when one fails; it runs `command -v` for each word in one Herdr script in the host's plugin tree (`fr.plugin`, which spawn pushes anyway), under the pane shell's PATH, the closest match to a host worker's shell; output goes to `<plugin tree>/.superlite/probe/<12 hex>.out` and stays there (tiny; the plugin tree's prune removes it) (lead's ruling).
Ruling: answers are cached per machine in `<sd>/probe.json` for the same word list: found or missing for 1 hour, a failed probe (Herdr or tree error, no answer within 20 s, nonzero exit) for 10 minutes; a failed probe fails closed (that machine is skipped for write workers), as #1265 asks for placement only where the command is known to start (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  A["choose(sd, role, project)"] --> B{"write role and test-cmd.json lock is false?"}
  B -- yes --> L["None: stderr placement line, stays local"]
  B -- no --> C["room scoring: candidates best first"]
  C --> D{"write role and probe words?"}
  D -- no --> R["first candidate or None"]
  D -- yes --> E["probe(sd, label, words): probe.json cache or _probe_remote"]
  E -- all found --> R2["that label"]
  E -- missing or failed --> F["stderr skips line; next candidate"]
  F --> E
  F -- none left --> L
```

## File structure

- skills/subagent-driven-development/scripts/fleet_placement.py: the lock check, probe words, probe cache, remote probe and the candidate loop in `choose` (T1).
- tests/scripts/test_fleet_placement_testcmd_1265.py: T1's tests (new).
- docs/fleet.md: one bullet after the #1096 placement.json bullet (T1).

## Task graph

```mermaid
flowchart LR
  T1[test command placement]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 test command placement :t1, 0, 279s
```

critical path: T1 (4.6 min) · peak width 1 · predicted build 4.6 min · predicted total ≈ 13.1 min

## fleet_placement

**Probe entry:** `fleet_placement.choose(sd, "implementer", proj, now=1.0)` with the `env` fixture of tests/scripts/test_fleet_placement.py and a stubbed `fp._probe_remote`.

### T1 test command placement · Complexity 5 · Est. context 55k
**Owns:** skills/subagent-driven-development/scripts/fleet_placement.py, tests/scripts/test_fleet_placement_testcmd_1265.py, docs/fleet.md
**Components:** 2
**LOC owned:** 240
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 4 min (2 components, about 240 LOC, fast tests)
**Consumes:** none
**Produces:** fleet_placement.WRITE_ROLES: tuple · fleet_placement.test_cmd(sd, project) -> dict · fleet_placement.probe_words(sd, project) -> list[str] · fleet_placement.probe(sd, label, words, now=None) -> str · fleet_placement._probe_remote(label, words) -> list[str] · fleet_placement.LOCK_LINE: str · fleet_placement.PROBE_TTL: float · fleet_placement.PROBE_ERROR_TTL: float · fleet_placement.PROBE_S: int
  e.g. probe_words(sd, proj) with `{"test": "maxapp remote --timeout 40 'uv run pytest'"}` -> ["maxapp"]; probe(sd, "box", ["maxapp"], now=1.0) with `_probe_remote` returning ["maxapp"] -> "its test command cannot start there (command not found: maxapp)"
**Review Focus:** state: a cached answer is reused only for the same word list and inside its TTL; error-path: any exception in `_probe_remote` is a failed probe for that machine only (other candidates still tried, `choose` never raises); regression: no test-cmd.json, or no probe words, places exactly as before with no probe; research and final-reviewer ignore both checks
**Test code (tests):** tests/scripts/test_fleet_placement_testcmd_1265.py: `from test_fleet_placement import env, workers` (env fixture: sd = proj/.superlite, room `box` ready 12, local `host1` 12; `workers(env, None, None, None)` makes `box` win); stub `monkeypatch.setattr(fp, "_probe_remote", fake)` where `fake(label, words)` appends `(label, list(words))` to a list and returns a set answer.
- `test_lock_false_keeps_write_roles_local[implementer|fixer|package-reviewer]`: test-cmd.json `{"test": "maxapp remote x", "lock": false}`; `choose(...)` is None; stderr holds `fp.LOCK_LINE.format(role=role)`; the fake was never called.
- `test_lock_false_other_roles_still_placed[research|final-reviewer]`: same file; `choose(...) == "box"`; the fake was never called.
- `test_lock_true_or_missing_probes[True|None]`: `{"test": "maxapp x", "lock": True}` (and without the key), fake returns [] -> "box", calls == [("box", ["maxapp"])].
- `test_missing_command_skips_machine`: `{"test": "maxapp remote 'pytest'"}`, fake returns ["maxapp"]: implementer -> None; stderr holds `placement: implementer worker skips box: its test command cannot start there (command not found: maxapp) (#1265)`.
- `test_next_candidate_when_first_lacks_command`: FAKE_ROOM_JSON adds `{"name": "box2", "state": "ready", "room": 10}`, hc.machines returns box and box2 enabled; fake returns ["maxapp"] for box, [] for box2 -> "box2"; calls in order box, box2.
- `test_no_test_command_no_probe`: no test-cmd.json -> "box", no calls; `{"language": "python", "test": None}` -> "box", no calls.
- `test_probe_cached_for_ttl`: `probe(sd, "box", ["uv"], now=1.0)` and `now=100.0` call the fake once; `probe.json` == `{"box": {"words": ["uv"], "missing": [], "error": "", "at": 1.0}}`; `now=1.0 + fp.PROBE_TTL + 1` calls it again; a different word list `["uv", "make"]` at now=100.0 calls it again.
- `test_probe_error_fails_closed`: fake raises `RuntimeError("herdr down")`: `probe(...)` == `"the test command check failed there (herdr down)"`; choose for implementer -> None with stderr `placement: implementer worker skips box: the test command check failed there (herdr down) (#1265)`; the entry has `error` "herdr down"; at `now + fp.PROBE_ERROR_TTL + 1` the fake is called again.
- `test_probe_words[...]` (parametrized, test-cmd.json in sd -> expected): `{"test": "maxapp remote --timeout 40 'uv run pytest'"}` -> ["maxapp"]; `{"test": "FOO=1 BAR=2 uv run pytest", "test_file": "uv run pytest {files}"}` -> ["uv"]; `{"test": "make test", "test_file": "pytest {files}", "setup": "npm ci"}` -> ["make", "npm", "pytest"]; `{"test": "./scripts/test.sh"}` -> []; `{"test": "scripts/test.sh"}` -> []; `{"test": "~/bin/runner x"}` -> ["~/bin/runner"]; `{"test": "/opt/tools/runner x"}` -> ["/opt/tools/runner"]; `{"test": "(cd sub && make)"}` -> []; `{"test": "unterminated 'quote"}` -> ["unterminated"]; `{"test": ["pytest"]}` -> []; `{"test": ""}` -> [].
- `test_probe_words_skip_mapped_paths`: `{"test": f"{proj}/scripts/t.sh", "test_file": f"{superlite_root}/x/y.py"}` (superlite root = `Path(fp.__file__).resolve().parents[3]`) -> [].
- `test_test_cmd_prefers_run_folder`: run folder `tmp_path / "run"` (not under proj) with `{"test": "a"}`, proj/.superlite/test-cmd.json `{"test": "b"}`: `test_cmd(run, proj)["test"] == "a"`; with the run folder's file removed -> "b"; neither -> {}; a file holding `[1]` -> {}.
- `test_probe_remote_script_and_parse`: monkeypatch `fleet_remote.plugin` -> `"/h/.maxapp/trees/superlite/plugin/abc"`, `fleet_remote_worker.run_script(label, cwd, script, out, title)` records its args and returns "ws1", `script_result` returns `(0, "maxapp\n")`, `close_script` records calls: `fp._probe_remote("box", ["maxapp", "~/bin/runner"]) == ["maxapp"]`; script == `command -v maxapp >/dev/null 2>&1 || echo maxapp; command -v "$HOME"/bin/runner >/dev/null 2>&1 || echo '~/bin/runner'`; cwd == the plugin path; out matches `^/h/\.maxapp/trees/superlite/plugin/abc/\.superlite/probe/[0-9a-f]{12}\.out$`; title == "sl:probe"; close_script called once with ("box", "ws1").
- `test_probe_remote_timeout_and_exit`: `script_result` always None with `fp.PROBE_S = 0` -> `_probe_remote` raises, close_script still called once; `(3, "")` -> raises with `exit 3` in the message.
- `test_fleet_md_bullet`: docs/fleet.md (repo root `Path(__file__).resolve().parents[2]`) has one line holding `(#1265)`, `"lock": false` and `probe.json`.
**Steps:** 1 write the tests, 2 run: FAIL (`sl run_tests --fast tests/scripts/test_fleet_placement_testcmd_1265.py --task T1`), 3 implement as Notes say, 4 run: PASS, then also `tests/scripts/test_fleet_placement.py tests/scripts/test_fleet_placement_research_1111.py tests/scripts/test_fleet_placement_ignored_1177.py tests/scripts/test_fleet_placement_exclude_1096.py tests/scripts/test_fleet_placement_spawn.py tests/scripts/test_fleet_spawn_mcp_576.py --task T1`: PASS.
**Notes:**
- Constants beside the existing ones: `WRITE_ROLES`, `PROBE_KEYS = ("test", "test_file", "setup")`, `PROBE_TTL = 3600.0`, `PROBE_ERROR_TTL = 600.0`, `PROBE_S = 20`, `PROBE_POLL_S = 1.0`, `LOCK_LINE = 'placement: {role} worker stays local: test-cmd.json sets "lock": false, so its test command runs through another machine and may not start on a remote one (#1265)'`.
- `test_cmd`: `_json(Path(sd) / "test-cmd.json")` when that file exists, else `_json(Path(project) / ".superlite" / "test-cmd.json")`; a non-dict result is {} (`_json` may return a list: check `isinstance`).
- `probe_words`: per PROBE_KEYS value that is a non-empty str: words = `shlex.shlex(v, posix=True, punctuation_chars=True)` with `whitespace_split=True` listed, on ValueError `v.split()`; drop leading words matching `^[A-Za-z_][A-Za-z0-9_]*=`; take the first left; skip it unless it matches `^[\w.@%+~/-]+$`; skip a word holding `/` unless it starts with `/` or `~/`; skip an absolute word (`~/` expanded) equal to or below the resolved project, sd or superlite root (`Path(__file__).resolve().parents[3]`); return sorted distinct.
- `probe(sd, label, words, now)`: cache entry `_json(sd/"probe.json").get(label)` used when its `words` equals `words` and `0 <= now - at < (PROBE_ERROR_TTL if error else PROBE_TTL)`; else call `_probe_remote(label, words)` catching every Exception (`error = str(e) or type(e).__name__`), then write the entry under `_lock(sd)` as a read-modify-write of probe.json through `_write`; an OSError writing is ignored. Return "" when no error and nothing missing, `f"the test command check failed there ({error})"`, or `f"its test command cannot start there (command not found: {', '.join(missing)})"`.
- `_probe_remote`: lazy `import fleet_remote as fr` and `import fleet_remote_worker as rw`; `plugin = fr.plugin(label, rw.SUPERLITE_ROOT)`; out as in the test, the hex from `secrets.token_hex(6)`; script = `"; ".join(f"command -v {sh} >/dev/null 2>&1 || echo {shlex.quote(w)}")` where `sh` is `'"$HOME"/' + shlex.quote(w[2:])` for a `~/` word, else `shlex.quote(w)`; `ws = rw.run_script(label, plugin, script, out, "sl:probe")`; in try/finally (`rw.close_script(label, ws)`) poll `rw.script_result(label, out)` every PROBE_POLL_S until a result or `PROBE_S` seconds (monotonic), then raise `TimeoutError(f"no answer within {PROBE_S} s")`; a nonzero code raises `RuntimeError(f"exit {code}")`; return the words whose exact text is an output line.
- `choose`: after the `local_only` block and before `now = ...`: `if role in WRITE_ROLES:` read `cfg = test_cmd(sd, project)`; `cfg.get("lock") is False` prints LOCK_LINE to stderr and returns None; else `words = probe_words(sd, project)` (non-write roles: `words = []`). Replace the single `best` pick with a candidate list: every label that passes today's filters with `score > 0 and score > local score`, sorted by score descending, ties in room order (stable sort); for each, when `words`: `why = probe(sd, label, words, now)`; a non-empty why prints `placement: {role} worker skips {label}: {why} (#1265)` to stderr and continues; else return the label. None when none is left.
- Module docstring: one sentence after the #1177 one: a write worker stays local when test-cmd.json sets `"lock": false`, and a remote is chosen for it only after `command -v` finds the first word of test, test_file and setup there (cached in `<sd>/probe.json`) (#1265).
- docs/fleet.md: a new bullet right after the bullet ending `marks an excluded machine's row `(excluded)` (#1096).`: `- A write worker (implementer, fixer, package reviewer) stays here when test-cmd.json sets "lock": false (its test command runs through another machine); stderr says placement: <role> worker stays local: ... (#1265). Otherwise, before placing one on a remote that won on room, placement runs command -v there for the first word of test-cmd.json's test, test_file and setup (in a Herdr pane of the host's plugin tree; a relative path, or a path inside the project, the run folder or the plugin, is not checked), caches the answer in <sd>/probe.json (one hour; a failed check 10 minutes) and skips a machine that lacks a word or whose check failed with placement: <role> worker skips <label>: ... (#1265), trying the next one; research and final-reviewer workers are placed as before.` with the code spans written in backticks as the neighbouring bullets do.

## Review Focus

- fleet_placement (library): categories state, error-path, regression. Cases: T1's Review Focus; `choose` returns None, never raises, when `probe.json` is unreadable or not JSON (treated as no cache).

## Self-review

Coverage: #1265's lock:false rule, the `command -v` probe before choosing a remote, and the stays-local `placement:` line naming why are all T1. No placeholders. No edges. Measurable fields set.
