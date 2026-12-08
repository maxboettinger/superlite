# GitHub Actions CI for superlite

**Goal:** Run ruff, ty and the unit layer on GitHub-hosted runners for every pushed branch, and let a lead's `sl run_tests --full` use that run instead of a run on mxn.
**Architecture:** One workflow (`.github/workflows/ci.yml`) splits the unit suite over 4 jobs with a new pytest option `--shard K/N`. A shim named `maxapp` (`scripts/ci/maxapp`), which test-cmd.json names in place of `maxapp`, sends the plain full-suite command to CI through `scripts/ci_suite.py`: it pushes the branch, waits for the run and prints the pytest lines `run_tests` parses. Every other command, and every case CI cannot serve, goes to the real `maxapp` unchanged.
**Tech stack:** Python 3.10+ standard library, pytest 8 with pytest-xdist, GitHub Actions, `gh` CLI, bash.
**Spec:** this document (design section).
**Detail:** tests
**Max chars:** 29000
**Wave0:** none
**Worktree:** /Users/max/.t3/worktrees/superlite/ci-github-actions-fb9094860d77736c
**Read first:** AGENTS.md, docs/testing.md (Fresh clone section)

Global constraints:
- Runner `ubuntu-24.04`, Python `3.12`, job `timeout-minutes: 15`, 4 shards, xdist `-n 4`.
- Pins: `actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1`, `astral-sh/setup-uv@1db35dd8eee11c5894872e0b383ae6c406cf738d # v10.4.0`, `actions/setup-node@949feb2413d6458794dcd2491c4babbbce0c15c1 # v7.1.0` (node 24, added in Rollout 0).
- SUITE (the test-cmd.json command word): `uv run --group dev python -m pytest tests -q -rfEs --no-fold-skipped -p no:cacheprovider -n 4`.
- Shim `scripts/ci/maxapp`: `#!/usr/bin/env bash`, git mode 100755.
- CI step `pytest` runs SUITE with `--locked` after `uv run` and ` --shard ${{ matrix.shard }}/4` appended.
- New scripts use the standard library only and pass `uv run ruff check` and `uv run ty check` (the unit layer runs both).
- No change to `run_tests.py` (batch B480), `testcmd.py` (B485), `backlog_ship.py` or the `sl` launcher (B482, B489).
- Prose follows the unslop rules of the repository's docs.

## Design

### What Max decided (2026-12-08)

- Runner: GitHub-hosted ubuntu. Standard runners are free for public repositories, so the expected monthly cost is $0.
- Layers: ruff, ty and the unit layer only. Headless, tui and evals stay local (they spend model quota and need secrets).
- A green CI run replaces the lead's own full run, in this PR.
- The version bump commit at ship gets no suite run; `main` is tested after the merge.

### Research facts

| Fact | Source |
|---|---|
| "The use of standard GitHub-hosted runners is free: In public repositories" | docs.github.com/en/billing/concepts/product-billing/github-actions |
| `ubuntu-24.04` for public repositories: 4 CPU, 16 GB | docs.github.com/en/actions/reference/runners/github-hosted-runners |
| Free plan: 20 concurrent hosted jobs, 5 of them macOS; 6 h per job | docs.github.com/en/actions/reference/limits |
| Self-hosted runners "should almost never be used for public repositories"; pin actions to a full SHA; read-only default token | docs.github.com/en/actions/reference/security/secure-use |
| Unit layer: 19,306 tests, 641 s with 4 xdist workers on mxn | issue #1532 |
| `maxapp ship` squash-merges, counts FAILURE, CANCELLED, TIMED_OUT, ACTION_REQUIRED and STARTUP_FAILURE as failed and SKIPPED as passed | max-core tools/maxapp:915-924, :1013 |
| `run_tests` treats a command as `maxapp remote` when its first word's basename is `maxapp`; then `--env` and `-- ARGS` go into the quoted word and `--base-skips` narrows it | testcmd.py:979, run_tests.py:2466, :2517, :2616 |
| `testcmd.parse_output` reads FAILED/ERROR/SKIPPED ids only below a `short test summary info` header and the last `PYTEST_SUMMARY` line | testcmd.py:1817, :1836-1870 |

### Workflow

Triggers: `push` to any branch (`branches: ["**"]`, so tags never run it), `pull_request`, `workflow_dispatch`. A pull request from a branch of this repository is already tested by its push, so the job runs `pull_request` events only for forks: `github.event_name != 'pull_request' || github.event.pull_request.head.repo.full_name != github.repository`.

- `permissions: {}` at the top; the job gets `contents: read`; `persist-credentials: false`; no secrets; no `pull_request_target`.
- `concurrency: group: ci-${{ github.ref != 'refs/heads/main' && github.ref || github.run_id }}`, `cancel-in-progress: true` (every main run has its own group, so a third push never drops a pending main run).
- One job `unit`, name `unit ${{ matrix.shard }}/4`, matrix `shard: [1, 2, 3, 4]`, `fail-fast: false`.
- Steps: checkout (`fetch-depth: 2`); `python3 scripts/ci_version_only.py` (id `scope`, env `CI_DEFAULT_BRANCH: ${{ github.event.repository.default_branch }}`); then, only when `steps.scope.outputs.suite == 'true'`, setup-uv (`python-version: "3.12"`, `enable-cache: true`, `cache-dependency-glob: uv.lock`, `save-cache: ${{ github.ref == 'refs/heads/main' && matrix.shard == 1 }}`) and the step named `pytest`.
- No path filter. Tests read `docs/*.md`, `README.md`, `skills/**/*.md`, `agents/` and `commands/` (`tests/scripts/test_doc_contract.py:203`), so only `docs/plans/` and `docs/feedback/` are unread, and a filtered push would leave `ci_suite.py` waiting for a run that never starts.

### Version-only commit

`scripts/ci_version_only.py` writes `suite=false` to `$GITHUB_OUTPUT` only when all three hold; otherwise, and on any git or JSON error, it writes `suite=true`:
1. `GITHUB_EVENT_NAME` is `push` and `GITHUB_REF_NAME` is not `CI_DEFAULT_BRANCH`. `main`, pull requests and dispatches always run the suite.
2. HEAD has exactly one parent P, and `git diff --raw --no-renames P HEAD` lists at least one file, each with status `M`, the same mode on both sides, and a path in `files[].path` of `.version-bump.json`, which is not in the diff itself.
3. For each such file, the JSON at P and at HEAD is equal once the declared `field` (a dotted path such as `plugins.0.version`) is removed, and that field's value differs.

With `suite=false` the job prints `::notice::version-only commit` and ends green. The diff shape is the whole rule (Max, 2026-12-08). Accepted: a push of untested code plus a final bump shows four green jobs. What remains: `bump` refuses a stale unit layer (backlog_ship.py:297), which a green run or a recorded skip ruling satisfies, and the squash commit on `main` always runs the suite.

### Shards

`tests/conftest.py` (new) adds `--shard K/N`. A collected test stays when `zlib.crc32(item.nodeid.encode()) % N == K - 1`. The id hash gives every machine and every xdist worker the same split. The hook runs last among the collection hooks (`trylast=True`), so `-m` deselection comes first, and it reports the dropped tests through `pytest_deselected`. Before it filters, it stores the resolved paths of every item it receives (after `-m` and `-k` selection, before the shard filter) as `config._superlite_shard_paths`; `test_guard_parity` reads that set when present, so the parity files of the whole run count as collected and the parity skip holds under a shard. A spec that is not `K/N` with `1 <= K <= N` raises `pytest.UsageError`. Without the option nothing changes.

### CI gate

`scripts/ci/maxapp` is a bash shim: `exec python3 "$(dirname "$0")/../ci_suite.py" "$@"`. test-cmd.json names it by absolute path: `<checkout>/scripts/ci/maxapp remote --timeout 40 '<SUITE>'`. Its basename is `maxapp`, so `run_tests` keeps its `maxapp remote` handling (Research facts).

`ci_suite.py ARGV` (constants `SUITE`, `WORKFLOW = "ci.yml"`, `APPEAR = 180`, `DEADLINE = 1200`, `POLL = 15` seconds; tests set `SUPERLITE_CI_APPEAR`, `SUPERLITE_CI_DEADLINE`, `SUPERLITE_CI_POLL`):
1. Pass-through: unless ARGV is `remote`, an optional `--timeout N` and one word equal to SUITE, it replaces itself (`os.execv`) with the real `maxapp` and the same ARGV. When ARGV has the `remote [--timeout N] <word>` shape with another word, it first prints `ci_suite: command differs from SUITE; running maxapp on mxn` on stderr. The real one is the first `maxapp` on PATH outside the shim's own folder; none: exit 127 with a message. `-- -k x`, `--env K=V` and the `--base-skips` run change the word, so they keep today's mxn path.
2. Fallback: the same pass-through after one stderr line `ci_suite: <reason>; running maxapp on mxn`. Reasons: `SUPERLITE_CI_SUITE=off`; no `gh`; a detached HEAD; the default branch (`origin/HEAD`, else `main`); any `git status --porcelain` line; no `.github/workflows/ci.yml` at HEAD; an origin not on github.com; a failed or timed-out push; any failed gh call (auth, API, expired logs); no run within APPEAR; DEADLINE passed since start; a `cancelled` run; a run whose conclusion is not success or failure; a green run with a shard that has no pytest summary (a version-only run).
3. Push: R comes from the effective push destinations, `git remote get-url --push --all origin` (pushurl and URL rewrites applied); there must be exactly one, naming a `github.com/<owner>/<name>` repository, else fallback with no push. `git push origin <sha>:refs/heads/<branch>` with `GIT_TERMINAL_PROMPT=0`, never forced. Each git and gh call has a 60 s timeout, the push 120 s.
4. Run: of `gh api -X GET repos/R/actions/runs -f head_sha=SHA -f event=push -f branch=B`, the newest run whose `path` is `.github/workflows/ci.yml`. This works before `ci.yml` reaches the default branch, where `gh run list --workflow` fails. There is no automatic rerun: a red run is the answer, even one that turned red while the script waited. To retry a flaky red run, `gh run rerun ID` (in full) and run again; the script waits on the running attempt. It polls `gh run view ID --repo R --json status,conclusion,attempt,jobs,url,headSha` every POLL seconds.
5. Results: in each job `unit K/N`'s log (`gh api repos/R/actions/jobs/ID/logs`, timestamps and ANSI codes removed), the last line matching `testcmd.PYTEST_SUMMARY` (imported) gives the shard's counts. Its FAILED, ERROR, SKIPPED, XFAIL and XPASS lines are read only between the last `short test summary info` header above that line and the line itself; a shard with only passes prints no header and has none. A complete run has N jobs `unit 1/N` to `unit N/N`, each with a summary. A missing shard, and a job that did not succeed and has no summary, become `ERROR ci::unit K/N - <conclusion>, no pytest summary: <job url>`.
6. Output on stdout: one line `==== short test summary info ====`, every shard's FAILED and ERROR lines, then its SKIPPED, XFAIL and XPASS lines, then one summary line. It sums the shards' counts in pytest's order and form, without `deselected` and `warnings`, prints only non-zero counts, and takes the seconds from the longest job (`1 failed, 19293 passed, 12 skipped in 214.00s`). Each synthetic ERROR line adds 1 to `errors`. stderr gets `ci_suite: run <url> attempt <n> sha <headSha>`.
7. Exit 0 when the run succeeded, every shard is complete and the sum has no failed or error tests; else 1.

### Rollout

0. Before merge, with a clean committed tree: this worktree's `.superlite/test-cmd.json` gets `"test": "<worktree>/scripts/ci/maxapp remote --timeout 40 '<SUITE>'"`, so the final `sl run_tests --full --summary .superlite/rollout0-ci.json` runs through CI; its output log sits beside that summary and the mxn run below cannot overwrite it. Capture HEAD first, and save the CI skip ids, reasons and run URL before the mxn run. Check that the run's output log has a `ci_suite: run` line whose run has `headSha` HEAD and 4 `unit` jobs, that `skipped_tests` is not empty and that the unit layer stamps. Its red lines are final-review findings: a Linux-only failure goes to a fixer. Then run the same commit once on mxn (`SUPERLITE_CI_SUITE=off sl run_tests --full`). Compare the full sets of skipped node ids from the last short summary in each run's output log, keeping each reason for diagnosis (`skipped_tests` keeps 50 ids at most; reasons can differ between hosts). For each test skipped on CI only, a fixer adds the missing tool to `ci.yml` (a pinned setup action) or the CI section names it as a CI-only skip. After the mxn run, rerun `sl run_tests --base-skips` and rebuild the review packet before classifying skips. The wall time and the remaining differences go in the PR body.
1. Merge, tag `v<version>` (docs/release.md).
2. Switch the `"test"` value of the main checkout's untracked `.superlite/test-cmd.json` to `<main checkout>/scripts/ci/maxapp remote --timeout 40 '<SUITE>'`. Running leads keep working: their branches lack `ci.yml`, so they use mxn until they sync with `main`.
3. Rollback: restore the old `"test"` value. The workflow can stay.

Decision (Max, 2026-12-08): the bump commit skips on diff shape alone; no parent-run check, no `actions: read`, no gh call in the workflow.
Ruling: a lead's first CI full run publishes its branch on origin before ship (because CI needs the commit on GitHub; the same commits go public at ship, and `.superlite/` stays excluded; Max confirmed it on 2026-12-08; deleting dropped batches' branches is #1541). Ship then merges origin/main into the pushed branch instead of rebasing (backlog_ship.py:206); the squash merge keeps `main`'s history the same.
Ruling: test-cmd.json names the shim by its absolute main-checkout path (because a lead branch older than this PR lacks `scripts/ci/maxapp`). A remote golden attempt copies test-cmd.json to another machine, so `golden_remote.py` replaces the word `testcmd.remote_at` finds, when it equals `<src>/scripts/ci/maxapp` or the same path in src's main checkout (a seeded worktree), by its raw span with plain `maxapp` in a copied `test` or `test_file` (T5, amended after council round 4).
Ruling: no automatic rerun (because a rerun races a newer push in the same concurrency group; cost if wrong: a flaky red run needs a manual `gh run rerun`).
Ruling: a check in the workflow, not `[skip ci]` in `backlog_ship.py`, skips the bump commit (other projects' bumps stay unchanged).
Ruling: no separate lint job (the unit layer runs ruff and ty; cost if wrong: a ruff failure shows inside a shard).
Ruling: `fail-fast: false` (a lead fixes every failure from one run; cost: about 3 free runner minutes per red run).
Ruling: setup-uv v10.4.0, not v10.4.2 (5 days old; Renovate moves it after 7 days).
Ruling: AGENTS.md changes only its type-check paragraph (B482 edits another section), docs/testing.md only its Renovate paragraph plus a new section (B478 edits the evals row).
Ruling: the measured wall time goes into the PR body, not docs (it goes stale).

## Coverage

| Category | State | Basis |
|---|---|---|
| Scope and success criteria | settled | Max's answers. Success: Rollout 0 passes and the PR's CI is green with its wall time measured. |
| Domain and data model | n/a | none |
| Persistence and migration | ruled | Nothing stored; the only state change is the untracked test-cmd.json line (Rollout 0, 2). |
| Interfaces and contracts | settled | FROZEN: `run_tests.py`, `testcmd.parse_output`, `backlog_ship.py`, `maxapp ship`'s check rollup. Seam: `test_ci_contract.py` (T4). |
| UI states | n/a | No UI. |
| Concurrency and state ownership | ruled | One concurrency group per ref; `ci_suite.py` never reruns; a cancelled run falls back. |
| Error handling and recovery | ruled | Every state the script cannot use falls back to `maxapp` on mxn; DEADLINE bounds the wait. |
| Security and privacy | settled | Hosted runners, `permissions: {}` plus `contents: read`, no secrets, no `pull_request_target`, SHA pins, first-time fork contributors need approval. |
| Performance and limits | ruled | 4 shards of xdist 4, 15 min job timeout; target under 5 min per run. |
| Observability | ruled | One check per shard; the script names the run URL. |
| Testing strategy | ruled | Fake `gh` plus a local bare origin; nested pytest for shards (also under xdist); git fixtures for the version check; Rollout 0 is the end-to-end proof. |
| Compatibility | ruled | Branches without `ci.yml`, golden clones without origin and dirty trees fall back; remote golden attempts get plain `maxapp` (T5). |
| Rollout | ruled | Rollout 0-3. |
| Research unknowns | settled | Research facts table. |

```mermaid
flowchart LR
  L["lead: sl run_tests --full"] --> R["run_tests (unchanged)"] --> S["scripts/ci/maxapp shim"]
  S -- "plain SUITE, eligible" --> C["ci_suite.py: git push, gh"] --> W["ci.yml: unit 1/4..4/4"]
  W --> V["ci_version_only.py"] -- "suite=true" --> P["pytest --shard K/4"]
  S -- "other word or ineligible" --> F["real maxapp remote on mxn"]
  M["maxapp ship: bump commit"] --> W
```

## File structure

| File | Responsibility |
|---|---|
| `tests/conftest.py`, `tests/scripts/test_ci_shard.py` | `--shard K/N` and its tests |
| `scripts/ci/maxapp`, `scripts/ci_suite.py`, `tests/scripts/test_ci_suite.py` | shim, CI gate and its tests |
| `.github/workflows/ci.yml`, `scripts/ci_version_only.py`, `tests/scripts/test_ci_workflow.py` | workflow, version check and their tests |
| `renovate.json`, `tests/scripts/test_renovate_1359.py` | Renovate moves the action pins |
| `skills/subagent-driven-development/scripts/golden_remote.py`, `tests/scripts/test_golden_remote_maxapp.py` | portable test-cmd.json for remote golden attempts |
| `AGENTS.md`, `docs/testing.md`, `tests/scripts/test_ci_contract.py` | docs and the seam test |

```mermaid
flowchart LR
  T1[shard option]
  T2[ci_suite script]
  T3[workflow and Renovate]
  T4[docs and contract]
  T5[golden remote maxapp]
  %% taskgraph
  T1 --> T4
  T2 --> T4
  T3 --> T4
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T2 ci_suite script :t2, 0, 704s
  T4 docs and contract :t4, 704, 618s
  section lane 2
  T3 workflow and Renovate :t3, 0, 664s
  section lane 3
  T1 shard option :t1, 0, 584s
  section lane 4
  T5 golden remote maxapp :t5, 0, 570s
```

critical path: T2 → T4 (22.0 min) · peak width 4 · predicted build 22.0 min · predicted total ≈ 42.4 min

## Tasks

### T1 shard option · Complexity 2 · Est. context 23k
**Owns:** tests/conftest.py, tests/scripts/test_ci_shard.py, tests/scripts/test_guard_parity.py
**Components:** 1
**LOC owned:** 105
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** none (pytest hooks only)
**Produces:** pytest option `--shard K/N` (string, 1-based K); `config._superlite_shard_paths` (set of resolved `Path`, set only under `--shard`)
**Review Focus:** `test_shards_partition_the_collection`: `--co -q tests/regression` with `--shard 1/3`, `2/3` and `3/3` gives three non-empty, pairwise disjoint id sets whose union equals the run without `--shard`; `test_bad_shard_is_a_usage_error`: `--shard 4/3`, `0/3` and `x` each exit 4 with `--shard` in stderr; `test_shard_under_xdist`: a tmp project with a copy of `tests/conftest.py`, a `pytest.ini` and 12 trivial tests; `-n 2 --shard 1/3 -rA` passes exactly the ids the serial `--shard 1/3` run passes; `test_shard_keeps_the_full_collection`: in the tmp project a test in file A, under the shard that holds it, finds file B's path (deselected there) in `config._superlite_shard_paths`; `test_parity_files_collected_here_are_not_rerun` stays green and `test_parity_existing_suites` uses the stored set when present.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** run nested pytest as `sys.executable -m pytest ... -p no:cacheprovider` from the repository root (the tmp project: from its folder). The hook is `@pytest.hookimpl(trylast=True)` on `pytest_collection_modifyitems` and calls `config.hook.pytest_deselected(items=dropped)`.

### T2 ci_suite script · Complexity 6 · Est. context 34k
**Owns:** scripts/ci/maxapp, scripts/ci_suite.py, tests/scripts/test_ci_suite.py
**Components:** 2
**LOC owned:** 420
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** `testcmd.PYTEST_SUMMARY`, `testcmd.parse_output` (existing)
**Produces:** `scripts/ci/maxapp` shim; `ci_suite.SUITE` (str, Global constraints); `ci_suite.JOB = "unit"` (the job name prefix it reads); CLI `ci_suite.py remote [--timeout N] '<SUITE>'` (design section CI gate)
**Review Focus:** protocol, state, encoding. Each output test feeds stdout to `testcmd.parse_output`. `test_green_run_sums_the_shards`: 4 shard logs with summaries holding `deselected`, one with `SKIPPED tests/a.py::t - why` and one with only passes and no header, give exit 0, counts summed without `deselected`, the skipped id parsed, and the bare origin's branch at HEAD; `test_red_run_lists_failures`: a FAILED line in shard 1 and a SKIPPED line in shard 2 give exit 1 and the FAILED id parsed; `test_captured_output_is_not_read`: a log whose output above its header holds `FAILED tests/x.py::fake` and `1 failed in 0.01s` yields neither; `test_incomplete_run_is_an_error`: 3 of 4 jobs, and a `timed_out` job without summary, give `ERROR ci::unit 3/4 - timed_out, no pytest summary: <url>`, exit 1 and a parsed failed count of at least 1; `test_red_run_is_not_rerun`: a run that turns red during the wait is reported with no `run rerun` call; `test_run_lookup`: the runs call gets `head_sha`, `event=push` and `branch` and skips a newer run of another workflow path; `test_cancelled_run_falls_back`; `test_pass_through`: the shim run by its path (not through `bash`), with a word with `-k x` appended, a word with `K=V ` in front and an extra `--host h`, execs a fake real `maxapp` (later on PATH, the shim's folder first) with ARGV unchanged, and the changed-word cases print the `differs from SUITE` line; `test_fallbacks`: untracked file (nothing pushed), no ci.yml, `SUPERLITE_CI_SUITE=off`, no run within APPEAR 0.2, a run queued past DEADLINE 0.5, a failing gh call, and a green run without summaries each run the fake `maxapp` and pass its exit code through; timestamps (`2026-12-08T10:00:00.1234567Z `) and ANSI codes are stripped.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** import `testcmd` by adding `skills/subagent-driven-development/scripts` (from the script's own path) to `sys.path`. The fake `gh` is a Python script in a tmp `bin/`, first on PATH; it answers from a scenario JSON (`FAKE_GH`) and appends each argv to a calls file. A fake `git` wrapper, also first on PATH, answers `remote get-url --push origin` from the scenario, sends `push` to a local bare repository and records the destination; every other call goes to the real git. `test_push_destination_must_be_github`: a push URL naming no GitHub repository falls back without pushing. Every subprocess gets an explicit environment without `GIT_*`, `GITHUB_*`, `GH_TOKEN`, `CI_DEFAULT_BRANCH` and `SUPERLITE_CI_*` (the suite runs inside a workflow step), plus the test's own `SUPERLITE_CI_*` values. Existing gh wrappers (`backlog.py` `_gh`, `golden_case.py` `_gh_json`) have no timeout and no fallback contract, so this script has its own.

### T3 workflow and Renovate · Complexity 4 · Est. context 28k
**Owns:** .github/workflows/ci.yml, scripts/ci_version_only.py, tests/scripts/test_ci_workflow.py, renovate.json, tests/scripts/test_renovate_1359.py
**Components:** 2
**LOC owned:** 260
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** none (`--shard` by name only)
**Produces:** `.github/workflows/ci.yml` (design section Workflow); `python3 scripts/ci_version_only.py` appends `suite=true` or `suite=false` to `$GITHUB_OUTPUT` (stdout when unset)
**Review Focus:** state, file. Version tests use a git fixture. `test_bump_skips_suite`: `package.json` and `.claude-plugin/plugin.json` version changes on a branch push give `suite=false`; `test_other_field_runs_suite`: `"version"` and `"description"` changed on one line; `test_changed_allowlist_runs_suite`: a commit that also changes `.version-bump.json` gives `suite=true`; `test_mode_change_runs_suite`; `test_other_file_runs_suite`; `test_default_branch_and_pull_request_run_suite`; `test_merge_and_root_commits_run_suite`; `test_unreadable_json_runs_suite`. `test_workflow_pins_and_permissions`: every `uses:` is `owner/repo@<40 hex> # v<version>`, `permissions: {}` at the top, job `contents: read` only, no `secrets.`, no `pull_request_target`, `persist-credentials: false`, `timeout-minutes:` on the job, a step named `pytest`. `test_renovate_json_targets_the_dev_group_1359` keeps its pep621 checks and also requires the `github-actions` manager with digest pins and `minimumReleaseAge` `7 days`, still no `automerge`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** tests pass an explicit environment: `GITHUB_*` and `CI_DEFAULT_BRANCH` set by the test or removed, `GITHUB_OUTPUT` a tmp file (removed for the stdout case). renovate.json: `enabledManagers` `["pep621", "github-actions"]`, `extends` adds `helpers:pinGitHubActionDigests`, one packageRule `{"matchManagers": ["github-actions"], "minimumReleaseAge": "7 days"}`. After the change `claude plugin validate --strict .` must still pass; run it once.

### T4 docs and contract · Complexity 3 · Est. context 36k
**Owns:** AGENTS.md, docs/testing.md, tests/scripts/test_ci_contract.py
**Components:** 2
**LOC owned:** 80
**Tests:** fast cmd=uv run --group dev python -m pytest tests/scripts/test_ci_contract.py tests/scripts/test_doc_contract.py tests/scripts/test_docs_b95_testing.py tests/scripts/test_test_layers.py -q -p no:cacheprovider
**Kind:** design
**Model:** sonnet
**Consumes:** `--shard K/N` (T1) · `ci_suite.SUITE`, `ci_suite.JOB`, `scripts/ci/maxapp` (T2) · `ci.yml` (T3)
**Produces:** none (docs and a seam test)
**Review Focus:** `test_ci_contract.py`: ci.yml's `pytest` step `run` equals SUITE with `--locked` after `uv run` and ` --shard ${{ matrix.shard }}/N`, N the matrix length; the job name is `ci_suite.JOB + " ${{ matrix.shard }}/N"` and a step is named `pytest`; docs/testing.md's test-cmd.json line holds SUITE and `scripts/ci/maxapp`; `testcmd.is_remote_command` is true for `<path>/scripts/ci/maxapp remote --timeout 40 '<SUITE>'`. `docs/testing.md` gets a `## CI` section: events, shards, the version-only rule, fork PRs, the shim and its pass-through, the fallback reasons, that a full run publishes the branch, the test-cmd.json line, how to read a red run, how to retry a flaky one (`gh run rerun ID`, in full), that a `--base-skips` new skip not named as CI-only is checked by rerunning HEAD on mxn (`SUPERLITE_CI_SUITE=off sl run_tests --full`), then `sl run_tests --base-skips` again, and, if it skips only on CI, by the same test's line in the base commit's CI log; without that evidence it stays unclassified, and that a red `main` run after a merge reaches the merger by GitHub's failure email and shows in `gh run list --branch main --workflow ci.yml --limit 1`. The "Renovate PRs" paragraph says CI runs the gates on the Renovate branch: merge after CI is green, fix a new diagnostic on that branch. AGENTS.md type-check paragraph: replace "Renovate PRs get no CI here: ..." with that rule in one sentence. No other AGENTS.md paragraph changes.
**Steps:** 1 write, 2 run the cmd, 3 fix

### T5 golden remote maxapp · Complexity 2 · Est. context 22k
**Owns:** skills/subagent-driven-development/scripts/golden_remote.py, tests/scripts/test_golden_remote_maxapp.py
**Components:** 1
**LOC owned:** 50
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Consumes:** `testcmd.remote_at` (existing)
**Produces:** `golden_remote.portable_test_cmd(data: bytes) -> bytes`, used where `attempt` copies `.superlite/test-cmd.json` (golden_remote.py:145)
**Review Focus:** file, encoding. `test_shim_becomes_bare_maxapp`: `"test": "/x/scripts/ci/maxapp remote --timeout 40 'uv run pytest'"` becomes `"maxapp remote --timeout 40 'uv run pytest'"`; with a prefix `LABEL='two words' ` and in a `test_file` holding an unquoted `{files}`, everything but the path stays byte for byte; `test_other_maxapp_unchanged`: `./tools/maxapp remote ...` and `/opt/maxapp remote ...` stay unchanged; `test_other_commands_unchanged`: a config without such a word comes back byte for byte; `test_invalid_json_unchanged`: bytes that are not a JSON object come back unchanged.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** find the word with `testcmd.remote_at(shlex.split(cmd))`; rewrite only when it ends with `/scripts/ci/maxapp`, and then replace that word's text, where it occurs verbatim, in the raw string (never `shlex.join`; no verbatim match: unchanged); keep other keys and their order.

## Review Focus

Package scripts and workflow: CLI and file, categories protocol, state, file, encoding. Risks: a push of the wrong ref, a forced push, a wait with no end, a cancelled or partial run read as green, a shard split that drops or doubles tests, a version check that skips the suite for code no run tested, a pass-through that loses `--env` or `-- ARGS`.
**Probe entry:** none (`ci_suite.py` pushes and calls `gh`; the other files have no CLI a probe can call safely)

## Self-review

Each round-1 finding maps to a design line or a test; no placeholders; no two parallel tasks share a file; FROZEN files untouched.

## Council review

Plan review (5 rounds; the continue vote failed 2 of 6, every finding fixed; Neon gave no structured output in round 1):


| Member | Round 1 | Round 2 | Round 3 | Round 4 | Round 5 |
| --- | --- | --- | --- | --- | --- |
| astra | CHANGES (4 blocker, 4 should, 0 nit) | CHANGES (1 blocker, 5 should, 0 nit) | CHANGES (0 blocker, 4 should, 1 nit) | CHANGES (1 blocker, 4 should, 0 nit) | CHANGES (0 blocker, 4 should, 0 nit) |
| sol | CHANGES (3 blocker, 5 should, 0 nit) | CHANGES (2 blocker, 3 should, 0 nit) | CHANGES (1 blocker, 4 should, 0 nit) | CHANGES (0 blocker, 4 should, 0 nit) | CHANGES (0 blocker, 3 should, 0 nit) |
| opus | CHANGES (1 blocker, 6 should, 0 nit) | APPROVE (0 blocker, 0 should, 3 nit) | not asked | not asked | not asked |
| sonnet | CHANGES (0 blocker, 5 should, 2 nit) | APPROVE (0 blocker, 0 should, 1 nit) | not asked | not asked | not asked |
| neon | skipped | not asked | not asked | not asked | not asked |
| fable | not asked | CHANGES (0 blocker, 4 should, 4 nit) | APPROVE (0 blocker, 0 should, 4 nit) | not asked | not asked |

Hard plan: yes (flag: CI on a public repository, automated git pushes from test runs, and a merge gate change; disputed astra-1.7)
Vote after round 5: 2 yes, 4 no; no majority
Unconfirmed by a later round (each fixed in the plan, T2's code or T5's amendments, per the run ledger): astra-4.2, astra-4.5, sol-4.2, astra-5.1, astra-5.2, astra-5.3, astra-5.4, sol-5.1, sol-5.2, sol-5.3

Code review, sol loop (5 rounds; Sol approved in round 4; round 5 with Fable; vote 1 of 2, so it went to Max as a ruling):


| Member | Round 1 | Round 2 | Round 3 | Round 4 | Round 5 |
| --- | --- | --- | --- | --- | --- |
| sol | CHANGES (0 blocker, 3 should, 3 nit) | CHANGES (0 blocker, 0 should, 1 nit) | CHANGES (0 blocker, 1 should, 0 nit) | APPROVE (0 blocker, 0 should, 0 nit) | CHANGES (0 blocker, 1 should, 4 nit) |
| fable | not asked | not asked | not asked | not asked | APPROVE (0 blocker, 0 should, 6 nit) |

Vote after round 5: 1 yes, 1 no; no majority
Unconfirmed by a later round: sol-5.1 (fixed in fb0560f, `--untracked-files=normal`); sol-1.2 (declined, the hook's pre-existing long-line cost, filed as #1611)
