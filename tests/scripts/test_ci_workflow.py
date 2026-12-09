"""CI workflow: the version-only rule of scripts/ci_version_only.py and the pins and permissions of .github/workflows/ci.yml."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "ci_version_only.py"
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"

BUMP = {"files": [{"path": "package.json", "field": "version"}, {"path": ".claude-plugin/plugin.json", "field": "version"}]}


def git(repo, *args):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    env.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True, env=env).stdout


def write(repo, rel, data):
    p = repo / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(data if isinstance(data, str) else json.dumps(data, indent=2) + "\n", encoding="utf-8")


def commit(repo, msg="c"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", msg)


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q", "-b", "feature")
    write(r, ".version-bump.json", BUMP)
    write(r, "package.json", {"name": "x", "version": "1.0.0", "description": "d"})
    write(r, ".claude-plugin/plugin.json", {"name": "x", "version": "1.0.0"})
    write(r, "README.md", "hi\n")
    commit(r, "base")
    return r


def run(repo, tmp_path, event="push", ref="feature", default="main", output=True):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GITHUB_") and k != "CI_DEFAULT_BRANCH"}
    env.update(GITHUB_EVENT_NAME=event, GITHUB_REF_NAME=ref, CI_DEFAULT_BRANCH=default)
    out = tmp_path / "out.txt"
    out.unlink(missing_ok=True)
    if output:
        env["GITHUB_OUTPUT"] = str(out)
    proc = subprocess.run([sys.executable, str(SCRIPT)], cwd=repo, env=env, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    text = out.read_text(encoding="utf-8") if output and out.exists() else proc.stdout
    return text.strip()


def bump(repo, version="1.0.1"):
    write(repo, "package.json", {"name": "x", "version": version, "description": "d"})
    write(repo, ".claude-plugin/plugin.json", {"name": "x", "version": version})


def test_bump_skips_suite(repo, tmp_path):
    bump(repo)
    commit(repo)
    assert run(repo, tmp_path) == "suite=false"


def test_other_field_runs_suite(repo, tmp_path):
    (repo / "package.json").write_text('{"name": "x", "version": "1.0.1", "description": "e"}\n', encoding="utf-8")
    commit(repo)
    assert run(repo, tmp_path) == "suite=true"


def test_changed_allowlist_runs_suite(repo, tmp_path):
    bump(repo)
    write(repo, ".version-bump.json", {"files": BUMP["files"][:1]})
    commit(repo)
    assert run(repo, tmp_path) == "suite=true"


def test_mode_change_runs_suite(repo, tmp_path):
    bump(repo)
    os.chmod(repo / "package.json", 0o755)
    commit(repo)
    assert run(repo, tmp_path) == "suite=true"


def test_other_file_runs_suite(repo, tmp_path):
    bump(repo)
    write(repo, "README.md", "changed\n")
    commit(repo)
    assert run(repo, tmp_path) == "suite=true"


def test_default_branch_and_pull_request_run_suite(repo, tmp_path):
    bump(repo)
    commit(repo)
    assert run(repo, tmp_path, ref="main") == "suite=true"
    assert run(repo, tmp_path, event="pull_request") == "suite=true"
    assert run(repo, tmp_path, event="workflow_dispatch") == "suite=true"


def test_merge_and_root_commits_run_suite(repo, tmp_path):
    git(repo, "checkout", "-q", "-b", "side")
    write(repo, "side.txt", "s\n")
    commit(repo, "side")
    git(repo, "checkout", "-q", "feature")
    write(repo, "feat.txt", "f\n")
    commit(repo, "feat")
    git(repo, "merge", "-q", "--no-ff", "-m", "merge", "side")
    assert run(repo, tmp_path) == "suite=true"
    root = repo.parent / "root"
    root.mkdir()
    git(root, "init", "-q", "-b", "feature")
    write(root, ".version-bump.json", BUMP)
    write(root, "package.json", {"version": "1.0.0"})
    commit(root)
    assert run(root, tmp_path) == "suite=true"


def test_unreadable_json_runs_suite(repo, tmp_path):
    bump(repo)
    (repo / "package.json").write_text("{not json", encoding="utf-8")
    commit(repo)
    assert run(repo, tmp_path) == "suite=true"


def test_stdout_when_output_unset(repo, tmp_path):
    bump(repo)
    commit(repo)
    assert run(repo, tmp_path, output=False) == "suite=false"


def workflow_text():
    return WORKFLOW.read_text(encoding="utf-8")


def test_workflow_pins_and_permissions():
    text = workflow_text()
    uses = re.findall(r"^\s*(?:-\s*)?uses:\s*(.+)$", text, re.M)
    assert uses
    for u in uses:
        assert re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40} # v\d+(\.\d+)*", u.strip()), u
    assert re.search(r"^permissions: \{\}\s*$", text, re.M)
    assert re.search(r"^    permissions:\n      contents: read\n(?!      \S)", text, re.M)
    assert text.count("contents:") == 1 and not re.search(r"^\s+(?!contents)\w+: (read|write)$", text, re.M)
    assert "secrets." not in text
    assert "pull_request_target" not in text
    assert text.count("persist-credentials: false") == text.count("actions/checkout@")
    assert re.search(r"^    timeout-minutes: 15$", text, re.M)
    assert re.search(r"^\s+- name: pytest$", text, re.M)
    assert "name: unit" not in text
    assert 'shard: ["1/4", "2/4", "3/4", "4/4"]' in text
    assert "--locked" in text and "--shard ${{ matrix.shard }}\n" in text
    assert "fail-fast: false" in text


def test_workflow_sets_up_node_24_gated_like_uv():
    steps = re.split(r"^      - ", workflow_text(), flags=re.M)

    def step(name):
        found = [s for s in steps if s.startswith(f"uses: {name}@")]
        assert len(found) == 1, name
        return found[0]

    node, uv = step("actions/setup-node"), step("astral-sh/setup-uv")
    gate = "if: steps.scope.outputs.suite == 'true'"
    assert gate in node and gate in uv
    assert re.search(r"^\s+node-version: \"?24\"?$", node, re.M)
    assert "package-manager-cache: false" in node
    assert not re.search(r"^\s+cache:", node, re.M)



def test_workflow_main_runs_get_their_own_concurrency_group():
    text = workflow_text()
    block = re.search(r"^concurrency:\n((?:  .*\n)+)", text, re.M)
    assert block
    assert (
        "  group: ci-${{ github.ref != 'refs/heads/main' && github.ref || github.run_id }}\n" in block.group(1)
    )
    assert "  cancel-in-progress: true\n" in block.group(1)
