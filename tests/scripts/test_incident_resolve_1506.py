"""`sl incident resolve`, the review packet and finish agree on which incidents are open, and resolving a spot
closes every kind at it (#1506)."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import finish  # noqa: E402
import pt_review  # noqa: E402

INCIDENT = SCRIPTS / "incident.py"
FILE = "tests/test_a.py"


@pytest.fixture(autouse=True)
def _no_git_hook_env(monkeypatch):
    for k in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(k, raising=False)


def run_incident(*args, cwd):
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    cp = subprocess.run([sys.executable, str(INCIDENT), *map(str, args)], capture_output=True, cwd=cwd, env=env, timeout=120)
    cp.out, cp.err = cp.stdout.decode("utf-8"), cp.stderr.decode("utf-8")
    cp.both = cp.out + cp.err
    return cp


def write_summary(sl, started):
    (sl / "test-summary.json").write_text(json.dumps(
        {"started": started, "mode": "fast", "passed": 1, "failed": 0, "files": {FILE: [1, 0]}, "failures": []}), encoding="utf-8")


@pytest.fixture
def repo(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, capture_output=True)
    (tmp_path / "tests").mkdir()
    (tmp_path / FILE).write_text("def test_x():\n    assert True\n", encoding="utf-8")
    sl = tmp_path / ".superlite"
    sl.mkdir()
    return tmp_path


def seed(repo, e1_file=FILE):
    sl = repo / ".superlite"
    t0 = time.time() - 100
    e1 = {"file": e1_file, "line": 5, "agent": "pt_review", "kind": "exception", "context": "boom", "resolution": "open", "epoch": t0}
    e2 = {"file": FILE, "line": 5, "agent": "run_tests", "kind": "test-failure", "context": f"{FILE}::test_x failed",
          "resolution": "open", "epoch": t0 + 1}
    (sl / "incidents.jsonl").write_text("".join(json.dumps(e) + "\n" for e in (e1, e2)), encoding="utf-8")
    write_summary(sl, t0 + 2)
    return sl / "incidents.jsonl"


def root_of(repo):
    return Path(subprocess.run(["git", "-C", str(repo), "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                               check=True).stdout.strip())


def runs(log, root):
    return [pt_review.norm_summary(s, root) for s in pt_review.run_summaries(log.parent / "test-summary.json")]


def open_locs(log, repo):
    root = root_of(repo)
    return {(e["file"], e["line"]) for e in pt_review.open_entries(pt_review.read_incidents(log, root), runs(log, root))}


def finish_locs(log):
    return {(e["file"], e["line"]) for e in finish.open_incidents(log, pt_review.run_summaries(log.parent / "test-summary.json"))}


def resolve(log, *args):
    return run_incident("resolve", *args, "--log", log, cwd=log.parent.parent)


def test_ruling_survives_a_later_green_run(repo):
    log = seed(repo)
    cp = resolve(log, "--file", FILE, "--line", 5, "--ruling", "R")
    assert cp.returncode == 0, cp.both
    record = json.loads(log.read_text(encoding="utf-8").splitlines()[-1])
    green = {"started": record["epoch"] + 1, "files": {FILE: [1, 0]}, "failures": []}
    assert pt_review.stale_in_run(record, [green]) is False
    assert pt_review.stale_test_failure(record, green) is False


def test_resolve_by_spot_closes_exception_in_packet(repo):
    log = seed(repo)
    cp = resolve(log, "--file", FILE, "--line", 5, "--ruling", "R")
    assert cp.returncode == 0, cp.both
    write_summary(log.parent, time.time() + 1)
    assert [e for e in finish.open_incidents(log, pt_review.run_summaries(log.parent / "test-summary.json"))
            if (e["file"], e["line"]) == (FILE, 5)] == []
    assert open_locs(log, repo) == set()
    cp = resolve(log, "--kind", "exception", "--reason", "R")
    assert cp.returncode == 2 and "no open incident of kind exception" in cp.err, cp.both


def test_kind_exception_under_a_stale_failure(repo):
    log = seed(repo)
    cp = resolve(log, "--kind", "exception", "--reason", "R")
    assert cp.returncode == 0, cp.both
    assert "closed 1 of kind exception" in cp.out
    assert open_locs(log, repo) == set()


def test_resolve_matches_absolute_spelling(repo):
    log = seed(repo, e1_file=str(root_of(repo) / FILE))
    cp = resolve(log, "--file", FILE, "--line", 5, "--ruling", "R")
    assert cp.returncode == 0, cp.both
    assert open_locs(log, repo) == set()


def test_packet_incident_and_finish_agree(repo):
    log = seed(repo)
    assert open_locs(log, repo) == finish_locs(log) == {(FILE, 5)}
    cp = resolve(log, "--file", FILE, "--line", 5, "--ruling", "R")
    assert cp.returncode == 0, cp.both
    assert open_locs(log, repo) == finish_locs(log)
    write_summary(log.parent, time.time() + 1)
    assert open_locs(log, repo) == finish_locs(log) == set()
    log2 = seed(repo)
    cp = resolve(log2, "--kind", "exception", "--reason", "R")
    assert cp.returncode == 0, cp.both
    assert open_locs(log2, repo) == finish_locs(log2) == set()


def log_lines(log):
    return [json.loads(ln) for ln in log.read_text(encoding="utf-8").splitlines() if ln.strip()]


def put(log, **kw):
    e = {"file": FILE, "line": 5, "agent": "pt_review", "kind": "exception", "context": "x", "resolution": "open", "epoch": time.time()}
    e.update(kw)
    with log.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(e) + "\n")


def packet_section1(repo, log):
    (repo / "spec.md").write_text("# spec\n", encoding="utf-8")
    out = repo / "packet.md"
    rc = pt_review.main(["packet", "--root", str(repo), "--log", str(log), "--out", str(out), "--wait-timeout", "1",
                         "--inline", "--spec", str(repo / "spec.md")])
    assert rc == 0
    text = out.read_text(encoding="utf-8")
    return text.split("## 1. Open incidents", 1)[1].split("\n## 2.", 1)[0]


def test_partial_is_open_and_resolve_kind_closes_it(repo):
    log = repo / ".superlite" / "incidents.jsonl"
    put(log, resolution="partial")
    assert open_locs(log, repo) == {(FILE, 5)}
    cp = resolve(log, "--kind", "exception", "--reason", "R")
    assert cp.returncode == 0, cp.both
    assert open_locs(log, repo) == set()


def test_reopened_location_closes_only_the_newer_kind(repo):
    log = repo / ".superlite" / "incidents.jsonl"
    put(log, kind="exception", epoch=time.time() - 30)
    cp = resolve(log, "--file", FILE, "--line", 5, "--ruling", "R")
    assert cp.returncode == 0, cp.both
    put(log, kind="perf", agent="T1", epoch=time.time() - 10)
    before = log.read_text(encoding="utf-8")
    cp = resolve(log, "--kind", "exception", "--reason", "R")
    assert cp.returncode == 2 and log.read_text(encoding="utf-8") == before, cp.both
    cp = resolve(log, "--kind", "perf", "--reason", "R")
    assert cp.returncode == 0, cp.both
    assert open_locs(log, repo) == set()


def test_gone_file_is_not_bulk_resolved(repo):
    log = repo / ".superlite" / "incidents.jsonl"
    put(log, file="tests/gone.py")
    before = log.read_text(encoding="utf-8")
    cp = resolve(log, "--kind", "exception", "--reason", "R")
    assert cp.returncode == 2 and log.read_text(encoding="utf-8") == before, cp.both


def test_ledger_ruled_location_is_not_bulk_resolved(repo):
    log = repo / ".superlite" / "incidents.jsonl"
    put(log)
    (repo / ".superlite" / "progress.md").write_text(f"- Ruling: {FILE}:5 is fine\n", encoding="utf-8")
    before = log.read_text(encoding="utf-8")
    cp = resolve(log, "--kind", "exception", "--reason", "R")
    assert cp.returncode == 2 and log.read_text(encoding="utf-8") == before, cp.both


def test_resolve_record_by_run_tests_is_never_outdated(repo):
    log = repo / ".superlite" / "incidents.jsonl"
    t = time.time()
    put(log, kind="test-failure", agent="run_tests", resolution="fixed", context="fixed: R", epoch=t - 100)
    entry = log_lines(log)[0]
    assert pt_review.is_ruling(entry)
    assert pt_review.outdated_incidents(root_of(repo), [entry], {FILE}) == []


def test_real_packet_before_and_after_resolve(repo):
    log = seed(repo)
    assert f"{FILE}:5" in packet_section1(repo, log)
    cp = resolve(log, "--file", FILE, "--line", 5, "--ruling", "R")
    assert cp.returncode == 0, cp.both
    assert f"{FILE}:5" not in packet_section1(repo, log)
    write_summary(log.parent, time.time() + 1)
    assert f"{FILE}:5" not in packet_section1(repo, log)


def test_absolute_only_spelling_is_kept_by_a_relative_resolve(repo):
    absolute = str(root_of(repo) / FILE)
    log = repo / ".superlite" / "incidents.jsonl"
    put(log, file=absolute)
    cp = resolve(log, "--file", FILE, "--line", 5, "--ruling", "R")
    assert cp.returncode == 0, cp.both
    assert log_lines(log)[-1]["file"] == absolute


def test_two_open_kinds_one_record(repo):
    log = repo / ".superlite" / "incidents.jsonl"
    put(log, kind="exception", epoch=time.time() - 30)
    put(log, kind="perf", agent="T1", epoch=time.time() - 20)
    n = len(log_lines(log))
    cp = resolve(log, "--kind", "exception", "--reason", "R")
    assert cp.returncode == 0, cp.both
    assert len(log_lines(log)) == n + 1
    assert open_locs(log, repo) == set()


def test_outdated_failure_is_not_bulk_resolved_as_in_the_packet(repo):
    log = repo / ".superlite" / "incidents.jsonl"
    t = time.time() - 100
    put(log, kind="exception", epoch=t)
    put(log, kind="test-failure", agent="run_tests", context=f"{FILE}::test_x: boom", epoch=t + 1)
    (log.parent / "test-summary.json").write_text(json.dumps(
        {"started": t + 2, "mode": "fast", "passed": 0, "failed": 1, "files": {FILE: [0, 1]}, "failures": [f"{FILE}::test_x: boom"]}),
        encoding="utf-8")
    (repo / FILE).write_text("def test_x():\n    assert 1\n", encoding="utf-8")  # edited after the failing run, not rerun
    section1 = packet_section1(repo, log)
    assert f"{FILE}:5" in section1 and "test_x: boom" not in section1  # the packet moved the failure out
    before = log.read_text(encoding="utf-8")
    cp = resolve(log, "--kind", "test-failure", "--reason", "R")
    assert cp.returncode == 2 and "no open incident of kind test-failure" in cp.err, cp.both
    assert log.read_text(encoding="utf-8") == before


def test_numeric_failures_summary_keeps_explicit_resolve(repo):
    log = repo / ".superlite" / "incidents.jsonl"
    t = time.time() - 100
    os.utime(repo / FILE, (t - 100, t - 100))  # the test file is older than the failure: not outdated
    put(log, kind="test-failure", agent="run_tests", context=f"{FILE}::test_x: boom", epoch=t)
    (log.parent / "test-summary.json").write_text(json.dumps(
        {"started": t + 1, "mode": "fast", "passed": 0, "failed": 1, "files": {FILE: [0, 1]}, "failures": 3}), encoding="utf-8")
    cp = resolve(log, "--file", FILE, "--line", 5, "--ruling", "R")
    assert cp.returncode == 0, cp.both
    assert pt_review.is_ruling(log_lines(log)[-1])
