# tests/scripts/test_backlog_brief_owned_1294.py: #1294 brief splits started and later batches' files
import sys
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import backlog_brief as bb  # noqa: E402

B = {"id": "B1", "topic": "t", "issues": [7], "files": ["a.py"], "answers": {}}
CTX = {"sl": "/x/sl", "backlog_md": "/x/backlog.md", "repo": "o/r", "approved": None, "titles": {"7": "Seven"}, "summaries": []}
ME = {"id": "B1", "state": "running", "files": ["a.py"]}
STARTED = "Files other started batches hold: "
LATER = ("Files later, unstarted batches list (yours to edit when your issues need it; "
         "name each such file in .superlite/notes.md): ")


def _lines(owned, b=B):
    return bb.lead_brief(b, {**CTX, "owned": owned}).splitlines()


def test_started_and_later_split():
    t = _lines([ME, {"id": "B2", "state": "planned", "files": ["b.py", "c.py"]}, {"id": "B3", "state": "running", "files": ["d.py"]}])
    i = next(k for k, x in enumerate(t) if x.startswith("Files this batch may touch"))
    assert t[i + 1] == "Files other started batches hold: B3 (running) d.py."
    assert t[i + 2] == "Files later, unstarted batches list (yours to edit when your issues need it; name each such file in .superlite/notes.md): B2 (planned) b.py, c.py."
    assert bb.STARTED_LINE == STARTED and bb.LATER_LINE == LATER


def test_only_planned_others():
    t = _lines([ME, {"id": "B2", "state": "planned", "files": ["b.py"]}])
    assert STARTED + "none." in t and LATER + "B2 (planned) b.py." in t


def test_no_planned_no_later_line():
    t = "\n".join(_lines([ME, {"id": "B3", "state": "running", "files": ["d.py"]}]))
    assert "Files later" not in t and STARTED + "B3 (running) d.py." in t


def test_parked_and_needs_decision_count_as_started():
    t = _lines([ME, {"id": "B4", "state": "parked", "files": ["p.py"]}, {"id": "B5", "state": "needs_decision", "files": ["n.py"]}])
    assert STARTED + "B4 (parked) p.py; B5 (needs_decision) n.py." in t


def test_append_only_marker_kept():
    t = "\n".join(_lines([ME, {"id": "B2", "state": "planned", "files": ["a.md", "z.py"], "append_only": ["a.md"]}]))
    assert "B2 (planned) a.md (append-only), z.py." in t


def test_no_owned_key_no_lines():
    t = bb.lead_brief(B, CTX)
    assert "Files other started" not in t and "Files later" not in t


def test_root_doc_rule_names_later_batches():
    assert "only later, unstarted batches list" in bb.ROOT_DOC_RULE
    assert "another started batch holds it" in bb.ROOT_DOC_RULE


def test_lead_bullet_names_started_and_later():
    md = (SCRIPTS.parent / "backlog.md").read_text(encoding="utf-8")
    lead = md.split("## Lead", 1)[1].split("\n## ", 1)[0]
    assert "Files other started batches hold" in lead and "later, unstarted" in lead
