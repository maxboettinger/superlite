"""F-T3-1, F-T3-2: a later destination killed while queued stays red; a relative stable.json plan resolves against the project."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import test_run_tests_destinations_598 as d598  # noqa: E402

import run_tests as rt  # noqa: E402

FAKE = """#!/bin/sh
dest=""
while [ $# -gt 0 ]; do
  if [ "$1" = "-destination" ]; then dest="$2"; fi
  shift
done
case "$dest" in
  *macOS*) echo "Executed 1 test, with 1 failure (1 unexpected) in 0.1 (0.1) seconds"; exit 65 ;;
esac
echo "maxapp: waiting for the build gate (cpu; 1 running, 1 waiting)" >&2
sleep 30
"""


def test_later_destination_queued_stays_red(tmp_path):
    d598.project(tmp_path, [d598.MAC, d598.IOS])
    (tmp_path / "bin" / "xcodebuild").write_text(FAKE, encoding="utf-8")
    cp = d598.run(tmp_path, "--full", "--limit", "3")
    assert cp.returncode != 0, cp.both
    s = d598.summary(tmp_path)
    assert not s.get("not_started"), s
    assert s["failed"] >= 1 or str(s.get("error", "")).startswith("wall-clock limit"), s


def test_relative_stable_plan_resolves_against_project(tmp_path, monkeypatch):
    (tmp_path / ".superlite").mkdir()
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "p.md").write_text("# plan\n", encoding="utf-8")
    (tmp_path / ".superlite" / "stable.json").write_text(json.dumps({"plan": "docs/p.md"}), encoding="utf-8")
    elsewhere = tmp_path / "tree"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    assert rt.mutation_plan(str(tmp_path)) == str(tmp_path / "docs" / "p.md")
    assert os.getcwd() == str(elsewhere)
