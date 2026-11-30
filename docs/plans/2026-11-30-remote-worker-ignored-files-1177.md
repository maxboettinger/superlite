# B355: remote workers lose git-ignored run files (#1177)

**Goal:** A brief-only worker whose brief names git-ignored files (its `Output:` path, or an existing file it reads) stays on this Mac, so nothing it writes or reads there is lost on a remote tree; a remote worker gets the run's current `test-cmd.json` and `stable.json` on every `fleet send` and remote task send.
**Architecture:** `fleet_placement.choose` gains a second brief rule after #1111's `research_local`: the new `local_only(sd, project, brief)` lists the brief's `Output:` paths and the existing files it names that lie in the project and are git-ignored (one `git check-ignore --stdin -z`), or lie in a run folder outside the project; a non-empty list keeps any remote-capable role local with one stderr line. `fleet_remote_worker` records the sha256 of the mapped `test-cmd.json` / `stable.json` its start commit carried in `<sd>/remote/<wid>/config-sent.json`; `send_brief` and `send_task` call the new `sync_config`, which pushes a changed file's mapped bytes from a temporary staging folder whose `.git` file names the project's git dir, so `remote_tree push --file .superlite/test-cmd.json` overlays the host copy at the same path.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** issue #1177; main's ruling "Brief-only workers whose Output: or reference paths are git-ignored: keep them local".
**Detail:** contracts
**Wave0:** none
**Coverage:** off

## Global constraints

- `fleet_placement.local_only(sd, project, brief) -> list[str]`, never raises:
  1. `text = Path(brief).read_text(encoding="utf-8", errors="replace")`; `OSError` returns `[str(brief)]`.
  2. `own`: `Path(brief).resolve()`, plus `review-packet-tests.md` beside it (resolved) when the brief's name is `review-packet.md` (send_brief ships both).
  3. Output candidates (whether or not they exist): every match of `OUTPUT = re.compile(r"^\s*(?:[-*]\s+)?\**Output:\**\s*`?([^`\s]+)", re.M)` in the whole text, group 1 with trailing ``.,;:)`*`` stripped.
  4. Reference candidates: text with fenced code blocks dropped (as `fleet.outside_paths` does: a line starting ```` ``` ```` or `~~~` opens, the same char at least as long closes), every match of `NAMED = re.compile(r"(?<![^\s`'\"(\[{<=,>])(?:file://)?((?:~/|/|\.{1,2}/)?[\w.@%+#~-]+(?:/[\w.@%+#~-]+)+)")`, group 1 with trailing `.` stripped, kept only when it is an existing regular file (`os.path.isfile` after resolving).
  5. A candidate resolves as `os.path.expanduser(tok)`; absolute stays, relative joins `project`; then `Path(...).resolve()`. Candidates in `own` drop out; first-seen order, Outputs first, no duplicates.
  6. With `proj = Path(project).resolve()`, `sdr = Path(sd).resolve()`: a candidate at or below `proj` is checked by `subprocess.run(["git", "-C", str(proj), "check-ignore", "--stdin", "-z"], input="\0".join(rels) + "\0", capture_output=True, text=True, timeout=GIT_TIMEOUT_S)` with `GIT_TIMEOUT_S = 10` (only when at least one such candidate exists): exit 0 keeps the rel paths stdout lists (NUL-split, non-empty), exit 1 keeps none, any other exit, `OSError` or `subprocess.SubprocessError` keeps all of them. Tracked files are never listed by `check-ignore`, so they never count. A candidate below `sdr` but not below `proj` always counts. Any other candidate (outside both) never counts.
  7. Returns the kept paths in candidate order: project-relative posix paths for in-project ones, absolute strings for the others.
- `fleet_placement.choose(sd, role, project, now=None, brief=None)`: right after the `research_local` check, `if brief is not None:` call `local_only`; a non-empty list prints exactly `f"placement: {role} worker stays local: its brief names git-ignored {named}, which a remote tree neither carries nor brings back (#1177)"` to stderr, `named = ", ".join(paths[:3]) + (f" and {len(paths) - 3} more" if len(paths) > 3 else "")`, and returns None. Every role in `ROLES` is checked; `brief=None` (taskgraph implementers) is unchanged.
- `fleet_remote_worker.CONFIG_FILES = ("test-cmd.json", "stable.json")`; spawn's `for extra in (...)` loop iterates it.
- `fleet_remote_worker.config_delta(sd, wid, mapped) -> tuple[dict[str, bytes], dict[str, str]]`: for each name of `CONFIG_FILES` with `<sd>/<name>` a file, `data = mapped(read_bytes())`, `sha = hashlib.sha256(data).hexdigest()`; returns (name -> data for names whose sha differs from `<sd>/remote/<wid>/config-sent.json`; a missing or unreadable record counts every present file, name -> sha of every present file).
- `fleet_remote_worker._config_sent(sd, wid, shas)`: writes `<sd>/remote/<wid>/config-sent.json` (`json.dumps(shas, indent=1)`), creating the folder. spawn calls it right after `_briefs_sent(sd, wid, listing)` with the sha256 of each config blob its start commit carried (keys: bare names, `test-cmd.json`).
- `fleet_remote_worker.staged(project, files)`: a `contextlib.contextmanager`; `git -C <project> rev-parse --absolute-git-dir` (timeout `GIT_TIMEOUT_S`; failure raises `OSError("cannot find the git dir of <project>: <stderr>")`); a `tempfile.TemporaryDirectory(prefix="sl-sync-")` holds `.git` with the text `gitdir: <git dir>\n` and each `files` key (a posix path relative to the folder) with its bytes; yields the folder `Path`; the folder is gone after the block. `git -C <folder> rev-parse --show-toplevel --git-common-dir` then names the folder and the project's common dir, so `remote_tree push` run there finds the same repository and tree.
- `fleet_remote_worker.sync_config(sd, wid, rec, project, mapped) -> list[str]`: `changed, shas = config_delta(sd, wid, mapped)`; nothing changed returns `[]` (no push, no write). Else `files = {f".superlite/{n}": b for n, b in changed.items()}`, `with staged(project, files) as root: fr.push(rec["label"], str(root), rec["name"], None, sorted(files))`; `fr.RemoteError` raises `OSError(str(e))` (as the briefs push does); after success `_config_sent(sd, wid, shas)`, print `f"{wid}: {', '.join(sorted(files))} re-synced to {rec['label']} (#1177)"` to stderr and return `sorted(files)`.
- `send_brief` calls `sync_config(sd, wid, rec, project, _mapper(sd, project, rec["tree"], rec["plugin"], None))` after its briefs push and before the prompt; `send_task` calls `sync_config(sd, wid, rec, project, mapped)` after its briefs block and before the prompt. Both for any run folder, inside the project or not.
- Every code line in the two scripts ends with its `# O(...)` complexity comment like its neighbours; each module docstring gains one line naming its #1177 rule.
- Files this batch may touch: skills/subagent-driven-development/scripts/fleet_placement.py, skills/subagent-driven-development/scripts/fleet_remote_worker.py, docs/fleet.md, the test files each task owns and this plan. fleet.py, fleet_io.py, fleet_report.py, run_tests.py, trees.py, finish.py, pt_review.py, mutate.py, SKILL.md and orchestrator.md belong to other batches or need no change: never edit them. An existing test that breaks: name it in the report, do not edit it without the lead's word.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b355-remote-worker-ignored-files/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

Ruling: main's ruling "keep them local" covers both the `Output:` path and the files a brief reads; files under `<sd>/briefs/` count too, although #1090 ships that folder, because #1177 saw `.superlite/briefs/ref/` files missing on a remote tree (lead's ruling).
Ruling: a reference counts only as an existing regular file (a folder token such as `.build/DerivedData` or `--plan .superlite` never does); an `Output:` path counts whether or not it exists; ignoredness is git's own (`check-ignore`, so `.git/info/exclude` and tracked files are honoured); a git failure keeps the worker local, as every placement failure does (lead's ruling).
Ruling: [scope] the re-sync covers `stable.json` too, the other run file spawn's start commit carries, and runs on every `fleet send` and remote task send, only when the mapped bytes changed since the last push (lead's ruling).
Ruling: the re-sync pushes mapped bytes (local paths named as the host's, as spawn does) through a temporary staging folder whose `.git` file names the project's git dir, since `remote_tree push --file` ships a file from its run folder at the same relative path and the project's own `.superlite/test-cmd.json` must stay unmapped (lead's ruling).

## Main diagram

```mermaid
flowchart LR
  FS["fleet spawn --brief"] --> PL["fleet._placed"] --> CH["fleet_placement.choose"]
  CH --> RL["research_local (#1111)"]
  CH --> LO["local_only(sd, project, brief)"]
  LO --> GI["git check-ignore --stdin -z"]
  LO -->|"non-empty"| LOC["local + stderr line"]
  SB["send_brief / send_task"] --> SC["sync_config"]
  SC --> CD["config_delta vs config-sent.json"]
  SC --> ST["staged(project, files)"] --> PU["fr.push --file .superlite/test-cmd.json"]
  SP["spawn start commit"] --> CS["_config_sent"]
```

## File structure

- skills/subagent-driven-development/scripts/fleet_placement.py: `local_only`, `OUTPUT`, `NAMED`, `GIT_TIMEOUT_S`; `choose` rule; docstring line.
- skills/subagent-driven-development/scripts/fleet_remote_worker.py: `CONFIG_FILES`, `config_delta`, `_config_sent`, `staged`, `sync_config`; spawn record; send_brief and send_task calls; docstring line.
- docs/fleet.md: two bullets in "Remote machines".
- tests/scripts/test_fleet_placement_ignored_1177.py, tests/scripts/test_fleet_remote_config_1177.py: new.

## Task graph

```mermaid
flowchart LR
  T1[placement keeps ignored briefs local]
  T2[remote sends re-sync run config]
  T3[fleet docs name 1177]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T2 remote sends re-sync test-cmd.json an :t2, 0, 484s
  section lane 2
  T1 a brief naming git-ignored files keep :t1, 0, 481s
  section lane 3
  T3 fleet docs name the 1177 rules :t3, 0, 439s
```

critical path: T2 (8.1 min) · peak width 3 · predicted build 8.1 min · predicted total ≈ 22.6 min

## Placement

### T1 a brief naming git-ignored files keeps its worker local · Complexity 3 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/fleet_placement.py, tests/scripts/test_fleet_placement_ignored_1177.py
**Components:** 1
**LOC owned:** 140
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Produces:** fleet_placement.local_only(sd, project, brief) -> list[str]
e.g. local_only(sd, proj, "/p/.superlite/briefs/W.md") with the line `Output: .superlite/research/x.md` and `.superlite/` ignored -> [".superlite/research/x.md"]
e.g. local_only(sd, proj, "/p/.superlite/briefs/R.md") naming only tracked `src/a.py` -> []
e.g. local_only(sd, proj, "/p/.superlite/briefs/R.md") naming `/p/.superlite/briefs/ref/notes.md` (exists) -> [".superlite/briefs/ref/notes.md"]
**Review Focus:** state: every remote-capable role with a brief is checked, `brief=None` is not; protocol: tracked files under an ignored-looking folder never count, a missing reference never counts, a missing Output counts; errors: git failure and an unreadable brief mean local, never a raise out of `choose`.
**Test code (contracts):** new file tests/scripts/test_fleet_placement_ignored_1177.py; reuse `env` and `workers` from test_fleet_placement (as test_fleet_placement_research_1111.py does). Per test: make `env.proj` a git repo (`git init -q`, `.gitignore` holding `.superlite/` and `build/`, `src/a.py` committed with a local `user.name`/`user.email`), `workers(env, None, None, None)`, brief under `env.sd / "briefs"`.
- `test_output_in_ignored_folder_stays_local`: brief `"Output: .superlite/research/x.md\n"` (file absent) -> `choose(env.sd, "implementer", env.proj, now=1.0, brief=b) is None`; stderr holds `placement: implementer worker stays local: its brief names git-ignored .superlite/research/x.md, which a remote tree neither carries nor brings back (#1177)`.
- `test_bold_and_bullet_output_lines`: `"- **Output:** `build/out.md`\n"` -> `local_only(...) == ["build/out.md"]`.
- `test_absolute_output_under_project`: `f"Output: {env.proj}/.superlite/notes/y.md"` -> `[".superlite/notes/y.md"]`.
- `test_existing_ignored_reference_stays_local`: `.superlite/briefs/ref/notes.md` exists; brief `f"Read {env.sd}/briefs/ref/notes.md."` -> research `choose(...) is None` and `local_only == [".superlite/briefs/ref/notes.md"]`.
- `test_tracked_and_missing_references_are_placed`: brief `"Read src/a.py and .superlite/research/missing.md."` -> `choose(env.sd, "research", ...) == "box"` and no `#1177` on stderr.
- `test_brief_itself_and_folders_do_not_count`: brief names its own path, `--plan .superlite` and `.build/DerivedData` -> `[]`.
- `test_review_packet_tests_beside_packet_do_not_count`: brief `env.sd / "review-packet.md"` naming `.superlite/review-packet-tests.md` (exists) -> `[]`.
- `test_fenced_reference_does_not_count`: an existing ignored file named only inside a ```` ``` ```` block -> `[]`.
- `test_run_folder_outside_project_counts`: `sd2 = tmp_path / "osd"` with `notes.md`; brief in the project naming `str(sd2 / "notes.md")` -> `local_only(sd2, env.proj, b) == [str((sd2 / "notes.md").resolve())]`.
- `test_more_than_three_named`: four ignored Output lines -> stderr names the first three and ` and 1 more`.
- `test_git_failure_keeps_local`: `env.proj` not a git repo, existing `notes/x.md` named -> `["notes/x.md"]`; monkeypatch `fp.subprocess.run` to raise `subprocess.TimeoutExpired(["git"], 10)` -> same.
- `test_unreadable_brief_keeps_local`: a missing brief path -> `local_only(...) == [str(path)]`.
- `test_no_brief_is_unchanged`: `choose(env.sd, "implementer", env.proj, now=1.0) == "box"`.
**Steps:** 1 write the tests, 2 run: FAIL, 3 implement per Global constraints, 4 run: PASS (also the existing tests/scripts/test_fleet_placement*.py).

## Remote worker

### T2 remote sends re-sync test-cmd.json and stable.json · Complexity 3 (O-1) · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/fleet_remote_worker.py, tests/scripts/test_fleet_remote_config_1177.py
**Components:** 1
**LOC owned:** 150
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Produces:** fleet_remote_worker.sync_config(sd, wid, rec, project, mapped) -> list[str]
e.g. sync_config(sd, "W1", rec, proj, m) after test-cmd.json changed since spawn -> [".superlite/test-cmd.json"]
e.g. sync_config(sd, "W1", rec, proj, m) with nothing changed -> []
**Produces:** fleet_remote_worker.config_delta(sd, wid, mapped) -> tuple[dict[str, bytes], dict[str, str]]
**Produces:** fleet_remote_worker.staged(project, files) -> ContextManager[Path]
**Review Focus:** protocol: the host copy holds mapped bytes at `.superlite/test-cmd.json`, the local file stays unmapped, the push runs from the staging folder; state: config-sent.json written at spawn and after each push, unchanged files never pushed twice, an old record-less worker gets one push; errors: a failed push is an OSError and leaves the record unchanged, the staging folder is removed on success and failure.
**Test code (contracts):** new file tests/scripts/test_fleet_remote_config_1177.py; reuse `world`, `plan_for`, `start_files`, `show` from test_fleet_remote_worker and `pushes`, `files_of` from test_fleet_remote_briefs_1090.
- `test_spawn_records_config_sent`: `world.sd / "test-cmd.json"` written `{"test": "pytest"}` before spawn (research) -> `config-sent.json` == `{"test-cmd.json": sha256 of the start commit's `.superlite/test-cmd.json` bytes}`.
- `test_send_brief_resyncs_changed_test_cmd`: spawn research, then rewrite test-cmd.json naming `{files}` and `str(world.proj)`; `rw.send_brief(...)` -> the host tree's `.superlite/test-cmd.json` names `{files}` and the tree path, not `str(world.proj)`; the local file still names `str(world.proj)`; the config push's logged `cwd` is not `world.proj`; stderr holds `W1: .superlite/test-cmd.json re-synced to box (#1177)`.
- `test_unchanged_config_is_not_pushed`: two sends with no change -> no push with `--file .superlite/test-cmd.json` after the spawn.
- `test_send_task_resyncs_stable_json`: implementer via `plan_for`, `stable.json` written after spawn, `rw.send_task(...)` -> host tree holds it.
- `test_missing_record_pushes_once`: delete `config-sent.json` after spawn; first send pushes test-cmd.json, the second does not.
- `test_staged_names_the_project_repo`: real git repo `world.proj`; inside `with rw.staged(world.proj, {".superlite/test-cmd.json": b"{}"}) as root:` `git -C root rev-parse --show-toplevel --git-common-dir` gives `root.resolve()` and `(world.proj / ".git").resolve()`, the file reads `{}`; after the block `root` does not exist.
- `test_staged_outside_git_raises`: a plain folder -> `OSError` naming `cannot find the git dir`.
- `test_push_failure_raises_and_keeps_record`: monkeypatch `rw.fr.push` to raise `fr.RemoteError("down")` for a call whose files include `.superlite/test-cmd.json` -> `sync_config` raises `OSError`; `config-sent.json` unchanged; no `sl-sync-` folder left in `tempfile.gettempdir()` from this call (compare listings).
**Steps:** 1 write the tests, 2 run: FAIL, 3 implement per Global constraints, 4 run: PASS (also tests/scripts/test_fleet_remote_worker.py, test_fleet_remote_briefs_1090.py, test_fleet_remote_briefs_1067.py, test_fleet_remote_brief_taken_971.py, test_fleet_remote_worker_1109_1112.py).

## Docs

### T3 fleet docs name the #1177 rules · Complexity 1 (O-1) · Est. context 22k
**Owns:** docs/fleet.md
**Components:** 1
**LOC owned:** 3
**Tests:** fast cmd=grep -q "neither carries nor brings back (#1177)" docs/fleet.md && grep -q "config-sent.json" docs/fleet.md
**Model:** haiku
**Kind:** mechanical
**Steps:** 1 in docs/fleet.md "## Remote machines", right after the bullet that starts "- A research worker whose brief names a path the lead brief's research line lists", add the bullet: "- A worker spawned with `--brief` whose brief names git-ignored files stays here: its `Output:` path (whether or not it exists) or an existing file it reads that `git check-ignore` reports (tracked files never count; `.superlite/briefs/` counts too), or a file in a run folder outside the project; stderr says `placement: <role> worker stays local: its brief names git-ignored ..., which a remote tree neither carries nor brings back (#1177)`. A remote tree brings back tracked changes only, so a remote worker would lose such an output; a git failure keeps the worker here." 2 right after the paragraph that starts "A remote write worker gets this Mac's git identity", add the paragraph: "`fleet send` and a remote task send re-sync the run's `test-cmd.json` and `stable.json`: when their bytes (local paths named as the host's) changed since the last push, recorded as sha256 in `<sd>/remote/<wid>/config-sent.json` at spawn and after each push, they are pushed to `.superlite/` of the worker's tree first, from a temporary folder whose `.git` file names the project's git dir; stderr says `Wn: .superlite/test-cmd.json re-synced to <label> (#1177)`; a failed push fails the send." 3 run the Tests command: exit 0. Change nothing else.

## Review Focus

- fleet_placement.py (library, no runnable entry): state, protocol, errors cases in T1.
- fleet_remote_worker.py (library): protocol, state, errors cases in T2.
**Probe entry:** none (library modules; their tests drive them).

## Self-review

Coverage: #1177 Output and reference paths T1, test-cmd.json re-sync T2, docs T3. No placeholders. The three tasks share no file and consume nothing from each other.
