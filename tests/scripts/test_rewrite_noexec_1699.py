"""#1699: own-tests-cmd never rewrites a shell's no-execute syntax check (`zsh -n F`, `bash -n F`, `sh -n F`)."""
import json

import pytest
from test_rewrite_isolate import run, setup


def plan(proj, cmd):
    (proj / ".superlite" / "plan.md").write_text("### T3 x\n**Owns:** a.swift\n**Tests:** slow cmd=" + cmd + "\n")


@pytest.fixture
def proj(tmp_path):
    return setup(tmp_path)


@pytest.mark.parametrize("cmd", [
    "zsh -n Scripts/capture.sh",
    "bash -n Scripts/x.sh",
    "sh -n Scripts/x.sh",
    "bash -nv Scripts/x.sh",
    "zsh -x -n Scripts/x.sh",
    "bash -o noexec Scripts/x.sh",
    "/bin/zsh -n Scripts/x.sh",
    "zsh -n Scripts/x.sh 2>&1",
])
def test_noexec_own_cmd_runs_as_written(proj, cmd):
    plan(proj, cmd.removesuffix(" 2>&1"))
    r = run(proj, cmd, agent_id="a1")
    assert r.returncode == 0 and r.stdout == ""


def test_sighting_chain_runs_as_written(proj):
    plan(proj, "zsh -n Scripts/capture.sh")
    cmd = (f"cd {proj}; zsh -n Scripts/capture.sh && echo ok; "
           "awk 'length>100{print FNR}' Scripts/capture.sh; rm -rf .build/probe-t")
    r = run(proj, cmd, agent_id="a1")
    assert r.returncode == 0 and r.stdout == ""


@pytest.mark.parametrize("cmd", ["Scripts/test.sh -n", "bash Scripts/test.sh -n", "zsh Scripts/test.sh"])
def test_script_run_own_cmd_still_rewritten(proj, cmd):
    plan(proj, cmd)
    r = run(proj, cmd, agent_id="a1")
    assert r.returncode == 0
    assert "run_tests --task T3 --background" in json.loads(r.stdout)["hookSpecificOutput"]["updatedInput"]["command"]


def test_noexec_other_task_cmd_unchanged(proj):
    plan(proj, "zsh -n Scripts/capture.sh")
    r = run(proj, "Scripts/test.sh -only-testing:AppTests/BarTests", agent_id="a1")
    assert r.returncode == 2 and "own **Tests:** cmd=" in r.stderr and "zsh -n Scripts/capture.sh" in r.stderr
    assert ("Run your task's own **Tests:** cmd= as written (exactly: zsh -n Scripts/capture.sh): it is a syntax check, "
            "so it runs as written with no rewrite and nothing to wait for.") in r.stderr
    assert "rewritten to" not in r.stderr


def test_rewritten_own_cmd_deny_text_unchanged(proj):
    plan(proj, "Scripts/test.sh")
    r = run(proj, "Scripts/test.sh -only-testing:AppTests/BarTests", agent_id="a1")
    assert r.returncode == 2 and "it is rewritten to" in r.stderr and "nothing to wait for" not in r.stderr


@pytest.mark.parametrize("cmd", ["bash -n +n Scripts/x.sh", "bash -o noexec +o noexec Scripts/x.sh"])
def test_noexec_cleared_before_script_is_rewritten(proj, cmd):
    plan(proj, cmd)
    r = run(proj, cmd, agent_id="a1")
    assert r.returncode == 0
    assert "run_tests --task T3 --background" in json.loads(r.stdout)["hookSpecificOutput"]["updatedInput"]["command"]


@pytest.mark.parametrize("cmd", ["bash +n -n Scripts/x.sh", "bash --noprofile -n Scripts/x.sh"])
def test_noexec_after_clear_or_long_option_runs_as_written(proj, cmd):
    plan(proj, cmd)
    r = run(proj, cmd, agent_id="a1")
    assert r.returncode == 0 and r.stdout == ""

