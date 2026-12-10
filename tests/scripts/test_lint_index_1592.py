"""#1592: INDEX warns on a new note whose folder index the task does not own."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from test_plan_tools import make_plan, pt

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))
import plan_tools  # noqa: E402


def repo(tmp_path, files):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, env=env, capture_output=True)
    for rel, body in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8")
    return tmp_path


def notes(tmp_path, tasks, edges=()):
    plan = make_plan(tmp_path, [{"id": f"T{i}", **t} for i, t in enumerate(tasks, 1)], edges)
    return plan_tools.index_warnings(plan_tools.Plan.load(str(plan)), tmp_path)


TOOLS = {"tools/index.md": "- [Council](council.md)\n", "tools/council.md": "c\n"}


def test_new_note_without_index_warns(tmp_path):
    repo(tmp_path, TOOLS)
    assert notes(tmp_path, [{"owns": "tools/council-label.md"}]) == [
        "WARNING: INDEX: T1 creates tools/council-label.md but does not own tools/index.md, which links the other notes in tools/; "
        "a notes check reports a new note as unlinked until the index links it: add tools/index.md to T1's Owns"]


def test_two_new_notes_one_line(tmp_path):
    repo(tmp_path, TOOLS)
    out = notes(tmp_path, [{"owns": "tools/a.md, tools/b.md"}])
    assert len(out) == 1 and "creates tools/a.md, tools/b.md" in out[0]


def test_owning_or_also_touching_the_index_is_quiet(tmp_path):
    repo(tmp_path, TOOLS)
    assert notes(tmp_path, [{"owns": "tools/new.md, tools/index.md"}]) == []
    assert notes(tmp_path, [{"owns": "tools/*.md, tools/new.md"}]) == []
    plan = make_plan(tmp_path, [{"id": "T1", "owns": "tools/new.md"}, {"id": "T2", "owns": "tools/index.md"}], [("T1", "T2")])
    text = plan.read_text(encoding="utf-8").replace("**Owns:** tools/new.md", "**Owns:** tools/new.md\n**Also-touches:** tools/index.md", 1)
    plan.write_text(text, encoding="utf-8")
    out = pt("lint", "--plan", plan, cwd=tmp_path).out
    assert "INDEX" not in out and "ALSO-TOUCHES" not in out


def test_existing_note_is_quiet(tmp_path):
    repo(tmp_path, TOOLS)
    assert notes(tmp_path, [{"owns": "tools/council.md"}]) == []


def test_index_without_sibling_links_is_quiet(tmp_path):
    repo(tmp_path, {"tools/index.md": "# Tools\n[x](https://e.com/a.md)\n", "tools/council.md": "c\n"})
    assert notes(tmp_path, [{"owns": "tools/new.md"}]) == []
    repo(tmp_path, {"other/a.md": "a\n"})
    assert notes(tmp_path, [{"owns": "other/new.md"}]) == []


def test_readme_counts_as_index(tmp_path):
    repo(tmp_path, {"docs/README.md": "[A](./a.md)\n", "docs/a.md": "a\n"})
    out = notes(tmp_path, [{"owns": "docs/b.md"}])
    assert len(out) == 1 and "docs/README.md" in out[0]


def test_root_folder_is_skipped(tmp_path):
    repo(tmp_path, {"README.md": "[A](AGENTS.md)\n", "AGENTS.md": "a\n"})
    assert notes(tmp_path, [{"owns": "NOTES.md"}]) == []


def test_draft_and_text_plan_are_quiet(tmp_path):
    repo(tmp_path, TOOLS)
    plan = make_plan(tmp_path, [{"id": "T1", "owns": "tools/new.md"}])
    plan.write_text(plan.read_text(encoding="utf-8").replace("**Owns:**", "**Status:** draft\n**Owns:**", 1), encoding="utf-8")
    assert plan_tools.index_warnings(plan_tools.Plan.load(str(plan)), tmp_path) == []
    assert notes(tmp_path, [{"owns": "tools/new.md"}]) != []
    assert plan_tools.index_warnings(plan_tools.Plan.load(str(plan)), None) == []
