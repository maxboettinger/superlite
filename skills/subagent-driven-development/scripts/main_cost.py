#!/usr/bin/env python3
"""Main's cost per plan round (#680): notes main's sessions in backlog.json, writes one main row per round.

A main row sums main's session transcripts since the previous main row's window end; a session whose transcript is gone is listed as unmeasured.
Recording never raises: note_session and record_main return None on any error."""
from __future__ import annotations

import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package
from _backlog_base import note_session  # noqa: E402,F401 | moved there (W3-C): backlog_run is a layer below this file
from superlite.metrics.main_cost import *  # noqa: E402,F403 | the L1 part moved there (W2-B); flat callers keep these names
