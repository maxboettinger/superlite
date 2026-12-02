# tests/scripts/test_backlog_brief_shared_1364.py
import sys

from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import backlog_brief as bb  # noqa: E402


def lead(sd, data):
    (sd / "briefs").mkdir(exist_ok=True)
    (sd / "briefs" / "lead.md").write_bytes(data)


def test_shared_paths_reads_ref_shared_line(tmp_path):
    line = bb.REF_SHARED.format(items="/shared/x.lock; /shared/y.sock")
    lead(tmp_path, f"head\n{line}\ntail\n".encode())
    assert bb.shared_paths(tmp_path) == ["/shared/x.lock", "/shared/y.sock"]


def test_shared_paths_missing_or_unreadable(tmp_path):
    assert bb.shared_paths(tmp_path) == []
    lead(tmp_path, b"no shared line here\n")
    assert bb.shared_paths(tmp_path) == []
    lead(tmp_path, b"\xff\xfe")
    assert bb.shared_paths(tmp_path) == []


def test_shared_paths_strips_trailing_period(tmp_path):
    lead(tmp_path, (bb.REF_SHARED.format(items="/shared/x.lock.") + "\n").encode())
    assert bb.shared_paths(tmp_path) == ["/shared/x.lock"]


def test_code_rule_names_output_and_web():
    assert "Output: <abs file>" in bb.CODE_RULE
    assert "--web" in bb.CODE_RULE
    assert "verify" not in bb.CODE_RULE
