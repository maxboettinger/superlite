"""guard_judge typing defects found while annotating it (#1360)."""

from __future__ import annotations

import inspect
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills/subagent-driven-development/scripts"))

import guard_judge


def test_tool_targets_names_the_keywords_it_forwards():
    # `**kw: str | None` also typed `env` (a mapping) as a string, so ty refused the forwarding call
    params = inspect.signature(guard_judge._tool_targets).parameters
    assert list(params) == ["ctx", "w", "text", "file", "orig"]
    assert [(params[n].annotation, params[n].default) for n in ("text", "file", "orig")] == [("str | None", None)] * 3
