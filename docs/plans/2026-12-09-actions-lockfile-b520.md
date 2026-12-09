# B520: GitHub workflow lockfile for CI (#1636)

**Goal:** CI's actions are pinned by `.github/workflows/actions.lock` instead of inline SHAs, a verify workflow checks the lock on every push, and Renovate keeps updating tags and the lock.
**Architecture:** configuration only. ci.yml names exact tags; actions.lock (the `gh actions-lock` layout) pins each action's commit and owner and repo ids; a new workflow runs GitHub's verify action; renovate.json stops digest pinning. One new unit test reads the lock and every workflow; two existing tests change their pin and extends assertions.
**Tech stack:** GitHub Actions YAML, JSON, Python 3 tests via `sl run_tests`.
**Spec:** .superlite/spec-b520.md
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: .github/workflows/actions.lock, .github/workflows/ci.yml; also (held by no started batch, named in notes.md): .github/workflows/verify-lockfile.yml, renovate.json, docs/testing.md, tests/scripts/test_ci_workflow.py, tests/scripts/test_renovate_1359.py, new tests/scripts/test_actions_lock_1636.py.
- Tests name no action version, commit or id, so a Renovate bump passes them unchanged (#1500).
- The `gh actions-lock` extension is not installed and is not installed by anyone in this run; the lock is written from the verbatim block in T1 (values verified with `gh api` on 2026-12-09).
- Standing note from main: This Mac (maxmini-2) is busy today with macOS-only work for another project, so put compute on mxn. Run the unit layer only through `sl run_tests --full` or `python3 scripts/test_layers.py run unit`; both run on mxn through `maxapp remote`. Never run the whole pytest suite on this Mac. Local runs only for the test files a change touches (`sl run_tests --fast <files>`). Run the headless, tui and evals layers once per batch, not per edit. This round cuts slop and takes performance wins without breaking a feature. A cut names its evidence: no caller (grep, including docs, hooks, agents, commands and .pi), or a test whose assertions another test already holds. A performance change names its numbers before and after, measured the same way. Keep every documented behaviour; when a cut changes one, update docs/ in the same batch. File no issue yourself: write each new problem as a `Follow-up:` line in your notes.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b520-ci-actions-lockfile-trial/.superlite/simulators.txt; never list one you did not create; erase a clone before its first boot (`xcrun simctl erase <udid>`); ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

Ruling: #1636 adopts the lockfile (Max's decision, answer-1).
Ruling: the verify step is its own workflow, not a ci.yml job: scripts/ci_suite.py reads ci.yml's run conclusion, so a red verify job there would turn a CI-shim `run_tests --full` red with no failing test named (lead's ruling).
Ruling: verify-lockfile.yml runs on every push, with no `paths:` filter: a paths filter may skip the ship push of a new branch, and the job is one short parallel runner job (lead's ruling).
Ruling: renovate.json drops `helpers:pinGitHubActionDigests`: the lock holds the commits, and the helper would turn tags back into SHA pins (lead's ruling).
Ruling: the lock keeps the tool's three header comment lines, so `gh actions-lock` and Renovate treat it as theirs; notes.md says it was written from verified values (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  W["ci.yml and verify-lockfile.yml: uses owner/repo@vX.Y.Z"] --> L["actions.lock: ref, commit, owner_id, repo_id"]
  L --> R["GitHub runner: checks the lock at job start"]
  L --> V["verify-lockfile.yml: gh-actions-lock --verify"]
  B["Renovate github-actions manager"] -->|"bumps tag, reruns gh actions-lock"| L
  T["tests/scripts/test_actions_lock_1636.py"] -->|reads| W
  T -->|reads| L
```

## File structure

- .github/workflows/actions.lock: the lock, verbatim from T1.
- .github/workflows/ci.yml: three `uses:` lines name exact tags.
- .github/workflows/verify-lockfile.yml: runs the verify action on every push.
- renovate.json: `extends` is `["config:recommended"]`.
- docs/testing.md: `## CI` gains an `Action pins` bullet.
- tests/scripts/test_actions_lock_1636.py: lock coverage, entry shape, exact tags, verify workflow.
- tests/scripts/test_ci_workflow.py: the pin regex accepts an exact tag, refuses a SHA.
- tests/scripts/test_renovate_1359.py: the extends assertion.

## Task graph

```mermaid
flowchart LR
  T1[workflow lockfile]
  T2[plan pass test and docs fixes]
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
  T1 workflow lockfile :t1, 0, 549s
  T2 plan pass test and docs fixes :t2, 549, 483s
```

critical path: T1 → T2 (17.2 min) · peak width 1 · predicted build 17.2 min · predicted total ≈ 36.0 min

## ci

**Probe entry:** none (configuration files; the tests read them)

### T1 workflow lockfile · Complexity 2 (O-1) · Est. context 30k
**Owns:** .github/workflows/actions.lock, .github/workflows/ci.yml, .github/workflows/verify-lockfile.yml, renovate.json, docs/testing.md, tests/scripts/test_actions_lock_1636.py, tests/scripts/test_ci_workflow.py, tests/scripts/test_renovate_1359.py
**Components:** 2
**LOC owned:** 170
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 3 min (2 components, about 170 LOC, fast tests)
**Covers:** 1, 2, 3, 4
**Consumes:** none
**Produces:** none (configuration and tests)
**Review Focus:** file: every workflow under .github/workflows is in the lock with exactly its uses; encoding: the lock parser reads the tool's quoting and an empty `[]` workflow; state: no unused entry survives
**Test code (contracts):** in tests/scripts/test_actions_lock_1636.py, with a module helper `read_lock(text: str) -> tuple[dict[str, list[str]], dict[str, dict]]` that parses the tool's fixed layout (top-level `version:`, `workflows:`, `dependencies:`; 4-space quoted keys, a workflow key may end `: []`; 8-space `- '<ref>'` items or `field: 'text'` / `field: <int>` lines; an 8-space `uses:` field followed by 12-space `- '<ref>'` items; `#` comment lines skipped) and `uses_of(path: Path) -> list[str]` (sorted distinct values of every `uses:` line, local `./` uses left out):
- `test_read_lock_parses_the_tool_layout`: on the text below, `read_lock` returns workflows `{".github/workflows/a.yml": ["o/a@v1.0.0"], ".github/workflows/b.yml": []}` and dependencies `{"o/a@v1.0.0": {"ref": "v1.0.0", "commit": "sha1-" + "a" * 40, "owner_id": 1, "repo_id": 2, "uses": ["o/t@" + "b" * 40]}, "o/t@" + "b" * 40: {"ref": "v2.0.0", "commit": "sha1-" + "b" * 40, "owner_id": 1, "repo_id": 3}}`. Input: the three header comment lines, `version: 'v0.0.3'`, `workflows:`, `    '.github/workflows/a.yml':`, `        - 'o/a@v1.0.0'`, `    '.github/workflows/b.yml': []`, `dependencies:`, then the two entries in that layout (the first with `        uses:` and `            - 'o/t@bbbb...'`).
- `test_every_workflow_is_locked_with_its_uses`: for each `*.yml` in .github/workflows, `workflows[".github/workflows/<name>"] == uses_of(file)`; the lock's workflow keys equal that set of paths.
- `test_every_locked_ref_has_a_well_formed_entry`: every ref in a workflow list or an entry's `uses` is a dependencies key; per entry `ref == key.split("@", 1)[1]` for a tag key (a key whose ref is 40 hex keeps a tag `ref`, so only check `ref` is non-empty there), `commit` matches `sha1-[0-9a-f]{40}`, `owner_id` and `repo_id` are ints above 0.
- `test_lock_has_no_unused_entry`: every dependencies key appears in some workflow list or some entry's `uses`.
- `test_workflows_use_exact_tags`: every `uses:` line in every workflow, stripped, fully matches `[\w.-]+/[\w.-]+@(?:[\w-]+/)?v\d+\.\d+\.\d+`; the same regex refuses `actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1` and `actions/checkout@v7`.
- `test_verify_workflow_checks_the_lock_read_only`: verify-lockfile.yml has `^permissions: \{\}$`, exactly one `contents: read` and no other `: read`/`: write` permission, `branches: ["**"]` under push, `workflow_dispatch:`, the same `if:` line as ci.yml's unit job, one `uses: github/gh-actions-lock@verify/v...` line, `persist-credentials: false` once per `actions/checkout@`, no `secrets.`, no `pull_request_target`.
- tests/scripts/test_ci_workflow.py line 146: the regex becomes `[\w.-]+/[\w.-]+@v\d+\.\d+\.\d+` (exact tag, nothing after it).
- tests/scripts/test_renovate_1359.py line 10: `cfg["extends"] == ["config:recommended"]`.
**Steps:** 1 write the new test file and the two test edits, 2 run `<sl> run_tests --fast tests/scripts/test_actions_lock_1636.py tests/scripts/test_ci_workflow.py tests/scripts/test_renovate_1359.py --task T1`: every new test but `test_read_lock_parses_the_tool_layout` and the two edited tests FAIL (red line), 3 write actions.lock and verify-lockfile.yml verbatim from the blocks below, edit ci.yml's three `uses:` lines to `actions/checkout@v7.0.1`, `astral-sh/setup-uv@v10.4.0`, `actions/setup-node@v7.1.0` (drop the `# vX` comment, change nothing else), set renovate.json `extends` to `["config:recommended"]` (keep its formatting), add the docs bullet below, 4 rerun: PASS, plus `uv run ruff check tests/scripts/test_actions_lock_1636.py` clean.
**Notes:** `.github/workflows/actions.lock`, verbatim (4-space indent, single quotes, keys sorted, final newline):

```yaml
# This file is machine-generated by `gh actions-lock`.
# Do not edit by hand; run `gh actions-lock` to update.
# Docs: https://gh.io/actions-lockfile
version: 'v0.0.3'
workflows:
    '.github/workflows/ci.yml':
        - 'actions/checkout@v7.0.1'
        - 'actions/setup-node@v7.1.0'
        - 'astral-sh/setup-uv@v10.4.0'
    '.github/workflows/verify-lockfile.yml':
        - 'actions/checkout@v7.0.1'
        - 'github/gh-actions-lock@verify/v0.5.1'
dependencies:
    'actions/checkout@v7.0.1':
        ref: 'v7.0.1'
        commit: 'sha1-3d3c42e5aac5ba805825da76410c181273ba90b1'
        owner_id: 44036562
        repo_id: 197814629
    'actions/setup-node@v7.1.0':
        ref: 'v7.1.0'
        commit: 'sha1-949feb2413d6458794dcd2491c4babbbce0c15c1'
        owner_id: 44036562
        repo_id: 189476904
    'astral-sh/setup-uv@v10.4.0':
        ref: 'v10.4.0'
        commit: 'sha1-1db35dd8eee11c5894872e0b383ae6c406cf738d'
        owner_id: 115962839
        repo_id: 846733598
    'github/gh-actions-lock@verify/v0.5.1':
        ref: 'verify/v0.5.1'
        commit: 'sha1-5fa07d19c267d19e29f4341f10fdf7f516375038'
        owner_id: 9919
        repo_id: 1217640442
```

`.github/workflows/verify-lockfile.yml`, verbatim:

```yaml
name: verify-lockfile

on:
  push:
    branches: ["**"]
  pull_request:
  workflow_dispatch:

permissions: {}

concurrency:
  group: verify-lockfile-${{ github.ref != 'refs/heads/main' && github.ref || github.run_id }}
  cancel-in-progress: true

jobs:
  verify:
    if: github.event_name != 'pull_request' || github.event.pull_request.head.repo.full_name != github.repository
    runs-on: ubuntu-24.04
    timeout-minutes: 5
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@v7.0.1
        with:
          persist-credentials: false
      - uses: github/gh-actions-lock@verify/v0.5.1
```

docs/testing.md, a new bullet after the `- Fork pull requests run ...` bullet of `## CI`, verbatim: ``- Action pins: `.github/workflows/actions.lock` pins every action of every workflow to a commit, with its owner and repository ids, and the workflows name exact tags (`actions/checkout@v7.0.1`). GitHub checks the lock when a job starts, and `verify-lockfile.yml` runs `github/gh-actions-lock`'s verify action on every push. Renovate bumps a tag and rewrites the lock in the same pull request. After editing a `uses:` line by hand, run `gh actions-lock` (the `gh` extension `github/gh-actions-lock`) and commit the lock with the workflow (#1636).``

### T2 plan pass test and docs fixes · Complexity 2 (O-1) · Est. context 26k
**Owns:** tests/scripts/test_actions_lock_1636.py, docs/testing.md
**Components:** 1
**LOC owned:** 60
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 2 min (1 component, about 60 LOC, fast tests)
**Covers:** 1, 3, 4
**Consumes:** none
**Produces:** none (test and docs fixes from the plan pass)
**Review Focus:** file: `.yaml` workflows are found like `.yml` ones; state: an unused entry that only another unused entry names is caught; protocol: the verify workflow keeps its triggers, online mode and step order
**Test code (contracts):** in tests/scripts/test_actions_lock_1636.py:
- one helper `workflow_files() -> list[Path]`: sorted `*.yml` and `*.yaml` files of .github/workflows; every check that walks the workflows (`test_every_workflow_is_locked_with_its_uses`, `test_workflows_use_exact_tags`) uses it instead of its own glob (plan-1-astra-4, plan-1-sol-6).
- a helper `reachable(workflows: dict[str, list[str]], deps: dict[str, dict]) -> set[str]`: the refs the workflow lists name, plus every ref reached through entries' `uses`, transitively. `test_lock_has_no_unused_entry` asserts `set(deps) == reachable(workflows, deps)` (plan-1-astra-6).
- `test_reachable_skips_a_disconnected_cycle`: with workflows `{"w.yml": ["o/a@v1.0.0"]}` and deps `{"o/a@v1.0.0": {}, "o/x@v1.0.0": {"uses": ["o/y@v1.0.0"]}, "o/y@v1.0.0": {"uses": ["o/x@v1.0.0"]}}`, `reachable` returns `{"o/a@v1.0.0"}`; with `"o/a@v1.0.0": {"uses": ["o/t@v2.0.0"]}` and `"o/t@v2.0.0": {}` it returns `{"o/a@v1.0.0", "o/t@v2.0.0"}`.
- `test_verify_workflow_checks_the_lock_read_only` also asserts (plan-1-astra-7, plan-1-sol-4): a top-level `pull_request:` trigger; no `paths:` or `paths-ignore:` anywhere; the verifier step has no `with:` and no `args:` (its default `--verify`, the online check), and the text holds no `--verify-local`; the `actions/checkout@` line comes before the `github/gh-actions-lock@verify/` line.
- docs/testing.md, the `- Action pins:` bullet gains this sentence before `(#1636)` (plan-1-astra-3, plan-1-sol-2): ``Renovate does not move the verify action's prefixed tag (`verify/vX.Y.Z`): bump it by hand from the [`verify/v*` tags](https://github.com/github/gh-actions-lock/tags), then run `gh actions-lock`.``
**Steps:** 1 write `test_reachable_skips_a_disconnected_cycle` and the new assertions, 2 run `<sl> run_tests --fast tests/scripts/test_actions_lock_1636.py --task T2`: `test_reachable_skips_a_disconnected_cycle` FAILS (no helper yet), 3 add the helpers, switch the checks to them, edit the docs bullet, 4 rerun: PASS, plus `uv run ruff check tests/scripts/test_actions_lock_1636.py` clean.

## Review Focus

- ci (configuration, app type file): file: the lock lists exactly each workflow's uses and nothing unused; encoding: the parser reads the tool's quoting; state: a Renovate bump (tag and lock change together) still passes every test, since no test names a version.
- The four lock entries match the values in .superlite/research/decision-1636.md and the verify action's entry (`verify/v0.5.1`, commit 5fa07d19c267d19e29f4341f10fdf7f516375038, owner 9919, repo 1217640442).

## Self-review

All four spec sections map to T1; no placeholder; one task, no edge; the verbatim blocks hold every value the lock needs.
