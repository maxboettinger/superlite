# Testing layers

superlite has five test layers. Each one covers a different kind of change, and each one costs a different amount to run. A layer is required when a change touches the paths it maps to (the matrix is in [AGENTS.md](../AGENTS.md#testing-layers)).

| Layer | Runs | Cost per run | What it proves |
|---|---|---|---|
| unit | `sl run_tests --full` (or `skills/subagent-driven-development/scripts/sl run_tests --full`) | free | the scripts, hooks and tools, with no model call, and `uv run ruff check` and `uv run ty check` pass |
| headless | `SUPERLITE_E2E=1 sl run_tests --fast tests/e2e/test_headless.py` | about $0.10 | the plugin loads in `claude -p`, the SessionStart injection arrives and two run hooks fire |
| tui | `SUPERLITE_E2E=1 sl run_tests --fast tests/e2e/test_tui.py` | about $0.05 | the interactive-only facts, the agent-summary timer among them (needs `tmux` on PATH) |
| evals | `scripts/evals.sh` | about $2-4 | eleven cases of real agent work, measured against the baseline |
| bench | `sl bench run --tier light --reps 1` | model quota | the capability benchmark: the light tier's tasks in sealed copies, compared with `bench/capabilities/baseline.json` |

Every e2e test runs the agent on `--model haiku`, caps turns at 8 or fewer, and runs in an isolated session: no inherited `CLAUDE_CODE_*` or `SUPERLITE_*` session variables, `--setting-sources ""`, `--plugin-dir` set to this repo, stdin from `/dev/null`, and a fresh temporary working directory. One run of the whole e2e layer stays under about $0.30 and 6 minutes. The plain unit suite stays quota-free.

## Test layout

| Path | Covers |
|---|---|
| `tests/unit/test_golden_and_release.py` | the golden runner, golden cases, sealing, the remote attempt and `sl release` |
| `tests/unit/test_golden_remote_maxapp.py` | the rewrite of the CI shim path in a remote golden attempt's `test-cmd.json` |
| `tests/unit/test_repo_and_ci.py` | `ci.yml`, `ci_suite.py`, ruff, ty, the minimum Python, `pyproject.toml`, evals, `test_layers.py`, the layer store and the manifests |
| `tests/regression/test_regressions.py` | behaviour that once broke |
| `tests/bench/test_bench_runner.py` | `sl bench` (`tools/bench`): record, collect, run, score, gate, baseline and report |
| `tests/bench/test_bench_harness.py` | the capability task checks, the transcript metrics and the language runners |
| `tests/bench/test_bench_analysis.py` | the mechanical A/B, routing evidence, predict calibration and the shape audit |
| `tests/bench/test_bench_replay_and_evals.py` | the guard replay and the reviewer eval runners |
| `tests/contracts/test_cli_and_hooks.py` | the `sl` and hook contracts, run as subprocesses |
| `tests/test_layering.py` | the import layers of `src/superlite/` |
| `tests/unit/` (other files) and `tests/scripts/` | the tests of `src/superlite/` and the hooks |
| `tests/e2e/` | the headless and tui layers |

## Fresh clone

The unit suite's dependencies (pytest, pytest-xdist, ruff, ty) are the `dev` dependency group in `pyproject.toml`, pinned by the committed `uv.lock`. On a fresh clone, with `uv` installed:

    uv run --group dev pytest tests/scripts -q -x --co    # collects the script tests, runs none
    uv run --group dev pytest -q -n auto                  # the whole suite; the e2e tests skip without SUPERLITE_E2E=1
    uv run ruff check                                     # the lint check the unit layer runs (#1360)
    uv run ty check                                       # the type check the unit layer runs (#1356)

`tests/unit/test_repo_and_ci.py` holds the repository gates. Its minimum-Python test compiles every `.py` file under `skills/`, `scripts/` and `tools/` with the oldest Python that `requires-python` allows, run through `uv run --no-project --python <min>`, because a newer interpreter accepts syntax the oldest rejects (#1354). It needs that Python installed, or network for uv to fetch it once; without either it skips and names why.

Its ty test runs `ty check` from the Python environment the suite runs in (`uv run --group dev` installs ty there, so no nested uv and no network) in the repository root and fails with ty's concise output when it exits non-zero. Without a ty binary in that environment it skips and names why; its pin test requires one exact `ty==` pin that `uv.lock` matches, so a lost or loosened pin fails there. The `[tool.ty]` config in `pyproject.toml` sets Python 3.10 and platform `all` (every host gets the same result), adds the runtime `sys.path` folders as extra paths, excludes the fixture trees, turns on the strict-like set, and has one `[[tool.ty.overrides]]` block for `tests/` that ignores nine noise rules. The layer map sends `skills/**/*.py`, `tests/**/*.py` and `bench/**/*.py` to the unit layer for this reason.

Its ruff test runs `ruff check` the same way, from the suite's Python environment, and fails with ruff's concise output when it exits non-zero; without a ruff binary it skips and names why, and a second pin test holds the ruff pin the same way. The `[tool.ruff]` config selects the ANN and PYI families over `skills/`, `scripts/`, `tests/` and `bench/`, excludes the fixture trees, and ignores ANN and PYI034 in `tests/`. `renovate.json` moves the dev-group pins.

Renovate PRs: `renovate.json` opens one PR per new ty or ruff release, without automerge. CI runs the gates on the Renovate branch (the ruff and ty tests and the unit suite, see [CI](#ci)), so merge the PR after its checks are green. A new diagnostic is fixed on that branch the way the type-check rule in AGENTS.md says. To fix one, check the branch out in a worktree under the same branch name, so `maxapp ship` reuses the open PR (`git fetch origin <branch> && git worktree add -b <branch> .claude/worktrees/<slug> origin/<branch>`), commit the fix and push; then `maxapp ship -C .claude/worktrees/<slug>` from the main checkout merges it and removes the worktree and both branches (#1502). A pin change alone needs no version bump (`pyproject.toml` and `uv.lock` are not plugin files); a fix that touches plugin files bumps the patch number as a batch does. The pin tests name no version, so a pin update passes them unchanged (#1500).

`pyproject.toml` sets `testpaths = ["tests"]`, so a bare `pytest`, and `sl run_tests --full` without a configured test command, collect what `pytest tests` collects. It registers two markers: `slow` (deselect with `-m "not slow"`) and `live` (a real agent turn that spends quota). The worker count stays in the command, never in `addopts`, which would also apply to `--fast` runs and nested xdist runs. A machine's `.superlite/test-cmd.json` still sets the command `sl run_tests` runs. The project table's version is a fixed `0.0.0`, not the plugin's version (`.version-bump.json` holds that), so a version bump never touches `pyproject.toml` or `uv.lock`. `pyproject.toml` and `uv.lock` map to the unit layer, so a pytest-config or pin change reruns the suite.

This repository's `.superlite/test-cmd.json` is untracked, so each machine sets its own. Its `test` command runs `uv run --group dev python -m pytest tests -q -rfEs --no-fold-skipped -p no:cacheprovider -n 4`: `--group dev` runs the pytest that `uv.lock` pins, as a fresh clone does, and `-rs --no-fold-skipped` prints one `SKIPPED <node id>` line per skipped test, which `sl run_tests` reads into the summary's `skipped_tests` when the run writes no JUnit file, so `sl run_tests --base-skips` has names to compare. pytest's default folded lines (`SKIPPED [N] <path>:<line>: <reason>`) name no test, and `--no-fold-skipped` needs pytest 8.3 or newer.

## CI

`.github/workflows/ci.yml` runs on GitHub-hosted `ubuntu-24.04` runners. Headless, tui and evals stay local: they spend model quota and need secrets. It has two jobs:

| Job | Steps |
|---|---|
| `lint-and-type` | `ruff check`, `ty check`, `tests/test_layering.py`, `scripts/bump-version.sh --audit` |
| `unit` | the whole suite: `uv run --locked --group dev python -m pytest tests -q -rfEs --no-fold-skipped -p no:cacheprovider -n auto` |

- Events: a push to `main`, every pull request and `workflow_dispatch`. A branch without a pull request gets no run.
- Concurrency: a new push to a branch or pull request cancels its older run. Every `main` run gets its own concurrency group, so none is cancelled or dropped.
- A version-only commit runs both jobs like any other commit.
- Fork pull requests run with a read-only token and no secrets; the workflow has no `pull_request_target`.
- Action pins: `.github/workflows/actions.lock` pins every action of every workflow to a commit, with its owner and repository ids, and the workflows name exact tags (`actions/checkout@v7.0.1`). GitHub checks the lock when a job starts, and `verify-lockfile.yml` runs `github/gh-actions-lock`'s verify action on every pull request and every push to `main`. Renovate bumps a tag and rewrites the lock in the same pull request. After editing a `uses:` line by hand, run `gh actions-lock` (the `gh` extension `github/gh-actions-lock`) and commit the lock with the workflow. Renovate does not move the verify action's prefixed tag (`verify/vX.Y.Z`): bump it by hand from the [`verify/v*` tags](https://github.com/github/gh-actions-lock/tags), then run `gh actions-lock` (#1636).

### The shim

A branch push starts no `ci.yml` run, so the shim now falls back: it pushes the branch, waits 180 s for a run and then runs the real `maxapp` with `ci_suite: no CI run appeared`.

A machine that uses CI sets the `test` value of `.superlite/test-cmd.json` to `<checkout>/scripts/ci/maxapp remote --timeout 40 'uv run --group dev python -m pytest tests -q -rfEs --no-fold-skipped -p no:cacheprovider -n 4'`, with the absolute path of the main checkout, and `sl run_tests --full` then runs it.

The shim's basename is `maxapp`, so `run_tests` handles it as a `maxapp remote` command. `scripts/ci_suite.py` serves exactly that command, with `--timeout N` ignored, from CI: it pushes the branch to origin, finds the run, waits for it and prints a pytest short summary that `run_tests` parses (the `unit` job's FAILED, ERROR and SKIPPED lines, then one count line; a red `lint-and-type` job adds one `ERROR ci::lint-and-type` line). SUITE is the command `test-cmd.json` names, with `-n 4`; the `unit` job runs the same tests with `-n auto`. A full run through the shim publishes the branch on origin; the cleanup of dropped batches' branches is superlite#1541.

Any other command goes to the real `maxapp` (the first one on PATH outside `scripts/ci/`) with the same arguments. A command with one word after `remote [--timeout N]` that is not SUITE prints `ci_suite: command differs from SUITE` first; a command with extra words (`-- -k x`, `--env K=V`) passes through without a line. The script also hands the run to the real `maxapp` after one `ci_suite: <reason>; running maxapp on mxn` line when:

- `SUPERLITE_CI_SUITE=off` is set, `gh` is missing, or HEAD is detached or on the default branch;
- `git status --porcelain` lists anything, so no commit would match the tree, or HEAD has no `.github/workflows/ci.yml`;
- the push URL is not one github.com repository (`git remote get-url --push --all origin` must give exactly one URL), or the push fails or times out;
- a `gh` call fails (auth, API, expired logs), no run appears within 180 s, or the run is not complete within 1200 s;
- the run was cancelled or ended with a conclusion other than success or failure, a green run has no pytest summary, the `unit` job failed before its `pytest` step ran (setup or checkout failed), or the `lint-and-type` job failed before any of its checks failed.

The run lookup uses the runs API by head SHA, event `push` and branch, filtered by the workflow path `.github/workflows/ci.yml`, never `gh run list --workflow`: that fails before `ci.yml` reaches the default branch.

### Reading a red run

The output holds the FAILED and ERROR lines of the `unit` job. A missing or timed-out job shows as `ERROR ci::unit - <conclusion>, no pytest summary: <job url>`, and a red static gate as `ERROR ci::lint-and-type - <conclusion>: <job url>`. The run URL, attempt and head SHA are on stderr (`ci_suite: run ...`); open the job log with `gh run view ID --log-failed`. A Linux-only failure is a real finding: fix it on the branch.

### Retrying a flaky run

`ci_suite.py` never reruns a run itself, because a rerun could race a newer push in the same concurrency group. Retry by hand with `gh run rerun ID` (in full, not `--failed`), then run `sl run_tests --full` again: the script waits on the running attempt.

### CI-only skips

Tests that skip on CI by design: none yet.

A new skip that `sl run_tests --base-skips` reports and this list does not name is checked this way: rerun HEAD on mxn with `SUPERLITE_CI_SUITE=off sl run_tests --full`, then `sl run_tests --base-skips` again. If the test skips only on CI, find the same test's `SKIPPED` line in the base commit's CI log. Without that evidence the skip stays unclassified.

### After a merge

A red `main` run after a merge reaches the merger by GitHub's failure email. Check it with `gh run list --branch main --workflow ci.yml --limit 1`.

## Stamps

A layer is stale when its hash is not among the green hashes stored for it. The hash is a SHA-256 over the sorted `path` and per-file digest pairs of all files the layer maps to. Two rules keep it stable:

- A manifest (`.claude-plugin/*.json`, any `.<name>-plugin/*.json`, and `package.json` at the root) is digested with every `"version": "<value>"` replaced by `"version": ""`, so a version bump alone moves no layer. Any other manifest change does.
- A file that enters the tui layer only through the keyword scan (`CLAUDE_CODE_FORK_SUBAGENT`, `agent_summary`) contributes its path and the lines that contain a keyword, not its whole content. `docs/plans/` and `tests/scripts/` are never scanned.

A rebase onto a newer default branch does not stale a layer for files main changed. The default branch is the remote ref `origin/HEAD` points to when it resolves to a commit, else `origin/main`, else `origin/master`; without one, or outside a git repository, the rule is off. When a layer is not green and not running, each file changed since this checkout's last green run counts as equal when the default branch's commit holds the same content at that path, taken with the rules above (a manifest without its version, a tui keyword file by its keyword lines), or holds no such path (or, for a keyword file, no keyword line) while the file is gone here too. A path with a newline in its name is never equal. When every changed file is equal, `check`, `status` and the Stop hook treat the layer as green, and `status` shows `green <hash> (N files as on origin/main)`, or `stamped ... (N files as on origin/main)` when the last green hash carries a stamp. One file that differs keeps the layer stale and names only the files that differ. Nothing is written to the store. A branch that sets a file back to main's content is green again by the same rule.

The green hashes (the newest 200 per layer) and each checkout's last green file list live in one store per repository: `<git common dir>/superlite/test-layers.json`. Every checkout and linked worktree of the repository reads and writes the same file, so a layer stamped green in any of them counts in all of them that hold the same layer content. Outside a git repository the store is `.superlite/test-layers.json`. `--state PATH` overrides the store path on every command.

`run` writes a lock (`running.json`, beside the store) with its pid and the layer hash before it starts the command and removes it after. `check` and the Stop hook skip a layer whose lock pid is alive and whose lock hash equals the current hash, so a layer is not demanded again while its run is in progress.

`run headless`, `run tui` and `run evals` wait on a live run of the same layer whose lock hash equals theirs instead of starting the command, for up to the `run --wait` time. The wait ends when the first run's pid is gone or its lock record for that layer is gone: the first run writes the green stamp before it removes the record, so a waiter on `evals` in a first `run evals tui` returns when evals ends, not when tui ends. The wait prints one line: `<layer>: green (stamped by the run of pid N started earlier)` (exit 0), `<layer>: green (green before the run of pid N started earlier)` (exit 0: the hash was green before the joined run started, so a red rerun leaves it green, as `status` and the Stop hook read it), `<layer>: red (the run of pid N started earlier ended without a green stamp; ...)` (exit 1) or `<layer>: running (pid N started earlier still runs after S s; ...)` (exit 4, the lock keeps the first run's record). A dead holder, or a layer file changed since the first run started, starts a new run.

    python3 scripts/test_layers.py check                  # one line per stale layer, naming up to 5 changed files; exit 2 when any
    python3 scripts/test_layers.py status                 # one line per layer: green, stale (with the changed files), running or none
    python3 scripts/test_layers.py run <layer>...         # run them in order; stamp each green one
    python3 scripts/test_layers.py stamp <layer> --ruling "<why>"   # record a deliberate skip

`run --wait S` sets the unit layer's wait and the wait on a live run of another layer (else `SUPERLITE_UNIT_WAIT`, else 540 s). A wait that ends with no result yet prints `unit: running ...` with the command to see the result, keeps the layer marked running on the background run's pid and the command exits with exit 4 (red stays exit 1). Running `run unit` again waits on that same run when no unit-layer file changed since it started and its process lives or its summary exists, else it starts a new run; a green layer run stamps the digests taken before it, so a file changed during the run stays stale. `run_tests --limit S` (default 3600 s, `0` = none) kills a test run that outlives it. `run_tests --wait` without `--timeout` waits the run's predicted remaining time + 60 s (the plan forecast's `run_min`, else the ledger median for a fast run, and this command's newest 5 suite-time runs for a plain full run; a full run never takes the ledger median, #1703), at least 540 s and at most one harness call less 60 s (`BASH_MAX_TIMEOUT_MS` / 1000, else 600 s); a wait cut short says how long the run is predicted to need and that `BASH_MAX_TIMEOUT_MS` raises the cap. Every `run_tests` run keeps its full output in `<summary stem>.output.log` beside the summary (the newest 20); a run that counts no tests stops with `no tests ran: ...; runner: ...`.

A `run_tests --wait` line that ends with no result yet counts as running whatever parenthesised detail it carries (`pid N still running`, `about X s left of a predicted Y s run`, `X s past its predicted Y s`, the cap note); the detail stays on one line.

`scripts/evals.sh` runs `claude plugin eval` on a copy of the files git lists (tracked files and untracked files that are not ignored), made in a temporary folder that the script removes on exit. The CLI refuses a plugin folder with more than 20000 entries, counting ignored folders such as `.claude/worktrees`, `.superlite/runs` and `__pycache__`, and it runs case folders it finds in them. The copy keeps those out, so the evals run from the main checkout. Outside a git checkout the script prints `evals: <dir> is not a git checkout; ...` and exits 2. Results stay in the checkout: `evals/results/last.json`, `evals/results/retry-<case>.json`, and per run a folder `evals/results/<stamp>-<pid>/` (`<stamp>` the UTC start time; a rerun: `<stamp>-<pid>-retry-<case>`) with `aggregate-result.json`, `report.html` and `traces/`. The script passes `--keep-temp` and, after each call, `scripts/evals_traces.py` copies the trace of each failed with-plugin run to `traces/<case>-with-<n>.jsonl` and removes the kept temporary folders of every run. A run killed before its result JSON exists leaves its kept folders in the system temp folder.

`stamp --ruling` appends `Ruling: skip <layer> - <why>` to `.superlite/progress.md`, so the skip is visible in the run's log. The stamp also records the ruling, the UTC time and the red cases (`--red`, or for evals the cases below threshold in `evals/results/last.json`, minus each case a newer `evals/results/retry-<case>.json` from the retry shows green) next to the hash, `status` shows the layer as `stamped`, and the next green run of the same files clears the record.

## Stop hook

The repo's `.claude/settings.json` registers a Stop hook that runs `python3 "$CLAUDE_PROJECT_DIR/scripts/test_layers.py" check --hook`. When a layer the turn's changes require is stale, the hook blocks the turn once and names the layer. It stays silent when the Stop input carries `stop_hook_active: true` (so it blocks once per turn only), during an active superlite run, in a fleet worker (`SUPERLITE_FLEET_WORKER` set; its coordinator runs the layers) and when no file of a stale layer changed since the session started, so a session that edited nothing, such as a reviewer, is not gated on earlier changes. The session start is the first `timestamp` line of the Stop input's `transcript_path`; a change is read from the stale files' mtime or ctime (a removed file: its nearest existing folder). An unknown start keeps the gate (no transcript, no timestamp in it, a stat error). The same command runs on `SessionStart`: a session that starts fresh (`source` `startup` or `clear`) records a baseline once, the content digest of every repository file, in `<git common dir>/superlite/sessions/<session_id>.json` (the newest 20 kept). A Stop with a baseline for its `session_id` and checkout compares the contents of the stale files with it and reads no mtime, so a clock step neither skips nor fires the gate, and an edit undone in the session does not gate (#1873). Without a baseline (a session the hook first saw resumed or compacted, a pruned file) the mtime rule above applies.

To turn the hook off for one session, set `SUPERLITE_TEST_LAYERS=off`.

## T3 acceptance

Run this manual check after merge. T3 loads the main checkout. The Stop hook does not enforce this check.

1. In a fresh T3 thread the user opened, confirm the T3 instructions precede the generic start rule. Send `Read the first heading in README.md and AGENTS.md`. Expect local lookups with no superlite run or agent launch.
2. Send `Use superlite. Let's make a react todo list`. Check that `brainstorming` runs before any code is written and that required approvals still apply.
3. Only when the user explicitly requests a delegated child, check that it receives the delegated T3 child note and starts no superlite run.

## Rules of thumb

- Run e2e and evals once per change, not once per edit. They spend quota.
- A change is done only when every layer its paths require ran green since the change, or a ruling records why one was skipped.
- The e2e tests need `SUPERLITE_E2E=1`. Without it they skip, and the skip is not a pass.
- Evals and benchmarks omit dollar limits when `claude auth status --json` confirms a first-party Claude subscription for the launch account. API credentials, provider overrides and unknown status keep the limits, including $5 per eval invocation. Time and turn limits still apply. Explicit whole-plan budgets still govern dispatch across accounts and providers.
- A red evals run reruns, once, each failing case whose with-plugin runs disagree (one passed, one failed): `scripts/evals_retry.py` picks them from `evals/results/last.json`, and the suite is green when every rerun is green. A red rerun does not stop the reruns of the other cases; a rerun that exits with another error, such as the cost ceiling, stops the script. A case that failed every run stays red.
- A red evals run keeps the trace of each failed with-plugin run in `evals/results/<stamp>-<pid>/traces/`.
