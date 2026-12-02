# tests/scripts/test_fleet_lead_floor_1374.py: the lead env pins main's disk floor, the plan brief carries the rules (#1368, #1374)
from pathlib import Path
import test_fleet  # noqa: F401  (puts the scripts folder on sys.path)
import fleet_lead as fl  # noqa: E402
import backlog_brief as bb  # noqa: E402

SL = "/s/sl"


def test_lead_env_pins_main_floor():
    m, l = Path("/m/.superlite"), Path("/wt/.superlite")
    assert fl.lead_env(m, l, "W2", "/u/.claude", {"HOME": "/u"}, [])["SUPERLITE_DISK_FLOOR_MIN_GB"] == "20"
    assert fl.lead_env(m, l, "W2", "/u/.claude", {"SUPERLITE_DISK_FLOOR_GB": "12"}, [])["SUPERLITE_DISK_FLOOR_MIN_GB"] == "12"
    assert fl.lead_env(m, l, "W2", "/u/.claude", {"SUPERLITE_DISK_FLOOR_GB": "0"}, [])["SUPERLITE_DISK_FLOOR_MIN_GB"] == "0"


def test_plan_brief_carries_rules():
    t = fl.plan_brief(Path("/r/b/docs/plans/p.md"), Path("/r/b"), SL).split("\n")
    i = t.index(bb.CODE_RULE.format(sl=SL))
    assert t[i + 1:i + 4] == [bb.HOST_RULE.format(sl=SL), bb.GATE_RULE.format(sl=SL), bb.CONFLICT_RULE]
