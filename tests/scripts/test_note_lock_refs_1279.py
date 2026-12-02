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


def test_fractional_flock_timeout_is_skipped_like_a_number(w):
    mutex = w.tmp / "mutex"; mutex.write_text("")
    for wait in ("-w 2.5", "--timeout .5"):
        text = f"Serialise with flock {wait} {mutex} make test."
        assert bb.note_refs(text, w.wt) == (text, [bb.REF_SHARED.format(items=str(mutex))])
    assert not w.ref.exists()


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
    assert fleet_io.brief_outside(f"Use {lock}.\n", w.wt, sd) == []  # #1364: a path on the lead brief's shared-paths line passes anywhere
    other = w.tmp / "y-xctest.lock"; other.write_text("")
    assert fleet_io.brief_outside(f"Use {other}.\n", w.wt, sd) == [str(other)]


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
