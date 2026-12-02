"""#1356 T7: the stdout `reconfigure` guards hold when stdout is redirected in-process (a StringIO has none)."""
import contextlib
import io
import runpy
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import metrics  # noqa: E402


def test_metrics_main_runs_with_redirected_stdout(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "path", list(sys.path))  # main() inserts into sys.path
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = metrics.main(["--dir", str(tmp_path)])
    assert rc == 0
    assert "metrics: no task records" in out.getvalue()
    assert list(tmp_path.iterdir()) == []


def test_pt_review_entry_runs_with_redirected_stdout(monkeypatch):
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(sys, "argv", ["pt_review.py", "--help"])
    out, err = io.StringIO(), io.StringIO()
    code = None
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            runpy.run_path(str(SCRIPTS / "pt_review.py"), run_name="__main__")
        except SystemExit as e:
            code = e.code
    assert code == 0
    assert "usage:" in out.getvalue()
