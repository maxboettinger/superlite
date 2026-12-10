# B6: session hooks, state folder and sl on PATH (#1795, #1799, #1812)

**Goal:** hooks/session-start skips a corrections.md frontmatter block as the Python readers do (#1795) and puts a folder holding only `sl` on the Bash tool's PATH (#1799); hooks/superlite-state.sh picks the folder `state.resolve()` picks after it rejects an inherited SUPERLITE_STATE_DIR or binding, probe folders included (#1812).
**Architecture:** three bash changes, each pinned by a new pytest file that drives the hook through subprocess. session-start: a frontmatter skip inside `add_corrections`, and one guarded PATH line beside the SUPERLITE_SESSION_ID export, pointing at a new folder `skills/subagent-driven-development/shim/` whose only file `sl` execs the launcher. superlite-state.sh: `_sl_foreign` gains the probe branch of `state.foreign_project`, and step 4 uses the cwd after a rejection. Docs follow each change.
**Tech stack:** bash (builtins), pytest via `sl run_tests`.
**Spec:** .superlite/spec-b6.md
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Batch files: hooks/session-start, hooks/superlite-state.sh, docs/hooks.md, skills/subagent-driven-development/scripts/state.py (no change planned). Also edited (no started batch holds them): AGENTS.md, docs/tools.md, the new skills/subagent-driven-development/shim/sl, and the test files each task Owns.
- docs/hooks.md is append-only: add lines at the end of the file; never reorder, rewrite or delete an existing line (another batch appends too).
- Never edit hooks/hooks.json, hooks/final-review-check, hooks/record-human-reply, docs/fleet.md, run_tests.py, finish.py or compact_text.py (other batches hold them).
- Every changed or new hook line keeps the trailing `# O(...)` comment the existing lines carry. The hooks stay bash builtins on the normal path: no new spawned process (superlite-state.sh's existing `cd -P` subshells on its slow path excepted). LF line endings; hooks/session-start uses `printf`, never a heredoc.
- Verify with `<abs sl> run_tests --fast <files> --task Tn --plan .superlite`, then run the printed `wait:` line in the foreground.
- Standing note from main: Run the unit layer through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`, once per batch. While editing, run only the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. Other projects' test runs share this machine. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a full run whose tree a green test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /home/max/github/superlite/.claude/worktrees/superlite-b6-session-hooks-state-and-path/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

Ruling: the hook mirrors `corrections._frontmatter` with bash pattern trimming; the closing line's right trim covers `[[:space:]]` (space, tab, CR, VT, FF), not Python's rarer Unicode spaces (because a corrections file with an NBSP after `---` does not occur, and an exact Unicode list costs a slower loop) (lead's ruling).
Ruling: the shim folder is `skills/subagent-driven-development/shim/`, beside the launcher's skill, not a new root folder (because the strict validate refuses only the root `bin/`, and a harness that copies the skills folder gets the shim too); its `sl` is an exec wrapper, not a symlink (the launcher finds its tools from its own folder, and a symlink breaks that) (lead's ruling).
Ruling: the PATH line is written for every start that writes SUPERLITE_SESSION_ID (startup, clear, compact; a T3 child and a fleet worker too), from the hook's own path by string operations; a root that is not `/`-absolute after joining a relative `$0` to `$PWD` (a Windows drive-letter path) gets no PATH line (because a `C:` entry breaks PATH under Git Bash and no spawn may resolve it) (lead's ruling).
Ruling: after a rejection the hooks follow `state.resolve()` to the cwd's `.superlite`, so a guard gates the run the `sl` tools act on; this reverses B532's "hooks keep the variable for a probe folder" clause (because #1812 asks for agreement, and B532 declined the mirror only because step 4 still landed in the launch folder) (lead's ruling).
LAYERS: unit, headless, tui, bench

## Main diagram

```mermaid
flowchart LR
  SS["hooks/session-start"] -->|"add_corrections: skip --- block"| C["corrections lines in context"]
  SS -->|"guarded PATH line"| E["CLAUDE_ENV_FILE"]
  E -->|"sourced before each Bash call"| B["bare sl"]
  B --> SH["skills/.../shim/sl"] -->|"exec"| L["skills/.../scripts/sl"]
  ST["hooks/superlite-state.sh"] -->|"steps 1, 3 reject: probe or foreign"| R{"rejected?"}
  R -->|"yes"| CW["cwd/.superlite"]
  R -->|"no"| LA["launch/.superlite"]
```

## File structure

- hooks/session-start: frontmatter skip in `add_corrections` (T1); PATH line (T2).
- docs/tools.md: corrections row loses the session-start clause (T1).
- tests/scripts/test_session_start_corrections_frontmatter_1795.py: hook cases and parity with `corrections.lines` (T1).
- hooks/superlite-state.sh: probe branch in `_sl_foreign`, cwd in step 4 after a rejection, header comment (T3).
- tests/regression/test_state_hook_order.py: the two probe tests flip to the new rule (T3).
- tests/regression/test_state_hook_rejected_1812.py: rejection cases, hook equals resolve() (T3).
- skills/subagent-driven-development/shim/sl: exec wrapper (T2).
- AGENTS.md, tests/scripts/test_sl_launcher_path_1599.py, tests/scripts/test_session_state.py: the PATH behaviour (T2).
- tests/scripts/test_session_start_sl_path_1799.py: PATH line cases (T2).
- docs/hooks.md: one appended line each (T3, then T2).

## Task graph

```mermaid
flowchart LR
  T1[corrections frontmatter skip]
  T3[hook state after rejection]
  T2[sl on the Bash PATH]
  %% taskgraph
  T1 --> T2
  T3 --> T2
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T3 hook state after rejection :t3, 0, 114s
  T2 sl on the Bash PATH :t2, 114, 132s
  section lane 2
  T1 corrections frontmatter skip :t1, 0, 101s
```

critical path: T3 → T2 (4.1 min) · peak width 2 · predicted build 4.1 min · predicted total ≈ 10.7 min

## session-start corrections

**Probe entry:** none (bash hook; tests run it through subprocess)

### T1 corrections frontmatter skip · Complexity 2 (O-1) · Est. context 30k
**Owns:** hooks/session-start, docs/tools.md, tests/scripts/test_session_start_corrections_frontmatter_1795.py
**Components:** 1
**LOC owned:** 90
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2 min (1 component, about 90 LOC, fast tests)
**Covers:** 1
**Consumes:** corrections.lines(root: Path) -> list[str] (existing)
**Produces:** none (hook behaviour only)
**Review Focus:** encoding, state: `test_frontmatter_items_skipped` (HEADER-free file `---\ntags:\n- yaml-item\n---\n- real rule\n`: context holds `- real rule`, not `yaml-item`); `test_crlf_frontmatter_skipped` (same text with `\r\n`); `test_closing_line_trailing_blanks` (`---\n- yaml\n--- \t\n- rule\n`: only `- rule`); `test_unclosed_block_reads_all` (`---\n- a\n- b\n`: both `- a` and `- b`); `test_leading_blank_line_is_no_frontmatter` (`\n---\n- a\n---\n- b\n`: both); `test_indented_closing_line_does_not_close` (`---\n- a\n ---\n- b\n`: both, as Python: no closing line); `test_frontmatter_only_file_adds_no_head` (`---\n- a\n---\n`: no `Project corrections` head, the capture line stays); `test_frontmatter_counts_toward_cap` (frontmatter of 2,100 bytes plus `- rule`: no head); `test_main_checkout_frontmatter_skipped` (linked worktree fixture of tests/scripts/test_session_start_main_checkout_1479.py: the main file `---\n- m-yaml\n---\n- m-rule\n` adds `- m-rule`, not `m-yaml`); `test_parity_with_python_reader` (for each text above, the `- ` lines after the head equal `["- " + x for x in corrections.lines(proj)]`).
**Steps:** 1 write the test file, reusing `put`, `ctx`, `HEAD` and `CAPTURE` from tests/scripts/test_session_start_corrections.py, 2 run it: FAIL, 3 in `add_corrections`, after the size check and before the all-CR strip, replace CR LF with LF, then when the text starts with `---` plus LF walk its lines: the first later line whose right-trimmed text is `---` ends the block and the text after it is read; no such line leaves the text whole; builtins only, 4 run it plus tests/scripts/test_session_start_corrections.py and tests/scripts/test_session_start_main_checkout_1479.py: PASS, 5 docs/tools.md `corrections` row: delete ", though hooks/session-start still reads a `- ` line inside it" and name hooks/session-start among the readers that skip the block, 6 report.
**Notes:** keep the block's header comment above `add_corrections` true: it says the hook reads the file's `- ` lines; add "after a leading `---` block (#1795)".

## hook state folder

**Probe entry:** none (bash hook; tests source it through subprocess)

### T3 hook state after rejection · Complexity 4 (O-1) · Est. context 45k
**Owns:** hooks/superlite-state.sh, tests/regression/test_state_hook_order.py, tests/regression/test_state_hook_rejected_1812.py, docs/hooks.md
**Components:** 1
**LOC owned:** 150
**Tests:** fast
**Kind:** design
**Model:** opus
**Est. time:** 4 min (1 component, about 150 LOC, fast tests)
**Covers:** 3
**Consumes:** state.resolve(plan_or_dir: str | Path | None = None, strict: bool = True) -> Path (existing) · state.foreign_project(sd: str | Path) -> Path | None (existing)
**Produces:** none (hook behaviour only; `superlite_state` keeps its interface: SL_SD, SL_PROJ, SL_ENV, return 1 for another live session)
**Review Focus:** state, file: `test_foreign_env_launch_in_run` (run = fp.checkout(run) with sd = fp.run_of(run); cwd = fp.checkout(other); `hooked(cwd, env_sd=sd, launch=run)`: sh == str(cwd / ".superlite") == str(py), env == ""); `test_foreign_binding_launch_in_run` (same with the session binding to sd and sid=SID); `test_probe_env_ignored` (fp._probe: `hooked(cwd, env_sd=sd, launch=run)`: env == "", sh == str(cwd / ".superlite") == str(py)); `test_probe_binding_skipped` (fp._probe with the binding: sh == str(cwd / ".superlite")); `test_probe_launch_from_superlite_project_dir` (CLAUDE_PROJECT_DIR unset, SUPERLITE_PROJECT_DIR=run: the probe rule still applies); `test_probe_is_the_launch_folder_keeps_env` (launch = the probe itself: sh == str(sd)); `test_probe_without_launch_keeps_env` (neither variable set: sh == str(sd)); `test_nothing_rejected_keeps_launch` (no env, no binding, cwd a subfolder of the launch checkout without its own run: sh == str(launch / ".superlite"), unchanged); `test_rejected_cwd_in_plugin_skills_keeps_launch` (cwd = the real plugin's skills/subagent-driven-development, env sd of a tmp checkout, launch = that checkout: sh == str(launch / ".superlite") == str(py)); `test_rejected_cwd_owned_by_live_session_returns_1` (cwd/.superlite/session names another sid whose binding points there: superlite_state returns 1); `test_no_spawn_on_fast_path` (probe case with PATH="": err == "", no `cd -P` line).
**Steps:** 1 write tests/regression/test_state_hook_rejected_1812.py, importing `hooked`, `SID`, `BASH`, `HOOK` and `fp` from test_state_hook_order (add `launch=None` handling for "unset" through a new keyword there if needed), 2 run it: FAIL, 3 in `_sl_foreign` add the probe branch where the cwd has no git top: `<cwd>/.superlite` is a folder, neither the folder nor `${SUPERLITE_HOME:-$HOME/.superlite}` (logical, then resolved), the launch folder is CLAUDE_PROJECT_DIR else SUPERLITE_PROJECT_DIR (never the input cwd), and the cwd is not it (logical, then resolved): SL_FOREIGN=cwd, 4 in `superlite_state` set a local flag where steps 1 and 3 reject; in step 4 with the flag set and the cwd outside `<plugin root>/skills` (the plugin root is this file's folder's parent), SL_PROJ is `_sl_cwd`'s cwd, else `_sl_launch` as now; keep the live-owner check, 5 flip tests test_hook_keeps_the_env_for_a_probe_outside_git and test_hook_keeps_the_binding_for_a_probe_outside_git to the new rule (rename them `..._ignores_...`), 6 rewrite the header comment's step 4 and the "hooks keep the variable ... probe folder" clause, 7 run both test files plus tests/scripts/test_state_foreign_project_1221.py and every tests/scripts/test_block_coordinator*.py that sets CLAUDE_PROJECT_DIR: PASS, 8 append to the end of docs/hooks.md one line starting "- `superlite-state.sh`, after a rejection (#1812):" stating the probe rule and the cwd fallback and that it replaces the "a cwd outside git keeps the variable" clause of the **Which `.superlite`** paragraph, 9 report.

## sl on PATH

**Probe entry:** none (bash hook and wrapper; tests run them through subprocess)

### T2 sl on the Bash PATH · Complexity 3 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/shim/sl, hooks/session-start, docs/hooks.md, AGENTS.md, tests/scripts/test_sl_launcher_path_1599.py, tests/scripts/test_session_state.py, tests/scripts/test_session_start_sl_path_1799.py
**Components:** 2
**LOC owned:** 140
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (2 components, about 140 LOC, fast tests)
**Covers:** 2
**Consumes:** none (existing hook and launcher only)
**Produces:** none (a PATH line in CLAUDE_ENV_FILE and the shim file)
**Review Focus:** encoding, file, state: `test_env_file_puts_shim_on_path` (hook run with `{"session_id": "s1", "source": "startup"}`, CLAUDE_ENV_FILE=tmp/env.sh, CLAUDE_PLUGIN_ROOT=ROOT; then `bash -c 'PATH=/usr/bin:/bin; . "$1"; . "$1"; command -v sl; printf "%s\n" "$PATH"' _ env.sh`: first line is `<ROOT>/skills/subagent-driven-development/shim/sl`, PATH is `/usr/bin:/bin:<ROOT>/skills/subagent-driven-development/shim`, the folder once); `test_bare_sl_runs_the_launcher` (after sourcing, `sl version` exits 0 and prints ROOT); `test_sources_write_it_but_resume` (startup, clear and compact each write the line; resume leaves no env file); `test_root_with_space` (a symlink `tmp/p q` to ROOT, hook run as `bash "tmp/p q/hooks/session-start"`: `command -v sl` is `tmp/p q/skills/subagent-driven-development/shim/sl`); `test_relative_hook_path` (hook run as `bash hooks/session-start` with cwd ROOT: the line names the absolute folder); `test_builtins_only` (hook run with PATH="": the line is still written); `test_shim_folder_holds_only_sl` (the folder lists exactly `sl`, executable on POSIX); `test_shim_runs_from_its_folder` (cwd the shim folder: `bash sl version` and `bash ./sl version` exit 0).
**Steps:** 1 write tests/scripts/test_session_start_sl_path_1799.py (hook runs as in tests/scripts/test_session_start_project_dir_1116.py), 2 run it: FAIL, 3 add skills/subagent-driven-development/shim/sl (mode 755, `#!/usr/bin/env bash`, `# O(...)` comments): its folder from `${BASH_SOURCE[0]%/*}` (no slash: $PWD; relative: joined to $PWD), then `exec bash "<that folder's parent>/scripts/sl" "$@"`, with no `..` in the path, 4 in hooks/session-start, right after the SUPERLITE_SESSION_ID export (before the T3-child and fleet-worker exits), when CLAUDE_ENV_FILE is set: the folder is `<root>/skills/subagent-driven-development/shim` with root from `$0` by string operations (`${0%/*}` minus its last part; a relative `$0` joined to $PWD); only for a `/`-absolute root, append `case ":$PATH:" in *:<q>:*) ;; *) export PATH="$PATH:"<q> ;; esac` with `<q>` from `printf %q`, 5 tests/scripts/test_session_state.py::test_session_start_exports_the_hook_session_id: assert the env file's first line is the session-id line, 6 AGENTS.md: the Rules bullet's last sentence becomes "So no plugin `bin/` puts `sl` on PATH (#1599); in Claude Code, hooks/session-start appends `skills/subagent-driven-development/shim/`, which holds only `sl`, to the Bash tool's PATH (#1799)."; the feedback loop's first two sentences about `sl` become "Each `sl` in this file is the launcher `skills/subagent-driven-development/scripts/sl`. In a Claude Code session with this plugin a bare `sl` runs the installed copy (#1799). To run this checkout's copy, run `bash skills/subagent-driven-development/scripts/sl feedback add ...` in this repository." and the rest of that paragraph stays; update tests/scripts/test_sl_launcher_path_1599.py to pin the new sentences and keep its other asserts, 7 append to the end of docs/hooks.md one line: "- `session-start`, sl on PATH (#1799): every start but `resume` appends to CLAUDE_ENV_FILE a line that adds `<plugin root>/skills/subagent-driven-development/shim` (it holds only `sl`, an exec wrapper of the launcher) to the end of PATH once, so a bare `sl` works in the Bash tool; a root that is not `/`-absolute gets no line.", 8 run the new file plus tests/scripts/test_session_state.py, tests/scripts/test_sl_launcher_path_1599.py, tests/scripts/test_session_start_project_dir_1116.py, tests/scripts/test_session_start_t3.py and tests/scripts/test_session_start_corrections*.py: PASS, 9 report.

## Review Focus

- T1: the 2,048-byte cap still counts the whole file; a file without a closing line reads every `- ` line, as `corrections.lines` does; the main checkout's file goes through the same skip.
- T3: a session whose cwd is its launch folder, or whose env and binding are honoured, resolves exactly as before; no new process spawn on the fast path; the guard tests still pass.
- T2: the PATH line adds the folder once however often the file is sourced, keeps an existing PATH first, and survives a root with a space; the shim works from any cwd.

## Self-review

Coverage: spec 1 is T1, spec 2 is T2, spec 3 is T3. No placeholders. Edges: T2 shares hooks/session-start with T1 and docs/hooks.md with T3, so it runs after both. Every task names its fields. No running-app checks: nothing has a UI.
