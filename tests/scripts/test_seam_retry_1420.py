"""#1420: pt_review part 3 retries a failed or hung consumer rerun once, alone, before it logs an incident."""
from __future__ import annotations

import fcntl
import importlib.util
import json
import os
import shlex
import shutil
import sys
import textwrap
from pathlib import Path

import pytest
from _fixtures import FIXTURES  # noqa: E402

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"

_spec = importlib.util.spec_from_file_location("pt_review", Path(__file__).resolve().parents[2] / "src" / "superlite" / "workflow" / "pt_review.py")
pt_review = importlib.util.module_from_spec(_spec)
sys.modules["pt_review"] = pt_review
_spec.loader.exec_module(pt_review)

pytestmark = pytest.mark.skipif(os.name == "nt", reason="fcntl flock")

FLAKY = textwrap.dedent('''\
    import fcntl
    import os
    import sys
    import time
    from pathlib import Path

    here = Path(sys.argv[1])
    fail_until, mode = int(sys.argv[2]), sys.argv[3]
    calls = here / "calls"
    n = int(calls.read_text()) + 1 if calls.exists() else 1
    calls.write_text(str(n))
    lock = Path(os.environ["SUPERLITE_HOME"]) / "locks" / "seam-rerun.lock"
    with open(lock, "a") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_SH | fcntl.LOCK_NB)
            state = "free"
        except BlockingIOError:
            state = "held"
    with open(here / "lock.log", "a") as fh:
        fh.write(state + "\\n")
    if n <= fail_until:
        if mode == "hang":
            time.sleep(30)
        print(f"call {n}: broken under load")
        sys.exit(1)
    print(f"call {n}: ok")
''')

OWNS = "**Owns:** src/minisheet/static/index.html, tests/test_ui.py"


@pytest.fixture()
def proj(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    dest = tmp_path / "proj"
    shutil.copytree(FIXTURES / "review_basic", dest)
    (dest / "flaky.py").write_text(FLAKY, encoding="utf-8")
    (dest / "tests").mkdir(exist_ok=True)
    (dest / "tests" / "test_ui.py").write_text("def test_ui():\n    assert True\n", encoding="utf-8")
    return dest


def consumer(proj: Path, fail_until: int, mode: str = "fail") -> None:
    """T3 runs flaky.py as its cmd=: it fails (or hangs) `fail_until` times, then passes."""
    cmd = f"{shlex.quote(sys.executable)} flaky.py {shlex.quote(str(proj))} {fail_until} {mode}"
    plan = proj / "plan.md"
    text = plan.read_text(encoding="utf-8")
    assert OWNS in text
    plan.write_text(text.replace(OWNS, OWNS + f"\n**Tests:** fast cmd={cmd}"), encoding="utf-8")


def contract(proj: Path, *extra: str) -> int:
    return pt_review.main(["contract", "--plan", str(proj / "plan.md"), "--root", str(proj),
                           "--seam", "T2,T3", "--log", str(proj / "seam.jsonl"), *extra])


def log_kinds(proj: Path) -> list[str]:
    log = proj / "seam.jsonl"
    if not log.exists():
        return []
    return [json.loads(ln)["kind"] for ln in log.read_text(encoding="utf-8").splitlines() if ln.strip()]


def test_a_rerun_that_fails_once_is_retried_alone_and_logs_verified(proj: Path, capsys):
    consumer(proj, fail_until=1)
    assert contract(proj) == 0
    out = capsys.readouterr().out
    assert "MISMATCH" not in out and "PASS: verified: seam T2↔T3" in out, out
    assert "note: part3: T3 tests failed on the first run (call 1: broken under load); passed when rerun alone (#1420)" in out, out
    assert log_kinds(proj) == ["verified"]
    assert (proj / "calls").read_text() == "2"


def test_the_retry_holds_the_seam_lock_alone(proj: Path):
    consumer(proj, fail_until=1)
    assert contract(proj) == 0
    assert (proj / "lock.log").read_text().split() == ["free", "held"]  # first run shares the lock; the retry holds it alone


def test_a_rerun_that_fails_twice_logs_one_incident(proj: Path, capsys):
    consumer(proj, fail_until=2)
    assert contract(proj) == 1
    out = capsys.readouterr().out
    assert "note: part3: T3 tests failed twice, the second run alone (#1420)" in out, out
    assert "T3 tests fail with the real producer (SUPERLITE_REAL=1): call 2: broken under load" in out, out
    assert log_kinds(proj) == ["exception"]
    assert (proj / "calls").read_text() == "2"


def test_a_hung_first_rerun_is_retried(proj: Path, capsys):
    consumer(proj, fail_until=1, mode="hang")
    assert contract(proj, "--timeout", "3") == 0
    out = capsys.readouterr().out
    assert "note: part3: T3 tests hung on the first run (> 3s); passed when rerun alone (#1420)" in out, out
    assert log_kinds(proj) == ["verified"]


def test_a_passing_rerun_runs_once(proj: Path, capsys):
    consumer(proj, fail_until=0)
    assert contract(proj) == 0
    assert "rerun alone" not in capsys.readouterr().out
    assert (proj / "calls").read_text() == "1"


def test_a_busy_lock_is_waited_for_at_most_the_timeout(proj: Path, capsys):
    consumer(proj, fail_until=0)
    lock = pt_review.seam_lock_path()
    assert lock == Path(os.environ["SUPERLITE_HOME"]) / "locks" / "seam-rerun.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    with open(lock, "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)  # another seam check's retry that does not end
        assert contract(proj, "--timeout", "2") == 0
    out = capsys.readouterr().out
    assert "note: part3: seam rerun lock busy for 2s; T3 tests ran without it (#1420)" in out, out
    assert (proj / "calls").read_text() == "1"


def test_bare_pytest_rerun_is_retried(proj: Path, capsys):
    seen = proj / "seen"
    (proj / "tests" / "test_ui.py").write_text(textwrap.dedent(f'''\
        from pathlib import Path


        def test_flaky_once():
            seen = Path({str(seen)!r})
            first = not seen.exists()
            seen.write_text("1")
            assert not first, "broken under load"
    '''), encoding="utf-8")
    assert contract(proj) == 0
    out = capsys.readouterr().out
    assert "passed when rerun alone (#1420)" in out, out
    assert log_kinds(proj) == ["verified"]


def test_a_retry_without_the_exclusive_lock_does_not_say_it_ran_alone(proj: Path, capsys):
    consumer(proj, fail_until=1)
    lock = pt_review.seam_lock_path()
    lock.parent.mkdir(parents=True, exist_ok=True)
    with open(lock, "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_SH)  # another seam check's first run: shares, but blocks the exclusive retry
        assert contract(proj, "--timeout", "2") == 0
    out = capsys.readouterr().out
    assert "note: part3: seam rerun lock busy for 2s; T3 tests ran without it (#1420)" in out, out
    assert "note: part3: T3 tests failed on the first run (call 1: broken under load); passed on a retry (#1420)" in out, out
    assert "rerun alone" not in out, out


def test_a_platform_without_fcntl_prints_no_busy_note(proj: Path, capsys, monkeypatch):
    consumer(proj, fail_until=1)
    pt_review.seam_lock_path().parent.mkdir(parents=True, exist_ok=True)  # flaky.py opens the lock file itself
    monkeypatch.setitem(sys.modules, "fcntl", None)  # `import fcntl` raises ImportError, as on Windows
    assert contract(proj) == 0
    out = capsys.readouterr().out
    assert "seam rerun lock" not in out, out
    assert "passed on a retry (#1420)" in out and "rerun alone" not in out, out


def test_an_unusable_lock_is_named_with_its_reason(proj: Path, capsys, monkeypatch):
    consumer(proj, fail_until=0)

    def refuse(*_args):
        raise OSError("no locks available")

    monkeypatch.setattr(fcntl, "flock", refuse)
    assert contract(proj) == 0
    out = capsys.readouterr().out
    assert "note: part3: seam rerun lock unusable (no locks available); T3 tests ran without it (#1420)" in out, out
    assert "lock busy" not in out, out


def test_a_failed_retry_without_the_exclusive_lock_does_not_say_it_ran_alone(proj: Path, capsys):
    consumer(proj, fail_until=2)
    lock = pt_review.seam_lock_path()
    lock.parent.mkdir(parents=True, exist_ok=True)
    with open(lock, "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_SH)  # blocks only the exclusive retry
        assert contract(proj, "--timeout", "2") == 1
    out = capsys.readouterr().out
    assert "note: part3: T3 tests failed twice (#1420)" in out, out
    assert "run alone" not in out, out
