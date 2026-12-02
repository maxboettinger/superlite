# B411: docs/tools.md and backlog docs state #1323, #1295, #1319 and #1291 as shipped (#1343, #1344)

**Goal:** four docs/tools.md rows (`commit_task`, `autocommit`, `pt_review`, `backlog_ship`) and the backlog lead and main rules (backlog.md ship step 3, backlog-main.md step 6) describe the shipped behaviour of #1323, #1295, #1319 and #1291.
**Architecture:** doc text only, plus two new pin test files; no script changes.
**Tech stack:** Markdown, Python 3 pytest via `sl run_tests`.
**Spec:** issues #1343 and #1344 (Expected: "each row states the shipped behavior"; "all three name the stop, its exit code and what main or the lead does next").
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: docs/tools.md, skills/subagent-driven-development/backlog.md, skills/subagent-driven-development/backlog-main.md, plus the new tests/scripts/test_docs_b411_tools.py and tests/scripts/test_docs_b411_backlog.py. Never edit skills/subagent-driven-development/scripts/backlog_ship.py or tests/scripts/test_backlog_ship_stuck_1291.py (batch B410 holds them).
- Every docs/tools.md row stays one line with exactly one ` | ` inside and the closing ` |`; no row end changes (test_docs_b67_tools.py and test_docs_b72_tools.py pin the ends of the commit_task, autocommit and pt_review rows).
- No sentence listed in tests/scripts/fixtures/rules_684/backlog.txt changes; new backlog text is whole new sentences.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b411-tools-and-backlog-docs-sync/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Each issue's facts were checked against the code (commit_task.py:1316, autocommit.py:397-402 and 697-712, pt_review.py:107-109 and 470-484, backlog_ship.py:484-497, 598-607 and 388-395). Each new clause goes mid-row, next to the sentence it extends: the commit_task quote is replaced in place, the autocommit clause extends "`clean` deletes them", the pt_review clause closes the declaration-check parenthesis, and the backlog_ship clause follows the healthy-wait clause.

Ruling: the lead's next step after a stuck stop is "run no `release` and no rerun yourself; end with `Status: BLOCKED` plus that line": merge already parked the batch and released the lock, a lead cannot run `gh run rerun` (auto mode denies outside writes), and wait stores the Status text as the park reason, so main sees the check and its rerun command (lead's ruling).
Ruling: main's step 6 says `backlog start B` cannot help a stuck stop (step 6's existing CONFLICT/RED sentence sends main to `backlog start B`, which fits a conflict or a red check, not a stuck one) (lead's ruling).
Ruling: adjacent fix: the commit_task row also says an adapter-only probe-files line carries no hint (B405 kept it without one; the row did not say so) (lead's ruling).
Ruling: the new pins go into two new test files, one per task, each also checking that the quoted messages still sit in the script that prints them; tests/scripts/fixtures/rules_684/backlog.txt stays unchanged since no pinned sentence changes (lead's ruling).
Ruling: main's own `merge --from-main` stuck line (`... parked: run sl backlog ship B merge --from-main again`) is described in words, not quoted, so tests/scripts/test_doc_contract.py never reads `again` as an argument (lead's ruling).
LAYERS: unit, headless

## Main diagram

```mermaid
flowchart LR
  I1323["#1323 probe hint"] --> CT["tools.md commit_task row"]
  I1295["#1295 run id, scoped clean"] --> AC["tools.md autocommit row"]
  I1319["#1319 keyword spans"] --> PT["tools.md pt_review row"]
  I1291["#1291 stuck check"] --> BS["tools.md backlog_ship row"]
  I1291 --> L3["backlog.md ship step 3"]
  I1291 --> M6["backlog-main.md step 6"]
  CT & AC & PT & BS --> P1["test_docs_b411_tools.py"]
  L3 & M6 --> P2["test_docs_b411_backlog.py"]
```

## File structure

- docs/tools.md: four mid-row clauses (T1).
- tests/scripts/test_docs_b411_tools.py: pins of the four clauses plus their source checks (T1).
- skills/subagent-driven-development/backlog.md: one stuck-stop passage in ship step 3 (T2).
- skills/subagent-driven-development/backlog-main.md: two stuck-stop sentences in step 6 (T2).
- tests/scripts/test_docs_b411_backlog.py: pins of the backlog passages plus their source check (T2).

## Task graph

```mermaid
flowchart LR
  T1[tools rows and pins]
  T2[backlog rules and pins]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 tools rows and pins :t1, 0, 370s
  section lane 2
  T2 backlog rules and pins :t2, 0, 366s
```

critical path: T1 (6.2 min) · peak width 2 · predicted build 6.2 min · predicted total ≈ 18.7 min

## Docs

### T1 tools rows and pins · Complexity 2 (O-1) · Est. context 30k
**Owns:** docs/tools.md, tests/scripts/test_docs_b411_tools.py
**Components:** 1
**LOC owned:** 70
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 2 min (1 component, about 70 LOC, fast tests)
**Consumes:** none
**Produces:** none
**Review Focus:** `test_commit_task_probe_hint_1323`, `test_autocommit_run_id_and_scoped_clean_1295`, `test_pt_review_keyword_spans_1319`, `test_backlog_ship_stuck_stop_1291`: each row holds its new clause at the named place and the quoted message is in the script
**Test code (verbatim):** new file tests/scripts/test_docs_b411_tools.py:
```python
"""B411 pins: docs/tools.md rows state #1323, #1295, #1319 and #1291 as shipped (#1343, #1344)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "subagent-driven-development" / "scripts"


def row(name: str) -> str:
    rows = [r for r in (ROOT / "docs" / "tools.md").read_text(encoding="utf-8").splitlines()
            if r.startswith(f"| `{name}` |")]
    assert len(rows) == 1, name
    assert rows[0].count(" | ") == 1 and rows[0].endswith(" |"), name
    return rows[0]


def src(name: str) -> str:
    return (SCRIPTS / name).read_text(encoding="utf-8")


def test_commit_task_probe_hint_1323():
    r = row("commit_task")
    assert "a false positive: sl probe_run" not in r
    assert ("`Tn: probe files committed: F ... (a background probe_run wrote them; only if ruled no defect: "
            "sl probe_run --dismiss ID --plan P; a test for a fixed defect stays)`") in r
    assert "without a `test_probe_*.py` file among F the line ends `(a background probe_run wrote them)` (#1323)" in r
    code = src("commit_task.py")
    assert "; only if ruled no defect: sl probe_run --dismiss " in code
    assert "; a test for a fixed defect stays" in code and "(a background probe_run wrote them{hint})" in code


def test_autocommit_run_id_and_scoped_clean_1295():
    r = row("autocommit")
    assert ("a run id reads `<plan stem>-<YYYYMMDD>-<8 hex>` (stem `run` without a plan), the hex a sha1 of the "
            "checkout root and the plan path, so checkouts never share refs") in r
    assert ("`clean`, also run at the end of `apply`, deletes only the refs below its own run "
            "(`refs/superlite/<run>/`) whose SHA `.superlite/checkpoints.json` records "
            "(`git update-ref -d <ref> <sha>`, guarded by that old value)") in r
    assert "without a state file it deletes no ref" in r
    assert r.index("there is no `--no-verify`") < r.index("(#1295)") < r.index("is a usage error (exit 2)")
    code = src("autocommit.py")
    assert "hexdigest()[:8]" in code and 'git("update-ref", "-d", r, sha, check=False)' in code
    assert 'stem = Path(plan).stem if plan else "run"' in code


def test_pt_review_keyword_spans_1319():
    r = row("pt_review")
    assert ("a span made only of modifiers and declaration keywords (`async let`, `static func`, `case let`, "
            "`export default`) declares no name") in r
    assert ("nor do `throws`, `rethrows`, `readonly` and `suspend` after a keyword prefix when they end the span "
            "or only `->` follows (`async throws -> Data`, `public readonly`)") in r
    assert "keeps its name (`func open()`, `var type: String`, `func suspend()`) (#1319))." in r
    assert r.index("a comparison) declare nothing") < r.index("(#1319)") < r.index("The packet diffs")
    assert 'NON_NAME_WORDS = frozenset({"throws", "rethrows", "readonly", "suspend"})' in src("pt_review.py")


def test_backlog_ship_stuck_stop_1291():
    r = row("backlog_ship")
    assert ("a check run with a conclusion but a status other than `COMPLETED` is stuck and wins over the healthy "
            "wait (#1291): after a `maxapp ship` timeout on an open PR, `merge` and `merge --from-main` stop with "
            "exit 3 `BLOCKED: PR #N stuck check: <name> (status S, conclusion C); rerun: gh run rerun <id> -R <repo>`") in r
    assert "park the batch and release the ship lock, and count neither as a run nor as a wait" in r
    assert "`lock released, B parked: main runs the rerun, then sl backlog ship B merge --from-main`" in r
    assert r.index("is a healthy wait (exit 4") < r.index("(#1291)") < r.index("`merge` closes the tracker side")
    code = src("backlog_ship.py")
    for s in ("stuck check", "(status {status}, conclusion {conclusion})", "; rerun: ", "gh run rerun ",
              " on GitHub", " at {url}", "PR #{n} {stuck}",
              "lock released, {bid} parked: main runs the rerun, then sl backlog ship {bid} merge --from-main",
              "run sl backlog ship {bid} merge --from-main again"):
        assert s in code, s
```
**Steps:** 1 write the test file, 2 run it: FAIL, 3 make the four edits, 4 run it and the pin tests below: PASS
**Notes:** exact edits in docs/tools.md, each OLD text occurs once; replace OLD with NEW and change nothing else.
- E1 (`commit_task` row). OLD: ``a false positive: sl probe_run --dismiss ID --plan P)`. A checkpointed`` NEW: ``only if ruled no defect: sl probe_run --dismiss ID --plan P; a test for a fixed defect stays)`; without a `test_probe_*.py` file among F the line ends `(a background probe_run wrote them)` (#1323). A checkpointed``
- E2 (`autocommit` row). OLD: ``; `clean` deletes them; `trailers`` NEW: ``; `clean` deletes them: a run id reads `<plan stem>-<YYYYMMDD>-<8 hex>` (stem `run` without a plan), the hex a sha1 of the checkout root and the plan path, so checkouts never share refs; `clean`, also run at the end of `apply`, deletes only the refs below its own run (`refs/superlite/<run>/`) whose SHA `.superlite/checkpoints.json` records (`git update-ref -d <ref> <sha>`, guarded by that old value), so without a state file it deletes no ref, and refs no state records (`refs/superlite/golden/`, `refs/superlite/remote/`, a replaced state's) stay (#1295); `trailers``
- E3 (`pt_review` row). OLD: ``a comparison) declare nothing). The packet diffs`` NEW: ``a comparison) declare nothing; a span made only of modifiers and declaration keywords (`async let`, `static func`, `case let`, `export default`) declares no name, nor do `throws`, `rethrows`, `readonly` and `suspend` after a keyword prefix when they end the span or only `->` follows (`async throws -> Data`, `public readonly`), while a keyword-named symbol with a tail keeps its name (`func open()`, `var type: String`, `func suspend()`) (#1319)). The packet diffs``
- E4 (`backlog_ship` row). OLD: ``not counted toward the 5 runs); `merge` closes`` NEW: ``not counted toward the 5 runs); a check run with a conclusion but a status other than `COMPLETED` is stuck and wins over the healthy wait (#1291): after a `maxapp ship` timeout on an open PR, `merge` and `merge --from-main` stop with exit 3 `BLOCKED: PR #N stuck check: <name> (status S, conclusion C); rerun: gh run rerun <id> -R <repo>` (several: `stuck checks: ...`, one rerun per Actions run; a check with no Actions run id: `<name> at <url>` or `<name> on GitHub`), park the batch and release the ship lock, and count neither as a run nor as a wait; the lead's line ends `lock released, B parked: main runs the rerun, then sl backlog ship B merge --from-main`, and main's own stop tells it to run `merge --from-main` again once the check is rerun; `merge` closes``
- Verify: `<abs sl> run_tests --fast tests/scripts/test_docs_b411_tools.py tests/scripts/test_docs_b67_tools.py tests/scripts/test_docs_b72_tools.py tests/scripts/test_docs_b95_tools.py tests/scripts/test_docs_709_hooks.py tests/scripts/test_docs_607_tools_backlog.py tests/scripts/test_doc_contract.py --task T1 --background`, then its `wait:` line; then `<abs sl> run_tests --affected --files docs/tools.md --task T1 --background` and its `wait:` line.

### T2 backlog rules and pins · Complexity 2 (O-1) · Est. context 28k
**Owns:** skills/subagent-driven-development/backlog.md, skills/subagent-driven-development/backlog-main.md, tests/scripts/test_docs_b411_backlog.py
**Components:** 1
**LOC owned:** 45
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 2 min (1 component, about 45 LOC, fast tests)
**Consumes:** none
**Produces:** none
**Review Focus:** `test_lead_ship_step3_names_stuck_stop`, `test_main_step6_names_stuck_stop`, `test_stuck_texts_match_backlog_ship`: each passage sits at its place, rules_684 sentences intact
**Test code (verbatim):** new file tests/scripts/test_docs_b411_backlog.py:
```python
"""B411 pins: the lead's ship step 3 and main's step 6 name the #1291 stuck-check stop (#1344)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SDD = ROOT / "skills" / "subagent-driven-development"


def _line(name: str, head: str) -> str:
    hits = [x.strip() for x in (SDD / name).read_text(encoding="utf-8").splitlines() if x.strip().startswith(head)]
    assert len(hits) == 1, (name, head, len(hits))
    return hits[0]


def test_lead_ship_step3_names_stuck_stop():
    s = _line("backlog.md", "3. `merge [--title T] [--body-file F]`")
    assert ("exit 3 `BLOCKED: PR #N stuck check: ...; lock released, B parked: main runs the rerun, then sl backlog "
            "ship B merge --from-main` is a stuck check (a check run with a conclusion whose status never reaches "
            "COMPLETED, #1291)") in s
    assert "merge already parked the batch and released the lock, so run no `release` and no rerun yourself" in s
    assert "end with `Status: BLOCKED` plus that line, and main reruns the check and ships the batch with `merge --from-main`." in s
    assert s.index("exit 6 is RED") < s.index("exit 3 `BLOCKED: PR #N stuck check") < s.index("A denied merge")


def test_main_step6_names_stuck_stop():
    s = _line("backlog-main.md", "6. A batch whose lead could not merge")
    assert ("A check run with a conclusion whose status is not COMPLETED is stuck and never finishes (#1291): after a "
            "`maxapp ship` timeout on an open PR, the lead's `merge` and main's `merge --from-main` stop with exit 3 "
            "`BLOCKED: PR #N stuck check: <name> (status S, conclusion C); rerun: gh run rerun <id> -R <repo>`") in s
    assert "park the batch and release the ship lock, counting neither as a run nor as a wait." in s
    assert ('Main runs the named rerun (a check with no run id: rerun it from its page), then '
            '`"$SL" backlog ship B merge --from-main`; `"$SL" backlog start B` cannot help, since a lead cannot '
            'rerun a check.') in s
    assert (s.index("is a healthy wait, up to 30 not counted toward the 5 runs.")
            < s.index("is stuck and never finishes (#1291)") < s.index("`ship B done --pr N` cleans up"))


def test_stuck_texts_match_backlog_ship():
    code = (SDD / "scripts" / "backlog_ship.py").read_text(encoding="utf-8")
    for s in ("(status {status}, conclusion {conclusion})", "gh run rerun ", " on GitHub", " at {url}",
              "lock released, {bid} parked: main runs the rerun, then sl backlog ship {bid} merge --from-main"):
        assert s in code, s
```
**Steps:** 1 write the test file, 2 run it: FAIL, 3 make the two edits, 4 run it and the pin tests below: PASS
**Notes:** exact edits, each OLD text occurs once; replace OLD with NEW and change nothing else.
- E5 (skills/subagent-driven-development/backlog.md, ship step 3). OLD: ``exit 6 is RED: fix the checks, rerun. A denied merge`` NEW: ``exit 6 is RED: fix the checks, rerun. exit 3 `BLOCKED: PR #N stuck check: ...; lock released, B parked: main runs the rerun, then sl backlog ship B merge --from-main` is a stuck check (a check run with a conclusion whose status never reaches COMPLETED, #1291): merge already parked the batch and released the lock, so run no `release` and no rerun yourself; end with `Status: BLOCKED` plus that line, and main reruns the check and ships the batch with `merge --from-main`. A denied merge``
- E6 (skills/subagent-driven-development/backlog-main.md, step 6). OLD: ``not counted toward the 5 runs. `ship B done --pr N` cleans up`` NEW: ``not counted toward the 5 runs. A check run with a conclusion whose status is not COMPLETED is stuck and never finishes (#1291): after a `maxapp ship` timeout on an open PR, the lead's `merge` and main's `merge --from-main` stop with exit 3 `BLOCKED: PR #N stuck check: <name> (status S, conclusion C); rerun: gh run rerun <id> -R <repo>` (a check with no Actions run id: `<name> at <url>` or `<name> on GitHub`), park the batch and release the ship lock, counting neither as a run nor as a wait. Main runs the named rerun (a check with no run id: rerun it from its page), then `"$SL" backlog ship B merge --from-main`; `"$SL" backlog start B` cannot help, since a lead cannot rerun a check. `ship B done --pr N` cleans up``
- Verify: `<abs sl> run_tests --fast tests/scripts/test_docs_b411_backlog.py tests/scripts/test_backlog_rules_split_684.py tests/scripts/test_backlog_docs.py tests/scripts/test_backlog_docs_581.py tests/scripts/test_backlog_main_docs.py tests/scripts/test_doc_contract.py --task T2 --background`, then its `wait:` line; then `<abs sl> run_tests --affected --files skills/subagent-driven-development/backlog.md skills/subagent-driven-development/backlog-main.md --task T2 --background` and its `wait:` line.

## Review Focus

Docs-only package, no runnable entry (probe-plan: doc text): categories contract (each clause matches the code it cites: commit_task.py, autocommit.py, pt_review.py, backlog_ship.py) and limits (every docs/tools.md row stays one line with one ` | `, pinned row ends and rules_684 sentences unchanged).

## Self-review

Coverage: #1343's three rows map to T1 (E1-E3); #1344's three places map to T1 (E4) and T2 (E5, E6). No placeholders. No Consumes or Produces. Two tasks, no shared file, no edges. Fields filled. Plan near 16k characters.
