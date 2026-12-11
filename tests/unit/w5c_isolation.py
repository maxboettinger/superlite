"""The isolation the fleet, opinion, backends, backlog, reporting and feedback unit modules share.

Each of them imports `_isolated_superlite_home`: the user's ~/.superlite history, machine load, MCP servers and host
session stay out of every test, and the late-bound providers are wired as the packaged CLI entry wires them."""
import atexit
import os
import shutil
import tempfile

import pytest

from _fixtures import HOST_VARS  # importing it drops the host vars, sets the disk floor 0 and a git identity
from superlite import cli

cli.wire()

# a session home at import: module-level ENV dicts and subprocesses never see the real ~/.superlite (#550)
_SESSION_HOME = tempfile.mkdtemp(prefix="sl-home-")
os.environ["SUPERLITE_HOME"] = _SESSION_HOME
atexit.register(shutil.rmtree, _SESSION_HOME, True)
os.environ["SUPERLITE_GUARD_SECONDS"] = "30"  # the judge's wall-clock budget under suite load (#739)

_HOMES = {"SUPERLITE_HOME": "_sl_home", "SUPERLITE_USER_TEST_CMD": "_user_test_cmd.json",
          "SUPERLITE_DERIVED_DATA_HOME": "_derived_data", "SUPERLITE_SCRATCH_HOME": "_scratch"}
# real commits; no disk floor, forecast inputs, machine gate, MCP server, lead cap, tracker or auth status of this host
_QUIET = {"SUPERLITE_AUTOCOMMIT": "1", "SUPERLITE_DISK_FLOOR_GB": "0", "SUPERLITE_DISK_WARN_GB": "0",
          "SUPERLITE_DISK_REMEASURE_S": "0", "SUPERLITE_FORECAST_LIVE": "0", "SUPERLITE_MACHINE_LIMIT": "0",
          "SUPERLITE_MACHINE_FLOOR": "0", "SUPERLITE_MCP_CHECK": "0", "SUPERLITE_LEAD_CAP_LIVE": "0",
          "SUPERLITE_IN_PROGRESS_LIVE": "0", "SUPERLITE_AUTH_STATUS_LIVE": "0"}


@pytest.fixture(autouse=True)
def _isolated_superlite_home(tmp_path, monkeypatch):
    for key, value in {**_QUIET, **{k: str(tmp_path / v) for k, v in _HOMES.items()}}.items():
        monkeypatch.setenv(key, value)
    for var in HOST_VARS:
        monkeypatch.delenv(var, raising=False)
