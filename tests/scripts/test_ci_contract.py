"""The CI contract: ci.yml, ci_suite.SUITE and JOB, the maxapp shim, testcmd and docs/testing.md agree."""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "skills" / "subagent-driven-development" / "scripts"))
import ci_suite  # noqa: E402
import testcmd  # noqa: E402

WORKFLOW = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
TESTING = (ROOT / "docs" / "testing.md").read_text(encoding="utf-8")
AGENTS = (ROOT / "AGENTS.md").read_text(encoding="utf-8")


def shards() -> int:
    m = re.search(r"^\s+shard: \[([^\]]+)\]\s*$", WORKFLOW, re.M)
    assert m, "ci.yml has no matrix shard list"
    values = [x.strip().strip('"') for x in m.group(1).split(",") if x.strip()]
    assert values == [f"{k}/{len(values)}" for k in range(1, len(values) + 1)], values
    return len(values)


def test_pytest_step_runs_the_suite_on_one_shard():
    n = shards()
    m = re.search(r"- name: pytest\n(?:\s+.*\n)*?\s+run: (.+)\n", WORKFLOW)
    assert m, "ci.yml has no step named pytest"
    locked = ci_suite.SUITE.replace("uv run ", "uv run --locked ", 1)
    assert m.group(1).split() == f"{locked} --shard ${{{{ matrix.shard }}}}".split()
    assert n == ci_suite.SHARDS


def test_job_name_is_the_name_ci_suite_reads():
    # No job-level name: GitHub names each shard `unit (K/N)` from its matrix value, and a skipped job shows plain `unit`.
    job = re.search(rf"^  {re.escape(ci_suite.JOB)}:\n((?:    .*\n|\n)+)", WORKFLOW, re.M)
    assert job, f"ci.yml has no job {ci_suite.JOB}"
    assert not re.search(r"^    name:", job.group(1), re.M)


def test_testing_doc_names_the_shim_and_the_suite():
    line = next((ln for ln in TESTING.splitlines() if "test-cmd.json" in ln and "scripts/ci/maxapp" in ln), "")
    assert ci_suite.SUITE in line, "docs/testing.md has no test-cmd.json line with the shim and SUITE"
    assert "## CI" in TESTING.splitlines()


def test_shim_command_is_a_remote_command_for_run_tests():
    cmd = f"{ROOT}/scripts/ci/maxapp remote --timeout 40 '{ci_suite.SUITE}'"
    assert testcmd.is_remote_command(cmd)


def test_docs_no_longer_say_renovate_gets_no_ci():
    assert "Renovate PRs get no CI" not in AGENTS
    assert "has no CI" not in TESTING


def test_docs_name_the_shard_count_and_a_ci_only_skips_list():
    n = shards()
    assert f"`unit (K/{n})`" in TESTING and f"`--shard K/{n}`" in TESTING
    assert "### CI-only skips" in TESTING.splitlines()


def test_docs_do_not_promise_a_notice_for_extra_words():
    assert "`--base-skips`) prints `ci_suite: command differs" not in TESTING
