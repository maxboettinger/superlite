# B393: lock paths in a standing note stay shared; a notes channel after the merge (#1279, #1282)

**Goal:** a standing note's lock file, socket, FIFO or device, and any path the note passes to `lockf` or `flock`, stays as written in the lead brief's note and is listed on a `Standing note: shared machine-wide paths` line, never copied into `.superlite/briefs/ref/` (#1279); a lead adds note lines after its merge with `sl backlog ship B notes --add TEXT`, which appends them to `.superlite/backlog/B.notes.md` and the batch record, and `backlog wait`'s shipped line shows them (#1282).
**Architecture:** two independent fixes. T1: `backlog_brief.note_refs` gains a shared-path check (new `lock_args` helper and `REF_SHARED` line) before its copy step; `_ref_files`' folder walk keeps only regular files; the lead brief gains a `LATE_NOTES` line naming `notes --add`; backlog.md and docs/fleet.md say both. T2: `backlog_ship.main` routes `notes --add` to a new `_add_notes`; `_root` falls back to `SUPERLITE_FLEET_PARENT_DIR` when the worktree is gone; `backlog_run._shipped` prints ` late=N` and `B late note:` lines; docs/tools.md and backlog-main.md say so.
**Tech stack:** Python 3.10+ (stdlib only), pytest via `sl run_tests`.
**Spec:** issues #1279 and #1282 (quoted in the Design section).
**Detail:** tests
**Wave0:** none
**Coverage:** off

## Global constraints

- Files this batch may touch: docs/fleet.md, docs/tools.md, skills/subagent-driven-development/backlog-main.md, skills/subagent-driven-development/backlog.md, skills/subagent-driven-development/scripts/backlog_brief.py, skills/subagent-driven-development/scripts/backlog_run.py, skills/subagent-driven-development/scripts/backlog_ship.py, tests/scripts/test_backlog_note_refs_1067.py, tests/scripts/test_note_lock_refs_1279.py, tests/scripts/test_ship_notes_add_1282.py. An existing test outside this list that pins text you change may be updated only when the task's Notes allow it; name it in your report. Never edit docs/hooks.md, guard_judge.py, guard_tools.py or any test_guard_* file (another batch owns them).
- docs/tools.md is append-only: add lines, never reorder, rewrite or delete existing ones.
- Every code line in these scripts ends with a `# O(...)` complexity comment, as the file around it does.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b393-backlog-lock-refs-and-late-notes/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

## Design

#1279 expected: "Lock files, sockets, FIFOs and devices, and any path the note passes to `lockf`/`flock`, stay verbatim in the note and are listed as shared, never copied." Suggested fix: skip a path whose lstat is not a regular file or folder, that ends in `.lock` or follows a `lockf`/`flock` word; keep the token and name it in the `REF_READ` line.
#1282 expected: "A lead can append notes after the merge, and main's shipped line and `<bid>.notes.md` show them." Suggested fix: `sl backlog ship B notes --add TEXT` (lead only, after merge), same item parsing (`_keep_notes`), named in the lead brief's release text. Main's ruling: record them, show at wait.

Ruling: a note token is shared when its basename ends in `.lock` (any case, any type, existing or not), when it is the first path argument after a `lockf` or `flock` word on the same note line (options and numbers skipped; existing or not), or when it exists and `os.stat` (following a link) shows neither a regular file nor a folder; shared tokens stay as written, are never copied, and are checked before the copied-folder prefix, so a lock below a copied folder stays verbatim too (lead's ruling).
Ruling: the type test follows links (`os.path.isfile`/`isdir`), not `lstat` as the issue suggests: B304 ruled that a named link to a file is copied, and that stays (lead's ruling).
Ruling: shared tokens go on their own `REF_SHARED` line, not on `REF_READ` as the issue suggests: `REF_READ` grants research reads and keeps research workers local, and a lock is no read reference; a worker brief that copies the note's lines passes the #1015 check, since B388 reads them as text (lead's ruling).
Ruling: adjacent fix: a copied folder's walk keeps only regular files, so a FIFO or socket inside it no longer drops the whole folder as unreadable (lead's ruling).
Ruling: `notes --add` is repeatable, one cleaned note line each (`_item`); only the batch's lead, only after `merge` shipped (`merged`) and before wait marked it shipped; a `Kind: design` line or an empty text is refused, nothing written; follow-up, left-undone, unverified and scope items join the record's lists, every other line goes to a new `late` list; the summary is rewritten from the full notes (lead's ruling).
Ruling: `backlog wait`'s shipped line gains ` late=N` after ` scope=N` and one `B late note: <text>` line per late line after the UNVERIFIED lines (lead's ruling, from main's "show at wait").
Ruling: adjacent fix: `backlog_ship._root` falls back to the parent of `SUPERLITE_FLEET_PARENT_DIR` (when it holds backlog.json) when the cwd is gone or not in git, since `maxapp ship -C` may remove the lead's worktree before `notes --add` runs (lead's ruling).
Ruling: T1 writes the lead brief line and docs/fleet.md text for #1282 too (one owner per file; wording fixed below) (lead's ruling).
LAYERS: unit, headless, evals

## Main diagram

```mermaid
flowchart LR
  N["standing note"] --> R["note_refs"]
  R -- "lock, socket, FIFO, lockf/flock arg" --> S["kept as written + REF_SHARED line"]
  R -- "other outside path" --> C["copied to briefs/ref + REF_COPIED"]
  L["lead after merge"] -- "ship B notes --add" --> A["_add_notes"]
  A --> F["backlog/B.notes.md"]
  A --> J["batch record: followups, undone, late"]
  J --> W["wait: _shipped line late=N + late note lines"]
```

## File structure

- skills/subagent-driven-development/scripts/backlog_brief.py: `lock_args`, `REF_SHARED`, `note_refs` shared check, `_ref_files` walk filter, `LATE_NOTES` lead brief line (T1).
- skills/subagent-driven-development/backlog.md, docs/fleet.md: shared-path and notes --add text (T1).
- tests/scripts/test_note_lock_refs_1279.py: T1 tests.
- skills/subagent-driven-development/scripts/backlog_ship.py: `--add`, `_add_notes`, `_root` fallback (T2).
- skills/subagent-driven-development/scripts/backlog_run.py: `_shipped` late lines (T2).
- docs/tools.md, skills/subagent-driven-development/backlog-main.md: notes --add text (T2).
- tests/scripts/test_ship_notes_add_1282.py: T2 tests.

## Task graph

```mermaid
flowchart LR
  T1[lock paths stay shared]
  T2[notes add after merge]
  %% taskgraph
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T2 notes add after merge :t2, 0, 253s
  section lane 2
  T1 lock paths stay shared :t1, 0, 205s
```

critical path: T2 (4.2 min) · peak width 2 · predicted build 4.2 min · predicted total ≈ 12.7 min

## Brief and ship

### T1 lock paths stay shared · Complexity 3 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/backlog_brief.py, skills/subagent-driven-development/backlog.md, docs/fleet.md, tests/scripts/test_note_lock_refs_1279.py, tests/scripts/test_backlog_note_refs_1067.py
**Components:** 1
**LOC owned:** 120
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 4 min (1 component, about 120 LOC, fast tests)
**Consumes:** none
**Produces:** backlog_brief.lock_args(note: str) -> set[str]; backlog_brief.REF_SHARED: str; backlog_brief.LATE_NOTES: str
**Review Focus:** `test_lock_file_stays_verbatim_and_is_listed_shared`, `test_flock_argument_without_lock_suffix_is_shared`, `test_socket_and_fifo_are_shared_not_copied`, `test_lock_below_a_copied_folder_stays_verbatim`, `test_lead_brief_keeps_the_lock_and_a_copied_note_passes_the_check`, `test_fifo_inside_a_copied_folder_is_skipped`
**Test code (verbatim):** new file tests/scripts/test_note_lock_refs_1279.py:
```python
"""#1279: lock files, sockets, FIFOs and lockf/flock paths a standing note names stay as written and are listed as shared, never copied."""
import os, socket, sys, tempfile
from pathlib import Path
from test_plan_tools import SCRIPTS
from test_backlog_note_refs_1067 import w, B, CTX  # noqa: F401
sys.path.insert(0, str(SCRIPTS))
import backlog_brief as bb  # noqa: E402
import fleet_io  # noqa: E402

ROOT = SCRIPTS.parents[2]


def test_lock_file_stays_verbatim_and_is_listed_shared(w):
    lock = w.tmp / "locks" / "proj-xctest.lock"; lock.parent.mkdir(); lock.write_text("")
    text = f"Run tests under `lockf -k {lock} sl run_tests`."
    note, lines = bb.note_refs(text, w.wt)
    assert note == text and lines == [bb.REF_SHARED.format(items=str(lock))]
    assert not w.ref.exists()


def test_flock_argument_without_lock_suffix_is_shared(w):
    mutex = w.tmp / "mutex"; mutex.write_text("")
    text = f"Serialise with flock -w 30 {mutex} -c 'make test'."
    note, lines = bb.note_refs(text, w.wt)
    assert note == text and lines == [bb.REF_SHARED.format(items=str(mutex))]


def test_missing_lock_path_is_still_listed_shared(w):
    lock = w.tmp / "later.lock"
    text = f"Use lockf -k {lock} for every test run."
    assert bb.note_refs(text, w.wt) == (text, [bb.REF_SHARED.format(items=str(lock))])


def test_socket_and_fifo_are_shared_not_copied(w):
    fifo = w.tmp / "pipe"; os.mkfifo(fifo)
    d = Path(tempfile.mkdtemp(prefix="sl1279", dir="/tmp")); sp = d / "s"
    srv = socket.socket(socket.AF_UNIX); srv.bind(str(sp))
    try:
        text = f"Talk to {sp} and read {fifo} only."
        note, lines = bb.note_refs(text, w.wt)
        assert note == text and lines == [bb.REF_SHARED.format(items=f"{sp}; {fifo}")]
        assert not w.ref.exists()
    finally:
        srv.close(); sp.unlink(missing_ok=True); d.rmdir()


def test_regular_file_beside_a_lock_is_still_copied(w):
    lock = w.tmp / "a.lock"; lock.write_text("")
    note, lines = bb.note_refs(f"Read {w.other}/docs/spec.md; lock with lockf {lock}.", w.wt)
    copy = w.ref / "github" / "other" / "docs" / "spec.md"
    assert note == f"Read {copy}; lock with lockf {lock}."
    assert lines == [bb.REF_COPIED.format(n=1, ref=w.ref), bb.REF_SHARED.format(items=str(lock)),
                     bb.REF_READ.format(items=f"{w.other}/docs/spec.md")]


def test_lock_below_a_copied_folder_stays_verbatim(w):
    lock = w.other / "build.lock"; lock.write_text("")
    note, lines = bb.note_refs(f"Reference repo: {w.other} (read-only). Lock: lockf -k {lock}.", w.wt)
    dest = w.ref / "github" / "other"
    assert note == f"Reference repo: {dest} (read-only). Lock: lockf -k {lock}."
    assert lines == [bb.REF_COPIED.format(n=1, ref=w.ref), bb.REF_SHARED.format(items=str(lock)),
                     bb.REF_READ.format(items=str(w.other))]


def test_lock_args_reads_options_and_numbers():
    assert bb.lock_args("lockf -k -t 60 /tmp/a.lock make") == {"/tmp/a.lock"}
    assert bb.lock_args("`/usr/bin/flock --timeout=5 ~/x/m cmd`") == {"~/x/m"}
    assert bb.lock_args("flock -n 9 || exit 1") == set()
    assert bb.lock_args("unflock /tmp/b and lockfile /tmp/c") == set()
    assert bb.lock_args("lockf\n/tmp/next-line") == set()


def test_lead_brief_keeps_the_lock_and_a_copied_note_passes_the_check(w):
    lock = w.tmp / "x-xctest.lock"; lock.write_text("")
    t = bb.lead_brief(B, {**CTX, "note": f"Run tests under lockf -k {lock}.", "worktree": str(w.wt)})
    rows = t.splitlines(); i = rows.index(bb.NOTE_HEAD)
    assert rows[i + 1] == f"    Run tests under lockf -k {lock}."
    assert bb.REF_SHARED.format(items=str(lock)) in rows
    (w.wt / ".superlite" / "briefs").mkdir(parents=True, exist_ok=True)
    (w.wt / ".superlite" / "briefs" / "lead.md").write_text(t)
    sd = w.wt / ".superlite"
    assert fleet_io.brief_outside(f"# Task\nRun tests under lockf -k {lock}.\n", w.wt, sd) == []
    assert fleet_io.brief_outside(f"Use {lock}.\n", w.wt, sd) == [str(lock)]


def test_fifo_inside_a_copied_folder_is_skipped(w):
    os.mkfifo(w.other / "pipe")
    note, _ = bb.note_refs(f"See {w.other}.", w.wt)
    dest = w.ref / "github" / "other"
    assert note == f"See {dest}." and (dest / "README.md").is_file() and not (dest / "pipe").exists()


def test_lead_brief_names_notes_add_after_the_merge():
    t = bb.lead_brief(B, {**CTX, "approved": {"by": "prompt", "time": "T0"}})
    assert bb.LATE_NOTES.format(sl="/x/sl", bid="B1") in t.splitlines()
    assert "notes --add" not in bb.lead_brief(B, CTX)


def test_docs_name_shared_paths_and_notes_add():
    md = (SCRIPTS.parent / "backlog.md").read_text(encoding="utf-8")
    assert "`Standing note: shared machine-wide paths`" in md and "(#1279)" in md
    assert "backlog ship B notes --add" in md and "(#1282)" in md
    fl = (ROOT / "docs" / "fleet.md").read_text(encoding="utf-8")
    assert "`lockf` or `flock`" in fl and "(#1279)" in fl and "` late=N`" in fl
```
**Steps:** 1 write the test file, 2 run it: every test FAILS (report the summary line as `Red run:`), 3 implement the Notes, 4 run the file, then `--affected` for backlog_brief.py: PASS.
**Notes:**
- backlog_brief.py: `REF_SHARED = "Standing note: shared machine-wide paths, kept as written and never copied (a lock file, socket, FIFO or device, or a path the note passes to lockf or flock), so every worktree uses the same one; copy the note's lines as they are: {items} (#1279)."` beside `REF_SKIPPED`. `LOCK_WORDS = {"lockf", "flock"}`.
- `def lock_args(note)`: per line of NOTE, words = `line.split()` each stripped of `` `'"()[]{}<>,;: ``; for a word whose `os.path.basename` is in LOCK_WORDS, scan the words after it on that line: skip a word that starts with `-` or is all digits; the first other word ends the scan: when `fleet.OUT_TOKEN.match(word)` matches, add `m.group(1).rstrip("./")`. Returns the set.
- `note_refs`: compute `shared_args = lock_args(note)` once; collect `shared = []`. In the loop, right after `p` is normalised (after the `//` line) and before `dest`: when `tok in shared_args`, or `os.path.basename(p).lower().endswith(".lock")`, or `os.path.exists(p) and not os.path.isfile(p) and not os.path.isdir(p)`: `shared.append(tok)` and `continue` (no copy, no mapping, not readable). Output lines in this order: REF_COPIED, REF_SKIPPED, REF_SHARED (`items="; ".join(shared)`, only when shared), REF_READ. Update the `note_refs` comment to name #1279.
- `_ref_files` os.walk fallback: keep a file only when `os.path.isfile(fp) and not os.path.islink(fp)` (FIFOs, sockets and devices inside a copied folder are skipped); the git-listed branch already keeps regular files only.
- `LATE_NOTES = ("After the merge: a step that runs after merge printed shipped (a release gate, a tag, a store build, a field check) reports its outcome, or a `Left undone:` line, with `{sl} backlog ship {bid} notes --add \"<line>\"` before your Status line (one note line per --add); main sees it on the shipped wait line and in .superlite/backlog/{bid}.notes.md (#1282).")`. In `lead_brief`, inside the `if ap:` branch right after the Ship `out.append(...)`, add `out.append(LATE_NOTES.format(sl=sl, bid=bid))`.
- backlog.md: after the `Standing note: a research worker may read` bullet (line 13) add the bullet "- A lock file (a name ending in `.lock`), a socket, FIFO or device, and a path the note passes to `lockf` or `flock` stay as written in the note and are never copied: the brief's `Standing note: shared machine-wide paths` line names them; copy the note's lines as they are, so every worktree's runs share that lock (#1279)." After the `release` step (line 36) add the bullet "- After the merge: `\"$SL\" backlog ship B notes --add \"<line>\"` (repeatable; the lead only, after merge printed shipped and before its Status line) appends a note line to `.superlite/backlog/B.notes.md` and the batch record with notes.md's parsing (`Follow-up:`, `Left undone:`, `Unverified:`, `Ruling: [scope]`; a `Kind: design` line is refused) and rewrites the summary; `wait`'s shipped line then ends ` late=N` and prints one `B late note: <text>` line per line that is no follow-up, left-undone or unverified line; use it for a release step that runs after the merge (#1282)."
- docs/fleet.md line 34: after "is named on the brief's `Standing note: not copied` line." insert " A lock file, socket, FIFO or device, and a path the note passes to `lockf` or `flock`, is never copied: the note keeps it as written and the brief's `Standing note: shared machine-wide paths` line names it, so every worktree locks the same file (#1279)." docs/fleet.md line 129: after "`followups=N undone=M` for the follow-up and left-undone lines of the lead's notes" insert ", and ` late=N` plus one `B late note:` line each for the lines a lead added after its merge with `ship B notes --add` (#1282)".
- test_backlog_note_refs_1067.py: change only an assertion your change breaks for a #1279 reason; name it in your report. Another existing test that pins the lead brief's line count or line order may be updated only for the new LATE_NOTES line; name it in your report.

### T2 notes add after merge · Complexity 4 (O-1) · Est. context 50k
**Owns:** skills/subagent-driven-development/scripts/backlog_ship.py, skills/subagent-driven-development/scripts/backlog_run.py, docs/tools.md, skills/subagent-driven-development/backlog-main.md, tests/scripts/test_ship_notes_add_1282.py
**Components:** 2
**LOC owned:** 150
**Tests:** fast
**Kind:** design
**Model:** sonnet
**Est. time:** 5 min (2 components, about 150 LOC, fast tests)
**Consumes:** none
**Produces:** backlog_ship._add_notes(a, root, data, b) -> int; batch record key `late: list[str]`
**Review Focus:** `test_add_appends_to_the_notes_and_the_record`, `test_add_rewrites_the_summary`, `test_add_refusals`, `test_shipped_line_shows_late_notes`, `test_root_falls_back_to_the_parent_run`
**Test code (verbatim):** new file tests/scripts/test_ship_notes_add_1282.py:
```python
"""#1282: a lead adds notes after its merge with `sl backlog ship B notes --add`; the record, B.notes.md, the summary and wait's shipped line show them."""
import sys, types
import pytest
from test_backlog_ship import sh, ship, b1, locked  # noqa: F401
from test_backlog_run import bk, run, running  # noqa: F401
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import backlog_ship as bsh  # noqa: E402
import backlog_state as bs  # noqa: E402

ROOT = SCRIPTS.parents[2]


def merged(sh, capsys, notes="Ruling: x\nFollow-up: y\n"):
    locked(sh, capsys)
    (sh.wt / ".superlite").mkdir(exist_ok=True); (sh.wt / ".superlite" / "notes.md").write_text(notes)
    sh.replies = {"maxapp ship": (0, "merged #201 as abc\n")}
    assert ship(capsys, "B1", "merge")[0] == 0


def test_add_appends_to_the_notes_and_the_record(sh, capsys):
    merged(sh, capsys)
    rc, out = ship(capsys, "B1", "notes", "--add", "Release: v1.2.0 tagged, store build 45 uploaded",
                   "--add", "Left undone: main runs this: maxapp release --store")
    assert rc == 0 and out == ("B1 note added: Release: v1.2.0 tagged, store build 45 uploaded\n"
                               "B1 note added: Left undone: main runs this: maxapp release --store\n")
    assert (sh.sd / "backlog" / "B1.notes.md").read_text() == (
        "Ruling: x\nFollow-up: y\nRelease: v1.2.0 tagged, store build 45 uploaded\nLeft undone: main runs this: maxapp release --store\n")
    rec = b1(sh)
    assert rec["followups"] == ["y"] and rec["undone"] == ["main runs this: maxapp release --store"]
    assert rec["late"] == ["Release: v1.2.0 tagged, store build 45 uploaded"]


def test_add_rewrites_the_summary(sh, capsys, monkeypatch):
    merged(sh, capsys)
    seen = []
    monkeypatch.setitem(sys.modules, "backlog_brief", types.SimpleNamespace(
        summary=lambda b, notes: seen.append(notes) or f"S {b['pr']}\n", scope_rulings=lambda n: []))
    assert ship(capsys, "B1", "notes", "--add", "Ruling: [scope] gate run by hand")[0] == 0
    assert seen == ["Ruling: x\nFollow-up: y\nRuling: [scope] gate run by hand\n"]
    assert (sh.sd / "backlog" / "B1.md").read_text() == "S 201\n"
    assert b1(sh)["scope"] == ["gate run by hand"] and b1(sh)["late"] == ["Ruling: [scope] gate run by hand"]


def test_add_without_earlier_notes_creates_the_file(sh, capsys):
    locked(sh, capsys); sh.replies = {"maxapp ship": (0, "merged #201 as abc\n")}
    assert ship(capsys, "B1", "merge")[0] == 0
    assert ship(capsys, "B1", "notes", "--add", "Follow-up: tag v2 by hand")[0] == 0
    assert (sh.sd / "backlog" / "B1.notes.md").read_text() == "Follow-up: tag v2 by hand\n"
    assert b1(sh)["followups"] == ["tag v2 by hand"] and b1(sh).get("late", []) == []


def test_add_after_notes_without_a_final_newline(sh, capsys):
    merged(sh, capsys, notes="Ruling: x")
    assert ship(capsys, "B1", "notes", "--add", "Release:\n  gate green")[0] == 0
    assert (sh.sd / "backlog" / "B1.notes.md").read_text() == "Ruling: x\nRelease: gate green\n"


def test_add_refusals(sh, capsys, monkeypatch):
    assert ship(capsys, "B1", "notes", "--add", "x") == (2, "refused: B1 is not merged yet: write the line into .superlite/notes.md; merge reads it\n")
    merged(sh, capsys)
    assert ship(capsys, "B1", "notes", "--add", "Kind: design") == (2, "refused: a Kind: design line acts only before the merge; nothing written\n")
    assert ship(capsys, "B1", "notes", "--add", " \x07 ") == (2, "refused: --add needs text\n")
    assert ship(capsys, "B1", "lock", "--add", "x") == (2, "refused: --add goes only with notes\n")
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W2")
    assert ship(capsys, "B1", "notes", "--add", "x") == (2, "refused: sl backlog ship B1 notes --add runs only in its lead W1\n")
    monkeypatch.setenv("SUPERLITE_FLEET_WORKER", "W1")
    bs.update(bs.path(sh.root), lambda d: bs.batch(d, "B1").update({"state": "shipped"}))
    assert ship(capsys, "B1", "notes", "--add", "x") == (2, "refused: B1 is shipped and its wait line is out; nothing written\n")
    assert (sh.sd / "backlog" / "B1.notes.md").read_text() == "Ruling: x\nFollow-up: y\n"


def test_plain_notes_still_prints_for_anyone(sh, capsys, monkeypatch):
    merged(sh, capsys)
    assert ship(capsys, "B1", "notes", "--add", "Release: done")[0] == 0
    monkeypatch.delenv("SUPERLITE_FLEET_ROLE")
    assert ship(capsys, "B1", "notes") == (0, "Ruling: x\nFollow-up: y\nRelease: done\n")


def test_shipped_line_shows_late_notes(bk, capsys, monkeypatch):
    for k in ("SUPERLITE_FLEET_ROLE", "SUPERLITE_FLEET_PARENT_DIR", "SUPERLITE_FLEET_WORKER", "SUPERLITE_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)
    running(bk, merged=True, pr=201, version="1.5.8", followups=["file docs"], late=["Release: v1.5.8 tagged", "Ruling: gate green"])
    bk.stops["W1"] = {"t": 2000, "last": "Status: DONE"}
    s = bk.sd / "backlog" / "B1.md"
    assert run(capsys, "wait", "--timeout", "0") == (0, f"B1 shipped PR #201 1.5.8 summary={s} followups=1 late=2\n"
                                                       "B1 follow-up: file docs\nB1 late note: Release: v1.5.8 tagged\n"
                                                       "B1 late note: Ruling: gate green\n")


def _raises(exc):
    def f(start):
        raise exc
    return f


@pytest.mark.parametrize("exc", [FileNotFoundError(2, "gone"), RuntimeError("not in a git repository")])
def test_root_falls_back_to_the_parent_run(tmp_path, monkeypatch, exc):
    import backlog_state
    main_sd = tmp_path / "main" / ".superlite"; main_sd.mkdir(parents=True)
    monkeypatch.setattr(backlog_state, "main_root", _raises(exc))
    monkeypatch.setenv("SUPERLITE_FLEET_PARENT_DIR", str(main_sd))
    with pytest.raises(type(exc)):
        bsh._root()
    (main_sd / "backlog.json").write_text("{}")
    assert bsh._root() == (tmp_path / "main").resolve()
    monkeypatch.delenv("SUPERLITE_FLEET_PARENT_DIR")
    with pytest.raises(type(exc)):
        bsh._root()


def test_docs_name_notes_add():
    tools = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8")
    assert "| `backlog_ship` notes --add (#1282) |" in tools
    main_md = (SCRIPTS.parent / "backlog-main.md").read_text(encoding="utf-8")
    assert "`B late note: <text>`" in main_md and "` late=N`" in main_md
```
**Steps:** 1 write the test file, 2 run it: every test FAILS (report the summary line as `Red run:`), 3 implement the Notes, 4 run the file, then `--affected` for backlog_ship.py and backlog_run.py: PASS.
**Notes:**
- backlog_ship.py `main`: `p.add_argument("--add", action="append")`. Right after the batch lookup (before the `--from-main` block): `if a.add and a.action != "notes": return _out(2, "refused: --add goes only with notes")`. Then `if a.action == "notes": return _add_notes(a, root, data, b) if a.add else _notes(root, b)`.
- `_add_notes(a, root, data, b)`, checks in this order, each `_out(2, ...)`, nothing written: lead (`SUPERLITE_FLEET_ROLE == "lead"` and `SUPERLITE_FLEET_WORKER == b.get("lead")`, else `refused: sl backlog ship {bid} notes --add runs only in its lead {b.get('lead')}`); `lines = [_item(t) for t in a.add]`, any empty: `refused: --add needs text`; any `KIND.match`: `refused: a Kind: design line acts only before the merge; nothing written`; `b.get("state") == "shipped"`: `refused: {bid} is shipped and its wait line is out; nothing written`; not `b.get("merged")`: `refused: {bid} is not merged yet: write the line into .superlite/notes.md; merge reads it`. Then: read `<root>/.superlite/backlog/<bid>.notes.md` (missing: ""), add a `\n` when it is non-empty and lacks one, append one line per entry, write it (mkdir parents). Per line `it = note_items(line)`: extend followups, undone, unverified, scope; when the line gave no followup, undone or unverified item, append it to `late`. Store through `bs.update(bs.path(root), ...)` extending the fresh record's lists (missing key: []). Then `import backlog_brief` inside the function (the test fixture fakes the module) and write `<root>/.superlite/backlog/<bid>.md` with `backlog_brief.summary(<fresh record>, <full notes text>)`. Output: one `{bid} note added: {line}` line per entry, exit 0.
- `_root`: the `try` covers `Path.cwd()` and `main_root`; on `OSError` or `RuntimeError`, when `SUPERLITE_FLEET_PARENT_DIR` is set and `<it>/backlog.json` is a file, return `Path(<it>).resolve().parent`; else re-raise. Comment: the lead's worktree may be gone after its merge (#1282).
- backlog_run.py `_shipped`: `lt = list(b.get("late") or [])`; `cnt += f" late={len(lt)}" if lt else ""` right after the `scope=` line, before the design text; `out.extend(f"{bid} late note: {t}" for t in lt)` right after the UNVERIFIED lines.
- docs/tools.md (append-only): a new row right after the `backlog_ship` lock checks (#1134) row: "| `backlog_ship` notes --add (#1282) | `backlog ship B notes --add TEXT` (repeatable, one note line each; the batch's lead only, after `merge` shipped and before its wait line is out) appends each line to `.superlite/backlog/B.notes.md`, adds its `Follow-up:`, `Left undone:`, `Unverified:` and `Ruling: [scope]` items to the batch record, keeps every other line in the record's `late` list, rewrites the summary and prints `B note added: <line>`; the shipped wait line then ends ` late=N` and prints one `B late note: <text>` line each; a `Kind: design` line, an empty text, an unmerged or already shipped batch and any other session are refused (exit 2) with nothing written; plain `notes` still prints for anyone; when the lead's worktree is gone, the command finds the main checkout through `SUPERLITE_FLEET_PARENT_DIR` |".
- backlog-main.md line 16: after "and `status` keeps both counts in the shipped row." insert " A lead's `sl backlog ship B notes --add` lines after its merge (a release step's outcome) show as ` late=N` on the shipped line with one `B late note: <text>` line each (a follow-up, left-undone or unverified line among them shows as such) and go into `B.notes.md` (#1282)."

## Review Focus

Package brief (library, backlog_brief.note_refs): categories input (lock names, lockf/flock words and options, special files, links) and state (copied-folder prefix order). Risk: a regular file or folder the note names must still be copied and rewritten (#1067 tests stay green).
Package ship (CLI, backlog_ship notes --add, backlog_run wait): categories input (empty and multi-line text, Kind lines), state (unmerged, merged, shipped batch; missing notes file) and access (lead only). Risk: plain `notes` must keep printing for any session; `merge` and `done` notes handling unchanged.
**Probe entry:** none (argv and string branches the named tests cover)

## Self-review

Coverage: #1279 shared paths, verbatim note, shared line map to T1; #1282 add, record, notes file, wait line, brief text map to T2 (brief text and fleet.md in T1). No placeholders. Two tasks, no shared file, no edges. Produces are names the tests import.
