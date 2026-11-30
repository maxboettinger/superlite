# B381: a fix brief's and a rounds file's finding text is text to the #1015 check (#1243)

**Goal:** every fix brief `findings route` writes and every `findings rounds` file passes the #1015 check (`fleet_io.brief_refusal`) when a reviewer's problem or fix text names an existing path outside the project, such as an example `cd ~/<dir>` (#1243).
**Architecture:** findings.py only: `unquoted` (the text filter `fleet_io.brief_outside` already runs before `fleet.outside_paths`) also blanks the problem and fix text of each finding line `finding_line` renders and the problem text of each line `rounds_text` renders, as it blanks the quote span since #1089. Briefs and rounds files stay byte-identical.
**Tech stack:** Python 3.10+ stdlib; pytest via `sl run_tests`.
**Spec:** issue #1243 (quoted in Global constraints).
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- #1243 Expected: "every brief and packet that superlite generates passes the #1015 check." Its test: "a test that runs `fleet_io.brief_refusal` on a generated brief whose finding holds such a path."
- Files this batch may touch: skills/subagent-driven-development/scripts/findings.py, tests/scripts/test_findings_brief_text_1243.py (new), tests/scripts/test_brief_quoted_text_1089.py, docs/fleet.md and this plan. Another existing test that breaks: report it, do not edit it.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b381-findings-brief-fenced-text/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

Ruling: the text filter, not a fenced rendering: `findings.unquoted` blanks a finding line's problem and fix text and a rounds line's problem text, because that is how #1089 (B313) made the quote span text, it keeps every brief and rounds file byte-identical (the many format pins in tests/scripts/test_findings_*.py stay), and briefs and rounds files already on disk pass too; a fence would change the brief shape and need a fence longer than any backtick run in the text (lead's ruling).
Ruling: the blanked span is exactly the reviewer text: the id, the `<file>:<line>` and the ` (tier N, from L...)` tail stay checked, so a finding whose file lies outside the project is still refused; a line whose label holds a parenthesis does not match and stays checked as before; a file holding a space matches (the lazy file span), its file part still checked (lead's ruling; corrected after T1's concern).
Ruling: one task, because the change is two regexes and two lines in `unquoted` plus their tests and one doc sentence (lead's ruling).
Ruling: docs: one sentence appended to docs/fleet.md's #1089 bullet (line 35, after its last sentence, so test_docs_b313.py's pinned text stays whole); fleet_io.py's docstring ("Quoted text (fences, the standing-note block, a finding's quote)") stays: still true, and fleet_io.py is outside this batch's change (lead's ruling).

## Main diagram

```mermaid
flowchart LR
  RV["reviewer report: problem, fix with example paths"] --> RT["findings route: finding_line"]
  RT --> B["briefs/fix-<id>.md"]
  L["findings.jsonl"] --> RO["findings rounds: rounds_text"]
  RO --> P["rounds.md, packet section 0b"]
  B --> U["findings.unquoted: blank note block, quote span, finding text, rounds problem"]
  P --> U
  U --> O["fleet.outside_paths"]
  O --> BR["fleet_io.brief_refusal: None"]
```

## File structure

- skills/subagent-driven-development/scripts/findings.py: `FINDING_TEXT` and `ROUND_TEXT` regexes, used by `unquoted`; `unquoted`'s comment.
- tests/scripts/test_findings_brief_text_1243.py: the named tests below.
- tests/scripts/test_brief_quoted_text_1089.py: `test_unquoted_empties_a_finding_quote_span` expects the blanked finding text too.
- docs/fleet.md: one sentence at the end of line 35.

## Task graph

```mermaid
flowchart LR
  T1[finding text is text]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 finding text is text :t1, 0, 287s
```

critical path: T1 (4.8 min) · peak width 1 · predicted build 4.8 min · predicted total ≈ 15.3 min

## Test layers

**Probe entry:** none (library code path covered by the named tests through `findings.unquoted`, `findings.route`, `findings.main` and `fleet_io.brief_refusal`)

### T1 finding text is text · Complexity 3 (O-1) · Est. context 36k
**Owns:** skills/subagent-driven-development/scripts/findings.py, tests/scripts/test_findings_brief_text_1243.py, tests/scripts/test_brief_quoted_text_1089.py, docs/fleet.md
**Components:** 1
**LOC owned:** 90
**Tests:** fast
**Model:** sonnet
**Produces:** `FINDING_TEXT: re.Pattern` · `ROUND_TEXT: re.Pattern` · `unquoted(text: str) -> str` also blanks finding and rounds text (e.g. `unquoted("- F-1 a.py:3 - cd ~/x first - see /tmp/y (tier 1, from R1) quote: `q` fp: ab12")` is `"- F-1 a.py:3 -  (tier 1, from R1) quote: `` fp: ab12"`; `unquoted("- F-1 a.py:3 - cd ~/x (tier 2) fp ab12: routed")` is `"- F-1 a.py:3 -  (tier 2) fp ab12: routed"`)
**Review Focus:** boundary: the blank ends at the last ` (tier N, from ...)` tail, so a problem that itself holds `(tier 1, from X)` is blanked whole; the file part stays checked (an outside file is still refused); a plain bullet `- Read ~/x (tier 1, from R1)` without `<file>:<line> - ` stays; line count kept; compatibility: every tests/scripts/test_findings*.py, test_brief_quoted_text_1089.py and test_fleet_brief_outside_1015.py pass.
**Test code:** tests/scripts/test_findings_brief_text_1243.py, header as test_findings_screen.py (`from test_findings_route import f, put, run  # noqa: F401`), plus `import finding_check as fc`, `import fleet_io`, `import fleet_roles`. Fixture `out(run, monkeypatch)`: `tmp = root.parent.resolve()`; `monkeypatch.setenv("HOME", str(tmp / "home"))`; `monkeypatch.setattr(fleet_roles, "SKILLS", tmp / "plug" / "skills")`; `other = tmp / "home" / "github" / "other"`, with `other / "src" / "a.py"` written; returns `(root, sd, plan, report, other)`. `L(**kw)` is `findings.finding_line({"id": "F-1", "file": "a.py", "line": 3, "problem": "p", "fix": "f", "tier": 1, "label": "R1", **kw})`.
- `test_unquoted_blanks_finding_problem_and_fix_1243`: `unquoted(L(problem="cd ~/github/other first", fix="see /tmp/y"))` is `"- F-1 a.py:3 -  (tier 1, from R1)"`; with `quote="q"`, `fp="ab12"`, `repeat="F-0"`, `tier=2` it is `"- F-1 a.py:3 -  (tier 2, from R1, repeat of F-0) quote: `` fp: ab12"`.
- `test_unquoted_blanks_through_the_last_tier_tail_1243`: `unquoted(L(problem="x (tier 1, from Z) y ~/o", fix="z"))` is `"- F-1 a.py:3 -  (tier 1, from R1)"`.
- `test_unquoted_blanks_rounds_problem_1243`: for a row `{"round": 1, "id": "F-1", "file": "a.py", "line": 3, "problem": "cd ~/github/other", "tier": 1, "fp": "ab12", "state": "routed"}`, `unquoted(findings.rounds_text([row]))` is `"## Round 1\n\n- F-1 a.py:3 -  (tier 1) fp ab12: routed\n"`.
- `test_unquoted_keeps_file_and_other_lines_1243`: `unquoted(L(file="/o/x.py"))` still starts `"- F-1 /o/x.py:3 - "`; `"- Read ~/x (tier 1, from R1)"`, `"- note ~/x - y"` and `"a\nb\n"` come back unchanged.
- `test_route_brief_with_outside_example_paths_passes_1243` (`out`): `r = report("FR1", [f("src/a.py", 12, 1, problem=f"run `cd {other}` first", fix=f"compare with {other}/src/a.py")])`; `findings.route(sd, plan, [r], "/sl/sl")` returns one line; its brief `sd / "briefs" / "fix-F-T1-1.md"` holds `str(other)`; `fleet_io.brief_refusal(sd, brief, "fixer")` is None; after appending `f"Read {other}/src/a.py\n"` to the brief, `brief_refusal` starts `"error: brief "`.
- `test_rounds_file_with_outside_example_paths_passes_1243` (`out`): after the same route, `findings.main(["rounds", "--plan", str(plan), "--out", str(sd / "briefs" / "rounds.md")])` returns 0; the file holds `str(other)`; `fleet_io.brief_refusal(sd, sd / "briefs" / "rounds.md", "final-reviewer")` is None.
- test_brief_quoted_text_1089.py `test_unquoted_empties_a_finding_quote_span`: the two expected strings become `"- F-1 a.py:3 -  (tier 1, from R1) quote: `` fp: ab12"` and `"- F-1 a.py:3 -  (tier 2, from R1) quote: ``"`.
**Steps:** 1 write the tests, 2 run: FAIL (keep the `Red run:` line), 3 implement, 4 run: PASS, 5 run every tests/scripts/test_findings*.py file plus test_brief_quoted_text_1089.py, test_fleet_brief_outside_1015.py and test_docs_b313.py with `run_tests --fast PATHS --task T1`.
**Notes:**
- `FINDING_TEXT = re.compile(r"^(- \S+ .+?:\d+ - ).*( \(tier \d+, from [^()\n]*\)(?: quote: ``)?(?: fp: \S+)?)$", re.M)`, applied after `QUOTE_SPAN` (so the quote is already `` `` ``), replacement `r"\1\2"`.
- `ROUND_TEXT = re.compile(r"^(- \S+ .+?:\S+ - ).*( \(tier [^()\n]*\) fp \S+: \S*)$", re.M)`, replacement `r"\1\2"`.
- `unquoted`'s last line becomes `ROUND_TEXT.sub(r"\1\2", FINDING_TEXT.sub(r"\1\2", QUOTE_SPAN.sub(" quote: ``", "\n".join(out))))`; its comment names "each finding's problem, fix and quote text and each rounds line's problem (#1089, #1243)".
- docs/fleet.md line 35: append ` A fix brief's finding lines (`- <id> <file>:<line> - <problem> - <fix> (tier N, from L)`) and `findings rounds` lines (packet section 0b) read the reviewer's problem and fix text as text too; their file part stays checked (#1243).`

## Review Focus

App type: library (Python CLI scripts). Categories: boundary (regex spans), compatibility (byte-identical briefs and rounds; existing pins). Cases: in T1.

## Self-review

Coverage: #1243's Expected and its test map to T1's route and rounds tests. No placeholders. One task, no edges. Fields complete.
