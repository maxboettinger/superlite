# `fleet spawn --role final-reviewer --brief F --note FILE` puts the note into the brief the reviewer reads (#1693)

**Goal:** `sl fleet spawn --role final-reviewer --brief <packet> --note FILE` is accepted: FILE's text lands in the brief file the final reviewer is told to read, under `## Coordinator notes`, so a lead's own notes reach the final reviewer without a hand-made brief.
**Architecture:** `skills/subagent-driven-development/scripts/fleet.py` gains `add_note(brief, note) -> bool`, which appends the notes block to the brief file in place (as `add_constraints` already rewrites it). `_spawn_cmd` calls `add_constraints` and then `add_note` on the plain-spawn path, after the budget and disk gates and before `_placed` and the first `spawn` call, so a remote worker's start commit carries the note too. The CLI's `--note` refusal lets `--role final-reviewer --brief F` through. `fleet_io.send_brief` is unchanged.
**Tech stack:** Python 3.10+ stdlib, pytest (through `sl run_tests`).
**Spec:** this file, section Design; issue #1693.
**Detail:** contracts
**Coverage:** off
**Target-min:** 11
**Wave0:** none

Global constraints:
- Every new or changed code line in `skills/subagent-driven-development/scripts/fleet.py` keeps the trailing `# O(...)` complexity comment the existing lines carry; `uv run ruff check` and `uv run ty check` stay clean on the changed files.
- Existing test files change only where the task Owns them; new tests go in the new test file the task Owns.
- Verify with `/Users/max/github/superlite/skills/subagent-driven-development/scripts/sl run_tests --fast tests/scripts/test_fleet_final_reviewer_note_1693.py tests/scripts/test_fleet_writer_note_604.py tests/scripts/test_fleet_note_help_1309.py tests/scripts/test_fleet_brief_constraints_635.py tests/scripts/test_fleet_brief_outside_1015.py tests/scripts/test_docs_607_b139.py --task T1`; never the whole suite.
- Standing note from main (sl backlog note): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b536-final-reviewer-note/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one.

Ruling: the note is appended to the brief file in place, not to a new combined file (because `fleet_remote_worker.py:497` and `fleet_placement.py:350` carry `review-packet-tests.md` only beside a brief named `review-packet.md`, and `add_constraints` already rewrites the brief in place) - cost if wrong: the packet file holds the note until `plan_tools packet` rewrites it next round.
Ruling: among plain spawns only `--role final-reviewer --brief F` takes `--note` (because the issue names the final reviewer, whose brief is a generated packet; other plain briefs are written by the lead, who copies the note into them) - cost if wrong: one more role in one condition.
Ruling: `add_note` is idempotent: a brief that already holds the same notes block stays unchanged (because a lead may respawn a final reviewer on the same packet with the same note) - cost if wrong: none.
Ruling: a brief that cannot be written exits 2 before any pane with `error: cannot add the note to brief <abs path>: <error>` (because `add_constraints` swallows errors, and a silently dropped note is the defect #1693 reports) - cost if wrong: none.
Ruling: the plain `fleet send Wn --brief` path takes no `--note` (because the issue's ask is the spawn; the docs name the one-call spawn for a review with notes) - cost if wrong: one flag later.
Ruling: `**Detail:** contracts` - cost if wrong: an implementer asks once.
Ruling: (plan pass, astra-1 sol-1, adjacent fix) the notes block and the Global constraints go before a review packet's `End of packet (N lines)` footer, and both N counts are updated (because agents/final-reviewer.md:13 reads the packet to that line; real packets in other runs today carry `## Global constraints` after it, appended by `add_constraints` on `fleet send --brief` and `spawn --brief`) - cost if wrong: none; a brief without the footer is unchanged.
Ruling: (plan pass, astra-6 sol-4) the brief is read once, composed in memory and replaced atomically (temp file in its folder, `os.replace`) - cost if wrong: none.
Ruling: (plan pass, sol-2) a FAST PATH packet keeps its fast path; the notes intro asks the reviewer to answer each note - cost if wrong: a note still skimmed on a fast path.
LAYERS: unit, headless

```mermaid
flowchart LR
  CLI["fleet spawn --role final-reviewer --brief F --note N"] --> C{"--note allowed? for-review, package, or final-reviewer with --brief"}
  C -- "no" --> E2["exit 2: --note is for --for-review, --package or --role final-reviewer --brief F"]
  C -- "yes" --> K["note checks: file, UTF-8, brief_outside (unchanged)"]
  K --> G["budget and disk gates (unchanged)"]
  G --> AC["add_constraints(F)"]
  AC --> AN["add_note(F, note): append the notes block once"]
  AN --> P["_placed, spawn, send_brief(F) (unchanged)"]
```

## Design

Today `fleet spawn --role final-reviewer --brief F --note N` exits 2 with `error: --note is for --for-review or --package` (`fleet.py:2294`), so a lead that wants its own notes in the final reviewer's brief concatenates files by hand.

New behaviour:
- CLI (`main`, spawn branch): the refusal fires when `--note` is given and none of these holds: `--for-review`, `--package`, or `a.role == "final-reviewer"` with `--brief`. Its line becomes `error: --note is for --for-review, --package or --role final-reviewer --brief F`. The note checks after it (file exists, readable as UTF-8, `fleet_io.brief_outside`) run unchanged for the new form, before any pane.
- `fleet.FINAL_NOTE_INTRO = "These notes add to the review packet above; review everything it lists all the same."`
- `add_note(brief, note) -> bool`: `note.strip()` empty: returns False, file untouched. Else `block = "## Coordinator notes\n\n" + FINAL_NOTE_INTRO + "\n\n" + note.strip() + "\n"`; when the file's text already contains `block`, returns False; else writes `text.rstrip("\n") + "\n\n" + block` and returns True. Read and write errors (`OSError`, `UnicodeError`) propagate.
- `_spawn_cmd`: when `note` is set and `a.role == "final-reviewer"` and `a.brief`, after the `for_review` return and before `placed = False`: `add_constraints(a.brief, orchestrator.plan_file(sd, a.plan))`, then `add_note(a.brief, note)`; on `OSError` or `UnicodeError` print `error: cannot add the note to brief <Path(a.brief).resolve()>: <e>` to stderr and return 2. The later `add_constraints` calls then find the constraints already there and change nothing, so the notes block stays last.
- `--note` help: `path to a notes file appended as ## Coordinator notes to the review brief (--for-review or --package) or to a final reviewer's --brief F; inline text is not accepted`.
- Module docstring (`fleet.py:45`): add one line after the `--for-review|--package ... --note FILE` line: `` `spawn --role final-reviewer --brief F --note FILE` appends FILE to F itself under `## Coordinator notes`, once, before the worker starts (#1693). ``
- Docs: `docs/fleet.md` line 78, replace `(only with `--for-review` or `--package`)` with `(with `--for-review` or `--package`; a plain `--role final-reviewer --brief F` spawn appends FILE to F itself, once, #1693)`. `skills/subagent-driven-development/fleet.md` line 27, append: `With notes for the reviewer, spawn and send in one call: `fleet spawn --role final-reviewer --brief <abs>/.superlite/review-packet.md --label FR<round> --note FILE` (#1693).`

## Task graph

```mermaid
flowchart LR
  T1[final reviewer note]
  T2[notes before the packet footer]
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
  T1 Final reviewer spawn takes --note :t1, 0, 765s
  T2 Notes and constraints go before the p :t2, 765, 767s
```

critical path: T1 → T2 (25.5 min) · peak width 1 · predicted build 25.5 min · predicted total ≈ 50.5 min (target ✗ 11.0)

## Package: fleet spawn note

**Probe entry:** none (spawn starts worker panes; the named tests cover it)

### T1 Final reviewer spawn takes --note · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/fleet.py, tests/scripts/test_fleet_final_reviewer_note_1693.py, tests/scripts/test_fleet_writer_note_604.py, tests/scripts/test_fleet_note_help_1309.py, docs/fleet.md, skills/subagent-driven-development/fleet.md
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 2.5 min (1 component, about 110 LOC, fast tests)
**Consumes:** fleet.add_constraints(brief: str | Path, plan: str | Path | None) -> bool (existing) · fleet_io.send_brief(sd: str | Path, wid: str, brief: str | Path, label: str = "", full: bool = False, preface: str = "") -> object (existing)
**Produces:** fleet.add_note(brief: str | Path, note: str) -> bool · fleet.FINAL_NOTE_INTRO: str
e.g. add_note(p, "check X\n") on a file holding `PACKET\n` -> True, file text `PACKET\n\n## Coordinator notes\n\nThese notes add to the review packet above; review everything it lists all the same.\n\ncheck X\n`
e.g. add_note(p, "check X\n") again on that file -> False, text unchanged
e.g. add_note(p, "  \n") -> False, text unchanged
**Review Focus:** `test_final_reviewer_note_reaches_sent_brief`; `test_note_is_in_brief_before_spawn`; `test_second_spawn_same_note_adds_one_block`; `test_final_reviewer_note_without_brief_is_exit_2`; `test_research_note_is_exit_2`; `test_unwritable_brief_is_exit_2`; `test_add_note_examples`
**Test code (contracts):** in `tests/scripts/test_fleet_final_reviewer_note_1693.py`, using `world` from `test_fleet` (as `test_fleet_writer_note_604.py` does) and `fleet.main(["on"])` first. The packet is `world.proj / "packet.md"` holding `PACKET\n`; the note is `world.proj / "n.md"` holding `check the seam X\n`. Stubs: `fleet.spawn` returns `{"id": "W1"}` (recording the brief file's text at call time), `fleet_io.send_brief` records `Path(brief).read_text()` at call time and returns None, `fleet._placed` returns None.
- `test_add_note_examples`: the three `e.g.` lines above, on a tmp file.
- `test_final_reviewer_note_reaches_sent_brief`: `fleet.main(["spawn", "--role", "final-reviewer", "--brief", str(packet), "--note", str(note), "--plan", str(world.sd)]) == 0`; the text send_brief saw contains `"## Coordinator notes\n\n" + fleet.FINAL_NOTE_INTRO + "\n\ncheck the seam X\n"` and starts with `PACKET`; the notes block is the text's last section.
- `test_note_is_in_brief_before_spawn`: the text the `spawn` stub saw at its call already holds `check the seam X`.
- `test_second_spawn_same_note_adds_one_block`: two such spawns; the packet holds `## Coordinator notes` exactly once.
- `test_final_reviewer_note_without_brief_is_exit_2`: `["spawn", "--role", "final-reviewer", "--note", str(note), "--plan", str(world.sd)]` returns 2, stderr holds `error: --note is for --for-review, --package or --role final-reviewer --brief F`, `len(world.fh.calls)` unchanged.
- `test_research_note_is_exit_2`: `--role research --brief <brief with an Output: line> --note n.md` returns 2 with the same line; the brief file is unchanged.
- `test_unwritable_brief_is_exit_2`: monkeypatch `fleet.add_note` to raise `PermissionError("denied")`; returns 2, stderr holds `error: cannot add the note to brief`, the `spawn` stub was never called.
**Steps:** 1 write the failing tests, 2 run: FAIL, 3 implement `FINAL_NOTE_INTRO`, `add_note`, the `_spawn_cmd` call and the CLI condition, help and docstring, 4 update the pinned texts in `test_fleet_writer_note_604.py:91` (new refusal line) and `test_fleet_note_help_1309.py:14` (new help text), 5 run: PASS, 6 the two doc lines.
**Notes:** Exact texts are in the Design section, word for word. `for_review`'s own `## Coordinator notes` block and intro stay as they are. The refusal check stays before the note-file checks, so a refused form never reads the note.

### T2 Notes and constraints go before the packet footer · Complexity 4 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/fleet.py, tests/scripts/test_fleet_final_reviewer_note_1693.py, tests/scripts/test_fleet_packet_footer_1693.py, docs/fleet.md, docs/tools.md
**Components:** 1
**LOC owned:** 120
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Est. time:** 3 min (1 component, about 120 LOC, fast tests)
**Consumes:** fleet.with_constraints(text: str, plan: str | Path | None) -> str (existing) · fleet.add_note(brief: str | Path, note: str) -> bool (T1) · fleet.FINAL_NOTE_INTRO: str (T1)
**Produces:** fleet.before_footer(text: str, block: str) -> str · fleet.with_note(text: str, note: str) -> str · fleet.add_note(brief: str | Path, note: str, plan: str | Path | None = None) -> bool
e.g. before_footer("# Review packet: X\nThis packet has 5 lines and ends with `End of packet (5 lines)`; read on.\nbody\n\nEnd of packet (5 lines)\n", "## Coordinator notes\n\nn\n") -> "# Review packet: X\nThis packet has 9 lines and ends with `End of packet (9 lines)`; read on.\nbody\n\n## Coordinator notes\n\nn\n\nEnd of packet (9 lines)\n"
e.g. before_footer("PACKET\n", "## B\n\nx\n") -> "PACKET\n\n## B\n\nx\n"
e.g. with_note(t, "  \n") -> t
**Review Focus:** `test_before_footer_examples`; `test_with_constraints_goes_before_footer`; `test_with_constraints_without_footer_unchanged_bytes`; `test_note_and_constraints_before_footer_counts_match`; `test_same_note_twice_one_block_before_footer`; `test_quoted_block_in_excerpt_does_not_count`; `test_remote_brief_holds_constraints_and_note`; `test_write_failure_keeps_original_bytes`; `test_fast_path_packet_keeps_note_before_footer`
**Test code (contracts):** new file `tests/scripts/test_fleet_packet_footer_1693.py`; `test_fleet_final_reviewer_note_1693.py` updated where T1's expectations change (the intro text, the end-of-text position). A footer is a last non-empty line matching `^End of packet \((\d+) lines\)$`; the count M of the new text is `body.count("\n") + 1 + 2` for the body before the footer (as `pt_review.py:4312` computes it); only the first occurrence of ``This packet has N lines and ends with `End of packet (N lines)` `` in the body gets M.
- `test_before_footer_examples`: the two before_footer `e.g.` lines above.
- `test_with_constraints_goes_before_footer`: a packet text with the footer and a plan with one Global constraints line: `## Global constraints` sits before `End of packet (M lines)`, the footer is the last line, M equals the new text's line count, and the head line says M.
- `test_with_constraints_without_footer_unchanged_bytes`: `with_constraints("BRIEF\n", plan)` gives the same bytes as before this task (`"BRIEF\n\n## Global constraints\n\n" + lines + "\n"`).
- `test_note_and_constraints_before_footer_counts_match`: `fleet.main(["spawn", "--role", "final-reviewer", "--brief", packet, "--note", n, ...])` on a packet built as pt_review builds it (head line, body, footer): the sent text holds constraints, then the notes block, then the footer as its last line; the footer's and the head's N equal the text's line count.
- `test_same_note_twice_one_block_before_footer`: two spawns: one notes block, the footer last, counts right.
- `test_quoted_block_in_excerpt_does_not_count`: the packet body already quotes the exact notes block inside a fenced excerpt; one spawn adds the block before the footer (2 occurrences in the text, the second just before the footer).
- `test_remote_brief_holds_constraints_and_note`: `fleet._placed` returns `"mxn"`; the `fleet.spawn` stub reads `Path(kwargs["remote_brief"]).read_text()` at call time: it holds the constraints and the note before the footer.
- `test_write_failure_keeps_original_bytes`: monkeypatch `os.replace` (as fleet calls it) to raise `PermissionError`: exit 2, `error: cannot add the note to brief` on stderr, the packet bytes unchanged, no `spawn` call.
- `test_fast_path_packet_keeps_note_before_footer`: a packet whose first line is `# Review packet: FAST PATH`: the note lands before the footer; the first line is unchanged.
**Steps:** 1 write the failing tests, 2 run: FAIL, 3 implement `before_footer` and use it in `with_constraints`; `with_note`; `add_note(brief, note, plan)` reads once, applies `with_constraints` then `with_note`, writes a temp file in the brief's folder and `os.replace`s it; `_spawn_cmd` calls `add_note(a.brief, note, orchestrator.plan_file(sd, a.plan))` alone, 4 run: PASS, 5 docs.
**Notes:** `FINAL_NOTE_INTRO` becomes `These notes add to the review packet above; review everything it lists all the same, and answer each note in a finding or a Checked: line.` `with_note` is positional: it returns the text unchanged only when the body before the footer (the whole text when there is none) already ends with the block. `for_review`'s own block stays as it is. Docs: `docs/fleet.md` line 78, after `appends FILE to F itself, once` add `, before a review packet's End of packet (N lines) line, whose counts it updates`; where docs/fleet.md describes the Global constraints a `--brief` gets, say they also go before that footer; `docs/tools.md:102`, `spawn --note` (with `--for-review` or `--package`) becomes `spawn --note` (with `--for-review`, `--package` or `--role final-reviewer --brief F`). Verify with `/Users/max/github/superlite/skills/subagent-driven-development/scripts/sl run_tests --fast tests/scripts/test_fleet_packet_footer_1693.py tests/scripts/test_fleet_final_reviewer_note_1693.py tests/scripts/test_fleet_writer_note_604.py tests/scripts/test_fleet_note_help_1309.py tests/scripts/test_fleet_brief_constraints_635.py tests/scripts/test_fleet_brief_outside_1015.py tests/scripts/test_docs_607_b139.py tests/scripts/test_docs_tools_1130.py --task T2`.

## Review Focus

Package fleet spawn note: app type CLI; categories protocol (the allowed `--note` forms and exit 2 lines), state (idempotent append, note in place before a remote start), file (unwritable or non-UTF-8 brief). Specific risk: a placed remote final reviewer copies the brief at spawn time, so the note must be in F before the first `spawn` call.

## Running-app checks

None: a CLI change, covered by the named tests.

## Self-review

Coverage: the issue's done line is `test_final_reviewer_note_reaches_sent_brief`. No placeholders. One task, no edges. Shapes: `add_note` takes the note text, not a flag.
