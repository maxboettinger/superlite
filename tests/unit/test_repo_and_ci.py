"""Repository gates: CI, ruff, ty, the minimum Python, pyproject, evals, test layers and the layer store, manifests."""

import argparse
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import sysconfig
from pathlib import Path

import pytest

from scripts import ci_suite, evals_retry, test_layers as tl
from scripts.test_layers import layer_store as real_store
from superlite.orchestrator import predict
from superlite.testing import testcmd
from superlite.workflow import finish, run_tests
from _fixtures import HOST_VARS

@pytest.fixture(autouse=True)
def _isolated_superlite_home(tmp_path, monkeypatch):
    for var in HOST_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "_sl_home"))


# --- ci ------------------------------------------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
CI_YML = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
CI_COMMANDS = {
    "ruff": "uv run --locked --group dev ruff check",
    "ty": "uv run --locked --group dev ty check",
    "layering": "uv run --locked --group dev python -m pytest tests/test_layering.py -q -p no:cacheprovider",
    "version audit": "bash scripts/bump-version.sh --audit",
}


def ci_jobs() -> dict[str, str]:
    body = CI_YML.split("\njobs:\n", 1)[1]
    names = re.findall(r"^  ([\w-]+):$", body, re.M)
    return dict(zip(names, re.split(r"^  [\w-]+:$", body, flags=re.M)[1:]))


def step_runs(job_text: str) -> dict[str, str]:
    return dict(re.findall(r"^      - name: (.+)\n        run: (.+)$", job_text, re.M))


def test_ci_has_one_lint_job_and_one_unit_job():
    jobs = ci_jobs()
    assert list(jobs) == [ci_suite.LINT, ci_suite.JOB]
    assert step_runs(jobs[ci_suite.LINT]) == CI_COMMANDS
    assert tuple(CI_COMMANDS) == ci_suite.LINT_STEPS
    for gone in ("matrix", "--shard", "ci_version_only"):
        assert gone not in CI_YML
    assert not (ROOT / "scripts" / "ci_version_only.py").exists()


def test_ci_unit_job_runs_the_suite_on_all_workers():
    want = ci_suite.SUITE.replace("uv run ", "uv run --locked ", 1).replace(" -n 4", " -n auto")
    assert step_runs(ci_jobs()[ci_suite.JOB]) == {"pytest": want}
    assert re.search(r"^\s+node-version: 24$", ci_jobs()[ci_suite.JOB], re.M)


def test_ci_workflow_permissions_and_concurrency():
    assert re.search(r"^permissions: \{\}$", CI_YML, re.M)
    assert re.findall(r"^\s+(\w+): (read|write)$", CI_YML, re.M) == [("contents", "read")] * len(ci_jobs())
    assert "secrets." not in CI_YML and "pull_request_target" not in CI_YML
    assert CI_YML.count("persist-credentials: false") == CI_YML.count("actions/checkout@")
    assert "  group: ci-${{ github.ref != 'refs/heads/main' && github.ref || github.run_id }}\n" in CI_YML
    assert "  cancel-in-progress: true\n" in CI_YML


def test_every_action_is_an_exact_tag_the_lockfile_pins():
    lock = (WORKFLOWS / "actions.lock").read_text(encoding="utf-8")
    for workflow in sorted(WORKFLOWS.glob("*.yml")):
        uses = {u.strip() for u in re.findall(r"^\s*(?:-\s*)?uses:\s*(.+)$", workflow.read_text(encoding="utf-8"), re.M)}
        locked = lock.split(f"'.github/workflows/{workflow.name}':\n", 1)[1]
        listed = set(re.findall(r"\A((?:        - .+\n)+)", locked)[0].replace("        - ", "").replace("'", "").split())
        assert uses == listed, workflow.name
        assert all(re.fullmatch(r"[\w./-]+@(?:verify/)?v\d+\.\d+\.\d+", u) for u in uses), uses


def test_testing_doc_and_the_shim_name_the_ci_suite():
    testing = (ROOT / "docs" / "testing.md").read_text(encoding="utf-8")
    line = next((ln for ln in testing.splitlines() if "test-cmd.json" in ln and "scripts/ci/maxapp" in ln), "")
    assert ci_suite.SUITE in line
    assert "## CI" in testing.splitlines() and "### CI-only skips" in testing.splitlines()
    assert testcmd.is_remote_command(f"{ROOT}/scripts/ci/maxapp remote --timeout 40 '{ci_suite.SUITE}'")


# --- ci_suite ------------------------------------------------------------------------------------------------------

SHIM = ROOT / "scripts" / "ci" / "maxapp"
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


def job(conclusion: str = "success", pytest: str | None = "success") -> dict:
    steps = [{"name": "Set up job", "status": "completed", "conclusion": "success"}]
    if pytest is not None:
        steps.append({"name": "pytest", "status": "completed", "conclusion": pytest})
    return {"name": "unit", "databaseId": 101, "conclusion": conclusion, "status": "completed", "url": "https://x/job/unit", "steps": steps}


def lint(conclusion: str = "success", ruff: str = "success") -> dict:
    return {"name": "lint-and-type", "databaseId": 102, "conclusion": conclusion, "status": "completed", "url": "https://x/job/lint",
            "steps": [{"name": "ruff", "status": "completed", "conclusion": ruff}]}


def view(jobs: list, conclusion: str = "success", status: str = "completed") -> dict:
    return {"status": status, "conclusion": conclusion, "attempt": 1, "jobs": jobs, "url": RUN_URL, "headSha": "abc"}


def run_entry(rid: int = 900, path: str = ".github/workflows/ci.yml", created: str = "2026-12-08T10:00:00Z") -> dict:
    return {"id": rid, "path": path, "created_at": created}


def green_scenario() -> dict:
    return {"runs": [run_entry()], "views": [view([lint(), job()])],
            "logs": {"101": log("91 passed, 1 skipped in 12.00s", ("SKIPPED tests/a.py::t - why",))}}


def red_scenario(unit: dict, text: str) -> dict:
    return {**green_scenario(), "views": [view([lint(), unit], "failure")], "logs": {"101": text}}


def test_green_run_prints_the_summary(tmp_path):
    rig = Rig(tmp_path, green_scenario())
    res = rig.suite()
    assert res.returncode == 0, res.stderr
    assert "ci_suite: run " + RUN_URL in res.stderr
    parsed = testcmd.parse_output(res.stdout, res.returncode)
    assert (parsed["passed"], parsed["failed"], parsed["skipped"]) == (91, 0, 1)
    assert parsed["skipped_names"] == ["tests/a.py::t"]
    assert "\x1b" not in res.stdout and "2026-12-08T" not in res.stdout
    assert res.stdout.splitlines()[-1] == "91 passed, 1 skipped in 12.00s"
    assert rig.pushed_sha() == rig.sha
    assert not rig.real_argv()


@pytest.mark.parametrize("gh", [{"escape": True}, {"old_gh": True}], ids=["escape-refused", "old-gh"])
def test_red_run_lists_failures_with_either_gh(tmp_path, gh):
    sc = {**red_scenario(job("failure"), log("1 failed, 4 passed in 3.00s", ("FAILED tests/b.py::boom - assert 1 == 2",))), **gh}
    rig = Rig(tmp_path, sc)
    res = rig.suite()
    assert res.returncode == 1 and not rig.real_argv(), res.stderr
    assert testcmd.parse_output(res.stdout, res.returncode)["names"] == ["tests/b.py::boom"]


@pytest.mark.parametrize("pytest_step", ["cancelled", "failure"])
def test_pytest_step_without_a_summary_is_an_error(tmp_path, pytest_step):
    sc = red_scenario(job("timed_out", pytest=pytest_step), "2026-12-08T10:00:00.1234567Z started\n")
    res = Rig(tmp_path, sc).suite()
    assert res.returncode == 1
    assert "ERROR ci::unit - timed_out, no pytest summary: https://x/job/unit" in res.stdout


@pytest.mark.parametrize("pytest_step", [None, "skipped"])
def test_a_setup_failure_before_pytest_falls_back(tmp_path, pytest_step):
    sc = red_scenario(job("failure", pytest=pytest_step), "2026-12-08T10:00:00.1234567Z checkout failed\n")
    res = Rig(tmp_path, sc, FAKE_MAXAPP_RC="3").suite()
    assert res.returncode == 3
    assert "unit failed before pytest; running maxapp on mxn" in res.stderr
    assert "ERROR ci::unit" not in res.stdout


def test_a_red_lint_job_is_an_error_over_a_green_suite(tmp_path):
    sc = {**green_scenario(), "views": [view([lint("failure", ruff="failure"), job()], "failure")]}
    res = Rig(tmp_path, sc).suite()
    assert res.returncode == 1
    assert "ERROR ci::lint-and-type - failure: https://x/job/lint" in res.stdout
    assert res.stdout.splitlines()[-1] == "91 passed, 1 skipped, 1 error in 12.00s"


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


# --- claude_md -----------------------------------------------------------------------------------------------------

def test_no_root_claude_md():
    assert not (ROOT / "CLAUDE.md").exists()


def test_contributor_claude_md_in_dot_claude():
    text = (ROOT / ".claude" / "CLAUDE.md").read_text()
    assert "Read and follow [AGENTS.md](../AGENTS.md) before doing anything in this repository." in text
    assert (ROOT / ".claude" / "../AGENTS.md").resolve() == (ROOT / "AGENTS.md").resolve()
    assert (ROOT / "AGENTS.md").is_file()


# --- min_python ----------------------------------------------------------------------------------------------------

ROOTS = ("skills", "scripts", "tools")
COMPILE = """import json, pathlib, sys
bad = []
for root in sys.argv[1:]:
    for p in sorted(pathlib.Path(root).rglob("*.py")):
        try:
            compile(p.read_bytes(), str(p), "exec", dont_inherit=True)
        except SyntaxError as e:
            bad.append(f"{p}:{e.lineno}: {e.msg}")
print(json.dumps({"version": list(sys.version_info[:2]), "files": sum(1 for r in sys.argv[1:] for _ in pathlib.Path(r).rglob("*.py")), "bad": bad}))
"""


def minimum():
    m = re.search(r'^requires-python\s*=\s*">=\s*(\d+)\.(\d+)', (ROOT / "pyproject.toml").read_text(), re.M)
    assert m, "pyproject.toml declares no requires-python = \">=X.Y\""
    return int(m.group(1)), int(m.group(2))


def test_every_script_compiles_on_the_minimum_python():
    if shutil.which("uv") is None:
        pytest.skip("uv is not on PATH; it runs the minimum Python")
    want = minimum()
    env = {k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "UV_PYTHON")}
    cmd = ["uv", "run", "--no-project", "--python", "%d.%d" % want, "python", "-I", "-c", COMPILE, *ROOTS]
    proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
    if proc.returncode and "Traceback" not in proc.stderr:
        pytest.skip(f"uv could not run Python {want[0]}.{want[1]} (install it, or give uv network to fetch it): {proc.stderr.strip()[-300:]}")
    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout.strip().splitlines()[-1])
    assert tuple(got["version"]) == want and got["files"] > 0
    assert got["bad"] == [], f"these files do not compile on Python {want[0]}.{want[1]}: {got['bad']}"


# --- ruff ----------------------------------------------------------------------------------------------------------

def ruff_binary():
    p = Path(sysconfig.get_path("scripts")) / ("ruff.exe" if sys.platform == "win32" else "ruff")
    return p if p.is_file() else None


def test_ruff_check_passes_1360():
    ruff = ruff_binary()
    if ruff is None:
        pytest.skip("ruff is not installed in this Python environment; run the suite through `uv run --group dev` (#1360)")
    proc = subprocess.run([str(ruff), "check", "--no-cache", "--output-format", "concise"], cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, f"uv run ruff check failed (exit {proc.returncode}):\n{proc.stdout[-8000:]}\n{proc.stderr[-2000:]}"


def test_ruff_flags_an_unannotated_function_1360(tmp_path):
    ruff = ruff_binary()
    if ruff is None:
        pytest.skip("ruff is not installed in this Python environment; run the suite through `uv run --group dev` (#1360)")
    bad = tmp_path / "bad.py"
    bad.write_text("def f(x):\n    return x\n", encoding="utf-8")
    proc = subprocess.run([str(ruff), "check", "--no-cache", "--config", str(ROOT / "pyproject.toml"), "--output-format", "concise", str(bad)], cwd=tmp_path, capture_output=True, text=True, timeout=300)
    assert proc.returncode == 1 and "ANN001" in proc.stdout, proc.stdout + proc.stderr


# --- ty ------------------------------------------------------------------------------------------------------------

def ty_binary():
    p = Path(sysconfig.get_path("scripts")) / ("ty.exe" if sys.platform == "win32" else "ty")
    return p if p.is_file() else None


def test_ty_check_passes_1356():
    ty = ty_binary()
    if ty is None:
        pytest.skip("ty is not installed in this Python environment; run the suite through `uv run --group dev` (#1356)")
    proc = subprocess.run([str(ty), "check", "--python", sys.prefix, "--output-format", "concise", "--no-progress"], cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, f"uv run ty check failed (exit {proc.returncode}):\n{proc.stdout[-8000:]}\n{proc.stderr[-2000:]}"


def test_ty_check_passes_with_pythonpath_at_the_root_1360(monkeypatch):
    """pt_review's seam rerun sets PYTHONPATH; sibling imports in tests/bench and tests/regression must still resolve."""
    monkeypatch.setenv("PYTHONPATH", str(ROOT))
    test_ty_check_passes_1356()


@pytest.mark.parametrize("path", ["skills/subagent-driven-development/probes/probe_run.py", "tests/e2e/harness.py", "tests/regression/test_fleet_package_review.py", "bench/experiments/common.py", "skills/subagent-driven-development/scripts/plan_tools.py"])
def test_every_ty_checked_path_requires_the_unit_layer_1356(path):
    assert "unit" in tl.layers_for([path])


# --- pyproject -----------------------------------------------------------------------------------------------------

tomllib = pytest.importorskip("tomllib")  # Python 3.11+
REPO = Path(__file__).resolve().parents[2]


def _toml(name: str) -> dict:
    return tomllib.loads((REPO / name).read_text(encoding="utf-8"))


def _names(reqs) -> set:
    return {re.split(r"[<>=!~\[; ]", r, maxsplit=1)[0].lower() for r in reqs if isinstance(r, str)}


def test_dev_group_holds_pytest_and_xdist():
    assert {"pytest", "pytest-xdist"} <= _names(_toml("pyproject.toml")["dependency-groups"]["dev"])


def test_project_table_is_virtual_with_a_fixed_version():
    data = _toml("pyproject.toml")
    project = data["project"]
    assert project["name"] == "superlite"
    assert project["requires-python"] == ">=3.10"
    assert project["version"] == "0.0.0"
    assert "dynamic" not in project
    assert "build-system" not in data


def test_pytest_settings_keep_tests_and_register_markers():
    ini = _toml("pyproject.toml")["tool"]["pytest"]["ini_options"]
    assert ini["testpaths"] == ["tests"]
    assert "addopts" not in ini
    assert {"slow", "live"} <= {m.split(":", 1)[0].strip() for m in ini["markers"]}


def test_lock_matches_pyproject():
    lock = _toml("uv.lock")
    assert lock["requires-python"] == ">=3.10"
    pkgs = {p["name"]: p for p in lock["package"]}
    assert {"pytest", "pytest-xdist"} <= set(pkgs)
    root = pkgs["superlite"]
    assert root["source"] == {"virtual": "."}
    assert root["version"] == "0.0.0"
    assert {"pytest", "pytest-xdist"} <= {d["name"] for d in root["dev-dependencies"]["dev"]}


def _exact_pin(name: str) -> str:
    pins = [d for d in _toml("pyproject.toml")["dependency-groups"]["dev"] if re.match(rf"{name}\s*[=<>~!]", d)]
    assert len(pins) == 1, f"dev group entries for {name}: {pins}"
    m = re.fullmatch(rf"{name}==(\d+(?:\.\d+)*)", pins[0])
    assert m, f"{pins[0]}: the dev group pins {name} with an exact =="
    return m.group(1)


def _assert_locked_at_pin(name: str) -> None:
    pkgs = {p["name"]: p for p in _toml("uv.lock")["package"]}
    assert pkgs[name]["version"] == _exact_pin(name)
    assert name in {d["name"] for d in pkgs["superlite"]["dev-dependencies"]["dev"]}


def test_dev_group_pins_ty_1356():
    _assert_locked_at_pin("ty")


def test_dev_group_pins_ruff_1360():
    _assert_locked_at_pin("ruff")


def test_ty_config_1356():
    data = _toml("pyproject.toml")
    ty = data["tool"]["ty"]
    assert ty["environment"]["python-version"] == data["project"]["requires-python"].removeprefix(">=")
    assert ty["environment"]["python-platform"] == "all"
    assert ty["src"]["include"] == ["skills", "scripts", "tests", "bench", "tools", "src", "hooks/_entry.py"]
    assert ty["rules"] == {"dynamic-function-decorator-return": "error", "missing-type-argument": "error", "possibly-unresolved-reference": "warn", "unsound-return": "error"}  # the strict-like set (#1360)
    assert ty["analysis"]["return-type-inference"] == "always"
    (override,) = ty["overrides"]
    assert override["include"] == ["tests/**"]
    assert set(override["rules"].values()) == {"ignore"}
    assert {"missing-type-argument", "unsound-return"} <= set(override["rules"])
    kept = {"invalid-syntax", "missing-argument", "unknown-argument", "too-many-positional-arguments", "not-callable", "invalid-raise", "import-not-found", "unresolved-import", "unresolved-reference", "possibly-unresolved-reference", "not-iterable", "index-out-of-bounds"}
    assert not kept & set(override["rules"])


def test_ruff_config_1360():
    ruff = _toml("pyproject.toml")["tool"]["ruff"]
    assert ruff["lint"]["select"] == ["ANN", "PYI"]
    assert "ANN" in ruff["lint"]["per-file-ignores"]["tests/**"]
    assert ruff["include"][0] == "skills/**/*.py"
    assert "bench/tasks" in ruff["extend-exclude"]
    assert "format" not in ruff  # no format gate (#1360)


def test_full_run_passes_no_path():
    assert testcmd.python_full_args(REPO) == []


# --- renovate ------------------------------------------------------------------------------------------------------

def test_renovate_json_targets_the_dev_group_1359():
    cfg = json.loads((ROOT / "renovate.json").read_text(encoding="utf-8"))
    assert cfg["extends"] == ["config:recommended"]
    assert cfg["enabledManagers"] == ["pep621", "github-actions"]
    (off, dev, age) = cfg["packageRules"]
    assert age["matchManagers"] == ["github-actions"] and age["minimumReleaseAge"] == "7 days"
    assert off["enabled"] is False and off["matchManagers"] == ["pep621"]
    assert dev["matchManagers"] == ["pep621"] and dev["matchDepTypes"] == ["dependency-groups"] and dev["enabled"] is True
    assert dev["rangeStrategy"] == "update-lockfile"
    assert "automerge" not in json.dumps(cfg)


# --- models --------------------------------------------------------------------------------------------------------

def test_output_tps_measured():
    models = predict.load_models()
    assert {k: m["output_tps"] for k, m in models["models"].items()} == {
        "opus": 117, "sonnet": 148, "fable": 117, "mythos": 117, "haiku": 194}
    assert models["output_tps_measured"] == "2026-12-08"


# --- pi ------------------------------------------------------------------------------------------------------------

def test_pi_extension_node_suite():
    node = shutil.which("node")
    if not node:
        pytest.skip("node missing")
    out = subprocess.run([node, "--version"], capture_output=True, text=True).stdout
    m = re.match(r"v(\d+)", out.strip())
    if not m or int(m.group(1)) < 24:
        pytest.skip("node < 24")
    r = subprocess.run(
        [node, "--test", "tests/pi/test_pi_extension.mjs"],
        cwd=ROOT, capture_output=True, text=True,
    )
    assert r.returncode == 0, r.stdout + r.stderr


# --- manifests -----------------------------------------------------------------------------------------------------

def _read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def test_version_bump_lists_only_existing_files():
    files = json.loads(_read(".version-bump.json"))["files"]
    assert [f["path"] for f in files if not (ROOT / f["path"]).is_file()] == []
    assert [f["path"] for f in files] == [
        "package.json", ".claude-plugin/plugin.json", ".claude-plugin/marketplace.json",
    ]


def test_package_json_has_no_main_and_keeps_pi():
    pkg = json.loads(_read("package.json"))
    assert "main" not in pkg
    assert pkg["type"] == "module"
    assert pkg["pi"] == {"extensions": ["./.pi/extensions/superlite.ts"], "skills": ["./skills"]}


# --- evals ---------------------------------------------------------------------------------------------------------

EVALS = ROOT / "evals"
CASES = {"brainstorm-first", "setup-report", "debug-flow", "brainstorm-coverage",
         "ai-asks-once", "ai-bounded-quiet", "feature-routing", "mvp-routing", "refactor-routing",
         "research-delegation"}
PROMPT_KEYS = {"schema_version", "name", "description", "tags", "plugins", "runs", "expected_outcome", "model",
               "max_turns", "timeout_seconds", "allowed_tools", "append_system_prompt", "env"}
GRADER_TYPES = {"regex", "tool_used", "tool_order", "file_exists", "llm", "baseline"}


def parse_lines(text: str) -> dict:
    out = {}
    for line in text.splitlines():
        if ":" in line and not line.lstrip().startswith("#"):
            key, _, value = line.strip().partition(":")
            out[key.strip()] = value.strip().strip("\"'")
    return out


def frontmatter(path: Path) -> dict:
    text = path.read_text()
    if not text.startswith("---\n"):
        return {}
    return parse_lines(text.split("---\n")[1])


def case_dirs():
    return sorted(p for p in EVALS.iterdir() if p.is_dir() and ((p / "prompt.md").exists() or (p / "case.yaml").exists()))


def test_every_case_has_prompt_and_grader():
    dirs = case_dirs()
    assert {p.name for p in dirs} == CASES
    for d in dirs:
        assert (d / "prompt.md").exists(), d
        assert list((d / "graders").glob("*.md")), d


def test_frontmatter_keys_are_known():
    for d in case_dirs():
        assert set(frontmatter(d / "prompt.md")) <= PROMPT_KEYS, d
        for g in (d / "graders").glob("*.md"):
            assert frontmatter(g).get("type") in GRADER_TYPES, g
        settings = frontmatter(d / "prompt.md") if not (d / "case.yaml").exists() else parse_lines((d / "case.yaml").read_text())
        assert settings["model"] == "sonnet", d
        assert settings["runs"] == ("3" if d.name == "debug-flow" else "2"), d


def test_scaffold_scripts_are_executable_bash(tmp_path):
    scripts = sorted(EVALS.glob("*/scaffold.sh"))
    assert {s.parent.name for s in scripts} == {"setup-report", "debug-flow", "brainstorm-coverage", "ai-asks-once",
                                                     "ai-bounded-quiet", "feature-routing", "mvp-routing",
                                                     "refactor-routing", "research-delegation"}
    for s in scripts:
        assert s.read_text().startswith("#!/usr/bin/env bash")
        assert os.access(s, os.X_OK), s
        assert subprocess.run(["bash", "-n", str(s)]).returncode == 0
        work = tmp_path / s.parent.name
        work.mkdir()
        subprocess.run([str(s)], cwd=work, check=True)
        assert (work / "pyproject.toml").exists()
        assert (work / "tests").is_dir()
    debug = tmp_path / "debug-flow"
    assert "return 28" in (debug / "src/calc/core.py").read_text()
    assert "2024" in (debug / "tests/test_core.py").read_text()
    assert "pythonpath" in (debug / "pyproject.toml").read_text()
    assert (tmp_path / "setup-report/src/app/__init__.py").exists()
    for name in ("ai-asks-once", "ai-bounded-quiet", "feature-routing"):
        assert (tmp_path / name / "src/notes/cli.py").exists(), name
        assert 'version = "1.2.3"' in (tmp_path / name / "pyproject.toml").read_text(), name
    mvp = tmp_path / "mvp-routing"
    assert 'name = "readinglist"' in (mvp / "pyproject.toml").read_text()
    assert not (mvp / "src").exists()
    refactor = tmp_path / "refactor-routing"
    assert 'name = "orders"' in (refactor / "pyproject.toml").read_text()
    report = (refactor / "src/orders/report.py").read_text()
    assert "def invoice_total" in report and "def quote_total" in report
    assert (refactor / "tests/test_report.py").exists()


def test_runner_flags():
    text = (ROOT / "scripts/evals.sh").read_text()
    for flag in ("--trust-plugin", "--no-publish", "--scaffold", "--judge-model haiku", "--max-cost-usd",
                 "--json evals/results/last.json"):
        assert flag in text, flag
    assert "evals/results/" in (ROOT / ".gitignore").read_text().splitlines()
    assert os.access(ROOT / "scripts/evals.sh", os.X_OK)


# --- evals_retry ---------------------------------------------------------------------------------------------------

def case(name, score, runs):
    agg = {} if score is None else {"score": score}
    return {"name": name, "aggregates": agg, "arms": {"with": [{"passed": p} for p in runs]}}


def result(cases, partial=False, threshold=1.0):
    return {"partial": partial, "suite": {"threshold": threshold}, "cases": cases}


def test_disagreeing_cases_are_retried():
    r = result([case("a", 0.5, [True, False]), case("ok", 1.0, [True, True]), case("b", 0.5, [False, True])])
    assert evals_retry.retry_cases(r) == (["a", "b"], "")


# --- layers --------------------------------------------------------------------------------------------------------

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "test_layers.py"
FILES = ["hooks/x", "hooks/session-start", "skills/a/SKILL.md", "agents/a.md", "commands/a.md",
         "tests/e2e/harness.py", "evals/c/prompt.md"]


def git(root, *args):
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    git(root, "config", "user.email", "a@b.c")
    git(root, "config", "user.name", "t")
    for f in FILES:
        p = root / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x\n")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "init")
    return root


DEFAULT = object()


def store_file(root):
    """The tmp store every cli() call of one test shares (beside the repo, so a worktree sibling shares it too)."""
    return Path(root).parent / "layer-store" / "test-layers.json"


def cli(root, *args, stdin="", env=None, state=DEFAULT):
    """Run the script with --root and --state; state=None leaves the default store (the git common dir's)."""
    e = {**os.environ, "SUPERLITE_TEST_LAYERS": ""}
    e.update(env or {})
    extra = [] if state is None else ["--state", str(store_file(root) if state is DEFAULT else state)]
    return subprocess.run([sys.executable, str(SCRIPT), *args, "--root", str(root), *extra], input=stdin,
                          capture_output=True, text=True, env=e)


def stale_names(root, **kw):
    """The layers `check` names: the first word of each output line."""
    return [line.split()[0] for line in cli(root, "check", **kw).stdout.splitlines()]


def stamp_all(root, **kw):
    for layer in ("unit", "headless", "tui", "evals", "bench"):
        assert cli(root, "stamp", layer, "--ruling", "r", **kw).returncode == 0


def test_layers_for_matrix():
    assert tl.layers_for(["hooks/session-start"]) == ["unit", "headless", "tui", "bench"]
    assert tl.layers_for(["skills/brainstorming/SKILL.md"]) == ["headless", "evals", "bench"]
    assert tl.layers_for(["docs/testing.md"]) == []
    keyword = "+ set CLAUDE_CODE_" "FORK_SUBAGENT=0"  # split: the tui layer scans this file for the whole word
    assert tl.layers_for(["README.md"], {"README.md": keyword}) == ["tui"]
    assert tl.layers_for(["tests/scripts/test_x.py"]) == ["unit"]
    assert tl.layers_for(["agents/implementer.md"]) == ["headless", "evals", "bench"]
    assert tl.layers_for(["evals/c/graders/g.md"]) == ["evals"]


def test_change_after_stamp_is_stale(repo):
    stamp_all(repo)
    with open(repo / "hooks" / "session-start", "a") as f:
        f.write("more\n")
    assert stale_names(repo) == ["unit", "headless", "tui", "bench"]


def test_hook_blocks_with_layers_and_commands(repo):
    stamp_all(repo)
    (repo / "agents" / "a.md").write_text("changed\n")
    r = cli(repo, "check", "--hook", stdin=json.dumps({"stop_hook_active": False, "cwd": str(repo)}))
    assert r.returncode == 0
    out = json.loads(r.stdout.strip())
    assert out["decision"] == "block"
    assert "headless" in out["reason"]
    assert "python3 scripts/test_layers.py run headless" in out["reason"]
    assert out["reason"].endswith(" (status: python3 scripts/test_layers.py status)")


def test_run_stamps_only_green_layers(repo):
    r = cli(repo, "run", "unit", "headless", "--command-override", "unit=true", "headless=false")
    assert r.returncode == 1
    assert "unit: green" in r.stdout and "headless: red" in r.stdout
    stale = stale_names(repo)
    assert "unit" not in stale and "headless" in stale


def write_manifests(root, version, name="x", spaced=False):
    sep = ' :  ' if spaced else ': '
    plugin = f'{{"name": "{name}", "version"{sep}"{version}"}}\n'
    files = {".claude-plugin/plugin.json": plugin, ".claude-plugin/marketplace.json": plugin.replace('"x"', '"m"'),
             "package.json": plugin}
    for path, text in files.items():
        (root / path).parent.mkdir(exist_ok=True)
        (root / path).write_text(text)


def hashes(root):
    return {layer: tl.layer_hash(layer, root) for layer in ("unit", "headless", "tui", "evals", "bench")}


def test_version_only_change_keeps_hashes(repo):
    write_manifests(repo, "1.0.0")
    before = hashes(repo)
    plugin_digest = tl.layer_digests("headless", repo)[".claude-plugin/plugin.json"]
    assert plugin_digest == hashlib.sha256(b'{"name": "x", "version": ""}\n').hexdigest()
    write_manifests(repo, "1.0.1")
    assert hashes(repo) == before
    write_manifests(repo, "1.0.2", spaced=True)
    assert hashes(repo) == before
    assert all(tl.is_manifest(p) for p in (".claude-plugin/plugin.json", ".codex-plugin/plugin.json", "package.json"))
    assert not any(tl.is_manifest(p) for p in ("sub/package.json", ".claude-plugin/sub/x.json", "hooks/hooks.json",
                                               "gemini-extension.json"))  # removed by B297 (#1058)


def test_bench_matrix():
    for path in ("hooks/x", "skills/a/SKILL.md", "agents/a.md", "commands/c.md", ".claude-plugin/plugin.json",
                 "tools/bench/bench_run.py", "bench/capabilities/weights.json",
                 "bench/harness.py", "bench/taskmetrics.py"):
        assert tl.matches("bench", path), path
    for path in ("skills/x/scripts/y.py", "docs/x.md", "scripts/x.py", "bench/capabilities/baseline.json"):
        assert not tl.matches("bench", path), path


BASE = {"scripts/x.py": "x\n", "scripts/own.py": "o\n"}
OVERRIDE = {"unit": "unit=true", "headless": "headless=true", "tui": "tui=true", "evals": "evals=true"}


@pytest.fixture(autouse=True)
def no_fleet(monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)


def put(root, files):
    for path, data in files.items():
        p = Path(root) / path
        if data is None:
            p.unlink()
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data if isinstance(data, bytes) else data.encode())


def commit(root, files, msg):
    put(root, files)
    git(root, "add", "-A")
    git(root, "commit", "-qm", msg)


def head(root):
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True).stdout.strip()


def set_origin(root, commit_sha, name="main", symbolic=True):
    git(root, "update-ref", f"refs/remotes/origin/{name}", commit_sha)
    if symbolic:
        git(root, "symbolic-ref", "refs/remotes/origin/HEAD", f"refs/remotes/origin/{name}")


def move_main(root, base, files):
    """Commit the main-side change in a scratch worktree off base and point origin/main at it."""
    wt = Path(root).parent / "scratch-wt"
    git(root, "worktree", "add", "-q", "-b", "scratch", str(wt), base)
    commit(wt, files, "main")
    sha = head(wt)
    git(root, "worktree", "remove", "--force", str(wt))
    git(root, "branch", "-D", "scratch")
    set_origin(root, sha)


def green(root, *layers):
    stamp_all(root)
    for layer in layers or ("unit",):
        assert cli(root, "run", layer, "--command-override", OVERRIDE[layer]).returncode == 0


def scene(root, main_files, base_files=None, rebase=True, layers=None):
    """base commit, one own commit, green runs, main moves, one real rebase."""
    commit(root, {**BASE, **(base_files or {})}, "base")
    base = head(root)
    commit(root, {"scripts/own.py": "own\n"}, "own")
    green(root, *(layers or ("unit",)))
    move_main(root, base, main_files)
    if rebase:
        git(root, "rebase", "-q", "origin/main")
    return base


def line(root, layer):
    return next(ln for ln in cli(root, "status").stdout.splitlines() if ln.startswith(layer + " "))


def test_rebase_onto_newer_main_stays_green(repo):
    scene(repo, {"scripts/x.py": "main\n", "tests/scripts/test_new.py": "def test_a(): pass\n"})
    r = cli(repo, "check")
    assert (r.returncode, r.stdout) == (0, "")
    ln = line(repo, "unit")
    assert ln.startswith("unit green ") and ln.endswith("(2 files as on origin/main)")


def running_override(pid=None):
    part = f" (pid {pid} still running)" if pid else ""
    return (f"printf 'tests: no result yet after 540 s{part}; run again: sl run_tests --wait /x/s.json\\n' >&2; exit 2")


def test_no_result_is_running_not_red(repo):
    p = subprocess.Popen(["sleep", "30"])
    try:
        r = cli(repo, "run", "unit", "--command-override", "unit=" + running_override(p.pid))
        assert r.returncode == 4
        assert "unit: running" in r.stdout and "sl run_tests --wait /x/s.json" in r.stdout
        assert "unit: red" not in r.stdout
        assert "unit running run in progress" in cli(repo, "status").stdout.splitlines()
        assert "unit" not in stale_names(repo)
    finally:
        p.kill()
        p.wait()
    assert "unit" in stale_names(repo)


def record(root, layer="evals"):
    return real_store.stamp_of(store_file(root), layer, tl.layer_hash(layer, root))


def test_stamp_records_ruling_time_and_red_626(repo):
    r = cli(repo, "stamp", "evals", "--ruling", "judge flake", "--red", "brainstorm-coverage", "debug-flow")
    assert r.returncode == 0, r.stderr
    rec = record(repo)
    assert rec["ruling"] == "judge flake"
    assert rec["red"] == ["brainstorm-coverage", "debug-flow"]
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", rec["at"])
    assert r.stdout.strip() == "evals: stamped (red: brainstorm-coverage, debug-flow)"


# --- layer_store ---------------------------------------------------------------------------------------------------

SCRIPT_layer_store = Path(__file__).resolve().parents[2] / "scripts" / "layer_store.py"


@pytest.fixture
def ls():
    """The layer_store module under test, loaded from its file."""
    spec = importlib.util.spec_from_file_location("layer_store", SCRIPT_layer_store)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["layer_store"] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def s(tmp_path):
    return tmp_path / "store" / "test-layers.json"


def test_record_then_green(ls, s):
    ls.record_green(s, "unit", "h1", {"a.py": "1"})
    assert ls.is_green(s, "unit", "h1") is True
    assert ls.is_green(s, "unit", "h2") is False
    assert ls.is_green(s, "tui", "h1") is False


WRITER = """
import importlib.util, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location("layer_store", sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
store, layer = Path(sys.argv[2]), sys.argv[3]
for i in range(40):
    m.record_green(store, layer, layer + str(i), {})
    m.start_run(store, layer, "d", i + 1)
"""


def test_concurrent_writers_keep_every_entry(ls, s):
    procs = [subprocess.Popen([sys.executable, "-c", WRITER, str(SCRIPT_layer_store), str(s), layer]) for layer in ("a", "b", "c")]
    assert [p.wait() for p in procs] == [0, 0, 0]
    for layer in ("a", "b", "c"):
        assert ls.is_green(s, layer, layer + "39")
        assert ls.is_green(s, layer, layer + "0")
        assert layer in json.loads((s.parent / "running.json").read_text())


# --- typing_run ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("value", [5, ["plan.md"]])
def test_non_string_stable_plan_is_kept_raw_1360(tmp_path, monkeypatch, value):
    (tmp_path / "stable.json").write_text(json.dumps({"plan": value}), encoding="utf-8")
    monkeypatch.setattr(run_tests.state, "default_dir", lambda: tmp_path)
    assert run_tests.stable_plan() == value
    with pytest.raises(TypeError):
        run_tests.task_plan(argparse.Namespace(plan=None))


# --- typing_finish -------------------------------------------------------------------------------------------------

def test_log_auto_never_raises_on_a_malformed_first_stop(monkeypatch):
    from superlite.feedback import cli as feedback
    added = []
    monkeypatch.setattr(feedback, "version", lambda: "0")
    monkeypatch.setattr(feedback, "add_auto", lambda *a, **k: added.append(a) or True)
    assert finish.log_auto([("rule-block",), ("no-result", "run_tests", "t")]) == 1
    assert added == [("run_tests", "no-result", "t", "0")]


# --- stdout guard --------------------------------------------------------------------------------------------------

def test_finish_survives_a_redirected_stdout(tmp_path):
    ledger, log = tmp_path / "progress.md", tmp_path / "incidents.jsonl"
    ledger.write_text("", encoding="utf-8")
    log.write_text("", encoding="utf-8")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = finish.main(["--ledger", str(ledger), "--log", str(log), "--trailer", "bad"])
    assert code == 2
    assert buf.getvalue().startswith("finish:")
