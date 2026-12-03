"""backlog run/wait name each parked batch and the way back (#1313)."""
from test_backlog_run import bk, get, put, run  # noqa: F401
from backlog_fixtures import batch as b
import backlog_run as br  # noqa: E402
import backlog_state as bs  # noqa: E402


def park(bk, *batches):
    put(bk, *batches)
    return bs.path(bk.root)


def test_parked_lines(bk):
    p = park(bk, b("B65", ["a.py"], "parked", reason="idle 12 min after an idle re-prompt"),
             b("B2", ["b.py"], "parked", reason="line one\nline two"),
             b("B3", ["c.py"], "parked", reason="x" * 300),
             b("B4", ["d.py"], "parked", reason="stuck; sl backlog start B4 resumes it"))
    ls = br.parked_lines(p)
    assert ls[0] == "B65 is parked: idle 12 min after an idle re-prompt; sl backlog start B65 resumes it"
    assert ls[1] == "B2 is parked: line one line two; sl backlog start B2 resumes it"
    assert ls[2].endswith("; sl backlog start B3 resumes it") and len(ls[2]) < 400
    assert ls[3] == "B4 is parked: stuck; sl backlog start B4 resumes it"
    assert br.parked_lines(p, skip=("B65",))[0].startswith("B2 ")


def test_wait_no_running_names_parked(bk, capsys):
    park(bk, b("B65", ["a.py"], "parked", reason="tui red"))
    rc, out = run(capsys, "wait", "--timeout", "0")
    assert out.splitlines() == ["no running batch", "B65 is parked: tui red; sl backlog start B65 resumes it"]


def test_run_no_running_names_parked(bk, capsys):
    park(bk, b("B65", ["a.py"], "parked", reason="tui red"))
    rc, out = run(capsys, "run", "--timeout", "0")
    assert out.splitlines()[-2:] == ["no running batch", "B65 is parked: tui red; sl backlog start B65 resumes it"]


def test_idle_text_names_finish():
    t = br.IDLE.format(minutes=12, bid="B7")
    assert "12 min" in t and "Status:" in t and "sl finish --plan .superlite" in t and "sl backlog ship B7 lock" in t


def test_parked_lines_annotation_and_import_comment():
    import inspect
    assert inspect.signature(br.parked_lines).return_annotation in (list[str], "list[str]")
    src = inspect.getsource(br).splitlines()
    imp = [l for l in src if l.strip() == "import fleet_placement" or l.strip().startswith("import fleet_placement ")]
    assert imp and all("# O(" in l for l in imp)
