"""backlog status names the gap between the main checkout's version and the newest shipped one (#1688)."""
import json
import sys

from backlog_fixtures import batch as b
from test_backlog_cli import bk, cli  # noqa: F401
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import backlog  # noqa: E402
import backlog_state as bs  # noqa: E402


def vroot(tmp_path, v):
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / ".version-bump.json").write_text(json.dumps({"files": [{"path": "p.json", "field": "version"}]}))
    (tmp_path / "p.json").write_text(json.dumps({"version": v}))
    return tmp_path


def rows(*pairs):
    return {"batches": [{"id": i, "state": s, "version": v} for i, s, v in pairs]}


def test_gap_names_both_versions(tmp_path):
    d = rows(("B4", "shipped", "1.9.36"), ("B5", "shipped", "1.9.38"), ("B6", "running", "1.9.40"))
    assert backlog.version_line(vroot(tmp_path, "1.9.33"), d) == "main checkout: version 1.9.33, newest shipped 1.9.38 (B5)"


def test_equal_versions_print_nothing(tmp_path):
    d = rows(("B4", "shipped", "1.9.36"), ("B5", "shipped", "1.9.38"), ("B6", "running", "1.9.40"))
    assert backlog.version_line(vroot(tmp_path, "1.9.38"), d) is None


def test_newer_checkout_still_prints(tmp_path):
    d = rows(("B4", "shipped", "1.9.36"), ("B5", "shipped", "1.9.38"))
    assert backlog.version_line(vroot(tmp_path, "1.9.39"), d) == "main checkout: version 1.9.39, newest shipped 1.9.38 (B5)"


def test_numeric_order_not_text_order(tmp_path):
    d = rows(("B1", "shipped", "1.9.10"), ("B2", "shipped", "1.9.9"))
    assert backlog.version_line(vroot(tmp_path, "1.9.9"), d) == "main checkout: version 1.9.9, newest shipped 1.9.10 (B1)"


def test_unreadable_or_missing_versions_print_nothing(tmp_path):
    assert backlog.version_line(tmp_path / "none", rows(("B1", "shipped", "1.9.2"))) is None
    root = vroot(tmp_path / "r", "1.9.1")
    for v in ("-", None):
        assert backlog.version_line(root, rows(("B1", "shipped", v))) is None
    assert backlog.version_line(root, {"batches": [{"id": "B1", "state": "shipped"}]}) is None


def test_status_prints_the_line(bk, capsys):  # noqa: F811
    vroot(bk.root, "1.9.1")
    bs.update(bs.path(bk.root), lambda d: d["batches"].append(b("B1", ["a.py"], "shipped", version="1.9.2")))
    out = cli(capsys, "status")[1]
    assert "main checkout: version 1.9.1, newest shipped 1.9.2 (B1)" in out.splitlines()
