"""lint --stable compares a dispatched block with the block as sent (.superlite/sent.json), not as last linted (#1315)."""
from __future__ import annotations

import json
import sys

from test_plan_tools import make_plan, pt
from test_run_scripts import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import plan_tools  # noqa: E402

PROD = "f(x: int) -> int"
NEW = "f(x: str) -> int"


def plan(tmp_path, ids=("T1", "T2"), produces=PROD):
    return make_plan(tmp_path, [{"id": i, "time": 2, **({"produces": produces} if i == "T1" else {})} for i in ids])


def sl_dir(tmp_path):
    return tmp_path / ".superlite"


def lint(p):
    return pt("lint", "--stable", "--plan", p)


def note(p, tid, text="a note"):
    """Add a Notes line to one task block."""
    line = f"**Owns:** src/pkg/{tid.lower()}.py, tests/test_{tid.lower()}.py\n"
    src = p.read_text(encoding="utf-8")
    assert line in src
    p.write_text(src.replace(line, f"{line}**Notes:** {text}\n"), encoding="utf-8")


def send(tmp_path, p, *ids):
    plan_tools.record_sent(sl_dir(tmp_path), str(p), list(ids))


def dispatch(tmp_path, *ids):
    sl_dir(tmp_path).mkdir(exist_ok=True)
    (sl_dir(tmp_path) / "progress.md").write_text(f"# Progress ledger\n\n- unblocked: dispatched {' '.join(ids)} \n", encoding="utf-8")


def stable(tmp_path):
    return json.loads((sl_dir(tmp_path) / "stable.json").read_text(encoding="utf-8"))


def sent(tmp_path):
    return json.loads((sl_dir(tmp_path) / "sent.json").read_text(encoding="utf-8"))


def block(p, tid):
    return plan_tools.block_hash(plan_tools.Plan.load(str(p)).by_id[tid])


def test_edit_before_send_no_frozen(tmp_path):
    p = plan(tmp_path)
    lint(p)
    note(p, "T1")
    send(tmp_path, p, "T1")
    dispatch(tmp_path, "T1")
    cp = lint(p)
    assert "FROZEN:" not in cp.out, cp.out
    assert stable(tmp_path)["blocks"]["T1"] == block(p, "T1")


def test_edit_after_send_still_frozen(tmp_path):
    p = plan(tmp_path)
    lint(p)
    send(tmp_path, p, "T1")
    dispatch(tmp_path, "T1")
    note(p, "T1")
    cp = lint(p)
    assert "FROZEN: T1 block changed after dispatch" in cp.out, cp.out
    again = lint(p)
    assert "FROZEN: T1 block changed after dispatch" in again.out, again.out


def test_interface_edit_before_send_no_frozen(tmp_path):
    lint(plan(tmp_path))
    p = plan(tmp_path, produces=NEW)
    send(tmp_path, p, "T1")
    dispatch(tmp_path, "T1")
    cp = lint(p)
    assert "FROZEN: T1 interface changed" not in cp.out, cp.out
    assert stable(tmp_path)["interfaces"]["T1"]["produces"] == [NEW]


def test_record_for_undispatched_task_ignored(tmp_path):
    p = plan(tmp_path)
    lint(p)
    send(tmp_path, p, "T2")
    dispatch(tmp_path, "T1")
    note(p, "T2")
    cp = lint(p)
    assert "FROZEN: T2" not in cp.out, cp.out
    assert stable(tmp_path)["blocks"]["T2"] == block(p, "T2")


def test_sent_task_new_since_last_lint_is_checked(tmp_path):
    lint(plan(tmp_path))
    p = plan(tmp_path, ids=("T1", "T2", "T3"))
    send(tmp_path, p, "T3")
    dispatch(tmp_path, "T3")
    note(p, "T3")
    cp = lint(p)
    assert "FROZEN: T3 block changed after dispatch" in cp.out, cp.out


def test_record_sent_merges_and_skips_unknown(tmp_path):
    p = plan(tmp_path)
    send(tmp_path, p, "T1")
    first = sent(tmp_path)
    task = plan_tools.Plan.load(str(p)).by_id["T1"]
    assert first == {"T1": {"block": block(p, "T1"), "interface": plan_tools.task_interface(task)}}
    send(tmp_path, p, "T0", "T2")
    assert sorted(sent(tmp_path)) == ["T1", "T2"] and sent(tmp_path)["T1"] == first["T1"]
    note(p, "T1")
    send(tmp_path, p, "T1")
    assert sent(tmp_path)["T1"]["block"] == block(p, "T1") != first["T1"]["block"]


def test_record_sent_replaces_corrupt_file(tmp_path):
    p = plan(tmp_path)
    sl_dir(tmp_path).mkdir(exist_ok=True)
    for bad in ("{", "[1]"):
        (sl_dir(tmp_path) / "sent.json").write_text(bad, encoding="utf-8")
        send(tmp_path, p, "T1")
        assert list(sent(tmp_path)) == ["T1"]


def test_record_sent_never_raises(tmp_path, capsys):
    p = plan(tmp_path)
    send(tmp_path, p, "T1")
    before = sent(tmp_path)
    assert plan_tools.record_sent(sl_dir(tmp_path), str(tmp_path / "missing.md"), ["T1"]) is None
    assert capsys.readouterr().err.startswith("record_sent:")
    assert sent(tmp_path) == before
