# B373: the saved-file grant never reads, writes or deletes through a symlinked parent (#1232)

**Goal:** `fleet_remote_collect._grant_set` (the `sl fleet collect Wn` grant of saved files) rules every path exactly as `remote_apply.apply` does since B369: it never writes or deletes through a symlink; a path behind its shallowest symlink parent counts as absent only when that link's deletion is granted in the same set (or the path is itself a deletion); anything else is a conflict that writes nothing. The two code paths share one per-path judge, one write helper and one in-way check in `remote_apply.py`, so they cannot drift.
**Architecture:** `remote_apply.py` gains `_judge` (the per-path three-state verdict now inline in `apply`, incl. the shallowest-symlink-parent rule and `_in_way`), `_put` (B359's grant writer, moved from fleet_remote_collect.py) and `_write` (deletions first, each through `_put`). `apply` calls `_judge` and `_write`; `_grant_set` calls the same two; fleet_remote_collect.py drops its `_local`, `_put` and `_in_way`.
**Tech stack:** Python 3 stdlib, pytest via `sl run_tests`.
**Spec:** issue #1232 (Expected: "a grant follows `remote_apply.apply` (`remote_apply.py:122`). It never writes or deletes through a symlink. A path behind its shallowest symlink parent counts as absent only when that link is deleted (or the path is a deletion). Anything else is a conflict that writes nothing." Fix: "have `_grant_set` use one shared `_in_way` and `_put` from `remote_apply.py`, so the two copies cannot drift, and port B369's symlink-parent tests to the grant.")
**Detail:** tests
**Wave0:** none

## Global constraints

- Files this batch may touch: docs/fleet.md, skills/subagent-driven-development/scripts/fleet_remote_collect.py, skills/subagent-driven-development/scripts/remote_apply.py, tests/scripts/test_fleet_remote_collect.py, tests/scripts/test_remote_apply_symlink_1211.py, plus tests/scripts/test_fleet_remote_collect_984.py (lead's ruling: only its `_put` monkeypatch target). Never edit any other file; other batches own them (docs/hooks.md, docs/tools.md, guard_judge.py, release.py, state.py, report.py, pt_review.py among others).
- `remote_apply.apply(root, start, stop, allowed)`'s signature, its return dict `{"applied", "skipped", "conflicts"}` and the order of `applied` (diff-tree order) stay as today; every existing case in tests/scripts/test_remote_apply.py and test_remote_apply_symlink_1211.py keeps its result.
- `fleet_remote_collect.grant(sd, wid)`'s exit codes, its printed lines (`granted:`, `conflict:`, `not applied:`, `still outside the task:`) and the saved-set bookkeeping (a set leaves only once every write landed) stay as today; every existing test in test_fleet_remote_collect*.py keeps passing.
- Every code line in both scripts keeps the repo's `# O(...)` complexity comment form (a trailing `| note` allowed).
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b373-remote-grant-symlink-parents/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

Ruling: the grant shares the whole per-path judgement (`_judge`), not only `_in_way` and `_put` as the issue words it: the read-through-a-link bug sits in the grant's own `_local` and compare, so sharing only the two helpers would leave a second copy of the rule to drift (lead's ruling).
Ruling: `_judge` decides "behind a symlink counts as absent" by `path in gone or first_link in gone`; for `apply` (gone = its unskipped deletions) that equals today's `status == "D" or first in gone`, for the grant gone = the claimed paths whose saved `new` is missing (lead's ruling).
Ruling: tests/scripts/test_fleet_remote_collect_984.py patches `frc.remote_apply._put` instead of `frc._put` (the writer moved); no open batch lists that file (lead's ruling).
Ruling: the grant ports live in tests/scripts/test_remote_apply_symlink_1211.py beside B369's apply cases, reusing test_fleet_remote_collect_984.py's grant helpers; test_fleet_remote_collect.py cannot import those helpers without an import cycle (lead's ruling).
Ruling: this plan, its progress and build-report files lie outside the brief's file list; no open batch lists docs/plans (lead's ruling).
LAYERS: unit

## Coverage

| Category | State | Basis |
|---|---|---|
| Scope and success criteria | settled | #1232 Expected; success = T1's named grant tests pass (red before) and every apply and grant test stays green |
| Domain and data model | n/a | no new data; the saved-set manifest is unchanged |
| Persistence and migration | n/a | sets saved by older versions keep the same manifest |
| Interfaces and contracts | ruled | new private `remote_apply._judge`, `_put`, `_write`; `apply` and `grant` signatures unchanged |
| UI states | n/a | library and CLI lines unchanged |
| Concurrency and state ownership | n/a | one grant writes one tree, as today |
| Error handling and recovery | ruled | a conflict writes nothing; an OSError mid-write keeps the set for the next grant, as today |
| Security and privacy | ruled | no read, write or delete through a symlink at a parent; a link is unlinked, never followed |
| Performance and limits | ruled | `_judge` adds one walk of the path's parents: O(depth) per path |
| Observability | n/a | the existing `conflict:` line names the path |
| Testing strategy | ruled | grant ports through `fleet_io.recollect` on the 984 fixture; apply cases unchanged |
| Compatibility | ruled | every existing apply and grant case keeps its result |
| Rollout | n/a | next patch version; collect runs on the lead's machine |
| Research unknowns | n/a | the lead read both code paths at cec9c6a1 |

## Main diagram

```mermaid
flowchart LR
  AP["remote_apply.apply: diff-tree start..stop"] --> J["remote_apply._judge per path"]
  GS["fleet_remote_collect._grant_set: saved manifest"] --> J
  J -->|"same"| S["no write"]
  J -->|"write"| W["remote_apply._write: deletions first, _put each"]
  J -->|"conflict"| C["write nothing"]
  J --> IW["remote_apply._in_way"]
```

## File structure

- skills/subagent-driven-development/scripts/remote_apply.py: `_judge`, `_put`, `_write`; `apply` uses them; module docstring names the shared judge (T1).
- skills/subagent-driven-development/scripts/fleet_remote_collect.py: `_grant_set` uses `remote_apply._judge` and `remote_apply._write`; `_local`, `_put`, `_in_way` removed (T1).
- tests/scripts/test_remote_apply_symlink_1211.py: the grant ports (T1).
- tests/scripts/test_fleet_remote_collect_984.py: the `_put` patch target (T1).
- docs/fleet.md: one clause in the "Remote machines" grant paragraph (T1).

## Task graph

```mermaid
flowchart LR
  T1[grant shares apply's symlink-safe judge]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 grant shares apply's symlink-safe jud :t1, 0, 798s
```

critical path: T1 (13.3 min) · peak width 1 · predicted build 13.3 min · predicted total ≈ 33.8 min

## remote_apply and the grant

**Probe entry:** none (library functions over a git repo and a run folder; covered by named tests)

### T1 grant shares apply's symlink-safe judge · Complexity 4 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/remote_apply.py, skills/subagent-driven-development/scripts/fleet_remote_collect.py, tests/scripts/test_remote_apply_symlink_1211.py, tests/scripts/test_fleet_remote_collect_984.py, docs/fleet.md
**Components:** 2
**LOC owned:** 170
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Produces:** remote_apply._judge(root, path, new, mode, old, start_mode, gone) -> str
  e.g. local file equals `new` (and the exec bit matches `mode`) -> "same"
  e.g. local file equals `old`, no folder or file in the way -> "write"
  e.g. "docs/n.md" with local `docs` a symlink, "docs" not in gone, new not None -> "conflict"; with new None (a deletion) -> "same" (counts as absent: nothing is deleted through the link)
**Produces:** remote_apply._put(lp, data, mode) -> None
**Produces:** remote_apply._write(writes) -> None
**Review Focus:** state, file, error
**Steps:**
1. Write the grant tests below into test_remote_apply_symlink_1211.py; run them: each named one FAILS on today's code (record the red summary line).
2. In remote_apply.py add `_judge`: the body of `apply`'s per-path loop from `lp = Path(root) / path` to the verdict, with `beyond = first is not None and (path in gone or first.as_posix() in gone)`; returns "same" for today's first branch, "write" for the two write branches, "conflict" otherwise. Move fleet_remote_collect `_put` here unchanged. Add `_write(writes)`: `for lp, data, mode in sorted(writes, key=lambda w: w[1] is not None): _put(lp, data, mode)` (module-global lookup, so a test can patch `remote_apply._put`). `apply` keeps building `gone`, `skipped`, `applied` (in diff-tree order) and calls `_judge` and `_write`.
3. In fleet_remote_collect.py `_grant_set`: `gone = {q for q in mine if not files[q]["new"]}`; per path `v = remote_apply._judge(project, p, new, m["mode"], base, m["start_mode"], gone)`: "same" -> `writes.append((p, None))`, "write" -> `writes.append((p, (lp, new, m["mode"])))`, "conflict" -> conflicts; then `remote_apply._write([w for _, w in writes if w])`. Delete `_local`, `_put`, `_in_way`.
4. test_fleet_remote_collect_984.py `test_grant_failed_write_keeps_set_regrantable`: `real = frc.remote_apply._put` and `monkeypatch.setattr(frc.remote_apply, "_put", ...)` (both setattr calls); nothing else in that file changes.
5. docs/fleet.md line 204 (the #1198 grant paragraph): append "The grant rules each path with the snapshot apply's own judge: it never reads, writes or deletes through a symlink; a path behind a symlinked folder counts as absent only when that link's deletion is granted too, or the path is itself a deletion; anything else is a conflict that writes nothing (#1232)."
6. Run the new tests plus tests/scripts/test_remote_apply.py and every tests/scripts/test_fleet_remote_collect*.py: PASS.
**Test code (tests):** in tests/scripts/test_remote_apply_symlink_1211.py, below B369's cases. Import the grant harness: `from test_fleet_remote_collect import env, frc` (the `env` fixture), `from test_fleet_remote_collect import git as cgit`, `from test_fleet_remote_collect_984 import collect_change, claim, saved_dir`, `import fleet_io`. Each test builds its snapshot with `collect_change(env, edit)` (edit changes the host tree and runs `cgit(host, "add", "-A")`), then sets up the local tree, then `claim(env, ...)` and `fleet_io.recollect(env.sd, "W2")`. A case whose start needs a symlink commits it into `env.proj` first (`cgit(env.proj, "add", "-A"); cgit(env.proj, "commit", "-qm", "link")`) and sets `env.start = cgit(env.proj, "rev-parse", "HEAD")` before `collect_change`. Named tests, each with its exact outcome:
- `test_grant_dangling_symlink_where_a_folder_goes_is_conflict`: snapshot adds `aaa.txt` "a\n" and `lib/m.py` "m\n"; locally `lib` is a symlink to "nowhere"; claim both -> exit 3, `aaa.txt` absent, `os.readlink(lib) == "nowhere"`, "conflict: lib/m.py" in stdout.
- `test_grant_symlinked_folder_at_a_parent_is_conflict`: snapshot adds `aaa.txt` "a\n" and `new/f.txt` "f\n"; locally `real/` is a folder and `new` a symlink to "real"; claim both -> exit 3, `aaa.txt` absent, `real/f.txt` absent, "conflict: new/f.txt" in stdout.
- `test_grant_edit_behind_a_symlinked_parent_is_conflict`: snapshot writes `docs/n.md` "changed\n"; locally `docs` renamed to `real` and `docs` a symlink to "real"; claim `docs/n.md` -> exit 3, `real/n.md` reads "n\n", the saved set still exists.
- `test_grant_deletion_behind_a_symlinked_parent_deletes_nothing`: snapshot deletes `docs/n.md`; locally `docs` renamed to `real` and `docs` a symlink to "real"; claim `docs/n.md` -> exit 0, `real/n.md` reads "n\n", `saved_dir(env)` gone.
- `test_grant_symlinked_folder_becomes_real_folder` (parametrize copied "lib\n", "changed\n"): start has `lib/m.py` "lib\n" and `vendor` a symlink to "lib"; snapshot removes the link and adds `vendor/m.py` = copied; claim `vendor` and `vendor/m.py` -> exit 0, `vendor` a real folder, `vendor/m.py` reads copied, `lib/m.py` reads "lib\n".
- `test_grant_new_file_under_a_symlink_whose_deletion_is_unclaimed_is_conflict`: same start as above; snapshot removes the link and adds `vendor/n.py` "new\n"; claim only `vendor/n.py` -> exit 3, `lib/n.py` absent, `os.readlink(vendor) == "lib"`.
- `test_grant_folder_becomes_file_behind_a_symlinked_parent_is_conflict`: start has `a/b/f` "f\n"; snapshot replaces folder `a/b` by a file "now a file\n"; locally `a` renamed to `real` and `a` a symlink to "real"; claim `a/b` and `a/b/f` -> exit 3, `real/b/f` reads "f\n", `os.readlink(a) == "real"`.
- `test_grant_new_file_under_a_deleted_symlink_behind_a_symlinked_parent_is_conflict`: an outside folder `ext` (tmp_path sibling of the project); start has `a/l` a symlink to str(ext); snapshot removes `a/l` and adds `a/l/x` "new\n"; locally `a` renamed to `real` and `a` a symlink to "real"; claim `a/l` and `a/l/x` -> exit 3, `ext/x` absent, `os.readlink(real/l) == str(ext)`.
**Notes:** `host_snapshot` clones `env.proj` (its HEAD), so a start commit made before `collect_change` is in the host tree. `_judge` must not read `lp` through a link when `beyond` (local is None then). Keep `_put`'s tolerant deletion (`if lp.is_symlink() or lp.exists()`).

## Review Focus

- remote_apply and the grant: library over a git repo and a run folder; categories state, file, error. Risks: a write or delete that follows a symlink at a parent (cases above); a grant that half-applies a set before a conflict or OSError (the dangling-link case asserts `aaa.txt` stays absent); `apply` drift (every existing apply case unchanged).

## Self-review

Coverage: #1232's three points (dangling or folder link at a parent, reads through a link, writes and deletes through a link) each have a named grant test; the shared judge closes the drift. No placeholders. One task, no edges. Running-app checks: none (no UI).
