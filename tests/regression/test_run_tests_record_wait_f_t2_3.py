"""--wait does not stop at a record summary whose run has not synced its references back yet (#1176; F-T2-3)."""
from __future__ import annotations

import json
import os

import pytest

from helpers import run
from helpers.runner import RUN_TESTS_RECORD_RUN_TESTS as RUN_TESTS


@pytest.mark.skipif(os.name == "nt", reason="pid_alive has no liveness probe on Windows")
def test_wait_holds_for_a_live_record_run_without_references(tmp_path):
    mine = tmp_path / "test-summary.json"
    mine.write_text(json.dumps({"passed": 0, "failed": 0, "skipped": 0, "mode": "record"}), encoding="utf-8")
    mine.with_suffix(".pid").write_text(f"{os.getpid()}\n", encoding="utf-8")  # the run is alive: finish_run wrote, record_finish has not
    w = run(RUN_TESTS, "--wait", mine, "--timeout", "1", cwd=tmp_path)
    assert w.returncode == 2, w.both
    assert "tests: no result yet" in w.err, w.both
