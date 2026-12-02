# B442: no node_modules links for a remote test command (#1419)

**Goal:** a run_tests run whose command goes through `maxapp remote` leaves no `node_modules` link in its mutation, task or worker tree, so the remote job unpacks; links an earlier run made are removed; local runs link as before.
**Architecture:** run_tests.py only. `link_node_modules(root, tree, spec)` is the one place both callers use: for a remote `spec["command"]` it calls a new `unlink_node_modules(root, tree)` and links nothing. The mutation tree's call moves to the spec this run executes: `run(a)` calls it once the spec is known (before the install guard), and the `--background` parent calls it with the spec its own install guard looks at.
**Tech stack:** Python 3 stdlib, git, pytest via `sl run_tests`.
**Spec:** .superlite/spec-1419.md
**Detail:** contracts
**Wave0:** none
**Coverage:** off
**Read first:** tests/scripts/test_run_tests_mutate_1178.py (the mutation-tree repo fixture: repo(), go(), fleet_env()), tests/scripts/test_run_tests_tree_node_modules.py (the isolated task tree fixture)

## Global constraints

- Files this batch may touch: skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_remote_node_modules_1419.py, docs/tools.md (append-only: add lines, never reorder, rewrite or delete an existing one). Any other file only with a coordinator ruling.
- `maxapp remote` (max-core tools/maxapp-remote:203) ships `git ls-files -z --cached --others --exclude-standard`; a `node_modules/` pattern matches folders only, so a symlink named node_modules is shipped.
- Remote means `testcmd.is_remote_command(spec["command"])` (run_tests.is_remote_command); no second predicate.
- Never write .git/info/exclude for this: it is shared with the user's checkout, where a `node_modules` pattern would hide new files of a tracked node_modules.
- Product code keeps run_tests.py's style (a `# O(...)` note per line); `uv run ty check` must stay green.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b442-remote-no-node-modules-links/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one.

## Design

Ruling: no links for a remote run instead of an info/exclude `node_modules` line (because info/exclude is shared with the user's checkout and would hide new files of a committed node_modules) (lead's ruling).
Ruling: the decision follows the command this run executes, not the project's `test`: with `test` remote and a local `test_file`, a --fast run links and a --full run unlinks (because #1419 names the test command and a local bun or vitest run needs the links) (lead's ruling).
Ruling: only a symlink whose own text leads to the run root's node_modules of the same folder is removed (compared as text, so a dangling one goes too); a real folder, a tracked link and any other link stay (because those are not run_tests' links) (lead's ruling).
LAYERS: unit

## Main diagram

```mermaid
flowchart LR
  R["run(a): spec known"] --> L["link_node_modules(root, tree, spec)"]
  B["--background parent guard"] --> L
  T["isolated task or worker tree"] --> L
  L -->|"remote command"| U["unlink_node_modules(root, tree)"]
  L -->|"local command"| K["_link_dir per package folder"]
```

## File structure

- skills/subagent-driven-development/scripts/run_tests.py: unlink_node_modules, the remote branch of link_node_modules, the mutation-tree call sites, docstring lines 28 and 40.
- tests/scripts/test_remote_node_modules_1419.py: the tests.
- docs/tools.md: one new row after the `run_tests` mutation tree row.

## Task graph

```mermaid
flowchart LR
  T1[remote runs ship no node_modules link]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 remote runs ship no node_modules link :t1, 0, 358s
```

critical path: T1 (6.0 min) · peak width 1 · predicted build 6.0 min · predicted total ≈ 16.5 min

## Run tests

### T1 remote runs ship no node_modules link · Complexity 3 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/run_tests.py, tests/scripts/test_remote_node_modules_1419.py, docs/tools.md
**Components:** 2
**LOC owned:** 170
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4 min (2 components, about 170 LOC, fast tests)
**Covers:** 1, 2, 3
**Consumes:** run_tests.link_node_modules(root, tree, spec) -> bool (existing) · run_tests.package_dirs(tree) -> list[str] (existing) · run_tests.is_remote_command(command: str) -> bool (existing) · run_tests.link_mutation_modules(project, tree) (existing)
**Produces:** run_tests.unlink_node_modules(root: Path, tree: Path) -> bool
e.g. unlink_node_modules(root, tree) with tree/node_modules -> ../../../node_modules (tree at root/.superlite/mutate/r) -> True, the link is gone
e.g. unlink_node_modules(root, tree) with a real tree/node_modules folder -> False, the folder stays
**Review Focus:** state: `test_mutation_tree_remote_run_ships_no_link`, `test_mutation_tree_remote_run_removes_earlier_links`, `test_task_tree_remote_run_ships_no_link`, `test_task_tree_remote_run_removes_earlier_links`, `test_fast_local_run_links_and_full_remote_run_unlinks`; file: `test_unlink_keeps_real_folder_and_other_link`, `test_unlink_removes_dangling_link`, `test_unlink_removes_link_of_a_folder_without_package_json`; protocol: `test_background_fast_local_run_passes_the_install_guard`
**Test code (contracts):** tests/scripts/test_remote_node_modules_1419.py. A fake `maxapp` (sh script, first on PATH) appends `git ls-files -co --exclude-standard` of its cwd to $FAKE_LOG, prints `Tests  1 passed (1)` and exits 0. The repo's .gitignore holds `.superlite/` and `node_modules/` (with the slash: that is the defect), package.json and web/package.json are committed, node_modules/ and web/node_modules/ are real folders. run_tests runs as a subprocess with SUPERLITE_STATE_DIR and SUPERLITE_FLEET_* dropped. Remote test command: `maxapp remote --timeout 40 'bun test'`, test-cmd.json language typescript, lock false.
- `test_mutation_tree_remote_run_ships_no_link`: `run_tests --full` in x/.superlite/mutate/rev-T1 exits 0; no line of $FAKE_LOG is `node_modules` or `web/node_modules`; neither path is a symlink in the tree; `git ls-files -o --exclude-standard` in the tree lists no node_modules.
- `test_mutation_tree_remote_run_removes_earlier_links`: make both links by hand as link_node_modules does (call run_tests.link_node_modules(x, tree, {"setup": "", "command": "bun test"}); assert both are symlinks), then `run_tests --full`: exit 0, both gone, $FAKE_LOG without them, x/node_modules and x/web/node_modules still real folders with their content.
- `test_task_tree_remote_run_ships_no_link`: isolate true, a plan task T1 owning src/a.test.ts (test_run_tests_tree_node_modules.py's fixture), test_file `maxapp remote --timeout 40 --kind file 'bun test {files}'`; `run_tests --fast src/a.test.ts --task T1 --plan plan.md` exits 0, no link in .superlite/trees/T1, $FAKE_LOG without node_modules.
- `test_task_tree_remote_run_removes_earlier_links`: as above with a first run on a local command (links asserted), then the remote form: both links gone.
- `test_fast_local_run_links_and_full_remote_run_unlinks`: mutation tree; test remote, test_file a local command printing `Tests  1 passed (1)`: --fast src/a.test.ts links both; --full unlinks both; --fast links them again.
- `test_unlink_keeps_real_folder_and_other_link`: a real tree/node_modules with a file in it and tree/web/node_modules -> an absolute path outside the root: unlink_node_modules returns False, both stay.
- `test_unlink_removes_dangling_link`: the links made, then x/node_modules removed: returns True, the dangling link is gone.
- `test_unlink_removes_link_of_a_folder_without_package_json`: the links made, then tree/web/package.json deleted: tree/web/node_modules is gone too (git lists the untracked link).
- `test_background_fast_local_run_passes_the_install_guard`: the project is a linked git worktree outside its main checkout (so no parent folder has a .git folder), package.json has a devDependency, test remote, test_file `npx --version {files}` style local Node runner resolved to a fake `npx` on PATH printing `Tests  1 passed (1)`; in its mutation tree `run_tests --fast src/a.test.ts --background` exits 0 and stderr lacks `node_modules missing`; then run the printed wait line's `--wait`: exit 0.
**Steps:** 1 write the tests, 2 run: FAIL (record the red summary line), 3 implement, 4 run: PASS, then tests/scripts/test_run_tests_mutate_1178.py, test_run_tests_tree_node_modules.py, test_run_tests_workspace_node_modules.py, test_run_tests_node_modules.py, test_run_tests_fast_filter_remote_1119_1120.py and every test_docs_* file that reads docs/tools.md.
**Notes:** link_node_modules: the remote check comes first, also before the `setup` and package.json checks (an earlier link goes in any case); `spec.get("command")` may be missing or None. unlink_node_modules: folders to look in are "" plus package_dirs(tree) plus the parent of every `node_modules` entry `git ls-files -co --exclude-standard` lists; a link is ours when os.path.normpath(os.path.join(os.path.realpath(link.parent), os.readlink(link))) equals str(Path(root).resolve() / d / "node_modules"); an OSError on one link is skipped. When links went, print one stderr line `run_tests: removed N node_modules link(s) in <tree name>: maxapp remote would ship them (#1419)`. Mutation tree: link_mutation_modules(project, tree, spec=None) resolves the full command when spec is None; run_main calls it without spec only when the run has no --fast (so a --fast run never unlinks and relinks under a running test); the --background parent calls it with its fast_spec before the install guard; run(a) calls link_node_modules(project, tree, spec) right before its node_install_line for an in-place non-Python spec. Keep the docstring line 28 and 40 true, and add the docs/tools.md row as a new line.

## Review Focus

Package run_tests (CLI). Probe entry below. Categories: state (links across runs of one tree), file (symlinks: real, foreign, dangling), protocol (what maxapp remote ships, the background install guard). Cases are T1's named tests.
**Probe entry:** none (the run_tests CLI runs the project's test command; a fuzzed argument starts a real run)

## Self-review

Spec 1, 2 and 3 map to T1. One task, no edges, inside the band. No placeholders.
