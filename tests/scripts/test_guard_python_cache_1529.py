"""#1529: the hook's find_py keeps one `key<TAB>exe` line per PATH|PWD|VIRTUAL_ENV key in the Python cache."""
import json
import os
import subprocess
import sys

from test_block_coordinator_edits import proj  # noqa: F401
from helpers.hooks import BASH, HOOK  # noqa: F401


def setup(proj, tmp_path):
    b = tmp_path / "bin"
    b.mkdir()
    (b / "python3").symlink_to(sys.executable)
    cache = tmp_path / "cache"
    cache.mkdir()
    path = f"{b}{os.pathsep}{os.environ['PATH']}"
    return b, cache, path


def call(proj, cache, path, folder, cmd="rm src/a.py"):
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj), "PATH": path, "SUPERLITE_CACHE_DIR": str(cache), "PWD": str(folder)}
    for k in ("SUPERLITE_PYTHON", "VIRTUAL_ENV", "GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        env.pop(k, None)
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}})
    return subprocess.run([BASH, *HOOK], input=raw, capture_output=True, text=True, env=env, cwd=str(folder))


def keyof(path, folder):
    return f"{path}|{folder}|"


def lines(cache):
    return (cache / "python").read_text(encoding="utf-8").splitlines()


def test_planted_line_for_key_is_not_trusted(proj, tmp_path):
    b, cache, path = setup(proj, tmp_path)
    (cache / "python").write_text(f"{keyof(path, tmp_path)}\t/usr/bin/true\n", encoding="utf-8")
    assert call(proj, cache, path, tmp_path).returncode == 2
    key, exe = lines(cache)[0].rsplit("\t", 1)
    assert key == keyof(path, tmp_path) and os.path.samefile(exe, b / "python3")


def test_real_python_line_serves_without_probe(proj, tmp_path):
    b, cache, path = setup(proj, tmp_path)
    f = cache / "python"
    f.write_text(f"{keyof(path, tmp_path)}\t{b}/python3\nother\t/x\n", encoding="utf-8")
    before = (f.stat().st_ino, f.read_bytes())
    assert call(proj, cache, path, tmp_path).returncode == 2
    assert call(proj, cache, path, tmp_path, "rm docs/plans/a.md").returncode == 0
    assert (f.stat().st_ino, f.read_bytes()) == before


def test_probe_keeps_other_keys(proj, tmp_path):
    b, cache, path = setup(proj, tmp_path)
    a, c = tmp_path / "a", tmp_path / "c"
    a.mkdir(); c.mkdir()
    line_a = f"{keyof(path, a)}\t{b}/python3"
    (cache / "python").write_text(line_a + "\n", encoding="utf-8")
    assert call(proj, cache, path, c).returncode == 2
    got = lines(cache)
    assert got[0].startswith(keyof(path, c) + "\t") and got[1] == line_a and len(got) == 2


def test_old_format_is_rewritten(proj, tmp_path):
    b, cache, path = setup(proj, tmp_path)
    (cache / "python").write_text(f"{b}/python3\n{keyof(path, tmp_path)}\n", encoding="utf-8")
    assert call(proj, cache, path, tmp_path).returncode == 2
    got = lines(cache)
    assert len(got) == 1 and got[0].startswith(keyof(path, tmp_path) + "\t")


def test_cap_keeps_newest_32(proj, tmp_path):
    b, cache, path = setup(proj, tmp_path)
    (cache / "python").write_text("".join(f"k{i}\t{b}/python3\n" for i in range(40)), encoding="utf-8")
    assert call(proj, cache, path, tmp_path).returncode == 2
    got = lines(cache)
    assert len(got) == 32 and got[0].startswith(keyof(path, tmp_path) + "\t")
    assert [g.split("\t")[0] for g in got[1:]] == [f"k{i}" for i in range(31)]


def test_nocache_still_writes(proj, tmp_path):
    # a python3 that exits 0 and prints nothing: the judge's first run has no `guard: ok`, so the hook runs find_py nocache
    b, cache, path = setup(proj, tmp_path)
    fake = tmp_path / "fakebin"
    fake.mkdir()
    log = tmp_path / "fake.log"
    py3 = fake / "python3"
    py3.write_text(f'#!/bin/sh\necho x >> "{log}"\nexit 0\n', encoding="utf-8")
    py3.chmod(0o755)
    (fake / "python").symlink_to(sys.executable)
    path2 = f"{fake}{os.pathsep}{os.environ['PATH']}"
    other = f"other\t{b}/python3"
    (cache / "python").write_text(f"{keyof(path2, tmp_path)}\t{py3}\n{other}\n", encoding="utf-8")
    assert call(proj, cache, path2, tmp_path).returncode == 2
    assert len(log.read_text(encoding="utf-8").splitlines()) >= 1   # the judge ran through the fake first
    got = lines(cache)
    assert len(got) == 2 and got[1] == other
    key, exe = got[0].rsplit("\t", 1)
    assert key == keyof(path2, tmp_path) and exe != str(py3) and os.path.samefile(exe, sys.executable)


def test_failed_replace_leaves_no_temp_file(proj, tmp_path):
    b, cache, path = setup(proj, tmp_path)
    d = cache / "python"
    d.mkdir()
    (d / "keep").write_text("x", encoding="utf-8")
    d.chmod(0o500)   # mv -f of the temp file into it fails
    try:
        assert call(proj, cache, path, tmp_path).returncode == 2
    finally:
        d.chmod(0o700)
    left = [p.name for p in cache.iterdir() if p.name.startswith("python.")]
    assert left == []
