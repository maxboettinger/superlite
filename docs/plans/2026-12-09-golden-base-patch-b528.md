# Golden cases carry a base patch, so a path-dependent base test no longer turns a release red (#1681)

**Goal:** golden cases `typical` and `small` no longer fail on `test_zero_count_stop_names_command_exit_and_log` when the attempt's checkout path is long (mxn): a case can carry a `base_patch` that the sealed copy applies and commits on top of the base before the lead starts, and both cases carry the test half of the 92334dc1 (#1022) fix.
**Architecture:** a new optional case field `base_patch` (a git diff text). `golden_case.load` validates it and `private_text` scans it; `golden_case._passes` (verify) applies it after checkout. `golden_seal.seal` applies it with `git apply --index` and commits it on `main` before `_scrub`, then records the commit in `<clone>/.superlite/golden/base`; `golden_seal.sealed_base` reads it back. `golden._attempt` diffs the lead's saved patch against the sealed base and records `base_patch` (a 12-hex id) in each result row. The remote path needs no change: `golden_remote.attempt` pushes the whole case JSON and the host runs `golden.py attempt`, which calls the same `seal`.
**Tech stack:** Python 3.10+ stdlib, git, pytest (through `sl run_tests`).
**Spec:** this file, section Design; issue #1681.
**Detail:** contracts
**Coverage:** off
**Target-min:** 11
**Wave0:** none
**Max chars:** 30000

Global constraints:
- Every new or changed code line in `skills/subagent-driven-development/scripts/*.py` keeps the trailing `# O(...)` complexity comment the existing lines carry; `uv run ruff check` and `uv run ty check` stay clean on the changed files.
- New tests go in the new test file the task Owns; existing test files stay unchanged and green.
- Verify with `<abs sl> run_tests --fast <own test files> --task Tn`; never the whole suite.
- Standing note from main (sl backlog note): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b528-golden-cases-pin-a-base-whose-path/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

Ruling: a case patch, not a new base commit (because 92334dc1 landed after both cases' merge commits, so no later base exists without the merged task, and a synthetic base commit would need a pushed ref; the issue offers both) - cost if wrong: one optional case field.
Ruling: the patch carries only the test half of 92334dc1, with the literal cuts 300 and 200 (because the test file's blob 09157976 is identical at d78884f7, 5f1148d5, 176316a7 and 02e18282, so one patch applies at both bases and both merges, while run_tests.py differs at each and both bases already cut at 200 and 300, run_tests.py lines 901-926) - cost if wrong: none; the lead's task is untouched.
Ruling: baselines stay as they are; each result row of a patched case names `base_patch` (12 hex digits of its SHA-256), so a reader of `.superlite/golden-results.jsonl` can tell runs apart; `sl golden history` output is unchanged (the patch changes one test assertion, not the task) - cost if wrong: a later history split.
Ruling: the remote path is unchanged (golden_remote.py:264 pushes the whole case dict; golden.py:470-481 `_host_attempt` runs `_attempt` with `golden_seal` on the host) - cost if wrong: a red remote attempt, seen by the acceptance run C2.
Ruling: run_tests.py and tests/scripts/test_run_tests_no_result_trace.py stay unchanged: main already holds the 92334dc1 fix, and the B485 follow-up is already done (run_tests.py:597 `atomic_write` is a one-line wrapper on `jsonfile.write_atomic`, tested by test_run_tests_wait_missing_1593.py:84).
Ruling: `**Detail:** contracts` - cost if wrong: an implementer asks once.
LAYERS: unit

```mermaid
flowchart LR
  CJ["bench/golden/*/case.json base_patch"] --> L["golden_case.load + private_text"]
  L --> V["golden_case._passes: git apply at base and merge"]
  L --> S["golden_seal.seal: apply, commit on main, write .superlite/golden/base"]
  S --> SB["golden_seal.sealed_base"]
  SB --> A["golden._attempt: _save_patch against the sealed base, row base_patch id"]
  R["golden_remote.attempt: case JSON pushed whole"] --> H["host golden.py attempt"] --> S
```

## Design

Today `golden_seal.seal` checks out `case["base"]` (golden_seal.py:144) and the lead builds on it. At d78884f7 and 5f1148d5 the test `test_zero_count_stop_names_command_exit_and_log` compares the incident's `command` and `target` with the whole command, while run_tests cuts them at 300 and 200 characters. On mxn the case worktree's `.venv/bin/python3` is 102 characters, the command 209, so the test fails and the lead's last full suite is red, which fails the case (golden.py:86). The fix: the case carries the test fix as `base_patch`, which every place that builds a tree at the base applies: the sealed copy (local and remote) and `verify`. The lead's saved patch leaves it out because it is diffed against the sealed base. File list:

| File | Responsibility |
|---|---|
| skills/subagent-driven-development/scripts/golden_case.py | validate `base_patch`, scan it for private text, apply it in `_passes` |
| skills/subagent-driven-development/scripts/golden_seal.py | apply and commit `base_patch` in `seal`, record and read the sealed base |
| skills/subagent-driven-development/scripts/golden.py | lead patch against the sealed base, `base_patch` id in rows |
| bench/golden/typical/case.json, bench/golden/small/case.json | carry the patch |
| docs/release.md | document the field |

```mermaid
flowchart LR
  T1[golden_case base_patch]
  T2[golden_seal base_patch]
  T3[golden attempt sealed base]
  T4[case files and release doc]
  T5[sealed base before start, id on every row]
  T6[strict patch headers, apply proven at base]
  %% taskgraph
  T1 -->|hard| T4
  T2 -->|hard| T5
  T3 -->|hard| T5
  T1 -->|hard| T6
  T4 -->|hard| T6
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T2 golden_seal commits base_patch and re :t2, 0, 768s
  T5 the sealed base is read before the le :t5, 768, 799s
  section lane 2
  T1 golden_case validates scans and appli :t1, 0, 765s
  T4 typical and small carry the no-result :t4, 765, 794s
  T6 base patch headers are checked strict :t6, 1559, 755s
  section lane 3
  T3 golden attempt diffs against the seal :t3, 0, 760s
```

critical path: T1 → T4 → T6 (38.6 min) · peak width 3 · predicted build 38.6 min · predicted total ≈ 62.9 min (target ✗ 11.0)

## golden_case

**Probe entry:** none (git and file helpers taking dicts; the cases are named tests)

### T1 golden_case validates, scans and applies base_patch · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/golden_case.py, tests/scripts/test_golden_case_base_patch_1681.py
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Est. time:** 2.5 min
**Consumes:** golden_case._safe_path(p: object) -> bool (existing) · golden_case.PRIVATE (existing)
**Produces:** golden_case.load(case_dir: Path) -> dict[str, Any] (existing, extended: optional `base_patch`) · golden_case.private_text(case: dict[str, Any]) -> str | None (existing, extended) · golden_case.verify(root: Path, case: dict[str, Any]) -> dict[str, bool] (existing; `_passes` applies `base_patch`)
**Review Focus:** encoding, file: a `diff --git` path with `..` or a leading `/` is refused; a patch that does not apply names the sha
**Test code (contracts):** in tests/scripts/test_golden_case_base_patch_1681.py; reuse the repo-building pattern of tests/scripts/test_golden_case.py (a tiny git repo, `load` on a case dir written with json.dumps).
- `test_load_accepts_base_patch`: a valid case dir plus `"base_patch": "diff --git a/tests/x.py b/tests/x.py\n--- a/tests/x.py\n+++ b/tests/x.py\n@@ -1 +1 @@\n-a\n+b\n"` loads, and `load(...)["base_patch"]` equals that text.
- `test_load_refuses_bad_base_patch`: each of `7`, `""`, `"no diff here"`, `"diff --git a/../x b/../x\n"`, `"diff --git a//etc/x b//etc/x\n"` raises `CaseError` whose message holds `base_patch`.
- `test_private_text_scans_base_patch`: a case whose only private text is a home path inside `base_patch` (`/Users/someone/x`) gives the same non-None kind as the same text in an issue body.
- `test_verify_applies_base_patch`: repo with `flag.txt` = `old\n` at base; the merge commit adds `feat.py`; the hidden test asserts `Path("flag.txt").read_text() == "new\n"` and imports `feat`; `base_patch` changes `flag.txt` to `new\n`. `verify` gives `{"base_fails": True, "merge_passes": True}`; the same case without `base_patch` gives `merge_passes` False.
- `test_verify_refuses_a_patch_that_does_not_apply`: `base_patch` edits a file missing at base: `verify` raises `CaseError` whose message starts `base_patch does not apply at <base sha>`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** `load`: `base_patch` is optional (not in `REQUIRED`); when present it must be a non-empty str holding at least one line that starts `diff --git a/`, and every such line's two paths (after `a/` and `b/`) must pass `_safe_path`; the message names the file and `base_patch`. `private_text` adds `case.get("base_patch")` to its parts. `_passes`: after `git checkout -q <sha>` and before writing hidden tests, when `base_patch` is set, write it to a file in the temp folder (outside the clone) and run `git apply <file>` in the clone; a non-zero exit raises `CaseError(f"base_patch does not apply at {sha}: {out.strip()}")`.

## golden_seal

**Probe entry:** none (needs a git repo and a case dict)

### T2 golden_seal commits base_patch and records the sealed base · Complexity 4 (O-1) · Est. context 42k
**Owns:** skills/subagent-driven-development/scripts/golden_seal.py, tests/scripts/test_golden_seal_base_patch_1681.py
**Components:** 1
**LOC owned:** 120
**Tests:** fast
**Model:** sonnet
**Est. time:** 3 min
**Consumes:** golden_seal._git(clone: Path, *args: str) -> None (existing) · golden_seal._scrub(clone: Path) -> None (existing) · golden_seal.patch(wt: Path, base: str) -> str (existing)
**Produces:** golden_seal.seal(case: dict[str, Any], src: Path, work: Path) -> Path (existing, extended) · golden_seal.sealed_base(clone: Path, case: dict[str, Any]) -> str
e.g. sealed_base(clone_of_a_case_without_base_patch, {"base": "d78884f7e99f2f7b38aac1f82bc28fd9f06a6ccb"}) -> "d78884f7e99f2f7b38aac1f82bc28fd9f06a6ccb"
e.g. sealed_base(clone_of_a_case_with_base_patch, case) -> "<40-hex sha of the commit 'golden base patch', whose parent is case['base']>"
e.g. sealed_base(clone_whose_base_file_holds_junk, {"base": "abc"}) -> "abc"
**Review Focus:** state, file: no ref but `refs/heads/main` survives; the commit runs no hooks and no signing; a failed apply leaves no half-sealed copy in use
**Test code (contracts):** in tests/scripts/test_golden_seal_base_patch_1681.py; reuse the `repo` fixture shape, `case_for` and `git` helper of tests/scripts/test_golden_seal.py (copy them; do not import fixtures from it). Build `base_patch` in the test with `git diff` from a scratch clone, changing `a.txt` from `1` to `9`.
- `test_seal_applies_and_commits_base_patch`: `c = seal(case, src, work)`: `git rev-parse HEAD^` in `c` equals base, `a.txt` reads `9`, `git log -1 --format=%s` is `golden base patch`, `git diff --quiet HEAD` exits 0, `git for-each-ref --format=%(refname)` prints only `refs/heads/main`, and `sealed_base(c, case)` equals `git rev-parse HEAD`.
- `test_seal_without_base_patch_keeps_base`: HEAD equals base and `sealed_base(c, case) == base`.
- `test_patch_against_sealed_base_leaves_base_patch_out`: after a patched seal, write `b.txt` in `c`; `patch(c, sealed_base(c, case))` names `b.txt` and not `a.txt`; `patch(c, base)` names `a.txt`.
- `test_seal_refuses_a_base_patch_that_does_not_apply`: a patch for a missing file raises `RuntimeError` whose message starts `git apply`.
- `test_sealed_base_falls_back_on_a_bad_file`: `.superlite/golden/base` holding `junk` gives `case["base"]`; no file gives `case["base"]`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** in `seal`, right after `checkout -q -B main <base>` and before `remote remove`/`_scrub`: when `case.get("base_patch")`, write the text to a file under `<clone>/.git/`, run `git apply --index <file>`, remove the file, then commit with `-c user.name="superlite golden" -c user.email=golden@superlite.invalid -c commit.gpgsign=false -c core.hooksPath=/dev/null commit -q --no-verify -m "golden base patch"`. After the `.superlite/golden` folder exists, always write `git rev-parse HEAD` plus a newline to `<clone>/.superlite/golden/base`. `sealed_base` returns that file's stripped text when it is 40 lowercase hex digits, else `case["base"]`; it never raises (OSError gives `case["base"]`). Existing seal tests must stay green unchanged.

## golden

**Probe entry:** none (an attempt needs a seal module)

### T3 golden attempt diffs against the sealed base and names the base patch · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/golden.py, tests/scripts/test_golden_attempt_base_patch_1681.py
**Components:** 1
**LOC owned:** 90
**Tests:** fast
**Model:** sonnet
**Est. time:** 2.5 min
**Consumes:** golden_seal.sealed_base(clone: Path, case: dict[str, Any]) -> str (T2) · golden._save_patch(seal: ModuleType, case: dict[str, Any], wt: str | Path | None, out_dir: str | Path | None, n: int) -> str (existing)
**Produces:** golden.base_patch_id(case: dict[str, Any]) -> str | None
e.g. base_patch_id({"base_patch": "abc"}) -> "ba7816bf8f01"
e.g. base_patch_id({}) -> None
e.g. base_patch_id({"base_patch": ""}) -> None
**Review Focus:** state: a fake seal module without `sealed_base` keeps today's behaviour
**Test code (contracts):** in tests/scripts/test_golden_attempt_base_patch_1681.py; build the fake seal module the way tests/scripts/test_golden.py does for `_attempt` (a `types.ModuleType` with `seal`, `start`, `wait`, `worktree`, `row`, `patch`, ...), its `sealed_base` returning `"f" * 40` (the T2 contract's value shape) and its `patch(wt, base)` recording `base`.
- `test_base_patch_id`: the three examples above.
- `test_attempt_saves_patch_against_sealed_base`: a done attempt of a case with `base_patch` calls `patch` with `"f" * 40`, and the result holds `"base_patch": base_patch_id(case)`.
- `test_attempt_without_sealed_base_uses_case_base`: a fake seal without `sealed_base` calls `patch` with `case["base"]`; a case without `base_patch` gives a result without the `base_patch` key.
- `test_not_started_attempt_names_base_patch`: `start` returns `{"ok": False, "out": "x"}`: the result still holds `"base_patch"` for a patched case.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** `base_patch_id` is `hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]` for a non-empty str, else None. In `_attempt` the `_save_patch` call (golden.py:318) gets `{**case, "base": fn(clone, case)}` when `getattr(seal, "sealed_base", None)` is callable, else `case`. Add `res["base_patch"]` once, where both branches' `res` exist and before the row is returned, only when the id is not None. Do not change `_history`, `score` or `golden_remote.py`.

## Case files

**Probe entry:** none (data and docs)

### T4 typical and small carry the no-result test fix · Complexity 2 (O-1) · Est. context 30k
**Owns:** bench/golden/typical/case.json, bench/golden/small/case.json, docs/release.md, tests/scripts/test_golden_cases_base_patch_1681.py
**Components:** 2
**LOC owned:** 70
**Tests:** fast
**Model:** sonnet
**Est. time:** 2.5 min
**Consumes:** golden_case.load(case_dir: Path) -> dict[str, Any] (T1) · golden_case.verify(root: Path, case: dict[str, Any]) -> dict[str, bool] (T1)
**Produces:** none (case data, a doc line and a test)
**Review Focus:** file: the patch applies at each case's base and merge; the lead's task (issues, hidden tests, baseline) is byte-identical
**Test code (contracts):** in tests/scripts/test_golden_cases_base_patch_1681.py:
- `test_cases_carry_the_no_result_fix`: for `typical` and `small`, `golden_case.load(ROOT / "bench/golden" / id)["base_patch"]` names exactly one path in its `diff --git` lines, `tests/scripts/test_run_tests_no_result_trace.py`, and holds the lines `+    assert inc["command"] == cmd[:300]` and ``+    assert inc["target"] == f"no test count; exit 0 from `{cmd[:200]}`; log {log}"``.
- `test_base_patch_applies_at_base_and_merge`: for each case and each of its `base` and `merge`: skip that sha when `git cat-file -e <sha>^{commit}` fails (a shallow clone); else `git read-tree <sha>` into a temporary `GIT_INDEX_FILE` and `git apply --cached --check` of the text exits 0.
- `test_release_doc_names_base_patch`: the `## Golden cases` section of docs/release.md holds `` `base_patch` `` and `#1681`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 write the field and the doc line, 4 run: PASS, 5 `<abs sl> golden_case verify typical` and `<abs sl> golden_case verify small` both print `base_fails=True` and `merge_passes=True` (report the two lines; a missing base commit on the worker's machine: report it, do not fetch)
**Notes:** write each case.json with `json.dumps(d, indent=2, ensure_ascii=False) + "\n"` (both files round-trip byte-identically today), with `"base_patch"` inserted right after `"merge"` and every other key and value unchanged. The value is exactly this text (first line a description `git apply` skips, then the diff; it ends with a newline; the two last context lines are one space each and keep it, which `test_base_patch_applies_at_base_and_merge` checks):
```text
Carries the test half of 92334dc1 (#1022) into this base: test_zero_count_stop_names_command_exit_and_log compares the command cut at 300 and 200 characters, so a long checkout path no longer fails it (#1681).
diff --git a/tests/scripts/test_run_tests_no_result_trace.py b/tests/scripts/test_run_tests_no_result_trace.py
index 0915797..7c76bf1 100644
--- a/tests/scripts/test_run_tests_no_result_trace.py
+++ b/tests/scripts/test_run_tests_no_result_trace.py
@@ -39,12 +39,12 @@ def test_zero_count_stop_names_command_exit_and_log(tmp_path):
     assert cp.returncode == 1, cp.both
     (inc,) = incidents(tmp_path)
     assert inc["exit"] == 0
-    assert inc["command"] == cmd
+    assert inc["command"] == cmd[:300]
     log = inc["log"]
     assert os.path.isfile(log) and os.path.dirname(log).endswith(".superlite")
     text = open(log, encoding="utf-8").read()
     assert "command: " in text and "exit: 0" in text and "nothing here" in text
-    assert inc["target"] == f"no test count; exit 0 from `{cmd}`; log {log}"
+    assert inc["target"] == f"no test count; exit 0 from `{cmd[:200]}`; log {log}"
     assert f"run_tests: no-result log {log}" in cp.err
 
 
```
docs/release.md, `## Golden cases`, a new bullet after `- Check: ...`: "- Base patch: an optional `base_patch` (a git diff) fixes the base without changing the task. The sealed copy applies and commits it on top of the base before the lead starts, `verify` applies it at the base and the merge, the lead's saved patch leaves it out, and each result row names it as `base_patch` (12 hex digits of its SHA-256). `typical` and `small` carry the 92334dc1 fix of a test that failed on a long checkout path (#1681)."

## Plan pass follow-ups

Ruling: astra and sol (plan-1) found the gaps T5 and T6 fix; T1 to T4 are committed and frozen, so these are follow-up tasks.

### T5 the sealed base is read before the lead starts and every row names the base patch · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/golden.py, skills/subagent-driven-development/scripts/golden_seal.py, tests/scripts/test_golden_attempt_base_patch_1681.py, tests/scripts/test_golden_seal_base_patch_1681.py
**Components:** 2
**LOC owned:** 90
**Tests:** fast
**Model:** sonnet
**Est. time:** 3 min
**Consumes:** golden_seal.sealed_base(clone: Path, case: dict[str, Any]) -> str (T2) · golden.base_patch_id(case: dict[str, Any]) -> str | None (T3) · golden_remote.attempt (existing) · golden_remote._not_run (existing)
**Produces:** golden._case(case: dict[str, Any], src: Path, work: Path, rerun: bool, timeout_s: int, seal: ModuleType, plugin: str, out_dir: str | Path | None = None, earlier: list[float] | None = None, machine: str | None = None) -> list[dict[str, Any]] (existing, extended)
**Review Focus:** state: a remote row built by `golden_remote._not_run` names the base patch; the lead cannot change the base the saved patch is diffed against
**Test code (contracts):**
- `test_attempt_reads_sealed_base_before_start` (attempt file): a fake seal records call order; `sealed_base` is called before `start`, and `patch` gets its value.
- `test_case_rows_name_base_patch_local_and_remote` (attempt file): `golden._case` for a patched case gives rows with `"base_patch": base_patch_id(case)`, once with a fake local seal and once with `machine="m"` and `golden_remote.attempt` monkeypatched to return `golden_remote._not_run(case, 1, "m", "down", "p")`; an unpatched case's rows have no `base_patch` key.
- `test_not_started_attempt_names_base_patch` moves to `_case`: a refused start still gives a row with `base_patch`.
- `test_seal_ignores_global_hooks_and_signing` (seal file): `GIT_CONFIG_GLOBAL` names a file setting `commit.gpgsign=true`, `user.signingkey=none` and `core.hooksPath=<dir>` whose executable `pre-commit` and `commit-msg` hooks touch a marker and exit 1; a patched `seal` succeeds, the marker does not exist, and `git log -1 --format=%G?` prints `N`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** in `_attempt`, read the sealed base right after `seal.seal` (before `seal.start`) and keep it in a local for `_save_patch`; drop the `base_patch` row key from `_attempt` and set it in `_case` on every row it collects, local or remote. In `golden_seal._commit_base_patch` write the patch file with `newline="\n"` (Windows text mode would write CRLF and break `git apply`). Run the existing `tests/scripts/test_golden.py` and `tests/scripts/test_golden_seal.py` too.

### T6 base patch headers are checked strictly and verify proves the patch at the base · Complexity 2 (O-1) · Est. context 36k
**Owns:** skills/subagent-driven-development/scripts/golden_case.py, tests/scripts/test_golden_case_base_patch_1681.py, tests/scripts/test_golden_cases_base_patch_1681.py
**Components:** 1
**LOC owned:** 70
**Tests:** fast
**Model:** sonnet
**Est. time:** 2.5 min
**Consumes:** golden_case._check_patch(f: Path, patch: object) -> None (existing) · golden_case._passes(root: Path, sha: str, case: dict[str, Any]) -> bool (existing)
**Produces:** golden_case.load(case_dir: Path) -> dict[str, Any] (existing, stricter `base_patch` check)
**Review Focus:** encoding, file: quoted, renamed and mixed `diff --git` headers are refused at load
**Test code (contracts):**
- `test_load_refuses_mixed_quoted_and_renamed_headers` (case file): a valid first section followed by `diff --git "a/../x" "b/../x"`, a patch whose only header is quoted, and `diff --git a/x.py b/y.py` each raise `CaseError` holding `base_patch`; `diff --git a/dir with space/x.py b/dir with space/x.py` loads.
- `test_passes_applies_the_patch_at_the_base` (case file): with a hidden test that asserts only `flag.txt` reads `new\n`, `_passes(root, base, case)` is True with `base_patch` and False without it.
- `test_base_patch_applies_at_base_and_merge` (cases file) skips a missing commit only when `git rev-parse --is-shallow-repository` prints `true`; in a full clone a missing commit fails the test.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** `_check_patch`: every line that starts with `diff --git ` must be `diff --git a/<p> b/<p>` with the same unquoted path twice (split the rest after `a/` at its middle: the two halves around ` b/` have equal length) and `_safe_path(<p>)` true; any other such line raises `CaseError(f"{f}: base_patch path unsafe: {ln}")`. At least one header is still required.

## Review Focus

- golden_case, golden_seal, golden: library / file I/O over git; categories file, encoding, state. Risks: a `diff --git` path escaping the clone; a seal commit that runs the machine's global hooks or signing; a lead patch that still holds the base patch; a fake seal module without `sealed_base`.

## Running-app checks

- C1: the patched base test on mxn; reach: a checker on mxn makes a detached worktree of d78884f7 under a folder whose path makes `<tree>/.venv/bin/python3` at least 102 characters, creates that venv with pytest, runs `.venv/bin/python3 -m pytest tests/scripts/test_run_tests_no_result_trace.py -q` before and after `git apply` of the typical case's `base_patch`, then the same for 5f1148d5 with the small case's; see: before 1 failed, after 0 failed, both bases.
- C2: golden runs on mxn; reach: the checker runs `<abs sl> golden run --ids typical,small --no-rerun` from its tree on mxn; see: both cases print PASS with a green last full suite, and no lead edited tests/scripts/test_run_tests_no_result_trace.py (the saved patches under `.superlite/golden/` do not name it).
