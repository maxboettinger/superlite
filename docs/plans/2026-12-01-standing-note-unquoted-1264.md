# B388: the standing note is never a #1015 refusal (#1264)

**Goal:** a standing note copied into a brief, the review packet or a plan's Global constraints reads as text in the #1015 check wherever it sits: without its header line, re-indented, or as list or quote lines.
**Architecture:** `findings.unquoted(text, sd=None)` also blanks every line of TEXT that matches a line of `findings.standing_note(sd)` (trimmed, a leading list or quote marker dropped); `fleet_io.brief_outside` passes its `sd`, so brief_refusal (fleet send and spawn), spawn's `--note` check, fleet_placement and plan lint all get it; one new test file.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** issue #1264 ("Expected. The standing note is never a #1015 refusal, wherever a brief, the packet or the Global constraints carry it. Suggested fix. In `findings.unquoted`, also blank every line that matches a line of `findings.standing_note(sd)` (whitespace-trimmed) ... Add a test with the note copied into Global constraints without its header line.")
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/findings.py, skills/subagent-driven-development/scripts/fleet_io.py (one call site, line 1216, no open batch lists it), tests/scripts/test_standing_note_unquoted_1264.py (new). Never edit any other file (other open batches own fleet_placement.py, guard_tools.py, guard_judge.py and their tests).
- Every code line in `skills/subagent-driven-development/scripts/*.py` carries the trailing `# O(...)` complexity comment the existing lines carry; stdlib only.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b388-standing-note-never-refused/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Today `findings.unquoted` blanks the note only as `NOTE_HEAD` followed by four-space lines, so a copy without the header, re-indented by two spaces, or written as `- ` bullets under Global constraints keeps its outside paths and `fleet send --brief review-packet.md` is refused.

Ruling: a TEXT line is blanked when its key equals the key of a non-empty line of `standing_note(sd)` (header and body); key = the line stripped, then any leading run of `>`, `-`, `*` or `+` markers each followed by whitespace removed, then stripped again; an empty key never matches (lead's ruling, because leads copy the note as bullets or quotes and the packet re-indents it).
Ruling: whole-line match only, never a substring of a longer line, so a brief line that names the note's path in other words is still checked (lead's ruling, because substring blanking would hide short fragments anywhere).
Ruling: `sd=None` (and a run with no `briefs/lead.md`) keeps today's behaviour byte for byte; the NOTE_HEAD block rule stays (lead's ruling).
Ruling: no cache: plan lint calls `brief_outside` per plan line, so it reads lead.md once per line, a few ms per plan (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  A["brief, packet + Global constraints, --note, plan line"] --> B["fleet_io.brief_outside(text, project, sd)"]
  B --> C["findings.unquoted(text, sd)"]
  L["sd/briefs/lead.md"] --> S["findings.standing_note(sd)"] --> C
  C --> D["fleet.outside_paths: lines that match a note line are blank"]
```

## File structure

- skills/subagent-driven-development/scripts/findings.py: `unquoted(text, sd=None)` and its line-key helper (T1).
- skills/subagent-driven-development/scripts/fleet_io.py: `brief_outside` passes `sd` to `findings.unquoted` (T1).
- tests/scripts/test_standing_note_unquoted_1264.py: T1's tests (new).

## Task graph

```mermaid
flowchart LR
  T1[note lines read as text]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 note lines read as text :t1, 0, 202s
```

critical path: T1 (3.4 min) · peak width 1 · predicted build 3.4 min · predicted total ≈ 11.9 min

## findings

**Probe entry:** `fleet_io.brief_outside(text, proj, sd)` with a `sd/briefs/lead.md` that holds a standing note naming an existing outside file.

### T1 note lines read as text · Complexity 3 · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/findings.py, skills/subagent-driven-development/scripts/fleet_io.py, tests/scripts/test_standing_note_unquoted_1264.py
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 2 min (1 component, about 110 LOC, fast tests)
**Consumes:** none
**Produces:** findings.unquoted(text: str, sd: Path | None = None) -> str
  e.g. with sd/briefs/lead.md = NOTE_HEAD + "\n    Lock: /o/l.lock first\n": findings.unquoted("x\n- Lock: /o/l.lock first\ny", sd) -> "x\n\ny"; findings.unquoted("x\n- Lock: /o/l.lock first\ny") -> unchanged
**Review Focus:** regression: a line that only contains the note's path in other words is still refused; `sd=None` and a missing lead.md keep today's output; line count kept
**Test code (tests):** tests/scripts/test_standing_note_unquoted_1264.py, imports and the `r` fixture as in tests/scripts/test_brief_quoted_text_1089.py (`from test_plan_tools import SCRIPTS`, `import backlog_brief as bb`, `findings`, `fleet_io`, `fleet_roles`, `fleet`); the fixture also writes `other/src/b.py` and a helper `note(r, *body)` that writes `r.sd/"briefs"/"lead.md"` as `"# Lead brief\n" + bb.NOTE_HEAD + "\n" + "".join(f"    {b}\n" for b in body) + "Rulings from shipped batches: none\n"`. Let `LOCK = f"Lock: {r.other}/src/a.py before the suite"`.
- `test_note_in_global_constraints_without_header_is_text`: `note(r, LOCK)`; `fleet_io.brief_outside(f"# Brief\n\n## Global constraints\n\n- {LOCK}\n", r.proj, r.sd) == []`.
- `test_reindented_listed_and_quoted_copies_are_text`: `note(r, LOCK)`; for each prefix in `["", "  ", "\t", "- ", "  * ", "> ", "> - ", "+ "]`: `fleet_io.brief_outside(f"{prefix}{LOCK}  \n", r.proj, r.sd) == []`.
- `test_header_with_reindented_body_is_text`: `note(r, LOCK, "Also see " + str(r.other) + "/src/b.py")`; text = `f"{bb.NOTE_HEAD}\n  {LOCK}\n  Also see {r.other}/src/b.py\n"`; `brief_outside(...) == []`.
- `test_other_lines_naming_the_note_path_are_still_refused`: `note(r, LOCK)`; `brief_outside(f"- {LOCK}\nRead {r.other}/src/a.py\n", r.proj, r.sd) == [f"{r.other}/src/a.py"]`; and a line that holds the note line plus more text, `f"- {LOCK} and edit it\n"`, gives `[f"{r.other}/src/a.py"]`.
- `test_no_lead_brief_keeps_todays_check`: no lead.md; `brief_outside(f"- {LOCK}\n", r.proj, r.sd) == [f"{r.other}/src/a.py"]`.
- `test_unquoted_blanks_matching_lines_and_keeps_line_count`: `note(r, "Lock: /o/l.lock first", "")`; `findings.unquoted("x\n- Lock: /o/l.lock first\n\ny", r.sd) == "x\n\n\ny"`; `findings.unquoted("x\n- Lock: /o/l.lock first\ny") == "x\n- Lock: /o/l.lock first\ny"`; and with sd, the NOTE_HEAD line copied with a `- ` prefix becomes `""`.
- `test_packet_with_plan_constraints_passes_the_note`: `note(r, LOCK)`; plan `r.proj/"docs"/"plans"/"p.md"` = `"# P\n\n**Goal:** g\n\n## Global constraints\n\n- " + LOCK + "\n\n### T1 x\n**Owns:** a.py\n"`; packet `r.sd/"review-packet.md"` = `"# Review packet\n"`; `fleet_io.brief_refusal(r.sd, packet, "final-reviewer", plan=plan) is None`; control: rewrite the plan with `- Read {r.other}/src/b.py` added under Global constraints and assert `brief_refusal(...)` is a string that holds `src/b.py` (proves the constraints reach the check); assert `fleet.with_constraints("# Review packet\n", plan)` holds `LOCK` first.
**Steps:** 1 write the tests, 2 run: FAIL (`sl run_tests --fast tests/scripts/test_standing_note_unquoted_1264.py --task T1`), 3 implement as Notes say, 4 run: PASS, then also `tests/scripts/test_brief_quoted_text_1089.py tests/scripts/test_findings_brief_text_1243.py tests/scripts/test_backlog_note_refs_1067.py tests/scripts/test_brief_off_limits_1219.py --task T1`: PASS.
**Notes:**
- findings.py: a module-level `NOTE_MARK = re.compile(r"^(?:[>*+-]\s+)+")` and `def _note_key(ln: str) -> str:` returning `NOTE_MARK.sub("", ln.strip()).strip()`, each line with its `# O(...)` comment; `unquoted(text, sd=None)` builds `keys = {k for k in map(_note_key, standing_note(sd)) if k} if sd is not None else set()` once, and in its line loop a line whose `_note_key` is in `keys` appends `""` (and ends `in_note` like any other line); the NOTE_HEAD rule and the QUOTE_SPAN / FINDING_TEXT / ROUND_TEXT subs stay as they are. Its comment names `#1264`.
- fleet_io.py line 1216: `findings.unquoted(text)` becomes `findings.unquoted(text, sd)`; change nothing else.

## Review Focus

- findings (library): categories regression, error-path. Cases: T1's Review Focus; a brief whose lead.md is unreadable behaves as no note (standing_note returns []).

## Self-review

Coverage: #1264's "never a #1015 refusal wherever a brief, the packet or the Global constraints carry it" is T1 (brief_outside serves every caller); the issue's test (note in Global constraints without its header) is `test_note_in_global_constraints_without_header_is_text`. No placeholders. No edges. Measurable fields set.
