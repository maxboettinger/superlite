"""scripts/ci_suite.py and its shim scripts/ci/maxapp: the CI gate behind `sl run_tests --full`.

A fake `gh` and a fake `git` come first on PATH. The fake gh answers from a scenario JSON; the fake git answers the
push URLs from it and sends `push` to a local bare repository. The real maxapp is a fake later on PATH."""
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SHIM = ROOT / "scripts" / "ci" / "maxapp"
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "skills" / "subagent-driven-development" / "scripts"))
import ci_suite  # noqa: E402
import testcmd  # noqa: E402

SUITE = ci_suite.SUITE
URL = "https://github.com/acme/widgets.git"
RUN_URL = "https://github.com/acme/widgets/actions/runs/900"
REAL_GIT = shutil.which("git")
DROPPED = ("GIT_", "GITHUB_", "GH_TOKEN", "CI_DEFAULT_BRANCH", "SUPERLITE_CI_")

FAKE_GH = f"""#!{sys.executable}
import json, os, sys
sc = json.load(open(os.environ["FAKE_GH"]))
calls = os.environ["FAKE_GH_CALLS"]
args = sys.argv[1:]
open(calls, "a").write(json.dumps(args) + "\\n")
line = " ".join(args)
if any(f in line for f in sc.get("fail", [])):
    sys.stderr.write("gh: boom\\n")
    sys.exit(1)
if args[0] == "api" and "/jobs/" in line and sc.get("escape") and "--allow-escape-sequences" not in args:
    sys.stderr.write("the response contains terminal escape sequences; pass --allow-escape-sequences to output it anyway\\n")
    sys.exit(1)
if args[0] == "api" and "/jobs/" in line and sc.get("old_gh") and "--allow-escape-sequences" in args:
    sys.stderr.write("unknown flag: --allow-escape-sequences\\n")
    sys.exit(1)
if args[0] == "api" and "/jobs/" in line:
    sys.stdout.write(sc["logs"][line.split("/jobs/")[1].split("/")[0]])
elif args[0] == "api" and "actions/runs" in line:
    print(json.dumps({{"workflow_runs": sc.get("runs", [])}}))
elif args[:2] == ["run", "view"]:
    n = sum(1 for ln in open(calls) if json.loads(ln)[:2] == ["run", "view"]) - 1
    views = sc["views"]
    print(json.dumps(views[min(n, len(views) - 1)]))
"""

FAKE_GIT = f"""#!{sys.executable}
import json, os, sys
sc = json.load(open(os.environ["FAKE_GH"]))
args = sys.argv[1:]
real = os.environ["FAKE_REAL_GIT"]
if args[:5] == ["remote", "get-url", "--push", "--all", "origin"]:
    print("\\n".join(sc["push_urls"]))
    sys.exit(0)
if args[:1] == ["push"]:
    open(os.environ["FAKE_GIT_CALLS"], "a").write(json.dumps(args) + "\\n")
    os.execv(real, [real, "push", os.environ["FAKE_BARE"], *args[2:]])
os.execv(real, [real, *args])
"""

FAKE_MAXAPP = """#!/bin/sh
printf '%s\\n' "$@" > "$FAKE_MAXAPP_ARGV"
echo real-maxapp
exit "${FAKE_MAXAPP_RC:-0}"
"""


def script(path: Path, text: str) -> None:
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def sh(cmd, cwd, env):
    return subprocess.run(cmd, cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout


class Rig:
    """A repository on branch feat with a clean ci.yml commit, a bare origin, fake gh, fake git and a fake maxapp."""

    def __init__(self, tmp: Path, scenario: dict | None = None, workflow: bool = True, **extra: str) -> None:
        self.tmp, self.repo, self.bare = tmp, tmp / "repo", tmp / "bare.git"
        self.bin, self.real = tmp / "bin", tmp / "real"
        for d in (self.bin, self.real, self.repo):
            d.mkdir()
        self.gh_calls, self.git_calls, self.argv_file = tmp / "gh.calls", tmp / "git.calls", tmp / "maxapp.argv"
        self.scenario = tmp / "scenario.json"
        self.scenario.write_text(json.dumps({"push_urls": [URL], **(scenario or {})}))
        script(self.bin / "gh", FAKE_GH)
        script(self.bin / "git", FAKE_GIT)
        script(self.real / "maxapp", FAKE_MAXAPP)
        base = {k: v for k, v in os.environ.items() if not k.startswith(DROPPED)}
        git_env = {**base, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
        sh([REAL_GIT, "init", "-q", "-b", "feat", str(self.repo)], tmp, git_env)
        sh([REAL_GIT, "init", "-q", "--bare", str(self.bare)], tmp, git_env)
        (self.repo / "README").write_text("x\n")
        if workflow:
            (self.repo / ".github" / "workflows").mkdir(parents=True)
            (self.repo / ".github" / "workflows" / "ci.yml").write_text("name: ci\n")
        sh([REAL_GIT, "add", "-A"], self.repo, git_env)
        sh([REAL_GIT, "commit", "-q", "-m", "init"], self.repo, git_env)
        self.sha = sh([REAL_GIT, "rev-parse", "HEAD"], self.repo, git_env).strip()
        self.env = {
            **base,
            "HOME": str(tmp / "home"), "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "user.useConfigOnly", "GIT_CONFIG_VALUE_0": "true",
            "PATH": os.pathsep.join([str(self.bin), str(SHIM.parent), str(self.real), base.get("PATH", "")]),
            "FAKE_GH": str(self.scenario), "FAKE_GH_CALLS": str(self.gh_calls), "FAKE_GIT_CALLS": str(self.git_calls),
            "FAKE_REAL_GIT": REAL_GIT, "FAKE_BARE": str(self.bare), "FAKE_MAXAPP_ARGV": str(self.argv_file),
            "SUPERLITE_CI_APPEAR": "0.3", "SUPERLITE_CI_DEADLINE": "5", "SUPERLITE_CI_POLL": "0.02",
            **extra,
        }

    def run(self, *argv: str):
        return subprocess.run([str(SHIM), *argv], cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=60)

    def suite(self):
        return self.run("remote", "--timeout", "40", SUITE)

    def gh(self) -> list[list[str]]:
        return [json.loads(ln) for ln in self.gh_calls.read_text().splitlines()] if self.gh_calls.exists() else []

    def pushes(self) -> list[list[str]]:
        return [json.loads(ln) for ln in self.git_calls.read_text().splitlines()] if self.git_calls.exists() else []

    def pushed_sha(self) -> str:
        res = subprocess.run([REAL_GIT, "--git-dir", str(self.bare), "rev-parse", "refs/heads/feat"], capture_output=True, text=True)
        return res.stdout.strip() if res.returncode == 0 else ""

    def real_argv(self) -> list[str] | None:
        return self.argv_file.read_text().splitlines() if self.argv_file.exists() else None


def log(summary: str, detail: tuple = (), above: tuple = ()) -> str:
    """A job log: BOM, timestamps and ANSI codes as GitHub prints them."""
    rows = [*above]
    if detail:
        rows += ["=========================== short test summary info ============================", *detail]
    rows.append(f"=========== {summary} ===========")
    return "\ufeff" + "".join(f"2026-12-08T10:00:00.1234567Z \x1b[1m{r}\x1b[0m\r\n" for r in rows)


def job(k: int, conclusion: str = "success", total: int = 4, pytest: str | None = "success") -> dict:
    steps = [{"name": "Set up job", "status": "completed", "conclusion": "success"}]
    if pytest is not None:
        steps.append({"name": "pytest", "status": "completed", "conclusion": pytest})
    return {"name": f"unit ({k}/{total})", "databaseId": 100 + k, "conclusion": conclusion, "status": "completed", "url": f"https://x/job/{k}", "steps": steps}


def view(jobs: list, conclusion: str = "success", status: str = "completed") -> dict:
    return {"status": status, "conclusion": conclusion, "attempt": 1, "jobs": jobs, "url": RUN_URL, "headSha": "abc"}


def run_entry(rid: int = 900, path: str = ".github/workflows/ci.yml", created: str = "2026-12-08T10:00:00Z") -> dict:
    return {"id": rid, "path": path, "created_at": created}


def green_scenario() -> dict:
    return {
        "runs": [run_entry()],
        "views": [view([job(k) for k in (1, 2, 3, 4)])],
        "logs": {
            "101": log("1 passed, 1 skipped, 7 deselected in 10.00s", ("SKIPPED tests/a.py::t - why",), ("FAILED tests/x.py::fake",)),
            "102": log("20 passed, 5 deselected in 12.00s"),
            "103": log("30 passed in 9.00s"),
            "104": log("40 passed in 5.00s"),
        },
    }


def test_green_run_sums_the_shards(tmp_path):
    rig = Rig(tmp_path, green_scenario())
    res = rig.suite()
    assert res.returncode == 0, res.stderr
    assert "ci_suite: run " + RUN_URL in res.stderr
    parsed = testcmd.parse_output(res.stdout, res.returncode)
    assert (parsed["passed"], parsed["failed"], parsed["skipped"]) == (91, 0, 1)
    assert parsed["skipped_names"] == ["tests/a.py::t"]
    assert "deselected" not in res.stdout and "\x1b" not in res.stdout and "2026-12-08T" not in res.stdout
    assert res.stdout.splitlines()[-1] == "91 passed, 1 skipped in 12.00s"
    assert rig.pushed_sha() == rig.sha
    assert not rig.real_argv()


def test_file_level_skip_is_counted_once(tmp_path):
    sc = green_scenario()
    file_skip = "SKIPPED tests/e2e/test_tui.py - Skipped: SUPERLITE_E2E not set"
    for k in (1, 2, 3, 4):
        sc["logs"][str(100 + k)] = log(f"{k} passed, 2 skipped in 3.00s", (file_skip, f"SKIPPED tests/a.py::t{k} - why"))
    res = Rig(tmp_path, sc).suite()
    assert res.returncode == 0, res.stderr
    assert res.stdout.count("SKIPPED tests/e2e/test_tui.py") == 1
    assert res.stdout.splitlines()[-1] == "10 passed, 5 skipped in 3.00s"
    parsed = testcmd.parse_output(res.stdout, res.returncode)
    assert (parsed["passed"], parsed["skipped"]) == (10, 5)
    assert len(parsed["skipped_names"]) == 5
    assert sum("test_tui" in n for n in parsed["skipped_names"]) == 1


def test_red_run_lists_failures(tmp_path):
    sc = green_scenario()
    sc["views"] = [view([job(1, "failure"), job(2), job(3), job(4)], "failure")]
    sc["logs"]["101"] = log("1 failed, 4 passed in 3.00s", ("FAILED tests/b.py::boom - assert 1 == 2",))
    sc["logs"]["102"] = log("5 passed, 1 skipped in 2.00s", ("SKIPPED tests/c.py::s - no tool",))
    res = Rig(tmp_path, sc).suite()
    assert res.returncode == 1
    parsed = testcmd.parse_output(res.stdout, res.returncode)
    assert parsed["names"] == ["tests/b.py::boom"]
    assert (parsed["failed"], parsed["skipped"]) == (1, 1)
    assert "FAILED tests/b.py::boom" in res.stdout and "SKIPPED tests/c.py::s" in res.stdout


def test_gh_escape_sequence_refusal_is_not_a_fallback(tmp_path):
    sc = green_scenario()
    sc["escape"] = True
    sc["views"] = [view([job(1, "failure"), job(2), job(3), job(4)], "failure")]
    sc["logs"]["101"] = log("1 failed, 4 passed in 3.00s", ("FAILED tests/b.py::boom - assert 1 == 2",))
    rig = Rig(tmp_path, sc)
    res = rig.suite()
    assert res.returncode == 1 and not rig.real_argv(), res.stderr
    assert testcmd.parse_output(res.stdout, res.returncode)["names"] == ["tests/b.py::boom"]
    logs = [c for c in rig.gh() if c[0] == "api" and "/jobs/" in " ".join(c)]
    assert all("--allow-escape-sequences" in c for c in logs)


def test_old_gh_without_the_flag_still_reads_logs(tmp_path):
    sc = green_scenario()
    sc["old_gh"] = True
    rig = Rig(tmp_path, sc)
    res = rig.suite()
    assert res.returncode == 0 and not rig.real_argv(), res.stderr
    assert res.stdout.splitlines()[-1] == "91 passed, 1 skipped in 12.00s"
    assert any(c[0] == "api" and "/jobs/101/" in " ".join(c) and "--allow-escape-sequences" not in c for c in rig.gh())


def test_captured_output_is_not_read(tmp_path):
    sc = green_scenario()
    sc["logs"]["102"] = log("20 passed in 12.00s", above=("FAILED tests/x.py::fake", "1 failed in 0.01s"))
    res = Rig(tmp_path, sc).suite()
    assert res.returncode == 0
    parsed = testcmd.parse_output(res.stdout, res.returncode)
    assert parsed["failed"] == 0 and parsed["names"] == []
    assert "tests/x.py::fake" not in res.stdout and "1 failed" not in res.stdout


def test_incomplete_run_is_an_error(tmp_path):
    sc = green_scenario()
    sc["views"] = [view([job(1), job(2), job(3, "timed_out")], "failure")]
    sc["logs"]["103"] = "2026-12-08T10:00:00.1234567Z started\n"
    res = Rig(tmp_path, sc).suite()
    assert res.returncode == 1
    assert "ERROR ci::unit 3/4 - timed_out, no pytest summary: https://x/job/3" in res.stdout
    assert f"ERROR ci::unit 4/4 - missing, no pytest summary: {RUN_URL}" in res.stdout
    parsed = testcmd.parse_output(res.stdout, res.returncode)
    assert parsed["failed"] >= 1
    assert res.stdout.splitlines()[-1] == "21 passed, 1 skipped, 2 errors in 12.00s"


def test_shard_that_failed_before_pytest_falls_back(tmp_path):
    sc = green_scenario()
    sc["views"] = [view([job(1), job(2, "failure", pytest="skipped"), job(3), job(4)], "failure")]
    res = Rig(tmp_path, sc, FAKE_MAXAPP_RC="3").suite()
    assert res.returncode == 3
    assert "shard 2/4 failed before pytest; running maxapp on mxn" in res.stderr
    assert "ERROR ci::unit" not in res.stdout


def test_real_failure_in_one_shard_beats_a_setup_failure_in_another(tmp_path):
    sc = green_scenario()
    sc["views"] = [view([job(1, "failure"), job(2, "failure", pytest="skipped"), job(3), job(4)], "failure")]
    sc["logs"]["101"] = log("1 failed, 4 passed in 3.00s", ("FAILED tests/b.py::boom - assert 1 == 2",))
    sc["logs"]["102"] = "2026-12-08T10:00:00.1234567Z checkout failed\n"
    rig = Rig(tmp_path, sc)
    res = rig.suite()
    assert res.returncode == 1
    assert "tests/b.py::boom" in testcmd.parse_output(res.stdout, res.returncode)["names"]
    assert "ERROR ci::unit 2/4 - failure, no pytest summary: https://x/job/2" in res.stdout
    assert "failed before pytest" not in res.stderr
    assert not rig.argv_file.exists()


def test_pytest_step_failure_without_summary_stays_an_error(tmp_path):
    sc = green_scenario()
    sc["views"] = [view([job(1), job(2, "failure", pytest="failure"), job(3), job(4)], "failure")]
    sc["logs"]["102"] = "2026-12-08T10:00:00.1234567Z uv: lockfile needs to be updated\n"
    res = Rig(tmp_path, sc).suite()
    assert res.returncode == 1
    assert "ERROR ci::unit 2/4 - failure, no pytest summary: https://x/job/2" in res.stdout


@pytest.mark.parametrize("pytest_step", [None, "skipped"])
def test_timeout_before_pytest_falls_back(tmp_path, pytest_step):
    sc = green_scenario()
    sc["views"] = [view([job(1), job(2, "timed_out", pytest=pytest_step), job(3), job(4)], "failure")]
    res = Rig(tmp_path, sc, FAKE_MAXAPP_RC="3").suite()
    assert res.returncode == 3
    assert "shard 2/4 failed before pytest; running maxapp on mxn" in res.stderr


def test_timeout_during_pytest_stays_an_error(tmp_path):
    sc = green_scenario()
    sc["views"] = [view([job(1), job(2, "timed_out", pytest="cancelled"), job(3), job(4)], "failure")]
    sc["logs"]["102"] = "2026-12-08T10:00:00.1234567Z started\n"
    res = Rig(tmp_path, sc).suite()
    assert res.returncode == 1
    assert "ERROR ci::unit 2/4 - timed_out, no pytest summary: https://x/job/2" in res.stdout


def test_untracked_files_are_seen_when_status_hides_them(tmp_path):
    rig = Rig(tmp_path, green_scenario(), FAKE_MAXAPP_RC="7")
    sh([REAL_GIT, "config", "status.showUntrackedFiles", "no"], rig.repo, rig.env)
    (rig.repo / "new.txt").write_text("x")
    res = rig.suite()
    assert res.returncode == 7, res.stderr
    assert "uncommitted or untracked files" in res.stderr
    assert not rig.pushes()


def test_branch_push_never_follows_tags(tmp_path):
    rig = Rig(tmp_path, green_scenario())
    sh([REAL_GIT, "config", "push.followTags", "true"], rig.repo, rig.env)
    tagger = {**rig.env, "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    sh([REAL_GIT, "tag", "-a", "-m", "local", "v1"], rig.repo, tagger)
    assert rig.suite().returncode == 0
    assert "--no-follow-tags" in rig.pushes()[0]
    tags = sh([REAL_GIT, "--git-dir", str(rig.bare), "tag"], tmp_path, rig.env)
    assert tags.strip() == ""


def test_red_run_is_not_rerun(tmp_path):
    sc = green_scenario()
    running = view([job(1, "failure"), job(2), job(3), job(4)], "", "in_progress")
    sc["views"] = [running, running, view([job(1, "failure"), job(2), job(3), job(4)], "failure")]
    sc["logs"]["101"] = log("1 failed, 4 passed in 3.00s", ("FAILED tests/b.py::boom",))
    rig = Rig(tmp_path, sc)
    res = rig.suite()
    assert res.returncode == 1
    assert not [c for c in rig.gh() if "rerun" in c]
    assert len(rig.pushes()) == 1


def test_run_lookup(tmp_path):
    sc = green_scenario()
    sc["runs"] = [run_entry(901, ".github/workflows/other.yml", "2026-12-08T11:00:00Z"), run_entry(900), run_entry(899, created="2026-12-08T09:00:00Z")]
    rig = Rig(tmp_path, sc)
    assert rig.suite().returncode == 0
    api = next(c for c in rig.gh() if c[0] == "api" and "actions/runs" in " ".join(c))
    assert api[:3] == ["api", "-X", "GET"] and api[3] == "repos/acme/widgets/actions/runs"
    assert {f"head_sha={rig.sha}", "event=push", "branch=feat"} <= set(api)
    assert not [c for c in rig.gh() if c[:2] == ["run", "list"]]
    assert next(c for c in rig.gh() if c[:2] == ["run", "view"])[2] == "900"


def test_cancelled_run_falls_back(tmp_path):
    sc = green_scenario()
    sc["views"] = [view([job(1, "cancelled")], "cancelled")]
    res = Rig(tmp_path, sc, FAKE_MAXAPP_RC="3").run("remote", "--timeout", "40", SUITE)
    assert res.returncode == 3
    assert "cancelled" in res.stderr and "running maxapp on mxn" in res.stderr


def test_pass_through(tmp_path):
    assert os.access(SHIM, os.X_OK) and SHIM.read_text().startswith("#!/usr/bin/env bash\n")
    cases = [
        (["remote", "--timeout", "40", SUITE + " -k x"], True),
        (["remote", "--timeout", "40", "FOO=1 " + SUITE], True),
        (["remote", "--timeout", "40", "--host", "h", SUITE], False),
        (["list"], False),
    ]
    for i, (argv, differs) in enumerate(cases):
        (tmp_path / str(i)).mkdir()
        rig = Rig(tmp_path / str(i), {}, FAKE_MAXAPP_RC="5")
        res = rig.run(*argv)
        assert res.returncode == 5 and "real-maxapp" in res.stdout
        assert rig.real_argv() == argv
        assert ("differs from SUITE" in res.stderr) is differs
        assert not rig.gh() and not rig.pushes()


@pytest.mark.parametrize("case", ["untracked", "no_workflow", "off", "no_run", "queued", "gh_fails", "no_summaries"])
def test_fallbacks(tmp_path, case):
    sc = green_scenario()
    extra = {"FAKE_MAXAPP_RC": "7"}
    workflow = case != "no_workflow"
    if case == "no_run":
        sc["runs"] = []
    if case == "queued":
        sc["views"] = [view([], "", "queued")]
        extra["SUPERLITE_CI_DEADLINE"] = "0.5"
    if case == "gh_fails":
        sc["fail"] = ["run view"]
    if case == "no_summaries":
        sc["logs"] = {k: "2026-12-08T10:00:00.1234567Z ##[notice]version-only commit\n" for k in sc["logs"]}
    if case == "off":
        extra["SUPERLITE_CI_SUITE"] = "off"
    if case == "no_run":
        extra["SUPERLITE_CI_APPEAR"] = "0.2"
    rig = Rig(tmp_path, sc, workflow=workflow, **extra)
    if case == "untracked":
        (rig.repo / "new.txt").write_text("x")
    res = rig.suite()
    assert res.returncode == 7, res.stderr
    assert "running maxapp on mxn" in res.stderr
    assert rig.real_argv() == ["remote", "--timeout", "40", SUITE]
    if case in ("untracked", "no_workflow", "off"):
        assert not rig.pushes() and rig.pushed_sha() == ""


@pytest.mark.parametrize("urls", [["https://gitlab.com/acme/widgets.git"], ["https://github.com/acme/widgets.git", "https://backup.example/w.git"]])
def test_push_destination_must_be_github(tmp_path, urls):
    rig = Rig(tmp_path, {**green_scenario(), "push_urls": urls}, FAKE_MAXAPP_RC="4")
    res = rig.suite()
    assert res.returncode == 4
    assert "running maxapp on mxn" in res.stderr
    assert not rig.pushes() and rig.pushed_sha() == ""


def test_two_push_urls_fall_back(tmp_path):
    rig = Rig(tmp_path, {**green_scenario(), "push_urls": [URL, "git@backup.example:acme/widgets.git"]}, FAKE_MAXAPP_RC="4")
    res = rig.suite()
    assert res.returncode == 4 and "2 push URLs" in res.stderr
    assert rig.pushes() == [] and not rig.gh()


def test_suite_constants():
    assert ci_suite.JOB == "unit"
    assert SUITE == "uv run --group dev python -m pytest tests -q -rfEs --no-fold-skipped -p no:cacheprovider -n 4"


def test_failed_run_with_green_summaries_is_an_error(tmp_path):
    sc = green_scenario()
    sc["views"] = [view([job(1, "failure"), job(2), job(3), job(4, "cancelled")], "failure")]
    res = Rig(tmp_path, sc).suite()
    assert res.returncode == 1
    assert "ERROR ci::unit 1/4 - failure after a green pytest summary: https://x/job/1" in res.stdout
    assert "ERROR ci::unit 4/4 - cancelled after a green pytest summary: https://x/job/4" in res.stdout
    assert "ci::unit 2/4" not in res.stdout
    parsed = testcmd.parse_output(res.stdout, res.returncode)
    assert parsed["failed"] >= 1
    assert res.stdout.splitlines()[-1] == "91 passed, 1 skipped, 2 errors in 12.00s"


def test_hung_git_probe_falls_back(monkeypatch):
    real = subprocess.run

    def fake(cmd, *a, **kw):
        if cmd[:2] == ["git", "symbolic-ref"]:
            assert kw.get("timeout"), "git probe without a timeout"
            raise subprocess.TimeoutExpired(cmd, kw["timeout"])
        return real(cmd, *a, **kw)

    monkeypatch.setattr(ci_suite.shutil, "which", lambda name: "/bin/" + name)
    monkeypatch.setattr(ci_suite.subprocess, "run", fake)
    monkeypatch.delenv("SUPERLITE_CI_SUITE", raising=False)
    with pytest.raises(ci_suite.Fallback):
        ci_suite.ci(["remote", SUITE])
