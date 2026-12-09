"""Ledger and transcript collector: nodes, parents, retries, comm sizes and transcript calls of one run folder."""
import json
import shutil
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "subagent-driven-development" / "scripts"))

import bench_ledger  # noqa: E402
from bench_record import Call, Usage  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures" / "ledger_run"


class Run:
    """A run folder under tmp_path with the fixture transcripts copied beside it."""

    def __init__(self, base: Path):
        self.base = base
        self.run = base / "run"
        self.run.mkdir()
        self.tr = base / "tr"
        shutil.copytree(FIX, self.tr)
        self.workers: dict = {}

    def worker(self, wid: str, **kw) -> None:
        self.workers[wid] = {"role": "implementer", "model": "m-" + wid, "state": "stopped", **kw}

    def save(self, folder: Path | None = None, workers: dict | None = None) -> None:
        d = folder or self.run
        d.mkdir(parents=True, exist_ok=True)
        (d / "fleet.json").write_text(json.dumps({"workers": self.workers if workers is None else workers}))

    def stop(self, wid: str, transcript: str, t: int = 1000, folder: Path | None = None) -> None:
        d = folder or self.run
        with (d / "metrics.jsonl").open("a") as f:
            f.write(json.dumps({"ev": "stop", "t": t, "agent_id": wid, "transcript": transcript}) + "\n")

    def report(self, wid: str, label: str, status: str, text: str = "", folder: Path | None = None) -> None:
        d = (folder or self.run) / "fleet" / "reports"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{label}.md").write_text(text)
        (d / f"{label}.json").write_text(json.dumps({"id": wid, "label": label, "status": status, "report": str(d / f"{label}.md")}))


@pytest.fixture
def r(tmp_path):
    return Run(tmp_path)


def _by_id(nodes):
    return {n.id: n for n in nodes}


def test_stop_records_name_transcripts(r):
    r.worker("W1")
    r.worker("W2")
    r.save()
    r.stop("W1", str(r.tr / "w1.jsonl"))
    r.stop("W2", str(r.tr / "w2.jsonl"))
    nodes, calls = bench_ledger.collect_run(r.run)
    ids = _by_id(nodes)
    assert calls["wm1"].node == "W1" and calls["wm2"].node == "W2"
    assert calls["wm2"].usage == Usage(4, 10, 0, 20, 23, None)
    assert ids["W1"].launch == "fleet" and ids["W2"].model == "m-W2"


def test_worker_session(r):
    r.worker("W1", launch="x")
    r.save()
    r.stop("W1", str(r.tr / "w1.jsonl"))
    nodes, calls = bench_ledger.collect_run(r.run)
    ids = _by_id(nodes)
    assert set(ids) == {"W1", "tuW"}
    assert ids["tuW"].parent == "W1" and ids["tuW"].depth == ids["W1"].depth + 1
    assert (ids["W1"].launch, ids["W1"].role, ids["W1"].model) == ("fleet", "implementer", "m-W1")
    assert calls["wm1"] == Call("W1", 0, calls["wm1"].usage) and calls["am1"].node == "tuW"
    assert "w1" not in ids


def test_headless_session_root_added(r):
    r.save(workers={})
    r.stop("agent-h1", str(r.tr / "head" / "subagents" / "agent-h1.jsonl"))
    nodes, calls = bench_ledger.collect_run(r.run)
    ids = _by_id(nodes)
    assert set(ids) == {"head", "tuH"}
    assert ids["tuH"].parent == "head" and ids["head"].depth == 0
    assert calls["hm1"].node == "head" and calls["hm2"].node == "tuH"


def test_session_read_once(r):
    r.worker("W1")
    r.save()
    r.stop("W1", str(r.tr / "w1.jsonl"), t=1)
    r.stop("W1", str(r.tr / "w1.jsonl"), t=2)
    r.stop("a1", str(r.tr / "w1" / "subagents" / "agent-a1.jsonl"), t=3)
    nodes, _ = bench_ledger.collect_run(r.run)
    assert sorted(n.id for n in nodes) == ["W1", "tuW"]


def test_missing_transcript_null(r):
    r.worker("W1")
    r.save()
    r.stop("W1", str(r.tr / "gone.jsonl"))
    nodes, calls = bench_ledger.collect_run(r.run)
    assert [n.id for n in nodes] == ["W1"] and calls == {}


def test_lead_link_via_lead_sd(r):
    lsd = r.base / "lead_sd"
    r.worker("L1", role="lead", lead_sd=str(lsd))
    r.save()
    w = {"W1": {"role": "implementer", "model": "mw", "state": "stopped"}}
    r.save(lsd, workers=w)
    r.stop("L1", str(r.tr / "lead.jsonl"))
    r.stop("W1", str(r.tr / "w1.jsonl"), folder=lsd)
    nodes, calls = bench_ledger.collect_run(r.run)
    ids = _by_id(nodes)
    assert ids["L1"].launch == "lead" and ids["L1"].parent is None
    assert ids["L1/W1"].parent == "L1" and ids["L1/W1"].depth == ids["L1"].depth + 1
    assert ids["tuW"].depth == ids["L1/W1"].depth + 1 and ids["tuW"].parent == "L1/W1"
    assert calls["lm1"].node == "L1"


def test_retry_kinds(r):
    r.worker("W1", sent=10)
    r.worker("W2", sent=20, task="FR2")
    r.worker("W3", sent=30, brief=str(r.base / "b3.md"))
    (r.base / "b3.md").write_text("- F9 a.py:1 - p - f (tier 1, from T1, repeat of F2)")
    r.save()
    ids = _by_id(bench_ledger.collect_run(r.run)[0])
    assert (ids["W1"].retry_of, ids["W1"].retry_kind) == (None, None)
    assert (ids["W2"].retry_of, ids["W2"].retry_kind) == ("W1", "rework")
    assert (ids["W3"].retry_of, ids["W3"].retry_kind) == ("W2", "rerun")


def test_handoff_chars(r):
    (r.base / "b.md").write_text("x" * 1200)
    r.worker("W1", brief=str(r.base / "b.md"))
    r.worker("W2")
    r.save()
    ids = _by_id(bench_ledger.collect_run(r.run)[0])
    assert ids["W1"].handoff_in_chars == 1200 and ids["W2"].handoff_in_chars is None


def test_reply_chars(r):
    r.worker("W1")
    r.save()
    r.report("W1", "T1", "DONE", "y" * 300)
    ids = _by_id(bench_ledger.collect_run(r.run)[0])
    assert ids["W1"].reply_chars == 300 and ids["W1"].status == "done"


def test_dead_worker_crashed(r):
    r.worker("W1", dead=True)
    r.worker("W2", state="stopped")
    r.save()
    ids = _by_id(bench_ledger.collect_run(r.run)[0])
    assert ids["W1"].status == "crashed" and ids["W2"].status == "stopped"


def test_process_fields_null(r):
    r.worker("W1", sent=5, collected=9)
    r.save()
    r.stop("W1", str(r.tr / "w1.jsonl"), t=8)
    n = bench_ledger.collect_run(r.run)[0][0]
    assert (n.method, n.cpu_s, n.peak_mem_bytes) == (None, None, None)
    assert (n.sent, n.stopped, n.collected) == (5, 8, 9)


def test_transcript_paths(r):
    r.worker("L1", role="lead", lead_sd=str(r.base / "lsd"))
    r.worker("W0")
    r.save()
    r.save(r.base / "lsd", workers={"W1": {"role": "implementer"}})
    r.stop("L1", str(r.tr / "lead.jsonl"))
    r.stop("W1", str(r.tr / "w1.jsonl"), folder=r.base / "lsd")
    r.stop("a1", str(r.tr / "w1" / "subagents" / "agent-a1.jsonl"))
    got = bench_ledger.transcript_paths(r.run)
    assert got["L1"] == r.tr / "lead.jsonl" and got["L1/W1"] == r.tr / "w1.jsonl"
    assert got["tuW"] == r.tr / "w1" / "subagents" / "agent-a1.jsonl"
    assert "W0" not in got


def test_lead_and_worker_same_wid(r):
    lsd = r.base / "lsd"
    r.worker("W1", role="lead", lead_sd=str(lsd))
    r.save()
    r.save(lsd, workers={"W1": {"role": "implementer", "model": "mw", "state": "stopped"}})
    r.stop("W1", str(r.tr / "lead.jsonl"))
    r.stop("W1", str(r.tr / "w1.jsonl"), folder=lsd)
    r.report("W1", "Lead", "DONE", "a" * 10)
    r.report("W1", "Work", "DONE", "b" * 20, folder=lsd)
    nodes, calls = bench_ledger.collect_run(r.run)
    ids = _by_id(nodes)
    assert sorted(n.id for n in nodes) == ["W1", "W1/W1", "tuW"]
    assert (ids["W1"].depth, ids["W1"].parent) == (1, None)
    assert (ids["W1/W1"].depth, ids["W1/W1"].parent) == (2, "W1")
    assert ids["W1"].reply_chars == 10 and ids["W1/W1"].reply_chars == 20
    assert calls["lm1"].node == "W1" and calls["wm1"].node == "W1/W1" and calls["am1"].node == "tuW"
    assert ids["tuW"].parent == "W1/W1" and ids["tuW"].depth == 3
    assert bench_ledger.transcript_paths(r.run) == {"W1": r.tr / "lead.jsonl", "W1/W1": r.tr / "w1.jsonl"}


def test_times_are_epoch_ms(r):
    # writers: fleet_io.now_ms() (fleet_io.py:140) for sent/collected; hooks/capture-worker-stop:51 for stop "t"
    sent = 1_780_000_000_000
    r.worker("W1", sent=sent, collected=sent + 5)
    r.save()
    r.stop("W1", str(r.tr / "w1.jsonl"), t=sent + 37_000)
    nodes, _ = bench_ledger.collect_run(r.run)
    n = _by_id(nodes)["W1"]
    assert n.sent > 10**12 and n.stopped > 10**12 and n.collected > 10**12
    assert n.stopped - n.sent == 37_000


def _archive(run: Path, name: str, worktree: Path, wid: str, transcript: str, t: int, leftovers: bool = False) -> None:
    """An ended run's archive in the layout of `orchestrator.end`: `runs/<name>/{run.json,metrics.jsonl}`, older files in `leftovers/`."""
    dest = run / "runs" / name
    (dest / "leftovers" if leftovers else dest).mkdir(parents=True, exist_ok=True)
    (dest / "run.json").write_text(json.dumps({"id": name, "worktree": str(worktree)}))
    rec = {"ev": "stop", "t": t, "agent_id": wid, "transcript": transcript}
    (dest / ("leftovers" if leftovers else "") / "metrics.jsonl").write_text(json.dumps(rec) + "\n")


def test_stops_read_archived_lead_run(r):
    wt = r.base / "wt"
    lsd = wt / ".superlite"
    r.worker("L1", role="lead", lead_sd=str(lsd))
    r.save()
    r.save(lsd, workers={"W1": {"role": "implementer", "model": "mw", "state": "stopped"}})
    r.stop("L1", str(r.tr / "lead.jsonl"))
    _archive(r.run, "20260101-x", wt, "W1", str(r.tr / "w1.jsonl"), 2000)
    _archive(r.run, "20260101-other", r.base / "elsewhere", "W9", str(r.tr / "w2.jsonl"), 2000)
    nodes, calls = bench_ledger.collect_run(r.run)
    ids = _by_id(nodes)
    assert bench_ledger.transcript_paths(r.run) == {"L1": r.tr / "lead.jsonl", "L1/W1": r.tr / "w1.jsonl"}
    assert ids["L1/W1"].stopped == 2000 and calls["wm1"].node == "L1/W1" and calls["wm1"].usage is not None
    assert "L1/W9" not in ids


def test_stops_read_archived_leftovers(r):
    wt = r.base / "wt"
    lsd = wt / ".superlite"
    r.worker("L1", role="lead", lead_sd=str(lsd))
    r.save()
    r.save(lsd, workers={"W1": {"role": "implementer"}})
    _archive(r.run, "20260101-x", wt, "W1", str(r.tr / "w1.jsonl"), 2000, leftovers=True)
    assert bench_ledger.transcript_paths(r.run) == {"L1/W1": r.tr / "w1.jsonl"}


def test_stop_in_live_and_archive_counted_once(r):
    wt = r.base / "wt"
    lsd = wt / ".superlite"
    r.worker("L1", role="lead", lead_sd=str(lsd))
    r.save()
    r.save(lsd, workers={"W1": {"role": "implementer"}})
    r.stop("W1", str(r.tr / "w1.jsonl"), t=2000, folder=lsd)
    _archive(r.run, "20260101-x", wt, "W1", str(r.tr / "w1.jsonl"), 2000)
    folders = bench_ledger._folders(r.run)
    assert [e["_key"] for e in bench_ledger._stops(folders)] == ["L1/W1"]


def _fleet_stop(wid: str, transcript: str, t: int) -> dict:
    """A stop record as hooks/capture-worker-stop writes it for a fleet worker."""
    return {"ev": "stop", "t": t, "agent_id": wid, "type": "fleet:superlite:implementer", "transcript": transcript}


def _ended(r) -> tuple[Path, Path]:
    """A root run that worked in a worktree it made, then ran `orchestrator end` and `fleet off`: the stop records sit in
    the main checkout's `runs/<id>` archive whose `run.json` names the worktree, the reports stay in the worktree and no
    `fleet.json` is left. Returns (main checkout's run folder, worktree's run folder)."""
    msd = r.base / "main" / ".superlite"
    wt = r.base / "main" / ".claude" / "worktrees" / "superlite-textkit"
    wsd = wt / ".superlite"
    dest = msd / "runs" / "20261209-224525-superlite-textkit"
    dest.mkdir(parents=True)
    (dest / "run.json").write_text(json.dumps({"id": dest.name, "worktree": str(wt)}))
    stops = [_fleet_stop("W2", str(r.tr / "w2.jsonl"), 3000), _fleet_stop("W4", str(r.tr / "gone.jsonl"), 4000),
             _fleet_stop("W7", str(r.tr / "gone.jsonl"), 5000),
             {"ev": "stop", "t": 6000, "agent_id": "a1", "type": "general-purpose",
              "transcript": str(r.tr / "w1" / "subagents" / "agent-a1.jsonl")}]
    (dest / "metrics.jsonl").write_text("".join(json.dumps(s) + "\n" for s in stops))
    reports = wsd / "fleet" / "reports"
    reports.mkdir(parents=True)
    for label, wid, role, status in (("T2", "W2", "implementer", "DONE"), ("review-section-slugify", "W4", "package-reviewer", "APPROVED")):
        (reports / f"{label}.json").write_text(json.dumps({"id": wid, "label": label, "role": role, "status": status}))
    (wsd / "metrics.jsonl").write_text(json.dumps(stops[0]) + "\n")  # the live file still holds W2's record
    return msd, wsd


def test_root_archive_read_after_end(r):
    inplace = r.base / "inplace" / ".superlite"
    dest = inplace / "runs" / "20260101-x"
    dest.mkdir(parents=True)
    (dest / "run.json").write_text(json.dumps({"id": "20260101-x", "worktree": str(inplace.parent)}))
    (dest / "metrics.jsonl").write_text(json.dumps(_fleet_stop("W2", str(r.tr / "w2.jsonl"), 3000)) + "\n")
    assert bench_ledger.transcript_paths(inplace) == {"W2": r.tr / "w2.jsonl"}  # a root that ran in place and ended
    msd, wsd = _ended(r)
    got = bench_ledger.transcript_paths(wsd, archive=msd / "runs")
    assert got["W2"] == r.tr / "w2.jsonl" and "W1" not in got
    assert [e["_key"] for e in bench_ledger._stops(bench_ledger._folders(wsd), msd / "runs")].count("W2") == 1


def test_nodes_survive_fleet_off(r):
    msd, wsd = _ended(r)
    nodes, calls = bench_ledger.collect_run(wsd, archive=msd / "runs")
    ids = _by_id(nodes)
    assert {"W2", "W4", "W7"} <= set(ids) and "W1" not in ids and "a1" not in ids
    w2 = ids["W2"]
    assert (w2.launch, w2.role, w2.status, w2.stopped, w2.depth) == ("fleet", "implementer", "done", 3000, 1)
    assert (w2.sent, w2.handoff_in_chars, w2.model) == (None, None, "claude-work")
    assert (ids["W4"].role, ids["W4"].status, ids["W4"].stopped) == ("package-reviewer", "done", 4000)
    assert (ids["W7"].launch, ids["W7"].role, ids["W7"].status) == ("fleet", "implementer", "unknown")
    assert calls["wm2"].node == "W2"
