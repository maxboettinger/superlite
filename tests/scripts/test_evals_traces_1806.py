import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import evals_traces  # noqa: E402


def kept(root, name, text, seal=True):
    folder = Path(root) / name
    (folder / "out").mkdir(parents=True)
    trace = folder / "out" / "trace.jsonl"
    trace.write_text(text)
    (folder / "sealed" / "home").mkdir(parents=True)
    (folder / "sealed" / "home" / "f").write_text("x")
    if seal:
        os.chmod(folder / "sealed", 0o000)
        os.chmod(folder, 0o500)
    return str(trace)


def run(trace, passed=False):
    return {"passed": passed, "tracePath": trace}


def test_kept_folder_shape(tmp_path):
    t = tmp_path
    ok = str(t / "e-AbC123" / "out" / "trace.jsonl")
    assert evals_traces.kept_folder(ok, roots=(t,)) == t / "e-AbC123"
    (t / "real").mkdir()
    (t / "e-LinkAA").symlink_to(t / "real", target_is_directory=True)
    bad = [
        None,
        "",
        str(t / "e-AbC123" / "trace.jsonl"),
        str(t / "e-AbC123" / "out" / "other.jsonl"),
        str(t / "x-AbC123" / "out" / "trace.jsonl"),
        str(t / "e-ab" / "out" / "trace.jsonl"),
        str(t / "sub" / "e-AbC123" / "out" / "trace.jsonl"),
        str(t / "e-LinkAA" / "out" / "trace.jsonl"),
    ]
    for b in bad:
        assert evals_traces.kept_folder(b, roots=(t,)) is None, b


def test_keep_traces_copies_failed_with_runs_only(tmp_path):
    a = kept(tmp_path, "e-AAAAAA", "A")
    b = kept(tmp_path, "e-BBBBBB", "B")
    c = kept(tmp_path, "e-CCCCCC", "C")
    res = {"cases": [{"name": "c1", "arms": {"with": [run(a), run(b, True)], "without": [run(c)]}}]}
    dest = tmp_path / "dest"
    assert evals_traces.keep_traces(res, dest, roots=(tmp_path,)) == (1, 3)
    assert (dest / "c1-with-1.jsonl").read_text() == "A"
    assert [p.name for p in dest.iterdir()] == ["c1-with-1.jsonl"]
    for n in ("e-AAAAAA", "e-BBBBBB", "e-CCCCCC"):
        assert not (tmp_path / n).exists()


def test_sealed_folder_is_removed(tmp_path):
    t = kept(tmp_path, "e-Sealed1", "S")
    res = {"cases": [{"name": "c", "arms": {"with": [run(t)]}}]}
    assert evals_traces.keep_traces(res, tmp_path / "d", roots=(tmp_path,)) == (1, 1)
    assert not (tmp_path / "e-Sealed1").exists()


def test_symlink_inside_is_not_followed(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep").write_text("k")
    os.chmod(outside, 0o500)
    try:
        t = kept(tmp_path, "e-Link001", "L", seal=False)
        (tmp_path / "e-Link001" / "sealed" / "home" / "link").symlink_to(outside, target_is_directory=True)
        os.chmod(tmp_path / "e-Link001" / "sealed", 0o000)
        os.chmod(tmp_path / "e-Link001", 0o500)
        res = {"cases": [{"name": "c", "arms": {"with": [run(t)]}}]}
        evals_traces.keep_traces(res, tmp_path / "d", roots=(tmp_path,))
        assert not (tmp_path / "e-Link001").exists()
        assert (outside / "keep").exists()
        assert (outside.stat().st_mode & 0o777) == 0o500
    finally:
        os.chmod(outside, 0o700)


def test_missing_trace_and_errored_runs(tmp_path):
    t = kept(tmp_path, "e-Gone001", "G")
    os.chmod(tmp_path / "e-Gone001", 0o700)
    os.remove(t)
    os.chmod(tmp_path / "e-Gone001", 0o500)
    errored = {"passed": False, "error": "boom", "tracePath": None}
    res = {"cases": [{"name": "c", "arms": {"with": [errored, run(t)]}}]}
    dest = tmp_path / "d"
    assert evals_traces.keep_traces(res, dest, roots=(tmp_path,)) == (0, 1)
    assert not dest.exists() or list(dest.iterdir()) == []


def test_unsafe_case_name_copies_nothing(tmp_path, capsys):
    t = kept(tmp_path, "e-Unsafe1", "U")
    res = {"cases": [{"name": "../x", "arms": {"with": [run(t)]}}]}
    dest = tmp_path / "d" / "traces"
    assert evals_traces.keep_traces(res, dest, roots=(tmp_path,)) == (0, 1)
    assert "../x" in capsys.readouterr().err
    assert not (tmp_path / "d" / "x-with-1.jsonl").exists()
    assert not dest.exists() or list(dest.iterdir()) == []
    assert not (tmp_path / "e-Unsafe1").exists()


def test_symlinked_trace_is_not_copied(tmp_path):
    secret = tmp_path / "secret"
    secret.write_text("S")
    t = kept(tmp_path, "e-SymTrc1", "x", seal=False)
    os.remove(t)
    os.symlink(secret, t)
    res = {"cases": [{"name": "c", "arms": {"with": [run(t)]}}]}
    dest = tmp_path / "d"
    assert evals_traces.keep_traces(res, dest, roots=(tmp_path,)) == (0, 1)
    assert not dest.exists() or list(dest.iterdir()) == []
    assert secret.read_text() == "S"


def test_symlinked_out_is_not_copied(tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    (other / "trace.jsonl").write_text("O")
    folder = tmp_path / "e-SymOut1"
    folder.mkdir()
    (folder / "out").symlink_to(other, target_is_directory=True)
    res = {"cases": [{"name": "c", "arms": {"with": [run(str(folder / "out" / "trace.jsonl"))]}}]}
    dest = tmp_path / "d"
    assert evals_traces.keep_traces(res, dest, roots=(tmp_path,)) == (0, 1)
    assert not dest.exists() or list(dest.iterdir()) == []
    assert (other / "trace.jsonl").exists()


def test_copy_failure_keeps_the_folder(tmp_path, capsys):
    a = kept(tmp_path, "e-Fail001", "A", seal=False)
    b = kept(tmp_path, "e-Fail002", "B", seal=False)
    dest = tmp_path / "dest"
    dest.write_text("not a folder")
    res = {"cases": [{"name": "c", "arms": {"with": [run(a), run(b)]}}]}
    assert evals_traces.keep_traces(res, dest, roots=(tmp_path,)) == (0, 0)
    assert (tmp_path / "e-Fail001").exists()
    assert (tmp_path / "e-Fail002").exists()
    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == 2
    for line, trace, folder in zip(lines, (a, b), ("e-Fail001", "e-Fail002")):
        assert line.startswith(f"evals: could not keep the trace {trace}: ")
        assert line.endswith(f"; its folder stays: {tmp_path / folder}")
    p = kept(tmp_path, "e-Pass001", "P", seal=False)
    res["cases"][0]["arms"]["with"].append(run(p, True))
    assert evals_traces.keep_traces(res, dest, roots=(tmp_path,)) == (0, 1)
    assert not (tmp_path / "e-Pass001").exists()
    assert (tmp_path / "e-Fail001").exists()
    assert (tmp_path / "e-Fail002").exists()


def test_uninspectable_trace_keeps_the_folder(tmp_path, capsys, monkeypatch):
    t = kept(tmp_path, "e-Perm001", "P", seal=False)
    lstat = os.lstat

    def deny(path, *args, **kwargs):
        if path == t:
            raise PermissionError(13, "Permission denied", t)
        return lstat(path, *args, **kwargs)

    monkeypatch.setattr(os, "lstat", deny)
    res = {"cases": [{"name": "c", "arms": {"with": [run(t)]}}]}
    assert evals_traces.keep_traces(res, tmp_path / "d", roots=(tmp_path,)) == (0, 0)
    assert (tmp_path / "e-Perm001" / "out" / "trace.jsonl").read_text() == "P"
    line = capsys.readouterr().err.strip()
    assert line.startswith(f"evals: could not keep the trace {t}: ")
    assert line.endswith(f"; its folder stays: {tmp_path / 'e-Perm001'}")


def test_malformed_entries_are_skipped(tmp_path, capsys):
    folder = Path(tempfile.mkdtemp(prefix="e-", dir=evals_traces.TEMP_ROOTS[0]))
    try:
        (folder / "out").mkdir()
        (folder / "out" / "trace.jsonl").write_text("T")
        cases = [
            None,
            {"name": "a", "arms": [1]},
            {"name": "b", "arms": {"with": 1}},
            {"name": "c", "arms": {"with": [None, {"passed": False, "tracePath": 1}, run(str(folder / "out" / "trace.jsonl"))]}},
        ]
        j = tmp_path / "r.json"
        j.write_text(json.dumps({"cases": cases}))
        dest = tmp_path / "dest"
        assert evals_traces.main([str(j), str(dest)]) == 0
        assert (dest / "c-with-3.jsonl").read_text() == "T"
        assert not folder.exists()
        skipped = "evals: skipped the malformed result entry "
        assert capsys.readouterr().err.splitlines()[:-1] == [
            skipped + where
            for where in ("cases[0]", "cases[1].arms", "cases[2].arms.with", "cases[3].arms.with[0]", "cases[3].arms.with[1].tracePath")
        ]
        j.write_text('{"cases": 1}')
        assert evals_traces.main([str(j), str(dest)]) == 0
        assert capsys.readouterr().err.strip() == skipped + "cases"
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def test_folder_outside_roots_is_kept(tmp_path):
    t = kept(tmp_path / "elsewhere", "e-AbC123", "E", seal=False)
    res = {"cases": [{"name": "c", "arms": {"with": [run(t)]}}]}
    assert evals_traces.keep_traces(res, tmp_path / "d", roots=(tmp_path / "t",)) == (0, 0)
    assert not (tmp_path / "d").exists()
    assert (tmp_path / "elsewhere" / "e-AbC123").exists()


def test_cli(tmp_path, capsys):
    folder = Path(tempfile.mkdtemp(prefix="e-", dir=evals_traces.TEMP_ROOTS[0]))
    (folder / "out").mkdir()
    (folder / "out" / "trace.jsonl").write_text("T")
    res = {"cases": [{"name": "c", "arms": {"with": [run(str(folder / "out" / "trace.jsonl"))]}}]}
    j = tmp_path / "r.json"
    j.write_text(json.dumps(res))
    dest = tmp_path / "dest"
    assert evals_traces.main([str(j), str(dest)]) == 0
    assert capsys.readouterr().err.strip() == f"evals: kept 1 trace of failed with-plugin runs in {dest}"
    assert not folder.exists()
    missing = tmp_path / "missing.json"
    assert evals_traces.main([str(missing), str(dest)]) == 0
    assert capsys.readouterr().err.strip() == f"evals: no result JSON at {missing}; no traces kept"
    j.write_text("[]")
    assert evals_traces.main([str(j), str(dest)]) == 0
    assert capsys.readouterr().err == ""
