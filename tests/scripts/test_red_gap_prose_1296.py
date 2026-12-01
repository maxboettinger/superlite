"""Prose and fixture data under Tests/ need no red run (#1296)."""
import json
from pathlib import Path
from test_fleet_io import io  # noqa: F401


def write(sd, red):
    d = Path(sd) / "fleet" / "reports"; d.mkdir(parents=True, exist_ok=True)
    (d / "T5.json").write_text(json.dumps({"red": red, "reds": {}, "label": "T5", "role": "implementer"}))


def test_prose_under_tests_needs_no_red(tmp_path):
    write(tmp_path, "none - no test")
    owns = ["docs/x.md", "Tests/T/docs.md", "Tests/T/Fixtures/README.md", "Tests/T/Fixtures/a.swift"]
    assert io.red_gap(tmp_path, "T5", owns) is None
    gap = io.red_gap(tmp_path, "T5", owns + ["Tests/T/FooTests.swift"])
    assert gap and "Tests/T/FooTests.swift" in gap
    assert not any(x in gap for x in owns)
