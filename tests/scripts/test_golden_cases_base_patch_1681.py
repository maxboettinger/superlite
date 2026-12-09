# tests/scripts/test_golden_cases_base_patch_1681.py
import os, re, subprocess, sys
from pathlib import Path
import pytest
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import golden_case  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
IDS = ["typical", "small"]
CLEAN = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}


def _missing_commit(sha, root):
    cp = subprocess.run(["git", "rev-parse", "--is-shallow-repository"], cwd=root, env={**CLEAN, "GIT_CEILING_DIRECTORIES": str(root.parent)}, capture_output=True, text=True)
    if cp.returncode != 0:
        pytest.skip("not a git repository")
    if cp.stdout.strip() == "true":
        pytest.skip(f"{sha} not in this shallow clone")
    pytest.fail(f"{sha} missing in a full clone")


def test_missing_commit_skips_without_a_git_repo(tmp_path):
    root = tmp_path / "copy"
    root.mkdir()
    with pytest.raises(pytest.skip.Exception):
        _missing_commit("abc123", root)


@pytest.mark.parametrize("cid", IDS)
def test_cases_carry_the_no_result_fix(cid):
    text = golden_case.load(ROOT / "bench/golden" / cid)["base_patch"]
    assert re.findall(r"^diff --git a/(\S+) b/", text, re.M) == ["tests/scripts/test_run_tests_no_result_trace.py"]
    lines = text.splitlines()
    assert '+    assert inc["command"] == cmd[:300]' in lines
    assert '+    assert inc["target"] == f"no test count; exit 0 from `{cmd[:200]}`; log {log}"' in lines


@pytest.mark.parametrize("cid", IDS)
@pytest.mark.parametrize("which", ["base", "merge"])
def test_base_patch_applies_at_base_and_merge(cid, which, tmp_path):
    case = golden_case.load(ROOT / "bench/golden" / cid)
    sha = case[which]
    if subprocess.run(["git", "cat-file", "-e", f"{sha}^{{commit}}"], cwd=ROOT, env=CLEAN).returncode != 0:
        _missing_commit(sha, ROOT)
    env = {**CLEAN, "GIT_INDEX_FILE": str(tmp_path / "idx")}
    subprocess.run(["git", "read-tree", sha], cwd=ROOT, env=env, check=True)
    cp = subprocess.run(["git", "apply", "--cached", "--check", "-"], cwd=ROOT, env=env, input=case["base_patch"], text=True, capture_output=True)
    assert cp.returncode == 0, cp.stderr


def test_release_doc_names_base_patch():
    doc = (ROOT / "docs/release.md").read_text()
    sec = doc.split("## Golden cases", 1)[1].split("\n## ", 1)[0]
    assert "`base_patch`" in sec and "#1681" in sec
