"""#1375: finish's archive commit subject follows a conventional-commit convention when the project uses one."""
from __future__ import annotations

import json
import subprocess
import sys

import pytest

from test_finish_archive_commit_1175 import git, repo, quiet, run  # noqa: F401
from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import finish  # noqa: E402

CONVENTIONAL = "chore(superlite): archive run p"
PLAIN = "Archive run p: plan, build report and ledger"


def root_of(tmp_path):
    root = tmp_path / "r"
    root.mkdir()
    subprocess.run(["git", "-C", str(root), "init", "-q"], check=True)
    return root


def subject(root, header=None):
    plan = root / "plan.md"
    plan.write_text((f"# P\n\n**Commit:** {header}\n\n" if header else "# P\n\n") + "## Tasks\n", encoding="utf-8")
    return finish.archive_subject(str(plan), root, "p")


@pytest.mark.parametrize("header", ["fix(x): {ticket} {title}", "{type}({scope}): {title}", "feat!: {title}"])
def test_conventional_template_gives_chore_subject(tmp_path, header):
    assert subject(root_of(tmp_path), header) == CONVENTIONAL


def test_testcmd_commit_subject_counts(tmp_path):
    root = root_of(tmp_path)
    (root / ".superlite").mkdir()
    (root / ".superlite" / "test-cmd.json").write_text(json.dumps({"commit_subject": "chore: {tid} {title}"}), encoding="utf-8")
    assert subject(root) == CONVENTIONAL


@pytest.mark.parametrize("name,body", [(".commitlintrc", "{}"), (".commitlintrc.json", "{}"),
                                       ("commitlint.config.js", "module.exports = {}"),
                                       ("package.json", '{"commitlint": {}}')])
def test_commitlint_config_counts(tmp_path, name, body):
    root = root_of(tmp_path)
    (root / name).write_text(body, encoding="utf-8")
    assert subject(root) == CONVENTIONAL


@pytest.mark.parametrize("name", [".commitlintrc.yaml", ".commitlintrc.yml", ".commitlintrc.js", ".commitlintrc.cjs",
                                  ".commitlintrc.mjs", ".commitlintrc.ts", ".commitlintrc.cts", "commitlint.config.cjs",
                                  "commitlint.config.mjs", "commitlint.config.ts", "commitlint.config.cts"])
def test_every_commitlint_extension_counts(tmp_path, name):
    root = root_of(tmp_path)
    (root / name).write_text("", encoding="utf-8")
    assert subject(root) == CONVENTIONAL


@pytest.mark.parametrize("pkg", ['{"name": "x"}', "not json"])
def test_plain_repo_keeps_archive_subject(tmp_path, pkg):
    root = root_of(tmp_path)
    (root / "package.json").write_text(pkg, encoding="utf-8")
    assert subject(root) == PLAIN


@pytest.mark.parametrize("header", ["{ticket} {tid}: {title}", "Fix: {title}"])
def test_non_conventional_template_keeps_archive_subject(tmp_path, header):
    assert subject(root_of(tmp_path), header) == PLAIN


def test_commit_archives_uses_conventional_subject(repo, capsys):
    (repo / ".commitlintrc").write_text("{}", encoding="utf-8")
    git(repo, "add", ".commitlintrc")
    git(repo, "commit", "-q", "-m", "chore: commitlint")
    code, out = run(repo, capsys)
    assert code == 0, out
    assert git(repo, "log", "-1", "--format=%s").startswith("chore(superlite): archive run ")
