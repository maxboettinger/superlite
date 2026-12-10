"""#1529: sl and the coordinator hook share one `key<TAB>exe` Python cache file."""
import os
import subprocess

from test_block_coordinator_edits import proj  # noqa: F401
from helpers.hooks import BASH  # noqa: F401
from test_guard_python_cache_1529 import call, keyof, lines, setup

from test_sl_start_1529 import SL


def run_sl(cache, path, folder):
    env = {**os.environ, "PATH": path, "SUPERLITE_CACHE_DIR": str(cache), "PWD": str(folder)}
    for k in ("SUPERLITE_PYTHON", "VIRTUAL_ENV"):
        env.pop(k, None)
    return subprocess.run([BASH, str(SL), "pool", "--help"], capture_output=True, text=True,
                          env=env, cwd=str(folder))


def snap(f):
    return f.stat().st_ino, f.read_bytes()


def test_hook_hits_a_line_sl_wrote(proj, tmp_path):
    b, cache, path = setup(proj, tmp_path)
    assert run_sl(cache, path, tmp_path).returncode == 0
    f = cache / "python"
    before = snap(f)
    assert call(proj, cache, path, tmp_path).returncode == 2
    assert snap(f) == before


def test_sl_hits_a_line_the_hook_wrote(proj, tmp_path):
    b, cache, path = setup(proj, tmp_path)
    assert call(proj, cache, path, tmp_path).returncode == 2
    f = cache / "python"
    before = snap(f)
    assert run_sl(cache, path, tmp_path).returncode == 0
    assert snap(f) == before


def test_both_keys_survive(proj, tmp_path):
    b, cache, path = setup(proj, tmp_path)
    a, c = tmp_path / "a", tmp_path / "c"
    a.mkdir()
    c.mkdir()
    assert run_sl(cache, path, a).returncode == 0
    assert call(proj, cache, path, c).returncode == 2
    got = lines(cache)
    assert len(got) == 2
    assert got[0].startswith(keyof(path, c) + "\t") and got[1].startswith(keyof(path, a) + "\t")
