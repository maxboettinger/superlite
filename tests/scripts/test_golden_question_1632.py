# tests/scripts/test_golden_question_1632.py: a lead's question stays in the golden row (#1632)
import json, sys, types
from pathlib import Path
import pytest
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import golden  # noqa: E402
import release  # noqa: E402
from test_golden import CASE, Fake  # noqa: E402
from test_release import fx, go, repo, _no_publish  # noqa: E402,F401  (fixtures)

BATCH = {"questions": [{"header": "Evals", "question": "Ship without evals?",
                        "options": [{"label": "Yes", "description": "d"}, {"label": "No", "description": "d"}]}]}
KEPT = [{"header": "Evals", "question": "Ship without evals?", "options": ["Yes", "No"]}]


@pytest.fixture(autouse=True)
def _abort_clear():
    yield
    golden.ABORT.clear()


def test_lead_question_batch(tmp_path):
    p = tmp_path / "q.json"
    p.write_text(json.dumps(BATCH))
    assert golden.lead_question(str(p), tmp_path) == (KEPT, "")


def test_lead_question_bare_object(tmp_path):
    p = tmp_path / "q.json"
    p.write_text(json.dumps({"header": "H", "question": "Q?", "options": [{"label": "A"}]}))
    assert golden.lead_question(str(p), tmp_path) == ([{"header": "H", "question": "Q?", "options": ["A"]}], "")


def test_lead_question_missing_and_bad(tmp_path):
    missing = tmp_path / "none.json"
    qs, why = golden.lead_question(str(missing), tmp_path)
    assert qs == [] and str(missing) in why
    for text in ("not json", "[]", ""):
        p = tmp_path / "q.json"
        p.write_text(text)
        qs, why = golden.lead_question(str(p), tmp_path)
        assert qs == [] and why


def test_lead_question_caps(tmp_path):
    q = {"header": "H", "question": "x\n" * 500, "options": [{"label": f"o{i}"} for i in range(5)]}
    p = tmp_path / "q.json"
    p.write_text(json.dumps({"questions": [q] * 5}))
    qs, why = golden.lead_question(str(p), tmp_path)
    assert why == "" and len(qs) == 4
    assert all(len(x["options"]) == 4 for x in qs)
    assert len(qs[0]["question"]) == 300 and "\n" not in qs[0]["question"]


def test_question_lines_forms():
    assert golden.question_lines({"question": KEPT}) == ["  question: Evals: Ship without evals? (options: Yes | No)"]
    assert golden.question_lines({"question": [{**KEPT[0], "header": ""}]}) == ["  question: Ship without evals? (options: Yes | No)"]
    assert golden.question_lines({"question": [{**KEPT[0], "options": []}]}) == ["  question: Evals: Ship without evals?"]
    assert golden.question_lines({}) == []


class Asking(Fake):
    def __init__(self, write):
        super().__init__()
        self.write = write

    def seal(self, case, src, work):
        c = super().seal(case, src, work)
        self.q = c / "question.json"
        if self.write:
            self.q.write_text(json.dumps(BATCH))
        return c

    def wait(self, clone, timeout_s=5400):
        return {"state": "needs_decision", "reason": str(self.q)}

    def cleanup(self, clone):
        self.q.unlink(missing_ok=True)
        super().cleanup(clone)


def test_attempt_needs_decision_keeps_question(tmp_path):
    seal = Asking(True)
    row = golden._attempt(CASE, tmp_path, tmp_path / "w", 60, seal, 1, "")
    assert row["why"][0] == f"lead ended: needs_decision {seal.q}"
    assert row["question"] == KEPT


def test_attempt_needs_decision_unreadable_warns(tmp_path):
    row = golden._attempt(CASE, tmp_path, tmp_path / "w", 60, Asking(False), 1, "")
    assert "question" not in row
    assert any(w.startswith("question not read: ") for w in row["warn"])


def test_main_prints_question_after_result(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.setattr(golden.golden_case, "cases", lambda root: [CASE])
    monkeypatch.setattr(golden, "run", lambda *a, **k: [{"case": "small", "passed": False, "why": ["x"], "question": KEPT}])
    assert golden.main(["run", "--ids", "small", "--root", str(tmp_path)]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[-1] == "  question: Evals: Ship without evals? (options: Yes | No)"
    assert len(lines) == 2


def test_release_golden_prints_question(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(release.golden_case, "cases", lambda root: [{"id": "small"}, {"id": "typical"}])
    rows = [{"case": "small", "passed": True, "started": True},
            {"case": "typical", "passed": False, "started": True, "why": ["lead ended: needs_decision /q.json"], "question": KEPT}]
    monkeypatch.setattr(release.golden, "run", lambda *a, **k: rows)
    monkeypatch.setattr(release.golden, "results_file", lambda root: tmp_path / "r.jsonl")
    assert release._golden(tmp_path, "minor") == 1
    err = capsys.readouterr().err.splitlines()
    assert err == ["golden typical red: lead ended: needs_decision /q.json",
                   "  question: Evals: Ship without evals? (options: Yes | No)"]


def test_lead_question_outside_clone(tmp_path):
    clone = tmp_path / "clone"
    clone.mkdir()
    other = tmp_path / "other"
    other.mkdir()
    (other / "q.json").write_text(json.dumps(BATCH))
    assert golden.lead_question(str(other / "q.json"), clone) == ([], f"question path outside the attempt: {other / 'q.json'}")
    link = clone / "link.json"
    link.symlink_to(other / "q.json")
    assert golden.lead_question(str(link), clone) == ([], f"question path outside the attempt: {link}")
    assert golden.lead_question("", clone) == ([], "no question path")


def test_lead_question_too_big(tmp_path):
    p = tmp_path / "q.json"
    p.write_text(" " * 70000)
    qs, why = golden.lead_question(str(p), tmp_path)
    assert qs == [] and "65536" in why


def test_lead_question_skips_blank_items(tmp_path):
    p = tmp_path / "q.json"
    p.write_text(json.dumps({"questions": [{}, {"question": "  "}, {"header": "H", "question": "Q?\x07\x1b[31m", "options": [{"label": ""}, {"label": "A"}]}]}))
    assert golden.lead_question(str(p), tmp_path) == ([{"header": "H", "question": "Q? [31m", "options": ["A"]}], "")
    p.write_text(json.dumps({"questions": [{}]}))
    assert golden.lead_question(str(p), tmp_path) == ([], f"no questions in {p}")


def test_lead_question_deep_json(tmp_path):
    p = tmp_path / "q.json"
    p.write_text("[" * 100000 + "]" * 100000)
    qs, why = golden.lead_question(str(p), tmp_path)
    assert qs == [] and why


def test_attempt_reads_question_inside_clone(tmp_path):
    seal = Asking(True)
    seal.outside = tmp_path / "elsewhere.json"
    seal.outside.write_text(json.dumps(BATCH))
    seal.wait = lambda clone, timeout_s=5400: {"state": "needs_decision", "reason": str(seal.outside)}
    row = golden._attempt(CASE, tmp_path, tmp_path / "w", 60, seal, 1, "")
    assert "question" not in row
    assert f"question not read: question path outside the attempt: {seal.outside}" in row["warn"]


def test_question_lines_malformed_row():
    row = {"question": ["x", {"question": 3, "options": "A"}, {"header": "H", "question": "Q?", "options": ["A", 2]}]}
    assert golden.question_lines(row) == ["  question: 3", "  question: H: Q? (options: A | 2)"]
    assert golden.question_lines({"question": "x"}) == []


def test_main_interrupt_during_machine_check(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    monkeypatch.setattr(golden.golden_case, "cases", lambda root: [CASE])
    called = []
    monkeypatch.setattr(golden, "run", lambda *a, **k: called.append(1) or [])

    def ready(label):
        raise KeyboardInterrupt
    monkeypatch.setitem(sys.modules, "golden_remote", types.SimpleNamespace(ready=ready))
    assert golden.main(["run", "--ids", "small", "--machine", "mxn", "--root", str(tmp_path)]) == 130
    assert capsys.readouterr().err.strip() == "golden: stopped during the machine check; no attempt started"
    assert called == []


def test_release_interrupt_during_machine_check(fx, monkeypatch, capsys):
    import golden_remote

    def ready(label):
        raise KeyboardInterrupt
    monkeypatch.setattr(golden_remote, "ready", ready)
    assert go(fx, "minor", "--machine", "nope") == 130
    assert "stopped during the machine check: nothing is released" in capsys.readouterr().err
    assert fx["golden"] == [] and _no_publish(fx)
