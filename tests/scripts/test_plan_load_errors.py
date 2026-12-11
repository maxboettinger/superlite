"""Plan.load: an unreadable or non-UTF-8 plan raises PlanError (exit 2), never a traceback."""
from __future__ import annotations

import os
import sys

import pytest

from test_plan_tools import PLAN_TOOLS, SCRIPTS, run  # noqa: E402

sys.path.insert(0, str(SCRIPTS))

from plan_tools import Plan, PlanError  # noqa: E402

needs_posix_user = pytest.mark.skipif(
    os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="chmod 000 does not block reads on Windows or as root",
)


@needs_posix_user
def test_unreadable_plan_is_plan_error(tmp_path):
    p = tmp_path / "plan.md"
    p.write_text("# plan\n", encoding="utf-8")
    p.chmod(0)
    try:
        with pytest.raises(PlanError) as info:
            Plan.load(str(p))
    finally:
        p.chmod(0o600)
    assert str(info.value).startswith(f"plan not readable: {p}")
    assert info.value.code == 2


def test_invalid_utf8_is_plan_error(tmp_path):
    p = tmp_path / "plan.md"
    p.write_bytes(b"# plan\n\xff\xfe\x80 broken\n")
    with pytest.raises(PlanError) as info:
        Plan.load(str(p))
    assert str(info.value).startswith(f"plan not readable: {p}")
    assert info.value.code == 2


def test_directory_without_plan_is_run_folder_error(tmp_path):
    with pytest.raises(PlanError) as info:
        Plan.load(str(tmp_path))
    assert str(info.value) == f"--plan {tmp_path} is a run folder with no plan file (stable.json, pool.json and plan.md name none); pass the plan file"
    assert info.value.code == 2


def test_directory_with_plan_md_loads(tmp_path):
    plan = tmp_path / ".superlite" / "plan.md"
    plan.parent.mkdir()
    plan.write_text("# Plan\n\n### T1 one\n\n**Owns:** a.py\n", encoding="utf-8")
    assert Plan.load(str(tmp_path)).path == plan


@needs_posix_user
def test_cli_unreadable_plan_no_traceback(tmp_path):
    p = tmp_path / "plan.md"
    p.write_text("# plan\n", encoding="utf-8")
    p.chmod(0)
    try:
        cp = run(PLAN_TOOLS, "lint", "--plan", p)
    finally:
        p.chmod(0o600)
    assert cp.returncode == 2
    assert "Traceback" not in cp.err
