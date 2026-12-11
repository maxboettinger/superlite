"""B489 (#1529): sl finds its script folder with builtins and keeps one cached Python per
PATH|PWD|VIRTUAL_ENV key (newest 32 lines in <cache_dir>/python)."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "subagent-driven-development" / "scripts"
SL = SCRIPTS / "sl"
BASH = shutil.which("bash")

pytestmark = pytest.mark.skipif(not BASH or os.name == "nt", reason="needs POSIX bash")


def base_env(tmp, **extra):
    env = {k: v for k, v in os.environ.items()
           if k not in ("SUPERLITE_PYTHON", "SUPERLITE_SL", "VIRTUAL_ENV")}
    env["SUPERLITE_CACHE_DIR"] = str(tmp / "cache")
    env.update(extra)
    return env


def sl(args, cwd, env, script=SL):
    return subprocess.run([BASH, str(script), *map(str, args)], cwd=cwd, env=env,
                          capture_output=True, text=True, encoding="utf-8")


def fake_python(tmp):
    f = tmp / "fake.sh"
    f.write_text('#!/bin/sh\necho "$1"\necho "$PWD"\n')
    f.chmod(0o755)
    return f


def spy_python(tmp):
    spy = tmp / "spy"
    spy.mkdir(exist_ok=True)
    p = spy / "python3"
    p.write_text(f'#!/bin/sh\n[ "$1" = -c ] && echo x >> "{tmp}/probes"\n'
                 f'exec "{sys.executable}" "$@"\n')
    p.chmod(0o755)
    return str(spy)


def probes(tmp):
    f = tmp / "probes"
    return len(f.read_text().splitlines()) if f.exists() else 0


def cache_lines(tmp):
    f = tmp / "cache" / "python"
    return f.read_text().split("\n")[:-1] if f.exists() else []


def spy_env(tmp):
    spy = spy_python(tmp)
    return base_env(tmp, PATH=spy + os.pathsep + os.environ["PATH"]), spy


def test_script_path_identical_for_every_form(tmp_path):
    fake = fake_python(tmp_path)
    env = base_env(tmp_path, SUPERLITE_PYTHON=str(fake))
    want = str(ROOT / "hooks" / "_entry.py")  # sl runs every packaged tool through the entry file
    link = tmp_path / "link"
    link.symlink_to(ROOT)
    rel = "skills/subagent-driven-development/scripts/sl"
    forms = [
        (SL, ROOT, want),
        (rel, ROOT, want),
        (f"{ROOT}/skills/using-superlite/../subagent-driven-development/scripts/sl", ROOT, want),
        ("../" + rel, ROOT / "docs", want),
        ("./sl", SCRIPTS, want),
        (f"{link}/{rel}", tmp_path, f"{link}/hooks/_entry.py"),
    ]
    for script, cwd, expect in forms:
        r = sl(["pool"], cwd, env, script=script)
        assert r.returncode == 0, (script, r.stderr)
        assert r.stdout.splitlines()[0] == expect, script


def test_relative_sl_with_C_runs_in_dir(tmp_path):
    fake = fake_python(tmp_path)
    env = base_env(tmp_path, SUPERLITE_PYTHON=str(fake))
    work = tmp_path / "w"
    work.mkdir()
    r = sl(["-C", work, "pool"], ROOT, env,
           script="skills/subagent-driven-development/scripts/sl")
    assert r.stdout.splitlines() == [str(ROOT / "hooks" / "_entry.py"), str(work)]


def test_clean_path_runs_no_dirname(tmp_path):
    fake = fake_python(tmp_path)
    spy = tmp_path / "spy"
    spy.mkdir()
    real = shutil.which("dirname")
    (spy / "dirname").write_text(f'#!/bin/sh\necho x >> "{tmp_path}/dn"\nexec "{real}" "$@"\n')
    (spy / "dirname").chmod(0o755)
    env = base_env(tmp_path, SUPERLITE_PYTHON=str(fake),
                   PATH=str(spy) + os.pathsep + os.environ["PATH"])
    rel = "skills/subagent-driven-development/scripts/sl"
    dn = tmp_path / "dn"
    for script, cwd, n in [(SL, ROOT, 0), (rel, ROOT, 0), ("../" + rel, ROOT / "docs", 1),
                           ("./sl", SCRIPTS, 0),
                           (f"{ROOT}/skills/using-superlite/../subagent-driven-development/scripts/sl",
                            ROOT, 1)]:
        dn.unlink(missing_ok=True)
        r = sl(["pool"], cwd, env, script=script)
        assert r.returncode == 0, r.stderr
        assert (len(dn.read_text().splitlines()) if dn.exists() else 0) == n, script


def test_version_by_relative_absolute_and_symlink(tmp_path):
    ver = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))["version"]
    env = base_env(tmp_path)
    link = tmp_path / "link"
    link.symlink_to(ROOT)
    rel = "skills/subagent-driven-development/scripts/sl"
    for script, cwd in [(SL, ROOT), (rel, ROOT), (f"{link}/{rel}", tmp_path)]:
        r = sl(["version"], cwd, env, script=script)
        assert r.returncode == 0, r.stderr
        assert r.stdout.splitlines()[0] == f"superlite {ver} at {ROOT.resolve()}"


def test_alternating_folders_probe_once_each(tmp_path):
    env, _ = spy_env(tmp_path)
    a, b = tmp_path / "A", tmp_path / "B"
    a.mkdir()
    b.mkdir()
    for d in (a, b, a, b):
        assert sl(["pool", "--help"], d, env).returncode == 0
    assert probes(tmp_path) == 2
    lines = cache_lines(tmp_path)
    assert len(lines) == 2
    p = env["PATH"]
    assert lines[0].split("\t")[0] == f"{p}|{b}|"
    assert lines[1].split("\t")[0] == f"{p}|{a}|"
    assert all(os.access(x.split("\t")[1], os.X_OK) for x in lines)


def test_cap_keeps_newest_32(tmp_path):
    env, _ = spy_env(tmp_path)
    a = tmp_path / "A"
    a.mkdir()
    (tmp_path / "cache").mkdir()
    (tmp_path / "cache" / "python").write_text(
        "".join(f"k{i}\t{sys.executable}\n" for i in range(40)))
    assert sl(["pool", "--help"], a, env).returncode == 0
    lines = cache_lines(tmp_path)
    assert len(lines) == 32
    assert lines[0].split("\t")[0] == f"{env['PATH']}|{a}|"
    assert [x.split("\t")[0] for x in lines[1:]] == [f"k{i}" for i in range(31)]


def test_old_two_line_format_is_a_miss(tmp_path):
    env, _ = spy_env(tmp_path)
    a = tmp_path / "A"
    a.mkdir()
    (tmp_path / "cache").mkdir()
    (tmp_path / "cache" / "python").write_text(f"{sys.executable}\n{env['PATH']}|{a}|\n")
    assert sl(["pool", "--help"], a, env).returncode == 0
    assert probes(tmp_path) == 1
    lines = cache_lines(tmp_path)
    assert len(lines) == 1 and lines[0].startswith(f"{env['PATH']}|{a}|\t")


def test_stale_entry_reprobes_and_keeps_others(tmp_path):
    env, _ = spy_env(tmp_path)
    a, b = tmp_path / "A", tmp_path / "B"
    a.mkdir()
    b.mkdir()
    ka, kb = f"{env['PATH']}|{a}|", f"{env['PATH']}|{b}|"
    (tmp_path / "cache").mkdir()
    (tmp_path / "cache" / "python").write_text(
        f"{ka}\t/no/such/python\n{kb}\t{sys.executable}\n")
    assert sl(["pool", "--help"], a, env).returncode == 0
    assert probes(tmp_path) == 1
    lines = cache_lines(tmp_path)
    assert lines[0].split("\t")[0] == ka and os.access(lines[0].split("\t")[1], os.X_OK)
    assert lines[1] == f"{kb}\t{sys.executable}"


def test_hit_does_not_rewrite(tmp_path):
    env, _ = spy_env(tmp_path)
    a = tmp_path / "A"
    a.mkdir()
    assert sl(["pool", "--help"], a, env).returncode == 0
    f = tmp_path / "cache" / "python"
    before = (f.stat().st_ino, f.read_bytes())
    assert sl(["pool", "--help"], a, env).returncode == 0
    assert (f.stat().st_ino, f.read_bytes()) == before
    assert probes(tmp_path) == 1


def test_tab_in_folder_name_hits(tmp_path):
    env, _ = spy_env(tmp_path)
    d = tmp_path / "a\tb"
    d.mkdir()
    assert sl(["pool", "--help"], d, env).returncode == 0
    assert sl(["pool", "--help"], d, env).returncode == 0
    assert probes(tmp_path) == 1


def test_newline_in_folder_name_runs_uncached(tmp_path):
    env, _ = spy_env(tmp_path)
    d = tmp_path / "a\nb"
    d.mkdir()
    r = sl(["pool", "--help"], d, env)
    assert r.returncode == 0, r.stderr
    assert cache_lines(tmp_path) == []


def test_unwritable_cache_dir_still_runs(tmp_path):
    env, _ = spy_env(tmp_path)
    blocker = tmp_path / "file"
    blocker.write_text("x")
    env["SUPERLITE_CACHE_DIR"] = str(blocker / "sub")
    assert sl(["pool", "--help"], tmp_path, env).returncode == 0
    assert not list(tmp_path.rglob("python.*"))
