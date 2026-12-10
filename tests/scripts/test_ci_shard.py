"""`--shard K/N` (tests/conftest.py): a stable split of the collection by node id, the same on every machine and xdist worker."""
import re
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CONFTEST = ROOT / "tests" / "conftest.py"
BASE = [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "--no-header"]


def collect(*extra):
    r = subprocess.run(BASE + ["--co", "-q", "tests/regression", *extra], cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    return {ln for ln in r.stdout.splitlines() if "::" in ln}


def test_shards_partition_the_collection():
    whole = collect()
    parts = [collect("--shard", f"{k}/3") for k in (1, 2, 3)]
    assert all(parts)
    assert parts[0].isdisjoint(parts[1]) and parts[0].isdisjoint(parts[2]) and parts[1].isdisjoint(parts[2])
    assert parts[0] | parts[1] | parts[2] == whole


@pytest.mark.parametrize("spec", ["4/3", "0/3", "x"])
def test_bad_shard_is_a_usage_error(spec):
    r = subprocess.run(BASE + ["--co", "-q", "tests/regression", "--shard", spec], cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert r.returncode == 4 and "--shard" in r.stderr, (r.returncode, r.stderr[-1000:])


def tmp_project(tmp_path, tests):
    shutil.copy(CONFTEST, tmp_path / "conftest.py")
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    for name, body in tests.items():
        (tmp_path / name).write_text(textwrap.dedent(body), encoding="utf-8")
    return tmp_path


def run_in(project, *extra):
    return subprocess.run(BASE + ["-rA", "-q", *extra], cwd=project, capture_output=True, text=True, timeout=300)


def passed_ids(out):
    return set(re.findall(r"^PASSED (\S+)", out, re.M))


def test_shard_under_xdist(tmp_path):
    pytest.importorskip("xdist")
    proj = tmp_project(tmp_path, {f"test_t{i}.py": f"def test_a():\n    pass\n\ndef test_b():\n    pass\n" for i in range(6)})
    serial = run_in(proj, "--shard", "1/3")
    parallel = run_in(proj, "-n", "2", "--shard", "1/3")
    assert serial.returncode == 0 and parallel.returncode == 0, serial.stdout[-1500:] + parallel.stdout[-1500:]
    assert passed_ids(serial.stdout) and passed_ids(serial.stdout) == passed_ids(parallel.stdout)


def test_shard_keeps_the_full_collection(tmp_path):
    proj = tmp_project(tmp_path, {
        "test_a.py": """
            from pathlib import Path

            def test_a(request):
                other = (Path(__file__).parent / "test_b.py").resolve()
                assert other in request.config._superlite_shard_paths
            """,
        "test_b.py": "def test_b():\n    pass\n",
    })
    ran = [run_in(proj, "--shard", f"{k}/2") for k in (1, 2)]
    holders = [r for r in ran if "test_a.py::test_a" in passed_ids(r.stdout)]
    assert len(holders) == 1 and all(r.returncode in (0, 5) for r in ran), [r.stdout[-1500:] for r in ran]


def test_no_shard_option_changes_nothing(tmp_path):
    proj = tmp_project(tmp_path, {"test_a.py": "def test_a(request):\n    assert not hasattr(request.config, '_superlite_shard_paths')\n"})
    assert run_in(proj).returncode == 0
