"""#1797: elapsed time and deadlines in tests read the monotonic clock.

A wall-clock step (20 to 40 s on the remote test host) breaks
`time.time() - t0 < 5` and `while time.time() < end`.
"""
import re
from pathlib import Path

WALL_SPAN = re.compile(
    r"while time\.time\(\) <"
    r"|time\.time\(\) - (?:t0|t|start|begin|t1)\b"
    r"|time\.time\(\) < (?:end|deadline)\b"
    r"|\b(?:end|deadline)\w* = time\.time\(\) \+"
    r"|\b(?:end|deadline)\w* > time\.time\(\)"
)

TESTS = Path(__file__).resolve().parents[1]


def test_pattern_shapes():
    for line in (
        "while time.time() < end:",
        "assert time.time() - t0 < 5",
        "assert time.time() < deadline",
        "end = time.time() + 10",
        "deadline = time.time() + self.timeout",
        "while deadline > time.time():",
        "while ok and end > time.time():",
    ):
        assert WALL_SPAN.search(line), line
    for line in (
        "old = time.time() - 3600",
        "before = time.time()",
        "os.utime(p, (time.time() - 60, time.time() - 60))",
        "assert time.monotonic() - t0 < 5",
    ):
        assert not WALL_SPAN.search(line), line


def test_no_wall_clock_spans_in_tests():
    me = Path(__file__).resolve()
    hits = []
    for p in sorted(TESTS.rglob("*.py")):
        if "fixtures" in p.parts or p.resolve() == me:
            continue
        for n, text in enumerate(p.read_text(errors="replace").splitlines(), 1):
            if WALL_SPAN.search(text):
                hits.append(f"{p.relative_to(TESTS.parent)}:{n}: {text.strip()}")
    assert hits == [], "\n".join(hits)
