#!/usr/bin/env python3
"""The T3 worker backend's old flat name: T3Backend lives in fleet.adapters and map_status in fleet.wire (W3-B); both are re-exported here.

A stopped worker's thread gets a `t3-settle:` line (t3_client.settle_line) from fleet_io, so the coordinator model settles it (#1565).
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING

from superlite.fleet.wire import _IDLE, _WORKING, STOP_LINE, latest_stop, map_status, waiting_bg  # noqa: E402,F401 | moved there (W3-B); flat callers keep these names
from superlite.fleet.adapters import _switch, _t3_workers, T3Backend  # noqa: E402,F401 | moved there (W3-B); flat callers keep these names

if TYPE_CHECKING:
    pass


