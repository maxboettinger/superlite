"""fleet_placement reads a brief's Output: line with fleet_roles.output_line, as spawn does (#1400)."""
import sys

import pytest
from test_fleet_placement import env, workers  # noqa: F401 (env is the fixture)
from test_fleet_placement_ignored_1177 import LINE
from test_fleet_placement_ignored_1177 import setup as brief_at
from test_plan_tools import SCRIPTS
sys.path.insert(0, str(SCRIPTS))
import fleet_placement as fp  # noqa: E402
import fleet_roles  # noqa: E402


def test_bold_label_output_keeps_worker_local(env, capsys):
    b = brief_at(env, "**Output**: .superlite/research/x.md\n")
    assert fp.local_only(env.sd, env.proj, b) == [".superlite/research/x.md"]
    assert fp.choose(env.sd, "implementer", env.proj, now=1.0, brief=b) is None
    assert LINE(".superlite/research/x.md") in capsys.readouterr().err


@pytest.mark.parametrize("line", [
    "Output: .superlite/research/a.md",
    "**Output**: `.superlite/research/b.md`",
    "__Output__: .superlite/research/c.md (the answer)",
    "1. Output: .superlite/research/d.md",
    "> Output: \".superlite/research/e.md\"",
    "+ **Output:** .superlite/research/f.md.",
    "Output: none",
    "**Output**:",
])
def test_placement_reads_the_line_spawn_reads(env, line):
    b = brief_at(env, line + "\n")
    path, _ = fleet_roles.output_line(b.read_text())
    assert fp.local_only(env.sd, env.proj, b) == ([path] if path else [])


def test_only_the_first_output_line_counts(env):
    b = brief_at(env, "Output: src/out.md\nOutput: .superlite/research/second.md\n")
    assert fp.local_only(env.sd, env.proj, b) == []


def test_placement_has_no_output_regex_of_its_own():
    assert not hasattr(fp, "OUTPUT")
