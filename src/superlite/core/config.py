"""Machine and dispatch defaults (W2.0, from assign and backlog_cap). L0: stdlib only; the donors re-export."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

DEFAULT_CONTEXT_K = 20.0


DEFAULTS = {"lead_units": 2, "leads_per_repo": 6, "leads_per_machine": 12, "lead_weekly_max": None}


def _pos_int(v: object) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v > 0


def _pct_ok(v: object) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < v <= 100


def _read_json(home: str | Path) -> tuple[dict[str, Any] | None, str]:  # (object, why) of <home>/machine.json; why "" when read, "missing" when absent
    try:
        data = json.loads((Path(home) / "machine.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, "missing"
    except (OSError, ValueError, RecursionError):
        return None, "machine.json unreadable"
    return (data, "") if isinstance(data, dict) else (None, "machine.json unreadable")


def machine_cfg(home: str | Path) -> dict[str, Any]:
    """The limits of machine.json with defaults; keys present but invalid are listed in cfg["_invalid"] as notes."""
    cfg: dict[str, Any] = dict(DEFAULTS)
    bad: list[Any] = []
    data, _ = _read_json(home)
    for key, default in DEFAULTS.items():
        if not data or key not in data:
            continue
        v = data[key]
        if (_pct_ok(v) if key == "lead_weekly_max" else _pos_int(v)):
            cfg[key] = v
        else:
            bad.append("machine.json %s invalid, default %s" % (key, "none" if default is None else default))
    if bad:
        cfg["_invalid"] = bad
    return cfg
