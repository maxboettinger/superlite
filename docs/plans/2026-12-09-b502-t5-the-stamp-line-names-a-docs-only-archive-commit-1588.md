# B502 T5: the stamp line names a docs-only archive commit (#1588)

**Goal:** when the archive commit `sl finish` makes changed only docs (`*.md` or `docs/`) and the project's `ci_docs_only` rule is on, the `stamp:` line says so and names the parent commit's green stamp as enough for the ship tool (#1588, owner comment of 2026-12-09).
**Architecture:** one change in finish.py `stamp_line` (committed state) plus one private helper; docs/tools.md's `finish` row names it. No new module.
**Tech stack:** Python 3.11+, pytest through `sl run_tests`; ruff ANN/PYI and ty gates (tests/scripts/test_ruff_check_1360.py, test_ty_check_1356.py).
**Spec:** .superlite/spec.md
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this task may touch: skills/subagent-driven-development/scripts/finish.py, docs/tools.md (the `finish` row only), tests/scripts/test_finish_archive_commit_1175.py (pinned stamp text), and the new tests/scripts/test_finish_stamp_docs_only_1588.py. Never edit testcmd.py, ship_tool.py, suite_stamp.py or any other file; import from them.
- Every edited or new product line keeps a trailing `# O(...)` comment like its neighbours; new functions get a type-annotated signature (ruff ANN, ty).
- Keep every documented behaviour not named below. The other `stamp:` texts (`failed`, `checkpoints`, `unchanged`/`none`, no ship tool, no ship gate) stay byte-identical; the committed text `stamp: the archive commit <sha10> is newer than every full run; <tool> ship needs a stamp for HEAD's exact tree: run <cmds> in <root> now and commit nothing after it (#1175)` stays byte-identical whenever the archive commit is not docs only.
- Standing note from main (follow it): This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b502-finish-archive-and-report/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

## Design

The ship tool (`maxapp ship`, max-core `tools/maxapp` `stamp_base` and `capabilities/lib/docs-only`) accepts the green stamp of a first-parent ancestor for HEAD when every path changed from it to HEAD ends in `.md` or starts with `docs/` (names relative to the git top level, as `git diff --name-only` lists them) and the project's `.maxapp` does not set `ci_docs_only=no` (default `yes`).

Ruling: finish checks only the archive commit's own files: `git -C <root> diff-tree --no-commit-id --name-only -r -z --no-renames <sha>` (top-level-relative names, so a nested app root keeps the ship tool's `docs/` meaning). It is docs only when that lists at least one file and each one ends in `.md` or starts with `docs/`, and `testcmd.read_maxapp(root).get("ci_docs_only", "yes")` is not `no`. A git error, an empty list or an unknown sha is not docs only (the old line stays). (superseded by T6: `ci_docs_only` is read as maxapp-get reads it, from the top-level marker file)
Ruling: finish does not look for stamp files; the ship tool decides. The docs-only line names the archive commit's first parent (`git rev-parse <sha>^`); when that fails, the old line stays.

The docs-only committed line, one line:
`stamp: the archive commit <sha10> changed only docs (*.md or docs/; ci_docs_only is on): <tool> ship accepts the green <cmds> stamp of its parent <parent10>, or of an earlier first-parent commit with only docs changed since; with no such stamp run <cmds> in <root> now and commit nothing after it (#1175, #1588)`
Ruling: plan pass (astra, sol; 14 findings): astra-1/sol-1, astra-2/sol-3, astra-3/sol-2, astra-5/sol-5, astra-6, sol-6 and sol-7 became fix task T6 (T5 was dispatched); astra-4/sol-4 and astra-7 rejected - lead's ruling.

## Main diagram

```mermaid
flowchart LR
  AL["finish.archive_lines"] -->|"committed sha"| SL["finish.stamp_line"]
  SL --> DO["finish._docs_only_parent"]
  DO -->|"diff-tree, rev-parse"| G["git"]
  DO -->|"ci_docs_only"| T["testcmd.read_maxapp"]
```

## File structure

- skills/subagent-driven-development/scripts/finish.py: new private `_docs_only_parent(root, sha, kv)`; `stamp_line` committed branch uses it.
- docs/tools.md: the `finish` row names the docs-only stamp line.
- tests/scripts/test_finish_stamp_docs_only_1588.py (new); tests/scripts/test_finish_archive_commit_1175.py (its `stamp` helper pins the docs/plans archive commit, which is now docs only).

## Task graph

```mermaid
flowchart LR
  T5[docs-only stamp line]
  T6[stamp line follows the ship tool's lookup]
  %% taskgraph
  T5 --> T6
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T5 the stamp line names a docs-only arch :t5, 0, 303s
```

critical path: T5 (5.0 min) · peak width 1 · predicted build 5.0 min · predicted total ≈ 19.9 min

## Section: finish

### T5 the stamp line names a docs-only archive commit · Complexity 2 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/finish.py, docs/tools.md, tests/scripts/test_finish_stamp_docs_only_1588.py, tests/scripts/test_finish_archive_commit_1175.py
**Components:** 1
**LOC owned:** 60
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** testcmd.read_maxapp(root: Path) -> dict[str, Any] (existing) · ship_tool.name() -> str | None (existing) · finish.stamp_line(root: Path, sha: str, state: str = "committed") -> str (existing)
**Produces:** finish._docs_only_parent(root: Path, sha: str, kv: dict[str, Any]) -> str | None
- e.g. _docs_only_parent(r, <sha of a commit changing docs/plans/p.md and docs/plans/p.build-report.json>, {}) -> "<full sha of its parent>"
- e.g. _docs_only_parent(r, <sha of a commit changing plans/p.md>, {}) -> "<full sha of its parent>" (a markdown file anywhere counts)
- e.g. _docs_only_parent(r, <sha of a commit changing plans/p.build-report.json>, {}) -> None
- e.g. _docs_only_parent(r, <docs-only sha>, {"ci_docs_only": "no"}) -> None
- e.g. _docs_only_parent(r, "abc1234", {}) -> None
**Review Focus:** `test_docs_only_archive_names_parent_stamp`; `test_json_outside_docs_keeps_old_line`; `test_nested_root_uses_toplevel_names`
**Test code:** tests/scripts/test_finish_stamp_docs_only_1588.py (a real git repo in tmp, set up like tests/scripts/test_finish_archive_commit_1175.py's `repo` fixture; `.maxapp` with `test_paths=Sources`; `ship_tool.name` monkeypatched to return "maxapp" if the existing tests do so, else as they configure it):
- `test_docs_only_archive_names_parent_stamp`: commit A touches `Sources/a.swift`; commit B touches `docs/plans/p.md` and `docs/plans/p.build-report.json`; `finish.stamp_line(root, B)` equals the Design's docs-only line with B[:10], A[:10], `maxapp ship`, `maxapp test` and `root`.
- `test_markdown_outside_docs_counts`: B touches only `plans/p.md` -> the docs-only line.
- `test_json_outside_docs_keeps_old_line`: B touches `plans/p.md` and `plans/p.build-report.json` -> the old `is newer than every full run` line, byte-identical.
- `test_ci_docs_only_no_keeps_old_line`: `.maxapp` adds `ci_docs_only=no` -> the old line; `ci_docs_only="no"` (quoted) too.
- `test_unknown_sha_keeps_old_line`: sha `abc1234` -> the old line.
- `test_nested_root_uses_toplevel_names`: `.maxapp` in `app/` and root `app/`; B touches `app/docs/x.md` (a `.md`: docs only) and, in a second case, `app/docs/x.json` -> old line (the name is `app/docs/x.json`, not under top-level `docs/`).
- test_finish_archive_commit_1175.py: its archive commits touch only docs/plans files, so its `stamp` helper expects the docs-only line with the archive commit's parent; keep one case that pins the old line (an archive whose files are not all docs, or `ci_docs_only=no` in its `.maxapp`).
- docs/tools.md `finish` row: after the `stamp:` sentence add one sentence: when the archive commit changed only `*.md` or `docs/` paths and `.maxapp` does not set `ci_docs_only=no`, the line says the archive commit changed only docs and names its parent's green stamp as enough for the ship tool (#1588). Run `sl run_tests --fast tests/scripts/test_docs_1175_finish_order.py tests/scripts/test_docs_b67_review_finish.py --task T5` after the edit.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS (`sl run_tests --fast tests/scripts/test_finish_stamp_docs_only_1588.py tests/scripts/test_finish_archive_commit_1175.py tests/scripts/test_finish_stamp_none_1246.py tests/scripts/test_finish_archive_1560_1571_1572.py tests/scripts/test_commit_trailers_claims_1218.py tests/scripts/test_docs_1175_finish_order.py tests/scripts/test_docs_b67_review_finish.py --task T5`)
**Notes:** `stamp_line` passes the `kv` it already read to `_docs_only_parent`; the helper runs git with `capture_output=True, text=True` and returns None on `OSError` or a non-zero exit. Split the `-z` output on `\0` and drop empty names. Keep the old committed line as the fallback, byte-identical.

### T6 the stamp line follows the ship tool's lookup · Complexity 2 (O-1) · Est. context 30k
**Owns:** skills/subagent-driven-development/scripts/finish.py, docs/tools.md, tests/scripts/test_finish_stamp_docs_only_1588.py, tests/scripts/test_finish_archive_commit_1175.py, tests/scripts/test_docs_1175_finish_order.py
**Components:** 1
**LOC owned:** 60
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** finish._docs_only_parent(root: Path, sha: str, kv: dict[str, Any]) -> str | None (T5) · testcmd.tool_file() -> str | None (existing) · finish.stamp_line(root: Path, sha: str, state: str = "committed") -> str (existing)
**Produces:** finish._docs_only_parent(root: Path, sha: str) -> str | None (T5's helper without `kv`; it reads `ci_docs_only` itself)
- e.g. _docs_only_parent(r, <docs-only sha>) with top-level `.maxapp` `ci_docs_only=no` -> None
- e.g. _docs_only_parent(r, <docs-only sha>) with top-level `.maxapp` `ci_docs_only="no"` (quoted) -> "<full sha of its parent>" (maxapp-get keeps the quotes, so the rule stays on)
- e.g. _docs_only_parent(r, <docs-only sha>) with `ci_docs_only=no` then `ci_docs_only=yes` -> None; the reverse order -> "<parent sha>" (the first occurrence wins)
- e.g. _docs_only_parent(r / "app", <docs-only sha>) with `app/.maxapp` `ci_docs_only=no` and no top-level marker -> "<parent sha>" (only the top-level marker counts)
- e.g. _docs_only_parent(r, <sha of an empty commit>) -> None
**Review Focus:** `test_quoted_no_keeps_rule_on`; `test_first_key_wins`; `test_toplevel_marker_governs_nested_root`; `test_non_utf8_markdown_name`
**Test code:** plan-pass findings astra-1/sol-1, astra-2/sol-3, astra-3/sol-2, astra-5/sol-5, astra-6, sol-6, sol-7 (tests/scripts/test_finish_stamp_docs_only_1588.py unless named):
- Wording (astra-1/sol-1, astra-6): the docs-only committed line becomes, one line: `stamp: the archive commit <sha10> changed only docs (*.md or docs/; ci_docs_only is on): <tool> ship may take the <cmds> stamp of its parent <parent10> for HEAD and checks that stamp itself; run <cmds> in <root> only when <tool> ship reports a missing stamp, and commit nothing after it (#1175, #1588)`. Update every test that pins T5's text (this file and test_finish_archive_commit_1175.py's `stamp` helper).
- `test_quoted_no_keeps_rule_on`, `test_first_key_wins` (both orders), `test_toplevel_marker_governs_nested_root` (top-level `.maxapp` `ci_docs_only=no` with root `app/` holding `app/.maxapp` `test_paths=Sources` -> the old line; top-level marker without the key and `app/.maxapp` `ci_docs_only=no` -> the docs-only line): the e.g. lines above. T5's quoted case flips: quoted `"no"` keeps the rule on, as maxapp-get reads it.
- `test_non_utf8_markdown_name`: an archive commit adding a file whose name holds byte `\xff` and ends in `.md` (create it through `os.fsencode`/bytes paths; skip on a filesystem that refuses the name) -> the docs-only line, no exception.
- `test_empty_commit_keeps_old_line` (sol-7): `git commit --allow-empty` -> the old line.
- docs/tools.md (sol-6): rewrite the `finish` row's `stamp:` sentence as one conditional: the run a test stamp needs on HEAD, unless the archive commit changed only `*.md` or `docs/` paths and the top-level `.maxapp` keeps `ci_docs_only` on, where the line names the parent's stamp for the ship tool to check (#1588). tests/scripts/test_docs_1175_finish_order.py `test_tools_finish_row_names_commit` adds `"ci_docs_only"` and `"#1588"` to its needles.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS (`sl run_tests --fast tests/scripts/test_finish_stamp_docs_only_1588.py tests/scripts/test_finish_archive_commit_1175.py tests/scripts/test_finish_stamp_none_1246.py tests/scripts/test_finish_archive_1560_1571_1572.py tests/scripts/test_commit_trailers_claims_1218.py tests/scripts/test_docs_1175_finish_order.py tests/scripts/test_docs_b67_review_finish.py --task T6`)
**Notes:** Read `ci_docs_only` as `capabilities/lib/maxapp-get` does: the marker file `testcmd.tool_file()` (`.maxapp` for maxapp) at `git -C <root> rev-parse --show-toplevel` (outside a repository: `root` itself); each line stripped of surrounding whitespace; skip blank, `#` and lines without `=`; the key is the text before the first `=` with trailing whitespace stripped; the first matching line wins; the value is the text after the first `=` with leading whitespace stripped, quotes kept; the rule is off only when the value is exactly `no`; a missing file or key means on. Run the git calls without `text=True`: split the `-z` bytes on `b"\0"` and test `endswith(b".md")` / `startswith(b"docs/")`. `stamp_line` still reads `kv` for its gates; only `ci_docs_only` moves to the top-level lookup. Superlite treats the configured ship tool as maxapp-compatible (suite_stamp.green_base reads `<tool>/test` stamps the same way), so the docs-only line applies to any tool name.

## Review Focus

Package finish (T5): app type CLI and git in a checkout; categories protocol (the pinned `stamp:` lines, the ship tool's docs-only rule mirrored exactly), file (top-level-relative names from a nested root, `-z` names with spaces), config (`ci_docs_only` default yes, quoted `no`).
**Probe entry:** none (a library function; the tests run it in tmp checkouts)

## Self-review

Coverage: #1588's owner comment (stamp side) is T5; T1-T4 (archived in docs/plans/2026-12-09-finish-archive-and-report-b502.md) cover the rest of #1558, #1560, #1571, #1572, #1580 and #1588.
