# B548: writing-plans names the ruling forms lint reads; docs/fleet.md names the usage-limit stop (#1780, #1815)

**Goal:** (1) skills/writing-plans/split.md and SKILL.md teach the ruling forms plan lint reads, `Ruling: sequential [chain-<id>] - <why>` and `Ruling: accept predicted N min - <why>`, and where lint reads them (#1780); (2) docs/fleet.md's backlog table gains a row for a lead that stops on a usage limit, next to "Lead stops without a status" (#1815).
**Architecture:** docs only. Two new doc tests pin the texts and check them against the code they describe: plan_tools' ruling regexes for #1780, backlog_run's pause and resume messages for #1815.
**Tech stack:** Markdown; pytest through `sl run_tests`.
**Spec:** issues #1780 and #1815; the Design section of this file.
**Detail:** full
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/writing-plans/SKILL.md, skills/writing-plans/split.md, docs/fleet.md, tests/scripts/fixtures/rules_684/writing_plans.txt, tests/scripts/test_writing_plans_split_684.py (docstring only), the new tests/scripts/test_docs_ruling_forms_1780.py and tests/scripts/test_docs_fleet_usage_limit_1815.py, docs/plans/2026-12-10-b548-*. Never edit skills/subagent-driven-development/scripts/plan_tools.py (batch B546 holds it) or any other file.
- skills/writing-plans/SKILL.md stays under 11960 bytes (tests/scripts/test_writing_plans_roots_first_831.py); after T1 it is 11954 bytes.
- Standing note from main (follow it): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b548-docs-fleet-and-plan-rulings/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

## Design

### 1 Ruling forms (#1780)

Lint (plan_tools.py `active_rulings`, the CHAIN check and `ACCEPT_TARGET_RE`, B503 for #1567 and #1583, B157 for the chain id) reads each `Ruling:` line of the plan and of the run's `.superlite/progress.md` that stands on its own line outside a code fence and is not marked `(superseded)`. A CHAIN error prints `CHAIN [chain-<hex>]: ... add Ruling: sequential [chain-<hex>] - <why> ...`; only a ruling with that id silences it. `Ruling: accept predicted N min - <why>` turns `MISSED TARGET` into an accepted NOTE while the predicted total is at most N.

split.md rule 2a still teaches `Ruling: sequential - <why>` (lint ignores it) and SKILL.md's `MISSED TARGET` bullet teaches a bare `Ruling: <why>` (lint ignores it too). New texts:

- split.md rule 2a: names `CHAIN [chain-<id>]:`, `Ruling: sequential [chain-<id>] - <why>`, the copied id, and where lint reads both ruling forms.
- SKILL.md `MISSED TARGET` bullet: names `Ruling: accept predicted N min - <why>` with N at least the predicted total. Its first sentence pair is shortened so the file stays under its 11960-byte cap (11934 now, 11954 after).

Ruling: adjacent fix: split.md 2a's base for the CHAIN limit becomes "the larger of the longest task and the total work divided by the peak width", what lint computes (`base = max(longest task, work / peak_width)`); the old text said "its longest task" (because 2a is rewritten anyway, and an AI planner reading the old base under-predicts CHAIN failures).
Ruling: the rules_684 fixture swaps the four old sentences for the five new ones and the test's docstring names #1780, as earlier rewrites (#831, #851) did (because test_no_plan_rule_lost holds every rule sentence).
Ruling: SKILL.md line 91's chain sentence and the red-flag row stay unchanged (because line 91 already names `Ruling: sequential [chain-xxxx] - <why>` and the cap leaves 6 bytes).

### 2 Usage-limit row (#1815)

B534 (#1692) made a lead whose stop text starts with a Claude limit phrase pause its batch (state stays running; backlog_run `_limit_pause`): `wait` prints `B paused: lead Wn hit the usage limit of account <account>; resumes after <time>`, usage_limits marks the account in `~/.superlite/usage-limits.json`; `RESUME_MS` (60 s) after the reset (`FALLBACK_MS`, 1 h after the stop, when the text names no reset) `_limit_wait` sends the lead `LIMIT_RESUME` and prints `B resumed: usage limit of <account> reset at <time>`; a failed send parks the batch with `usage limit reset: resume not delivered to the lead`. docs/fleet.md names none of it.

New: one table row right after "Lead stops without a status", and one sentence in the Escalation paragraph after the no-status sentence, which today reads as if a limit stop were re-prompted and parked.

Ruling: adjacent fix: the paragraph sentence (because the paragraph's no-status sentence is wrong for a limit stop without it).

## Main diagram

```mermaid
flowchart LR
  L["plan_tools lint: active_rulings, CHAIN, ACCEPT_TARGET_RE"] -->|"forms"| SP["writing-plans split.md 2a"]
  L -->|"accept form"| SK["writing-plans SKILL.md MISSED TARGET"]
  B["backlog_run: _limit_pause, _limit_wait"] -->|"messages"| F["docs/fleet.md backlog table"]
```

## File structure

- `skills/writing-plans/split.md`: rule 2a, CHAIN ruling with id, where rulings are read.
- `skills/writing-plans/SKILL.md`: `MISSED TARGET` bullet, accept ruling.
- `tests/scripts/fixtures/rules_684/writing_plans.txt`, `tests/scripts/test_writing_plans_split_684.py`: rule sentences kept in step.
- `tests/scripts/test_docs_ruling_forms_1780.py` (new): pins #1780.
- `docs/fleet.md`: usage-limit row and sentence.
- `tests/scripts/test_docs_fleet_usage_limit_1815.py` (new): pins #1815.

## Task graph

```mermaid
flowchart LR
  T1[writing-plans ruling forms]
  T2[fleet.md usage-limit row]
  T3[ruling sources and lint-backed tests]
  T4[usage-limit row precision]
  %% taskgraph
  T1 --> T3
  T2 --> T4
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 writing-plans names the ruling forms :t1, 0, 565s
  T3 ruling sources stated exactly tests r :t3, 565, 567s
  section lane 2
  T2 docs/fleet.md names a lead that stops :t2, 0, 563s
  T4 usage-limit row states the stop the a :t4, 563, 563s
```

critical path: T1 → T3 (18.9 min) · peak width 2 · predicted build 18.9 min · predicted total ≈ 40.2 min

## Tasks

### T1 writing-plans names the ruling forms lint reads · Complexity 1 (O-1) · Est. context 24k
**Owns:** skills/writing-plans/split.md, skills/writing-plans/SKILL.md, tests/scripts/fixtures/rules_684/writing_plans.txt, tests/scripts/test_writing_plans_split_684.py, tests/scripts/test_docs_ruling_forms_1780.py
**Components:** 1
**LOC owned:** 50
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Covers:** 1 Ruling forms (#1780)
**Consumes:** plan_tools.RULING_LINE_RE (existing) · plan_tools.ACCEPT_TARGET_RE (existing)
**Produces:** none (docs and tests only)
**Review Focus:** none (docs; the tests check the documented forms against lint's regexes)
**Test code (verbatim):** new file tests/scripts/test_docs_ruling_forms_1780.py:
```python
"""#1780: writing-plans names the ruling forms plan lint reads (#1567, B157)."""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WP = ROOT / "skills" / "writing-plans"
sys.path.insert(0, str(ROOT / "skills" / "subagent-driven-development" / "scripts"))
import plan_tools  # noqa: E402

CHAIN = "`Ruling: sequential [chain-<id>] - <why>`"
ACCEPT = "`Ruling: accept predicted N min - <why>`"
CHAIN_RE = re.compile(r"sequential\s*\[(chain-[0-9a-f]+)\]\s*-\s*(.*)$", re.I)  # the match plan_tools lint's CHAIN check applies


def _ruling(form, values):
    line = form.strip("`")
    for old, new in values.items():
        line = line.replace(old, new)
    m = plan_tools.RULING_LINE_RE.match(line)
    assert m, line
    return m.group(1)


def test_split_names_the_chain_ruling_with_its_id():
    s = (WP / "split.md").read_text(encoding="utf-8")
    assert CHAIN in s and "`CHAIN [chain-<id>]:`" in s
    assert "`Ruling: sequential - <why>`" not in s
    m = CHAIN_RE.match(_ruling(CHAIN, {"<id>": "9632", "<why>": "migration first"}))
    assert m and m.groups() == ("chain-9632", "migration first")


def test_split_names_where_lint_reads_rulings():
    s = (WP / "split.md").read_text(encoding="utf-8")
    assert ACCEPT in s
    assert "from the plan or `.superlite/progress.md`, each on its own line outside a code fence" in s


def test_skill_names_the_accept_ruling():
    s = (WP / "SKILL.md").read_text(encoding="utf-8")
    assert ACCEPT in s and "`Ruling: <why>`" not in s
    m = plan_tools.ACCEPT_TARGET_RE.match(_ruling(ACCEPT, {"N min": "30 min", "<why>": "a forced chain"}))
    assert m and m.groups() == ("30", "a forced chain")
```
**Steps:**
1. Write the test file above. Run `<abs sl> run_tests --fast tests/scripts/test_docs_ruling_forms_1780.py --task T1 --background`, then its `wait:` line: all three tests FAIL.
2. In skills/writing-plans/split.md replace the whole line that starts `2a. **Keep the chain short.**` with this one line:
   `2a. **Keep the chain short.** Lint fails with `CHAIN [chain-<id>]:` when the predicted critical path is over 2.5 times the larger of the longest task and the total work divided by the peak width (with 3 or more tasks on it). Stub more interfaces, or add `Ruling: sequential [chain-<id>] - <why>` when the order really is forced, such as a migration before its users. Copy the id from the lint line, since lint ignores a ruling without it. Lint reads this ruling and the `MISSED TARGET` one, `Ruling: accept predicted N min - <why>`, from the plan or `.superlite/progress.md`, each on its own line outside a code fence.`
3. In skills/writing-plans/SKILL.md replace the whole line that starts `- **`MISSED TARGET`** is a warning` with this one line:
   `- **`MISSED TARGET`** is a warning, not a failure. Re-split or stub the tasks on the named critical path; if the chain is inherently sequential, record `Ruling: accept predicted N min - <why>`, N at least the predicted total.`
   (The outer backticks of steps 2 and 3 only mark the line; the inner backticks are part of the text.)
4. In tests/scripts/fixtures/rules_684/writing_plans.txt: replace line `**Keep the chain short.** Lint fails with `CHAIN:` when the predicted critical path is over 2.5 times its longest task (with 3 or more tasks on it).` with `**Keep the chain short.** Lint fails with `CHAIN [chain-<id>]:` when the predicted critical path is over 2.5 times the larger of the longest task and the total work divided by the peak width (with 3 or more tasks on it).`; replace line `Consider re-splitting or stubbing the tasks on the named critical path.` with `Re-split or stub the tasks on the named critical path; if the chain is inherently sequential, record `Ruling: accept predicted N min - <why>`, N at least the predicted total.`; delete line `If the chain is inherently sequential, accept the plan and record `Ruling: <why>`.`; replace line `Stub more interfaces, or add `Ruling: sequential - <why>` when the order really is forced, such as a migration before its users.` with three lines: `Stub more interfaces, or add `Ruling: sequential [chain-<id>] - <why>` when the order really is forced, such as a migration before its users.`, `Copy the id from the lint line, since lint ignores a ruling without it.` and `Lint reads this ruling and the `MISSED TARGET` one, `Ruling: accept predicted N min - <why>`, from the plan or `.superlite/progress.md`, each on its own line outside a code fence.` (each line is the text between the first and last backtick shown; keep every other line).
5. In tests/scripts/test_writing_plans_split_684.py's module docstring, change `and rule 1 (now "Root tasks first, then the rest", #831).` to `rule 1 (now "Root tasks first, then the rest", #831), and rule 2a and the MISSED TARGET bullet (the ruling forms lint reads, #1780).`
6. Run `<abs sl> run_tests --fast tests/scripts/test_docs_ruling_forms_1780.py tests/scripts/test_writing_plans_split_684.py tests/scripts/test_writing_plans_roots_first_831.py tests/scripts/test_build_prime_read_first_notes_1300.py tests/scripts/test_docs_design_checks_1514.py --task T1 --background`, then its `wait:` line: all PASS.
**Notes:** SKILL.md must end under 11960 bytes (`wc -c` says 11954 after step 3). Change no other line.

### T2 docs/fleet.md names a lead that stops on a usage limit · Complexity 1 (O-1) · Est. context 22k
**Owns:** docs/fleet.md, tests/scripts/test_docs_fleet_usage_limit_1815.py
**Components:** 1
**LOC owned:** 40
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Covers:** 2 Usage-limit row (#1815)
**Consumes:** none (reads backlog_run.py and usage_limits.py as text)
**Produces:** none (docs and tests only)
**Review Focus:** none (docs; the tests check each quoted message against backlog_run.py)
**Test code (verbatim):** new file tests/scripts/test_docs_fleet_usage_limit_1815.py:
```python
"""#1815: docs/fleet.md names a lead that stops on a usage limit (#1692)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FLEET = ROOT / "docs" / "fleet.md"
SCRIPTS = ROOT / "skills" / "subagent-driven-development" / "scripts"
ROW = "| Lead stops on a usage limit |"


def _lines():
    return FLEET.read_text(encoding="utf-8").splitlines()


def test_row_follows_the_no_status_row():
    lines = _lines()
    i = next(n for n, line in enumerate(lines) if line.startswith("| Lead stops without a status |"))
    assert lines[i + 1].startswith(ROW)


def test_row_names_pause_resume_and_park():
    row = next(line for line in _lines() if line.startswith(ROW))
    for part in ("paused: lead Wn hit the usage limit of account <account>; resumes after <time>",
                 "`~/.superlite/usage-limits.json`", "60 s after the reset", "1 h after the stop",
                 "resumed: usage limit of <account> reset at <time>",
                 "usage limit reset: resume not delivered to the lead"):
        assert part in row, part


def test_row_messages_and_times_match_the_code():
    run = (SCRIPTS / "backlog_run.py").read_text(encoding="utf-8")
    limits = (SCRIPTS / "usage_limits.py").read_text(encoding="utf-8")
    for part in ("paused: lead {b['lead']} hit the usage limit of {who}; resumes after",
                 "resumed: usage limit of {acct or 'its account'} reset at",
                 "usage limit reset: resume not delivered to the lead", "RESUME_MS = 60000"):
        assert part in run, part
    assert "FALLBACK_MS: int = 3600000" in limits and '"usage-limits.json"' in limits


def test_escalation_paragraph_names_the_limit_stop():
    text = FLEET.read_text(encoding="utf-8")
    assert "A stop whose text starts with a Claude usage-limit phrase is no such stop." in text
```
**Steps:**
1. Write the test file above. Run `<abs sl> run_tests --fast tests/scripts/test_docs_fleet_usage_limit_1815.py --task T2 --background`, then its `wait:` line: three tests FAIL (test_row_messages_and_times_match_the_code passes).
2. In docs/fleet.md, right after the table line that starts `| Lead stops without a status |`, insert this one line:
   `| Lead stops on a usage limit | A lead's stop text starts with a Claude usage-limit phrase and holds no Status line | `wait` prints `B paused: lead Wn hit the usage limit of account <account>; resumes after <time>`, records the reset in `~/.superlite/usage-limits.json` and keeps the batch running, never parked; 60 s after the reset, or 1 h after the stop when the text names no reset, it sends the same lead a resume message and prints `B resumed: usage limit of <account> reset at <time>`; a resume that does not reach the lead parks the batch with `usage limit reset: resume not delivered to the lead` |`
   (the outer backticks only mark the line; the inner ones are part of it).
3. In docs/fleet.md's Escalation paragraph, right after the sentence that ends `(`start` and `answer` reset it).`, insert: ` A stop whose text starts with a Claude usage-limit phrase is no such stop. Its batch pauses until the limit resets, and then the same lead goes on (#1692).` (one leading space, same line).
4. Run `<abs sl> run_tests --fast tests/scripts/test_docs_fleet_usage_limit_1815.py tests/scripts/test_docs_b26.py --task T2 --background`, then its `wait:` line: all PASS.
**Notes:** change no other line of docs/fleet.md.

**Probe entry:** none (docs and doc tests only; no library call, CLI or server changes)

### T3 ruling sources stated exactly, tests run lint on the documented forms · Complexity 1 (O-1) · Est. context 26k
**Owns:** skills/writing-plans/split.md, skills/writing-plans/SKILL.md, tests/scripts/fixtures/rules_684/writing_plans.txt, tests/scripts/test_docs_ruling_forms_1780.py
**Components:** 1
**LOC owned:** 60
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Covers:** 1 Ruling forms (#1780)
**Consumes:** none (imports the existing helpers of tests/scripts/test_lint_rulings_1567.py)
**Produces:** none (docs and tests only)
**Review Focus:** none (docs; the tests run lint on the documented forms)
**Notes:** follow-up fix for T1 from the plan pass: astra-2 and sol-5 (progress.md is read without the fence filter; `(superseded)` lines do not count), astra-5 (lint runs instead of a copied regex), sol-6 (the red-flag row). SKILL.md ends at 11952 bytes, under its 11960 cap. Change no other line.
**Test code (verbatim):** replace the whole file tests/scripts/test_docs_ruling_forms_1780.py with:
```python
"""#1780: writing-plans names the ruling forms plan lint reads (#1567, B157); lint accepts each form as documented."""
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
WP = HERE.parents[1] / "skills" / "writing-plans"
sys.path.insert(0, str(HERE))
from test_lint_rulings_1567 import _chain_plan, _cid, _lint, _progress, _target_plan, _total  # noqa: E402

CHAIN = "`Ruling: sequential [chain-<id>] - <why>`"
ACCEPT = "`Ruling: accept predicted N min - <why>`"
SOURCES = ("each on its own line, from the plan outside a code fence and from `.superlite/progress.md`; "
           "a line marked `(superseded)` does not count")


def _text(name):
    return (WP / name).read_text(encoding="utf-8")


def test_split_names_the_chain_ruling_with_its_id():
    s = _text("split.md")
    assert CHAIN in s and "`CHAIN [chain-<id>]:`" in s
    assert "`Ruling: sequential - <why>`" not in s


def test_split_names_where_lint_reads_rulings():
    s = _text("split.md")
    assert ACCEPT in s and SOURCES in s


def test_skill_names_the_accept_ruling():
    s = _text("SKILL.md")
    assert ACCEPT in s and "`Ruling: <why>`" not in s
    assert "Re-split or record the accept ruling above." in s and "Re-split or write a `Ruling:`." not in s


def test_documented_chain_ruling_silences_chain(tmp_path):
    plan = _chain_plan(tmp_path)
    cid = _cid(_lint(plan).stdout)
    _progress(tmp_path, CHAIN.strip("`").replace("chain-<id>", cid).replace("<why>", "one shared parser"))
    out = _lint(plan).stdout
    assert f"NOTE: accepted Ruling: sequential [{cid}]" in out and f"CHAIN [{cid}]:" not in out


def test_documented_accept_ruling_accepts_missed_target(tmp_path):
    plan = _target_plan(tmp_path)
    n = math.ceil(_total(plan))
    _progress(tmp_path, ACCEPT.strip("`").replace("N min", f"{n} min").replace("<why>", "a forced chain"))
    out = _lint(plan).stdout
    assert f"NOTE: accepted Ruling: accept predicted {n} min" in out and "MISSED TARGET" not in out
```
**Steps:**
1. Replace the test file as above. Run `<abs sl> run_tests --fast tests/scripts/test_docs_ruling_forms_1780.py --task T3 --background`, then its `wait:` line: test_split_names_where_lint_reads_rulings and test_skill_names_the_accept_ruling FAIL, the other three PASS.
2. In skills/writing-plans/split.md, rule 2a, replace the sentence `Lint reads this ruling and the `MISSED TARGET` one, `Ruling: accept predicted N min - <why>`, from the plan or `.superlite/progress.md`, each on its own line outside a code fence.` with `Lint reads this ruling and the `MISSED TARGET` one, `Ruling: accept predicted N min - <why>`, each on its own line, from the plan outside a code fence and from `.superlite/progress.md`; a line marked `(superseded)` does not count.`
3. In skills/writing-plans/SKILL.md replace `if the chain is inherently sequential, record `Ruling: accept predicted N min` with `if the order is forced, record `Ruling: accept predicted N min`, and in the Red flags table replace `It is a warning. Re-split or write a `Ruling:`. |` with `It is a warning. Re-split or record the accept ruling above. |`.
4. In tests/scripts/fixtures/rules_684/writing_plans.txt replace these three lines, each with its new text from steps 2 and 3: `Lint reads this ruling and the `MISSED TARGET` one, ...` (whole old sentence of step 2) with the whole new sentence of step 2; `Re-split or stub the tasks on the named critical path; if the chain is inherently sequential, record `Ruling: accept predicted N min - <why>`, N at least the predicted total.` with `Re-split or stub the tasks on the named critical path; if the order is forced, record `Ruling: accept predicted N min - <why>`, N at least the predicted total.`; `Re-split or write a `Ruling:`. |` with `Re-split or record the accept ruling above. |`.
   (In steps 2 to 4 each text is what stands between the first and the last backtick shown; inner backticks are part of it.)
5. Run `<abs sl> run_tests --fast tests/scripts/test_docs_ruling_forms_1780.py tests/scripts/test_writing_plans_split_684.py tests/scripts/test_writing_plans_roots_first_831.py tests/scripts/test_build_prime_read_first_notes_1300.py tests/scripts/test_docs_design_checks_1514.py tests/scripts/test_lint_rulings_1567.py --task T3 --background`, then its `wait:` line: all PASS. `wc -c skills/writing-plans/SKILL.md` prints 11952.

### T4 usage-limit row states the stop, the account and the resume time exactly · Complexity 1 (O-1) · Est. context 24k
**Owns:** docs/fleet.md, tests/scripts/test_docs_fleet_usage_limit_1815.py
**Components:** 1
**LOC owned:** 40
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Covers:** 2 Usage-limit row (#1815)
**Consumes:** none (reads backlog_run.py and usage_limits.py as text)
**Produces:** none (docs and tests only)
**Review Focus:** none (docs; the tests check each quoted message and limit against the code)
**Notes:** follow-up fix for T2 from the plan pass: astra-1 and sol-2 (without a usable reset the reset is 1 h after the stop, and the resume comes on the first wait round at least 60 s after the reset), astra-3 and sol-4 (a limit stop is a text of at most 240 characters with no Status line; the resume is a send that can fail), astra-4 and sol-3 (an unknown account prints `its account (account unknown)` and writes no reset record). Change no other line of docs/fleet.md.
**Test code (verbatim):** replace the whole file tests/scripts/test_docs_fleet_usage_limit_1815.py with:
```python
"""#1815: docs/fleet.md names a lead that stops on a usage limit (#1692)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FLEET = ROOT / "docs" / "fleet.md"
SCRIPTS = ROOT / "skills" / "subagent-driven-development" / "scripts"
ROW = "| Lead stops on a usage limit |"


def _lines():
    return FLEET.read_text(encoding="utf-8").splitlines()


def test_row_follows_the_no_status_row():
    lines = _lines()
    i = next(n for n, line in enumerate(lines) if line.startswith("| Lead stops without a status |"))
    assert lines[i + 1].startswith(ROW)


def test_row_names_stop_pause_resume_and_park():
    row = next(line for line in _lines() if line.startswith(ROW))
    for part in ("at most 240 characters", "holds no Status line",
                 "paused: lead Wn hit the usage limit of account <account>; resumes after <time>",
                 "`of its account (account unknown)`", "a known account's reset goes into `~/.superlite/usage-limits.json`",
                 "else 1 h after the stop", "at least 60 s after the reset",
                 "resumed: usage limit of <account> reset at <time>",
                 "usage limit reset: resume not delivered to the lead"):
        assert part in row, part


def test_row_messages_and_times_match_the_code():
    run = (SCRIPTS / "backlog_run.py").read_text(encoding="utf-8")
    limits = (SCRIPTS / "usage_limits.py").read_text(encoding="utf-8")
    for part in ("paused: lead {b['lead']} hit the usage limit of {who}; resumes after",
                 '"its account (account unknown)"', "resumed: usage limit of {acct or 'its account'} reset at",
                 "usage limit reset: resume not delivered to the lead", "RESUME_MS = 60000", "now < until + RESUME_MS"):
        assert part in run, part
    for part in ("FALLBACK_MS: int = 3600000", "fallback = ref_ms + FALLBACK_MS", "TEXT_MAX = 240", '"usage-limits.json"'):
        assert part in limits, part


def test_escalation_paragraph_names_the_limit_stop():
    text = FLEET.read_text(encoding="utf-8")
    assert "A lead that stops on a usage limit with no Status line gets no re-prompt and no park." in text
    assert "the row `Lead stops on a usage limit` below has the details (#1692)." in text
```
**Steps:**
1. Replace the test file as above. Run `<abs sl> run_tests --fast tests/scripts/test_docs_fleet_usage_limit_1815.py --task T4 --background`, then its `wait:` line: test_row_names_stop_pause_resume_and_park and test_escalation_paragraph_names_the_limit_stop FAIL, the other two PASS.
2. In docs/fleet.md replace the whole table line that starts `| Lead stops on a usage limit |` with this one line:
   `| Lead stops on a usage limit | A lead's last stop text, at most 240 characters, starts with a Claude usage-limit phrase, and its report holds no Status line | `wait` prints `B paused: lead Wn hit the usage limit of account <account>; resumes after <time>`, or `of its account (account unknown)` when the lead's account is unknown, and keeps the batch running, never parked; a known account's reset goes into `~/.superlite/usage-limits.json`. The reset is the time the stop text names, else 1 h after the stop. The first `wait` round at least 60 s after the reset sends the same lead a resume message and prints `B resumed: usage limit of <account> reset at <time>`; a resume that does not reach the lead parks the batch with `usage limit reset: resume not delivered to the lead` |`
3. In docs/fleet.md's Escalation paragraph replace ` A lead whose stop text starts with a Claude usage-limit phrase gets no re-prompt and no park. Its batch pauses until the limit resets, and then the same lead goes on (#1692).` with ` A lead that stops on a usage limit with no Status line gets no re-prompt and no park. Its batch pauses until the limit resets, and then `wait` sends the same lead a resume message; the row `Lead stops on a usage limit` below has the details (#1692).`
   (In steps 2 and 3 each text is what stands between the first and the last backtick shown; inner backticks are part of it; step 3's texts start with one space.)
4. Run `<abs sl> run_tests --fast tests/scripts/test_docs_fleet_usage_limit_1815.py tests/scripts/test_docs_b26.py tests/scripts/test_backlog_limit_pause_1692.py --task T4 --background`, then its `wait:` line: all PASS.


## Review Focus

Docs only: no package has a runnable entry. Each task's tests check its texts against the code they describe (plan_tools' ruling regexes, backlog_run's messages and constants). The final reviewer checks that the new texts match the code and keep every rule sentence.

## Running-app checks

None: no UI, widget, extension or browser target changes.

## Self-review

1. Coverage: #1780 is T1, #1815 is T2.
2. Placeholders: none; `<id>`, `<why>`, `<account>` and `<time>` are part of the documented forms.
3. Types: both tasks consume existing code only.
4. Graph: no edges; T1 and T2 share no file.
5. Measurable fields: filled.
6. Review Focus: docs only, `Probe entry: none` with its reason.
7. Limits: small plan; schedule and lint run next.
8. Shapes: no signatures.
