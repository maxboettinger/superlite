"""Build report, scoreboard, review notes and run records."""
from __future__ import annotations

import json
import os
import pytest
import re
import shutil
import socket
import subprocess
import tempfile
import types
from pathlib import Path

from unit.w5c_isolation import _isolated_superlite_home  # noqa: F401  (the autouse isolation fixture)

from backlog_fixtures import batch as b
from helpers import run, SCRIPTS
from helpers.backlog import backlog_run_bk as bk, get, put, run as run_followup_route, running
from helpers.fleet import fleet_for_review_rw, world
from helpers.reporting import fixture, go, REPORT
from helpers.workflow import (
    _root, bc, SPAWN_FREE_ENV as ENV, packet_inline_git as git, spawn_free_git as git_review_one_task, inline,
    mech_plan, packet_inline_repo, packet_inline_run as run_packet_standing_note,
    spawn_free_run as run_review_one_task, setup_run, TOK0, spawn_free_write as write,
)

from unit.backlog_support import B, CTX, w
from unit.fleet_support import roots

from superlite.backlog import brief as backlog_brief, run as backlog_run, state as backlog_state
from superlite.fleet import (
    cli as fleet_cli, io as fleet_io, lead as fleet_lead, report as fleet_report, roles as fleet_roles,
)
from superlite.gitops import run_archive
from superlite.metrics import grade as batch_grade, usage as metrics
from superlite.reporting import report, scoreboard
from superlite.workflow import findings, plan_tools, pt_review


# --- checker_captures_1495 ------------------------------------------------------------------------------------------
# #1495: a checker captures by window id only, and leases a fresh simulator from Simlock, never a clone that holds its source's sign-ins.

ROOT = Path(__file__).resolve().parents[2]
SDD = ROOT / "skills" / "subagent-driven-development"
CAPTURE = "a window of the checked process, by its window id (`screencapture -x -l <window id> <file>`)"
LEASE = "never create, clone, boot or erase one yourself"
KILL_HOOK = ROOT / "hooks" / "block-unsafe-kill"
BASH = shutil.which("bash")


def checker(name):
    text = (ROOT / "agents" / "checker.md").read_text(encoding="utf-8")
    m = re.search(rf"^## {re.escape(name)}\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    assert m, name
    return m.group(1)


def fleet_bullet():
    lines = (SDD / "fleet.md").read_text(encoding="utf-8").splitlines()
    return next(x for x in lines if x.startswith("- Checker: `--role checker`"))


def limits():
    return (ROOT / "docs" / "simulator-limits.md").read_text(encoding="utf-8")


def test_checker_captures_only_the_window_id():
    s = checker("macOS apps")
    assert f"Capture only {CAPTURE}: the one allowed form." in s
    assert "another app's window can be in that picture" in s
    assert "No window id (no window on screen) makes the check NOT REACHABLE" in s


def test_checker_region_and_full_screen_forbidden():
    s = checker("macOS apps")
    for part in ("Never the full screen (no `-l`)", "a region (`-R`)", "a display (`-D`)", "`-i`", "`-v`"):
        assert part in s, part
    assert "else a region" not in s and "-R x,y,w,h" not in s
    assert len(re.findall(r"`-R", (ROOT / "agents" / "checker.md").read_text(encoding="utf-8"))) == 1


def test_window_ids_come_from_the_checked_process():
    s = checker("macOS apps")
    assert "`pgrep -nf <app>/Contents/MacOS`" in s
    assert "CGWindowListCopyWindowInfo" in s and 'w["kCGWindowOwnerPID"] as? Int == <PID>' in s


@pytest.mark.skipif(BASH is None, reason="needs bash")
def test_window_id_command_passes_the_hook():
    s = checker("macOS apps")
    cmds = [c for c in re.findall(r"`([^`]+)`", s) if c.startswith(("swift -e ", "pgrep ", "screencapture -x -l", "open -n "))]
    assert len(cmds) == 4, cmds
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_FLEET_")}
    env.update(SUPERLITE_FLEET_WORKER="1", SUPERLITE_FLEET_ROLE="checker")
    for cmd in cmds:
        for a, b in (("<PID>", "4242"), ("<window id>", "81883"), ("<file>", "/tmp/C1.png"), ("<app>", "/tmp/A.app")):
            cmd = cmd.replace(a, b)
        raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}})
        r = subprocess.run([BASH, str(KILL_HOOK)], input=raw, capture_output=True, text=True, env=env)
        assert r.returncode == 0, (cmd, r.stderr)


def test_simulator_leased_never_cloned():
    s = checker("Simulators (iOS, iPadOS, watchOS, visionOS)")
    assert f"lease your simulator from Simlock and {LEASE}." in s
    assert "the UDID of a fresh, booted device" in s


def test_start_state_before_any_input():
    s = checker("Simulators (iOS, iPadOS, watchOS, visionOS)")
    assert "Before you enter or send anything, the app's first screenshot must show it signed out and unpaired" in s
    assert "enter and send nothing" in s
    assert "terminate it using the target's platform command" in s
    assert "mark the check NOT REACHABLE" in s


def test_signed_in_only_with_brief_test_data():
    s = checker("Simulators (iOS, iPadOS, watchOS, visionOS)")
    assert "uses only the test data your brief names" in s
    assert "none named: NOT REACHABLE, naming what is missing" in s


def test_same_clauses_everywhere():
    assert CAPTURE in limits() and "lease the simulator from Simlock" in limits() and "never clone one" in limits()
    assert CAPTURE in fleet_bullet() and "follow the simulator rules of its platform" in fleet_bullet()
    assert "the test data a signed-in check may use" in fleet_bullet()


def test_limits_offer_no_bare_screencapture():
    assert "captures it with `screencapture -x` (" not in limits()
    for m in re.finditer(r"`screencapture[^`]*`", limits()):
        assert m.group(0) in ("`screencapture`", "`screencapture -x -l <window id> <file>`"), m.group(0)


@pytest.mark.parametrize("mod", [backlog_brief, fleet_lead])
def test_lead_brief_sentence_names_the_lease_rule(mod):
    src = Path(mod.__file__).read_text(encoding="utf-8")
    joined = re.sub(r'"\s*\n\s*f?"', "", src)
    sims = [x for x in joined.splitlines() if "Simulators: a checker follows the platform rules of agents/checker.md (Simulators)" in x]
    assert len(sims) == 1
    assert "no one else creates, clones, boots or erases a simulator; " in sims[0] and "never list one that is not yours; " in sims[0]
    assert "copy this sentence into every worker brief" in sims[0]


# --- final_reviewer_partial_591 -------------------------------------------------------------------------------------
# #591: a final reviewer's approval that left packet lines unread is labelled partial, and fleet wait shows it.

REVIEWER = (ROOT / "agents" / "final-reviewer.md").read_text(encoding="utf-8")
PART = "Verdict: APPROVED (partial: lines 685-1212 not read)\nChecked: lines 685-1212: unverified\n"
JSON = '\n```json\n{"status": "APPROVED", "files": [], "tests": "", "findings": [], "summary": "x"}\n```\n'
READ = ("Read `.superlite/review-packet.md` whole, to its last line `End of packet (N lines)`: when one Read stops early, Read on with an offset; nothing else. "
        "Exceptions: what your brief names (first rule below), a file the packet marks `(truncated: ...; read <path> in full)` you may read in full, to judge what the excerpt cut, "
        "a file the head's `Cut to fit the size cap:` line names as left out of section 8 (the file as it is now, not its diff), "
        "and every image the packet lists under `## Render evidence`, one Read each, also on the fast path, each with a `Checked:` line. "
        "A truncated file, a Cut file, the tests shard and every file the brief names are read to their last line: when one Read stops early, Read on with an offset until the last line; "
        "list a file as `unverified` only when a Read was refused. "
        "Answer in one turn: no other searches or reads beyond the bounded checks below. The packet holds open incidents, probe failures, categories with no `verified` entry, contract mismatches, "
        "the test summary, cross-package seams, code excerpts, the diff stat and the plan's Review Focus. An inline build's packet adds the spec (section 0); "
        "a later round adds the earlier findings and their fixes (section 0b) and, after `--since`, the changes since the reviewed head (section 0e). Judge from it.")
PARTIAL = ("- Partial: an approval that did not read every packet line up to `End of packet` starts `Verdict: APPROVED (partial: lines A-B not read)` "
           "and lists those lines in a `Checked:` line as `unverified`; never a plain `Verdict: APPROVED` then.")
VERDICT_LINE = "`Verdict: APPROVED`, `Verdict: APPROVED (partial: lines A-B not read)` or `Verdict: CHANGES_REQUESTED`"


def test_partial_values():
    assert fleet_report.partial(PART) is True
    assert fleet_report.partial("Verdict: APPROVED\nChecked: head: read") is False
    assert fleet_report.partial("**Verdict:** APPROVED (partial: lines 9-20 not read)") is True
    assert fleet_report.parse(PART)["status"] == "APPROVED"


def _finish(monkeypatch, tmp_path, capsys, text):
    for name in ("_stop_worker", "_ready", "pane_label"):
        monkeypatch.setattr(fleet_io, name, lambda *a, **k: None)
    monkeypatch.setattr(fleet_io, "pane_title", lambda *a, **k: "t")
    fleet_io._finish(tmp_path, "W2", {"task": "final", "one_turn": True, "role": "final-reviewer"}, text, "transcript")
    return capsys.readouterr().out


def test_wait_line_appends_partial(monkeypatch, tmp_path, capsys):
    assert "APPROVED findings=0 partial " in _finish(monkeypatch, tmp_path, capsys, PART + JSON)
    assert json.loads((tmp_path / "fleet" / "reports" / "final.json").read_text(encoding="utf-8"))["partial"] is True


def test_plain_approval_has_no_partial(monkeypatch, tmp_path, capsys):
    out = _finish(monkeypatch, tmp_path, capsys, "Verdict: APPROVED\nChecked: head: read\n" + JSON)
    assert "APPROVED findings=0 " in out and " partial" not in out
    assert "partial" not in json.loads((tmp_path / "fleet" / "reports" / "final.json").read_text(encoding="utf-8"))


def test_reviewer_texts_exact():
    lines = REVIEWER.splitlines()
    for want in (READ, PARTIAL, VERDICT_LINE):
        assert want in lines, want[:40]
    assert "no tools" not in REVIEWER


# --- followup_route_1389 --------------------------------------------------------------------------------------------
# #1389: follow-ups naming a later batch's file reach that batch.

TWO = [{"id": "B1", "state": "shipped", "files": ["a.py"]}, {"id": "B2", "state": "planned", "files": ["scripts/c.py"]}]


def route(text, batches=TWO):
    return backlog_run.route_followups(batches, "B1", [text])


def test_route_examples():
    for t in ("fix scripts/c.py: x", "fix c.py later", "see scripts/c.py."):
        assert route(t) == [("B2", "planned", "scripts/c.py", t)], t
    for t in ("fix abc.py", "fix scripts/c.py.bak", "fix xscripts/c.py"):
        assert route(t) == [], t


def test_route_ambiguous_basename():
    bs_ = [TWO[0], {"id": "B2", "state": "planned", "files": ["a/c.py"]}, {"id": "B3", "state": "planned", "files": ["b/c.py"]}]
    assert route("fix c.py", bs_) == []
    assert route("fix a/c.py", bs_) == [("B2", "planned", "a/c.py", "fix a/c.py")]


def test_route_skips_shipped_and_self():
    bs_ = [{"id": "B1", "state": "running", "files": ["a.py"]}, {"id": "B2", "state": "planned", "files": ["x.py"]},
           {"id": "B3", "state": "parked", "files": ["y.py"]}, {"id": "B4", "state": "shipped", "files": ["scripts/c.py"]}]
    assert route("fix scripts/c.py and a.py", bs_) == []
    assert route("fix y.py and x.py", bs_) == [("B2", "planned", "x.py", "fix y.py and x.py"), ("B3", "parked", "y.py", "fix y.py and x.py")]


def merged(bk, state):
    running(bk, merged=True, followups=["fix c.py"])
    backlog_state.update(backlog_state.path(bk.root), lambda d: d["batches"].append(b("B2", ["c.py"], state)))
    bk.stops["W1"] = {"t": 2000, "last": "Status: DONE"}


def test_shipped_routes_to_planned_batch(bk, capsys):
    merged(bk, "planned")
    lines = run_followup_route(capsys, "wait")[1].splitlines()
    i = lines.index("B1 follow-up: fix c.py")
    assert lines[i + 1] == "B1 follow-up routed: B2 (planned) holds c.py; its lead brief carries it"
    assert get(bk, "B2")["routed_followups"] == ["B1: fix c.py"]
    rec = get(bk, "B1")
    backlog_run._shipped(backlog_state.path(bk.root), bk.sd, bk.root, rec, None)
    assert get(bk, "B2")["routed_followups"] == ["B1: fix c.py"]


def test_shipped_reports_routable_running_batch(bk, capsys):
    merged(bk, "running")
    out = run_followup_route(capsys, "wait")[1].splitlines()
    assert "B1 follow-up routable: B2 (running) holds c.py; sl backlog tell B2 --text T gives it to its lead" in out
    assert "routed_followups" not in get(bk, "B2")


def test_lead_brief_lists_routed_followups():
    batch = {"id": "B2", "topic": "t", "issues": [7], "files": ["c.py"], "routed_followups": ["B1: fix c.py", "B3: y\nz"]}
    ctx = {"sl": "sl", "repo": "o/r", "backlog_md": "backlog.md"}
    lines = backlog_brief.lead_brief(batch, ctx).splitlines()
    i = lines.index(backlog_brief.ROOT_DOC_RULE)
    assert lines[i - 1] == backlog_brief.ROUTED_LINE + "B1: fix c.py; B3: y z."
    assert backlog_brief.ROUTED_LINE not in backlog_brief.lead_brief({**batch, "routed_followups": []}, ctx)


def test_lead_brief_keeps_long_routed_followup_whole():
    text = "B1: " + "x" * 280 + " fix c.py now"
    batch = {"id": "B2", "topic": "t", "issues": [7], "files": ["c.py"], "routed_followups": [text]}
    lines = backlog_brief.lead_brief(batch, {"sl": "sl", "repo": "o/r", "backlog_md": "backlog.md"}).splitlines()
    assert backlog_brief.ROUTED_LINE + text + "." in lines


def test_route_basename_counts_shipping_batch_files():
    bs_ = [{"id": "B1", "state": "shipped", "files": ["a/c.py"]}, {"id": "B2", "state": "planned", "files": ["b/c.py"]}]
    assert route("fix c.py", bs_) == []


def test_shipped_routable_needs_decision_names_answer(bk, capsys):
    merged(bk, "needs_decision")
    out = run_followup_route(capsys, "wait")[1].splitlines()
    assert "B1 follow-up routable: B2 (needs_decision) holds c.py; sl backlog tell B2 --text T works after sl backlog answer B2 --file F" in out


# --- keep_in_plans_827 ----------------------------------------------------------------------------------------------

HERE = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"


def mk(tmp_path, name="fix-login", build=True, progress=True):
    sd = tmp_path / ".superlite"
    (sd / "plans").mkdir(parents=True)
    (tmp_path / "docs" / "plans").mkdir(parents=True)
    plan = sd / "plans" / f"{name}.md"
    plan.write_bytes(b"plan")
    if build:
        (sd / "plans" / f"{name}.build-report.md").write_bytes(b"rmd")
        (sd / "plans" / f"{name}.build-report.json").write_bytes(b"rjs")
    if progress:
        (sd / "progress.md").write_bytes(b"prog")
    return plan, sd


def test_outside_plan_copied_with_dated_stem(tmp_path):
    plan, sd = mk(tmp_path)
    got = run_archive.keep_in_plans(str(plan), str(sd), today="2026-11-19")
    assert got == ["docs/plans/2026-11-19-fix-login.md", "docs/plans/2026-11-19-fix-login.build-report.md",
                   "docs/plans/2026-11-19-fix-login.build-report.json", "docs/plans/2026-11-19-fix-login.progress.md"]
    assert (tmp_path / got[0]).read_bytes() == b"plan"
    assert (tmp_path / got[1]).read_bytes() == b"rmd"
    assert (tmp_path / got[2]).read_bytes() == b"rjs"
    assert (tmp_path / got[3]).read_bytes() == b"prog"


def test_plan_in_plans_folder_copies_progress_only(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    (sd / "progress.md").write_bytes(b"prog")
    d = tmp_path / "docs" / "plans"
    d.mkdir(parents=True)
    plan = d / "2026-11-19-x.md"
    plan.write_bytes(b"plan")
    assert run_archive.keep_in_plans(str(plan), str(sd)) == ["docs/plans/2026-11-19-x.progress.md"]
    assert plan.read_bytes() == b"plan"
    assert not (d / "2026-11-19-x.build-report.md").exists()


def test_dated_stem_kept(tmp_path):
    plan, sd = mk(tmp_path, "2026-01-02-a", build=False, progress=False)
    assert run_archive.keep_in_plans(str(plan), str(sd), today="2026-11-19") == ["docs/plans/2026-01-02-a.md"]


def test_other_file_of_that_name_gets_suffix(tmp_path):
    plan, sd = mk(tmp_path)
    d = tmp_path / "docs" / "plans"
    (d / "2026-11-19-fix-login.md").write_bytes(b"other")
    got = run_archive.keep_in_plans(str(plan), str(sd), today="2026-11-19")
    assert got[0] == "docs/plans/2026-11-19-fix-login-2.md"
    assert (d / "2026-11-19-fix-login.md").read_bytes() == b"other"


def test_identical_file_reused(tmp_path):
    plan, sd = mk(tmp_path)
    d = tmp_path / "docs" / "plans"
    (d / "2026-11-19-fix-login.md").write_bytes(b"plan")
    (d / "2026-11-19-fix-login.progress.md").write_bytes(b"old")
    got = run_archive.keep_in_plans(str(plan), str(sd), today="2026-11-19")
    assert got[0] == "docs/plans/2026-11-19-fix-login.md"
    assert (d / "2026-11-19-fix-login.progress.md").read_bytes() == b"prog"


def test_superpowers_folder_wins(tmp_path):
    plan, sd = mk(tmp_path, build=False, progress=False)
    (tmp_path / "docs" / "superpowers" / "plans").mkdir(parents=True)
    (tmp_path / "docs" / "plans").rmdir()
    got = run_archive.keep_in_plans(str(plan), str(sd), today="2026-11-19")
    assert got == ["docs/superpowers/plans/2026-11-19-fix-login.md"]


def test_missing_parts_skipped(tmp_path):
    plan, sd = mk(tmp_path, build=False, progress=False)
    assert run_archive.keep_in_plans(str(plan), str(sd), today="2026-11-19") == ["docs/plans/2026-11-19-fix-login.md"]


def test_no_plan_or_foreign_run_folder(tmp_path):
    plan, sd = mk(tmp_path)
    assert run_archive.keep_in_plans("", str(sd)) == []
    assert run_archive.keep_in_plans(str(tmp_path / "nope.md"), str(sd)) == []
    other = tmp_path / "other"
    other.mkdir()
    assert run_archive.keep_in_plans(str(plan), str(other)) == []


def test_oserror_returns_written_so_far(tmp_path, monkeypatch):
    plan, sd = mk(tmp_path)
    real, calls = run_archive.shutil.copyfile, []

    def flaky(a, b):
        calls.append(b)
        if len(calls) == 3:
            raise OSError("disk")
        return real(a, b)

    monkeypatch.setattr(run_archive.shutil, "copyfile", flaky)
    got = run_archive.keep_in_plans(str(plan), str(sd), today="2026-11-19")
    assert got == ["docs/plans/2026-11-19-fix-login.md", "docs/plans/2026-11-19-fix-login.build-report.md"]


def test_report_list_uses_plans_dir(tmp_path, monkeypatch, capsys):
    (tmp_path / "docs" / "superpowers" / "plans").mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    report.main(["--list", "--root", str(tmp_path)])
    assert os.path.join("docs", "superpowers", "plans") in capsys.readouterr().out


def test_plans_dir_creates_nothing(tmp_path):
    d = run_archive.plans_dir(tmp_path)
    assert d == tmp_path / "docs" / "plans"
    assert not (tmp_path / "docs").exists()


def test_report_list_in_empty_folder_leaves_no_plans_dir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    report.main(["--list", "--root", str(tmp_path)])
    assert not (tmp_path / "docs").exists()


def test_module_docstring_names_plans_helpers():
    doc = run_archive.__doc__
    assert "plans_dir(" in doc and "keep_in_plans(" in doc


# --- note_lock_refs_1279 --------------------------------------------------------------------------------------------
# #1279: lock files, sockets, FIFOs and lockf/flock paths a standing note names stay as written and are listed as shared, never copied.

ROOT_NOTE_LOCK_REFS = SCRIPTS.parents[2]


def test_lock_file_stays_verbatim_and_is_listed_shared(w):
    lock = w.tmp / "locks" / "proj-xctest.lock"; lock.parent.mkdir(); lock.write_text("")
    text = f"Run tests under `lockf -k {lock} sl run_tests`."
    note, lines = backlog_brief.note_refs(text, w.wt)
    assert note == text and lines == [backlog_brief.REF_SHARED.format(items=str(lock))]
    assert not w.ref.exists()


def test_flock_argument_without_lock_suffix_is_shared(w):
    mutex = w.tmp / "mutex"; mutex.write_text("")
    text = f"Serialise with flock -w 30 {mutex} -c 'make test'."
    note, lines = backlog_brief.note_refs(text, w.wt)
    assert note == text and lines == [backlog_brief.REF_SHARED.format(items=str(mutex))]


def test_missing_lock_path_is_still_listed_shared(w):
    lock = w.tmp / "later.lock"
    text = f"Use lockf -k {lock} for every test run."
    assert backlog_brief.note_refs(text, w.wt) == (text, [backlog_brief.REF_SHARED.format(items=str(lock))])


def test_socket_and_fifo_are_shared_not_copied(w):
    fifo = w.tmp / "pipe"; os.mkfifo(fifo)
    d = Path(tempfile.mkdtemp(prefix="sl1279", dir="/tmp")); sp = d / "s"
    srv = socket.socket(socket.AF_UNIX); srv.bind(str(sp))
    try:
        text = f"Talk to {sp} and read {fifo} only."
        note, lines = backlog_brief.note_refs(text, w.wt)
        assert note == text and lines == [backlog_brief.REF_SHARED.format(items=f"{sp}; {fifo}")]
        assert not w.ref.exists()
    finally:
        srv.close(); sp.unlink(missing_ok=True); d.rmdir()


def test_regular_file_beside_a_lock_is_still_copied(w):
    lock = w.tmp / "a.lock"; lock.write_text("")
    note, lines = backlog_brief.note_refs(f"Read {w.other}/docs/spec.md; lock with lockf {lock}.", w.wt)
    copy = w.ref / "github" / "other" / "docs" / "spec.md"
    assert note == f"Read {copy}; lock with lockf {lock}."
    assert lines == [backlog_brief.REF_COPIED.format(n=1, ref=w.ref), backlog_brief.REF_SHARED.format(items=str(lock)),
                     backlog_brief.REF_READ.format(items=f"{w.other}/docs/spec.md")]


def test_lock_below_a_copied_folder_stays_verbatim(w):
    lock = w.other / "build.lock"; lock.write_text("")
    note, lines = backlog_brief.note_refs(f"Reference repo: {w.other} (read-only). Lock: lockf -k {lock}.", w.wt)
    dest = w.ref / "github" / "other"
    assert note == f"Reference repo: {dest} (read-only). Lock: lockf -k {lock}."
    assert lines == [backlog_brief.REF_COPIED.format(n=1, ref=w.ref), backlog_brief.REF_SHARED.format(items=str(lock)),
                     backlog_brief.REF_READ.format(items=str(w.other))]


def test_lock_args_reads_options_and_numbers():
    assert backlog_brief.lock_args("lockf -k -t 60 /tmp/a.lock make") == {"/tmp/a.lock"}
    assert backlog_brief.lock_args("`/usr/bin/flock --timeout=5 ~/x/m cmd`") == {"~/x/m"}
    assert backlog_brief.lock_args("flock -n 9 || exit 1") == set()
    assert backlog_brief.lock_args("unflock /tmp/b and lockfile /tmp/c") == set()
    assert backlog_brief.lock_args("lockf\n/tmp/next-line") == set()


def test_fractional_flock_timeout_is_skipped_like_a_number(w):
    mutex = w.tmp / "mutex"; mutex.write_text("")
    for wait in ("-w 2.5", "--timeout .5"):
        text = f"Serialise with flock {wait} {mutex} make test."
        assert backlog_brief.note_refs(text, w.wt) == (text, [backlog_brief.REF_SHARED.format(items=str(mutex))])
    assert not w.ref.exists()


def test_lead_brief_keeps_the_lock_and_a_copied_note_passes_the_check(w):
    lock = w.tmp / "x-xctest.lock"; lock.write_text("")
    t = backlog_brief.lead_brief(B, {**CTX, "note": f"Run tests under lockf -k {lock}.", "worktree": str(w.wt)})
    rows = t.splitlines(); i = rows.index(backlog_brief.NOTE_HEAD)
    assert rows[i + 1] == f"    Run tests under lockf -k {lock}."
    assert backlog_brief.REF_SHARED.format(items=str(lock)) in rows
    (w.wt / ".superlite" / "briefs").mkdir(parents=True, exist_ok=True)
    (w.wt / ".superlite" / "briefs" / "lead.md").write_text(t)
    sd = w.wt / ".superlite"
    assert fleet_io.brief_outside(f"# Task\nRun tests under lockf -k {lock}.\n", w.wt, sd) == []
    assert fleet_io.brief_outside(f"Use {lock}.\n", w.wt, sd) == []  # #1364: a path on the lead brief's shared-paths line passes anywhere
    other = w.tmp / "y-xctest.lock"; other.write_text("")
    assert fleet_io.brief_outside(f"Use {other}.\n", w.wt, sd) == [str(other)]


def test_fifo_inside_a_copied_folder_is_skipped(w):
    os.mkfifo(w.other / "pipe")
    note, _ = backlog_brief.note_refs(f"See {w.other}.", w.wt)
    dest = w.ref / "github" / "other"
    assert note == f"See {dest}." and (dest / "README.md").is_file() and not (dest / "pipe").exists()


def test_lead_brief_names_notes_add_after_the_merge():
    t = backlog_brief.lead_brief(B, {**CTX, "approved": {"by": "prompt", "time": "T0"}})
    assert backlog_brief.LATE_NOTES.format(sl="/x/sl", bid="B1") in t.splitlines()
    assert "notes --add" not in backlog_brief.lead_brief(B, CTX)


def test_docs_name_shared_paths_and_notes_add():
    md = (SCRIPTS.parent / "backlog.md").read_text(encoding="utf-8")
    assert "`Standing note: shared machine-wide paths`" in md and "(#1279)" in md
    assert "backlog ship B notes --add" in md and "(#1282)" in md
    fl = (ROOT_NOTE_LOCK_REFS / "docs" / "fleet.md").read_text(encoding="utf-8")
    assert "`lockf` or `flock`" in fl and "(#1279)" in fl and "` late=N`" in fl


# --- outside_parent_1322 --------------------------------------------------------------------------------------------
# #1322: a ../x token that names no existing file is text, not an outside path.

def test_parent_token_naming_no_file_is_text(roots):
    assert fleet_cli.outside_paths("no ../package.json at x line 18\n", roots.proj, roots.sd) == []


def test_parent_token_naming_a_file_counts(roots):
    (roots.tmp / "package.json").write_text("{}")
    assert fleet_cli.outside_paths("no ../package.json at x line 18\n", roots.proj, roots.sd) == ["../package.json"]


def test_parent_token_naming_a_folder_counts(roots):
    assert fleet_cli.outside_paths("see ../other/\n", roots.proj, roots.sd) == ["../other"]


def test_new_file_in_parent_folder_is_text(roots):
    assert fleet_cli.outside_paths("write ../other/new.md\n", roots.proj, roots.sd) == []


def test_absolute_new_file_still_counts(roots):
    assert fleet_cli.outside_paths(f"write {roots.other}/new.md\n", roots.proj, roots.sd) == [f"{roots.other}/new.md"]


# --- outside_root_1067 ----------------------------------------------------------------------------------------------
# The project root never counts as outside: a linked worktree's main checkout root itself passes the #1015 scan (#1067).

GENV = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}


def git_outside_root(cwd, *a):
    return subprocess.run(["git", "-C", str(cwd), *a], capture_output=True, text=True, check=True, env=GENV).stdout.strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    main = tmp_path / "main"; main.mkdir()
    git_outside_root(main, "init", "-q"); (main / "a.md").write_text("a\n")
    git_outside_root(main, "add", "a.md"); git_outside_root(main, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base")
    wt = main / ".claude" / "worktrees" / "b1"
    git_outside_root(main, "worktree", "add", "-q", "-b", "b1", str(wt))
    (wt / ".superlite").mkdir()
    monkeypatch.setattr(fleet_roles, "SKILLS", tmp_path / "plug" / "skills")
    return main.resolve(), wt.resolve()


def test_main_checkout_of_a_worktree(repo):
    main, wt = repo
    assert fleet_cli.main_checkout(wt) == main
    assert fleet_cli.main_checkout(main) is None


def test_main_checkout_without_a_gitdir_line_is_none(tmp_path):
    assert fleet_cli.main_checkout(tmp_path) is None
    (tmp_path / ".git").write_text("not a gitdir line\n")
    assert fleet_cli.main_checkout(tmp_path) is None


def test_main_checkout_root_itself_is_not_outside(repo):
    main, wt = repo
    text = f"Read code here, not in {main}. Also not in {main}/ and `{main}`.\n"
    assert fleet_cli.outside_paths(text, wt, wt / ".superlite") == []


def test_paths_below_the_main_checkout_stay_outside(repo):
    main, wt = repo
    assert fleet_cli.outside_paths(f"Read {main}/a.md\n", wt, wt / ".superlite") == [f"{main}/a.md"]


def test_project_root_itself_passes_in_a_main_run(repo):
    main, _ = repo
    (main / ".superlite").mkdir()
    assert fleet_cli.outside_paths(f"Project: {main} and {main}/ and {main}/a.md\n", main, main / ".superlite") == []


def test_brief_naming_the_main_checkout_root_is_accepted(repo):
    main, wt = repo
    b = wt / ".superlite" / "briefs" / "r.md"; b.parent.mkdir(parents=True)
    b.write_text(f"Read code in {wt}, not in {main}.\n")
    assert fleet_io.brief_refusal(wt / ".superlite", b, "research") is None
    b.write_text(f"Read {main}/a.md\n")
    assert "names paths outside the project" in fleet_io.brief_refusal(wt / ".superlite", b, "research")


def test_submodule_style_git_file_is_not_a_worktree(tmp_path):
    sup = tmp_path / "super"
    (sup / ".git" / "modules" / "sub").mkdir(parents=True)
    sub = sup / "sub"
    sub.mkdir()
    (sub / ".git").write_text("gitdir: ../.git/modules/sub\n")
    assert fleet_cli.main_checkout(sub) is None


# --- packet_cuts_fences_1118 ----------------------------------------------------------------------------------------
# Review packet: every cut carries a marker, every fence outlasts the fences inside it (#1118).

M = "…"


def mark(n):
    return f"[{M} {n} chars cut {M}]"


def test_cut_mark_and_clip_text():
    assert pt_review.cut_mark(812) == mark(812)
    s = "abc"
    assert pt_review.clip_text(s, 3) is s
    assert pt_review.clip_text("abcdef", 3) == "abc" + mark(3)
    assert pt_review.clip_text("", 3) == ""


def test_long_changed_span_keeps_head_and_tail_with_a_marker():
    head, tail = "h" * 50, "t" * 50
    old = "-" + head + "A" * 1100 + "MIDDLE-OLD" + "B" * 1100 + tail
    new = "+" + head + "C" * 1100 + "MIDDLE-NEW" + "D" * 1100 + tail
    a, b = pt_review.clip_diff_lines([old, new])
    note = " [line of 2310 chars, changed at col 51; read the file for the rest]"
    assert a == "-" + head + "A" * 1000 + mark(210) + "B" * 1000 + tail + note
    assert b == "+" + head + "C" * 1000 + mark(210) + "D" * 1000 + tail + note


def test_markers_only_where_text_was_cut():
    a, b = pt_review.clip_diff_lines(["-" + "x" * 500, "+" + "x" * 500 + "tail"])
    assert a == "-" + mark(380) + "x" * 120 + " [line of 500 chars, changed at col 501; read the file for the rest]"
    assert b == "+" + mark(380) + "x" * 120 + "tail" + " [line of 504 chars, changed at col 501; read the file for the rest]"


def test_tail_marker_counts_the_chars_after_the_context():
    a, b = pt_review.clip_diff_lines(["-" + "a" * 10 + "OLD" + "z" * 500, "+" + "a" * 10 + "NEW" + "z" * 500])
    note = " [line of 513 chars, changed at col 11; read the file for the rest]"
    assert a == "-" + "a" * 10 + "OLD" + "z" * 120 + mark(380) + note
    assert b == "+" + "a" * 10 + "NEW" + "z" * 120 + mark(380) + note


def test_excerpt_marks_a_cut_row(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n" + "y" * 200 + "\n", encoding="utf-8")
    rows = pt_review.excerpt(tmp_path, "a.py", 2).splitlines()
    assert rows[0] == "    1 | x = 1"
    assert rows[1] == ">   2 | " + "y" * 160 + mark(40)


def test_fence_outlasts_inner_fences():
    assert pt_review.fence("+a") == "```\n+a\n```"
    assert pt_review.fence("+a", "diff") == "```diff\n+a\n```"
    body = " ```bash\n+ls x\n ```"
    assert pt_review.fence(body, "diff") == "````diff\n" + body + "\n````"
    assert pt_review.fence("+a", "diff", 5) == "`````diff\n+a\n`````"
    assert pt_review.fence_width(["a", "b``c"]) == 3
    assert pt_review.fence_width(["+ use ```x``` here", " ````"]) == 5
    assert pt_review.fence_width([]) == 3


@pytest.fixture
def roots_packet_cuts_fences(tmp_path, monkeypatch):
    proj = tmp_path / "proj"; sd = proj / ".superlite"; sd.mkdir(parents=True)
    skills = tmp_path / "plug" / "skills"; skills.mkdir(parents=True)
    other = tmp_path / "other"; other.mkdir(); (other / "spec.md").write_text("spec")
    monkeypatch.setattr(fleet_roles, "SKILLS", skills)
    return types.SimpleNamespace(proj=proj, sd=sd, other=other)


def test_readme_diff_with_fences_stays_fenced(roots_packet_cuts_fences):
    o = roots_packet_cuts_fences.other
    lines = ["--- a/README.md", "+++ b/README.md", "@@ -1,4 +1,4 @@", " ```bash",
             f"-cat {o}/old.md", f"+cat {o}/spec.md", " ```", f" see {o}/spec.md"]
    text = pt_review.render_excerpts(["README.md"], [("README.md", lines)])
    assert text == "### README.md\n````diff\n" + "\n".join(lines) + "\n````"
    assert fleet_cli.outside_paths("Packet:\n" + text + "\nEnd of packet\n", roots_packet_cuts_fences.proj, roots_packet_cuts_fences.sd) == []
    flags, _ = plan_tools.scan_fences(text.splitlines())
    assert flags == [False] + [True] * (len(lines) + 2)


def test_overhead_charges_the_wider_fence():
    plain = pt_review.excerpt_need([("R.md", [" ...."])])
    wide = pt_review.excerpt_need([("R.md", [" ````"])])
    assert wide - plain == 4


def test_budgeted_excerpts_with_inner_fences_fit():
    diffs = [(f"d{i}.md", [" ```bash", "+x" * 40, " ```"] * 6) for i in range(4)]
    changed = [f for f, _ in diffs]
    for budget in (300, 700, 2000):
        out = pt_review.render_excerpts(changed, diffs, budget=budget)
        assert len(out) <= budget, budget


def test_item_excerpt_uses_fence(tmp_path):
    (tmp_path / "R.md").write_text("````\nx\n````\n", encoding="utf-8")
    it = pt_review.Item("incidents", (0,), "R.md:2 x", "", "R.md", 2, "", False)
    out = pt_review.render_item(tmp_path, it, set(), "1.1")
    assert "\n`````\n" in out and out.rstrip().endswith("`````")


# --- packet_standing_note_738 ---------------------------------------------------------------------------------------
# The final-review packet carries the standing note of briefs/lead.md, never cut by the token cap (#738).

L1, L2 = "    first rule of main", "    second rule of main"


def lead(repo):
    d = repo / ".superlite" / "briefs"
    d.mkdir(parents=True, exist_ok=True)
    (d / "lead.md").write_text(f"# Lead\n{backlog_brief.NOTE_HEAD}\n{L1}\n{L2}\nother\n", encoding="utf-8")


def test_packet_carries_standing_note(packet_inline_repo):
    lead(packet_inline_repo)
    text = inline(packet_inline_repo)
    assert text.count("## Standing note") == 1
    assert text.count(L1) == 1 and text.count(L2) == 1
    assert text.index("# Review packet") < text.index("## Standing note") < text.index("## 4. Test summary")


def test_packet_note_survives_token_cap(packet_inline_repo):
    lead(packet_inline_repo)
    text = inline(packet_inline_repo, "--max-tokens", "300")
    assert text.count("## Standing note") == 1 and L1 in text and L2 in text


def test_packet_without_note_unchanged(packet_inline_repo):
    plain = inline(packet_inline_repo)
    (packet_inline_repo / ".superlite" / "briefs").mkdir(parents=True)
    (packet_inline_repo / ".superlite" / "briefs" / "lead.md").write_text("# Lead\nno note\n", encoding="utf-8")
    again = inline(packet_inline_repo)
    assert "Standing note" not in plain and again == plain


# --- report ---------------------------------------------------------------------------------------------------------
# report.py: projected vs actual build report, the saved projection, n/a where nothing is projected, delta math.

def test_normal_run_with_saved_projection_and_tests(tmp_path):
    p = fixture(tmp_path)
    sl = tmp_path / ".superlite"
    assert run("plan_tools", "lint", "--stable", "--plan", p, cwd=tmp_path).returncode in (0, 1)
    assert (sl / "projection.json").is_file()  # written by the stable lint
    (sl / "test-summary.json").write_text(json.dumps({"passed": 9, "failed": 1, "skipped": 0}), encoding="utf-8")
    c = json.loads(go(tmp_path, p, "--json"))
    assert c["projection_note"].startswith("projection: fixed forecast")
    h = c["headline"]
    assert h["wall_min"]["projected"] and h["wall_min"]["actual"] is not None and h["agents"]["actual"] == 2
    assert c["quality"]["tests"]["failed"] == 1 and c["quality"]["first_time_n"] == 3 and c["quality"]["first_time_pass"] == 2
    assert c["concurrency"]["peak"] >= 1 and c["cost_split"]["total_usd"] >= c["cost_split"]["agents_usd"]
    txt = go(tmp_path, p)  # the default is the summary
    assert "tests 9 passed, 1 failed" in txt and "takeaway: " in txt and "model mix:" not in txt and len(txt.splitlines()) <= 10
    assert txt.rstrip().splitlines()[-1] == "Full report: " + (p.with_name(p.stem + ".build-report.md")).as_posix()
    full = go(tmp_path, p, "--full")
    assert "Projected" in full and "model mix:" in full and full.splitlines() == (sl / "report.md").read_text(encoding="utf-8").splitlines() == p.with_name(p.stem + ".build-report.md").read_text(encoding="utf-8").splitlines()
    assert json.loads((sl / "report.json").read_text(encoding="utf-8"))["quality"]["tests"]["failed"] == 1


def test_missing_projection_recomputes_with_a_note_and_stays_fixed_once_saved(tmp_path):
    p = fixture(tmp_path)
    txt = go(tmp_path, p, "--full")
    assert "no saved forecast, recomputed" in txt
    sl = tmp_path / ".superlite"
    report.save_projection(p, sl)
    first = (sl / "projection.json").read_text(encoding="utf-8")
    p.write_text(p.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    assert report.save_projection(p, sl) is None and (sl / "projection.json").read_text(encoding="utf-8") == first
    assert "(plan edited since)" in go(tmp_path, p, "--full")


def test_unreadable_plan_gives_na_never_invented_numbers(tmp_path):
    fixture(tmp_path)
    bad = tmp_path / "missing-plan.md"
    proj, note = report.load_projection(bad, tmp_path / ".superlite")
    assert proj is None and "n/a" in note
    h = {"wall_min": {"projected": None, "actual": 3.0}}
    assert report.delta(None, 3.0) == {"abs": None, "pct": None}
    assert report.delta(0, 3.0) == {"abs": 3.0, "pct": None} and h


def test_missing_test_summary_is_na(tmp_path):
    p = fixture(tmp_path)
    assert "tests n/a (no test-summary.json)" in go(tmp_path, p, "--full") and "  tests n/a;" in go(tmp_path, p)


def test_delta_math_and_takeaway(tmp_path):
    assert report.delta(10.0, 8.2) == {"abs": -1.8, "pct": -18.0}
    assert report.delta(2.0, 3.0) == {"abs": 1.0, "pct": 50.0}
    c = {"headline": {"wall_min": {"projected": 10.0, "actual": 8.2}, "cost_usd_agents": {"projected": 2.0, "actual": 2.18}},
         "tasks": [{"task": "T13", "delta": {"abs": 2.0, "pct": 90.0}}]}
    assert report.takeaway(c) == "ran 18% faster than projected; cost 9% over; biggest miss T13"
    c["headline"]["wall_min"]["projected"] = None
    assert report.takeaway(c).startswith("cost 9% over")
    rows = [{"start_s": 0, "done_s": 60}, {"start_s": 60, "done_s": 120}, {"start_s": 30, "done_s": 90}]
    assert report.peak_concurrency(rows) == 2  # an end and a start at the same second do not overlap


def test_two_builds_in_one_project_keep_two_reports_and_list_and_show_them(tmp_path):
    p1 = fixture(tmp_path)
    go(tmp_path, p1)
    p2 = mech_plan(tmp_path, 1, name="second.md")
    go(tmp_path, p2)  # the same .superlite, a second plan: the latest copy changes, the first build's pair stays
    assert p1.with_name("plan.build-report.md").is_file() and p2.with_name("second.build-report.md").is_file()
    assert p1.with_name("plan.build-report.json").is_file() and p2.with_name("second.build-report.json").is_file()
    assert (tmp_path / ".superlite" / "report.md").read_bytes() == p2.with_name("second.build-report.md").read_bytes()
    lst = run(REPORT, "--list", "--plans", tmp_path, cwd=tmp_path).out
    assert "plan  " in lst and "second  " in lst
    assert len(lst.strip().splitlines()) == 2 and "time " in lst and "cost " in lst
    shown = run(REPORT, "--show", "plan", "--plans", tmp_path, cwd=tmp_path).out
    assert shown.startswith("build report (projected -> actual)") and "plan.build-report.md" in shown
    assert "model mix:" in run(REPORT, "--show", "plan.md", "--full", "--plans", tmp_path, cwd=tmp_path).out
    assert "no stored report for nope" in run(REPORT, "--show", "nope", "--plans", tmp_path, cwd=tmp_path).out


# --- report_archive_843 ---------------------------------------------------------------------------------------------
# report.py lists and shows the runs archived in the main checkout (#843).

RID, OLD = "20261114-235958-B7", "20261101-120000"


def _arch(tmp_path):
    p = fixture(tmp_path)
    go(tmp_path, p)
    md, js = report.stored_paths(p)
    arch = tmp_path / "arch"
    (arch / RID).mkdir(parents=True)
    shutil.copy(md, arch / RID / "build-report.md")
    shutil.copy(js, arch / RID / "build-report.json")
    (arch / RID / "run.json").write_text(json.dumps({"plan": "/x/p.md", "batch": "B7"}), encoding="utf-8")
    (arch / OLD).mkdir()
    (arch / OLD / "progress.md").write_text("x", encoding="utf-8")
    (arch / OLD / "a.txt").write_text("x", encoding="utf-8")
    plans = tmp_path / "plans"
    plans.mkdir()
    return plans, arch


def test_list_appends_archived_runs(tmp_path):
    plans, arch = _arch(tmp_path)
    lines = report.list_reports(plans, arch).splitlines()
    assert lines[0] == f"no stored reports in {plans}"
    assert lines[1] == f"archived runs in {arch}:"
    assert lines[2].startswith(f"  {RID}  p  B7  time ") and "  cost " in lines[2]
    assert lines[3] == f"  {OLD}  -  -  no build report"
    assert len(lines) == 4


def test_reviews_prints_the_archived_final_reviews(tmp_path, monkeypatch, capsys):  # #1970
    for k in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(k, raising=False)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    runs = tmp_path / ".superlite" / "runs"
    row = {"label": "FR1", "head": "a" * 40, "dirty": False, "verdict": "APPROVED", "t": 1000, "sol": "CHANGES_REQUESTED"}
    for rid, extra in (("20261212-100000-B1", {"final_reviews": [row]}), ("20261212-110000-B2", {"final_reviews": [row], "reopened": True}),
                       ("20261212-120000-B3", {})):
        (runs / rid).mkdir(parents=True)
        (runs / rid / "run.json").write_text(json.dumps({"branch": "feat", "fleet": True, "worktree": "/w", **extra}), encoding="utf-8")
    assert report.main(["--reviews", "--root", str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out) == [{"run": "20261212-100000-B1", "branch": "feat", "fleet": True, **row}]


def test_list_without_archive_unchanged(tmp_path):
    plans, arch = _arch(tmp_path)
    want = f"no stored reports in {plans}\n"
    assert report.list_reports(plans) == want
    assert report.list_reports(plans, tmp_path / "none") == want
    empty = tmp_path / "empty"
    empty.mkdir()
    assert report.list_reports(plans, empty) == want


def test_show_by_run_id(tmp_path):
    plans, arch = _arch(tmp_path)
    s = report.show_report(RID, plans, archive=arch)
    assert s.startswith("build report (projected -> actual)")
    assert (arch / RID / "build-report.md").as_posix() in s
    assert report.show_report(RID, plans, full=True, archive=arch) == (arch / RID / "build-report.md").read_text(encoding="utf-8")


def test_show_by_plan_stem_falls_back_to_archive(tmp_path):
    plans, arch = _arch(tmp_path)
    assert RID in report.show_report("p", plans, archive=arch)


def test_show_run_without_report(tmp_path):
    plans, arch = _arch(tmp_path)
    assert report.show_report(OLD, plans, archive=arch) == (
        f"report: archived run {OLD} has no build report; files in {arch / OLD}: a.txt, progress.md\n")


def test_show_unknown_unchanged(tmp_path):
    plans, arch = _arch(tmp_path)
    want = f"report: no stored report for nope in {plans}\n"
    assert report.show_report("nope", plans, archive=arch) == want
    assert report.show_report("nope", plans) == want


def test_cli_root_picks_archive(tmp_path):
    main = tmp_path / "main"
    r = main / ".superlite" / "runs" / RID
    r.mkdir(parents=True)
    (r / "run.json").write_text("{}", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "init", "-q", str(main)], check=True, env=env)
    out = run(REPORT, "--list", "--root", main, "--plans", tmp_path / "plans", cwd=tmp_path).out
    assert RID in out


# --- report_batches_680 ---------------------------------------------------------------------------------------------
# report.py --batches: latest row per batch, text and json, the CLI.

REPORT_BATCHES = "report"
PARKED = {"row": "batch", "batch": "B1", "end": "parked", "lead": {"cost_usd": 1.0}}
SHIPPED = {"row": "batch", "batch": "B1", "end": "shipped",
           "lead": {"cost_usd": 3.0, "turns": 40, "wall_s": 600.0, "blocked_wait_s": 300.0,
                    "kinds": {"wait": {"turns": 20, "cost_usd": 2.0}}},
           "workers": {"implementer": {"n": 2, "cost_usd": 1.0}}, "workers_total": {"n": 2, "cost_usd": 1.0},
           "grade": {"points": 2, "letter": "B"}}
MAIN = {"row": "main", "round": ["B1"], "cost_usd": 0.5, "turns": 9, "kinds": {"wait": {"turns": 9, "cost_usd": 0.5}}}
ROWS = [PARKED, SHIPPED, MAIN]
UM = {"row": "batch", "batch": "B2", "end": "shipped",
      "lead": {"cost_usd": 2.0, "turns": 10, "wall_s": 600.0, "blocked_wait_s": 0.0},
      "workers": {"implementer": {"n": 3, "cost_usd": 0.4, "unmeasured": 1}},
      "workers_total": {"n": 3, "cost_usd": 0.4, "unmeasured": 1}, "grade": {"points": 0, "letter": "A"}}


def test_batches_unmeasured_row_out_of_totals():
    assert report.batches_json(ROWS + [UM])["total"] == {
        "batches": 2, "lead_usd": 5.0, "workers_usd": 1.0, "lead_share": 0.75, "main_usd": 0.5, "rounds": 1,
        "unmeasured": 1}


def test_batches_text_unmeasured_row():
    lines = report.batches_text(ROWS + [UM]).splitlines()
    assert lines[1] == ("B2 shipped grade A (0) | lead $2.00 10 turns, wall 10.0 min, waits 0.0 min | "
                        "workers unmeasured (implementer 3 $0.40)")
    assert lines[2] == ("total: 2 batches, lead $5.00 (75% of lead + workers), workers $1.00, 1 unmeasured; "
                        "main $0.50 over 1 rounds")


def test_batches_legacy_zero_cost_row_unmeasured():
    r = {"row": "batch", "batch": "B3", "end": "shipped", "lead": {"cost_usd": 1.0},
         "workers_total": {"n": 4, "cost_usd": 0.0}}
    t = report.batches_json([r])["total"]
    assert t["workers_usd"] == 0.0 and t["lead_share"] == 0.0 and t["unmeasured"] == 1
    line = report.batches_text([r]).splitlines()[0]
    assert "| workers unmeasured" in line and "workers $0.00" not in line


def test_latest_row_per_batch():
    j = report.batches_json(ROWS)
    assert j["batches"] == [SHIPPED]
    assert j["main"] == [MAIN]
    assert j["total"] == {"batches": 1, "lead_usd": 3.0, "workers_usd": 1.0, "lead_share": 0.75,
                          "main_usd": 0.5, "rounds": 1, "unmeasured": 0}
    t = report.batches_text(ROWS)
    assert t.count("B1 ") == 1 and "B1 shipped" in t and "parked" not in t


def test_text_exact():
    assert report.batches_text(ROWS) == (
        "B1 shipped grade B (2) | lead $3.00 40 turns, wall 10.0 min, waits 5.0 min | workers $1.00 "
        "(implementer 2 $1.00) | lead by kind: wait $2.00\n"
        "total: 1 batches, lead $3.00 (75% of lead + workers), workers $1.00; main $0.50 over 1 rounds\n"
        "main B1: $0.50, 9 turns (wait $0.50)\n")
    assert report.batches_text([]) == "report: no batch rows\n"


def test_kinds_top_four_by_cost():
    kinds = {k: {"turns": 1, "cost_usd": c} for k, c in
             [("a", 1.0), ("b", 6.0), ("c", 3.0), ("d", 5.0), ("e", 2.0), ("f", 4.0)]}
    t = report.batches_text([{"row": "batch", "batch": "B2", "end": "shipped", "lead": {"kinds": kinds}}])
    assert "lead by kind: b $6.00, d $5.00, f $4.00, c $3.00" in t
    assert "a $1.00" not in t and "e $2.00" not in t


def test_missing_fields_print_zero():
    t = report.batches_text([{"row": "batch", "batch": "B3", "end": "parked"}])
    assert t.splitlines()[0].startswith("B3 parked grade ? (0) | lead $0.00 0 turns")
    assert "workers $0.00" in t
    j = report.batches_json([{"row": "batch", "batch": "B3"}])
    assert j["total"]["lead_share"] == 0.0


def test_cli_batches_json(tmp_path):
    sd = tmp_path / ".superlite"
    sd.mkdir()
    (sd / "batch-costs.jsonl").write_text("".join(json.dumps(r) + "\n" for r in ROWS), encoding="utf-8")
    cp = run(REPORT_BATCHES, "--batches", "--root", tmp_path, "--json", cwd=tmp_path)
    assert cp.returncode == 0, cp.both
    assert json.loads(cp.out) == report.batches_json(ROWS)
    cp = run(REPORT_BATCHES, "--batches", "--root", tmp_path, cwd=tmp_path)
    assert cp.returncode == 0 and cp.out == report.batches_text(ROWS)


# --- report_partial_forecast_1383 -----------------------------------------------------------------------------------
# #1383: the build report compares only the tasks its forecast covered, says so, and names the biggest cost miss.

def row(tid, minutes, cost, rework=0.0):
    return {"task": tid, "model": "sonnet", "duration_s": minutes * 60, "start_s": 0.0, "done_s": minutes * 60, "cost_usd": cost,
            "rework_cost": rework, "first_time_pass": True, "rework_dispatches": 0, "on_critical_path": False}


def collect(tmp_path, monkeypatch, ptasks, rows):
    sl = tmp_path / ".superlite"
    sl.mkdir()
    proj = {"v": 1, "saved": "2026-12-02T10:00:00", "plan_sha": None, "wall_min": 4.0, "critical_path": ["T1"], "critical_path_min": 4.0,
            "peak_width": 2, "sum_task_min": sum(t["pred_min"] for t in ptasks.values()), "cost_usd": 9.99, "agents": len(ptasks), "tasks": ptasks}
    (sl / "projection.json").write_text(json.dumps(proj), encoding="utf-8")
    monkeypatch.setattr(metrics, "task_records", lambda *a, **k: rows)
    monkeypatch.setattr(metrics, "agent_records", lambda *a, **k: [{} for _ in rows])
    monkeypatch.setattr(metrics, "coordinator_record", lambda *a, **k: None)
    return report.collect(None, sl)


def fc(pred_min, cost=None):
    return {"pred_min": pred_min, "model": "sonnet", **({"cost_usd": cost} if cost is not None else {})}


def test_partial_forecast_compares_covered_tasks_only(tmp_path, monkeypatch):
    c = collect(tmp_path, monkeypatch, {"T1": fc(2.0, 0.10), "T8": fc(4.0, 0.20)}, [row(f"T{i}", 3.0, 0.30) for i in range(1, 11)])
    assert c["coverage"] == {"covered": 2, "tasks": 10}
    assert "partial forecast: 2 of 10 tasks" in c["projection_note"]
    h = c["headline"]
    assert h["task_min"] == {"projected": 6.0, "actual": 6.0}
    assert h["cost_usd_agents"] == {"projected": 0.3, "actual": 0.6}
    assert h["wall_min"]["projected"] is None and h["agents"]["projected"] is None
    txt = report.render(c)
    assert "partial forecast: 2 of 10 tasks" in txt
    assert next(ln for ln in txt.splitlines() if ln.startswith("wall-clock")).rstrip().endswith("n/a")
    assert report.takeaway(c).startswith("partial forecast 2 of 10")
    s = report.summary(c, tmp_path / "r.md")
    assert "partial forecast: 2 of 10 tasks; wall-clock and agents not compared" in s and len(s.splitlines()) <= 10


def test_full_forecast_names_the_cost_miss(tmp_path, monkeypatch):
    c = collect(tmp_path, monkeypatch, {"T1": fc(1.0, 0.25), "T2": fc(2.0, 0.30)}, [row("T1", 3.0, 0.30), row("T2", 2.0, 0.90, rework=0.60)])
    assert c["coverage"] == {"covered": 2, "tasks": 2} and "partial" not in c["projection_note"]
    h = c["headline"]
    assert h["wall_min"]["projected"] == 4.0 and h["agents"]["projected"] == 2
    assert h["cost_usd_agents"] == {"projected": 0.55, "actual": 1.8}
    t2 = next(t for t in c["tasks"] if t["task"] == "T2")
    assert t2["pred_cost"] == 0.3 and t2["cost_delta"]["abs"] == 1.2
    assert "biggest miss T1; biggest cost miss T2 (+$1.20)" in report.takeaway(c)
    assert "biggest cost miss T2: predicted $0.30 actual $1.50 (+$1.20, +400%)" in report.summary(c, tmp_path / "r.md")


def test_old_projection_without_task_costs_keeps_its_total(tmp_path, monkeypatch):
    c = collect(tmp_path, monkeypatch, {"T1": fc(1.0)}, [row("T1", 1.0, 0.2)])
    assert c["headline"]["cost_usd_agents"]["projected"] == 9.99
    assert c["tasks"][0]["pred_cost"] is None and c["tasks"][0]["cost_delta"] == {"abs": None, "pct": None}


# --- review_brief_note_738 ------------------------------------------------------------------------------------------
# #738: the review brief a script writes carries the lead's standing note once.

def lead_review_brief_note(rw, with_note=True):
    (rw.sd / "briefs").mkdir(exist_ok=True)
    rows = ["# Lead", "x"] + ([backlog_brief.NOTE_HEAD, "    keep it public", "    no names"] if with_note else [])
    (rw.sd / "briefs" / "lead.md").write_text("\n".join(rows) + "\n\nother\n")


def go_review_brief_note(rw, *a):
    return fleet_cli.main(["spawn", "--for-review", "T3", "--plan", str(rw.plan), *a])


def test_review_brief_carries_standing_note(fleet_for_review_rw):
    lead_review_brief_note(fleet_for_review_rw)
    (fleet_for_review_rw.sd / "notes.txt").write_text("my note")
    assert go_review_brief_note(fleet_for_review_rw, "--note", str(fleet_for_review_rw.sd / "notes.txt")) == 0
    text = (fleet_for_review_rw.sd / "briefs" / "review-T3.md").read_text()
    assert text.count(backlog_brief.NOTE_HEAD) == 1 and "    keep it public\n    no names\n" in text
    assert text.index(backlog_brief.NOTE_HEAD) < text.index("## Coordinator notes")


def test_review_brief_note_without_coordinator_notes(fleet_for_review_rw):
    lead_review_brief_note(fleet_for_review_rw)
    assert go_review_brief_note(fleet_for_review_rw) == 0
    text = (fleet_for_review_rw.sd / "briefs" / "review-T3.md").read_text()
    assert text.count(backlog_brief.NOTE_HEAD) == 1 and "## Coordinator notes" not in text


def test_review_brief_without_note_unchanged(fleet_for_review_rw):
    assert go_review_brief_note(fleet_for_review_rw) == 0
    plain = (fleet_for_review_rw.sd / "briefs" / "review-T3.md").read_text()
    lead_review_brief_note(fleet_for_review_rw, with_note=False)
    assert go_review_brief_note(fleet_for_review_rw) == 0
    assert (fleet_for_review_rw.sd / "briefs" / "review-T3.md").read_text() == plain
    assert backlog_brief.NOTE_HEAD not in plain


# --- review_one_task_595 --------------------------------------------------------------------------------------------

ONE = "# Plan\n**Goal:** x.\n\n### T1 only · Complexity 2 · Est. context 30k\n**Owns:** src/a.py\n"
TWO_REVIEW_ONE_TASK = ONE + "\n### T2 other · Complexity 2 · Est. context 30k\n**Owns:** src/b.py\n"


def test_review_one_task_plan(tmp_path):
    p = tmp_path / "plan.md"
    p.write_text(ONE, encoding="utf-8")
    assert fleet_io.review_reasons(p, "T1") == ["only task"]


def test_review_two_task_plan_has_no_only_task(tmp_path):
    p = tmp_path / "plan.md"
    p.write_text(TWO_REVIEW_ONE_TASK, encoding="utf-8")
    assert fleet_io.review_reasons(p, "T1") == []


def test_commit_task_dispatch_prints_review_for_one_task_plan(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git_review_one_task(repo, "init", "-q")
    git_review_one_task(repo, "config", "user.name", "Test")
    git_review_one_task(repo, "config", "user.email", "test@example.com")
    git_review_one_task(repo, "config", "commit.gpgsign", "false")
    write(repo, "plan.md", ONE)
    write(repo, "README.md", "base\n")
    git_review_one_task(repo, "add", "-A")
    git_review_one_task(repo, "commit", "-q", "-m", "base")
    write(repo, "src/a.py", "x = 1\n")
    write(repo, ".superlite/fleet.json", json.dumps({"on": True, "workers": {}}))
    r = run_review_one_task("commit_task", "T1", "--plan", "plan.md", "--dispatch", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert any(ln.startswith("review: T1 (only task); run ") for ln in r.stdout.splitlines()), r.stdout


@pytest.mark.parametrize("config,want", [("default", None), ("pkg-selective", "review: T1 (Complexity 6); start one superlite:package-reviewer on T1")])
def test_commit_task_dispatch_fleet_off_prints_review_only_under_selective(tmp_path, config, want):
    from superlite.core import run_config
    repo = tmp_path / "repo"
    repo.mkdir()
    git_review_one_task(repo, "init", "-q")
    git_review_one_task(repo, "config", "user.name", "Test")
    git_review_one_task(repo, "config", "user.email", "test@example.com")
    git_review_one_task(repo, "config", "commit.gpgsign", "false")
    write(repo, "plan.md", TWO_REVIEW_ONE_TASK.replace("Complexity 2", "Complexity 6", 1))
    write(repo, "README.md", "base\n")
    git_review_one_task(repo, "add", "-A")
    git_review_one_task(repo, "commit", "-q", "-m", "base")
    write(repo, "src/a.py", "x = 1\n")
    run_config.write_active(repo / ".superlite", run_config.resolve(config))  # the run's snapshot: no machine layer read
    r = run_review_one_task("commit_task", "T1", "--plan", "plan.md", "--dispatch", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    reviews = [ln for ln in r.stdout.splitlines() if ln.startswith("review: ")]
    assert reviews == ([want] if want else []), r.stdout


def test_only_task_is_a_fallback_reason(tmp_path):
    p = tmp_path / "plan.md"
    p.write_text(ONE.replace("Complexity 2", "Complexity 6"), encoding="utf-8")
    assert fleet_io.review_reasons(p, "T1") == ["Complexity 6"]


# --- scoreboard -----------------------------------------------------------------------------------------------------

def row_scoreboard(n, lead=3.0, workers=1.0, turns=60, points=1, tasks=4, first=4, letter="A", end="shipped"):
    return {"row": "batch", "batch": f"B{n}", "end": end, "lead": {"cost_usd": lead, "turns": turns},
            "workers_total": {"cost_usd": workers},
            "grade": {"points": points, "tasks": tasks, "first_time_pass": first, "letter": letter}}


def rows30(**kw_now):
    return [row_scoreboard(i) for i in range(15)] + [row_scoreboard(i + 15, **kw_now) for i in range(15)]


def test_metrics_example():
    r = {"lead": {"cost_usd": 3.0, "turns": 60}, "workers_total": {"cost_usd": 1.0},
         "grade": {"points": 2, "tasks": 4, "first_time_pass": 3, "letter": "B"}}
    assert scoreboard.metrics(r) == {"lead_usd": 3.0, "total_usd": 4.0, "lead_turns": 60, "points": 2, "first_pass": 0.75}


def test_zero_tasks_first_pass_none():
    assert scoreboard.metrics(row_scoreboard(1, tasks=0, first=0))["first_pass"] is None
    rs = [row_scoreboard(i, tasks=0, first=0) for i in range(15)] + [row_scoreboard(i + 15, first=4) for i in range(15)]
    assert "first_pass" not in scoreboard.board(rs)["metrics"]
    assert scoreboard.board(rs)["flags"] == []


def test_malformed_row_skipped():
    rs = rows30()
    rs.insert(3, {"row": "batch", "batch": "BX", "end": "shipped"})
    assert scoreboard.board(rs)["now"] == 15 and scoreboard.board(rs)["baseline"] == 15


def test_latest_shipped_only():
    rs = [row_scoreboard(1, end="parked"), row_scoreboard(1), row_scoreboard(2, end="parked")]
    b = scoreboard.board(rs)
    assert b["now"] == 1 and b["baseline"] == 0


def test_empty():
    assert scoreboard.board([]) == {"enough": False, "window": 15, "now": 0, "baseline": 0, "metrics": {}, "flags": [], "outliers": []}


def test_not_enough():
    b = scoreboard.board([row_scoreboard(i) for i in range(20)])
    assert b["enough"] is False and b["flags"] == []


def test_cost_flag():
    rs = [row_scoreboard(i, lead=4.0) for i in range(15)] + [row_scoreboard(i + 15, lead=6.0) for i in range(15)]
    b = scoreboard.board(rs)
    assert b["flags"] == ["lead_usd +50% (4.00 -> 6.00)", "total_usd +40% (5.00 -> 7.00)"]
    assert b["enough"] is True


def test_cost_flag_only_lead():
    rs = [row_scoreboard(i, lead=4.0, workers=10) for i in range(15)] + [row_scoreboard(i + 15, lead=6.0, workers=8) for i in range(15)]
    assert scoreboard.board(rs)["flags"] == ["lead_usd +50% (4.00 -> 6.00)"]


def test_no_flag_within_30pct():
    rs = [row_scoreboard(i, lead=4.0, workers=10) for i in range(15)] + [row_scoreboard(i + 15, lead=5.0, workers=10) for i in range(15)]
    assert scoreboard.board(rs)["flags"] == []


def test_points_flag_abs():
    mk = lambda p: [row_scoreboard(i, points=1.0) for i in range(15)] + [row_scoreboard(i + 15, points=p) for i in range(15)]
    assert scoreboard.board(mk(3.5))["flags"] == ["points +2.5 (1.0 -> 3.5)"]
    assert scoreboard.board(mk(2.5))["flags"] == []


def test_first_pass_flag():
    rs = [row_scoreboard(i, tasks=10, first=9) for i in range(15)] + [row_scoreboard(i + 15, tasks=4, first=3) for i in range(15)]
    assert scoreboard.board(rs)["flags"] == ["first_pass -0.15 (0.90 -> 0.75)"]


def test_outlier_letter_d():
    rs = rows30()
    rs[20] = row_scoreboard(7, letter="D")
    assert "B7 grade D" in scoreboard.board(rs)["outliers"]


def test_outlier_cost():
    rs = [row_scoreboard(i, lead=3.0, workers=1.0) for i in range(15)] + [row_scoreboard(i + 15) for i in range(15)]
    rs[-1] = row_scoreboard(9, lead=10.0, workers=5.0)
    assert "B9 cost 15.00 (3x median 4.00)" in scoreboard.board(rs)["outliers"]


def seed(tmp_path, rows):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / ".superlite" / "batch-costs.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")


def test_cli_exit(tmp_path, capsys):
    seed(tmp_path, [row_scoreboard(i, lead=4.0) for i in range(15)] + [row_scoreboard(i + 15, lead=6.0) for i in range(15)])
    assert scoreboard.main(["--root", str(tmp_path)]) == 1
    assert "FLAG lead_usd +50% (4.00 -> 6.00)" in capsys.readouterr().out
    assert scoreboard.main(["--root", str(tmp_path), "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["flags"]
    seed2 = tmp_path / "b"
    seed2.mkdir()
    seed(seed2, rows30())
    assert scoreboard.main(["--root", str(seed2)]) == 0


def test_unknown_root_exit_0(tmp_path, capsys):
    assert scoreboard.main(["--root", str(tmp_path)]) == 0
    assert capsys.readouterr().out.strip() == "scoreboard: no batch rows"


def test_outside_git_repository_no_traceback(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert scoreboard.main([]) == 2
    assert scoreboard.main(["--root", ""]) == 2
    assert "not in a git repository" in capsys.readouterr().err


# --- scoreboard_unmeasured_1216 -------------------------------------------------------------------------------------

LEGACY = {"n": 8, "cost_usd": 0.0}


def row_scoreboard_unmeasured(n, lead=3.0, wt=None):
    return {"row": "batch", "batch": f"B{n}", "end": "shipped", "lead": {"cost_usd": lead, "turns": 60},
            "workers_total": wt if wt is not None else {"n": 2, "cost_usd": 1.0, "unmeasured": 0},
            "grade": {"points": 1, "tasks": 4, "first_time_pass": 4, "letter": "A"}}


def transcript(p):
    e = {"type": "assistant", "isSidechain": True,
         "message": {"id": "m1", "model": "claude-sonnet-4-5",
                     "usage": {"input_tokens": 4, "cache_read_input_tokens": 1000, "cache_creation_input_tokens": 200, "output_tokens": 50}}}
    p.write_text(json.dumps(e) + "\n", encoding="utf-8")


def stops(sd, items):
    lines = [{"ev": "stop", "t": i + 1, "agent_id": wid, "type": "fleet:superlite:implementer", "transcript": path}
             for i, (wid, path) in enumerate(items)]
    (sd / "metrics.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")


def fleet(sd, ws):
    sd.mkdir(exist_ok=True)
    (sd / "fleet.json").write_text(json.dumps({"workers": {w: {"role": r} for w, r in ws.items()}}), encoding="utf-8")


def test_workers_unmeasured_examples():
    f = scoreboard.workers_unmeasured
    assert f({"workers_total": {"n": 3, "cost_usd": 1.0, "unmeasured": 1}}) is True
    assert f({"workers_total": {"n": 2}}) is True
    assert f({"workers_total": {"n": 2, "cost_usd": 1.0, "unmeasured": 0}}) is False
    assert f({"lead": {"cost_usd": 1.0}}) is False
    assert f({"workers_total": {"n": 0, "cost_usd": 0.0}}) is False
    assert f({"workers_total": {"n": 2, "cost_usd": 0.0}}) is True
    assert f({"workers_total": "x"}) is False


def test_metrics_unmeasured_count_has_no_total():
    m = scoreboard.metrics({"lead": {"cost_usd": 3.0, "turns": 60}, "workers_total": {"n": 3, "cost_usd": 1.0, "unmeasured": 1}})
    assert m == {"lead_usd": 3.0, "total_usd": None, "lead_turns": 60.0, "points": None, "first_pass": None}
    assert scoreboard.metrics({"lead": {"cost_usd": 3.0}, "workers_total": {"n": 15, "cost_usd": 0.0}})["total_usd"] is None


def test_metrics_legacy_zero_or_missing_cost():
    assert scoreboard.metrics({"lead": {"cost_usd": 3.0}, "workers_total": {"n": 15}})["total_usd"] is None
    assert scoreboard.metrics({"lead": {"cost_usd": 3.0}, "workers_total": {"n": 0, "cost_usd": 0.0}})["total_usd"] == 3.0
    assert scoreboard.metrics({"lead": {"cost_usd": 3.0}, "workers_total": {"cost_usd": 1.0}})["total_usd"] == 4.0
    assert scoreboard.metrics({"lead": {"cost_usd": 3.0}, "workers_total": {"n": 2, "cost_usd": 1.0, "unmeasured": 0}})["total_usd"] == 4.0


def _rows46():
    return ([row_scoreboard_unmeasured(i, wt=LEGACY) for i in range(16)] + [row_scoreboard_unmeasured(i + 16) for i in range(15)]
            + [row_scoreboard_unmeasured(i + 31, wt={"n": 2, "cost_usd": 2.0, "unmeasured": 0}) for i in range(15)])


def test_board_baseline_median_skips_unmeasured():
    b = scoreboard.board(_rows46())
    assert b["metrics"]["total_usd"] == {"base": 4.0, "now": 5.0}
    assert b["metrics"]["lead_usd"] == {"base": 3.0, "now": 3.0}
    assert b["baseline"] == 31
    assert not [f for f in b["flags"] if f.startswith("total_usd")]


def test_outlier_skips_unmeasured_row():
    rows = [row_scoreboard_unmeasured(i) for i in range(15)] + [row_scoreboard_unmeasured(i + 15) for i in range(14)]
    rows.append(row_scoreboard_unmeasured(99, lead=20.0, wt={"n": 3, "cost_usd": 1.0, "unmeasured": 1}))
    b = scoreboard.board(rows)
    assert not [o for o in b["outliers"] if o.startswith("B99 cost")]
    assert b["metrics"]["lead_usd"]["now"] == 3.0


def test_cli_header_names_unmeasured(tmp_path, capsys):
    p = tmp_path / ".superlite" / "batch-costs.jsonl"
    p.parent.mkdir()
    p.write_text("".join(json.dumps(r) + "\n" for r in _rows46()), encoding="utf-8")
    assert scoreboard.main(["--root", str(tmp_path)]) == 0
    assert capsys.readouterr().out.splitlines()[0] == "scoreboard: 15 now, 31 baseline, window 15, 16 unmeasured"
    p.write_text("".join(json.dumps(row_scoreboard_unmeasured(i)) + "\n" for i in range(46)), encoding="utf-8")
    assert scoreboard.main(["--root", str(tmp_path)]) == 0
    assert capsys.readouterr().out.splitlines()[0] == "scoreboard: 15 now, 31 baseline, window 15"


def test_workers_counts_missing_and_unreadable_transcripts(tmp_path):
    sd = tmp_path / "sd"
    fleet(sd, {"W1": "implementer", "W2": "implementer", "W3": "fixer", "W4": "implementer"})
    t1 = tmp_path / "w1.jsonl"
    transcript(t1)
    stops(sd, [("W1", str(t1)), ("W2", str(tmp_path / "gone.jsonl")), ("W4", str(tmp_path))])
    w = batch_grade.workers(sd)
    assert w["implementer"]["n"] == 3 and w["implementer"]["unmeasured"] == 2
    assert w["implementer"]["tokens"]["cache_read"] == 1000 and w["implementer"]["cost_usd"] > 0
    assert w["fixer"]["n"] == 1 and w["fixer"]["unmeasured"] == 1 and w["fixer"]["cost_usd"] == 0.0


def test_workers_session_usage_error_is_unmeasured(tmp_path, monkeypatch):
    sd = tmp_path / "sd"
    fleet(sd, {"W1": "implementer"})
    t1 = tmp_path / "w1.jsonl"
    transcript(t1)
    stops(sd, [("W1", str(t1))])

    def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(batch_grade.metrics, "session_usage", boom)
    w = batch_grade.workers(sd)
    assert w["implementer"]["n"] == 1 and w["implementer"]["unmeasured"] == 1 and w["implementer"]["cost_usd"] == 0.0


def test_workers_empty_transcript_is_measured(tmp_path):
    sd = tmp_path / "sd"
    fleet(sd, {"W1": "implementer"})
    t1 = tmp_path / "w1.jsonl"
    t1.write_text("", encoding="utf-8")
    stops(sd, [("W1", str(t1))])
    w = batch_grade.workers(sd)
    assert w["implementer"]["unmeasured"] == 0 and w["implementer"]["cost_usd"] == 0.0
    assert batch_grade._readable(str(tmp_path / "nope")) is False
    assert batch_grade._readable(str(tmp_path)) is False


def test_build_row_sums_unmeasured(bc, tmp_path):
    root = _root(tmp_path)
    d = root / ".superlite" / "backlog"
    d.mkdir(parents=True)
    snap = {"workers": {"implementer": {"n": 2, "tokens": dict(TOK0), "cost_usd": 0.4, "unmeasured": 1},
                        "fixer": {"n": 1, "tokens": dict(TOK0), "cost_usd": 0.0, "unmeasured": 1}}, "tests": {}, "quality": {}}
    (d / "B1.snapshot.json").write_text(json.dumps(snap))
    r = bc.build_row(root, {"id": "B1", "lead": "W3", "worktree": str(tmp_path / "gone")}, "shipped")
    wt = r["workers_total"]
    assert wt["unmeasured"] == 2 and wt["n"] == 3 and wt["cost_usd"] == 0.4
    assert scoreboard.metrics(r)["total_usd"] is None
    del snap["workers"]["implementer"]["unmeasured"], snap["workers"]["fixer"]["unmeasured"]
    (d / "B2.snapshot.json").write_text(json.dumps(snap))
    r = bc.build_row(root, {"id": "B2", "lead": "W3", "worktree": str(tmp_path / "gone")}, "shipped")
    assert r["workers_total"]["unmeasured"] == 0


# --- shipped_records_1369 -------------------------------------------------------------------------------------------
# #1369: shipped lines report jira failures and drop done worktree-removal steps.

def gone_wt(tmp_path):
    return tmp_path / ".claude" / "worktrees" / "superlite-b1"


def test_removes_worktree_matches_gone_worktree(tmp_path):
    wt = gone_wt(tmp_path)
    steps = [
        f"main runs this: git worktree remove --force {wt}",
        f"main runs this: `git -C {tmp_path} worktree remove {wt}`",
        f"main runs this: rm -rf {wt}",
        f"main runs this: rm -rf {wt} && rm -rf {wt}/.build",
        "main runs this: git worktree remove .claude/worktrees/superlite-b1",
    ]
    for s in steps:
        assert backlog_run.removes_worktree(s, str(wt), str(tmp_path)) is True, s


def test_removes_worktree_matches_home_relative_target(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    wt = gone_wt(tmp_path)
    s = "main runs this: git worktree remove ~/.claude/worktrees/superlite-b1"
    assert backlog_run.removes_worktree(s, str(wt), str(tmp_path / "elsewhere")) is True


def test_removes_worktree_keeps_other_steps(tmp_path):
    wt = gone_wt(tmp_path)
    other = tmp_path / "keep"; other.mkdir()
    steps = [
        f"main runs this: git worktree remove {wt} && git push origin x",
        f"main runs this: rm -rf {wt}-2",
        "main runs this: remove the stopgap machine file (by hand)",
        f"main runs this: rm -rf {wt} {other}",
        f"main runs this: rm -rf {wt}/*",
        "main runs this: git worktree remove '<unclosed",
        "Max runs this: set the GH secret",
        f"Max runs this: rm -rf {wt}",
    ]
    for s in steps:
        assert backlog_run.removes_worktree(s, str(wt), str(tmp_path)) is False, s


def test_removes_worktree_needs_gone_worktree(tmp_path):
    wt = gone_wt(tmp_path); wt.mkdir(parents=True)
    assert backlog_run.removes_worktree(f"main runs this: git worktree remove {wt}", str(wt), str(tmp_path)) is False


def merged_shipped_records(bk, undone, exists=False, **kw):
    wt = running(bk, merged=True, undone=undone, **kw)
    if not exists:
        for f in sorted(wt.rglob("*"), reverse=True):
            f.rmdir() if f.is_dir() else f.unlink()
        wt.rmdir()
    bk.stops["W1"] = {"t": 2000, "last": "Status: DONE"}
    return wt


def steps_for(bk):
    wt = bk.root / ".claude" / "worktrees" / "superlite-b1-t"
    return f"main runs this: git worktree remove {wt}", "main runs this: gh secret set X"


def shipped_line(out):
    return [x for x in out.splitlines() if x.startswith("B1 shipped")][0]


def left(out):
    return [x for x in out.splitlines() if x.startswith("B1 left undone:")]


def test_shipped_drops_done_worktree_step(bk, capsys):
    rm, other = steps_for(bk)
    merged_shipped_records(bk, [rm, other])
    out = run_followup_route(capsys, "wait")[1]
    assert shipped_line(out).endswith("undone=1")
    assert left(out) == [f"B1 left undone: {other}"]
    assert "worktree remove" not in out
    assert get(bk, "B1")["undone"] == [other]


def test_shipped_drops_only_worktree_step(bk, capsys):
    rm, _ = steps_for(bk)
    merged_shipped_records(bk, [rm])
    out = run_followup_route(capsys, "wait")[1]
    assert "undone=" not in shipped_line(out)
    assert left(out) == []
    assert get(bk, "B1")["undone"] == []


def test_shipped_keeps_step_while_worktree_exists(bk, capsys):
    rm, other = steps_for(bk)
    merged_shipped_records(bk, [rm, other], exists=True)
    out = run_followup_route(capsys, "wait")[1]
    assert shipped_line(out).endswith("undone=2")
    assert left(out) == [f"B1 left undone: {rm}", f"B1 left undone: {other}"]
    assert get(bk, "B1")["undone"] == [rm, other]


def test_shipped_prints_jira_failed(bk, capsys):
    merged_shipped_records(bk, [], exists=True, open_issues=["PIX-2"], jira_failed=["jira PIX-2: transition failed: boom"])
    lines = run_followup_route(capsys, "wait")[1].splitlines()
    i = lines.index("B1 OPEN PIX-2")
    assert lines[i + 1] == "B1 jira PIX-2: transition failed: boom"


def test_shipped_prints_jira_failed_without_open_issues(bk, capsys):
    merged_shipped_records(bk, [], exists=True, open_issues=[], jira_failed=["jira PIX-3: no step failed, but it is not Done"])
    assert "B1 jira PIX-3: no step failed, but it is not Done" in run_followup_route(capsys, "wait")[1].splitlines()


def test_removes_worktree_keeps_steps_with_more_work(tmp_path):
    wt = gone_wt(tmp_path)
    steps = [
        f"main runs this: git worktree remove {wt} then push the tag",
        f"main runs this: rm -rf {wt} and restart the daemon",
        f"main runs this: git worktree remove {wt} | tee log",
        f"main runs this: rm -rf {wt} & git push origin x",
        f"main runs this: git worktree remove {wt}\ngit push origin x",
        f"main runs this: rm -rf {wt} $HOME/.cache/superlite",
    ]
    for s in steps:
        assert backlog_run.removes_worktree(s, str(wt), str(tmp_path)) is False, s


def test_shipped_drop_renumbers_filed_undone_marks(bk, capsys):
    rm, other = steps_for(bk)
    merged_shipped_records(bk, [rm, other], filed={"d1": "#1", "d2": "#2", "f1": "#3"})
    run_followup_route(capsys, "wait")
    assert get(bk, "B1")["filed"] == {"d1": "#2", "f1": "#3"}


def test_removes_worktree_keeps_brace_targets(tmp_path):
    wt = gone_wt(tmp_path)
    (tmp_path / "x").mkdir(); (tmp_path / "x" / "a").mkdir()
    s = f"main runs this: rm -rf {wt} {tmp_path}/x/{{a,b}}"
    assert backlog_run.removes_worktree(s, str(wt), str(tmp_path)) is False


# --- standing_note_unquoted_1264 ------------------------------------------------------------------------------------
# The standing note is never a #1015 refusal, wherever a brief, the packet or the Global constraints carry it (#1264).

@pytest.fixture
def r(tmp_path, monkeypatch):
    tmp = tmp_path.resolve(); home = tmp / "home"; home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(fleet_roles, "SKILLS", tmp / "plug" / "skills")
    proj = tmp / "proj"; sd = proj / ".superlite"; sd.mkdir(parents=True)
    other = home / "github" / "other"; (other / "src").mkdir(parents=True)
    (other / "src" / "a.py").write_text("a\n"); (other / "src" / "b.py").write_text("b\n")
    (home / ".local" / "share").mkdir(parents=True)
    return types.SimpleNamespace(home=home, proj=proj, sd=sd, other=other)


def note(r, *body):
    (r.sd / "briefs").mkdir(exist_ok=True)
    (r.sd / "briefs" / "lead.md").write_text("# Lead brief\n" + backlog_brief.NOTE_HEAD + "\n" + "".join(f"    {b}\n" for b in body) + "Rulings from shipped batches: none\n")


def lock(r):
    return f"Lock: {r.other}/src/a.py before the suite"


def test_note_in_global_constraints_without_header_is_text(r):
    note(r, lock(r))
    assert fleet_io.brief_outside(f"# Brief\n\n## Global constraints\n\n- {lock(r)}\n", r.proj, r.sd) == []


def test_reindented_listed_and_quoted_copies_are_text(r):
    note(r, lock(r))
    for prefix in ["", "  ", "\t", "- ", "  * ", "> ", "> - ", "+ "]:
        assert fleet_io.brief_outside(f"{prefix}{lock(r)}  \n", r.proj, r.sd) == []


def test_header_with_reindented_body_is_text(r):
    note(r, lock(r), f"Also see {r.other}/src/b.py")
    text = f"{backlog_brief.NOTE_HEAD}\n  {lock(r)}\n  Also see {r.other}/src/b.py\n"
    assert fleet_io.brief_outside(text, r.proj, r.sd) == []


def test_other_lines_naming_the_note_path_are_still_refused(r):
    note(r, lock(r))
    assert fleet_io.brief_outside(f"- {lock(r)}\nRead {r.other}/src/a.py\n", r.proj, r.sd) == [f"{r.other}/src/a.py"]
    assert fleet_io.brief_outside(f"- {lock(r)} and edit it\n", r.proj, r.sd) == [f"{r.other}/src/a.py"]


def test_no_lead_brief_keeps_todays_check(r):
    assert fleet_io.brief_outside(f"- {lock(r)}\n", r.proj, r.sd) == [f"{r.other}/src/a.py"]


def test_unquoted_blanks_matching_lines_and_keeps_line_count(r):
    note(r, "Lock: /o/l.lock first", "")
    assert findings.unquoted("x\n- Lock: /o/l.lock first\n\ny", r.sd) == "x\n\n\ny"
    assert findings.unquoted("x\n- Lock: /o/l.lock first\ny") == "x\n- Lock: /o/l.lock first\ny"
    assert findings.unquoted(f"- {backlog_brief.NOTE_HEAD}", r.sd) == ""


def test_packet_with_plan_constraints_passes_the_note(r):
    note(r, lock(r))
    plan = r.proj / "docs" / "plans" / "p.md"; plan.parent.mkdir(parents=True)
    head = "# P\n\n**Goal:** g\n\n## Global constraints\n\n"
    tail = "\n### T1 x\n**Owns:** a.py\n"
    plan.write_text(head + f"- {lock(r)}\n" + tail)
    packet = r.sd / "review-packet.md"; packet.write_text("# Review packet\n")
    assert fleet_io.brief_refusal(r.sd, packet, "final-reviewer", plan=plan) is None
    plan.write_text(head + f"- {lock(r)}\n- Read {r.other}/src/b.py\n" + tail)
    got = fleet_io.brief_refusal(r.sd, packet, "final-reviewer", plan=plan)
    assert isinstance(got, str) and "src/b.py" in got
    assert lock(r) in fleet_cli.with_constraints("# Review packet\n", plan)


def test_header_block_with_another_body_stays_blank(r):
    note(r, lock(r))
    older = f"{backlog_brief.NOTE_HEAD}\n    Read {r.other}/src/b.py first\n"
    assert fleet_io.brief_outside(older, r.proj, r.sd) == []
    longer = f"{backlog_brief.NOTE_HEAD}\n    {lock(r)}\n    Read {r.other}/src/b.py first\n"
    assert fleet_io.brief_outside(longer, r.proj, r.sd) == []


@pytest.mark.parametrize("mark,opening,closing", [("```", "```python", "```"), ("~~~", "~~~sh", "~~~"), ("```python", "```python", "```")])
def test_note_code_block_leaves_a_briefs_fences_alone(r, mark, opening, closing):
    note(r, mark, "make lock")
    text = f"{opening}\nls\n{closing}\nRead {r.other}/src/b.py\n"
    assert fleet_io.brief_outside(text, r.proj, r.sd) == [f"{r.other}/src/b.py"]


def test_undecodable_lead_brief_is_no_note(r):
    (r.sd / "briefs").mkdir()
    (r.sd / "briefs" / "lead.md").write_bytes(b"\xff\xfe\n")
    assert findings.standing_note(r.sd) == []
    assert fleet_io.brief_outside(f"Read {r.other}/src/b.py\n", r.proj, r.sd) == [f"{r.other}/src/b.py"]
