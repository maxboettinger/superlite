# tests/scripts/test_guard_incident_command_1378.py
import json

from test_judge_housekeeping import P, gj, run_main  # noqa: F401


def test_named_target_row_holds_the_refused_command(P, monkeypatch, capsys):
    rc, rows, _ = run_main(P, monkeypatch, capsys, "echo hi && printf x > src/a.py", P)
    assert rc == 2
    assert rows[-1]["target"] == "src/a.py" and rows[-1]["rule"] == "code"
    assert rows[-1]["command"] == "printf x > src/a.py"


def test_command_is_one_line(P, monkeypatch, capsys):
    rc, rows, _ = run_main(P, monkeypatch, capsys, "rm 'src/a\tb.py'", P)
    assert rc == 2 and "\t" not in rows[-1]["command"] and rows[-1]["command"].startswith("rm ")


def test_long_command_is_cut_not_dropped(P, monkeypatch, capsys):
    rc, rows, _ = run_main(P, monkeypatch, capsys, "rm src/a.py " + "b" * 600, P)
    assert rc == 2
    assert rows[-1]["command"].startswith("rm src/a.py bbb") and len(rows[-1]["command"]) == 400


def test_protected_row_holds_the_command(P, monkeypatch, capsys):
    rc, rows, _ = run_main(P, monkeypatch, capsys, "rm .superlite/orchestrator.json", P)
    assert rc == 2 and rows[-1]["rule"] == "protected" and rows[-1]["command"] == "rm .superlite/orchestrator.json"


def test_other_rows_have_no_command_field(P, monkeypatch, capsys):
    rc, rows, _ = run_main(P, monkeypatch, capsys, 'rm "$X"', P)
    assert rc == 2 and rows[-1]["target"].startswith("unresolved $X in: ") and "command" not in rows[-1]
    gj._incident(str(P / ".superlite"), "guard-error", "Bash", "x")
    row = json.loads((P / ".superlite" / "incidents.jsonl").read_text().splitlines()[-1])
    assert "command" not in row
