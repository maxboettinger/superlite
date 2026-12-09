"""dispatch: the evict line says an agent was removed from the pool (#1564).

Real sibling scripts, no fake: dispatch reads and writes pool.json, pool.py removes the agent."""
from __future__ import annotations

import sys

from test_dispatch_evict import AGENTS, go, pool_file, read
from test_plan_tools import SCRIPTS, run
from test_routing import mixed

sys.path.insert(0, str(SCRIPTS))
import dispatch as dispatchmod  # noqa: E402

POOL = SCRIPTS / "pool.py"


def test_evict_line_says_removed(tmp_path):
    p = mixed(tmp_path)
    f = pool_file(tmp_path, AGENTS)
    cp = go(tmp_path, p, f)
    assert "evict=s_old 20 tasks done; removed from pool" in cp.err.splitlines()
    assert "evict=h_old 20 tasks done; removed from pool" in cp.err.splitlines()
    assert "s_old" not in [ag["id"] for ag in read(f)["agents"]]
    cp = run(POOL, "remove", "s_old", "--pool", f, cwd=tmp_path)
    assert cp.returncode == 2 and "unknown agent: s_old" in cp.err


def test_run_returns_suffixed_reasons(tmp_path):
    p = mixed(tmp_path)
    f = pool_file(tmp_path, AGENTS)
    _, evict = dispatchmod.run(str(p), f, tmp_path / "l.md", gate=False)
    assert evict["s_old"] == "20 tasks done; removed from pool"


def test_kept_agent_has_no_suffix(tmp_path, monkeypatch):
    p = mixed(tmp_path)
    f = pool_file(tmp_path, AGENTS)
    monkeypatch.setattr(dispatchmod, "drop_evicted", lambda pool_path, evict: [])
    _, evict = dispatchmod.run(str(p), f, tmp_path / "l.md", gate=False)
    assert evict["s_old"] == "20 tasks done"
