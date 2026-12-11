"""#1589 --fast maps a source to the tests that import it; #1591 the no-count stop names its cause."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts"))
import run_tests as rt  # noqa: E402
from _fixtures import DISK_FREE  # noqa: E402

RUN_TESTS = (rt.SCRIPTS / "run_tests.py")
TS_CFG = {"language": "typescript", "test": "npx vitest run", "test_file": "npx vitest run {files}"}
PY_CFG = {"language": "python", "test": "pytest"}
JSON0 = '{\n  "summary" : {\n    "linker_errors" : 0,\n    "errors" : 0,\n    "warnings" : 0,\n    "failed_tests" : 0\n  },\n  "status" : "success"\n}\n'
ONLY = ("maxapp: --only ran 0 tests on platform=macOS: DesignSystemTests/AppKitBlinkFillTests (a parameterized test needs its labels, "
        "Target/Suite/test(label:); Suite is the type name)")
REAL = JSON0 + "maxapp: waiting for the build gate (queue; 3 running, 2 waiting)\n" + ONLY + "\n"


def project(root, cfg, files):
    (root / ".superlite").mkdir(exist_ok=True)
    (root / ".superlite" / "test-cmd.json").write_text(json.dumps(cfg))
    for name, body in files.items():
        f = root / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(body)


TS = {"src/cli/args.ts": "export {}\n", "src/lonely.ts": "export {}\n", "test/args.test.ts": 'import { a } from "../src/cli/args";\n'}


def test_fast_ts_source_runs_importers(tmp_path, monkeypatch, capsys):
    project(tmp_path, TS_CFG, TS)
    monkeypatch.chdir(tmp_path)
    assert rt.expand_fast_paths(["src/cli/args.ts"]) == ["test/args.test.ts"]
    assert "run_tests: --fast src/cli/args.ts: runs 1 test file(s) that import it: test/args.test.ts" in capsys.readouterr().err


PY = {"pkg/__init__.py": "", "pkg/mod.py": "f = 1\n", "tests/test_other.py": "from pkg.mod import f\n"}


def test_fast_py_source_related_plus_importers(tmp_path, monkeypatch):
    project(tmp_path, {"language": "python"}, {**PY, "tests/test_mod.py": "def test_m():\n    pass\n"})
    monkeypatch.chdir(tmp_path)
    assert rt.expand_fast_paths(["pkg/mod.py"]) == ["tests/test_mod.py", "tests/test_other.py"]


def test_fast_py_source_importers_without_related(tmp_path, monkeypatch):
    project(tmp_path, PY_CFG, PY)
    monkeypatch.chdir(tmp_path)
    assert rt.expand_fast_paths(["pkg/mod.py"]) == ["tests/test_other.py"]


def test_fast_source_without_importers_unchanged(tmp_path, monkeypatch):
    project(tmp_path, TS_CFG, TS)
    monkeypatch.chdir(tmp_path)
    assert rt.expand_fast_paths(["src/lonely.ts"]) == ["src/lonely.ts"]
    assert rt.expand_fast_paths(["test/args.test.ts"]) == ["test/args.test.ts"]
    py = tmp_path / "py"
    py.mkdir()
    project(py, {"language": "python"}, {"pkg/lonely.py": "x = 1\n"})
    monkeypatch.chdir(py)
    with pytest.raises(FileNotFoundError):
        rt.expand_fast_paths(["pkg/lonely.py"])
    explicit = tmp_path / "explicit"
    explicit.mkdir()
    project(explicit, PY_CFG, {"pkg/lonely.py": "x = 1\n"})
    monkeypatch.chdir(explicit)
    assert rt.expand_fast_paths(["pkg/lonely.py"]) == ["pkg/lonely.py"]


def test_fast_test_dir_helper_maps_to_importers(tmp_path, monkeypatch):
    project(tmp_path, PY_CFG, {"tests/pkg/__init__.py": "", "tests/pkg/helpers.py": "h = 1\n", "tests/pkg/test_r.py": "from .helpers import h\n"})
    monkeypatch.chdir(tmp_path)
    assert rt.expand_fast_paths(["tests/pkg/helpers.py"]) == ["tests/pkg/test_r.py"]


def test_fast_helper_reaches_test_file_command(tmp_path):
    fake = f"{sys.executable} -c \"import sys; open('got.txt','w').write(' '.join(sys.argv[1:]))\" {{files}}"
    project(tmp_path, {"language": "python", "test": fake, "test_file": fake},
            {"tests/pkg/__init__.py": "", "tests/pkg/helpers.py": "h = 1\n", "tests/pkg/test_r.py": "from .helpers import h\n"})
    cp = run(tmp_path, "--fast", "tests/pkg/helpers.py")
    assert (tmp_path / "got.txt").read_text().split() == ["tests/pkg/test_r.py"], cp.stdout + cp.stderr


def run(tmp_path, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUPERLITE_")}
    env.update(DISK_FREE, SUPERLITE_HOME=str(tmp_path / "home"), PYTHONIOENCODING="utf-8")
    sl = tmp_path / ".superlite"
    return subprocess.run([sys.executable, str(RUN_TESTS), *map(str, args), "--log", str(sl / "incidents.jsonl"), "--ledger", str(sl / "ledger.md"),
                           "--summary", str(sl / "test-summary.json")], capture_output=True, cwd=tmp_path, env=env, timeout=120, text=True)


def stop(tmp_path, out, name="fake.sh", cmd=None):
    cmd = cmd or f"sh {name}"
    project(tmp_path, {"language": "swift", "test": cmd, "test_file": cmd + " {files}"}, {name: f"cat <<'EOF'\n{out}EOF\nexit 1\n"})
    cp = run(tmp_path, "--full")
    s = json.loads((tmp_path / ".superlite" / "test-summary.json").read_text())
    rows = [json.loads(x) for x in (tmp_path / ".superlite" / "incidents.jsonl").read_text().splitlines() if x.strip()]
    return cp, s, rows


def test_stop_names_filter_cause(tmp_path):
    cp, s, rows = stop(tmp_path, REAL)
    err = s["error"]
    assert err.startswith("no tests ran: exit 1 from `"), cp.stdout + cp.stderr
    assert "with no test count; the filter matched no test; log: maxapp: --only ran 0 tests" in err
    assert err.endswith("; runner: xcsift summary: 0 passed, 0 failed tests")
    assert rows[-1]["target"].startswith("filter matched no test (runner: xcsift summary")


def test_stop_build_cause(tmp_path):
    out = JSON0 + "maxapp: xcodebuild failed\n"  # a summary with "errors" : 1 is already a red failure (#912), so it never reaches this stop
    cp, s, _ = stop(tmp_path, out)
    assert "the build failed before the tests ran; log: " in s["error"], cp.stdout + cp.stderr
    assert "maxapp: xcodebuild failed" in s["error"]


def test_stop_fallback_keeps_text(tmp_path):
    _, s, _ = stop(tmp_path, JSON0 + "odd line\n")
    assert "with no test count; its filter may select nothing; log: odd line" in s["error"]


def test_stop_reason_fits_400(tmp_path):
    _, s, _ = stop(tmp_path, REAL, cmd="sh fake.sh " + "x" * 300)
    assert len(s["error"]) <= 400 and s["error"].endswith("; runner: xcsift summary: 0 passed, 0 failed tests")
