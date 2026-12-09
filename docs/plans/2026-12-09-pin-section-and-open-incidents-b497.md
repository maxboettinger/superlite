# B497: the Pin section from pt_review.cmd_packet; finish counts open incidents as the packet does (#1550, #1556)

**Goal:** `sl pt_review packet` and `sl plan_tools packet` both write review packet section 0d from inside `pt_review.cmd_packet` (#1550), and `finish.open_incidents` applies the `pt_review.open_entries` rule that `incident resolve` uses, so a `partial` resolution is open and entries before a location's newest resolution are closed (#1556). The packet's repeated-finding display and the outdated-failure filter stay outside #1556.
**Architecture:** two independent edits to existing flows. T1 moves the Pin section into `cmd_packet` (it calls `plan_tools.pin_section` and builds the section with the packet, so the line count needs no rewrite) and deletes `plan_tools.splice_pin`, `plan_tools.pin_packet` and their call in `plan_tools.main`. T2 replaces finish's own open filter with `pt_review.open_entries`.
**Tech stack:** Python 3 stdlib (every code line in the scripts carries its `# O(...)` comment), pytest through `sl run_tests`.
**Spec:** this file, section Design; issues #1550 and #1556.
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/finish.py, skills/subagent-driven-development/scripts/plan_tools.py, skills/subagent-driven-development/scripts/pt_review.py, plus the test files each task owns. docs/tools.md is held by another batch: do not edit it.
- A plan without a `**Pin:**` header line gives a byte-identical packet, as before, and no `pin:` stdout line.
- `uv run ruff check` and `uv run ty check` pass on the changed scripts.
- Standing note from main (follow it): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b497-pin-section-and-open-incidents/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

## Design

Understanding: B478 put the Pin section in from `plan_tools.main` after `pt_review.main` wrote the packet (pt_review.py was held then), so `sl pt_review packet` called directly has none, and `splice_pin` rewrites the head's and the End line's counts. B481 gave `incident resolve` and the packet one open rule (`pt_review.open_entries`); finish.py still keeps its own: a `partial` resolution reads as closed, and entries logged before a location's newest resolution still count.

#1550 (T1):
- `cmd_packet` calls `plan_tools.pin_section(Path(a.spec if a.inline else a.plan), root, a.base, ledger)` (lazy import, as `load_coverage` is imported there; ledger as cmd_packet reads it: `a.ledger`, else `<root>/.superlite/progress.md`). The report's lines join `front` after section 0c, before the `a.max_tokens is None` cap growth, so they sit right before `## 1. Open incidents`, count toward the size cap as the other front sections do, and the N_TOKEN count includes them.
- After the cut-code step (same order as the splice), with `report.open + report.ruled > 0`, the new pure helper `pin_head(parts, report)` rewrites the head as `splice_pin` did: a `# Review packet: FAST PATH` title becomes `# Review packet: REVIEW REQUIRED (pin changed)`; a `Nothing is open:` line becomes `Open items: K pin file(s) changed after the pin, missing or without a pin point; R ruled (section 0d).`; any other line starting `Nothing is open` or `Open items: ` gains ` Pin: K open, R ruled (section 0d).`. `fast` turns False when the title flipped.
- stdout: the `wrote` line reports the packet as written (`FAST PATH` only when its title says so; else `N open item(s)` with N counting the pin's open files too); the documented `pin: F file(s), K open, R ruled` line (plus `; FAST PATH withdrawn: REVIEW REQUIRED (pin changed)` when the pin flipped the title) stays the last stdout line, printed only when the plan has a `**Pin:**` line. F is `len(plan_tools.pin_files(plan text))`.
- Deleted (no caller left; grep over skills, hooks, agents, commands, docs and .pi names only the B478 plan): `plan_tools.splice_pin`, `plan_tools.pin_packet`, the `pin_packet(argv)` call in `plan_tools.main`.

#1556 (T2): `finish.open_incidents` keeps its gone-file and ledger-ruled drop and its `_stale` filter (a malformed summary keeps an incident open), then returns `pt.open_entries(entries, [])`. The `_logged_open` fallback (pt_review not importable) stays as it is.

Rulings (lead's):
- Ruling: the Pin section is built inside cmd_packet, not spliced, so both entry points share one code path and no line count is rewritten; `pin_head` keeps the head rewrite testable without a git repo.
- Ruling: plan detail `contracts`: two bounded edits, and test_pin_packet_1514.py already holds the git fixtures the new tests reuse.
- Ruling: tests/scripts/test_pin_packet_1514.py, tests/scripts/test_plan_tools.py and tests/scripts/test_finish_open_incidents.py are edited here (held by no started batch); the docs/tools.md row `plan_tools packet Pin section (#1514)` is a follow-up, since B496 holds docs/tools.md.
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  PT["sl plan_tools packet"] --> M["pt_review.main"]
  PR["sl pt_review packet"] --> M
  M --> CP["cmd_packet"]
  CP --> PS["plan_tools.pin_section"]
  CP --> PH["pin_head"]
  CP --> OUT["review-packet.md with section 0d"]
  F["finish.summary"] --> OI["finish.open_incidents"]
  OI --> OE["pt_review.open_entries"]
```

## File structure

- skills/subagent-driven-development/scripts/pt_review.py: cmd_packet builds section 0d; new `pin_head`.
- skills/subagent-driven-development/scripts/plan_tools.py: `splice_pin`, `pin_packet` and their call removed; `pin_section` stays.
- skills/subagent-driven-development/scripts/finish.py: `open_incidents` uses `open_entries`.
- tests/scripts/test_pin_packet_1514.py, tests/scripts/test_plan_tools.py, tests/scripts/test_finish_open_incidents.py: tests.

## Task graph

```mermaid
flowchart LR
  T1[pin section in cmd_packet]
  T2[finish open rule]
  T3[plan pass fixes to T1]
  T4[docs row for the Pin section]
  %% taskgraph
  T1 --> T3
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 Pin section built in cmd_packet :t1, 0, 947s
  T3 Pin section in front wrote line and p :t3, 947, 939s
  section lane 2
  T2 finish counts open incidents as the p :t2, 0, 925s
  section lane 3
  T4 docs/tools.md Pin section row :t4, 0, 919s
```

critical path: T1 → T3 (31.4 min) · peak width 3 · predicted build 31.4 min · predicted total ≈ 60.3 min

## Packet

### T1 Pin section built in cmd_packet · Complexity 4 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/pt_review.py, skills/subagent-driven-development/scripts/plan_tools.py, tests/scripts/test_pin_packet_1514.py, tests/scripts/test_plan_tools.py
**Components:** 1
**LOC owned:** 110
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (1 component, about 110 LOC, fast tests)
**Consumes:** plan_tools.pin_section(plan_path: Path, root: Path, base: str | None, ledger: Path) -> PinReport (existing) · plan_tools.pin_files(text: str) -> list[str] (existing)
**Produces:** pt_review.pin_head(parts: list[str], report: PinReport) -> list[str]
e.g. pin_head(["# Review packet: FAST PATH", "Nothing is open: x"], PinReport(L, 1, 0)) -> ["# Review packet: REVIEW REQUIRED (pin changed)", "Open items: 1 pin file(s) changed after the pin, missing or without a pin point; 0 ruled (section 0d)."]
e.g. pin_head(["# Review packet: REVIEW REQUIRED", "Open items: 2 (x)."], PinReport(L, 0, 1)) -> ["# Review packet: REVIEW REQUIRED", "Open items: 2 (x). Pin: 0 open, 1 ruled (section 0d)."]
**Review Focus:** state (title and status line rewritten once, in the splice's order after the cut-code step); file (exactly one `## 0d.` heading through both entry points); encoding (line counts).
**Test code (contracts):** in tests/scripts/test_pin_packet_1514.py; the `test_splice_*` tests move to `pin_head` with the same inputs and expected title and status lines (fake_packet's lines as `parts`; the line-count assertions go to the packet tests below); test_packet_command keeps its assertions.
- `test_direct_pt_review_packet_has_pin_section(pinned, capsys)`: after `append_line(repo)`, `pt_review.main(packet_args(...)) == 0`; the packet has exactly one line starting `## 0d. Pin`, and its block ends right before the `## 1. Open incidents` line; line 1 is `# Review packet: REVIEW REQUIRED (pin changed)`; the last stdout line is `pin: 1 file(s), 1 open, 0 ruled; FAST PATH withdrawn: REVIEW REQUIRED (pin changed)`; with n = len(text.splitlines()), `This packet has {n} lines` is in the text and it ends `End of packet ({n} lines)\n`.
- `test_both_entry_points_write_one_identical_packet(pinned)`: after `append_line(repo)`, the packet from `plan_tools.main` equals the one from `pt_review.main` byte for byte, and `text.count("\n## 0d. Pin") == 1`.
- `test_ruled_pin_flips_fast_path(pinned)`: after `append_line(repo)` and a ledger line `- Ruling: pin tests/test_a.py - renamed`, line 1 is `# Review packet: REVIEW REQUIRED (pin changed)` and the head holds `Open items: 0 pin file(s) changed after the pin, missing or without a pin point; 1 ruled (section 0d).`
- `test_open_incident_gains_pin_clause(pinned)`: with one open incident `{"file": "src/a.py", "line": 1, "kind": "exception", "resolution": "open", "context": "boom", "agent": "package-reviewer"}` in `.superlite/incidents.jsonl` and `append_line(repo)`, the head's `Open items: 1 (` line ends ` Pin: 1 open, 0 ruled (section 0d).`
- `test_no_pin_line_prints_nothing(repo, capsys)`: a plan without `**Pin:**`: no `## 0d.` in the packet and no stdout line starting `pin:`.
- tests/scripts/test_plan_tools.py `test_review_subcommands_route_to_pt_review`: drop the `fake.build_parser` line and its comment (pin_packet is gone).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** the old splice's fallback positions (`## 4. Test summary`, End line) are not needed: cmd_packet always writes section 1. Keep `PinReport`, `PIN_HEAD` and `pin_section` in plan_tools.py; type `pin_head`'s report as `Any` or import `PinReport` only under `TYPE_CHECKING` to avoid an import cycle.

### T3 Pin section in front, wrote line and pin count (plan pass) · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/pt_review.py, skills/subagent-driven-development/scripts/plan_tools.py, tests/scripts/test_pin_packet_1514.py
**Components:** 1
**LOC owned:** 80
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2.5 min (1 component, about 80 LOC, fast tests)
**Consumes:** pt_review.pin_head(parts: list[str], report: PinReport) -> list[str] (T1)
**Produces:** none (fixes to T1's code from the plan pass: plan-1-sol-4, sol-5, sol-6, sol-8, astra-4, astra-5)
**Review Focus:** state (the `wrote` line and `fast` agree with the written title); file (section 0d counts toward the size cap).
**Test code (contracts):** in tests/scripts/test_pin_packet_1514.py:
- `test_wrote_line_after_pin_only_flip(pinned, capsys)`: after `append_line(repo)`, `pt_review.main(packet_args(...)) == 0`; the stdout line starting `wrote ` ends `- 1 open item(s)` and holds no `FAST PATH`.
- `test_wrote_line_counts_pin_and_incident(pinned, capsys)`: with the one open incident of `test_open_incident_gains_pin_clause` and `append_line(repo)`, the `wrote ` line ends `- 2 open item(s)`.
- `test_inline_spec_pin_and_custom_ledger(pinned, capsys)`: `.superlite/design.md` holds `**Pin:** tests/test_a.py` and a `## 1. Intent` section; a custom ledger `custom/ledger.md` holds `- start <base>` and `- Ruling: pin tests/test_a.py - renamed`; after `append_line(repo)`, `pt_review.main(["packet", "--inline", "--spec", <design>, "--root", <repo>, "--base", <base>, "--ledger", <ledger>, "--out", <out>, "--wait-timeout", "1"]) == 0`; line 1 is `# Review packet: REVIEW REQUIRED (inline build)`; exactly one `## 0d. Pin` line; the head's `Open items: ` line ends ` Pin: 0 open, 1 ruled (section 0d).`; the last stdout line is `pin: 1 file(s), 0 open, 1 ruled`.
- `test_pin_count_survives_a_failed_check(repo, capsys)`: a plan with `**Pin:** tests/test_a.py, tests/test_b.py` and a ledger line `- commit T1 deadbeefde pin`: the last stdout line starts `pin: 2 file(s), 1 open, 0 ruled`.
- `test_pin_section_counts_toward_the_cap(pinned)`: `plan_tools.pin_section(...)` on the pinned repo returns a report with `files == 1`; and a packet with `--max-tokens 2000` keeps every line of that report whole, right before `## 1. Open incidents`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** compute the report where cmd_packet builds `front` (before `if a.max_tokens is None: cap += ...`) and add `pin_report.lines` to `front` after section 0c, so it counts toward the cap and needs no insert search; keep `pin_head` after the cut-code step. Set `fast = False` when pin_head changed the title, and count `pin_report.open` into the `wrote` line's open items (the head's `Open items: N (...)` line keeps its N). Add `files: int = 0` as the last `PinReport` field, set to `len(pins)` on every pin_section return that has pins, and print it in the `pin:` line instead of re-reading the plan.

## Finish

### T2 finish counts open incidents as the packet does · Complexity 2 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/finish.py, tests/scripts/test_finish_open_incidents.py
**Components:** 1
**LOC owned:** 50
**Tests:** fast
**Kind:** mechanical
**Model:** haiku
**Est. time:** 1.5 min (1 component, about 50 LOC, fast tests)
**Consumes:** pt_review.open_entries(entries: list[dict[str, Any]], runs: list[dict[str, Any]]) -> list[dict[str, Any]] (existing)
**Produces:** none (finish.open_incidents keeps its signature)
**Review Focus:** state (a `partial` resolution is open; entries before a location's newest resolution are closed).
**Test code (contracts):** in tests/scripts/test_finish_open_incidents.py, with the file's `entry()` helper and a log written as JSON lines:
- `test_partial_resolution_counts_as_open`: log `[entry(resolution="partial")]`: `len(finish.open_incidents(log)) == 1` (before: 0).
- `test_entries_before_newest_resolution_are_closed`: log `[entry(context="old"), entry(resolution="fixed"), entry(context="new")]`: the contexts of `finish.open_incidents(log)` are `["new"]` (before: `["old", "new"]`).
- `test_newest_resolved_location_has_none`: log `[entry(), entry(resolution="fixed")]`: `finish.open_incidents(log) == []`.
- `test_finish_matches_open_entries`: log `[entry(file="a.py", resolution="partial"), entry(file="b.py"), entry(file="b.py", resolution="wontfix"), entry(file="c.py", kind="verified"), entry(file="d.py", context="x"), entry(file="d.py", resolution="accepted"), entry(file="d.py", context="y")]`: the `(file, context)` pairs are `[("a.py", "boom"), ("d.py", "y")]`.
- Remove the autouse `superseded_double` fixture: finish no longer calls `pt_review.superseded` (its other callers live in pt_review.py and keep their own tests in test_pt_review_noise_batch.py).
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** in `open_incidents`, after `entries = [e for e in entries if not _stale(pt, e, summary)]`, return `pt.open_entries(entries, [])` and drop `gone = pt.superseded(entries)` and the old filter. Update the docstring: a location's entries count only after its newest resolved entry; a resolution outside pt_review.RESOLVED (`partial` too) is open.

## Docs

### T4 docs/tools.md Pin section row · Complexity 1 (O-1) · Est. context 20k
**Owns:** docs/tools.md
**Components:** 1
**LOC owned:** 4
**Tests:** fast cmd=uv run --group dev python -m pytest tests/scripts/test_docs_pin_gate_1514.py -q -p no:cacheprovider
**Kind:** mechanical
**Model:** haiku
**Est. time:** 1 min (1 component, 4 LOC, fast tests)
**Consumes:** none (prose)
**Produces:** none (docs)
**Review Focus:** none (docs; test_docs_pin_gate_1514.py test_tools_rows keeps its phrases)
**Test code (contracts):** `test_tools_rows` in tests/scripts/test_docs_pin_gate_1514.py passes unchanged.
**Steps:** 1 edit the row, 2 run the cmd= test: PASS
**Notes:** B496 shipped, so no started batch holds docs/tools.md now (lead's ruling). In the row `| plan_tools packet Pin section (#1514) |` replace exactly these four sentences, nothing else:
- `With a `**Pin:**` header, `sl plan_tools packet` adds `## 0d. Pin` to the review packet after `pt_review` writes it.` becomes `With a `**Pin:**` header, `pt_review.cmd_packet` adds `## 0d. Pin` to the review packet, so `sl pt_review packet` and `sl plan_tools packet` write the same packet (#1550).`
- `The section goes before `## 1. Open incidents` (else `## 4. Test summary`, else the final `End of packet` line), and both `End of packet (N lines)` counts grow by its lines.` becomes `The section follows section 0c, right before `## 1. Open incidents`, and counts toward the size cap and both `End of packet (N lines)` counts.`
- `stdout gets `pin: F file(s), K open, R ruled`, plus `; FAST PATH withdrawn: REVIEW REQUIRED (pin changed)` when the title changed; the exit code stays `pt_review`'s.` becomes `The last stdout line is `pin: F file(s), K open, R ruled`, plus `; FAST PATH withdrawn: REVIEW REQUIRED (pin changed)` when the title changed; the `wrote` line then counts the K open pin files among its open items and says `FAST PATH` only when the written title does.`
- `` `sl pt_review packet` called directly has no Pin section, and a plan without `**Pin:**` gets a byte-identical packet.`` becomes `A plan without `**Pin:**` gets the same packet as before and no `pin:` line.`

## Review Focus

Package scripts (CLI): protocol (the `packet` argv through both entry points), state (title, status line, fast path), file (one Pin section), encoding (line counts). Probe entry: none (cmd_packet needs a git repo, a plan and a ledger; its cases are the named tests above).
**Probe entry:** none (the cases are named tests in T1 and T2)

## Self-review

Every requirement of #1550 and #1556 maps to T1 or T2; no edges (disjoint files); measurable fields filled; no placeholders.
