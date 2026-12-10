"""#1566: a wait line with any detail (prediction, cap note) is running, not red."""
import subprocess

from test_test_layers import cli, repo, stale_names, tl  # noqa: F401

CMD = "sl run_tests --wait /x/s.json"
PRED = "tests: no result yet after 540 s (pid 4242 still running; 780 s past its predicted 240 s); run again: " + CMD


def test_still_running_parses_every_detail():
    cases = [
        (f"tests: no result yet after 540 s; run again: {CMD}", (None, "540", CMD)),
        (f"tests: no result yet after 540 s (pid 4242 still running); run again: {CMD}", (4242, "540", CMD)),
        (f"tests: no result yet after 540 s (pid 4242 still running; about 120 s left of a predicted 660 s run); run again: {CMD}", (4242, "540", CMD)),
        (PRED, (4242, "540", CMD)),
        (f"tests: no result yet after 540 s (780 s past its predicted 240 s); run again: {CMD}", (None, "540", CMD)),
        (f"tests: no result yet after 1200 s (about 3 s left of a predicted 1260 s run; one call waits at most 540 s; BASH_MAX_TIMEOUT_MS raises it); run again: {CMD}", (None, "1200", CMD)),
        ("run_tests: timed out waiting for /x/s.json; log /x/s.log\n" + PRED, (4242, "540", CMD)),
        ("boom", None),
        ("tests: no result yet after 540 s (pid 4242 still running", None),
    ]
    for text, want in cases:
        assert tl.still_running(text) == want, text


def override(detail):
    return f"printf 'tests: no result yet after 540 s ({detail}); run again: {CMD}\\n' >&2; exit 2"


def test_predicted_detail_is_running(repo):
    p = subprocess.Popen(["sleep", "30"])
    try:
        r = cli(repo, "run", "unit", "--command-override", "unit=" + override(f"pid {p.pid} still running; 780 s past its predicted 240 s"))
        assert r.returncode == 4
        assert "unit: running" in r.stdout and CMD in r.stdout
        assert "unit: red" not in r.stdout
        assert "unit running run in progress" in cli(repo, "status").stdout.splitlines()
    finally:
        p.kill()
        p.wait()


def test_past_prediction_without_pid_is_running(repo):
    r = cli(repo, "run", "unit", "--command-override", "unit=" + override("780 s past its predicted 240 s"))
    assert r.returncode == 4
    assert "unit: running" in r.stdout
    assert "unit: red" not in r.stdout
    assert "unit running" not in cli(repo, "status").stdout
