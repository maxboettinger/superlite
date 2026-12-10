"""ship_lock._write, suite_time.record trim, run_config.write_active, opinion_results._save and golden attempt use jsonfile.write_atomic (#1772)."""
from __future__ import annotations

import json
import sys

import pytest

from helpers.golden_fakes import CASE, Fake, _attempt_args, env, flaky  # noqa: F401
from helpers import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
from tools.golden import golden  # noqa: E402
import jsonfile  # noqa: E402
import opinion_results  # noqa: E402
import run_config  # noqa: E402
import ship_lock  # noqa: E402
import suite_time  # noqa: E402


def record(monkeypatch):
    calls = []
    real = jsonfile.write_atomic

    def rec(path, data, **kw):
        calls.append((str(path), data, kw))
        return real(path, data, **kw)

    monkeypatch.setattr(jsonfile, "write_atomic", rec)
    return calls


def test_ship_lock_write_mode_0600_no_mkdir(tmp_path, monkeypatch):
    calls = record(monkeypatch)
    p = tmp_path / "ship-x.lock"
    ship_lock._write(p, {"a": 1})
    assert p.read_text() == json.dumps({"a": 1})
    assert p.stat().st_mode & 0o777 == 0o600
    assert calls[0][2] == {"mode": 0o600, "mkdir": False}
    assert [x.name for x in tmp_path.iterdir()] == [p.name]


def test_suite_time_trim_mode_0600_keeps_last_rows(tmp_path, monkeypatch):
    calls = record(monkeypatch)
    p = tmp_path / "t" / suite_time.NAME
    total = suite_time.KEEP + suite_time.SLACK + 1
    for i in range(total):
        assert suite_time.record(p, {"i": i})
    rows = suite_time.load(p)
    assert [r["i"] for r in rows] == list(range(total - suite_time.KEEP, total))
    assert p.stat().st_mode & 0o777 == 0o600
    assert calls[-1][2] == {"mode": 0o600, "mkdir": False}


def test_suite_time_trim_failure_keeps_row(tmp_path, monkeypatch):
    p = tmp_path / suite_time.NAME
    total = suite_time.KEEP + suite_time.SLACK
    p.write_text("".join(json.dumps({"i": i}) + "\n" for i in range(total)))

    def boom(*a, **k):
        raise OSError("disk")

    monkeypatch.setattr(jsonfile, "write_atomic", boom)
    assert suite_time.record(p, {"i": total}) is True
    assert len(suite_time.load(p)) == total + 1
    assert [x.name for x in tmp_path.iterdir()] == [p.name]


def test_run_config_write_active_same_text(tmp_path, monkeypatch):
    calls = record(monkeypatch)
    cfg = {"b": 1, "a": {"z": 2}}
    dest = run_config.write_active(tmp_path / "new" / "sd", cfg)
    assert dest.read_text() == json.dumps(cfg, indent=1, sort_keys=True)
    assert calls[0][2] == {}
    assert [x.name for x in dest.parent.iterdir()] == [dest.name]


def test_opinion_results_save_no_mkdir(tmp_path, monkeypatch):
    calls = record(monkeypatch)
    p = tmp_path / "o.json"
    opinion_results._save(p, {"é": 1})
    assert p.read_text() == json.dumps({"é": 1}, indent=1, ensure_ascii=False) + "\n"
    assert calls[0][2] == {"mkdir": False}
    with pytest.raises(FileNotFoundError):
        opinion_results._save(tmp_path / "missing" / "o.json", {})


def test_golden_row_written_atomically(env, tmp_path, monkeypatch):
    monkeypatch.delenv("SUPERLITE_FLEET_WORKER", raising=False)
    calls = record(monkeypatch)
    flaky(env, [True])
    fake = Fake()
    fake.patch = lambda wt, base: "diff --git a/a b/a\n"
    monkeypatch.setattr(golden, "golden_seal", fake)
    f, d, r, argv = _attempt_args(tmp_path, env.repo, extra=["--earlier", "0.5,1.0"])
    assert golden.main(argv) == 0
    row = json.loads(r.read_text())
    assert r.read_text() == json.dumps(row) + "\n"
    assert [c for c in calls if c[0] == str(r)][0][2] == {}
    assert [x.name for x in r.parent.iterdir()] == [r.name]
