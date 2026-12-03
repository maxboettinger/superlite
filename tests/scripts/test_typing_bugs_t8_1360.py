"""Signatures T8 fixed to match the code (#1360)."""

import inspect
import sys
from pathlib import Path

sys.path.insert(
    0,
    str(
        Path(__file__).resolve().parents[2]
        / "skills"
        / "subagent-driven-development"
        / "scripts"
    ),
)

import backlog_run  # noqa: E402


def test_summaries_signature_is_picked_paths_1360():
    assert backlog_run._summaries.__annotations__["return"] == "tuple[list[str], int]"
    sig = inspect.signature(backlog_run._write_brief)
    assert sig.parameters["summaries"].annotation == "tuple[list[str], int]"
