# B379: pt_review part 3 gets test-cmd.json env and setup (#1244); the packet shows long added lines whole (#1248)

**Goal:** (1) `pt_review contract --seam` part 3 runs a consumer's `**Tests:** cmd=` with the project test config's `env` and after its `setup`, as `run_tests --task` does, so a cmd= that needs them no longer reports a false seam mismatch. (2) The review packet shows an added diff line, and the changed span of a -/+ pair, whole up to 2000 chars, so the final reviewer reads every added character of a long doc line.
**Architecture:** `run_tests.py` gains two shared helpers, `project_spec(root)` (the resolved test config, `{}` when none) and `setup_marker(cwd)` (the once-per-run-directory setup marker), used by `task_cmd_spec` and `run_other` as today and by `pt_review.rerun_consumer_tests` on its cmd= path. `pt_review.clip_diff_lines` gets a second cap, `ADDED_CAP = 2000`, for lone `+` lines and for the changed span inside a -/+ pair; context lines and lone `-` lines keep the 400 cap.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** issue #1244 (Expected: "part 3 runs the `cmd=` with the same env, and after the same setup, as `run_tests --task`." Suggested fix: "build the spec with `run_tests.task_cmd_spec` (or a helper both share) and apply its env and setup in `rerun_consumer_tests`.") and issue #1248 (Expected: "the packet shows a changed line whole up to a much larger limit, or wraps it onto continuation lines, so the reviewer reads every added character." Suggested fix: "raise the cap for unpaired added lines (for example to 2000 chars) or wrap them inside the fence, and keep the cut mark only for lines longer than that.")
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/pt_review.py, skills/subagent-driven-development/scripts/run_tests.py, the test files each task owns, docs/tools.md (no open batch lists it). Never edit any other file; other batches own guard_judge.py, guard_lex.py, guard_tools.py, backlog_brief.py, finish.py, fleet_lead.py, findings.py, skills/subagent-driven-development/SKILL.md, AGENTS.md, CLAUDE.md, docs/release.md, release.py.
- `rerun_consumer_tests(root, consumer, timeout)` keeps its signature and `(list[Mismatch], list[str])` return; its owned-Python-test-file gate stays first; the bare-pytest fallback (no cmd=) stays byte-identical to today. `run_tests.task_cmd_spec` and `run_other` keep their behaviour. Every existing test in tests/scripts keeps passing, except the two pinned 400-char assertions T2 updates.
- Every code line in pt_review.py and run_tests.py keeps the repo's `# O(...)` complexity comment form (a trailing `| note` allowed).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b379-pt-review-env-and-long-lines/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

Ruling: part 3's cmd= env is `project_env(root)` without `SUPERLITE_FLEET_*` keys (as `run_tests.child_env` drops them, #219), then test-cmd.json `env` on top with `{junit}` replaced by the temp junit path, then `SUPERLITE_REAL=1` last, so the seam swap can never be turned off by config (lead's ruling).
Ruling: part 3 runs test-cmd.json `setup` (its `{junit}` replaced too) through `sh` in root with that env and the same `--timeout`, once per run directory: the marker is `run_tests.setup_marker(None)` when root is the current directory, else `run_tests.setup_marker(root)`, the two forms `run_other` uses at the project root and in a tree; the marker is written only after exit 0 (lead's ruling).
Ruling: a setup that exits non-zero or hangs is no seam mismatch: part 3 then skips with `part3 skipped: <Tn> test-cmd.json setup failed (exit N): <last output line>` or `part3 skipped: <Tn> test-cmd.json setup hung (> Ns)` and runs no test (lead's ruling).
Ruling: [scope] only the cmd= path gets env and setup; the bare-pytest fallback stays as today, since `run_tests`' built-in pytest runner also runs with neither (`run_task_tree`, `child_env()` only) and #1231 pinned the fallback (lead's ruling).
Ruling: env values, setup and cmd= take no `.superlite/` rewrite (`root_superlite`): part 3 runs in its root, where `.superlite/` is the project's own (lead's ruling).
Ruling: #1248 raises the cap, no wrapping: a lone `+` line up to `ADDED_CAP` (2000) chars is kept whole, a longer one keeps its first 2000 chars and today's ` [+N chars; read the file for the rest]` note; inside a -/+ pair the changed span is kept whole up to 2000 chars, a longer one keeps its first and last 1000 with `cut_mark`; context lines and lone `-` lines keep the 400-char head cut (lead's ruling).
Ruling: this plan and its progress and build-report files, and the new test files, lie outside the brief's file list; no open batch lists docs/plans or those tests (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  S["contract --seam Ta,Tb"] --> R["rerun_consumer_tests"]
  R -->|"cmd="| PS["run_tests.project_spec(root): env, setup"]
  PS --> SU{"setup and no marker?"}
  SU -->|"yes"| SH["sh setup, cwd root"]
  SH -->|"exit 0"| MK["write run_tests.setup_marker"]
  SH -->|"fail or hang"| SK["part3 skipped note"]
  SU -->|"no"| C["sh cmd=, env: project_env minus FLEET, config env, SUPERLITE_REAL=1"]
  MK --> C
  P["packet: changed_diffs"] --> CL["clip_diff_lines: + lines and pair spans to 2000, others 400"]
```

## File structure

- skills/subagent-driven-development/scripts/run_tests.py: new `project_spec`, `setup_marker`; `task_cmd_spec` and `run_other` call them (T1).
- skills/subagent-driven-development/scripts/pt_review.py: `rerun_consumer_tests` cmd= env and setup (T1); `ADDED_CAP`, `clip_diff_lines`, `_clip_pair` call (T2).
- tests/scripts/test_pt_review_part3_env_1244.py: part 3 env and setup tests (T1).
- tests/scripts/test_packet_long_added_lines_1248.py: long added line tests (T2).
- tests/scripts/test_packet_long_lines_914.py, tests/scripts/test_packet_cuts_fences_1118.py: the two pinned 400-char asserts move past 2000 (T2).
- docs/tools.md: the packet rows name the 2000-char cap (T2).

## Task graph

```mermaid
flowchart LR
  T1[part 3 env and setup]
  T2[packet keeps long added lines]
  %% taskgraph
  T1 --> T2
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 part 3 env and setup :t1, 0, 430s
  T2 packet keeps long added lines :t2, 430, 377s
```

critical path: T1 → T2 (13.4 min) · peak width 1 · predicted build 13.4 min · predicted total ≈ 25.9 min

Ruling: sequential - T1 and T2 both edit pt_review.py, so T2 waits for T1's commit (lead's ruling).

## pt_review part 3 (#1244)

**Probe entry:** none (one library function over subprocesses; covered by named tests through `pt_review.main(["contract", ...])`)

### T1 part 3 env and setup · Complexity 3 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, skills/subagent-driven-development/scripts/pt_review.py, tests/scripts/test_pt_review_part3_env_1244.py
**Components:** 2
**LOC owned:** 140
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Produces:** run_tests.project_spec(root: str | Path = ".") -> dict · run_tests.setup_marker(cwd: str | Path | None = None) -> Path
  e.g. project_spec(root) where root/.superlite/test-cmd.json is {"language": "sh", "test": "true", "env": {"B379_FLAG": "on"}, "setup": "touch ready"} -> a dict whose ["env"] == {"B379_FLAG": "on"} and ["setup"] == "touch ready"
  e.g. project_spec(root) where testcmd.resolve returns None or raises -> {}
  e.g. setup_marker("/x/tree") -> Path("/x/tree/.superlite-setup.done"); setup_marker(None) -> state.default_dir() / "setup.done"
**Review Focus:** error, file, state
**Steps:**
1. Write tests/scripts/test_pt_review_part3_env_1244.py (below); run it: the tests marked (red) FAIL on today's code (record the red summary line).
2. run_tests.py: add `project_spec(root=".")` (`testcmd.resolve(root, ())` inside try/except Exception, `or {}`) and `setup_marker(cwd=None)` (`Path(cwd) / ".superlite-setup.done" if cwd else state.default_dir() / "setup.done"`), next to `task_cmd_spec`. `task_cmd_spec` uses `base = project_spec(".")`; `run_other`'s `marker = ...` line uses `setup_marker(cwd)`. No other change in run_tests.py.
3. pt_review.py `rerun_consumer_tests`, cmd= path only (`own` truthy): import run_tests lazily inside the function (as `testcmd` is). Inside the existing TemporaryDirectory, with `junit = str(Path(tmp) / "junit.xml")`: `spec = run_tests.project_spec(root)`; `env = {k: v for k, v in project_env(root).items() if not k.startswith(run_tests.FLEET_PREFIX)}`; `env.update({k: str(v).replace("{junit}", junit) for k, v in (spec.get("env") or {}).items()})`; `env["SUPERLITE_REAL"] = "1"`. `setup = (spec.get("setup") or "").strip()`; `marker = run_tests.setup_marker(None if root.resolve() == Path.cwd().resolve() else root)`. When `setup` and not `marker.exists()`: run `pyrun.run_tree(setup.replace("{junit}", junit), shell=True, cwd=root, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)`; TimeoutExpired returns `[], [f"part3 skipped: {consumer.id} test-cmd.json setup hung (> {timeout:.0f}s)"]`; non-zero returns `[], [f"part3 skipped: {consumer.id} test-cmd.json setup failed (exit {rc}): {last}"]` (`last` = last non-blank line of stdout+stderr, stripped, else `no output`); exit 0 writes the marker (`mkdir(parents=True, exist_ok=True)`, text `"ok\n"`). Then run the cmd= with this `env` instead of `project_env(root, SUPERLITE_REAL="1")`. Keep the outer `except subprocess.TimeoutExpired` for the cmd= run; the setup's timeout is caught on its own.
4. Run the new file plus tests/scripts/test_pt_review.py and tests/scripts/test_run_tests*.py: PASS.
**Test code (tests):** new file tests/scripts/test_pt_review_part3_env_1244.py, self-contained (load pt_review as tests/scripts/test_pt_review.py does: `importlib.util.spec_from_file_location`, `sys.modules["pt_review"] = ...`; `from _fixtures import FIXTURES`; the `proj` fixture copies `FIXTURES / "review_basic"` to `tmp_path / "proj"`; copy `edit`, `contract(proj, *extra)` = `pt_review.main(["contract", "--plan", str(proj / "plan.md"), "--root", str(proj), *extra])`, `sub_consumer(proj, cmd, test)` and `sub_cmd()` from test_pt_review.py). Helper:
```python
def config(proj: Path, **cfg) -> None:
    (proj / ".superlite").mkdir(exist_ok=True)
    (proj / ".superlite" / "test-cmd.json").write_text(
        json.dumps({"language": "sh", "test": "true", **cfg}), encoding="utf-8")


ENV_TEST = textwrap.dedent('''\
    import os


    def test_sees_config_env():
        assert os.environ.get("B379_FLAG") == "on"
        assert os.environ.get("SUPERLITE_REAL") == "1"
''')
```
Named tests, each with its exact outcome (`proj` root differs from the cwd, so the marker is `proj / ".superlite-setup.done"`):
- `test_cmd_gets_config_env` (red): `config(proj, env={"B379_FLAG": "on"})`; `sub_consumer(proj, sub_cmd(), ENV_TEST)`; `contract(proj, "--seam", "T2,T3") == 0`; stdout has no "MISMATCH part3".
- `test_superlite_real_wins_over_config_env`: `config(proj, env={"B379_FLAG": "on", "SUPERLITE_REAL": "0"})`; same consumer; `contract(...) == 0`.
- `test_config_env_junit_placeholder_is_a_temp_path` (red): `config(proj, env={"B379_FLAG": "on", "B379_REPORT": "{junit}"})`; consumer test also asserts `os.environ["B379_REPORT"].endswith("junit.xml")` and that it does not start with the project root (pass `str(proj)` into the test text); `contract(...) == 0`.
- `test_fleet_env_is_not_passed`: `monkeypatch.setenv("SUPERLITE_FLEET_B379", "1")`; consumer test asserts `"SUPERLITE_FLEET_B379" not in os.environ`; `config(proj)`; `contract(...) == 0`.
- `test_setup_runs_once_before_cmd` (red): `config(proj, setup="echo ran >> setup.log")`; `sub_consumer(proj, "test -f setup.log && " + sub_cmd())`; `contract(...) == 0` twice; `(proj / "setup.log").read_text() == "ran\n"`; `(proj / ".superlite-setup.done").is_file()`.
- `test_setup_failure_is_a_skip_note` (red): `config(proj, setup="echo broke; exit 3")`; `sub_consumer(proj, sub_cmd())`; `log = proj / "seam.jsonl"`; `contract(proj, "--seam", "T2,T3", "--log", str(log)) == 0`; stdout has "note: part3 skipped: T3 test-cmd.json setup failed (exit 3): broke"; no "MISMATCH part3"; `not (proj / ".superlite-setup.done").exists()`.
- `test_setup_hang_is_a_skip_note` (red): `config(proj, setup="sleep 30")`; `sub_consumer(proj, sub_cmd())`; `contract(proj, "--seam", "T2,T3", "--timeout", "1") == 0`; stdout has "note: part3 skipped: T3 test-cmd.json setup hung (> 1s)".
- `test_marker_skips_setup`: `config(proj, setup="exit 9")`; `(proj / ".superlite-setup.done").write_text("ok\n")`; `sub_consumer(proj, sub_cmd())`; `contract(...) == 0`; no "setup failed" in stdout.
- `test_bare_pytest_fallback_ignores_config`: `config(proj, env={"B379_FLAG": "on"}, setup="exit 9")`; `(proj / "tests").mkdir()`; `tests/test_ui.py` = the `ENV_TEST` text with its `B379_FLAG` assert replaced by `assert "B379_FLAG" not in os.environ`; `contract(...) == 0`; no "setup failed" in stdout.
- `test_project_spec_and_setup_marker`: the three Produces examples, through `pt_review` importing `run_tests` (load run_tests from the scripts folder on sys.path); `project_spec` on an empty `tmp_path` has no "B379_FLAG" in `.get("env", {})` (a user-level config may exist, so assert no key, not `== {}`), and `monkeypatch.setattr(run_tests.testcmd, "resolve", raiser)` gives `{}`.
**Notes:** `config_source` may fall back to a user-level or the main checkout's test-cmd.json for a folder without one; the tests always write `proj/.superlite/test-cmd.json` except the empty-folder check. `language: "sh"` keeps resolve on the command path (`python: False`), whose dict carries `env` and `setup`.

## Review packet long lines (#1248)

**Probe entry:** none (pure function over diff lines; covered by named tests)

### T2 packet keeps long added lines · Complexity 2 (O-1) · Est. context 35k
**Owns:** skills/subagent-driven-development/scripts/pt_review.py, tests/scripts/test_packet_long_added_lines_1248.py, tests/scripts/test_packet_long_lines_914.py, tests/scripts/test_packet_cuts_fences_1118.py, docs/tools.md
**Components:** 1
**LOC owned:** 90
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Produces:** pt_review.ADDED_CAP: int = 2000 · pt_review.clip_diff_lines(lines: list[str], cap: int = 400, ctx: int = 120, added_cap: int = ADDED_CAP) -> list[str]
  e.g. clip_diff_lines(["+" + "y" * 559]) -> ["+" + "y" * 559] (the same object)
  e.g. clip_diff_lines(["+" + "y" * 3000]) -> ["+" + "y" * 1999 + " [+1001 chars; read the file for the rest]"]
  e.g. clip_diff_lines([" " + "c" * 559]) -> [" " + "c" * 399 + " [+160 chars; read the file for the rest]"]
**Review Focus:** numeric, file
**Steps:**
1. Write tests/scripts/test_packet_long_added_lines_1248.py (below); run it: the tests marked (red) FAIL on today's code (record the red summary line).
2. pt_review.py: add `ADDED_CAP = 2000` next to `cut_mark` with a `# O(1)` comment naming #1248. `clip_diff_lines` gains `added_cap: int = ADDED_CAP`; a -/+ pair (same trigger as today: either line over `cap`) calls `_clip_pair(ln, nxt, added_cap, ctx)`; a lone line starting with `+` (not a header) uses `added_cap` as its head cap; every other line keeps `cap`. `_clip_pair` is unchanged (its `cap` already keeps first `cap // 2` and last `cap - cap // 2` of an over-long span). Update the docstring.
3. Update the two pinned asserts: tests/scripts/test_packet_long_lines_914.py `test_lone_long_line_keeps_its_head` uses `"+" + "y" * 3000` and expects `"+" + "y" * 1999 + " [+1001 chars; read the file for the rest]"`; tests/scripts/test_packet_cuts_fences_1118.py `test_long_changed_span_keeps_head_and_tail_with_a_marker` uses `"A" * 1100` and `"B" * 1100` (and `C`/`D` for the new line) around the middle word and expects `"-" + head + "A" * 1000 + mark(210) + "B" * 1000 + tail + note` with note `" [line of 2310 chars, changed at col 51; read the file for the rest]"` (and the `+` side alike).
4. docs/tools.md: in the `pt_review packet` row (line 44) `diff lines over 400 chars show the changed span (read the file for the rest)` becomes `an added line up to 2000 chars shows whole and other diff lines over 400 chars show the changed span, a -/+ pair's changed span whole up to 2000 chars (read the file for the rest)`; in the `pt_review packet cuts and fences (#1118)` row (line 46) `inside a changed span over 400 chars (first and last 200 kept)` becomes `inside a changed span over 2000 chars (first and last 1000 kept)`. Keep each row one table line; run tests/scripts/test_docs_*.py.
5. Run the new file plus tests/scripts/test_packet*.py and tests/scripts/test_pt_review.py: PASS.
**Test code (tests):** new file tests/scripts/test_packet_long_added_lines_1248.py; import pt_review as test_packet_long_lines_914.py does; `mark(n)` as in test_packet_cuts_fences_1118.py. Named tests:
- `test_added_line_of_560_chars_is_whole` (red): `ln = "+" + "w" * 559`; `clip([ln]) == [ln]` and `clip([ln])[0] is ln`.
- `test_added_line_at_the_cap_is_whole` (red): `ln = "+" + "w" * 1999`; `clip([ln])[0] is ln`.
- `test_added_line_over_the_cap_keeps_2000` (red): `clip(["+" + "w" * 2000]) == ["+" + "w" * 1999 + " [+1 chars; read the file for the rest]"]`.
- `test_removed_and_context_lines_keep_400`: `clip(["-" + "r" * 559]) == ["-" + "r" * 399 + " [+160 chars; read the file for the rest]"]`; the same for `" " + "c" * 559`.
- `test_pair_span_of_610_is_whole` (red): `old = "-" + "h" * 50 + "A" * 300 + "OLD" + "B" * 307 + "t" * 50`, `new` the same with `C`, `NEW`, `D`; `a, b = clip([old, new])`; `"A" * 300 + "OLD" + "B" * 307 in a` and `"C" * 300 + "NEW" + "D" * 307 in b`; `mark(` text `chars cut` not in either.
- `test_pair_span_over_2000_keeps_first_and_last_1000`: span of 2500 (`"A" * 1245 + "OLD" + "B" * 1252` vs `C`/`NEW`/`D`, 50-char common head and tail); `b == "+" + "h" * 50 + "C" * 1000 + mark(500) + "D" * 1000 + "t" * 50 + " [line of 2600 chars, changed at col 51; read the file for the rest]"`.
- `test_lone_added_line_beside_a_pair`: `["-" + "o" * 500, "+" + "o" * 500 + "X", "+" + "z" * 900]`: the third output line is the third input object.
- `test_packet_shows_a_new_560_char_doc_line_whole` (red): git repo in `tmp_path` as `test_excerpts_use_clipped_lines` builds it (no `GIT_*` env); base commit holds `doc.md` = `"# t\n"`; then `doc.md` = `"# t\n" + "word " * 112 + "\n"`; `sec = pt_review.source_excerpts(tmp_path, base, ["doc.md"])`; `("+" + "word " * 112) in sec` and `"read the file for the rest" not in sec`.
**Notes:** `clip_diff_lines` returns lines within their cap as the same objects (#914); keep that for lone `+` lines up to 2000. The packet's size budget already cuts whole excerpts; no budget change.

## Review Focus

- pt_review part 3: error (setup exit, hang, marker), file (marker path root vs tree), state (marker only after exit 0; env order, SUPERLITE_REAL last, no SUPERLITE_FLEET_*).
- review packet: numeric (2000 and 400 caps, first and last 1000 of a span), file (docs rows one line each).

## Self-review

Coverage: #1244 Expected maps to T1 steps 2-3 and its tests; #1248 Expected maps to T2 steps 2-4 and its tests; no placeholders; T1 -> T2 only because both edit pt_review.py; LAYERS unit only (scripts, tests/scripts and one docs row pair).
