"""#1354: every script under skills/, scripts/ and tools/ compiles on the minimum Python that pyproject.toml's requires-python declares.

A newer interpreter accepts syntax an older one rejects (a backslash inside an f-string expression is valid only from 3.12), and
ast.parse's feature_version does not catch it, so the files are compiled by that minimum interpreter itself.
Needs on the machine: `uv` on PATH, and the minimum Python installed or network for uv to fetch it once; without them the test skips and names why."""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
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
