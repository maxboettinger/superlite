# Golden: keep a lead's question, probe the eval sandbox first (B493, #1632, #1633)

**Goal:** A golden row of a lead that ended `needs_decision` carries the question text, and `sl golden run` and `sl release` print it with the red line (#1632). `sl golden run --machine M` and `sl release --machine M` refuse before the first paid attempt when M lacks the tools Claude Code's sandbox needs on Linux, naming the missing tool (#1633).
**Architecture:** golden.py reads the lead's question.json in `_attempt` before the clone is removed and stores a `question` key in the row; `golden.question_lines` formats it for golden.py `main` and release.py `_golden`. golden_remote.py `ready()` gains a last step, `sandbox(label)`, which runs one shell probe on the host through the existing Herdr script runner (`fleet_remote_worker.run_script`).
**Tech stack:** Python 3.10 standard library, pytest, the repository's ruff and ty rules.
**Spec:** this document, sections D1 and D2 (issues #1632 and #1633).
**Detail:** contracts
**Wave0:** none
**Coverage:** off
**Target-min:** 11
**Max chars:** 22000

Global constraints:
- Run tests with `sl run_tests --fast <files> --task Tn`; never the whole suite on this Mac. Before DONE run `uv run ruff check <your files>` and `uv run ty check <your files>`; both must pass.
- Tests use `tmp_path` files and fakes; no test reaches a real Herdr machine, remote_tree or claude.
- New row keys are read with `.get`, since older rows and test rows lack them.
- Standing note from main: This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b493-golden-question-and-sandbox/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

## Design

### Understanding

#1632: `golden_seal.wait` returns `{"state": "needs_decision", "reason": "<abs path of the lead worktree's .superlite/question.json>"}`; `golden.score` writes `why: lead ended: needs_decision <path>`; `golden_seal.cleanup` then removes the clone that holds the file. The host side of `--machine` (`golden.py attempt`) builds its row with the same `_attempt`, so one change covers both paths.

#1633: `claude plugin eval` (the evals layer) runs in Claude Code's OS sandbox. On Linux that needs `bwrap` and `socat` (Claude Code docs, sandboxing); macOS uses Seatbelt and needs nothing. golden.py `main` and release.py already refuse with exit 2 when `golden_remote.ready(machine)` returns a reason: `golden: machine M: <why>` and `refused: machine M: <why>`.

### D1 Question in the row (#1632)

- In `_attempt`, when the lead's state is `needs_decision`, read `Path(reason)` before the `finally` cleanup with `golden.lead_question(path)`. It accepts both the `{"questions": [...]}` batch and a bare question object (`backlog_checks.as_batch`). The row gains `question`: a list of `{"header": str, "question": str, "options": [str]}` (option labels only), at most 4 questions and 4 options each, every string cut to 300 characters, newlines turned into spaces.
- A missing or unreadable file, or one with no question, adds the warn line `question not read: <reason>` and no `question` key. `why` keeps the path.
- `golden.question_lines(row)` gives one line per question: `  question: <header>: <question> (options: <l1> | <l2>)`; an empty header drops `<header>: `, no options drops the parenthesis. golden.py `main` prints them after a case's result line; release.py `_golden` prints them (stderr, `_err`) after a case's `golden <case> red:` line.
- Ruling: golden run prints the lines too, not only release (because both print the same red row and one formatter serves both).

### D2 Eval sandbox probe (#1633)

- `golden_remote.SANDBOX_PROBE` is the shell script `[ "$(uname -s)" = Linux ] || exit 0; for t in bwrap socat; do command -v "$t" >/dev/null 2>&1 || echo "missing $t"; done; exit 0`.
- `golden_remote.sandbox(label)` pushes the plugin tree (`_plugin_tree`, cached per machine, so the first attempt reuses it), runs the probe there with `rw.run_script(label, tree, SANDBOX_PROBE, f"{tree}/.superlite/golden/probe-{_token()}.out", "sl:golden probe")`, polls `rw.script_result` every `PROBE_POLL_S = 2` s up to `PROBE_S = 120` s, always closes the workspace (`rw.close_script`), and returns `sandbox_why(output)`. A non-zero exit, no result in time, or a `fr.RemoteError`, `hc.HerdrError` or `OSError` returns `eval sandbox check failed: <detail>`.
- `ready(label)` returns `sandbox(label)` once `fr.check` passed; release.py and golden.py are unchanged for this.
- Ruling: [scope] the probe runs for every `--machine` run, not only cases that touch the evals layer (because a case's layers depend on the lead's diff, unknown before the attempt).
- Ruling: [scope] a local run (no `--machine`) gets no probe (because macOS's Seatbelt needs no tools, and a local probe would refuse in the unit suite on the Linux runners, mxn and CI, which lack socat).
- Ruling: each probe leaves one `probe-<token>.out` of a few bytes in the host's plugin tree (because remote_tree has no delete verb and a fixed name could read an older probe's result).

## Main diagram

```mermaid
flowchart LR
  W["golden_seal.wait: needs_decision + path"] --> A["golden._attempt"]
  A -->|lead_question| R["row.question"]
  R --> M["golden.main print"]
  R --> RL["release._golden print"]
  G["golden.main / release --machine"] --> RD["golden_remote.ready"]
  RD --> S["golden_remote.sandbox"]
  S -->|run_script probe| H["host: uname, command -v bwrap socat"]
```

## File structure

- `skills/subagent-driven-development/scripts/golden.py`: reads the question in `_attempt`, `lead_question`, `question_lines`, prints in `main` (T1).
- `skills/subagent-driven-development/scripts/release.py`: prints the question lines after a red line (T1).
- `skills/subagent-driven-development/scripts/golden_remote.py`: the probe and `ready()`'s last step (T2).
- `tests/scripts/test_golden_question_1632.py` (T1), `tests/scripts/test_golden_sandbox_1633.py` (T2), `tests/scripts/test_golden_remote_1040.py` (T2: the ready tests that pass `fr.check` fake `sandbox`).
- `docs/tools.md`, `docs/release.md` (T3).

## Task graph

```mermaid
flowchart LR
  T1[question row]
  T2[sandbox probe]
  T3[docs]
  %% taskgraph
  T4[question hardening]
  T5[probe hardening]
  T6[docs release row]
  T1 --> T3
  T2 --> T3
  T1 --> T4
  T2 --> T5
  T3 --> T6
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 Question in the golden row :t1, 0, 993s
  T4 Harden the question reader and the ma :t4, 993, 985s
  section lane 2
  T2 Eval sandbox probe on the machine :t2, 0, 952s
  T5 Harden the sandbox probe and test it :t5, 952, 950s
  T6 Move the release row's question claus :t6, 1912, 919s
  section lane 3
  T3 Docs for both issues :t3, 993, 919s
```

critical path: T1 → T3 → T6 (47.2 min) · peak width 3 · predicted build 47.2 min · predicted total ≈ 76.2 min (target ✗ 11.0)

## Package golden

App type: CLI. Categories: file, encoding, state, protocol.

**Probe entry:** none (golden and release start paid leads and reach remote machines; their Review Focus cases are named tests in T1 and T2)

### T1 Question in the golden row · Complexity 3 · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/golden.py, skills/subagent-driven-development/scripts/release.py, tests/scripts/test_golden_question_1632.py
**Components:** 2
**LOC owned:** 140
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** D1
**Consumes:** backlog_checks.as_batch(q) (existing) · golden_seal.wait(clone) (existing)
**Produces:** golden.lead_question(path: str) -> tuple[list[dict[str, Any]], str] · golden.question_lines(row: dict[str, Any]) -> list[str]
  e.g. lead_question("/x/q.json" holding {"questions": [{"header": "Evals", "question": "Ship without evals?", "options": [{"label": "Yes", "description": "d"}, {"label": "No", "description": "d"}]}]}) -> ([{"header": "Evals", "question": "Ship without evals?", "options": ["Yes", "No"]}], "")
  e.g. lead_question("/missing/q.json") -> ([], "no such file /missing/q.json")
  e.g. question_lines({"question": [{"header": "Evals", "question": "Ship without evals?", "options": ["Yes", "No"]}]}) -> ["  question: Evals: Ship without evals? (options: Yes | No)"]
**Review Focus:** file: a missing, empty, non-JSON or non-object question.json gives ([], reason) and no crash; encoding: newlines in a question become spaces, a 1000-character question is cut to 300; state: the file is read before `seal.cleanup`; protocol: release's existing red, NOT RUN and busy lines are unchanged.
**Test code (contracts):**
- `test_lead_question_batch`: the first e.g. line above, from a `tmp_path` file.
- `test_lead_question_bare_object`: a file holding one bare `{"header": "H", "question": "Q?", "options": [{"label": "A"}]}` gives `([{"header": "H", "question": "Q?", "options": ["A"]}], "")`.
- `test_lead_question_missing_and_bad`: a missing path gives `([], <reason naming the path>)`; a file holding `not json` and one holding `[]` each give `[]` and a non-empty reason.
- `test_lead_question_caps`: 5 questions with 5 options each and a 1000-character question text holding `\n` give 4 questions, 4 options each, the long text 300 characters with no newline.
- `test_question_lines_forms`: the third e.g. line; header `""` gives `"  question: Ship without evals? (options: Yes | No)"`; options `[]` gives `"  question: Evals: Ship without evals?"`; a row without `question` gives `[]`.
- `test_attempt_needs_decision_keeps_question`: a fake seal (as in tests/scripts/test_golden.py) whose `wait` returns `{"state": "needs_decision", "reason": str(q)}` with `q` a question.json under the fake clone that `cleanup` deletes; the returned row has `why == [f"lead ended: needs_decision {q}", ...]` and `question == [{"header": "Evals", "question": "Ship without evals?", "options": ["Yes", "No"]}]`.
- `test_attempt_needs_decision_unreadable_warns`: the same with no file: no `question` key and a warn entry starting `question not read: `.
- `test_main_prints_question_after_result`: `golden.main(["run", ...])` with `golden.run` faked to return one red row with `question` prints the result line, then `  question: Evals: Ship without evals? (options: Yes | No)`.
- `test_release_golden_prints_question`: `release._golden` with `golden.run` faked to return that row (`started` True, `passed` False) writes `golden typical red: lead ended: needs_decision /q.json` then the question line to stderr and returns 1.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS, 5 ruff and ty on owned files
**Notes:** Read the file only when `w.get("state") == "needs_decision"`, inside the started branch before the `finally`. `lead_question` never raises: OSError, ValueError and a wrong shape become the reason.

### T2 Eval sandbox probe on the machine · Complexity 4 · Est. context 42k
**Owns:** skills/subagent-driven-development/scripts/golden_remote.py, tests/scripts/test_golden_sandbox_1633.py, tests/scripts/test_golden_remote_1040.py
**Components:** 1
**LOC owned:** 130
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** D2
**Consumes:** fleet_remote_worker.run_script(label, cwd, script, out, title) (existing) · fleet_remote_worker.script_result(label, out) (existing) · fleet_remote_worker.close_script(label, ws) (existing)
**Produces:** golden_remote.sandbox_why(out: str) -> str · golden_remote.sandbox(label: str) -> str · golden_remote.SANDBOX_PROBE: str
  e.g. sandbox_why("missing socat") -> "eval sandbox: socat not installed (claude plugin eval on Linux needs bwrap and socat)"
  e.g. sandbox_why("missing bwrap\nmissing socat\n") -> "eval sandbox: bwrap, socat not installed (claude plugin eval on Linux needs bwrap and socat)"
  e.g. sandbox_why("") -> ""
**Review Focus:** protocol: the workspace is closed on every path (result, timeout, error); state: the plugin tree push is the cached `_plugin_tree`, so the first attempt pushes nothing again; encoding: probe output lines other than `missing <tool>` are ignored.
**Test code (contracts):**
- `test_sandbox_why_forms`: the three e.g. lines.
- `test_sandbox_probe_runs_in_sh`: `subprocess.run(["sh", "-c", gr.SANDBOX_PROBE], ...)` with `PATH` set to an empty `tmp_path` folder plus a fake `uname` script printing `Linux` and a fake `bwrap` gives exit 0 and stdout `missing socat\n`; with `uname` printing `Darwin` gives empty stdout.
- `test_sandbox_missing_socat`: fakes `gr._plugin_tree -> "/h/.maxapp/trees/p"`, `gr.rw.run_script` (records its args, returns `"ws1"`), `gr.rw.script_result -> (0, "missing socat")`, `gr.rw.close_script` (records); `gr.sandbox("mxn")` gives the socat line of the e.g. above, run_script got `("mxn", "/h/.maxapp/trees/p", gr.SANDBOX_PROBE, <out under /h/.maxapp/trees/p/.superlite/golden/ ending .out>, "sl:golden probe")`, close_script got `("mxn", "ws1")`.
- `test_sandbox_ok`: script_result `(0, "")` gives `""`.
- `test_sandbox_polls_until_result`: script_result returns `None` twice, then `(0, "")`, with `gr.PROBE_POLL_S = 0`: gives `""` after 3 reads.
- `test_sandbox_timeout_closes`: script_result always `None`, `PROBE_S = 0`, `PROBE_POLL_S = 0`: result starts `eval sandbox check failed: ` and close_script was called.
- `test_sandbox_nonzero_exit`: `(2, "sh: boom")` gives a result starting `eval sandbox check failed: ` and holding `exit 2`.
- `test_sandbox_remote_errors`: `_plugin_tree` raising `gr.fr.RemoteError("push failed")` gives `eval sandbox check failed: push failed`; run_script raising `gr.hc.HerdrError` gives a result starting `eval sandbox check failed: ` and no close_script call.
- `test_ready_runs_sandbox_last`: `tree_argv`, `target`, `check` pass and `gr.sandbox` faked to return `"eval sandbox: socat not installed (claude plugin eval on Linux needs bwrap and socat)"`: `gr.ready("mxn")` returns that; with `check` failing, `sandbox` is not called.
- In tests/scripts/test_golden_remote_1040.py, `test_ready_ok` also fakes `gr.sandbox -> ""`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS, 5 ruff and ty on owned files
**Notes:** `hc.HerdrError` may need constructor arguments: build it the way tests/scripts/test_golden_remote_1040.py does. The probe's own `exit 0` keeps the exit line `exit 0` when `command -v` fails last.

### T3 Docs for both issues · Complexity 1 · Est. context 25k
**Owns:** docs/tools.md, docs/release.md
**Components:** 1
**LOC owned:** 6
**Tests:** fast cmd=grep -q "question_lines\|needs_decision" docs/tools.md && grep -q "bwrap" docs/tools.md && grep -q "bwrap" docs/release.md && grep -q "question" docs/release.md
**Kind:** mechanical
**Model:** haiku
**Covers:** D1, D2
**Consumes:** none
**Produces:** none (docs)
**Review Focus:** none
**Test code (contracts):** the `cmd=` greps.
**Steps:** 1 edit, 2 run the cmd
**Notes:** Add exactly these texts (each fenced line is the text to insert, without the fence).
1. docs/tools.md, the `golden` row, right after the `lead_plugin` sentence that ends `or `installed`)`:
```
; a lead that ended needs_decision keeps its question in the row as `question` (header, question text, option labels, read before the copy is removed), and golden run prints it under the case line (#1632); `--machine M` refuses with exit 2 before any attempt when M runs Linux without bwrap or socat, which the sandbox of claude plugin eval needs (#1633)
```
2. docs/tools.md, the `release` row, right after `and none is red, #1235)`:
```
; a red case whose lead ended needs_decision prints its question lines after the red line (#1632)
```
3. docs/release.md, the `--machine M` paragraph, right after `before any golden batch is paid for.`:
```
 That includes a Linux machine without bwrap or socat, which the sandbox of the evals layer needs (#1633).
```
4. docs/release.md, step 3, right after the `(#1235).` that ends it:
```
 A red case whose lead ended needs_decision prints the lead's question, with its header and option labels, under the red line (#1632).
```


## Plan pass fixes

Accepted findings of plan pass 1 (astra-2, astra-3, astra-4, sol-1 to sol-7) on committed tasks, as follow-up fix tasks. Rejected: astra-1 (D2 scope ruling), astra-5 (fleet_placement.py belongs to B485: a Follow-up), astra-6, astra-7, sol-8.

### T4 Harden the question reader and the machine-check interrupt · Complexity 3 · Est. context 35k
**Owns:** skills/subagent-driven-development/scripts/golden.py, skills/subagent-driven-development/scripts/release.py, tests/scripts/test_golden_question_1632.py
**Components:** 2
**LOC owned:** 110
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** D1
**Consumes:** golden._interruptible() (existing) · golden_remote.ready(label) (existing)
**Produces:** golden.lead_question(path: str, inside: str | Path) -> tuple[list[dict[str, Any]], str]
  e.g. lead_question("", clone) -> ([], "no question path")
  e.g. lead_question("/etc/q.json", clone) -> ([], "question path outside the attempt: /etc/q.json")
**Review Focus:** file: only a regular file under `inside` (both resolved), at most 65536 bytes; encoding: control characters become spaces; state: Ctrl-C, SIGTERM or SIGHUP during the machine check exits 130 and starts nothing.
**Test code (contracts):**
- `test_lead_question_outside_clone`: a valid question.json in `tmp_path / "other"` read with `inside=tmp_path / "clone"` gives `([], "question path outside the attempt: <path>")`; a symlink inside the clone pointing outside gives the same reason; `""` gives `([], "no question path")`.
- `test_lead_question_too_big`: a 70000-byte file inside gives `[]` and a reason holding `65536`.
- `test_lead_question_skips_blank_items`: `{"questions": [{}, {"question": "  "}, {"header": "H", "question": "Q?\x07\x1b[31m", "options": [{"label": ""}, {"label": "A"}]}]}` gives `[{"header": "H", "question": "Q? [31m", "options": ["A"]}]`; `{"questions": [{}]}` gives `[]` and reason `no questions in <path>`.
- `test_lead_question_deep_json`: a file holding `"[" * 100000` plus `"]" * 100000` inside the clone gives `[]` and a non-empty reason, no exception.
- `test_attempt_reads_question_inside_clone`: `_attempt` passes the clone as `inside` (the existing needs_decision test still passes; a reason path outside the fake clone gives the warn `question not read: question path outside the attempt: ...`).
- `test_question_lines_malformed_row`: `{"question": ["x", {"question": 3, "options": "A"}, {"header": "H", "question": "Q?", "options": ["A", 2]}]}` gives `["  question: 3", "  question: H: Q? (options: A | 2)"]` with no exception.
- `test_main_interrupt_during_machine_check`: a fake `golden_remote` whose `ready` raises `KeyboardInterrupt`: `golden.main(["run", "--ids", "small", "--machine", "mxn", "--root", ...])` returns 130, stderr is `golden: stopped during the machine check; no attempt started`, `golden.run` not called.
- `test_release_interrupt_during_machine_check`: the same through release.main (set up as tests/scripts/test_release.py `test_machine_not_ready_refused_before_golden`): returns 130, stderr holds `stopped during the machine check: nothing is released`, `_golden` not called.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS, 5 ruff and ty on owned files
**Notes:** Catch `RecursionError` with `OSError` and `ValueError`. Read with `open(..., "rb").read(65537)`. Wrap each `golden_remote.ready(machine)` call in `with golden._interruptible():` inside `try/except KeyboardInterrupt` (release.py uses `golden._interruptible`).

### T5 Harden the sandbox probe and test it through both CLIs · Complexity 3 · Est. context 38k
**Owns:** skills/subagent-driven-development/scripts/golden_remote.py, tests/scripts/test_golden_sandbox_1633.py
**Components:** 1
**LOC owned:** 120
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Covers:** D2
**Consumes:** golden.main(argv) (existing) · release.main(argv) (existing)
**Produces:** golden_remote.sandbox_why(out: str) -> str · golden_remote.SANDBOX_PROBE: str
  e.g. sandbox_why("os Linux\nmissing socat") -> "eval sandbox: socat not installed (claude plugin eval on Linux needs bwrap and socat)"
  e.g. sandbox_why("os Darwin\nmissing socat") -> ""
  e.g. sandbox_why("missing socat") -> "eval sandbox check failed: the probe printed no OS name"
**Review Focus:** protocol: a failed `cd` (run_script's wrapper) or a failed `uname` never reads as ready; state: the workspace is closed on every path; numeric: PROBE_S bounds the polling.
**Test code (contracts):**
- `test_sandbox_why_forms`: the three e.g. lines; `"os \nmissing socat"` gives the no-OS-name reason; `"os Linux"` gives `""`.
- `test_probe_shell_cases`: run `/bin/sh -c` on the exact wrapper `run_script` builds (`( cd <dir> && <SANDBOX_PROBE> )`) with a fake PATH: `uname` printing `Linux` plus a fake `bwrap` gives `os Linux\nmissing socat\n`; a missing cd directory gives no `os` line; a `uname` that exits 1 gives no `os` line.
- `test_sandbox_reuses_poll`: `gr._poll` is called with `PROBE_S`, `PROBE_POLL_S` and slack 0; a `_poll` raising `gr._NotRun("no result within 120 s")` gives `eval sandbox check failed: no result within 120 s` and close_script was called.
- `test_probe_name_is_long_random`: the out path passed to run_script ends `probe-<32 hex>.out`.
- `test_golden_cli_refuses_missing_socat`: the real `golden_remote.ready` with faked `fr.tree_argv`, `fr.target`, `fr.check`, `_plugin_tree`, `rw.run_script`, `rw.script_result -> (0, "os Linux\nmissing socat")`, `rw.close_script`, and `golden.run` faked to record: `golden.main(["run", "--ids", "small", "--machine", "mxn", "--root", <cases root>])` returns 2, stderr is `golden: machine mxn: eval sandbox: socat not installed (claude plugin eval on Linux needs bwrap and socat)`, golden.run not called.
- `test_release_cli_refuses_missing_socat`: the same remote fakes through release.main with `--machine mxn` (preflights faked as tests/scripts/test_release.py `test_machine_not_ready_refused_before_golden` does): returns 2, stderr holds `refused: machine mxn: eval sandbox: socat not installed`, `_golden` not called.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS, 5 ruff and ty on owned files
**Notes:** `SANDBOX_PROBE = '{ os=$(uname -s) && echo "os $os"; for t in bwrap socat; do command -v "$t" >/dev/null 2>&1 || echo "missing $t"; done; }'`. `sandbox_why` reads the first `os ` line: missing or empty name gives the failed reason, a name other than `Linux` gives `""`. Give `_poll` keyword parameters `poll_s: float = POLL_S, slack_s: int = SLACK_S` (attempt keeps the defaults) and call it from `sandbox` with `threading.Event()`; catch `_NotRun` as a failed check. PROBE_S bounds the polling only; each read keeps fleet_remote.read's own 30 s timeout (say so in the constant's comment). Name the out file `probe-{secrets.token_hex(16)}.out`.

### T6 Move the release row's question clause · Complexity 1 · Est. context 20k
**Owns:** docs/tools.md
**Components:** 1
**LOC owned:** 2
**Tests:** fast cmd=grep -q "1 golden red (a case whose lead ended needs_decision prints its question lines after the red line, #1632)," docs/tools.md && ! grep -q "#1235); a red case" docs/tools.md
**Kind:** mechanical
**Model:** haiku
**Covers:** D1
**Consumes:** none
**Produces:** none (docs)
**Review Focus:** none
**Test code (contracts):** the `cmd=` greps.
**Steps:** 1 edit, 2 run the cmd
**Notes:** In the `release` row of docs/tools.md delete `; a red case whose lead ended needs_decision prints its question lines after the red line (#1632)` and replace `1 golden red,` with `1 golden red (a case whose lead ended needs_decision prints its question lines after the red line, #1632),`.

## Review Focus

Package golden (CLI): file (question.json missing or malformed), encoding (newlines, long text), state (read before cleanup; workspace closed; cached plugin push), protocol (exit codes and existing lines of golden run and release unchanged). Cases are in T1 and T2.

## Self-review

Coverage: D1 by T1 and T3, D2 by T2 and T3. No placeholders. T1 and T2 share no file; T3 waits for both. Probe entry none: both commands spend money or reach machines.
