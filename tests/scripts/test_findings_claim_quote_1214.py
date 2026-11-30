"""#1214: the brief's --claim hints quote a spaced path, so it stays one argument."""
import shlex
import sys
from pathlib import Path
from types import SimpleNamespace

from test_plan_tools import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import findings  # noqa: E402


def test_claim_hints_quote_a_spaced_path_1214(tmp_path):
    task = SimpleNamespace(id="T1", owns=["src/a.py"], cmd=None)
    item = {"id": "F-T1-1", "file": "zz/a b.txt", "line": 1, "problem": "p", "fix": "x", "tier": 1, "label": "FR1"}
    text = findings.brief_text("/sl/sl", Path("/plan"), task, [item], 1, extras=["yy/c d.txt"], checkpoints={}, root=tmp_path)
    claims = [ln for ln in text.splitlines() if ln.startswith("Before committing")]
    assert len(claims) == 2
    for ln, path in zip(claims, ("zz/a b.txt", "yy/c d.txt")):
        assert f"--claim {shlex.quote(path)} --ruling" in ln
