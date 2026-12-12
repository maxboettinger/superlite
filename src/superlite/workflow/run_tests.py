#!/usr/bin/env python3
"""Run pytest, parse the junit XML, print one summary line.

A `--fast` path that maps to no test filter (a Swift file in no test target under an `{only_testing}` or `{names}` template) is named and skipped, and a run left with no path exits 2, never the unfiltered suite (#1119); the Node `node_modules` guard looks in the run root and its parents up to the repository top, and a `uv run --no-project` test command with no Python environment runs in the project's (#1120); one whose only environment is a .venv above the tree or project root (a worktree nested in the main checkout) runs in that root's own `uv run --frozen --project` environment (#1133).

    run_tests.py [--fast PATHS... | --full | --affected [--base REV] [--files F...]] [--log PATH] [--ledger PATH]
                 [--summary PATH] [--background] [-m EXPR]
    run_tests.py --task Tn --record [--fast PATHS | --full] [--env K=V] [--also F]   (re-record snapshot references in Tn's isolated tree and copy them back, #1176)
    run_tests.py --run CMD [--scope WORD] [--background]   (an ad-hoc check, #1787: CMD runs from the project root; a test count in its output counts, else its exit code is one passed or one failed; mode `recorded`, scope default adhoc; no incident, stamp or check; it takes no other mode)
    run_tests.py --record --passed N [--failed N] [--skipped N] [--seconds S] [--scope WORD] --command CMD   (a result run outside run_tests; mode `recorded` with its scope, default external, never the full run; report only, closes no incidents; --command without --record exits 2)
    run_tests.py [--timeout S] [--summary PATH] --wait [PATH]   (without --timeout: the run's predicted remaining time + 60 s, at least 540 s, at most one harness call less 60 s, `BASH_MAX_TIMEOUT_MS` / 1000; a timeout line says how long the run is predicted to need and when the cap cut the wait)

finish_run writes the incidents and the ledger line before the summary, so a `--wait` that returns on the summary finds both (#1789); telemetry and the unit stamp come after.

The test command comes from, in order: the project's `.superlite/test-cmd.json`, the main checkout's, the user-level entry for the detected language (`~/.config/superlite/test-cmd.json`), then detection.
Every exit path leaves a summary: a usage error, an unknown task, a missing pytest, an unprepared tree or a crash (`run_tests crashed: ...`, exit 2) writes a red zero summary; `--wait` names a background run whose process died (its pid sits in `<summary>.pid`) and the log of one that timed out.
A foreground full run also keeps its summary as `test-summary-full.json` beside the summary; no later fast, recorded or failed run overwrites it (#593). A `--fast` test file carrying a marker the project's addopts `-m` deselects runs with `-m "<marker> or (<addopts expr>)"` and says so on stderr; an explicit `-m` wins.
A macOS `xcodebuild test` outside the desktop login session (`launchctl managername` not `Aqua`) stops before any run with an ENV-ERROR (exit 2); `SUPERLITE_GUI_CHECK=0` and `"lock": false` skip the check (#561). A remote write worker (`SUPERLITE_REMOTE_SNAPSHOT` set) whose test-cmd.json sets `"lock": false` gets exit 2 for a full run, since the lead runs the full suite (#1362).
xcsift console log lines listed under errors[] never fail a run that exited 0 with no failed test: they surface as one `WARNING` (#1091); `python -m unittest` output (alone or chained with `&&`) is read for its `Ran N tests` counts and failing ids (#1092).
A red xcodebuild run that never reached its test runner (testmanagerd) is the same ENV-ERROR stop, not a failing test (#561).
A red pytest id in the output is placed at its file with its message and line when the file exists, else it stays `-::<id>: <message>` (B119).
A red Swift (xcodebuild) run reports each failure at its file and line (`failure_sites`, #499); a counted `--fast` run limited to Swift files covers them, so a later green run closes those files' located failures and an uncounted run closes none.
When a run prints no test count and exits 0, the stop names the runner's own "no tests" line (`; runner: <line>`).
Every run keeps its full output (pytest with `-rP`, so a passing test's prints show) in `<summary stem>.output.log` beside the summary (newest 20 kept); the summary's `output` names it, a foreground run prints `run_tests: output <path>` and `--wait` prints `output: <path>` right before its summary line (#501). `--wait`'s stdout JSON leaves out `files` and the keys its stderr lines print (`WAIT_STDERR_KEYS`: output, warning, tree, lacks, drift, result_bundles, references (#1176)); the summary file its `summary` key names keeps them (#1085).
`--task Tn --record` (#1176) is no test verdict: on an isolated stack (test-cmd.json `"isolate": true`, else exit 2 naming `--fast PATHS --task Tn --env SNAPSHOT_TESTING_RECORD=all`) it sets `SNAPSHOT_TESTING_RECORD` and `TEST_RUNNER_SNAPSHOT_TESTING_RECORD` (default `all`; a caller `--env` for either key sets both), drops the `--fast` test files' `__Snapshots__/<stem>/` references Tn owns in its tree, runs, then copies the new and changed ones back to the run root (and removes the dropped ones when the run counted a test; a file the run root changed meanwhile or outside Tn's Owns stays, named `not_copied`). `-- ARGS` go to the test command (#1307), and a dropped reference in a folder the run wrote no file in is restored (`kept`). The summary has `mode` `record` and `references`; no incident, unit stamp or `test-summary-full.json`; ledger line `- tests record ...`; exit 0 when a file was copied or removed, 1 when nothing was recorded, 2 for a usage error (`--passed`, `--command` or `--scope` with `--task`).
A no-result stop keeps its command, exit and output in `.superlite/no-result-*.log` (newest 20) and its incident carries them as `target`, `command`, `exit`, `log`.
An isolated tree run writes `tree` (relative to the run root), `lacks` (changed files of the run root the tree lacks) and `drift` (files that changed while it ran) to the summary, and a run whose command or output names an `.xcresult` result bundle writes `result_bundles` (a tree run warns about one outside its tree, except a `maxapp` command); `--wait`, `fleet wait --tests` and one stderr line `run_tests: tested <tree; lacks; drift; bundle>` (`run_tests: result bundle <path>` without a tree) repeat them (#818).
An isolated `--task` run prints a stderr `tree` line; its `--fast` tree overlays every working-tree change except files owned by unfinished sibling tasks (kept at base, named on the line; an unfinished task's newest fleet report files count as its files, and a changed file no task owns that a started sibling's plan text names is kept too unless the task's own text names it, #1179; a new file no task owns that a running sibling points at by its folder or text is kept the same way, unless `--fast` names it, #1508), a `--full` tree the task's own files.
A fleet worker's `--fast` run without `--task` (package reviewer, fixer; not a lead) on an isolated stack runs in its own tree `.superlite/trees/worker-<Wn>`: every working-tree change except files of unfinished tasks and changed files another busy fixer's or reviewer's brief names (#479); `--full` runs stay in the run root.
`--worker NAME` (1 to 64 of `[A-Za-z0-9_-]`, else exit 2) gives a fleet-off (in-process Agent) reviewer or fixer the same tree as `worker-NAME`; a fleet worker's own id wins (#826).
A run from inside a reviewer's mutation tree (`<project>/.superlite/mutate/NAME`, `sl mutate`, #1178; also from a subfolder) runs in that tree, never in a worker or task tree (`--worker` and the fleet worker id are ignored, `--task Tn` only picks Tn's `**Tests:** cmd=` command, never a task tree, and a path owned by one plan task with a `cmd=` implies it; `--also`, `--record` and `--affected` exit 2, #1387): summary, log, ledger, incidents, setup marker and telemetry go to the tree's own `.superlite/` (`SUPERLITE_STATE_DIR` for the run and its children; explicit `--summary`, `--log`, `--ledger` win), the project's `.superlite/test-cmd.json` is copied there when the tree has none, every `.superlite/<path>` that file names is linked from the project when the tree lacks it, a non-Python build stays in the tree with the project's `node_modules` linked in (not for a `maxapp remote` command: those links are removed, #1419), and a `--full` run neither uses nor writes a suite stamp. A --background run there that is the tree's first (no - tests line in the tree's ledger) on a compiled stack (isolate) prices the cold build: its predicted length times predict.cold_factor (test-cmd.json cold_factor wins, default 2.2), named in predicted_from and one stderr line (#1205). A --background run that is the first in a task tree or a worker tree whose folder (.superlite/trees/<key>) does not exist yet, on a compiled stack, is priced the same way, named "fresh task tree" or "fresh worker tree" (measured: the same cold build as a mutation tree, #1215).

An isolated tree links `.superlite/` to the project's, so a test command finds its scripts there. Before each run, every overlaid file whose bytes changed since the tree's last run gets a fresh mtime (`.superlite/trees/<task>.digests.json`), so a build tool sees the edit (#507).
With --task Tn whose plan **Tests:** field holds cmd=<command>, the run executes that command instead of the project's runner (a fast run; --fast paths are not passed; with no readable count its exit code is one test). The --fast paths no word of cmd= names then run next, in the same call, as `--task Tn --fast <those paths>` would for a task without cmd= (#1782): one summary (counts summed, `paths_run_after_cmd`, `outputs` = [cmd= log, leftover log]), one ledger line, one incident append; a cmd= stop ends the call as before. A leftover that is missing, no test file, a non-`.py` file under the built-in pytest runner or a Swift file in no test target, every leftover when the fast runner takes no paths, and every leftover of a call with --record, -m, pass-through args, an isolated stack or a mutation tree stay named in `paths_not_run`.
`--also F [F ...]` (needs `--task`; relative paths read from the caller's cwd) records `Ruling: Tn also commits F` in the ledger before the run, so the tree holds F and commit_task commits it; a red tree run names up to 5 changed files the tree lacks and suggests it.

Prints `passed failed skipped seconds` (errors count as failed). Each failing
test becomes a `test-failure` incident; on a --full run each test file whose
tests all pass becomes a `verified` incident (once per distinct entry). With `--task Tn` each
`test-failure` incident carries `task`, and a later run closes that task's open ones whose test
now passes (`resolution` `fixed`, as `sl incident resolve` writes it); a green `--task` run closes that task's `-` failures and re-logs other tasks' open ones there, and a green `--full` run without `--task` closes every run_tests failure (#380); no rule closes an entry logged at or after the run's start, and that order is the incident log's size when the run starts, not the clock (#1873); a pytest run that produces
no results logs one `no-result` incident (so does a non-Python run that prints no test count: `no tests ran:`). A `--fast` path that does not exist (node suffix `::` ignored) is a usage error: exit 2, `test path not found`, no incident; a `--fast` value with spaces is split into paths unless it is one existing path; a missing `.py` path counts too when the test-cmd.json command is pytest; the built-in pytest runner refuses an existing non-`.py` path (exit 2, no incident); an xcsift JSON summary places each failure at its file and line. A pytest exit 4 (pytest's usage error) is a usage error too: exit 2, `pytest usage error (exit 4): <pytest's ERROR: line> (cwd C)`, no incident (#1173). A Node project without `node_modules` is refused the same way
(exit 2, `node_modules missing in <dir>: run <install> first`, no incident); in an isolated `--task` tree the root's and each workspace package's `node_modules` are symlinked in first (relative link, no setup command; a `maxapp remote` command gets no link and loses earlier ones, #1419), and the guard checks the tree. Appends
a `tests` line to the progress ledger. On every run it also writes
`.superlite/test-summary.json` (--summary), the file `plan_tools packet` reads:
`{"passed": N, "failed": N, "skipped": N, "seconds": S, "mode": "fast|full",
"failures": ["file::test: message", ...], "skipped_tests": ["file::test", ...],
"files": {"file": [passed, failed], ...}, "started": EPOCH}` (the background pointer also records `"mode"`)
(a run where pytest produced nothing records failed=1 and the reason, also as `"error"`). Exit 0 when nothing failed, 1 when a
test failed or none ran, 2 when pytest could not run.
A test command that exits nonzero while its JUnit report or output holds no failed test is red (#1491): one failure names the cause from pytest's own markers (`pytest interrupted (exit N): ...`, `pytest collection error`, `pytest internal error`, `pytest usage error`), else `exit code N from `cmd`: <last line>`; such a run writes no `verified` incident and takes no stamp. The built-in runner's exit 2 or 3 is such a red result when its report counted a test, else a no-result stop.

--background starts a detached run of the same command, prints `summary: <path>`, a `next:` line (run the wait line now, in the foreground; do not end your turn until it reports) and, last, the `wait:` line, and exits 0
at once. Each background run gets its own summary file (`test-summary-<id>.json` next to
--summary) and the pointer `test-summary.latest` (atomic) names the newest run; when a run
finishes it also publishes its summary to --summary, unless a newer run has started since.
--wait blocks until the pointed run's own summary exists (an older summary never counts),
prints it, and exits 0 green, 1 red, 2 on timeout or when no background run was started.
--wait PATH waits on exactly that run's summary (the `summary:` line; --background also prints
`wait: <abs>/sl run_tests --wait <path>` with the absolute path of the sl launcher, copy it verbatim); bare --wait uses the shared pointer.
Put --wait last or before another flag: argparse takes a following word as its PATH.
A green --full run (not --task, not --fast, not --record) in a git toplevel holding `scripts/test_layers.py` also stamps the
unit layer green (a configured test command too) (`run_tests: unit layer stamped`), from digests taken before the run, so a file changed during it stays stale; a stamp
error prints `run_tests: unit layer not stamped: <err>` and never changes the exit code. `--record` never stamps.
A Swift `--fast` run whose template holds `{only_testing}` maps each test file to `-only-testing:<Target>/<Suite>` (target from the project's target membership: Sources phase files, synchronized folders, Package.swift paths; then folder names); a path outside every test target is named and skipped, never widened to the unfiltered `test` command (#1119, was #398).
Every test subprocess (pytest, a test-cmd.json command and its setup) gets the environment without `SUPERLITE_FLEET_*` variables (a fleet pane's worker, role and parent dir) and without the host variables `SUPERLITE_STATE_DIR`, `SUPERLITE_SESSION_ID`, `CLAUDE_CODE_SESSION_ID`, `CLAUDE_PROJECT_DIR` and `SUPERLITE_PROJECT_DIR`, so a test that spawns sl never reaches the host run's `.superlite` (#1808; a mutation tree's child keeps the tree's own `SUPERLITE_STATE_DIR`); a test-cmd.json `env` entry still applies on top.
`--env K=V` also reaches a `maxapp remote` test command (test, test_file, the --base-skips rerun): `K=V <command>` goes in front of its one quoted remote command word (`export K=V; <command>` before a compound command or one that expands `$K`); one with no command word (the `.maxapp` `ci` key) or several words exits 2 naming that form. A full run with `--env` takes no maxapp test stamp, and `--base-skips` passes `--env` to its base run (#1405).
A full run with `--env` is no suite verdict (#1413): its summary has mode `env` and an `env` key (the keys), it takes no unit stamp, writes no `test-summary-full.json` and no `verified` incident, closes no failure as `the full suite passed`, and its result line ends `; --env K: not the suite verdict`; `--base-skips --env` prefers the env run. `-- ARGS` reach a `maxapp remote` command inside its one quoted word (before an inner pipe, as for a local command); a command with no command word or several words exits 2 naming the form maxapp remote [options] '<command>'.
A test-cmd.json `{only_testing}` placeholder in a project with no Swift files is refused before the run (exit 2, `test-cmd.json uses {only_testing}, the Xcode (Swift) placeholder, ...`, no incident; `--background` refuses in the parent).
`--wait` ends with a stderr summary line (`tests (full): P passed, F failed`), looks once more at its deadline, and on a timeout names the live pid and the rerun command; a runner's output goes to temp files, so a child left running cannot hold the run.
`--limit S` (default 3600; 0 = none) kills a test command's whole process tree after S seconds: exit 2, a red summary `wall-clock limit: test run killed after S s` and a `no-result` incident.
SIGTERM and SIGHUP on a run kill its test processes and leave a red summary (`run_tests stopped by SIGTERM; ...`, exit 2).
With `--task Tn` every summary carries `"task"` and `--background` also writes `test-summary-<Tn>.latest`; `--wait <earlier run of Tn>` then waits on Tn's newest run and says so on stderr.
`-m EXPR` selects a pytest marker (`-m EXPR` goes onto the pytest argv, or onto a test-cmd.json pytest command; a runner that is not pytest is a usage error, exit 2) and makes the run a fast (narrowed) run. A pytest exit 5 stops with `pytest collected nothing (exit 5): <cause>`: all tests deselected (by `-m`, or by a deselecting `-m` in the project's addopts), or the paths hold no tests.
A `--full` run holds a machine-wide lock per toolchain (`<superlite home>/locks/full-suite-<toolchain>.lock`, flock; the OS frees it when the process ends; toolchain = python, xcode, or the test-cmd.json language, shell by default) around its test command, so full suites of one toolchain on one machine run one at a time while other toolchains run alongside (#550). A `--fast` run whose paths the test command cannot take runs the whole command (#708) and passes the same gate, admission or lock, unless it is narrowed by `-m`, test-selecting pass-through args or an honoured marker; its label stays fast (#714). Pass-through words that only add gates or warnings (`-x`, `--exitfirst`, `--cov*`, `--no-cov`, `--no-cov-on-fail`, `--maxfail`, `-W`, `--pythonwarnings`, `-p`, and their values) do not narrow a run, so a `--full` run with only those stays full; every other pass-through word (a path, node id, `-k`, `-m`) makes it fast (#1199). A waiting run prints `run_tests: waiting for the python full-suite lock (held by pid P in ROOT (task T) since HH:MM:SS, N min ago; its last full run took M min); python full runs on one machine run one at a time, in arrival order: queue place N of M` (a free lock with another waiter first: `(next in line: pid Q in ROOT)`; waiters queue first come first served in `<lock>.queue`, #655), then `run_tests: full-suite lock taken after N s`. The test processes get `SUPERLITE_FULL_SUITE_LOCK=<pid>`, so a nested run skips the lock. `--lock-wait S` (default 3600; 0 = no limit) bounds the wait: exit 2, a red summary `full-suite lock: still held by ... after S s (run_tests --lock-wait S; 0 = no limit)`, no incident. `--wait` names the lock a background run still waits for; every waiting run writes `<summary>.lockwait` (lock, holder, pid, since, place, queued). `~/.superlite/machine.json` `"admission"` says per toolchain how a full run is admitted (#659): a list `["<gate>", "run", "--"]` is the admission command for every toolchain; an object keyed by toolchain (python, xcode, shell, ... and an optional `"default"`) holds per key a list (admission command), `"self"` (the machine admits the run itself: no lock, no wrap, `SUPERLITE_FULL_SUITE_LOCK` set for nested runs; right only when the machine's gate really admits that toolchain's test command) or `"lock"` (the full-suite lock); no entry means the lock. The run names which applied, once, as `run_tests: full run through the admission command <gate> (...); no full-suite lock`, `run_tests: full run admitted by the machine itself (...)` or `run_tests: full run under the <toolchain> full-suite lock (...)`. With a command the commands run behind that argv prefix with no lock, the wait for the gate's start shows once as `waiting for the admission command <gate> to start the full run` (and `--wait` names it), the wait is left out of the run's seconds, and `--lock-wait S` bounds it (exit 2, red summary `admission: <gate> did not start the full run after S s`). An unusable entry, a missing command, or a gate that exits before the tests start prints one warning and the run takes the lock (#655). A lock file that cannot be opened prints `run_tests: full-suite lock not taken: ...; running without it`.
A run in an isolated tree builds there: an `xcodebuild` word in the command (not `-list`, not one that already has `-derivedDataPath`) gets `-derivedDataPath <tree>/.build/DerivedData`, so the build output (module cache included) goes with the tree (#574); the tree is marked busy while the run lasts.
Before each run (the run process, not the `--background` parent) the disk is checked (`trees.disk_gate`): below the floor the run stops (exit 2, red summary `disk: ...`, no tree made), below the warn level it prints a `disk: WARNING` line. Each run also removes the trees nothing needs (committed tasks, stopped workers' trees; never its own or a busy one) and orphaned DerivedData of removed trees. An `ENOSPC` anywhere ends the run with one `run_tests: disk full (ENOSPC): ...` line, exit 2, no traceback.
A tree run exports `SUPERLITE_DERIVED_DATA_PATH=<tree>/.build/DerivedData` to the test command and its setup (a test-cmd.json `env` entry of that name wins), so a project script can pass it to xcodebuild (#614).
It also empties `<tree>/.build/snapshot-artifacts` and exports it as `SNAPSHOT_ARTIFACTS` and `TEST_RUNNER_SNAPSHOT_ARTIFACTS` (a test-cmd.json `env` entry or `--env` wins) for failed-snapshot images; when it holds files the summary has `snapshot_artifacts` (`path`, `files`), and a red run (also `--wait`, never a record run) prints `run_tests: failed-snapshot images: <path> (N files)` (#1203).
A full run (no --task, no --destination, no Tests cmd=) of a `maxapp test` or `maxapp test --ios` command whose tree a green `maxapp test` stamp covers (suite_stamp.green_base, also when only not_code paths changed since) returns that result without a run (never when the run has pass-through args: the stamped run did not check them, #1199): one stderr line names the commit, tree, test count and changed paths, the summary carries a `stamp` key (#639). A maxapp test, build or smoke command takes the `xcode` full-suite lock, and a maxapp command gets no -derivedDataPath and no warning for it, because maxapp builds in its own pool (#627).

A Swift project with an Xcode project whose command has no xcodebuild word to rewrite and names no script reading that variable prints one `run_tests: WARNING` line per command (remembered in `.superlite/derived-data-warned.json`) (#614).
When the disk is below the warn level the run also removes module cache entries (`ModuleCache.noindex` under the DerivedData home) untouched for 24 h and prints `module cache: removed N entries` (#614); still below the warn level, it evicts the least recently written entries, never one written in the last 2 h, until the level is reached on the volume the cache is on, and prints `module cache: evicted N least recently written entries` (#1326); an eviction that freed no disk space (snapshots hold it) pauses eviction for an hour. One run per 10 minutes and DerivedData home walks the module cache (a stamp file there, locked during the walk); the others skip both steps, except below the floor, where every run waits for the running walk and walks itself.
A full run's platform warning (#598) reads the platforms a `maxapp test` command builds (#1076).
Stdlib only.
"""
from __future__ import annotations
import importlib
from superlite.core.harness import ENTRY, SCRIPTS

import argparse
import ast
import contextlib
import errno
import configparser
import hashlib
import io
import importlib.util
import json
import math
import os
import posixpath
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import traceback
import uuid
from collections.abc import Callable, Collection, Generator, Iterable, Mapping, Sequence
from types import ModuleType
from typing import Any, NoReturn, TypedDict
import xml.etree.ElementTree as ET
try:
    import fcntl
except ImportError:  # Windows: no flock
    fcntl = None
from pathlib import Path

from superlite.core import proc as pyrun  # noqa: E402
from superlite.testing import testcmd  # noqa: E402
from superlite.core import jsonfile  # noqa: E402
from superlite.testing import full_queue  # noqa: E402
from superlite.testing import full_gate  # noqa: E402
from superlite.testing import suite_stamp  # noqa: E402
from superlite.core import ship_tool  # noqa: E402
from superlite.testing import failure_sites  # noqa: E402
from superlite.testing import gui_session  # noqa: E402
from superlite.workflow import ledger as ct  # noqa: E402
from superlite.orchestrator import ledger as summary_ledger  # noqa: E402
from superlite.core import state  # noqa: E402
from superlite.testing import runner_core  # noqa: E402
from superlite.core.jsonfile import read_json  # noqa: E402
from superlite.testing.runner_core import full_lock_path, lock_holder, project_root, SEGMENT_END, XCODEBUILD  # noqa: E402,F401 | moved there (W2-A); flat callers keep these names
from superlite.plan import next_tasks as nt  # noqa: E402
from superlite.gitops import trees  # noqa: E402
from superlite.workflow import mutate  # noqa: E402
from superlite.testing import suite_time  # noqa: E402
from superlite.gitops import worktree  # noqa: E402


Failure = tuple[str, int, str]
Counts = dict[str, Any]  # passed, failed, skipped, skipped_tests
FileCounts = dict[str, list[int]]  # file -> [passed, failed]


class Half(TypedDict):  # one deferred half of a task cmd= plus leftover run: what finish_run's defer branch hands run_halves (#1782)
    counts: Counts
    failures: list[Failure]
    files: FileCounts
    seconds: float
    returncode: int
    covered: list[str] | bool | None
    output: str
    cause: str
DEFAULT_SUMMARY = ".superlite/test-summary.json"
FULL_COPY = "test-summary-full.json"  # the newest foreground full result, beside the summary (#593)
FULL_ERROR_COPY = "test-summary-full-error.json"  # the newest foreground non-killed full error, beside the summary (#2013)
SUMMARY_LOCK = "test-summary.lock"  # per-run-dir lock serializing pointer and shared summary mutations (#2013)
CURRENT_RUN_ID: str | None = None  # unique id of this run; write_summary stamps it across copies (#2013)
POLL_SECONDS = 0.5
DEFAULT_WAIT = 540.0
DEFAULT_LIMIT = 3600.0  # wall-clock seconds for one test run; 0 = none
LOCK_ENV = "SUPERLITE_FULL_SUITE_LOCK"  # exported to the test processes: the pid holding the lock
LOCK_POLL = 0.5
QUEUE_SEEN = 30.0  # seconds between a waiter's refreshes of its queue entry
DEFAULT_LOCK_WAIT = 3600.0  # seconds a full run waits for the lock; 0 = no limit
TARGET_COMMAND_CHARS = 200  # characters of its command a no-result target names
INCIDENT_COMMAND_CHARS = 300  # characters of its command a no-result incident keeps
CURRENT_TASK = None  # --task of this run; write_summary records it
WRITTEN = set()  # resolved summary paths this process wrote; main clears it
XCODE_OUT = re.compile(r"^\W*✘ Test |: error: -\[|^Test case '.*' failed on |\*\* TEST (?:FAILED|SUCCEEDED) \*\*", re.M)  # xcodebuild test output
STAMP = None  # the stamp a full run was answered from; write_summary records it, main clears it
SUITE_TIME: dict[str, Any] | None = None  # this full run's time against its base run (#1509); write_summary records it, main clears it
WARNING = ""  # the platform warning of this full run; write_summary records it, main clears it
AFFECTED = None  # the --affected selection of this run (base, changed, selected, reasons, untested); write_summary records it, main clears it
PATHS_NOT_RUN: list[str] = []  # the --fast paths a task cmd= did not run (#1579); write_summary records them, main clears them
PATHS_RUN_AFTER: list[str] = []  # the --fast paths a task cmd= did not name that the fast runner ran after it (#1782); write_summary records them, main clears them
OUTPUTS: list[str] = []  # the output logs of a merged task cmd= plus leftover run, cmd= log first (#1782); write_summary records them, main clears them
DROPPED = ""  # the dropped-paths note of this fast run; write_summary records it, main clears it
CHECK = None  # the check command result of this full run ({"command", "exit", "seconds"}); write_summary records it, main clears it
REF_DROP: dict[str, Any] = {"at": 0.0, "paths": []}  # the references a record run dropped from its tree and when; record_finish keeps the ones it never rewrote
OUTPUT = ""  # the full-output log of this run; write_summary records it, main clears it
TESTED: dict[str, Any] | None = None  # the isolated tree of this run (tree, lacks, path, overlay); write_summary records it, main clears it
WORKTREE = False  # a --task, fleet worker or --worker run that tested the run root, no isolated tree (#1372); write_summary records it, main clears it
ARTIFACTS = None  # the failed-snapshot folder of this tree run; write_summary records its file count, main clears it (#1203)
BUNDLES = []  # the .xcresult paths this run named; write_summary records them, main clears it
ENV_MODE = "env"  # the summary mode of a full run given --env: no suite verdict (#1413)
ENV_RUN: list[str] = []  # the caller's --env keys of this run; main sets it
EXIT_CAUSE = ""  # the cause of a nonzero exit with no failed test; such a run writes no verified incident; main resets it (#1491)
RECORDING = False  # --record with --task: a reference re-record run, no test verdict; main resets it
REMOTE_RUN: dict[str, str] | None = None  # --remote CMD (#1602) or --run CMD (#1787): {"scope", "command", "verdict": count | exit} of a run recorded as a recorded run, no incident or no-result log; main resets it


GATE_WAIT = re.compile(r"\bwaiting for (?:the build gate|a build slot|this checkout's build lock|a free job slot)\b")  # a line of a command queued at a build gate (#1372)


def not_started(text: str | None) -> str | None:  # the build gate wait line a run's output ends on (no later line), else None: the run was still queued (#1372)
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    return lines[-1] if lines and GATE_WAIT.search(lines[-1]) else None


class QueueSpans:  # per line: the time a command spent queued at a build gate, from output lines fed with the time they arrived (#1372)
    def __init__(self) -> None:
        self.total, self.opened, self.rest = 0.0, None, ""  # closed seconds, open span start, an unfinished line

    def feed(self, now: float, chunk: str) -> None:  # a wait line opens a span, the next other non-blank line closes it
        *lines, self.rest = (self.rest + chunk).split("\n")
        for ln in lines:
            if not ln.strip():
                continue
            if GATE_WAIT.search(ln):
                self.opened = now if self.opened is None else self.opened
            elif self.opened is not None:
                self.total += now - self.opened
                self.opened = None

    def closed(self) -> float:  # seconds of closed spans; an open span is not counted
        return float(self.total)

    def waiting(self) -> bool:  # True while a span is open
        return self.opened is not None


class LimitHit(Exception):  # a test command ran past --limit and its process tree was killed
    waiting = True  # False when output followed the build gate wait line (#1372)

    def __init__(self, seconds: float, text: str, command: str = "") -> None:
        super().__init__(f"limit {seconds:g} s")
        self.seconds, self.text, self.command = seconds, text, command


class LockBusy(Exception):  # the full-suite lock stayed held past --lock-wait
    def __init__(self, seconds: float, holder: dict[str, Any] | None) -> None:
        super().__init__(f"lock wait {seconds:g} s")
        self.seconds, self.holder = seconds, holder


def lock_toolchain(spec: dict[str, Any]) -> str:  # the toolchain a full run's lock is named for: python, xcode, or the spec's language
    if spec.get("python"):
        return "python"
    command = str(spec.get("command") or "")
    tool = ship_tool.name()
    if "xcodebuild" in command or tool and re.search(rf"(?:^|[\s/]){re.escape(tool)}\s+(?:test|build|smoke)(?=\s|$)", command):  # a maxapp test, build or smoke runs xcodebuild in the pool
        return "xcode"
    language = re.sub(r"[^a-z0-9]+", "-", str(spec.get("language") or "").lower()).strip("-")
    return language or "shell"


def holder_text(info: dict[str, Any] | None) -> str:  # `pid P in ROOT (task T) since HH:MM:SS`
    if not info:
        return "another run"
    text = f"pid {info.get('pid')} in {info.get('root')}"
    if info.get("task"):
        text += f" (task {info['task']})"
    started = info.get("started")
    if isinstance(started, (int, float)) and not isinstance(started, bool):
        text += " since " + time.strftime("%H:%M:%S", time.localtime(started))
    return text


def wait_detail(holder: dict[str, Any] | None) -> str:  # `pid P in ROOT (task T) since HH:MM:SS, N min ago` plus the holder root's last full run length when known
    text = holder_text(holder)
    if not holder:
        return text
    started = holder.get("started")
    if isinstance(started, (int, float)) and not isinstance(started, bool):
        text += f", {max(0, int((time.time() - started) / 60))} min ago"
    try:
        last = json.loads((Path(str(holder.get("root"))) / ".superlite" / FULL_COPY).read_text(encoding="utf-8"))["seconds"]
        if isinstance(last, (int, float)) and not isinstance(last, bool) and last > 0:
            text += f"; its last full run took {round(last / 60)} min"
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return text


def note_holder(note: str | Path) -> dict[str, Any] | None:  # the lock's current holder named by a .lockwait note; the note's own copy, or a bare old-style holder dict, when the lock is free
    try:
        data = json.loads(Path(note).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    if "lock" not in data:  # a note from before the per-toolchain locks is the holder itself
        return lock_holder(note)
    current = lock_holder(data["lock"]) if isinstance(data["lock"], str) else None
    inner = data.get("holder")
    return current or (inner if isinstance(inner, dict) and isinstance(inner.get("pid"), int) else None)


def admission_note(note: str | Path) -> dict[str, Any] | None:  # the .lockwait note of a run waiting for the admission command, None for any other note or a dead pid
    try:
        data = json.loads(Path(note).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("admission"), str) or not isinstance(data.get("pid"), int):
        return None
    return data if full_queue.pid_alive(data["pid"]) else None


def lock_name(note: str | Path) -> str:  # the toolchain in a .lockwait note's lock path, python for an old-style note
    try:
        name = Path(json.loads(Path(note).read_text(encoding="utf-8"))["lock"]).stem
    except (OSError, ValueError, KeyError, TypeError):
        return "python"
    return name[len("full-suite-"):] if name.startswith("full-suite-") else "python"


def is_ancestor(pid: int) -> bool:  # ps calls; True when pid is a parent, grandparent... of this process
    cur = os.getppid()
    for _ in range(64):
        if cur <= 1:
            return False
        if cur == pid:
            return True
        try:
            out = subprocess.run(["ps", "-o", "ppid=", "-p", str(cur)], capture_output=True, text=True, timeout=10).stdout
            cur = int(out.strip())
        except (OSError, ValueError, subprocess.SubprocessError):
            return False
    return False


@contextlib.contextmanager
def full_suite_lock(a: argparse.Namespace, label: str, toolchain: str = "python", enabled: bool = True) -> Generator[None]:  # polls; a full run holds the machine-wide lock around its test command
    if label == "full" and not enabled:
        print('run_tests: no full-suite lock: test-cmd.json sets "lock": false (its test command runs on another machine)', file=sys.stderr)
        yield
        return
    if label != "full" or fcntl is None:
        yield
        return
    path = full_lock_path(toolchain)
    holder = lock_holder(path)
    if holder and (os.environ.get(LOCK_ENV) == str(holder["pid"]) or is_ancestor(holder["pid"])):  # an outer run holds it for us, also when the env lost LOCK_ENV
        yield
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError as err:
        print(f"run_tests: full-suite lock not taken: {err}; running without it", file=sys.stderr)
        yield
        return
    note = Path(a.summary).with_suffix(".lockwait")
    me: dict[str, Any] = {"id": uuid.uuid4().hex, "pid": os.getpid(), "root": str(Path.cwd()), "task": a.task, "time": time.time(), "seen": time.time()}
    try:  # the finally frees the lock, leaves the queue and deletes the note
        t0 = time.monotonic()
        waited = False
        last_seen = time.monotonic()
        shown = None  # the (place, queued) the note holds
        while True:
            if time.monotonic() - last_seen >= QUEUE_SEEN:
                me["seen"], last_seen = time.time(), time.monotonic()
            snap: dict[str, Any]
            try:
                snap = full_queue.join(path, me)
            except OSError:  # an unwritable queue never blocks the run
                snap = {"place": 1, "queued": 1, "first": me}
            try:
                if snap["place"] != 1:  # only the queue head tries the lock
                    raise BlockingIOError
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                holder = lock_holder(path)
                if not waited:
                    waited = True
                    first: Any = snap["first"]
                    detail = wait_detail(holder) if holder else "next in line: " + holder_text(first)
                    print(f"run_tests: waiting for the {toolchain} full-suite lock (held by {detail}); {toolchain} full runs on one machine run one at a time, in arrival order: queue place {snap['place']} of {snap['queued']}".replace("(held by next in line:", "(next in line:"), file=sys.stderr)
                if shown != (snap["place"], snap["queued"]):
                    shown = (snap["place"], snap["queued"])
                    atomic_write(note, json.dumps({"lock": str(path), "holder": holder or {}, "pid": os.getpid(), "since": time.time() - (time.monotonic() - t0), "place": snap["place"], "queued": snap["queued"]}))
                remaining = None if a.lock_wait is None else a.lock_wait - (time.monotonic() - t0)
                if remaining is not None and remaining <= 0:
                    raise LockBusy(a.lock_wait, holder)
                time.sleep(LOCK_POLL if remaining is None else min(LOCK_POLL, remaining))
            except OSError as err:
                print(f"run_tests: full-suite lock not taken: {err}; running without it", file=sys.stderr)
                yield
                return
        with contextlib.suppress(OSError):
            note.unlink()
        if waited:
            print(f"run_tests: full-suite lock taken after {time.monotonic() - t0:.0f} s", file=sys.stderr)
        os.lseek(fd, 0, 0)
        os.ftruncate(fd, 0)
        os.write(fd, json.dumps({"pid": os.getpid(), "root": str(Path.cwd()), "task": a.task, "started": time.time()}).encode())
        earlier = os.environ.get(LOCK_ENV)
        os.environ[LOCK_ENV] = str(os.getpid())
        try:
            yield
        finally:
            if earlier is None:
                os.environ.pop(LOCK_ENV, None)
            else:
                os.environ[LOCK_ENV] = earlier
            with contextlib.suppress(OSError):
                os.ftruncate(fd, 0)
    finally:
        with contextlib.suppress(OSError):
            full_queue.leave(path, me["id"])
        with contextlib.suppress(OSError):
            note.unlink()
        os.close(fd)


class Gate:  # where a full run's commands run: through the admission command, or under the full-suite lock (#655)
    def __init__(self, a: argparse.Namespace | None = None, toolchain: str = "python", prefix: list[str] | None = None, stack: contextlib.ExitStack | None = None) -> None:
        self.a, self.toolchain, self.prefix, self.stack = a, toolchain, prefix, stack
        self.waited = 0.0  # seconds the admission command held the run before its tests started

    def run(self, cmd: str | list[str], limit: float | None = None, shell: bool = False, env: Mapping[str, str] | None = None, cwd: str | Path | None = None) -> subprocess.CompletedProcess[Any]:  # the run; LimitHit past `limit` seconds
        if self.prefix:
            assert self.a is not None and self.stack is not None  # a prefix is set only with an argparse namespace and an exit stack (full_run_gate)
            Path(self.a.summary).parent.mkdir(parents=True, exist_ok=True)  # the .lockwait note needs it in a project with no state folder yet
            try:
                r = full_gate.run_admitted(self.prefix, cmd, limit, self.a.lock_wait, {**(env if env is not None else os.environ), LOCK_ENV: str(os.getpid())}, str(cwd) if cwd else None,
                                           Path(self.a.summary).with_suffix(".lockwait"))
                self.waited += r.waited
                return r
            except full_gate.NotAdmitted as e:  # one warning, then the lock for the rest of the run
                print(f"run_tests: admission command {os.path.basename(self.prefix[0])} {e.reason}; running under the {self.toolchain} full-suite lock", file=sys.stderr)
                self.prefix = None
                self.stack.enter_context(full_suite_lock(self.a, "full", self.toolchain))
            except subprocess.TimeoutExpired as e:
                assert limit is not None  # a timeout fires only with a limit
                raise LimitHit(limit, (e.output or b"").decode("utf-8", errors="replace"), cmd if isinstance(cmd, str) else shlex.join(cmd)) from None
        return run_captured(cmd, limit=limit, **({"shell": True} if shell else {}), **({"env": env} if env is not None else {}), **({"cwd": cwd} if cwd else {}))


@contextlib.contextmanager
def full_run_gate(a: argparse.Namespace, label: str, toolchain: str = "python", enabled: bool = True) -> Generator[Gate]:  # per machine.json "admission": the admission command, the machine itself ("self") or the full-suite lock (#659)
    adm = full_gate.Admission(None, None, None, None)
    if label == "full" and enabled:
        adm = full_gate.admission_for(toolchain)
        if adm.warning:
            print(f"run_tests: {adm.warning}", file=sys.stderr)
        outer = os.environ.get(LOCK_ENV, "")
        nested = adm.mode is not None and outer.isdigit() and is_ancestor(int(outer))  # an outer run covers this one
        if nested and adm.mode in ("command", "self"):
            yield Gate(a, toolchain)
            return
        if not nested and adm.note:
            print(f"run_tests: {adm.note}", file=sys.stderr)
    if adm.mode == "command":
        with contextlib.ExitStack() as stack:
            yield Gate(a, toolchain, adm.argv, stack)
        return
    if adm.mode == "self":
        before = os.environ.get(LOCK_ENV)
        os.environ[LOCK_ENV] = str(os.getpid())
        try:
            yield Gate(a, toolchain)
        finally:
            if before is None:
                os.environ.pop(LOCK_ENV, None)
            else:
                os.environ[LOCK_ENV] = before
        return
    with contextlib.ExitStack() as stack:
        stack.enter_context(full_suite_lock(a, label, toolchain, enabled))
        yield Gate(a, toolchain)


class Stopped(Exception):  # SIGTERM or SIGHUP reached run_tests; run_tree kills the test processes on the way out
    pass


ALSO_RULING = "declared before the test run (run_tests --also)"  # the ledger text of an --also claim


def root_relative(x: str, cwd: str | Path, root: str | Path) -> str:  # x against cwd, unless only the root holds it: then x is already root-relative (#548)
    mine = os.path.relpath(os.path.join(cwd, x), root)
    bare = x.split("::", 1)[0]
    prefix = os.path.relpath(cwd, root).replace(os.sep, "/") + "/"  # the cwd's own root-relative prefix; only a doubled prefix is read from the root
    if "..." in x or not (x.replace(os.sep, "/").rstrip("/") + "/").startswith(prefix) or os.path.exists(os.path.join(root, mine.split("::", 1)[0])) or not os.path.exists(os.path.join(root, bare)):
        return mine
    print(f"run_tests: --fast {x} read from the root", file=sys.stderr)
    return x


def to_root(a: argparse.Namespace, argv: list[str], cwd: str | Path, root: str | Path) -> None:  # rewrite --fast paths against cwd, then chdir to root
    """Relative --fast paths are rewritten (in a.fast and in argv) so they stay valid from the root."""
    def fix(chunk: str) -> str:
        parts = [x if os.path.isabs(x) else root_relative(x, cwd, root) for x in split_fast(chunk, cwd)]
        return ",".join(parts)
    eq = [j for j, x in enumerate(argv) if x.startswith("--fast=")]  # --fast=PATH spelling
    if a.fast and eq:
        j = eq[0]
        argv[j] = "--fast=" + fix(argv[j][7:])
        argv[j + 1:j + len(a.fast)] = [fix(c) for c in argv[j + 1:j + len(a.fast)]]
        a.fast = [argv[j][7:], *argv[j + 1:j + len(a.fast)]]
    elif a.fast and "--fast" in argv:
        i = argv.index("--fast") + 1
        argv[i:i + len(a.fast)] = [fix(c) for c in a.fast]
        a.fast = argv[i:i + len(a.fast)]
    if a.also and "--also" in argv:  # every --also chunk stays valid from the root, a trailing / kept
        in_also, fixed = False, []
        for k, x in enumerate(argv):
            if x == "--also":
                in_also = True
            elif x.startswith("-"):
                in_also = False
            elif in_also:
                argv[k] = x if os.path.isabs(x) else os.path.relpath(os.path.join(cwd, x), root).replace(os.sep, "/") + ("/" if x.endswith("/") else "")
                fixed.append(argv[k])
        a.also = fixed
    if getattr(a, "files", None) and ("--files" in argv or any(x.startswith("--files=") for x in argv)):  # every --files chunk stays valid from the root
        in_files, fixed = False, []
        for k, x in enumerate(argv):
            if x.startswith("--files="):  # the =VALUE spelling
                argv[k] = "--files=" + fix(x[8:])
                fixed.append(argv[k][8:])
                in_files = True
            elif x == "--files":
                in_files = True
            elif x.startswith("-"):
                in_files = False
            elif in_files:
                argv[k] = fix(x)
                fixed.append(argv[k])
        a.files = fixed
    os.chdir(root)
    print(f"run_tests: running from {root}", file=sys.stderr)


def env_keys(a: argparse.Namespace) -> list[str]:  # the keys of the caller's --env list (K=V, key before the first =), order kept, each once; a record run's own entries never count
    if getattr(a, "record", False):
        return []
    keys: list[str] = []
    for item in getattr(a, "env", None) or []:
        key = item.partition("=")[0]
        if key not in keys:
            keys.append(key)
    return keys


def pointer_path(summary: str | Path) -> Path:
    p = Path(summary)
    return p.with_name(p.stem + ".latest")


def task_pointer_path(summary: str | Path, task: str) -> Path:  # `<stem>-<task>.latest` beside the summary
    p = Path(summary)
    return p.with_name(f"{p.stem}-{task}.latest")


RUN_NAME = re.compile(r"^(.*)-\d{8}T\d{6}-\d+-[0-9a-f]{6}\.json$")


def run_stem(mine: str | Path) -> str | None:  # the stem before the run id in a run summary's name, else None
    m = RUN_NAME.match(Path(mine).name)
    return str(m.group(1)) if m else None


def _run_id_from_path(mine: str | Path) -> str | None:  # the run id suffix of a per-run summary path, else None
    p = Path(mine)
    stem = run_stem(p.name)
    if stem is None:
        return None
    return p.stem[len(stem) + 1:] or None


def run_summary_path(summary: str | Path, run_id: str) -> Path:
    p = Path(summary)
    return p.with_name(f"{p.stem}-{run_id}{p.suffix}")


def output_log_path(summary: str | Path) -> Path:  # `<stem>.output.log` beside the summary
    p = Path(summary)
    return p.with_name(p.stem + ".output.log")


def keep_output(summary: str | Path, command: str, rc: int, text: str) -> str:  # n = logs kept, + file write; keeps the newest 20 logs
    """Write the run's full output (command, exit, blank line, text) to output_log_path(summary); return its path, "" on OSError."""
    try:
        path = output_log_path(Path(summary).resolve())
        atomic_write(path, f"command: {command}\nexit: {rc}\n\n{text}")
        olds = sorted(path.parent.glob("*.output.log"), key=lambda q: (q.stat().st_mtime, q.name))
        for old in olds[:-20]:
            if old != path:
                old.unlink(missing_ok=True)
        return str(path)
    except OSError:
        return ""


def save_output(a: argparse.Namespace, command: str, rc: int, text: str) -> None:  # keep the run's output, remember it for the summary, name it on stderr
    global OUTPUT
    OUTPUT = keep_output(a.summary, command, rc, text)
    if OUTPUT:
        print(f"run_tests: output {OUTPUT}", file=sys.stderr)


def atomic_write(path: str | Path, text: str) -> None:
    jsonfile.write_atomic(path, text)


def read_pointer(summary: str | Path) -> dict[str, Any] | None:
    try:
        d = json.loads(pointer_path(summary).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) and d.get("id") else None
    except (OSError, ValueError):
        return None


def call_cap(env: Mapping[str, str] | None = None) -> float:  # seconds one --wait may last: the harness call length (BASH_MAX_TIMEOUT_MS, else 600 s) less 60 s, half of it under 120 s
    raw = (os.environ if env is None else env).get("BASH_MAX_TIMEOUT_MS")
    try:
        call = float(raw) / 1000.0 if raw is not None else 600.0
    except ValueError:
        call = 600.0
    if not call > 0 or call == float("inf"):  # zero, negative, nan or inf: the default
        call = 600.0
    return call / 2 if call < 120 else call - 60


def predicted_length(root: str | Path, mode: str, command: str | None = None) -> tuple[float | None, str | None]:  # (seconds, source text) the plan forecast gives for a run of this mode, else (None, None); a full run's own rows count only under its `command` (#1703)
    try:
        from superlite.orchestrator import predict_live  # predict_live imports run_tests, so not at module level
        t = predict_live.project_tests(Path(root), {})
        src = t.get(f"{mode}_source")
        if mode == "full" and (src is None or src == "history"):  # no run_min: a ledger median mixes every command's runs, so this command's own rows instead
            return own_rows_length(Path(root), command)
        minutes = t.get(f"{mode}_min")
        if minutes is None:
            return None, None
        label = f"median of {t.get(f'{mode}_runs')} ledger runs" if src == "history" else f"run_min in {src}"
        return float(minutes) * 60.0, label
    except Exception:  # a forecast failure never blocks a run
        return None, None


def own_rows_length(root: Path, command: str | None) -> tuple[float | None, str | None]:  # median of the newest 5 green plain full rows of this command, repo and host, carried rows left out, else (None, None)
    if not command:
        return None, None
    top = state.git_root(root)
    common = state.common_dir(top) if top is not None else None
    if common is None:  # not a git checkout: no repo key to match rows on
        return None, None
    repo, host = str(common), socket.gethostname()
    keys = (command, command.replace("--junitxml={junit}", "'--junitxml={junit}'"))  # a row stored before the report path was made safe keeps its quotes round {junit} (#1703)
    mine = [r for r in suite_time.load(suite_time.default_path()) if r.get("repo") == repo and r.get("host") == host and r.get("command") in keys and "from" not in r]
    got = [s for s in (_finite_pos(r.get("seconds")) for r in mine) if s is not None][-5:]  # a row whose seconds is inf, nan or too large for a float is skipped alone (#1703)
    if not got:
        return None, None
    mid = sorted(got)  # at most 5
    med = mid[len(mid) // 2] if len(mid) % 2 else (mid[len(mid) // 2 - 1] + mid[len(mid) // 2]) / 2
    return med, f"median of {len(got)} suite-time run{'' if len(got) == 1 else 's'} of this command"


def tree_has_run(tree: str | Path) -> bool:  # True when the tree's ledger holds a `- tests` line
    try:
        lines = (Path(tree) / ".superlite" / "progress.md").read_text(encoding="utf-8").splitlines()
        return any(runner_core.TESTS.match(ln) for ln in lines)
    except (OSError, ValueError):
        return False


def cold_tree(a: argparse.Namespace) -> tuple[float, str | None]:  # (factor, kind) for the predicted length: factor above 1 for the first run in a fresh mutation, task or worker tree on a compiled stack (#1205, #1215), else (1.0, None)
    try:
        if getattr(a, "mutate", None):
            if tree_has_run(a.mutate[1]):
                return 1.0, None
            kind = "mutation"
        else:
            task = getattr(a, "task", None)
            key = task or (worker_tree_name(worker=getattr(a, "worker", None)) if getattr(a, "fast", None) else None)
            if not key or trees.tree_path(".", key).exists():
                return 1.0, None
            kind = "task" if task else "worker"
        spec = testcmd.resolve(".", ())
        if spec is None or spec.get("python") or not spec.get("isolate"):
            return 1.0, None
        from superlite.orchestrator import predict
        config, _src, _ = testcmd.config_source(Path("."))
        factor = predict.cold_factor(config if isinstance(config, dict) else None)
        return factor, kind
    except Exception:  # noqa: BLE001
        return 1.0, None


def write_run_meta(mine: str | Path, started: float, mode: str, limit: float, root: str | Path, cold: float = 1.0, kind: str | None = "mutation", env: list[str] | None = None, command: str | None = None) -> tuple[float | None, str | None]:  # <summary>.meta beside the summary: what --wait needs to size its wait, plus the `env` keys of an --env full run; returns (predicted, source)
    predicted, source = predicted_length(root, mode, command) if command else predicted_length(root, mode)
    if predicted is not None and cold > 1:  # the first build in a fresh mutation, task or worker tree (#1205, #1215)
        predicted, source = predicted * cold, f"{source} x {cold:g}, first build in a fresh {kind} tree"
    meta = {"started": started, "mode": mode, "limit": limit, "predicted": predicted, "predicted_from": source, **({"env": env} if env else {})}
    atomic_write(Path(mine).with_suffix(".meta"), json.dumps(meta) + "\n")
    return predicted, source


def run_meta(mine: str | Path) -> dict[str, Any] | None:  # the run's .meta as a dict, else None
    data = read_json(Path(mine).with_suffix(".meta"))
    return data if isinstance(data, dict) else None


def _pos(v: object) -> float | None:  # a number above 0, else None
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else None


def _finite_pos(v: object) -> float | None:  # a finite number above 0, else None; an int too large for a float is None, not an error
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except OverflowError:
        return None
    return f if math.isfinite(f) and f > 0 else None


def wait_seconds(meta: dict[str, Any] | None, now: float, cap: float) -> tuple[float, bool]:  # (seconds the default --wait lasts, whether the cap cut it)
    expected = [v for v in (_pos((meta or {}).get("predicted")), _pos((meta or {}).get("limit"))) if v is not None]
    started = _pos((meta or {}).get("started"))
    if not expected or started is None:
        return cap, False
    want = min(expected) - (now - started) + 60.0  # remaining time plus the margin
    want = max(want, min(DEFAULT_WAIT, cap))  # the prediction only lengthens a wait
    return (cap, True) if want > cap else (want, False)


COMMAND_NEEDS_RECORD = "run_tests: --command needs --record: it names the command of a run made outside run_tests; to wrap the test command (a lock prefix, say), put the wrapper in test-cmd.json's \"test\" command, which a full run runs, and in \"test_file\" when set, which a --fast run runs instead"
WAIT_CUE = "next: tests still running; run the wait line below now, in the foreground (never as a background command), and do not end your turn until it reports."


GATE_FLAGS = ("-x", "--exitfirst")  # pass-through flags that only stop early; every --cov* word is a gate word too (#1199)
GATE_VALUE_OPTIONS = ("--cov-report", "--cov-fail-under", "--cov-config", "--cov-context", "--maxfail", "--pythonwarnings", "-W", "-p")  # these take the next word unless glued with =


def selects_tests(args: Sequence[str], gates: bool = True) -> bool:  # True when a pass-through word may narrow which tests run: any word that is no gate or warning option or its value; with gates False (a runner that is not pytest) every word narrows (#1199)
    if not gates:  # the gate list is pytest's: any other runner may read any word as a selector
        return bool(args)
    i = 0
    while i < len(args):
        word = args[i]
        i += 1
        if word in GATE_VALUE_OPTIONS:
            i += 1  # its value
        elif word == "--cov":  # pytest-cov's optional value, as pytest's argparse reads it
            if i < len(args) and not args[i].startswith("-"):
                i += 1
        elif not (word in GATE_FLAGS or word.startswith(("--cov", "--no-cov", "-W", "-p"))
                  or word.split("=", 1)[0] in GATE_VALUE_OPTIONS):
            return True
    return False


def gates_are_pytest(a: argparse.Namespace) -> bool:  # True when the resolved full-run command is pytest (the built-in runner or a pytest test-cmd.json command), cached on a; False when it is anything else or cannot be resolved
    if getattr(a, "gate_pytest", None) is None:
        try:
            spec = fast_spec([], quiet=True)
            a.gate_pytest = bool(spec and (spec["python"] or is_pytest_command(spec["command"])))
        except Exception:  # an unresolvable runner narrows on any word, as before #1199
            a.gate_pytest = False
    return bool(a.gate_pytest)


def passthrough_selects(a: argparse.Namespace) -> bool:  # True when a's pass-through words may narrow the run
    words = getattr(a, "passthrough", None) or []
    return bool(words) and selects_tests(words, gates_are_pytest(a))


def narrowed(a: argparse.Namespace) -> bool:  # a run limited by paths, a marker or test-selecting pass-through args is fast, not full
    return bool(a.fast or a.affected or a.marker or passthrough_selects(a))


def summary_lock(summary: str | Path) -> contextlib.AbstractContextManager[None]:
    """Exclusive per-run-directory lock serializing pointer and shared summary writes."""
    p = Path(summary)
    p.parent.mkdir(parents=True, exist_ok=True)
    return jsonfile.locked(p.parent / SUMMARY_LOCK, best_effort=True)


def new_run_id() -> str:
    """Monotonically ordered unique run id for a foreground or background test run."""
    return f"{time.time_ns():020d}-{os.getpid()}-{os.urandom(3).hex()}"


def _existing_outranks(existing: dict[str, Any] | None, incoming: dict[str, Any]) -> bool:
    """True when an existing summary at a shared destination strictly outranks incoming under the shared pre-publication key."""
    if not isinstance(existing, dict):
        return False
    ek = summary_ledger.summary_prepub_key(existing)
    ik = summary_ledger.summary_prepub_key(incoming)
    if ek[0] == 0 and ik[0] == 0:
        return False  # two untimed runs: let the newer write proceed
    return ek > ik


def _preserve_primary_legacy_full(p: Path, incoming_mode: str) -> None:
    """Under summary_lock, before a non-full writer replaces test-summary.json, preserve any primary-only applicable full verdict into its retained file with mtime intact (#2013)."""
    if incoming_mode == "full" or run_stem(p.name) is not None or p.stem.endswith(("-full", "-full-error")):
        return
    if not p.is_file():
        return
    cur = read_summary(p)
    if not isinstance(cur, dict) or not summary_ledger.applicable_full(cur):
        return
    dest = p.with_name(f"{p.stem}-full-error{p.suffix}" if cur.get("error") else f"{p.stem}-full{p.suffix}")
    existing_dest = read_summary(dest) if dest.is_file() else None
    if isinstance(existing_dest, dict) and summary_ledger.summary_identity(existing_dest) == summary_ledger.summary_identity(cur):
        return
    if _existing_outranks(existing_dest, cur):
        return
    try:
        st = p.stat()
        raw = p.read_text(encoding="utf-8")
    except OSError:
        return
    atomic_write(dest, raw)
    try:
        os.utime(dest, (st.st_atime, st.st_mtime))
    except OSError:
        pass


def clear_stale_pointer(summary: str | Path, started: float | None, run_id: str | None, *, mode: str = "full") -> None:
    """Under summary_lock, unlink test-summary.latest if the pointed run is dead without a summary or outranked/tied and not live-only (#2013)."""
    if mode not in ("full", "recorded"):
        return
    with summary_lock(summary):
        ptr = read_pointer(summary)
        if not ptr:
            return
        raw_target = str(ptr.get("summary") or "")
        target = Path(raw_target) if raw_target else None
        target_exists = target is not None and target.is_file()
        alive = target is not None and pid_alive(target)
        if not target_exists and not alive:
            pointer_path(summary).unlink(missing_ok=True)
            return
        target_data = read_summary(target) if target_exists and target is not None else None
        ptr_started = (target_data.get("started") if isinstance(target_data, dict) and target_data.get("started") is not None else ptr.get("started"))
        ptr_id = (target_data.get("run_id") if isinstance(target_data, dict) and target_data.get("run_id") else ptr.get("id"))
        ptr_stub: dict[str, Any] = {"started": ptr_started, "run_id": str(ptr_id or "")}
        inc_stub: dict[str, Any] = {"started": started, "run_id": str(run_id or "")}
        if _existing_outranks(ptr_stub, inc_stub):
            return
        if target_exists or not alive:
            pointer_path(summary).unlink(missing_ok=True)


def start_background(a: argparse.Namespace, argv: list[str]) -> int:
    run_id = f"{time.strftime('%Y%m%dT%H%M%S')}-{os.getpid()}-{os.urandom(3).hex()}"  # unique id
    mine = run_summary_path(a.summary, run_id).resolve()  # absolute: --wait may run from another cwd
    child = [sys.executable, str(ENTRY), "run_tests",
             *[x for x in argv if x != "--background"],
             "--summary", str(mine), "--publish", str(Path(a.summary).resolve()), "--run-id", run_id,  # last flag wins
             *(["--", *a.passthrough] if a.passthrough else [])]  # the pass-through stays last, after the child's own flags
    ptr: dict[str, Any] = {"id": run_id, "summary": str(mine), "started": time.time(),
           "mode": "fast" if narrowed(a) else ENV_MODE if env_keys(a) else "full"}
    with summary_lock(a.summary):
        atomic_write(pointer_path(a.summary), json.dumps(ptr) + "\n")
        if a.task:  # a wait on an earlier run of this task finds its newest run (#507)
            atomic_write(task_pointer_path(a.summary, a.task), json.dumps({**ptr, "task": a.task}) + "\n")
    cold, kind = cold_tree(a)  # read before the spawn: the child prepares the tree (#1215)
    try:  # the meta lets --wait size its default wait; written before the spawn, the child may finish at once
        env_run = ptr["mode"] == ENV_MODE  # it is forecast as the full run it is
        key = None
        if ptr["mode"] == "full" and plain_full(a):  # only a plain full run has suite-time rows under its command (#1703)
            try:
                spec = fast_spec([], quiet=True)
                key = suite_key(a, spec) if spec is not None else None
            except Exception:  # noqa: BLE001 no command: no prediction
                key = None
        predicted, source = write_run_meta(mine, ptr["started"], "full" if env_run else ptr["mode"], a.limit, Path("."), cold, kind, env_keys(a) if env_run else None, key)
        if cold > 1 and predicted is not None:
            print(f"run_tests: first run in a fresh {kind} tree builds from scratch: predicted {predicted:.0f} s ({source})", file=sys.stderr)
    except OSError:
        pass
    proc = pyrun.spawn_detached(child, mine.with_suffix(".log"))
    try:  # the pid lets --wait name a child that died without a summary
        atomic_write(mine.with_suffix(".pid"), f"{proc.pid}\n")
    except OSError:
        pass
    print(f"summary: {mine}")
    print(WAIT_CUE)  # the cue sits right above the wait line, which stays last (#286)
    print(wait_line(mine))
    return 0


def pid_alive(mine: Path) -> bool:  # True when the pid recorded for a background run is a live process, False when gone or unknown (never claim a dead pid runs)
    if os.name == "nt":  # no cheap liveness probe: say nothing
        return False
    try:
        pid = int(mine.with_suffix(".pid").read_text(encoding="utf-8").strip())
        if pid <= 0:
            return False
        os.kill(pid, 0)
    except PermissionError:  # exists, owned by another user
        return True
    except (OSError, ValueError):
        return False
    return True


def wait_line(path: str | Path) -> str:
    sl = str(SCRIPTS / "sl")  # absolute: shell variables do not persist between calls
    return f'wait: {json.dumps(sl) if " " in sl else sl} run_tests --wait {path}'


def wait_target(a: argparse.Namespace) -> Path | None:
    if a.wait_path:  # an explicit run
        return Path(a.wait_path)
    ptr = read_pointer(a.summary)  # bare --wait: the shared pointer
    return Path(ptr["summary"]) if ptr else None


def pid_gone(mine: Path) -> int | None:  # the pid recorded for a background run, when that process no longer exists (POSIX only), else None
    if os.name == "nt":
        return None
    pid = 0
    try:
        pid = int(mine.with_suffix(".pid").read_text(encoding="utf-8").strip())
        if pid <= 0:
            return None
        os.kill(pid, 0)
    except ProcessLookupError:
        return pid
    except (OSError, ValueError):  # no pid file, bad content or any other error: alive
        return None
    return None


def failing_text(f: object) -> str:  # `<head>: <reason>` of one failure for the --wait line: the head cut to 60, the reason to 90 (a build error keeps 140)
    head, _, rest = str(f).partition(": ")
    head = head.removeprefix("-::")
    if head.endswith("build error") or head == "build error":
        return f"{head}: {rest}"[:140 + len(head) + 2] if rest else head
    return f"{head[:60]}: {rest[:90]}" if rest else head[:60]


WAIT_STDERR_KEYS = ("output", "warning", "tree", "lacks", "drift", "result_bundles", "references")  # the keys --wait's stderr lines print (#1085)


def wait_shown(data: dict[str, Any], summary: str) -> dict[str, Any]:  # --wait's stdout JSON: no per-file counts, no key its stderr prints
    drop = set(WAIT_STDERR_KEYS) | {"files"}
    return {**{k: v for k, v in data.items() if k not in drop}, "summary": summary}


def snapshot_artifacts_path(home: str | Path) -> Path:  # where a tree run's failed-snapshot images go (#1203)
    return Path(home) / ".build" / "snapshot-artifacts"


def snapshot_artifacts(folder: str | Path) -> dict[str, Any] | None:  # the summary entry of a folder holding at least one regular file, else None
    count = sum(1 for p in Path(folder).rglob("*") if p.is_file() and not p.is_symlink())
    return {"path": str(folder), "files": count} if count else None


def artifacts_line(data: dict[str, Any]) -> str | None:  # the stderr line naming a summary's failed-snapshot images
    found = data.get("snapshot_artifacts")
    if not found:
        return None
    return f"run_tests: failed-snapshot images: {found['path']} ({found['files']} file{'' if found['files'] == 1 else 's'})"


def summary_line(data: dict[str, Any]) -> str:  # the last line of --wait: counts, mode and error
    head = f"tests ({data['mode']})" if data.get("mode") else "tests"
    if data.get("paths_dropped"):  # the command took no paths and ran whole (#708)
        head = f"tests (whole command, {data['paths_dropped']})"
    out = f"{head}: {data.get('passed', 0)} passed, {data.get('failed', 0)} failed"
    env = [str(k) for k in data.get("env") or []]
    if data.get("not_started"):  # a run killed while queued at a build gate (#1372)
        out = f"{head}: not started"
    if data.get("skipped", 0) > 0:
        out += f", {data['skipped']} skipped"
    fails = data.get("failures") or []
    if data.get("failed", 0) > 0 and fails and not data.get("error"):  # failing names help only when the run itself worked
        names = [failing_text(f) for f in fails[:3]]
        out += f"; failing: {', '.join(names)}" + (f" (+{len(fails) - 3} more)" if len(fails) > 3 else "")
    if data.get("paths_not_run"):  # the --fast paths a task cmd= did not run (#1579)
        miss = [str(x) for x in data["paths_not_run"]]
        out += f"; --fast paths not run: {', '.join(miss[:3])}" + (f" (+{len(miss) - 3} more)" if len(miss) > 3 else "")
    if data.get("mode") == ENV_MODE and env:  # an --env full run is no suite verdict (#1413)
        out += f"; --env {', '.join(env)}: not the suite verdict"
    if data.get("error"):
        out += f"; error: {str(data['error'])[:150]}"
    tail = tested_tail(data)
    out = f"{out}; {tail}" if tail else out
    own = data.get("lacks_own")
    return f"{out}; WARNING: {lacks_own_note(own['task'], own['files'])}" if own else out


BUNDLE_HEADS = ("Test session results, code coverage, and logs:", "Writing result bundle at path:")  # the xcodebuild lines before a bundle path


def result_bundles(commands: Iterable[str], text: str, cwd: str | Path) -> list[str]:  # the .xcresult paths a run's commands and output name: at most 5, in order, absolute
    found = []
    for cmd in commands:
        try:  # an unparsable command is skipped
            words = shlex.split(cmd)
        except ValueError:
            continue
        found += [words[i + 1] for i, w in enumerate(words[:-1]) if w == "-resultBundlePath"]
    lines = text.splitlines()
    for i, ln in enumerate(lines[:-1]):
        nxt = lines[i + 1].strip()
        if ln.strip() in BUNDLE_HEADS and nxt.endswith(".xcresult"):
            found.append(nxt)
    out = []
    for f in found:
        path = os.path.normpath(os.path.join(cwd, f))
        if path not in out:
            out.append(path)
    return out[:5]


def outside_bundles(bundles: Iterable[str], tree: str | Path, command: str) -> list[str]:  # the bundles that lie outside the tree; none for a maxapp command (its own build pool)
    try:
        words = shlex.split(command)
    except ValueError:
        words = command.split()
    words = [w for w in words if not re.match(r"[A-Za-z_][A-Za-z0-9_]*=", w)] if words else []
    if words and ship_tool.name() is not None and os.path.basename(words[0]) == ship_tool.name():
        return []
    base = Path(tree).resolve()
    out = []
    for b in bundles:
        try:
            Path(b).resolve().relative_to(base)
        except ValueError:
            out.append(b)
    return out


def tested_tail(data: dict[str, Any]) -> str:  # what a run tested: its tree, the changed files that tree lacks and those that changed while it ran, its result bundle; "" for none
    def names(items: list[str], more: int = 3) -> str:
        return ", ".join(items[:more]) + (f" (+{len(items) - more} more)" if len(items) > more else "")
    parts = []
    if data.get("worktree"):  # a task or worker run that tested the run root (#1372)
        parts.append("tested the worktree (no isolated tree)")
    if data.get("tree"):
        parts.append(f"tree {data['tree']}")
    lacks, drift, bundles = data.get("lacks") or [], data.get("drift") or [], data.get("result_bundles") or []
    if lacks:
        parts.append(f"lacks {len(lacks)} changed file{'' if len(lacks) == 1 else 's'} of the run root: {names(lacks)}")
    if drift:
        parts.append(f"{len(drift)} file{'' if len(drift) == 1 else 's'} changed while the tests ran: {names(drift)}")
    if bundles:
        parts.append(f"result bundle {bundles[0]}" + (f" (+{len(bundles) - 1} more)" if len(bundles) > 1 else ""))
    return "; ".join(parts)


def dropped_note(spec: dict[str, Any]) -> str:  # why a fast run's paths were not passed (#708)
    slot = "{only_testing}" if spec.get("language") == "swift" else "{files}"
    return f"--fast paths not passed, {spec.get('origin') or 'the test config'} has no {slot}"


def skip_non_test(paths: Iterable[str]) -> tuple[list[str], list[str]]:  # (test paths, non-test paths): docs, config and assets are no tests
    skipped = [p for p in paths if testcmd.is_non_test(p)]
    return [p for p in paths if p not in skipped], skipped


def non_test_reason(kept: list[str], skipped: list[str]) -> str | None:  # the refusal text when --fast named only non-test files, else None
    return None if kept or not skipped else f"no test paths left: --fast named only non-test files ({', '.join(skipped)})"


def read_summary(mine: Path) -> dict[str, Any] | None:  # the summary, or None when missing or half-written
    try:
        return json.loads(mine.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def finished_summary(mine: Path) -> dict[str, Any] | None:  # read_summary, but None for a live run's record summary without references: record_finish adds them after sync_back (#1176)
    alive = pid_alive(mine)  # asked before the read: a run that was gone then has written its last summary
    data = read_summary(mine)
    pending = alive and data is not None and data.get("mode") == "record" and "references" not in data
    return None if pending else data


def newest_run(mine: Path, data: dict[str, Any]) -> Path | None:  # the summary a later run of mine's task started, else None
    task, stem = data.get("task"), run_stem(mine)
    if not task or not stem:
        return None
    try:
        ptr = json.loads(Path(mine).parent.joinpath(f"{stem}-{task}.latest").read_text(encoding="utf-8"))
        other = Path(ptr["summary"])
        later = float(ptr.get("started", 0)) > float(data.get("started", 0))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return other if later and other.resolve() != Path(mine).resolve() else None


def ptr_summary(ptr: dict[str, Any] | None) -> str | None:  # the summary a pointer names; None for no pointer or a summary that is no non-empty string
    v = (ptr or {}).get("summary")
    return v if isinstance(v, str) and v else None


def wait_background(a: argparse.Namespace) -> int:  # polls
    mine = wait_target(a)
    if mine is None:
        print("run_tests: no background run to wait for", file=sys.stderr)
        return 2
    if a.wait_path and not mine.exists() and not any(mine.with_suffix(x).exists() for x in (".pid", ".meta", ".lockwait")):  # an explicit path no run writes (#1593)
        shared = ptr_summary(read_pointer(a.summary))  # the shared pointer's run
        if not (shared and Path(shared).resolve() == mine.resolve()) and ptr_summary(read_pointer(mine)) is None:  # nor a pointer of PATH's own, the destination a run publishes to
            print(f"run_tests: no such summary: {mine} (no run writes it)", file=sys.stderr)
            return 2
    meta = run_meta(mine)
    cap = call_cap(os.environ)
    limit, capped = (a.timeout, False) if a.timeout is not None else wait_seconds(meta, time.time(), cap)
    deadline = time.monotonic() + limit
    redirected = False
    while True:
        data = finished_summary(mine)  # missing, half-written (non-atomic fs) or still syncing: not yet
        if data is not None:
            newest = None if redirected else newest_run(mine, data)
            if newest is None:
                break
            print(f"run_tests: {mine} is an earlier run of {data['task']}; waiting on its newest run {newest}", file=sys.stderr)
            mine, redirected = newest, True
            continue
        dead = pid_gone(mine)
        if dead is not None and not mine.exists():  # one more look: the child may have written it just before exiting
            reason = f"background run ended without a summary (pid {dead}); log {mine.with_suffix('.log')}"
            print(f"run_tests: {reason}", file=sys.stderr)
            global ENV_RUN
            dead_meta = run_meta(mine) or {}
            ptr = read_pointer(a.summary)  # the published summary the packet reads must carry the error too
            shared_run = ptr_summary(ptr)
            same_shared = bool(shared_run and Path(shared_run).resolve() == Path(mine).resolve())
            dead_rid = (str(ptr["id"]) if same_shared and ptr and ptr.get("id") else None) or _run_id_from_path(mine) or new_run_id()
            dead_started = _pos(dead_meta.get("started"))
            dead_mode = str(dead_meta.get("mode") or "full")
            ENV_RUN = dead_meta.get("env") or []  # the dead run's --env keys: it was no suite run either (#1413)
            try:
                write_summary(mine, dead_mode, zero_counts(), [], 0.0, error=reason, started=dead_started, run_id=dead_rid)
            finally:
                ENV_RUN = []
            raw_dead = mine.read_text(encoding="utf-8")
            data = json.loads(raw_dead)
            if same_shared:
                with summary_lock(a.summary):
                    pub = Path(a.summary)
                    existing = read_summary(pub) if pub.is_file() else None
                    if not _existing_outranks(existing, data):
                        _preserve_primary_legacy_full(pub, str(data.get("mode") or ""))
                        atomic_write(pub, raw_dead)
            break
        if time.monotonic() >= deadline:
            data = finished_summary(mine)  # a last look: the run may have finished during the final poll
            if data is not None:
                break
            print(f"run_tests: timed out waiting for {mine}; log {mine.with_suffix('.log')}", file=sys.stderr)
            pid = None
            try:  # a live pid recorded for the run
                pid = int(mine.with_suffix(".pid").read_text(encoding="utf-8").strip())
            except (OSError, ValueError):
                pass
            parts = [f"pid {pid} still running"] if pid and pid > 0 and pid_alive(mine) else []
            predicted = _pos((meta or {}).get("predicted"))
            started = _pos((meta or {}).get("started"))
            if predicted is not None and started is not None:
                left = predicted - (time.time() - started)
                parts.append(f"about {left:.0f} s left of a predicted {predicted:.0f} s run" if left >= 0 else f"{-left:.0f} s past its predicted {predicted:.0f} s")
            if capped and a.timeout is None:
                parts.append(f"one call waits at most {cap:g} s; BASH_MAX_TIMEOUT_MS raises it")
            alive = f" ({'; '.join(parts)})" if parts else ""
            note = mine.with_suffix(".lockwait")
            adm = admission_note(note)
            if adm:  # the run still waits for the admission command
                print(f"run_tests: {mine} is waiting for the admission command {adm['admission']} (since {time.strftime('%H:%M:%S', time.localtime(adm.get('since') or time.time()))})", file=sys.stderr)
            elif note.exists():  # the run still waits for the full-suite lock
                held = note_holder(note)
                print(f"run_tests: {mine} is waiting for the {lock_name(note)} full-suite lock (held by {wait_detail(held)})", file=sys.stderr)
            print(f"tests: no result yet after {limit:g} s{alive}; run again: {wait_line(mine)[len('wait: '):]}", file=sys.stderr)
            return 2
        time.sleep(POLL_SECONDS)
    print(json.dumps(wait_shown(data, str(Path(mine).resolve())), ensure_ascii=False, indent=1))
    sys.stdout.flush()
    if data.get("output"):
        print(f"output: {data['output']}", file=sys.stderr)
    if data.get("warning"):
        print(f"warning: {data['warning']}", file=sys.stderr)
    print(summary_line(data), file=sys.stderr)
    green = not data.get("failed") and bool(data.get("passed") or data.get("skipped"))
    if data.get("mode") == "record":  # a reference re-record is green when it copied or removed a file (#1176)
        refs = data.get("references") or {"copied": [], "removed": [], "not_copied": []}
        for line in record_lines(refs):
            print(line, file=sys.stderr)
        green = record_green(refs)
    elif not green and artifacts_line(data):  # a red run names its failed-snapshot images (#1203)
        print(artifacts_line(data), file=sys.stderr)
    return 0 if green else 1


def publish_summary(a: argparse.Namespace) -> None:
    """After a background run: copy its summary to the published path unless a newer run owns the pointer or already published a newer summary (#2013)."""
    if not (a.run_id and a.publish):
        return
    with summary_lock(a.publish):
        ptr = read_pointer(a.publish)
        if ptr and ptr["id"] != a.run_id:  # a newer run owns the published file
            return
        raw = Path(a.summary).read_text(encoding="utf-8")
        mine = read_summary(Path(a.summary))
        pub = Path(a.publish)
        existing = read_summary(pub) if pub.is_file() else None
        if isinstance(mine, dict) and _existing_outranks(existing, mine):
            # Unlink pointer only when test-summary.json itself holds an outranking applicable full verdict (#2013)
            if ptr and ptr["id"] == a.run_id and summary_ledger.applicable_full(existing):
                pointer_path(pub).unlink(missing_ok=True)
            return
        _preserve_primary_legacy_full(pub, str(mine.get("mode") or "") if isinstance(mine, dict) else "")
        atomic_write(pub, raw)


def case_file(case: ET.Element) -> str:
    f = case.get("file")
    if f:
        return f.replace("\\", "/")
    cn = case.get("classname") or ""
    if re.search(r"[\\/]|\.(?:[jt]sx?|go|rs|cs)$", cn):  # a path-like classname (vitest, jest, go, cargo): use it as the file
        return cn.replace("\\", "/")
    parts = [p for p in (cn or case.get("name") or "").split(".") if p]  # an empty classname is a collection error: pytest names the module (#196)
    while parts and not Path(*parts).with_suffix(".py").exists():
        parts.pop()
    if parts:
        return Path(*parts).with_suffix(".py").as_posix()
    return case.get("name") or "unknown"


def failure_line(case: ET.Element, text: str | None, fallback: int) -> int:
    base = re.escape(Path(case_file(case)).name)
    hits = re.findall(rf"{base}:(\d+)", text or "")
    return int(hits[-1]) if hits else fallback


COLLECTION_FAILURE = "collection failure"  # pytest's junit <error> message for a test module that fails to import


def raised(text: str | None) -> str:
    """The error in a pytest traceback: its last `E ` line, else its last non-blank line."""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    errs = [ln[1:].strip() for ln in lines if ln.startswith("E ")]
    return (errs or lines or ["no error text"])[-1]


def collection_report(xml_path: str | Path) -> tuple[Counts, list[Failure], FileCounts] | None:
    """pytest exit 2 from collection errors: the report's parse (the errors are its failures); None for any other interrupt."""
    try:
        root = ET.parse(xml_path).getroot()
    except ET.ParseError:
        return None
    if not any(e.get("message") == COLLECTION_FAILURE for e in root.iter("error")):
        return None
    return parse_junit(xml_path)


def parse_junit(xml_path: str | Path) -> tuple[Counts, list[Failure], FileCounts]:
    """-> (counts dict, failures [(file, line, context)], files {file: [ok, bad]});
    skipped test ids are in counts["skipped_tests"]"""
    root = ET.parse(xml_path).getroot()  # XML parse
    counts = zero_counts()
    failures, files = [], {}
    for case in root.iter("testcase"):
        bare = not (case.get("name") or case.get("classname") or case.get("file"))  # a test a KeyboardInterrupt cut off
        if bare or (case.get("classname"), case.get("name")) == ("pytest", "internal"):  # pytest's session records are no tests (#1491)
            continue
        f = case_file(case)  # stats per testcase (uncached; repeated in failure_line)
        ok_bad = files.setdefault(f, [0, 0])
        bad = case.find("failure")
        if bad is None:
            bad = case.find("error")
        if bad is not None:
            counts["failed"] += 1
            ok_bad[1] += 1
            msg = (bad.get("message") or (bad.text or "").strip()).split("\n")[0]
            if msg == COLLECTION_FAILURE:  # pytest's generic message: add the error it raised (#196)
                msg = f"{msg}: {raised(bad.text)}"
            line = failure_line(case, bad.text, int(case.get("line") or 0) + 1)
            failures.append((f, line, f"{case.get('name')}: {msg}"))
        elif case.find("skipped") is not None:
            counts["skipped"] += 1
            counts["skipped_tests"].append(f"{f}::{case.get('name')}")
        else:
            counts["passed"] += 1
            ok_bad[0] += 1
    return counts, failures, files


ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")  # CSI and OSC escape sequences


def strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text)


def junit_reports(xml_path: str | Path, literal: str | Path | None) -> list[Path]:  # for n files next to xml_path
    """Every non-empty `<stem>*.xml` beside xml_path (sidecars) plus the literal report, sorted."""
    found = {p for p in Path(xml_path).parent.glob(Path(xml_path).stem + "*.xml")}
    if literal is not None:
        found.add(Path(literal))
    return sorted(p for p in found if p.exists() and p.stat().st_size)


def merge_junit(paths: Iterable[str | Path]) -> tuple[Counts, list[Failure], FileCounts]:
    """Sum parse_junit over the reports; a file that is not XML is skipped. -> (counts, failures, files)"""
    counts = zero_counts()
    failures, files = [], {}
    for p in paths:
        try:
            c, f, fl = parse_junit(p)
        except ET.ParseError:
            continue
        for k in ("passed", "failed", "skipped"):
            counts[k] += c[k]
        counts["skipped_tests"] += c["skipped_tests"]
        failures += f
        for name, (ok, bad) in fl.items():
            cur = files.setdefault(name, [0, 0])
            cur[0] += ok
            cur[1] += bad
    return counts, failures, files


def existing_verified(log: str | Path) -> set[tuple[object, object]]:
    seen = set()
    p = Path(log)
    if p.exists():
        for ln in p.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(ln)
            except json.JSONDecodeError:
                continue
            if isinstance(e, dict) and e.get("kind") == "verified":
                seen.add((e.get("file"), e.get("context")))
    return seen


def write_summary(path: str | Path, mode: str, counts: Counts, failures: list[Failure], seconds: float, error: str | None = None, files: Mapping[str, Sequence[int]] | None = None, started: float | None = None, queued: str | None = None, *, run_id: str | None = None, extra: Mapping[str, Any] | None = None) -> None:  # file write; `queued`: the build gate wait line of a run that never started (#1372)
    """Write the test summary `pt_review packet` reads (atomically); `started` is the run's start (epoch)."""
    mode = "record" if RECORDING else mode  # a reference re-record is no test verdict
    mode = "recorded" if REMOTE_RUN else mode  # a --remote run is a recorded run (#1602)
    synth = bool(error and not queued and not REMOTE_RUN)  # a --remote stop records no synthesized failure (#1602)
    mode = ENV_MODE if mode == "full" and ENV_RUN else mode  # an --env full run is no suite verdict (#1413)
    data = {"passed": counts["passed"], "failed": counts["failed"] + (1 if synth else 0),
            "skipped": counts["skipped"], "seconds": round(seconds, 1), "mode": mode,
            "failures": [f"{f}::{ctx}"[:200] for f, _line, ctx in failures]
            + ([error[:200]] if synth else []),  # list concat
            "skipped_tests": counts["skipped_tests"],
            "files": {k: list(v) for k, v in (files or {}).items()}}
    if mode == ENV_MODE:  # the keys the caller set (#1413)
        data["env"] = list(ENV_RUN)
    if REMOTE_RUN:  # the scope and the command, as a recorded run has them (#1602)
        data["scope"], data["recorded"] = REMOTE_RUN["scope"], REMOTE_RUN["command"][:200]
    if error:  # a crashed run says so, so the packet never reads it as a test run (#81)
        data["error"] = error[:400]  # the placeholder refusal is longer than 200 chars
    if queued:  # the command was still queued at a build gate: no test ran (#1372)
        data["not_started"] = queued[:200]
    if CURRENT_TASK:  # a wait on an earlier run of the task finds its newest run (#507)
        data["task"] = CURRENT_TASK
    if OUTPUT:  # the full output of this run (#501)
        data["output"] = OUTPUT
    if WARNING:  # the platforms a full run did not build (#598)
        data["warning"] = WARNING
    if DROPPED:  # the --fast paths the command could not take (#708)
        data["paths_dropped"] = DROPPED
    if PATHS_NOT_RUN:  # the --fast paths a task cmd= did not run (#1579)
        data["paths_not_run"] = list(PATHS_NOT_RUN)
    if PATHS_RUN_AFTER:  # the leftover --fast paths run after a task cmd= (#1782)
        data["paths_run_after_cmd"] = list(PATHS_RUN_AFTER)
    if OUTPUTS:  # both halves' logs of a merged run (#1782)
        data["outputs"] = list(OUTPUTS)
    if CHECK:  # the project check run after the tests (#1299)
        data["check"] = CHECK
    if STAMP:  # the maxapp test stamp that answered this full run (#639)
        data["stamp"] = STAMP
    if SUITE_TIME:  # this full run's time against its base run (#1509)
        data["suite_time"] = SUITE_TIME
    if started is not None:  # the packet closes only incidents logged before this run started (#101)
        data["started"] = started
    rid = run_id if run_id is not None else (CURRENT_RUN_ID or new_run_id())
    data["run_id"] = rid
    if extra:
        data.update(extra)
    if AFFECTED:  # what --affected selected for this run (#847)
        data["affected"] = AFFECTED
    if WORKTREE and not queued:  # a run that never started tested nothing (#1372)
        data["worktree"] = True
    if TESTED:  # the tree this run tested, what it lacks, what changed while it ran (#818)
        data["tree"] = TESTED["tree"]
        if TESTED["lacks"]:
            data["lacks"] = TESTED["lacks"]
        if TESTED.get("lacks_own"):  # own files the tree lacks (#1372)
            data["lacks_own"] = TESTED["lacks_own"]
        try:
            drift = tree_drift(".", TESTED["path"], TESTED["overlay"])
        except (OSError, ValueError):
            drift = []
        if drift:
            data["drift"] = drift
    images = snapshot_artifacts(ARTIFACTS) if ARTIFACTS else None
    if images:
        data["snapshot_artifacts"] = images
    if BUNDLES:  # the result bundles this run named (#818)
        base = Path.cwd().resolve()
        shown = []
        for b in BUNDLES:
            try:
                shown.append(Path(b).resolve().relative_to(base).as_posix())
            except ValueError:
                shown.append(b)
        data["result_bundles"] = shown
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    WRITTEN.add(p.resolve())
    payload = json.dumps(data, ensure_ascii=False, indent=1) + "\n"
    is_per_run = run_stem(p.name) is not None
    if is_per_run:
        atomic_write(p, payload)
        return
    with summary_lock(p):
        _preserve_primary_legacy_full(p, mode)
        existing = read_summary(p) if p.is_file() else None
        if not _existing_outranks(existing, data):
            atomic_write(p, payload)
        if mode == "full" and not p.stem.endswith(("-full", "-full-error")):
            if not error:  # a foreground full result keeps a copy no later run overwrites (#593)
                dest = p.with_name(f"{p.stem}-full{p.suffix}")
                existing_full = read_summary(dest) if dest.is_file() else None
                if not _existing_outranks(existing_full, data):
                    atomic_write(dest, payload)
            elif not summary_ledger.killed(data):  # a foreground non-killed full error keeps a sibling copy so later fast runs cannot erase it (#2013)
                dest_err = p.with_name(f"{p.stem}-full-error{p.suffix}")
                existing_err = read_summary(dest_err) if dest_err.is_file() else None
                if not _existing_outranks(existing_err, data):
                    atomic_write(dest_err, payload)


def add_incidents(log: str | Path, items: Iterable[tuple[Any, ...]], task: str | None = None, extra: dict[str, Any] | None = None, raw: list[dict[str, Any]] | None = None) -> None:
    """items: (file, line, context, kind, resolution). A --task run stamps `task` on each entry; `extra` (a dict) is merged
    into every entry after `kind` and `task`; a kind outside
    incident.KINDS (`no-result`) is set after make_entry, as the hooks write theirs. Never spawns `incident add`,
    which takes neither `task` nor `no-result` (SUPERLITE_SL swaps only the launcher). `raw`: dicts appended unchanged after the built
    entries in the same append."""
    if RECORDING:  # a record run writes no incident
        return
    # always in process, also with SUPERLITE_SL: the spawned `incident add` takes neither task nor `no-result`
    from superlite.orchestrator import incident as inc  # noqa: PLC0415 | lazy: most runs log none
    entries = []
    for f, line, ctx, kind, res in items:  # a bad item is skipped, not the batch
        try:
            e = inc.make_entry(str(f), int(line), ctx, agent="run_tests", kind=kind if kind in inc.KINDS else None, resolution=res or None)
        except (ValueError, TypeError) as err:
            print(f"warning: incident not logged ({f}:{line}): {err}", file=sys.stderr)
            continue
        if kind and kind not in inc.KINDS:
            e["kind"] = kind
        if task:
            e["task"] = task
        if extra:
            e.update(extra)
        entries.append(e)
    entries.extend(raw or [])
    try:
        inc.append(log, entries)
    except OSError as err:
        print(f"warning: incidents not logged: {err}", file=sys.stderr)


def no_result_log(summary: str | Path, command: str, cwd: str | Path, rc: int, lines: list[str]) -> str:
    """Write `<dir of summary>/no-result-<time>-<ns>.log` (command, cwd, exit, the last 40 lines); return its absolute path, "" on OSError."""
    try:
        d = Path(summary).resolve().parent
        ns = time.time_ns()
        name = f"no-result-{time.strftime('%Y%m%dT%H%M%S', time.gmtime(ns // 10**9))}-{ns % 10**9:09d}.log"
        path = d / name
        atomic_write(path, "\n".join([f"command: {command}", f"cwd: {cwd}", f"exit: {rc}", "", *lines[-40:]]) + "\n")
        for old in sorted(d.glob("no-result-*.log"))[:-20]:  # n = logs kept
            old.unlink(missing_ok=True)
        return str(path)
    except OSError:
        return ""


JUNIT_FLAGS = re.compile(r"(?:--junit-?xml|--outputFile\.junit)[= ]\s*(\S+)|--reporter[= ]\s*junit\b.*?--outputFile[= ]\s*(\S+\.xml)|--outputFile[= ]\s*(\S+\.xml)\b.*?--reporter[= ]\s*junit\b")  # compiled


def command_junit(command: str) -> str | None:  # the JUnit path a test command line names (--junitxml, --junit-xml, --outputFile.junit, junit reporter with --outputFile), else None
    m = JUNIT_FLAGS.search(command)
    return next((g.strip("'\"") for g in m.groups() if g), None) if m else None


def no_result_target(command: str, rc: int, log: str, cause: str | None = None, kind: str | None = None) -> str:  # the feedback target of a no-result stop: the kind (why there was no result) leads
    return (f"nothing collected: {cause}; " if cause else f"{kind}; " if kind else "") + f"exit {rc} from `{command[:TARGET_COMMAND_CHARS]}`; log {log or 'not written'}"


def signal_name(rc: int) -> str | None:  # the signal a return code means (-9 or 128+9 -> SIGKILL), None for an ordinary exit code
    num = -rc if rc < 0 else rc - 128 if 128 < rc <= 128 + 64 else 0
    try:
        name = signal.Signals(num).name if num else None
        return name if name in ("SIGKILL", "SIGTERM", "SIGHUP", "SIGINT") else None  # a crash signal is a real no-result
    except ValueError:
        return None


def killed_reason(sig: str, rc: int) -> str:  # the summary error of a run whose test processes a signal ended, with the machine snapshot when known
    try:  # a snapshot failure never stops a run
        machine_load = importlib.import_module("superlite.core.machine_load")  # noqa: PLC0415
        snap = machine_load.snapshot_text()
    except Exception:  # noqa: BLE001
        snap = ""
    return f"test run killed by {sig} (exit {rc}): its test processes were killed, not failed" + (f"; {snap}" if snap else "")


def record_no_result(a: argparse.Namespace, reason: str, command: str, rc: int, lines: list[str], tree: str | Path | None = None, cause: str | None = None, sig: str | None = None, kind: str | None = None) -> None:  # log the stop's trace, print its path, log the incident
    if REMOTE_RUN:  # a --remote run opens no incident and keeps no no-result log (#1602)
        return
    log = no_result_log(a.summary, command, str(tree) if tree else str(Path.cwd()), rc, lines)
    print(f"run_tests: no-result log {log}", file=sys.stderr)
    extra = {"target": no_result_target(command, rc, log, cause, kind), "command": command[:INCIDENT_COMMAND_CHARS], "exit": rc, "log": log}
    if tree:
        extra["cwd"] = str(tree)
    if sig:
        extra["signal"] = sig
    add_incidents(a.log, [("-", 0, reason, "no-result", "open")], a.task, extra)  # a run with nothing to read is a stop, not a pass (#140)


def log_size(log: str | Path) -> int:  # the incident log's byte size, 0 for a missing file: the run's place in the log, immune to a wall-clock step (#1873)
    try:
        return Path(log).stat().st_size
    except OSError:
        return 0


def log_identity(log: str | Path) -> tuple[int, int] | None:  # the incident log's (device, inode), None for a missing file: a replaced log (archived, then re-created) has another one, so its offset means nothing (#1873)
    try:
        st = Path(log).stat()
    except OSError:
        return None
    return (st.st_dev, st.st_ino)


def resolve_passed(log: str | Path, task: str | None, failures: list[Failure], files: Mapping[str, Sequence[int]], green: bool = False, full: bool = False, started: float | None = None, covered: list[str] | bool | None = None, offset: int | None = None, ident: tuple[int, int] | None = None) -> None:  # read the log once, one append (#180, #380)
    """Close open test-failure incidents logged before this run: a --task run closes its tests that pass now (`fixed: passed on a later run`);
    a green --task run also closes that task's `-` failures (`fixed: a green <task> run`) and re-logs other tasks' open ones there, so a sibling's red stays open; a green --full run without --task closes every
    run_tests failure (`fixed: the full suite passed`). The entry is what `sl incident resolve` writes (kind of the open entry, resolution `fixed`).
    "Logged before this run" is the incident log's byte size when the run started (`offset`, see log_size): an entry whose line starts before it is older, so no rule closes an entry logged at or after the run's start, and a clock step cannot change that (#1873);
    a log shorter than `offset` closes nothing, and so does a log whose (device, inode) differs from `ident` (replaced during the run, `ident` read on the open file); without `offset` the entry's epoch against `started` decides."""
    if RECORDING:  # a record run closes no incident
        return
    p = Path(log)
    if not p.exists() or not (task and (files or covered) or green and (task or full)):
        return
    from superlite.orchestrator.ledger import RESOLVED as resolved  # noqa: PLC0415 | the resolutions the packet counts as closed; lazy
    newest = {}  # location -> its newest non-verified entry, as the packet and `finish` count open
    stretch = {}  # `-` location -> its non-verified entries after its last resolved one, in log order
    with p.open("rb") as fh:
        if offset is not None and ident is not None:  # the identity of the file read, not of the path: no swap between check and read
            st = os.fstat(fh.fileno())
            if (st.st_dev, st.st_ino) != ident:  # a replacement log: the offset belongs to the archived one, nothing in it is known older
                return
        raw_log = fh.read()
    start_at: dict[int, int] = {}  # id(entry) -> its line's byte start; kept outside the entry, raw copies are re-logged verbatim
    pos = 0
    for bln in raw_log.splitlines(keepends=True):
        at, pos = pos, pos + len(bln)
        ln = bln.decode("utf-8", errors="replace")
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        if isinstance(e, dict):
            start_at[id(e)] = at
        if isinstance(e, dict) and "file" in e and "line" in e and e.get("kind") != "verified":
            newest[(e["file"], e["line"])] = e
            if e["file"] == "-":
                if str(e.get("resolution", "")).lower() in resolved:
                    stretch.pop((e["file"], e["line"]), None)
                else:
                    stretch.setdefault((e["file"], e["line"]), []).append(e)
    norm = lambda x: str(x).replace("\\", "/")  # noqa: E731
    ran = {norm(f) for f, (ok, _bad) in files.items() if ok}  # a file with no passing test (a collection error) closes nothing (#196)
    cov = {norm(c) for c in covered} if covered and covered is not True else set()  # a counted run's covered files count as ran (#499)
    failing = {(norm(f), ctx.split(": ", 1)[0]) for f, _line, ctx in failures}  # (file, test name) still red

    def before(e: dict[str, Any]) -> bool:  # logged before this run started: by log position when the run recorded one, else by epoch
        if offset is not None:
            return len(raw_log) >= offset and start_at.get(id(e), 0) < offset
        ep = e.get("epoch")
        return bool(started is None or isinstance(ep, bool) or not isinstance(ep, (int, float)) or ep < started)

    def context(f: str, e: dict[str, Any]) -> str | None:  # the closing context for the entry, or None to keep it open
        if e.get("kind") != "test-failure" or str(e.get("resolution", "")).lower() in resolved or not before(e):  # no rule closes an entry logged at or after this run's start
            return None
        if task and e.get("task") == task and (norm(f) in ran or norm(f) in cov or covered is True and f != "-") and (norm(f), str(e.get("context", "")).split(": ", 1)[0]) not in failing:
            return "fixed: passed on a later run"
        if not task and green and full and e.get("agent") == "run_tests":
            return "fixed: the full suite passed"
        return None

    items = [(f, line, c, "test-failure", "fixed") for (f, line), e in newest.items() if (c := context(f, e))]
    raw = []
    if task and green:
        for (f, line), ents in stretch.items():
            closable = [e for e in ents if e.get("kind") == "test-failure" and e.get("task") == task and before(e)]
            keep = [e for e in ents if not (e.get("kind") == "test-failure" and e.get("task") == task and before(e))]
            if not closable or any(e.get("kind") != "test-failure" for e in keep):  # a re-logged stop would be counted twice
                continue
            items.append((f, line, f"fixed: a green {task} run", "test-failure", "fixed"))
            last = {}  # (task, context) -> index of its newest kept entry
            for i, e in enumerate(keep):
                last[(e.get("task"), e.get("context"))] = i
            raw.extend(keep[i] for i in sorted(last.values()))  # exact copies, log order
    add_incidents(log, items, task, raw=raw)


NODE_TEST_SUFFIXES = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs")  # --fast paths of a non-Python project that are checked for existence


def split_fast(chunk: str, base: str | Path = ".") -> list[str]:  # the --fast chunk as paths: commas split, a part with spaces is a space list unless it is one existing path under base
    out: list[str] = []
    for part in nt.csv(chunk):
        if re.search(r"\s", part) and not (Path(base) / part.split("::", 1)[0]).exists():
            out.extend(part.split())
        else:
            out.append(part)
    return out


def is_pytest_command(command: str) -> bool:  # True when a word of the command is pytest or py.test
    try:
        lex = shlex.shlex(command, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        words = list(lex)
    except ValueError:
        return False
    return any(Path(w.replace("\\", "/")).name in ("pytest", "py.test") for w in words)


def gate_exit_red(a: argparse.Namespace, returncode: int, counts: Counts, failures: list[Failure], text: str) -> None:  # pytest exit 1 over a green result with pass-through words: one red failure naming the gate line
    if returncode != 1 or not getattr(a, "passthrough", None) or counts["failed"] or failures:
        return
    m = re.search(r"^.*(?:FAIL Required test coverage|Required test coverage of .* not reached).*$", strip_ansi(text), re.M)
    failures.append(("-", 0, m.group(0).strip()[:200] if m else "exit 1 from pytest (a pass-through gate failed)"))
    counts["failed"] += 1


BANNER = re.compile(r"^!{3,} (.+?) !{3,}\s*$", re.M)  # pytest's session banner


def exit_cause(rc: int, text: str, command: str) -> str:  # why a command exited nonzero, from pytest's own output markers (they survive a maxapp remote wrapper), else the exit code; at most 200 characters
    out = strip_ansi(text)
    internal = [x.strip() for x in re.findall(r"^INTERNALERROR>(.*)$", out, re.M) if x.strip()]
    banners = BANNER.findall(out)
    usage = re.search(r"^ERROR: .*$", out, re.M) if rc == 4 else None
    if internal:
        cause = f"pytest internal error (exit {rc}): {internal[-1]}"
    elif banners:
        what = banners[-1]
        collect = re.match(r"Interrupted: (\d+ errors? during collection)", what)
        if collect:
            cause = f"pytest collection error (exit {rc}): {collect.group(1)}"
        else:
            at = re.search(r"^(.+?:\d+): KeyboardInterrupt\s*$", out, re.M) if what == "KeyboardInterrupt" else None
            where = f" at {at.group(1).removeprefix(str(Path.cwd()) + os.sep)}" if at else ""
            cause = f"pytest interrupted (exit {rc}): {what}{where}"
    elif usage:
        cause = f"pytest usage error (exit {rc}): {usage.group(0).strip()}"
    else:
        last = next((ln for ln in reversed(out.splitlines()) if ln.strip()), "no output")
        cause = f"exit code {rc} from `{command}`: {last}"
    return cause[:200]


def exit_red(rc: int, counts: Counts, failures: list[Failure], text: str, command: str, synthesized: bool = False) -> str | None:  # a nonzero exit with no failed test is one red failure naming its cause (#1491), for every runner: a green report never outweighs the exit code. synthesized: the counted failure is the output parser's stand-in, so the run is marked and its counts stay
    global EXIT_CAUSE
    if not rc:
        return None
    cause = exit_cause(rc, text, command)
    if counts["failed"]:  # the failures stand; a pytest run cut off after them still verifies nothing
        if synthesized or rc in (2, 3) and cause.startswith(("pytest interrupted", "pytest internal error")):
            EXIT_CAUSE = cause
        return None
    EXIT_CAUSE = cause
    failures.append(("-", 0, EXIT_CAUSE))
    counts["failed"] = 1
    return EXIT_CAUSE


def uncollectable_paths(paths: Iterable[str]) -> list[str]:  # existing files that are not .py: pytest cannot collect them
    return [p for p in paths if "..." not in p and not p.split("::", 1)[0].endswith(".py") and Path(p.split("::", 1)[0]).is_file()]


def uncollectable_line(paths: Iterable[str]) -> str | None:  # the usage-error text for such paths, else None
    bad = uncollectable_paths(paths)
    if not bad:
        return None
    return f"pytest cannot collect {', '.join(bad)} (not a .py file): run it through the task's **Tests:** cmd=<command> or a .superlite/test-cmd.json command that runs it"


def missing_fast_paths(paths: Iterable[str], python: bool = True, pytest: bool = False) -> list[str]:  # the --fast paths that do not exist (a `::node` suffix is dropped; a `...` pattern is never checked; a non-Python project checks Node test files only)
    return [p for p in paths if "..." not in p and (python or p.split("::", 1)[0].endswith(NODE_TEST_SUFFIXES + ((".py",) if pytest else ()))) and not Path(p.split("::", 1)[0]).exists()]


def missing_line(paths: Iterable[str], cwd: str | Path, root: str | Path, python: bool = True, pytest: bool = False) -> str | None:  # the usage-error text for missing --fast paths, else None
    gone = missing_fast_paths(paths, python, pytest)
    if not gone:
        return None
    return f"test path not found: {', '.join(gone)} (cwd {cwd}, root {root})"


NODE_RUNNERS = {"npm", "npx", "pnpm", "yarn", "bun", "bunx", "vitest", "jest", "mocha"}


def node_install_line(root: str | Path, spec: dict[str, Any] | None) -> str | None:  # the usage-error text for a Node runner without node_modules, else None
    if not spec or spec.get("python") or not spec.get("command") or (spec.get("setup") or "").strip():
        return None
    try:
        words = shlex.split(spec["command"])
    except ValueError:
        return None
    while words and re.match(r"[A-Za-z_]\w*=", words[0]):
        words.pop(0)
    if not words or Path(words[0]).name not in NODE_RUNNERS:
        return None
    root = Path(root)
    try:
        pkg = json.loads((root / "package.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(pkg, dict):
        return None
    keys = ("dependencies", "devDependencies")
    if not any(isinstance(pkg.get(k), dict) and pkg[k] for k in keys):
        return None
    if any((d / n).exists() for d in node_search_folders(root) for n in ("node_modules", ".pnp.cjs", ".pnp.js")):  # as Node does: the run root and its parents (#1120)
        return None
    from superlite.orchestrator import wave0  # lazy: only a Node project needs it
    lock = next((cmd for name, cmd in wave0.LOCKFILES if name != "uv.lock" and (root / name).is_file()), "npm install")
    line = f"node_modules missing in {root}: run {lock} first"
    try:
        test = (testcmd.config_source(root)[0] or {}).get("test")
    except Exception:  # an unreadable config never hides the guard
        test = None
    if isinstance(test, str) and is_remote_command(test):
        line += f'; the project\'s "test" runs through {ship_tool.name()} remote: install here, or give "test_file" the same {ship_tool.name()} remote form so --fast runs there (#1120)'
    return line


def node_search_folders(root: str | Path) -> list[Path]:  # root and its parents up to and including the nearest folder whose .git is a directory; root alone when none (#1120)
    root = Path(root)
    found = []
    for folder in (root, *root.parents):
        found.append(folder)
        if (folder / ".git").is_dir():
            return found
    return [root]


def _link_dir(src: Path, dst: Path) -> bool:  # symlink dst to src (relative); True when the link changed
    if dst.is_symlink():
        try:  # a link loop must not crash the run
            same = dst.resolve() == src.resolve()
        except (OSError, RuntimeError):
            same = False
        if same:  # already the source
            return False
        try:
            dst.unlink()  # dangling, looping or wrong link
        except OSError:
            return False
    elif dst.exists():  # a real folder in the tree stays
        return False
    try:
        os.symlink(os.path.relpath(src, dst.parent.resolve()), dst)
    except OSError:
        return False  # the tree guard then names the tree
    return True


def refresh_mtimes(tree: str | Path, task: str, paths: Iterable[str]) -> int:  # touch the overlaid files whose bytes changed since the last run; returns the count touched
    tree = Path(tree)
    store = tree.parent / f"{task}.digests.json"
    try:
        old = json.loads(store.read_text(encoding="utf-8"))
        old = old if isinstance(old, dict) else {}
    except (OSError, ValueError):
        old = {}
    new, touched = {}, 0
    for p in paths:
        f = tree / p
        if not f.is_file():
            continue
        try:
            new[p] = hashlib.sha256(f.read_bytes()).hexdigest()
            if old.get(p) != new[p]:  # new or changed: a build tool must see a newer file (#507)
                os.utime(f, None)
                touched += 1
        except OSError:
            new.pop(p, None)
    try:
        store.write_text(json.dumps(new), encoding="utf-8")
    except OSError:
        pass
    return touched


def outside_tree(root: str | Path, overlay: Iterable[str]) -> list[str]:  # two spawns: changed files of the main tree that are not in the task's tree
    copy, delete = trees.own_changes(root, trees.base_commit(root), ["**/*"])
    have = set(overlay)
    return sorted((set(copy) | set(delete)) - have)


def also_claims(a: argparse.Namespace) -> None:  # ledger rulings for the --also files this run declares
    for raw in a.also:
        f = Path(raw).as_posix() if not os.path.isabs(raw) else os.path.relpath(raw, Path.cwd()).replace(os.sep, "/") + ("/" if raw.endswith("/") else "")
        if ct.also_owned(a.ledger).get(f) == a.task:  # already claimed by this task
            continue
        ct.append_ledger(a.ledger, f"- Ruling: {a.task} also commits {ct.ledger_name(f)} - {a.ruling}")
        print(f"run_tests: {a.task} also commits {f} (ledger ruling; commit_task {a.task} commits it)", file=sys.stderr)


def package_dirs(tree: str | Path) -> list[str]:  # the tree's package folders (posix, sorted), outside node_modules; [] on a git error
    try:
        names = trees.split_z(trees.git(tree, "ls-files", "-co", "--exclude-standard", "-z"))
    except (RuntimeError, OSError):  # not a git tree, or no git binary
        return []
    out = set()
    for name in names:
        parts = name.split("/")
        if parts[-1] == "package.json" and len(parts) > 1 and "node_modules" not in parts:
            out.add("/".join(parts[:-1]))
    return sorted(out)


def unlink_node_modules(root: str | Path, tree: str | Path) -> bool:  # remove the tree's links to the root's node_modules folders; True when any went (#1419)
    root, tree = Path(root).resolve(), Path(tree)
    dirs = {"", *package_dirs(tree)}
    try:  # a link whose folder has no package.json any more
        names = trees.split_z(trees.git(tree, "ls-files", "-co", "--exclude-standard", "-z"))
    except (RuntimeError, OSError):
        names = []
    dirs.update(n.rpartition("/")[0] for n in names if n.rpartition("/")[2] == "node_modules")
    gone = 0
    for d in sorted(dirs):
        link = tree / d / "node_modules"
        try:
            if link.is_symlink() and os.path.normpath(os.path.join(os.path.realpath(link.parent), os.readlink(link))) == str(root / d / "node_modules"):  # only a link we made
                link.unlink()
                gone += 1
        except OSError:
            continue
    if gone:
        print(f"run_tests: removed {gone} node_modules link(s) in {tree.name}: {ship_tool.name()} remote would ship them (#1419)", file=sys.stderr)
    return gone > 0


def link_node_modules(root: str | Path, tree: str | Path, spec: dict[str, Any]) -> bool:  # link the root's and each package's node_modules into an isolated task tree, or remove those links for a maxapp remote command; True when any link changed
    if is_remote_command(spec.get("command") or ""):  # maxapp remote ships a link, and a `node_modules/` ignore does not match it (#1419)
        return unlink_node_modules(root, tree)
    if (spec.get("setup") or "").strip():  # a setup command installs inside the tree itself
        return False
    root, tree = Path(root).resolve(), Path(tree)
    if not (root / "package.json").is_file():
        return False
    changed = False
    for d in ["", *package_dirs(tree)]:
        src = root / d / "node_modules"
        if src.is_dir() and (tree / d).is_dir():
            changed = _link_dir(src, tree / d / "node_modules") or changed
    return changed


def has_swift(root: str | Path) -> bool | None:  # does the git tree (tracked or untracked, not ignored) hold Swift sources or an Xcode project; None when git cannot say
    try:
        r = subprocess.run(["git", "-C", str(root), "-c", "core.quotepath=off", "ls-files", "-co", "--exclude-standard", "--",
                            "*.swift", "*.xcodeproj/*", "*.xcworkspace/*"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    return bool(r.stdout.strip())


def placeholder_line(root: str | Path, spec: dict[str, Any] | None) -> str | None:  # the refusal text for a test-cmd.json {only_testing} placeholder in a project without Swift files, else None
    if not spec or spec.get("python") or spec.get("source") not in ("test-cmd.json", "user"):
        return None
    root = Path(root)
    cfg = testcmd.config_source(root)[0]
    if not isinstance(cfg, dict) or not any(isinstance(v := cfg.get(k), str) and "{only_testing}" in v for k in ("test", "test_file")):
        return None
    if has_swift(root) is not False:
        return None
    user = spec.get("source") == "user"
    if user:
        where = f'the "{spec.get("language")}" entry of {spec.get("origin") or testcmd.shown(testcmd.user_config_path())}'
    else:
        where = ".superlite/test-cmd.json" if (root / ".superlite" / "test-cmd.json").is_file() else "the main checkout's .superlite/test-cmd.json"
    det = testcmd.detect(root)
    head = "test-cmd.json uses {only_testing}, the Xcode (Swift) placeholder, but this"
    if not det:
        return f"{head} project has no Swift files: in {where} use {{files}}"
    lang = det["language"]
    if lang == "python":
        return (f"{head} python project has no Swift files: in {where} write the python form {{files}} "
                '(e.g. "test_file": "python -m pytest {files}"), or delete that ' + ("entry" if user else "file") + ' so run_tests runs pytest itself')
    return f'{head} {lang} project has no Swift files: in {where} write the {lang} form {{files}} (e.g. "test_file": "{det["test_file"]}")'


def run_captured(cmd: str | list[str], limit: float | None = None, **kw: object) -> subprocess.CompletedProcess[str]:  # run_tree with both outputs in temp files, so a leftover child holding a pipe cannot block the run; LimitHit past `limit` seconds, less the time queued at a build gate
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        spans, seen = QueueSpans(), {}

        def queued() -> float:  # feed the files' new bytes to the spans, read at offsets so the child's write position stays; seconds closed so far
            for f in (out, err):
                if not hasattr(os, "pread"):  # no positional read here: no queue time is left out
                    return 0.0
                while True:  # all the new bytes, so a chatty command's later lines are not stamped late
                    data = os.pread(f.fileno(), 65536, seen.get(f.fileno(), 0))
                    if not data:
                        break
                    seen[f.fileno()] = seen.get(f.fileno(), 0) + len(data)
                    spans.feed(time.monotonic(), data.decode("utf-8", errors="replace"))
            return spans.closed()
        try:
            r = pyrun.run_tree(cmd, stdout=out, stderr=err, timeout=limit, extend=queued, **kw)
        except subprocess.TimeoutExpired:  # the process group is already killed
            assert limit is not None  # a timeout fires only with a limit
            queued()
            out.seek(0)
            err.seek(0)
            text = out.read().decode("utf-8", errors="replace") + err.read().decode("utf-8", errors="replace")
            hit = LimitHit(limit, text, cmd if isinstance(cmd, str) else shlex.join(cmd))
            hit.waiting = spans.waiting()
            raise hit from None
        out.seek(0)
        err.seek(0)
        return subprocess.CompletedProcess(cmd, r.returncode, out.read().decode("utf-8", errors="replace"),
                                           err.read().decode("utf-8", errors="replace"))


BUILDS = ("-scheme", "-xctestrun", "-testProductsPath")  # xcodebuild exits 65 on -derivedDataPath without one of these


def with_args(command: str, args: Sequence[str] | None) -> str:  # the pass-through args joined onto the test command: end of each xcodebuild segment, else before the first single pipe, else the end
    if not args:
        return command
    text = shlex.join(args)
    parts = testcmd._segments(command)  # split at unquoted operators; 2>&1, &> and quoted | stay inside a segment
    if XCODEBUILD.search(command):
        for i in range(0, len(parts), 2):  # operators sit at the odd indexes
            if not XCODEBUILD.search(parts[i]):
                continue
            core = parts[i].rstrip()
            parts[i] = core + " " + text + parts[i][len(core):]  # blanks before the operator stay after the args
        return "".join(parts)
    for i in range(1, len(parts), 2):
        if parts[i] == "|":  # the first single pipe outside quotes
            return "".join(parts[:i]).rstrip() + " " + text + " " + "".join(parts[i:])
    return command + " " + text


def with_derived_data(command: str, tree: str | Path) -> str:  # build in the tree: -derivedDataPath after each xcodebuild whose segment names a scheme or test run
    flag = f"-derivedDataPath {shlex.quote(str(trees.derived_data_path(tree)))}"
    for m in reversed(list(XCODEBUILD.finditer(command))):  # last to first keeps earlier offsets valid
        rest = command[m.end():]
        end = SEGMENT_END.search(rest)
        words = rest[:end.start() if end else len(rest)].split()
        if "-derivedDataPath" in words or not any(w in BUILDS for w in words):
            continue
        command = command[:m.end()] + " " + flag + command[m.end():]
    return command


MODULE_CACHE_HOURS = 24  # module cache entries older than this go when the disk is below the warn level
MODULE_CACHE_KEEP_HOURS = 2  # an entry written within this many hours is never evicted: a build may be writing it (#1326)
WARNED = ".superlite/derived-data-warned.json"  # a JSON list of commands already warned about
PROJECT_SKIP = {"node_modules", ".build", "DerivedData"}  # folders not searched for an Xcode project
SCRIPT_MAX = 1024 * 1024  # a script larger than this is not read


def has_xcode_project(root: str | Path) -> bool:  # an .xcodeproj or .xcworkspace in root or one or two folder levels below
    def scan(folder: Path, depth: int) -> bool:
        try:
            entries = sorted(folder.iterdir())
        except OSError:
            return False
        for e in entries:
            if e.suffix in (".xcodeproj", ".xcworkspace"):
                return True
        if depth == 0:
            return False
        return any(scan(e, depth - 1) for e in entries if e.is_dir() and not e.name.startswith(".") and e.name not in PROJECT_SKIP)
    return scan(Path(root), 2)


def wrapped_build_warning(command: str, tree: str | Path, root: str | Path, language: str | None) -> str | None:  # the warning line for a wrapped xcodebuild the tree path cannot reach, else None
    if language != "swift" or not has_xcode_project(root) or "SUPERLITE_DERIVED_DATA_PATH" in command or suite_stamp.maxapp_test(command):  # a maxapp test command builds in the pool, with no -derivedDataPath, whatever options follow (#627, #1281)
        return None
    try:
        words = shlex.split(command)
    except ValueError:
        words = command.split()
    for w in words:
        for base in (Path(tree), Path(root)):
            f = base / w  # an absolute word stays as it is
            try:
                if f.is_file() and f.stat().st_size <= SCRIPT_MAX and "SUPERLITE_DERIVED_DATA_PATH" in f.read_text(encoding="utf-8", errors="replace"):
                    return None
            except OSError:
                continue
    shown = command if len(command) <= 200 else command[:200] + "..."
    return f'run_tests: WARNING: the test command `{shown}` has no xcodebuild word to rewrite and no script it names reads SUPERLITE_DERIVED_DATA_PATH, so it builds in the shared DerivedData; pass -derivedDataPath "$SUPERLITE_DERIVED_DATA_PATH" to xcodebuild in that script'


def warn_once(command: str, line: str) -> None:  # print the line unless the command was warned about before; remember it
    path = state.default_dir() / Path(WARNED).name
    try:
        seen = json.loads(path.read_text(encoding="utf-8"))
        seen = seen if isinstance(seen, list) else []
    except (OSError, ValueError):
        seen = []
    if command in seen:
        return
    print(line, file=sys.stderr)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(seen + [command]), encoding="utf-8")
    except OSError:
        pass


def check_due(a: argparse.Namespace, spec: dict[str, Any] | None, label: str) -> bool:  # whether this run runs the project's check: a full run of the whole tree, no task, no plan cmd, no record, no mutation tree (#1299)
    return bool(spec and spec.get("check") and label == "full" and not a.task and spec.get("source") != "plan" and not RECORDING and not getattr(a, "mutate", None))


def run_check(a: argparse.Namespace, spec: dict[str, Any], cwd: str | Path | None, env: Mapping[str, str], gate: Gate | None, counts: Counts, failures: list[Failure]) -> str:  # the run: run spec["check"]; a non-zero exit or a timeout adds one failure and 1 to failed; returns its output (#1299)
    global CHECK
    cmd = spec["check"]
    t0 = time.monotonic()
    try:
        r = (gate.run if gate else run_captured)(cmd, limit=a.limit, shell=True, env=env, cwd=cwd)
        rc, out = r.returncode, str((r.stdout or "") + (r.stderr or ""))
        why = f"exit {rc}"
    except LimitHit as e:
        rc, out, why = 124, e.text, f"timed out after {e.seconds:g}s"
    seconds = round(time.monotonic() - t0, 1)
    CHECK = {"command": cmd, "exit": rc, "seconds": seconds}
    print(f"run_tests: check exit {rc} in {seconds}s: {cmd}", file=sys.stderr)
    if rc:
        last = next((ln.strip() for ln in reversed(strip_ansi(out).splitlines()) if ln.strip()), "no output")
        counts["failed"] += 1
        failures.append(("-", 0, f"check failed ({why}) from `{cmd}`: {last[:200]}"))
    block = f"\n--- check: {cmd}\n{out}"
    try:  # the check output follows the test output in the same log
        if OUTPUT and Path(OUTPUT).is_file():
            with open(OUTPUT, "a", encoding="utf-8") as fh:
                fh.write(block)
        else:
            save_output(a, cmd, rc, block.lstrip("\n"))
    except OSError:
        pass
    return out


def stamp_hit(a: argparse.Namespace, spec: dict[str, Any], label: str) -> int | None:  # the exit code of a full run a green `maxapp test` stamp covers (no run), else None
    global STAMP
    if label != "full" or spec.get("python"):
        return None
    base = suite_stamp.green_base(Path.cwd(), str(spec.get("command") or ""), list(spec.get("not_code") or []))
    if base is None:
        return None
    shown = base["changed"][:5]
    more = f" (+{len(base['changed']) - 5} more)" if len(base["changed"]) > 5 else ""
    changed = f"; changed since, not code: {', '.join(shown)}{more}" if shown else ""
    print(f"run_tests: full suite green by the {ship_tool.name()} test stamp for {base['commit'][:12]} (tree {base['tree'][:12]}, "
          f"{base['tests']} tests on {', '.join(base['platforms'])}){changed}; no run", file=sys.stderr)
    STAMP = {k: base[k] for k in ("commit", "tree", "platforms", "changed")}
    counts = {"passed": base["tests"], "failed": 0, "skipped": 0, "skipped_tests": []}
    failures = []
    if check_due(a, spec, label):  # the stamp covers the tests only (#1299)
        root = Path.cwd().resolve()
        try:
            folder = run_folder(testcmd.config_source(root)[0], spec["command"], root)
        except RunFolderError:
            folder = ""
        run_check(a, spec, str(root / folder) if folder else None, child_env({**(spec.get("env") or {}), **(getattr(a, "cli_env", None) or {})}), None, counts, failures)
    return finish_run(a, label, counts, failures, {}, 0.0, 0)


def free_disk(a: argparse.Namespace, keep: set[str]) -> str | None:  # drops: reap, then gate; a removal or a low level sweeps DerivedData and gates again. The refusal line, else None
    removed = 0
    try:  # cleanup is best effort
        gone = trees.reap(".", ct.committed_tasks(a.ledger), trees.stopped_workers(state.default_dir()), keep=keep)
        removed = len(gone)
        if gone:
            print(f"run_tests: removed {len(gone)} tree(s) nothing needs: {', '.join(gone)}", file=sys.stderr)
    except Exception:  # noqa: BLE001
        pass
    level, line = trees.disk_gate(Path("."))
    if removed or level != "ok":
        try:
            folders, size = trees.sweep_derived_data()
            if folders:
                print(f"run_tests: removed {folders} orphaned DerivedData folder(s), {size / 1024 ** 3:.1f} GB", file=sys.stderr)
            if level != "ok":
                with trees.module_cache_turn(force=level == "refuse") as due:  # one walk per 10 minutes across processes; below the floor every run waits and walks (#1326)
                    if due:
                        n, freed = trees.prune_module_cache(MODULE_CACHE_HOURS)
                        print(f"run_tests: module cache: removed {n} entries older than {MODULE_CACHE_HOURS} h, {freed / 1024 ** 3:.1f} GB", file=sys.stderr)
                        n, freed = trees.relieve_module_cache(MODULE_CACHE_KEEP_HOURS)  # parallel builds fill the cache faster than entries age (#1326)
                        if n:
                            print(f"run_tests: module cache: evicted {n} least recently written entries, {freed / 1024 ** 3:.1f} GB, to reach the warn level", file=sys.stderr)
        except Exception:  # noqa: BLE001
            pass
        level, line = trees.disk_gate(Path("."))  # only this result refuses or warns
    if level == "refuse":
        return line
    if level == "warn":
        print(f"run_tests: {line}", file=sys.stderr)
    return None


WORKER_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")  # a --worker NAME (#826)


def drop_unfiltered(paths: list[str]) -> tuple[list[str], list[str]]:  # (kept paths, dropped paths): a --fast path that maps to no test filter is never widened to the whole suite (#1119)
    try:
        gone = set(testcmd.unfiltered_paths(".", paths)) if has_swift(Path(".")) is not False else set()  # a project without Swift files meets the placeholder refusal instead
    except Exception:  # a crash in resolve never breaks today's run
        gone = set()
    return [p for p in paths if p not in gone], [p for p in paths if p in gone]


def passthrough_only(passthrough: Sequence[str] | None) -> str | None:  # the pass-through test selector (`--only X`, `--only=X`, `-only-testing:X`) as written, None for none (#1371)
    if not passthrough:
        return None
    for i, w in enumerate(passthrough):
        if w == "--only":
            return f"--only {passthrough[i + 1]}" if i + 1 < len(passthrough) else w
        if w.startswith(("--only=", "-only-testing:")):
            return w
    return None


def passthrough_only_reason(only: str) -> str:  # the refusal text for a pass-through selector next to --fast paths (#1371)
    return f"pass-through `{only}` conflicts with the --fast filter: the --fast paths already select the tests; pass the target as a --fast path (--fast Tests/<Target> or --fast <Target>) instead of `{only}` (#1371)"


def unfiltered_reason(dropped: Iterable[str]) -> str:  # the refusal text for --fast paths left with nothing to run (#1119)
    return f"--fast paths map to no test filter (in no test target): {', '.join(dropped)}; nothing to run: name a test file in a test target, or use --affected or --full (#1119)"


def pytest_usage_line(text: str) -> str:  # the line of a pytest usage error (exit 4) that names its cause (#1173)
    lines = [ln.strip() for ln in strip_ansi(text).splitlines()]
    at = next((i for i, ln in enumerate(lines) if ln.startswith("ERROR:")), None)
    if at is None:
        return next((ln for ln in reversed(lines) if ln), "no output")[:200]
    line = lines[at]
    if line.startswith("ERROR: usage:"):  # argparse names the cause on a later `<prog>: error:` line
        line = next((ln for ln in lines[at + 1:] if ": error: " in ln), line)
    return line[:200]


def pytest_usage_reason(text: str, cwd: str | Path) -> str:  # cwd: the folder the command ran in
    return f"pytest usage error (exit 4): {pytest_usage_line(text)} (cwd {cwd})"[:300]


REMOTE_FULL = 'a full run does not start on this remote machine: test-cmd.json sets "lock": false, so its test command runs through another machine; run --fast PATHS (with --task Tn) here, and the lead runs the full suite (#1362)'


def remote_full_refusal(spec: dict[str, Any], label: str, whole: bool, tspec: dict[str, Any] | None, env: Mapping[str, str] | None = None) -> str:  # REMOTE_FULL for a remote write worker's full run under "lock": false, else ""
    env = os.environ if env is None else env
    refused = env.get("SUPERLITE_REMOTE_SNAPSHOT") and spec.get("lock") is False and tspec is None and (label == "full" or whole)
    return REMOTE_FULL if refused else ""


def zero_counts() -> Counts:  # a fresh count of no tests
    return {"passed": 0, "failed": 0, "skipped": 0, "skipped_tests": []}


def no_result(a: argparse.Namespace, label: str, reason: str, seconds: float = 0.0, code: int = 2, *, say: bool = True,
              started: float | None = None, queued: str | None = None, record: dict[str, Any] | None = None) -> int:
    """A stop with no test result: REASON on stderr (unless SAY is off), a zero summary, the stop's trace and incident when
    RECORD holds record_no_result's other arguments (before the summary, #1789), then the `0 0 0 <seconds>` line; returns CODE."""
    if say:
        print(f"run_tests: {reason}", file=sys.stderr)
    if record is not None:  # the incident exists before any --wait sees the summary (#1789)
        record_no_result(a, **record)
    use_started = started if started is not None else getattr(a, "started", None)
    write_summary(a.summary, label, zero_counts(), [], seconds, error=reason, started=use_started, queued=queued)
    publish_summary(a)
    if not a.run_id and label == "full" and not ENV_RUN and not RECORDING and not summary_ledger.killed({"error": reason}):
        clear_stale_pointer(a.summary, use_started, CURRENT_RUN_ID, mode="full")
    print(f"0 0 0 {seconds:.1f}")
    return code


def usage_error(a: argparse.Namespace, label: str, reason: str) -> int:  # a usage error: stderr, zero summary, exit 2
    return no_result(a, label, reason)


def _load_file(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None  # a .py file that exists
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def unit_snapshot(a: argparse.Namespace, label: str) -> tuple[ModuleType, Path, Any, Any] | None:  # the unit layer's digests before a full run, None when it cannot be stamped | n = repo files
    if label != "full" or a.task or env_keys(a):  # an --env run is no suite verdict (#1413)
        return None
    try:
        cwd = Path.cwd().resolve()
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True).stdout.strip()
        script = cwd / "scripts" / "test_layers.py"
        if not top or Path(top).resolve() != cwd or not script.is_file():
            return None
        store = script.with_name("layer_store.py")
        if "layer_store" not in sys.modules and store.is_file():  # loaded first: the layer script then keeps its folder off the import path
            sys.modules["layer_store"] = _load_file("layer_store", store)
        mod = _load_file("superlite_test_layers", script)
        if "unit" not in mod.LAYERS:
            return None
        return (mod, cwd, mod.layer_store.store_path(cwd), mod.layer_digests("unit", cwd))
    except Exception as e:
        print(f"run_tests: unit layer not stamped: {e}", file=sys.stderr)
        return None


def stamp_unit(snap: tuple[ModuleType, Path, Any, Any] | None) -> None:  # stamp the unit layer green from a snapshot; an error never changes the exit code
    if snap is None:
        return
    try:
        mod, root, state, digests = snap
        mod.write_stamp(root, state, "unit", digests)
        print("run_tests: unit layer stamped", file=sys.stderr)
    except Exception as e:
        print(f"run_tests: unit layer not stamped: {e}", file=sys.stderr)


def enter_mutation_tree(project: Path, tree: Path) -> None:  # state and test command of a run in a mutation tree live in the tree's .superlite/ (#1178)
    sd = tree / ".superlite"
    sd.mkdir(exist_ok=True)
    src, dst = project / testcmd.CONFIG, tree / testcmd.CONFIG
    if src.is_file() and not dst.exists():  # the tree's own file stays; the seed record is never copied
        dst.write_bytes(src.read_bytes())
    try:
        named = re.findall(r"\.superlite/([^\s\"'\\]+)", dst.read_text(encoding="utf-8")) if dst.is_file() else []
    except (OSError, UnicodeDecodeError):
        named = []
    for name in named:  # every .superlite/<path> the test command names: the project's script, linked
        parts = Path(name).parts
        if not parts or ".." in parts or parts[0].startswith(("test-summary", "progress", "incidents", "ledger", "setup", "trees", "mutate")):  # state files stay the tree's own
            continue
        link, target = sd / name, project / ".superlite" / name
        if target.exists() and not (link.exists() or link.is_symlink()):
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(target)
    os.environ["SUPERLITE_STATE_DIR"] = str(sd)  # state.default_dir(), the setup marker and telemetry follow; child_env hands it to the test command
    TREE_STATE[:] = [str(sd)]
    rel = tree.relative_to(project).as_posix()
    print(f"run_tests: mutation tree {rel}: runs in place, no worker tree; state in {rel}/.superlite", file=sys.stderr)


def link_mutation_modules(project: Path, tree: Path, spec: dict[str, Any] | None = None) -> None:  # the project's node_modules in a mutation tree, before the install guard looks; spec: the command this run executes, else the full one
    try:
        spec = spec or testcmd.resolve(".", ())
        if spec and not spec.get("python"):
            link_node_modules(project, tree, spec)
    except Exception:  # noqa: BLE001  # the run itself names a bad config
        pass


def main(argv: Sequence[str] | None = None) -> int:  # a mutation tree's SUPERLITE_STATE_DIR lasts for this call only: an in-process caller keeps its env (#1178)
    had = os.environ.get("SUPERLITE_STATE_DIR")
    TREE_STATE.clear()
    try:
        return run_main(argv)
    finally:
        TREE_STATE.clear()
        if had is None:
            os.environ.pop("SUPERLITE_STATE_DIR", None)
        else:
            os.environ["SUPERLITE_STATE_DIR"] = had


def run_main(argv: Sequence[str] | None = None) -> int:
    global CURRENT_RUN_ID
    prev_run_id = CURRENT_RUN_ID
    try:
        return _run_main(argv)
    finally:
        CURRENT_RUN_ID = prev_run_id


def _run_main(argv: Sequence[str] | None = None) -> int:
    ap =argparse.ArgumentParser(description=__doc__.split("\n")[0])
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--fast", nargs="*", metavar="PATH",
                      help="run only these test paths (comma or space separated); with none, --task Tn runs its **Tests:** cmd=")
    mode.add_argument("--full", action="store_true", help="run everything (default)")
    mode.add_argument("--affected", action="store_true", help="run the tests the change touches (testcmd.select_affected; see --base, --files)")
    ap.add_argument("--base", default=None, metavar="REV", help="--affected: diff against REV (default: the last checkpoint, else HEAD)")
    ap.add_argument("--files", nargs="+", action="extend", default=[], metavar="F", help="--affected: the changed files, instead of git (comma or space separated)")
    ap.add_argument("--log", default=None, help="incident log (default <state folder>/incidents.jsonl)")
    ap.add_argument("--ledger", default=None, help="checkpoint ledger (default <state folder>/progress.md)")
    ap.add_argument("--summary", default=None,
                    help="test summary JSON for plan_tools packet (default <state folder>/test-summary.json)")
    ap.add_argument("-m", "--marker", default=None, metavar="EXPR", help="pytest marker expression (a fast run; a test-cmd.json pytest command gets it appended)")
    ap.add_argument("--background", action="store_true",
                    help="start a detached run, print `summary: <path>`, exit 0")
    ap.add_argument("--wait", nargs="?", const="", default=None, dest="wait_path", metavar="PATH",
                    help="wait for PATH's run (the `summary:` line); bare: the latest background run")
    ap.add_argument("--timeout", type=float, default=None, help="--wait limit in seconds (default: the run's predicted remaining time + 60 s, at least 540 s, at most one harness call less 60 s)")
    ap.add_argument("--limit", type=float, default=DEFAULT_LIMIT, help="wall-clock seconds before the test command tree is killed (default %(default)g; 0 = none)")
    ap.add_argument("--lock-wait", type=float, default=DEFAULT_LOCK_WAIT, help="seconds a full run waits for the machine-wide full-suite lock (default 3600; 0 = no limit)")
    ap.add_argument("--worker", default=None, metavar="NAME", help="fleet-off reviewer or fixer: its own test tree .superlite/trees/worker-NAME on an isolated stack (a fleet worker's id wins)")
    ap.add_argument("--task", default=None, help="task id: compiled stacks run in .superlite/trees/<task> (own files only); incidents carry it and a green run closes its red ones")
    ap.add_argument("--also", nargs="+", action="extend", default=[], metavar="F", help="declare files this --task commits besides its Owns, before the run (ledger ruling; needs --task)")
    ap.add_argument("--ruling", default=ALSO_RULING, help=argparse.SUPPRESS)
    ap.add_argument("--plan", default=None, help=f"plan for --task Owns (default: the plan in .superlite/stable.json, else {nt.DEFAULT_PLAN})")
    ap.add_argument("--record", action="store_true", help="record a result run outside run_tests (needs --passed and --command), no test run")
    ap.add_argument("--base-skips", action="store_true", dest="base_skips", help="run the newest full run's skipped tests at the run's base commit in a scratch tree; writes test-summary-base.json (a mode of its own); a full run through the ship tool's remote command reruns them through that remote command")
    ap.add_argument("--passed", type=int, default=None, help="--record: tests that passed")
    ap.add_argument("--failed", type=int, default=0, help="--record: tests that failed (default 0)")
    ap.add_argument("--skipped", type=int, default=0, help="--record: tests that were skipped (default 0)")
    ap.add_argument("--seconds", type=float, default=0.0, help="--record: run time in seconds (default 0)")
    ap.add_argument("--command", default=None, help="--record: the command that ran them")
    ap.add_argument("--scope", default=None, help="--record or --remote: one word naming what ran (default external, remote for --remote, adhoc for --run; never full or fast)")
    ap.add_argument("--remote", default=None, metavar="CMD", help="run CMD from the project root and record it as a recorded run (scope default remote, see --scope); no incident, stamp or check (#1602)")
    ap.add_argument("--run", default=None, metavar="CMD", dest="run_cmd", help="run CMD from the project root as an ad-hoc check (scope default adhoc, see --scope); a count in its output counts, else its exit code is one passed or one failed; no incident, stamp or check (#1787)")
    ap.add_argument("--run-id", default=None, help=argparse.SUPPRESS)  # set by --background
    ap.add_argument("--publish", default=None, help=argparse.SUPPRESS)  # set by --background
    ap.add_argument("--destination", action="append", default=[], metavar="D", help="xcodebuild destination to run (repeatable; `all` = every test-cmd.json destination); default: all on a full run, the first on a fast run")
    ap.add_argument("--env", action="append", default=[], metavar="K=V", help="set K=V in the test command's environment (repeatable; beats test-cmd.json env; a ship tool remote command gets it as a prefix of its quoted remote command, #1405)")
    argv = list(sys.argv[1:] if argv is None else argv)
    tail = argv[argv.index("--") + 1:] if "--" in argv else []  # args after the first bare -- go to the test command
    argv = argv[:argv.index("--")] if "--" in argv else argv
    a = ap.parse_args(argv)
    a.passthrough = tail
    a.mutate = mutate.tree_of(Path.cwd())  # (project, tree) in a reviewer's mutation tree, before any default is resolved (#1178)
    if a.mutate:
        bad = next((f for f, given in (("--also", a.also), ("--record", a.record), ("--affected", a.affected)) if given), None)  # a task tree flag has no tree here (#1387)
        if bad:  # refused before any state or tree work
            print(f"run_tests: a mutation tree runs in place: drop {bad}", file=sys.stderr)
            return 2
        enter_mutation_tree(*a.mutate)
    if None in (a.log, a.ledger, a.summary):  # resolve only when a default is needed (#1131)
        sd = state.default_dir()  # the state folder the defaults name
        a.log = a.log if a.log is not None else str(sd / Path(ct.DEFAULT_LOG).name)
        a.ledger = a.ledger if a.ledger is not None else str(sd / Path(ct.DEFAULT_LEDGER).name)
        a.summary = a.summary if a.summary is not None else str(sd / Path(DEFAULT_SUMMARY).name)
    if a.base_skips and a.run_cmd is None:  # a mode of its own: it takes no other mode's flags; --run names its own conflicts below
        other = [f for f, given in (("--full", a.full), ("--fast", a.fast), ("--affected", a.affected), ("--task", a.task), ("--record", a.record), ("--destination", a.destination), ("--background", a.background), ("--wait", a.wait_path is not None), ("--base", a.base), ("--files", a.files), ("-m", a.marker), ("--also", a.also), ("--run", a.run_cmd is not None), ("--", tail)) if given]
        if other:
            print(f"run_tests: --base-skips runs alone; it cannot be combined with {other[0]}", file=sys.stderr)
            return 2
    global WORKTREE, CURRENT_RUN_ID
    WORKTREE = False  # before any validation writes a summary: an earlier in-process run's worktree flag never leaks into it (#1372)
    a.started = time.time()  # before any early usage_error or runner reads code: the summary's `started` (#101, #2013)
    CURRENT_RUN_ID = a.run_id or new_run_id()
    for flag, given in (("--base", a.base), ("--files", a.files)):
        if given and not a.affected:
            return usage_error(a, "fast", f"{flag} needs --affected")
    a.cli_env = {}
    for item in a.env:
        key, eq, val = item.partition("=")
        if not eq or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            print(f"run_tests: --env needs K=V, got {item}", file=sys.stderr)
            return 2
        a.cli_env[key] = val
    if tail and ((a.record and not a.task) or a.wait_path is not None):
        print("run_tests: pass-through args (after --) need a test run", file=sys.stderr)
        return 2
    WRITTEN.clear()
    global CURRENT_TASK, OUTPUT, WARNING, STAMP, SUITE_TIME, CHECK, DROPPED, AFFECTED, TESTED, BUNDLES, RECORDING, ARTIFACTS, ENV_RUN, EXIT_CAUSE, REMOTE_RUN
    RECORDING = False
    REMOTE_RUN = None
    EXIT_CAUSE = ""
    ENV_RUN = env_keys(a)  # the caller's --env keys: a full run with any is no suite verdict (#1413)
    OUTPUT = ""
    TESTED = None
    ARTIFACTS = None
    BUNDLES = []
    AFFECTED = None
    DROPPED = ""
    PATHS_NOT_RUN.clear()
    PATHS_RUN_AFTER.clear()
    OUTPUTS.clear()
    STAMP = None
    SUITE_TIME = None
    CHECK = None
    WARNING = ""
    CURRENT_TASK = a.task or None
    a.limit = a.limit if a.limit > 0 else None  # <= 0 means no limit
    a.lock_wait = a.lock_wait if a.lock_wait > 0 else None
    cwd = Path.cwd().resolve()
    a.cwd = cwd  # for the missing-path message, before to_root moves us
    root = project_root(cwd) if not a.wait_path else None  # --wait PATH is absolute; a bare --wait finds the shared pointer from the checkout root
    if root is not None and root != cwd:
        to_root(a, argv, cwd, root)
    a.log_ident = log_identity(a.log)  # the log's device and inode at the start: a log replaced mid-run closes nothing (#1873)
    a.log_offset = log_size(a.log)  # after to_root, so a relative a.log names the file resolve_passed reads; its size at the start is the order closing goes by, not the clock (#1873)
    if a.mutate and a.wait_path is None and a.fast is None:  # a --fast run links by its own command only, never unlinking under a running test (#1419)
        link_mutation_modules(*a.mutate)
    if a.command is not None and not a.record:
        print(COMMAND_NEEDS_RECORD, file=sys.stderr)
        return 2
    if a.base_skips and a.run_cmd is None:
        return base_skips(a)
    if a.remote is not None or a.run_cmd is not None:
        flag = "--run" if a.run_cmd is not None else "--remote"
        bad = next((f for f, given in (("--task", a.task), ("--fast", a.fast is not None), ("--full", a.full), ("--affected", a.affected), ("--record", a.record), ("--wait", a.wait_path is not None),
                                       ("--remote", flag == "--run" and a.remote is not None), ("--base-skips", flag == "--run" and a.base_skips), ("--", flag == "--run" and bool(tail))) if given), None)
        if bad:
            print(f"run_tests: {flag} runs alone; it cannot be combined with {bad}", file=sys.stderr)
            return 2
        scope = ("adhoc" if flag == "--run" else "remote") if a.scope is None else a.scope
        if not re.fullmatch(r"\w+", scope) or scope in ("full", "fast"):
            print(f"run_tests: --scope must be one word other than full or fast (a recorded run never counts as the full run): {scope}", file=sys.stderr)
            return 2
        REMOTE_RUN = {"scope": scope, "command": a.run_cmd if flag == "--run" else a.remote, "verdict": "exit" if flag == "--run" else "count"}  # --run: a count-less run takes its exit code as the verdict (#1787)
    elif a.scope is not None and not a.record:
        print("run_tests: --scope needs --record, --remote or --run", file=sys.stderr)
        return 2
    if a.record and a.task:
        if a.passed is not None or a.command is not None or a.scope is not None:
            print("run_tests: --record with --task re-records Tn's reference files; a result run outside run_tests takes --passed and --command without --task", file=sys.stderr)
            return 2
        RECORDING = True
        value = a.cli_env.get("SNAPSHOT_TESTING_RECORD", a.cli_env.get("TEST_RUNNER_SNAPSHOT_TESTING_RECORD", "all"))
        a.cli_env["SNAPSHOT_TESTING_RECORD"] = a.cli_env["TEST_RUNNER_SNAPSHOT_TESTING_RECORD"] = value
    elif a.record:
        return record_run(a)
    if a.wait_path is not None:
        return wait_background(a)
    if a.background:
        try:  # a task cmd= runs its own command: the child checks it, not the project's runner (#1617)
            tcmd = task_cmd_spec(a, quiet=True)
        except Exception:
            tcmd = None
        try:  # a crash in resolve never breaks today's background start
            gate = placeholder_line(Path.cwd(), testcmd.resolve(".", ()))
        except Exception:
            gate = None
        if gate and not tcmd and not REMOTE_RUN:  # refused in the parent: nothing spawned, no summary; a --remote CMD is no default runner (F-T3-4)
            print(f"run_tests: {gate}", file=sys.stderr)
            return 2
        if a.fast is None and not tcmd and not REMOTE_RUN:  # a Node project without node_modules is refused here too; a --remote CMD runs elsewhere (F-T3-4)
            try:  # a crash in resolve never breaks today's background start
                node_gone = node_install_line(Path.cwd(), testcmd.resolve(".", ()))
            except Exception:
                node_gone = None
            if node_gone:
                print(f"run_tests: {node_gone}", file=sys.stderr)
                return 2
        if a.fast is not None and not tcmd:  # a missing path is refused here, not in the detached child
            if not any(split_fast(c) for c in a.fast):  # a bare --fast has no paths and no task cmd= (#1617)
                print("run_tests: --fast needs PATHS; only --task Tn whose **Tests:** line has cmd= runs without them", file=sys.stderr)
                return 2
            fast, skipped = skip_non_test([p for chunk in a.fast for p in split_fast(chunk)])
            if non_test_reason(fast, skipped):  # nothing spawned
                print(f"run_tests: {non_test_reason(fast, skipped)}", file=sys.stderr)
                return 2
            try:
                fast = expand_fast_paths(fast)
                kept, dropped = drop_unfiltered(fast)
                if dropped and not kept:  # nothing spawned; the child prints the notes
                    print(f"run_tests: {unfiltered_reason(dropped)}", file=sys.stderr)
                    return 2
                fast = kept
                spec = fast_spec(fast, quiet=True)
            except FileNotFoundError:  # left to the child
                fast, spec = [], None
            except (testcmd.UnknownTestName, RunFolderError) as e:  # refused in the parent: nothing spawned
                print(f"run_tests: {e}", file=sys.stderr)
                return 2
            gone = missing_line(fast, a.cwd, Path.cwd(), spec["python"], pytest=not spec["python"] and is_pytest_command(spec["command"])) if spec and fast else None
            gone = gone or (uncollectable_line(fast) if spec and fast and spec["python"] else None)
            if a.mutate and spec:  # the guard below looks for the links of this command (#1419)
                link_mutation_modules(*a.mutate, spec)
            gone = gone or node_install_line(Path.cwd(), spec)
            if gone:
                print(f"run_tests: {gone}", file=sys.stderr)
                return 2
        return start_background(a, argv)
    if os.name != "nt":  # a killed run_tests must not leave its test processes running (#489)
        def stop(num: int, _frame: object) -> NoReturn:
            raise Stopped(signal.Signals(num).name)
        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGHUP, stop)
    try:
        return run_remote(a) if REMOTE_RUN else run(a)  # see run
    except LimitHit as e:
        secs = e.seconds
        line = not_started(e.text) if e.waiting else None
        if line:  # killed while queued at a build gate: no test ran, no failure, no incident (#1372)
            reason = f"not started: queued at the build gate when the wall-clock limit ({secs:g} s) stopped the run: {line}"
            print("run_tests: no test ran: the command was still queued at a build gate; rerun when the gate is free", file=sys.stderr)
            save_output(a, e.command, -9, e.text)
            return no_result(a, "fast" if narrowed(a) else "full", reason, secs, say=False, queued=line)
        reason = f"wall-clock limit: test run killed after {secs:g} s (run_tests --limit S; 0 = none)"
        print(f"run_tests: {reason}", file=sys.stderr)
        save_output(a, e.command, -9, e.text)
        WORKTREE = bool(getattr(a, "worktree_run", False))  # the command started: the run root was tested (#1372)
        return no_result(a, "fast" if narrowed(a) else "full", reason, secs, say=False,
                         record={"reason": reason, "command": e.command, "rc": -9, "lines": e.text.splitlines(), "kind": "wall-clock limit"})
    except LockBusy as e:
        reason = f"full-suite lock: still held by {holder_text(e.holder)} after {e.seconds:g} s (run_tests --lock-wait S; 0 = no limit)"
        return no_result(a, "fast" if narrowed(a) else "full", reason)
    except full_gate.AdmissionBusy as e:
        reason = f"admission: {e.name} did not start the full run after {e.seconds:g} s (run_tests --lock-wait S; 0 = no limit)"
        return no_result(a, "fast" if narrowed(a) else "full", reason)
    except BaseException as e:  # a crash still leaves a (red) summary and the zero line
        if isinstance(e, SystemExit) and e.code in (0, None):
            raise
        full = isinstance(e, OSError) and e.errno == errno.ENOSPC  # a full disk is one clear line, not a traceback (#574)
        full_reason = f"disk full (ENOSPC): {e.strerror}" + (f": {e.filename}" if e.filename else "") + "; run sl trees clean and free space, then rerun" if full else ""
        try:  # the summary may not fit either
            if Path(a.summary).resolve() not in WRITTEN:  # a result already written stays
                WORKTREE = bool(getattr(a, "worktree_run", False))  # a stop or crash after the command started: the run root was tested (#1372)
                write_summary(a.summary, "fast" if narrowed(a) else "full", zero_counts(), [], 0.0,
                              error=full_reason or (f"run_tests stopped by {e}; its test processes were killed" if isinstance(e, Stopped) else f"run_tests crashed: {e!r}"[:200]),
                              started=getattr(a, "started", None))
                publish_summary(a)
                print("0 0 0 0.0")
        except OSError:
            if not full:
                raise
        if full:
            print(f"run_tests: {full_reason}", file=sys.stderr)
            return 2
        if isinstance(e, Stopped):  # no traceback for a signal
            print(f"run_tests: stopped by {e}", file=sys.stderr)
            return 2
        if not isinstance(e, Exception):
            raise
        traceback.print_exc()
        print(f"run_tests: crashed: {e!r}", file=sys.stderr)
        return 2


BASE_KEY = "base-skips"  # the scratch tree key under .superlite/trees


def base_commit_of(root_dir: str | Path) -> tuple[str, str]:  # spawns: (sha, "") of the run's base commit: checkpoints.json `base`, else the merge-base of HEAD with the default branch; ("", reason) when none
    try:
        from superlite.gitops import autocommit
        named = autocommit.base_of(json.loads((Path(root_dir) / trees.STATE).read_text(encoding="utf-8")))
    except (OSError, ValueError, AttributeError, ImportError):
        named = ""
    if isinstance(named, str) and named:
        try:
            return trees.git(root_dir, "rev-parse", "--verify", "-q", f"{named}^{{commit}}").strip(), ""
        except RuntimeError:
            return "", f"base commit {named[:12]} not found"
    names = []
    try:
        names.append(trees.git(root_dir, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD").strip())
    except RuntimeError:
        pass
    for n in [*names, "origin/main", "main", "master"]:
        try:
            return trees.git(root_dir, "merge-base", "HEAD", n).strip(), ""
        except RuntimeError:
            continue
    return "", "no base commit: no checkpoints.json base and no default branch to merge-base with"


def declared_session_files(source: str | Path) -> list[str]:  # the glob patterns of a top-level SESSION_FILES literal (tuple or list of str) in a Python file, read by ast; [] when absent or not such a literal
    try:
        module = ast.parse(Path(source).read_text(encoding="utf-8"))
    except (OSError, ValueError, SyntaxError, RecursionError, MemoryError):
        return []
    value = None
    for node in module.body:  # the last top-level assignment wins, as at import
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) and node.targets[0].id == "SESSION_FILES":
            value = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == "SESSION_FILES" and node.value is not None:
            value = node.value
    if value is None:
        return []
    try:
        got = ast.literal_eval(value)
    except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
        return []
    if not isinstance(got, (tuple, list)) or not all(isinstance(x, str) for x in got):
        return []
    return list(dict.fromkeys(got))


def session_files(root: str | Path, tree: str | Path, paths: Iterable[str]) -> list[str]:  # the extra files a narrowed base run collects: what the SESSION_FILES of each path (root's declaration, then tree's) name, globbed in tree
    tree = Path(tree)
    top = tree.resolve()
    known = set(paths)
    out = []
    for p in paths:
        if not p.endswith(".py") or not (tree / p).is_file():
            continue
        patterns = list(dict.fromkeys([*declared_session_files(Path(root) / p), *declared_session_files(tree / p)]))
        folder = (tree / p).parent
        for pat in patterns:
            if not pat or pat.startswith(("/", "\\")) or Path(pat).is_absolute() or ".." in re.split(r"[\\/]", pat):
                continue
            try:
                found = sorted(folder.glob(pat))
            except (ValueError, NotImplementedError, OSError):
                continue
            for m in found:
                try:
                    rel = m.resolve().relative_to(top).as_posix()
                except (ValueError, OSError):
                    continue
                rel = m.relative_to(tree).as_posix() if m.is_relative_to(tree) else rel
                if m.is_file() and rel not in known:
                    known.add(rel)
                    out.append(rel)
    return out


def full_for_base(runs: Iterable[dict[str, Any]], env: object) -> dict[str, Any] | None:  # the run --base-skips reads: the first `env` run when --env is given, else the first `full` one, and no error
    want = ENV_MODE if env else "full"
    return next((d for d in runs if d.get("mode") == want and not d.get("error")), None)


def base_skips(a: argparse.Namespace) -> int:  # --base-skips: the full run's skipped ids run at the base commit in a scratch tree -> test-summary-base.json
    folder = Path(a.summary).parent
    from superlite.orchestrator.ledger import run_summaries  # noqa: PLC0415 | lazy
    runs = run_summaries(Path(a.summary))
    full = (full_for_base(runs, True) if env_keys(a) else None) or full_for_base(runs, False)  # an --env rerun prefers the --env run, else the plain full one (#1405) | the full run the packet's test section shows
    if full is None:
        print("run_tests: --base-skips needs a full run's summary; run sl run_tests --full first", file=sys.stderr)
        return 2
    ids = [i for i in full.get("skipped_tests") or [] if isinstance(i, str)]
    n_skipped = full.get("skipped")
    if not ids and isinstance(n_skipped, int) and n_skipped > 0:
        print(f"run_tests: --base-skips: the full run names none of its {n_skipped} skipped tests (its output lists no skipped test names); nothing to compare", file=sys.stderr)
        return 0
    if not ids:
        print("run_tests: --base-skips: the full run skipped nothing", file=sys.stderr)
        return 0
    root = Path.cwd().resolve()  # main chdir'd to the project root
    base, why = base_commit_of(root)
    if not base:
        print(f"run_tests: --base-skips: {why}", file=sys.stderr)
        return 2
    skipped, counts, seconds, host, ran = [], {"passed": 0, "failed": 0, "skipped": 0}, 0.0, "", ""
    try:  # the scratch tree goes on every path
        with trees.busy(root, BASE_KEY):
            try:
                tree = trees.prepare_at(root, BASE_KEY, base)
            except (RuntimeError, OSError) as err:
                print(f"run_tests: --base-skips: scratch tree at {base[:7]} not prepared: {err}", file=sys.stderr)
                return 2
            _link_dir(root / ".superlite", Path(tree) / ".superlite")
            paths = list(dict.fromkeys(i.partition("::")[0] if "::" in i and (Path(tree) / i.partition("::")[0]).is_file() else i for i in ids if "::" not in i or (Path(tree) / i.partition("::")[0]).is_file()))  # the files of the ids that exist at base; an id without :: is a Swift suite name
            if paths:
                extra = session_files(root, Path(tree), paths)
                if extra:
                    print(f"run_tests: --base-skips: the base run also collects {len(extra)} files SESSION_FILES names, so a skip that depends on what its session collects matches the full run's", file=sys.stderr)
                    paths = paths + extra
                got = run_base_tests(a, root, Path(tree), paths)
                if isinstance(got, int):  # a refusal or a stop: exit code
                    return got
                skipped, counts, seconds, host, ran = got
    finally:
        trees.drop(root, BASE_KEY)
    mine = set(skipped)
    out = {"mode": "base", "base": base, "full_started": full.get("started"), "started": a.started, "seconds": round(seconds, 1),
           "compared": ids, "skipped_tests": [i for i in ids if i in mine], "passed": counts["passed"], "failed": counts["failed"], "skipped": counts["skipped"], "host": host, "command": ran[:200]}
    atomic_write(folder / "test-summary-base.json", json.dumps(out, ensure_ascii=False, indent=1) + "\n")
    print(f"run_tests: base {base[:7]} skips {len(out['skipped_tests'])} of {len(ids)} of the full run's skipped tests", file=sys.stderr)
    print(f"{counts['passed']} {counts['failed']} {counts['skipped']} {seconds:.1f}")
    return 1 if counts["failed"] else 0


PYTEST_VALUE_OPTS = frozenset("-k -m -p -o -c -n -W -r --deselect --ignore --ignore-glob --rootdir --confcutdir --basetemp --junitxml --junit-xml --junit-prefix --maxfail --tb --durations --durations-min --log-level --log-file --log-file-level --log-cli-level --log-format --log-date-format --log-cli-format --cov --cov-report --cov-config --timeout --dist --import-mode --capture --override-ini --color --code-highlight --pastebin --maxprocesses --max-worker-restart --tx --rsyncdir --report-log --reruns --reruns-delay --randomly-seed --doctest-glob".split())  # pytest options that take the next word
SHELL_OPS = frozenset("();<>|&")


REMOTE_VALUE_OPTS = testcmd.REMOTE_VALUE_OPTS  # moved to testcmd (#1147)
REMOTE_FLAGS = testcmd.REMOTE_FLAGS
REMOTE_RESERVED = frozenset("! { } [[ ]] case coproc do done elif else esac fi for function if in select then time until while".split())  # a shell word that cannot take a VAR=1 prefix (#1405)
_remote_at = testcmd.remote_at
is_remote_command = testcmd.is_remote_command


def _has_shell_op(text: str) -> bool:  # True when text holds an unquoted shell operator (or a quoted operator-only word)
    try:
        lex = shlex.shlex(text, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        return any(t and all(c in SHELL_OPS for c in t) for t in lex)
    except ValueError:
        return True


def remote_junit(command: str, cwd: Path) -> tuple[str, Path | None]:  # a maxapp remote command's {junit} as an in-tree report fetched back, and the local report path (#1169)
    if "{junit}" not in command or not is_remote_command(command):
        return command, None
    cp = subprocess.run(["git", "-C", str(cwd), "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    top = (cp.stdout or "").strip()
    if cp.returncode != 0 or not top:
        return command, None
    name = f".superlite-junit-{uuid.uuid4().hex[:12]}.xml"
    named = command.replace("{junit}", name)
    fetched: str | None = testcmd.remote_fetch(named, name)
    if fetched is None:
        print(f"run_tests: WARNING: cannot add --fetch to the {ship_tool.name()} remote command; its JUnit report stays on the remote host, so its printed output is read", file=sys.stderr)
        return named, None
    return fetched, Path(top) / name


def _remote_word(command: str) -> tuple[list[str], int, list[str]]:  # a maxapp remote command's words, the index where its command words start, and those words
    words = shlex.split(command)
    j = _remote_at(words) + 2
    while j < len(words):
        if words[j] in REMOTE_VALUE_OPTS:
            j += 2
        elif words[j] in REMOTE_FLAGS:
            j += 1
        else:
            break
    if j < len(words) and words[j] == "--":
        j += 1
    return words, j, words[j:]


def remote_wrap(remote: str, cmd: str) -> str | None:  # `cmd` run as the maxapp remote command `remote` runs: its words before the command word, then cmd quoted; None when remote is no maxapp remote command or cmd is one (#1617)
    if not is_remote_command(remote) or is_remote_command(cmd):
        return None
    try:
        words, j, _ = _remote_word(remote)
    except ValueError:  # an unbalanced quote
        return None
    for p in range(1, len(remote) + 1):  # the end of the text before the command word, kept as written (F-T3-5)
        if p < len(remote) and not remote[p - 1].isspace():
            continue
        try:
            if shlex.split(remote[:p]) == words[:j]:
                return remote[:p] + ("" if remote[p - 1].isspace() else " ") + shlex.quote(cmd)
        except ValueError:  # an open quote
            continue
    return None


def _word_offset(command: str, words: list[str], j: int, word: str) -> int | None:  # where the command word starts in the command text, None when it is not found
    for p in range(len(command) - 1, 0, -1):  # the start of the command word, scanned from the end
        if command[p - 1].isspace() is False or command[p].isspace():
            continue
        try:
            if shlex.split(command[p:]) != [word] or shlex.split(command[:p]) != words[:j]:
                continue
        except ValueError:
            continue
        return p
    return None


def remote_args(command: str, args: list[str]) -> tuple[str, str]:  # -- ARGS inside a maxapp remote command's one quoted word (as with_args places them in a local command), and a refusal text ("" when none) (#1413)
    if not args or not is_remote_command(command):
        return with_args(command, args), ""
    words, j, rest = _remote_word(command)
    text = shlex.join(args)

    def refuse(why: str) -> tuple[str, str]:
        return command, f"-- {text} cannot reach the {ship_tool.name()} remote command: {why}; give test-cmd.json the form {ship_tool.name()} remote [options] '<command>' so run_tests puts them inside it (#1413)"

    if not rest:
        return refuse(f"it has no command word, so {ship_tool.name()} runs the .{ship_tool.name()} ci command")
    if len(rest) > 1:
        return refuse(f"its command is {len(rest)} words, not one quoted word")
    word = rest[0]
    new_word = with_args(word, args)
    p = _word_offset(command, words, j, word)
    if p is None:
        return refuse("its command word cannot be rewritten in place")
    raw = command[p:].rstrip()  # the word as written
    tail = command[p + len(raw):]
    want = words[:j] + [new_word]

    def ok(new: str) -> bool:
        try:
            return shlex.split(new) == want
        except ValueError:
            return False

    if raw == f"'{word}'" or not ("$" in raw or "`" in raw):  # nothing for the local shell to expand: quote the whole new word
        new = command[:p] + shlex.quote(new_word) + tail
        return (new, "") if ok(new) else refuse("its command word cannot be rewritten in place")
    quote = raw[0] if len(raw) > 1 and raw[0] in "'\"" and raw[-1] == raw[0] else ""
    i = 0  # where with_args inserted: after the common prefix of the old and new word
    while i < len(word) and word[i] == new_word[i]:
        i += 1
    k = len(new_word) - len(word)
    ins = new_word[i:i + k] if new_word[i + k:] == word[i:] else None
    if ins is not None and new_word == word + ins:  # at the end: the written word stays, the args follow as an adjacent quoted piece
        new = command[:p] + raw + shlex.quote(ins) + tail
        if ok(new):
            return new, ""
    if ins is None or not quote or quote == '"' and ("$" in ins or "`" in ins):  # mid-word: only inside one quoted word, and a double-quoted one would expand them here
        return refuse("its command word cannot be rewritten in place")
    esc = ins.replace("'", "'\\''") if quote == "'" else ins.replace("\\", "\\\\").replace('"', '\\"')
    for at in range(len(raw) - 1, 0, -1):  # the insertion point inside the quotes, from the end
        new = command[:p] + raw[:at] + esc + raw[at:] + tail
        if ok(new):
            return new, ""
    return refuse("its command word cannot be rewritten in place")


def remote_env(command: str, env: dict[str, str]) -> tuple[str, str]:  # a maxapp remote command with env as a prefix of its one quoted remote word, and a refusal text ("" when none) (#1405)
    if not env or not is_remote_command(command):
        return command, ""
    words, j, rest = _remote_word(command)
    names = ", ".join(env)
    assigns = " ".join(f"{k}={shlex.quote(v)}" for k, v in env.items())

    def refuse(why: str) -> tuple[str, str]:
        return command, f"--env {names} cannot reach the {ship_tool.name()} remote command: {why}; give test-cmd.json the form {ship_tool.name()} remote [options] '<command>' so run_tests prefixes {assigns} to it, or run {ship_tool.name()} remote [options] '{assigns} <command>' yourself (#1405)"

    if not rest:
        return refuse(f"it has no command word, so {ship_tool.name()} runs the .{ship_tool.name()} ci command")
    if len(rest) > 1:
        return refuse(f"its command is {len(rest)} words, not one quoted word")
    word = rest[0]
    try:
        compound = "\n" in word or _has_shell_op(word) or not shlex.split(word) or shlex.split(word)[0] in REMOTE_RESERVED
    except ValueError:
        compound = True
    compound = compound or re.search(r"\$(?:\{[#!]?)?(?:" + "|".join(env) + r")(?![A-Za-z0-9_])", word) is not None  # a prefix is set after the word's own $K expands
    prefix =f"export {assigns}; " if compound else f"{assigns} "
    q = shlex.quote(prefix)
    p = _word_offset(command, words, j, word)
    if p is not None:
        new = command[:p] + q[:-1] + command[p + 1:] if command[p] == "'" else command[:p] + q + command[p:]
        try:
            ok = shlex.split(new) == words[:j] + [prefix + word]
        except ValueError:
            ok = False
        if ok:
            return new, ""
    return refuse("its command word cannot be rewritten in place")


def narrowed_remote(command: str, paths: list[str], tree: Path) -> str | None:  # the remote command with its pytest test paths replaced by paths; None when it cannot be rewritten safely
    if not is_remote_command(command) or "$" in command or "`" in command or _has_shell_op(command):
        return None
    words = shlex.split(command)
    if any(w.startswith("~") or any(c in w for c in "*?[{") for w in words):
        return None
    i = _remote_at(words) + 2
    while i < len(words) and words[i].startswith("-"):
        w = words[i]
        if "=" in w or w in REMOTE_FLAGS:
            i += 1
        elif w in REMOTE_VALUE_OPTS:
            i += 2
        else:
            return None
    head, rest = words[:i], words[i:]
    if not rest:
        return None
    single = len(rest) == 1
    if single:  # one shell string
        if _has_shell_op(rest[0]):
            return None
        try:
            inner = shlex.split(rest[0])
        except ValueError:
            return None
        if any(w.startswith("~") or any(c in w for c in "*?[{") for w in inner):
            return None
    else:
        inner = list(rest)
    start = next((k for k, w in enumerate(inner) if posixpath.basename(w) in ("pytest", "py.test")), -1)
    if start < 0:
        return None
    out, first, k = inner[:start + 1], -1, start + 1
    while k < len(inner):
        w = inner[k]
        if w.startswith("-"):
            out.append(w)
            if "=" not in w and w in PYTEST_VALUE_OPTS and k + 1 < len(inner):
                k += 1
                out.append(inner[k])
        else:  # a positional: it must exist in the tree
            if not (Path(tree) / w.partition("::")[0]).exists():
                return None
            if first < 0:
                first = len(out)
        k += 1
    if first < 0:
        out.extend(paths)
    else:
        out[first:first] = list(paths)
    tail = shlex.quote(shlex.join(out)) if single else shlex.join(out)
    lead = 0
    while lead < len(head) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", head[lead], re.S):  # leading NAME=value words
        lead += 1
    quoted = [h.partition("=")[0] + "=" + shlex.quote(h.partition("=")[2]) for h in head[:lead]]
    quoted += [shlex.quote(h) for h in head[lead:]]
    return " ".join(quoted) + " " + tail


def run_base_tests(a: argparse.Namespace, root: Path, tree: Path, paths: list[str]) -> int | tuple[list[str], dict[str, int], float, str, str]:  # the project's fast test command for paths, in the tree -> (skipped ids, counts, seconds, host, command), or an exit code after a message
    host = "local"
    spec: dict[str, Any] | None
    try:
        full: dict[str, Any] | None = testcmd.resolve(".", [])  # the full run's command
        if full and not full.get("python") and isinstance(full.get("command"), str) and is_remote_command(full["command"]):
            host = "remote"
            narrowed = narrowed_remote(full["command"], paths, tree)
            if narrowed:
                print(f"run_tests: --base-skips runs on the full run's host: {narrowed}", file=sys.stderr)
            else:
                print(f"run_tests: --base-skips: the remote test command cannot be narrowed to the skipped tests' files; it runs whole at the base: {full['command']}", file=sys.stderr)
            spec = {**full, "command": narrowed or full["command"]}
        else:
            spec = fast_spec(paths, quiet=True)
    except (testcmd.UnknownTestName, RunFolderError, ValueError, FileNotFoundError) as e:
        print(f"run_tests: --base-skips: {e}", file=sys.stderr)
        return 2
    ran = ""
    skipped: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        xml = Path(tmp) / "junit.xml"
        t0 = time.monotonic()
        try:
            if spec is None or spec["python"]:  # the built-in pytest runner
                cmd = testcmd.python_command(tree, [p for p in paths if (tree / p).is_file()], None, str(xml))
                ran = shlex.join(str(c) for c in cmd)
                r = run_captured(cmd, limit=a.limit, env=child_env(getattr(a, "cli_env", None)), cwd=str(tree))
            else:
                command = with_derived_data(spec["command"], tree)
                command, fetch_report = remote_junit(command, tree)  # a remote {junit} is an in-tree report fetched back (#1169)
                cli = getattr(a, "cli_env", None) or {}
                final, why = remote_env(root_superlite(command, root).replace("{junit}", str(xml)), cli)  # --env reaches a maxapp remote rerun, its values never path-rewritten (#1405)
                if why:
                    print(f"run_tests: --base-skips: {why}", file=sys.stderr)
                    return 2
                ran = remote_env(command, cli)[0]
                env = child_env({**{k: root_superlite(str(v), root, raw=True).replace("{junit}", str(xml)) for k, v in (spec.get("env") or {}).items()},
                                 **cli,
                                 "SUPERLITE_DERIVED_DATA_PATH": str(trees.derived_data_path(tree))})
                try:
                    r = run_captured(final, limit=a.limit, shell=True, env=env, cwd=str(tree))
                finally:  # the fetched report is read from the temp junit.xml, the tree copy goes
                    if fetch_report is not None and fetch_report.is_file():
                        xml.write_bytes(fetch_report.read_bytes())
                        fetch_report.unlink()
        except LimitHit as e:
            print(f"run_tests: --base-skips: the base run passed the {e.seconds:g} s limit", file=sys.stderr)
            return 2
        except pyrun.PytestUnavailable as e:
            print(f"run_tests: --base-skips: {e}", file=sys.stderr)
            return 2
        seconds = time.monotonic() - t0
        text = (r.stdout or "") + (r.stderr or "")
        counts: dict[str, Any] | None = None
        if xml.exists() and xml.stat().st_size:
            c, _failures, _files = merge_junit([xml])
            if c["passed"] + c["failed"] + c["skipped"]:
                counts, skipped = c, list[str](c["skipped_tests"])
        if counts is None:  # no JUnit: the runner's own output
            p = testcmd.parse_output(strip_ansi(text), r.returncode)
            if p["passed"] + p["failed"] + p["skipped"]:
                counts, skipped = p, list[str](p.get("skipped_names") or [])
        if counts is None:
            tail = " | ".join(text.strip().splitlines()[-3:]) or "no output"
            print(f"run_tests: --base-skips: base run gave no result (exit {r.returncode}): {tail}", file=sys.stderr)
            return 1
        return skipped, {k: counts[k] for k in ("passed", "failed", "skipped")}, seconds, host, ran


def record_run(a: argparse.Namespace) -> int:  # a full result the agent ran outside run_tests: reports only, closes no incidents
    for flag, val in (("--passed", a.passed), ("--command", a.command)):
        if val is None or val == "":
            print(f"run_tests: --record needs {flag}, or --task Tn to re-record the task's reference files", file=sys.stderr)
            return 2
    for flag, val in (("--passed", a.passed), ("--failed", a.failed), ("--skipped", a.skipped), ("--seconds", a.seconds)):
        if val < 0:
            print(f"run_tests: {flag} must be >= 0", file=sys.stderr)
            return 2
    scope = "external" if a.scope is None else a.scope
    if not re.fullmatch(r"\w+", scope) or scope in ("full", "fast"):
        print(f"run_tests: --scope must be one word other than full or fast (a recorded run never counts as the full run): {scope}", file=sys.stderr)
        return 2
    ct.append_ledger(a.ledger, f"- tests {scope} passed={a.passed} failed={a.failed} skipped={a.skipped} seconds={round(a.seconds, 1):g} recorded")  # before the summary (#1789)
    rec_rid = CURRENT_RUN_ID or new_run_id()
    write_summary(a.summary, "recorded", {"passed": a.passed, "failed": a.failed, "skipped": a.skipped, "skipped_tests": []}, [], a.seconds,
                  started=a.started, run_id=rec_rid, extra={"scope": scope, "recorded": a.command[:200]})
    clear_stale_pointer(a.summary, a.started, rec_rid, mode="recorded")  # an older background run must not shadow the recorded result
    print(f"{a.passed} {a.failed} {a.skipped} {a.seconds:.1f}")
    return 0


def remote_spec(command: str) -> dict[str, Any]:  # the spec of a --remote CMD (#1602): the project's language and env, never its setup or run folder
    base = project_spec(".")
    return {"language": base.get("language") or "unknown", "python": False, "command": command, "junit": "", "env": base.get("env") or {}, "setup": "",
            "source": "remote", "origin": "--remote", "isolate": False, "lock": True, "destinations": []}


def run_remote(a: argparse.Namespace) -> int:  # the run: --remote CMD (#1602)
    assert REMOTE_RUN is not None
    return run_other(a, remote_spec(REMOTE_RUN["command"]), [], "remote")


def finish_remote(a: argparse.Namespace, counts: Counts, failures: list[Failure], seconds: float, returncode: int) -> int:  # the summary and ledger line of a recorded --remote run: no incident, stamp or check (#1602)
    assert REMOTE_RUN is not None
    ct.append_ledger(a.ledger, f"- tests {REMOTE_RUN['scope']} passed={counts['passed']} failed={counts['failed']} skipped={counts['skipped']} seconds={round(seconds, 1):g} recorded")  # before the summary a --wait returns on (#1789)
    write_summary(a.summary, "recorded", counts, failures, seconds, started=getattr(a, "started", None))
    publish_summary(a)
    if not a.run_id:  # an older background run must not shadow the recorded result
        clear_stale_pointer(a.summary, getattr(a, "started", None), CURRENT_RUN_ID, mode="recorded")
    print(f"{counts['passed']} {counts['failed']} {counts['skipped']} {seconds:.1f}")
    return 1 if returncode or counts["failed"] else 0


FLEET_PREFIX = "SUPERLITE_FLEET_"  # a fleet pane (lead, worker) exports these; no test subprocess inherits them (#219)


HOST_VARS = ("SUPERLITE_STATE_DIR", "SUPERLITE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PROJECT_DIR", "SUPERLITE_PROJECT_DIR")  # the host run's state folder, session ids and project dirs; a test that spawns sl never reaches the host's .superlite (#1808)
TREE_STATE: list[str] = []  # the mutation tree's state folder while this run set one (else empty)


def child_env(extra: Mapping[str, str] | None = None) -> dict[str, str]:  # the test subprocess environment: os.environ without SUPERLITE_FLEET_* and HOST_VARS, a mutation tree's own SUPERLITE_STATE_DIR, then extra on top (test-cmd.json env wins)
    env = {k: v for k, v in os.environ.items() if not k.startswith(FLEET_PREFIX) and k not in HOST_VARS}
    if TREE_STATE:
        env["SUPERLITE_STATE_DIR"] = TREE_STATE[0]
    env.update(extra or {})
    return env


def root_superlite(s: str, root: str | Path, raw: bool = False) -> str:  # a tree has no .superlite/ (git-ignored): point its word-initial uses at the project root
    def at(m: re.Match[str]) -> str:  # raw root for env values and inside quotes, shell-quoted otherwise
        quoted = m.start() > 0 and s[m.start() - 1] in "\"'"
        return (str(root) if raw or quoted else shlex.quote(str(root))) + "/.superlite/"
    return re.sub(r"(?<![\w./~-])\.superlite/", at, s)


def chosen_destinations(a: argparse.Namespace, spec: dict[str, Any], label: str) -> list[str]:  # the destinations to run: --destination flags (`all` = every configured one), else all configured on a full run, the first on a fast run
    configured: list[str] = list(spec.get("destinations") or [])
    flags = list(getattr(a, "destination", None) or [])
    if flags:
        return [x for f in flags for x in (configured if f == "all" else [f])]
    return configured if label == "full" else configured[:1]


def built_platforms(root: str | Path, command: str, dests: list[str]) -> list[str]:  # the platforms a full run builds: destinations, else a maxapp test command (plain follows .maxapp test_full), else the command's own (#1076)
    if dests:
        return [p for p in dict.fromkeys(testcmd.destination_platform(d) for d in dests) if p]
    plats = suite_stamp.maxapp_platforms(command)
    if plats is None:
        return testcmd.command_platforms(command)
    if plats == ["macOS"]:
        try:
            if suite_stamp.test_full_ios(root) is not None:
                return ["macOS", "iOS"]
        except (subprocess.CalledProcessError, OSError, ValueError):
            pass
    return plats


def platform_warning_applies(spec: dict[str, Any], command: str, dests: list[str]) -> bool:  # whether the declared-platforms warning fits this full run: a Swift run, or a command that builds for Apple platforms (#1321)
    if spec.get("language") in (None, "", "unknown", "swift") or dests:  # a language the project names other than swift is no Apple build by itself
        return True
    return bool(XCODEBUILD.search(command) or testcmd.SWIFT_TEST_WORD.search(command) or suite_stamp.maxapp_test(command) or testcmd.is_remote_command(command))


def platform_warning(declared: list[str], built: list[str]) -> str:  # the warning text for declared platforms a full run did not build, else ""
    missing = [p for p in declared if p not in built]
    if not missing:
        return ""
    where = f"built for {', '.join(built)} only" if built else "built for no declared platform"
    return (f"Package.swift declares {', '.join(declared)}; this full run {where}; "
            'add "destinations" to .superlite/test-cmd.json, e.g. ["platform=macOS", "platform=iOS Simulator,name=iPhone 16"]')


def behind_main() -> tuple[int, str] | None:  # spawns: (commits, branch) when this linked worktree lacks commits of the main checkout's HEAD, else None
    try:
        main = testcmd._main_checkout_root(Path("."))
        if main is None:
            return None
        sha = subprocess.run(["git", "-C", str(main), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10)
        branch = subprocess.run(["git", "-C", str(main), "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True, timeout=10)
        count = subprocess.run(["git", "rev-list", "--count", f"HEAD..{sha.stdout.strip()}"], capture_output=True, text=True, timeout=10)
        if sha.returncode or branch.returncode or count.returncode or not sha.stdout.strip():  # a git error
            return None
        n = int(count.stdout.strip())
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return (n, branch.stdout.strip()) if n > 0 else None


class RunFolderError(ValueError):  # a test-cmd.json "cwd" the project cannot use
    pass


def run_folder(cfg: dict[str, Any] | None, command: str, base: str | Path) -> str:  # the folder (POSIX, relative to base) the project's command runs in, "" for none; ValueError with the usage text
    base = Path(base)
    if cfg is not None and "cwd" in cfg:
        v = cfg["cwd"]
        bad = f'test-cmd.json "cwd" must be a relative folder inside the project: {v}'
        if not isinstance(v, str) or not v.strip() or v.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", v):
            raise RunFolderError(bad)
        rel: str = posixpath.normpath(v.replace("\\", "/"))
        if rel == ".":  # the project root itself
            return ""
        if rel == ".." or rel.startswith("../"):
            raise RunFolderError(bad)
        folder = base / rel
        if not folder.is_dir():
            raise RunFolderError(f'test-cmd.json "cwd" folder not found: {v}')
        try:  # a link out of the project is outside it
            folder.resolve().relative_to(base.resolve())
        except ValueError:
            raise RunFolderError(bad) from None
        return rel
    return maxapp_folder(command, base)


def maxapp_folder(command: str, base: Path) -> str:  # .maxapp's package folder for a command whose xcodebuild segment names -scheme <package_scheme> (no -project, -workspace or cd)
    kv = testcmd.read_maxapp(base)
    package, scheme = kv.get("package"), kv.get("package_scheme")
    if not package or not scheme or not XCODEBUILD.search(command) or re.search(r"(?<![\w.-])cd(?=\s)", command):
        return ""
    for seg in re.split(r"&&|\|\||[;|\n]", command):
        if not XCODEBUILD.search(seg):
            continue
        try:
            words = shlex.split(seg)
        except ValueError:
            words = seg.split()
        if any(w in ("-project", "-workspace") for w in words):
            return ""
        named = any(w == "-scheme" and i + 1 < len(words) and words[i + 1] == scheme for i, w in enumerate(words))
        if named:
            rel: str = posixpath.normpath(package.replace("\\", "/"))
            return rel if rel != "." and not rel.startswith(("/", "..")) and (base / rel).is_dir() else ""
    return ""


def run_other(a: argparse.Namespace, spec: dict[str, Any], paths: list[str], label: str, cwd: str | Path | None = None, gate: Gate | None = None) -> int:  # one runner command (any language)
    """Run the resolved non-Python command: JUnit when the runner wrote one, else exit code plus output parsing."""
    if getattr(a, "passthrough", None):
        wrapped, why = remote_args(spec["command"], a.passthrough)  # -- ARGS go inside a maxapp remote command's one word (#1413)
        if why:
            return usage_error(a, label, why)
        if wrapped != spec["command"] and is_remote_command(wrapped):
            print(f"run_tests: -- ARGS go inside the {ship_tool.name()} remote command (#1413)", file=sys.stderr)
        spec = dict(spec)
        spec["command"] = wrapped
    with tempfile.TemporaryDirectory() as tmp:
        xml_path = Path(tmp) / "junit.xml"
        root = Path.cwd().resolve()  # main chdir'd to the project root
        try:  # a task's own `cmd=` runs where it runs today
            folder = "" if spec.get("source") in ("plan", "remote") else run_folder(testcmd.config_source(root)[0], spec["command"], Path(cwd) if cwd else root)
        except RunFolderError as err:
            return usage_error(a, label, str(err))
        workdir = str((Path(cwd) if cwd else root) / folder) if folder else cwd  # the run folder inside the tree or root
        if folder:
            kv = testcmd.read_maxapp(root)
            why = "test-cmd.json cwd" if (testcmd.config_source(root)[0] or {}).get("cwd") else f".{ship_tool.name()} package {kv.get('package')}"
            print(f"run_tests: runs in {folder} ({why})", file=sys.stderr)
        moved = bool(workdir) and Path(workdir).resolve() != root  # the command runs outside the project root: a tree or a run folder
        anchor = Path(cwd) if cwd else root  # the tree or the project root
        def placed(rel: str) -> str | None:  # the stored path of a reported relative path: <folder>/<rel> when the run folder has that file, else rel when the tree or root has it, else None
            if folder and (anchor / folder / rel).is_file():
                return posixpath.join(folder, rel)
            return rel if (anchor / rel).is_file() else None
        fnote = f" [run folder {folder}]" if folder else ""  # the log cwd is the tree or none: the folder the command ran in goes in the stop reason
        sub = lambda s: root_superlite(s, root) if moved else s  # noqa: E731
        sub = (lambda f: lambda s: f(s).replace("{junit}", str(xml_path)))(sub)  # noqa: E731
        subenv = lambda s: (root_superlite(s, root, raw=True) if moved else s).replace("{junit}", str(xml_path))  # noqa: E731 | env is never shell-parsed
        env = child_env({**{k: subenv(str(v)) for k, v in (spec.get("env") or {}).items()}, **(getattr(a, "cli_env", None) or {})})  # --env wins over the config | setup and command, no SUPERLITE_FLEET_* (#219)
        cj = None if spec["junit"] else command_junit(sub(spec["command"]))  # a report the command line itself names (#778)
        literal = Path(spec["junit"]) if spec["junit"] and "{junit}" not in spec["junit"] else Path(cj) if cj and cj != str(xml_path) else None  # a path the runner always writes
        alt = None  # the tree copy of a .superlite/ report, used when the root has none
        if literal and workdir and not literal.is_absolute():  # the runner writes it inside its run folder, .superlite/ at the root
            if literal.parts[:1] == (".superlite",):
                literal, alt = root / literal, (Path(workdir) / literal if moved else None)  # a runner config may write it relative to the run folder
            else:
                literal = Path(workdir) / literal
        for stale in (literal, alt):  # a stale report must not count
            if stale and stale.exists():
                stale.unlink()
        dests = chosen_destinations(a, spec, label)
        if dests and not XCODEBUILD.search(spec["command"]):
            print(f"run_tests: WARNING: destinations need an xcodebuild command; ran `{spec['command']}` once", file=sys.stderr)
            dests = []
        rcommand, fetch_report = remote_junit(spec["command"], Path(workdir) if workdir else root)  # a remote {junit} is an in-tree report fetched back (#1169)
        cli = getattr(a, "cli_env", None) or {}
        rcommand = sub(rcommand)  # before the --env prefix: a value is never path-rewritten
        prefixed, why = remote_env(rcommand, cli)  # --env reaches a maxapp remote command as a prefix (#1405)
        if why:
            return usage_error(a, label, why)
        if prefixed != rcommand:
            print(f"run_tests: --env {', '.join(cli)} goes into the {ship_tool.name()} remote command as a prefix (#1405)", file=sys.stderr)
        runs = [(d, testcmd.with_destination(prefixed, d) or prefixed) for d in dests] or [(None, prefixed)]
        gui = gui_session.preflight([c for _, c in runs]) if spec.get("lock") is not False else None  # a macOS xcodebuild test outside the desktop session (#561)
        if gui:
            return usage_error(a, label, gui)
        extra_env, said = {}, set()  # a `uv run --no-project` command with no environment runs in the project's (#1120)
        for i, (d, c) in enumerate(runs):
            c, add, uv_note = pyrun.uv_project_env(c, anchor, workdir or root, env)
            runs[i] = (d, c)
            extra_env.update(add)
            if uv_note and uv_note not in said:  # once per note
                said.add(uv_note)
                print(f"run_tests: {uv_note}", file=sys.stderr)
        env = {**env, **extra_env}
        marker = setup_marker(cwd)  # setup runs once per run directory (per tree)
        if spec["setup"] and not marker.exists():
            (gate.run if gate else run_captured)(sub(spec["setup"]), limit=a.limit, shell=True, env=env, cwd=workdir)
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text("ok\n", encoding="utf-8")
        global WARNING
        if label == "full" and platform_warning_applies(spec, spec["command"], dests):  # a full run names the declared platforms it did not build (#598)
            declared = testcmd.declared_platforms(root)
            built = built_platforms(root, spec["command"], dests)
            plat = platform_warning(declared, built)
            if plat:
                WARNING = f"{WARNING}; {plat}" if WARNING else plat
                print(f"run_tests: WARNING: {plat}", file=sys.stderr)
        t0, w0 = time.monotonic(), gate.waited if gate else 0.0
        a.worktree_run = bool(getattr(a, "worktree_run", False) or getattr(a, "worktree_caller", False))  # the command starts now: a limit kill or stop from here on tested the run root (#1372)
        try:
            results = []
            for d, c in runs:  # one run per destination, in order
                try:
                    results.append((d, (gate.run if gate else run_captured)(c, limit=a.limit, shell=True, env=env, cwd=workdir)))
                except LimitHit as hit:
                    hit.waiting = hit.waiting and not results  # an earlier destination ran: this is a red limit, not "no test ran"
                    raise
        finally:  # the fetched report is read from the temp junit.xml, the tree copy goes
            if fetch_report is not None and fetch_report.is_file():
                xml_path.write_bytes(fetch_report.read_bytes())
                fetch_report.unlink()
        seconds = time.monotonic() - t0 - ((gate.waited - w0) if gate else 0.0)  # the admission wait is not test time
        global WORKTREE
        WORKTREE = WORKTREE or bool(getattr(a, "worktree_run", False))  # the command returned: the run root was tested (#1372)
        texts = [(d, (x.stdout or "") + (x.stderr or "")) for d, x in results]
        text = "".join(f"run_tests: destination {d}\n{t}" if d else t for d, t in texts)
        rc0 = next((x.returncode for _, x in results if x.returncode), 0)  # the first non-zero exit
        r = subprocess.CompletedProcess(runs[0][1], rc0, text, "")
        save_output(a, " ; ".join(c for _, c in runs), r.returncode, text)
        global BUNDLES
        BUNDLES = result_bundles([c for _, c in runs], strip_ansi(text), workdir or str(root))
        for b in outside_bundles(BUNDLES, TESTED["path"], spec["command"]) if TESTED else []:  # a tree run read results from outside its tree
            assert TESTED is not None  # the loop runs only for a tested tree
            note = f"result bundle {b} is outside the tree {TESTED['tree']}: it may hold another build's results"
            WARNING = f"{WARNING}; {note}" if WARNING else note
            print(f"run_tests: WARNING: {note}", file=sys.stderr)
        if alt and literal is not None and not literal.exists():  # alt is set only with a literal
            literal = alt
        reports = [] if len(results) > 1 else junit_reports(xml_path, literal)  # the main report plus sidecars; several destinations are read from their output
        report = None
        counts: Counts = {}  # set by merge_junit or the output parse below
        failures: list[Failure] = []
        files: FileCounts = {}
        covered: list[str] | bool | None = None
        if reports:
            counts, failures, files = merge_junit(reports)
            if folder:  # a `file` attribute is relative to the run folder: store it root-relative
                moved_to = {f: (placed(f) or f) for f in files}
                failures = [(moved_to.get(f, f), ln, c) for f, ln, c in failures]
                files = {moved_to[f]: v for f, v in files.items()}
            if sum(counts[k] for k in ("passed", "failed", "skipped")):  # nothing parseable: fall back to the exit code
                report = reports
        if report is None:  # no JUnit: exit code plus the last 40 lines, failing names best effort
            if len(results) > 1:  # one parse per destination, merged (#598)
                p = testcmd.merge_parsed([(d, testcmd.parse_output(strip_ansi(t), x.returncode)) for (d, t), (_, x) in zip(texts, results)])
            else:
                p = testcmd.parse_output(strip_ansi(text), r.returncode)
            if p.get("log_lines"):  # xcsift console log lines under errors[]: a warning, not a failure (#1091)
                note = f"xcsift listed {p['log_lines']} console log line(s) under errors[], not counted as failures: {p['log_line'][:120]}"
                WARNING = f"{WARNING}; {note}" if WARNING else note
                print(f"run_tests: WARNING: {note}", file=sys.stderr)
            counts = {"passed": p["passed"], "failed": p["failed"], "skipped": p["skipped"], "skipped_tests": list(p.get("skipped_names") or [])}
            last = next((ln for ln in reversed(p["tail"]) if ln.strip()), "no output")
            files = {}
            reasons = p.get("reasons", {})  # pytest ids with their message and line (B119)
            failures = []
            for n in p["names"]:  # a pytest id whose file exists is placed there, else it stays unlocated
                msg, line = reasons[n] if n in reasons else (None, 0)
                path, _, rest = n.partition("::")
                at = placed(path) if n in reasons and path else None  # the run folder first, then the tree or root
                if at:
                    failures.append((at, line, f"{rest}: {msg or 'failed'}" if rest else msg or "failed"))
                    files.setdefault(at, [0, 0])[1] += 1
                else:
                    failures.append(("-", 0, f"{n}: {msg or 'failed'}" if n in reasons else f"{n}: failed"))
            if p.get("format") == "xcsift":  # xcsift JSON: failures at their file, no xcodebuild lines to scan
                base = (Path(cwd) if cwd else root).resolve()  # a relative or symlinked tree still prefixes its sites
                failures = []
                def rel_at(sf: str | None) -> tuple[Path | None, str | None]:  # (path relative to the tree as given or None, stored path or None) of a reported file
                    sp = Path(sf) if sf else None
                    rel = None
                    if sp is not None and sp.is_absolute():
                        for cand in (sp, sp.resolve()):  # the path as given, then through symlinks
                            try:
                                rel = cand.relative_to(base)
                                break
                            except ValueError:
                                rel = None
                    elif sp is not None:
                        rel = sp
                    return rel, (placed(rel.as_posix()) if rel is not None else None)
                for sf, sline, ctx in p["sites"]:
                    at = rel_at(sf)[1]
                    if at:
                        failures.append((at, sline, ctx))
                        files.setdefault(at, [0, 0])[1] += 1
                    else:
                        failures.append(("-", 0, ctx))
                lead = []  # the build errors lead, at most 3 and a count of the rest
                for ent in (p.get("errors") or [])[:3]:
                    m = re.match(r"^(.*?):(\d+): (.*)$", ent, re.S)  # `<file>:<line>: <message>`; a message alone has no file
                    if not m:
                        lead.append(("-", 0, f"build error: {ent}"[:200]))
                        continue
                    rel, at = rel_at(m.group(1))
                    shown = rel.as_posix() if rel is not None else m.group(1)
                    lead.append((at or "-", int(m.group(2)) if at else 0, f"build error: {shown}:{m.group(2)}: {m.group(3)}"[:200]))
                    if at:
                        files.setdefault(at, [0, 0])[1] += 1
                if len(p.get("errors") or []) > 3:
                    lead.append(("-", 0, f"build error: (+{len(p['errors']) - 3} more)"))
                failures = lead + failures
                if p["failed"] and not failures:
                    failures.append(("-", 0, f"build error: {p['error']}"[:160] if p["error"] else "xcsift summary: status failed"))
            elif XCODE_OUT.search(text) or spec.get("language") == "swift":  # xcodebuild output: failures with file and line (#499)
                sites = failure_sites.failures(strip_ansi(text), str(anchor / folder if folder else anchor), [posixpath.relpath(x, folder) if folder and x.startswith(folder + "/") else x for x in paths], p["names"])  # sites are read in the run folder
                if sites and folder:  # store them root-relative
                    sites = [(posixpath.join(folder, f) if f != "-" else f, ln, c) for f, ln, c in sites]
                if sites:
                    failures = sites
                    for f, _line, _ctx in sites:  # a located file counts its failed tests
                        if f != "-":
                            files.setdefault(f, [0, 0])[1] += 1
            covered = None
            if p["counted"]:  # a counted run (it compiled; an XCTest failure line is no build error) covers its files: a full run all, a fast run the Swift files it was limited to (#499)
                covered = True if label == "full" else [f.replace("\\", "/") for f in paths if f.replace("\\", "/").endswith(".swift")] if label == "fast" else None
            if r.returncode and gui_session.runner_unreachable(strip_ansi(text)):  # xcodebuild could not reach its test runner: no result, not a red test (#561)
                reason = gui_session.unreachable_reason(gui_session.session_kind() if spec.get("lock") is not False else None)
                return no_result(a, label, reason, seconds, record={"reason": reason + fnote, "command": sub(spec["command"]), "rc": r.returncode, "lines": [*p["tail"]], "tree": cwd, "kind": "test runner unreachable"})
            sig = signal_name(r.returncode) if r.returncode and not (p["counted"] or p["passed"] or p["skipped"] or p["names"]) else None  # a kill with no result at all
            if sig:  # the test processes were killed from outside: no result, not a failing test (#548)
                reason = killed_reason(sig, r.returncode)
                return no_result(a, label, reason, seconds, record={"reason": reason + fnote, "command": sub(spec["command"]), "rc": r.returncode, "lines": [*p["tail"]], "tree": cwd, "sig": sig, "kind": f"killed by {sig}"})
            if r.returncode in (126, 127) and not (p["counted"] or p["names"]):  # the shell could not start the command: no result, not a failing test
                reason = f"test command could not run (exit {r.returncode}: {'not executable' if r.returncode == 126 else 'command not found'}): {last}"[:300]
                return no_result(a, label, reason, seconds, record={"reason": reason + fnote, "command": sub(spec["command"]), "rc": r.returncode, "lines": [*p["tail"]], "tree": cwd,
                                         "kind": "not executable" if r.returncode == 126 else "command not found"})
            if r.returncode == 4 and is_pytest_command(spec["command"]) and not p["counted"]:  # pytest's usage error: a usage error, not a no-result stop (#1173)
                return usage_error(a, label, pytest_usage_reason(text, workdir or root))
            if REMOTE_RUN and (not p["counted"] or p["passed"] + p["skipped"] + p["failed"] - bool(p.get("synthesized")) <= 0):  # a --remote run with no observed count or a zero observed total (the parser's stand-in failure is no observation) records nothing, not even a failure (#1602, F-T3-6)
                if REMOTE_RUN["verdict"] == "exit" and (not p["counted"] or (p.get("synthesized") and p["passed"] + p["skipped"] + p["failed"] <= 1)):  # --run: a run that printed no count (or only the parser's stand-in failure) takes its exit code as the one test; an observed zero total stops below (#1787)
                    ok = not r.returncode
                    return finish_remote(a, {"passed": int(ok), "failed": int(not ok), "skipped": 0, "skipped_tests": []}, [] if ok else [("-", 0, f"adhoc: exit {r.returncode} from `{spec['command'][:200]}`")], seconds, r.returncode)
                reason = f"no tests ran: exit {r.returncode} from `{spec['command']}` with no test count"[:300]
                return no_result(a, label, reason, seconds, 1, started=getattr(a, "started", None))
            if len(results) > 1:  # each red destination is named (#598)
                failures += [("-", 0, f"destination {d}: exit {x.returncode}") for d, x in results if x.returncode]
            elif dests and r.returncode:
                failures += [("-", 0, f"destination {dests[0]}: exit {r.returncode}")]
            if is_pytest_command(spec["command"]):
                gate_exit_red(a, r.returncode, counts, failures, text)
            named = len(failures)
            if r.returncode and not failures and counts["failed"]:  # counted but unnamed failures: name the command
                failures.append(("-", 0, exit_cause(r.returncode, text, spec["command"])))
            if exit_red(r.returncode, counts, failures, text, spec["command"], bool(p.get("synthesized"))) and named:  # also marks a run cut off after its failures, or with no failed test (#1491)
                failures.pop()  # a named cause stands alone
            if r.returncode and p["error"] and not p.get("errors") and ("-", 0, f"build error: {p['error']}"[:160]) not in failures:  # a compile error leads the failures, once (the xcsift branch may have added it)
                failures.insert(0, ("-", 0, f"build error: {p['error']}"[:160]))
            tail_set = {x.strip() for x in p["tail"]}
            kept = [x for x in (p["error"] if r.returncode else "", p["marker"]) if x and x not in tail_set]  # the error and marker may sit above the last 40 lines
            atomic_write(Path(a.summary).with_name("test-output.log"), "\n".join([*kept, *p["tail"]]) + "\n")
            if not r.returncode and spec.get("source") == "plan" and not p["counted"]:  # a green cmd with no readable count is one passed test
                counts["passed"] = 1
            scheme = re.search(r"^.*(?:does not contain a scheme named|does not contain an Xcode project, workspace or package).*$", strip_ansi(text), re.M)
            if r.returncode and scheme and XCODEBUILD.search(spec["command"]) and not (p["counted"] or p["names"] or p["passed"]):  # xcodebuild found no scheme or package: a stop, not red tests
                where = folder or ("the tree root" if cwd else "the project root")
                pkg = testcmd.read_maxapp(root).get("package")
                reason = f'no tests ran: xcodebuild found no scheme or package in {where}: {scheme.group(0).strip()[:110]}; set test-cmd.json "cwd" to the folder that holds it' + (f" (.{ship_tool.name()} package: {pkg})" if pkg else "")
                return no_result(a, label, reason, seconds, 1, record={"reason": reason, "command": sub(spec["command"]), "rc": r.returncode, "lines": [*kept, *p["tail"]], "tree": cwd, "kind": "scheme not found"})
            red_empty = bool(r.returncode and p["empty"] and not (p["counted"] or p["names"] or p["error"]))  # a red exit whose runner says no test matched (#597)
            if red_empty or (not r.returncode and not (p["passed"] or counts["passed"] or p["failed"] or p["skipped"] or p["names"])):  # the runner counted zero tests: a stop, not a pass (#240)
                runner = f"; runner: {p['empty']}"[:120] if p["empty"] else ""  # the runner's own "no tests" line
                kind, cause, cause_lines = testcmd.no_count_cause(r.returncode, p, text)  # why no count: filter, build, unreadable or fallback (#1591)
                reason = f"no tests ran: exit {r.returncode} from `{spec['command']}` with no test count; {cause}" + (f"; log: {' | '.join(cause_lines)}" if cause_lines else "")
                reason = reason[:400 - len(runner)] + runner
                return no_result(a, label, reason, seconds, 1, record={"reason": reason + fnote, "command": sub(spec["command"]), "rc": r.returncode, "lines": [*kept, *p["tail"]], "tree": cwd,
                                         "kind": kind + (f" (runner: {p['empty'][:80]})" if p["empty"] else "")})
        elif is_pytest_command(spec["command"]):  # a JUnit-writing pytest command: a pass-through gate that fails pytest is red here too (F-T1-3)
            gate_exit_red(a, r.returncode, counts, failures, text)
        if report is not None:  # a JUnit report with no failed test over a nonzero exit (#1491)
            exit_red(r.returncode, counts, failures, text, spec["command"])
    if label == "full" and spec.get("lock") is False and r.returncode:  # a red remote run in a worktree behind the main checkout may only lack its fix (#638)
        behind = behind_main()
        if behind:
            hint = f"this worktree lacks {behind[0]} commit{'s' if behind[0] != 1 else ''} of {behind[1]}; run `git merge {behind[1]}` before trusting this red run"
            WARNING = f"{WARNING}; {hint}" if WARNING else hint
            print(f"run_tests: WARNING: {hint}", file=sys.stderr)
    if check_due(a, spec, label):  # the tests reached a verdict: the project check runs too (#1299)
        run_check(a, spec, workdir, env, gate, counts, failures)
    if REMOTE_RUN:  # recorded as a recorded run: no incident, stamp, check or suite time (#1602)
        return finish_remote(a, counts, failures, seconds, r.returncode)
    return finish_run(a, label, counts, failures, files, seconds, r.returncode, covered=covered if report is None else None)


# the Swift -only-testing mapping lives in testcmd.py: one by-target-membership mapping for every caller (#431)
swift_test_targets = testcmd.swift_test_targets
owning_test_target = testcmd.owning_test_target
xcode_only_testing = testcmd.xcode_only_testing


def folder_paths(cfg: dict[str, Any] | None, template: str, paths: list[str], defaults: bool = False) -> list[str]:  # the {files} of a command template, relative to the folder the command runs in; defaults: the pytest default paths when none are given. The one place a path list meets the run folder
    if "{files}" not in template:
        return paths
    folder = run_folder(cfg, template, Path.cwd())  # ValueError: the usage text
    if paths:
        return [posixpath.relpath(p, folder) for p in paths] if folder else paths
    return list[str](testcmd.python_full_args(Path(folder) if folder else Path("."))) if defaults else paths  # the folder's own config and tests, not the root's


def fast_spec(paths: list[str], quiet: bool = False) -> dict[str, Any] | None:  # testcmd.resolve plus its notes under a `run_tests:` prefix
    cfg = testcmd.config_source(Path("."))[0]
    tpl = [cfg.get(k) for k in ("test_file", "test")] if cfg else []
    own = next((t for t in tpl if isinstance(t, str) and t), "")  # the template resolve picks: test_file, else test
    if paths and "{names}" not in own and "{only_testing}" not in own:  # {files} are relative to the run folder
        paths = folder_paths(cfg, own, paths)  # ValueError: the usage text
    if not paths or not any(isinstance(t, str) and "{only_testing}" in t for t in tpl):
        return testcmd.resolve(".", paths)
    notes: list[str] = []
    spec = testcmd.resolve(".", paths, notes=notes)
    if not quiet:
        for n in notes:
            print(f"run_tests: {n}", file=sys.stderr)
    return spec


def marker_spec(spec: dict[str, Any], paths: list[str], marker: str) -> tuple[dict[str, Any], str] | None:  # (spec, note) running `-m MARKER` for a test command that is not pytest: the config's test_file, else the local pytest runner; None for neither
    cfg = testcmd.config_source(Path("."))[0]
    template = cfg.get("test_file") if cfg else None
    if isinstance(template, str) and template:
        files = " ".join(shlex.quote(x) for x in folder_paths(cfg, template, paths, defaults=True))  # {files} are relative to the run folder, as in fast_spec
        marked = with_marker(template.replace("{files}", files), marker)
        if marked is not None:
            return {**spec, "command": marked}, f"run_tests: -m runs the test_file command `{marked}`, not the remote test command"
    language = (cfg or {}).get("language") or (testcmd.detect(Path(".")) or {}).get("language")
    if language != "python":
        return None
    local = {"language": "python", "python": True, "command": None, "junit": "", "env": spec.get("env") or {}, "setup": "", "source": spec.get("source"), "origin": spec.get("origin"), "isolate": False, "lock": True, "destinations": []}
    return local, "run_tests: -m runs the local pytest runner, not the remote test command"


def with_marker(command: str, marker: str) -> str | None:  # the pytest command plus `-m MARKER` (shell-quoted), None when the command is not pytest
    try:
        lex = shlex.shlex(command, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        words = list(lex)
    except ValueError:
        return None
    names = [Path(w.replace("\\", "/")).name for w in words]
    hits = [i for i, n in enumerate(names) if n in ("pytest", "py.test")]  # `python -m pytest` has the word pytest too
    if not hits:
        return None
    if any(w and all(c in "();<>|&" for c in w) for w in words[hits[0] + 1:]):  # a shell operator or redirect after pytest: the marker would reach another program
        return None
    return f"{command} -m {shlex.quote(marker)}"


def addopts_text(root: str | Path, name: str) -> tuple[bool, list[str]]:  # the addopts of one pytest config file as argv words: (file owns the pytest config, words)
    path = Path(root) / name
    if not path.is_file():
        return False, []
    try:
        text = path.read_text(encoding="utf-8")
        if name == "pyproject.toml":
            if sys.version_info < (3, 11):  # no tomllib before 3.11: the ImportError below keeps the unreadable-config path
                raise ImportError("no tomllib before Python 3.11")
            import tomllib
            tbl = tomllib.loads(text).get("tool", {}).get("pytest", {}).get("ini_options")
            if not isinstance(tbl, dict):
                return False, []
            val = tbl.get("addopts", "")
        else:
            cp = configparser.ConfigParser(interpolation=None, strict=False)
            cp.read_string(text)
            section = "tool:pytest" if name == "setup.cfg" else "pytest"
            if not cp.has_section(section):  # an existing pytest.ini wins even without a section
                return name == "pytest.ini", []
            val = cp.get(section, "addopts", fallback="")
        return True, [str(x) for x in val] if isinstance(val, list) else shlex.split(str(val))
    except (OSError, ValueError, ImportError, AttributeError, TypeError, configparser.Error):  # an unreadable config still owns the settings
        return True, []


def addopts_marker(root: str | Path) -> tuple[str, str] | None:  # (marker expression, config file name) of the `-m` in the project's pytest addopts, else None
    for name in ("pytest.ini", "pyproject.toml", "tox.ini", "setup.cfg"):  # pytest's own precedence
        found, words = addopts_text(root, name)
        if not found:
            continue
        expr = None
        for i, w in enumerate(words):  # the last -m wins
            if w == "-m" and i + 1 < len(words):
                expr = words[i + 1]
            elif w.startswith("-m") and len(w) > 2 and not w.startswith("--"):
                expr = w[2:]
        return (expr, name) if expr else None
    return None


def file_markers(path: str | Path) -> set[str]:  # the `<x>.mark.X` and `mark.X` names a test file uses (decorators, pytestmark); empty when unreadable or unparsable
    try:
        tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError):
        return set()
    found = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Attribute) and ((isinstance(n.value, ast.Attribute) and n.value.attr == "mark")
                                             or (isinstance(n.value, ast.Name) and n.value.id == "mark")):  # `<x>.mark.NAME` and a bare `mark.NAME`
            found.add(n.attr)
    return found


def honoured_marker(paths: Iterable[str], root: str | Path = ".") -> tuple[str, str] | None:  # (-m expression, notice) for test files marked with a marker the addopts `-m` deselects, else None
    found = addopts_marker(root)
    if not found:
        return None
    expr, cfg = found
    negated = list(dict.fromkeys(re.findall(r"\bnot\s+(\w+)", expr)))  # EXPR's order
    used: set[str] = set()
    first: tuple[str, set[str]] | None = None
    for p in paths:
        f = p.split("::")[0]
        full = Path(root) / f
        if not f.endswith(".py") or not full.is_file():
            continue
        hit = set(file_markers(full)) & set(negated)
        if hit:
            used |= hit
            first = first or (f, hit)
    if not used:
        return None
    assert first is not None  # used is non-empty only after first is set
    names = [m for m in negated if m in used]
    new = " or ".join([*names, f"({expr})"])
    shown = ", ".join(m for m in negated if m in first[1])
    return new, f"run_tests: {first[0]} is marked {shown}, which addopts -m '{expr}' in {cfg} deselects; running with -m '{new}'"


def nothing_collected(output: str, paths: list[str], marker: str | None, root: str | Path) -> str:  # why a pytest run (exit 5) collected nothing
    m = re.search(r"(\d+) deselected", output)
    if m:
        n = m.group(1)
        if marker:
            return f"all {n} collected tests deselected by -m '{marker}'"
        found = addopts_marker(root)
        if found:
            return f"all {n} collected tests deselected by addopts -m '{found[0]}' in {found[1]}; pass run_tests -m EXPR to select them"
        return f"all {n} collected tests deselected by a -m or -k filter"
    if paths:
        return "no tests found in " + ", ".join(paths)
    return "no tests found (check testpaths and python_files in the pytest config)"


def expand_fast_paths(paths: Iterable[str]) -> list[str]:  # source paths -> related tests plus the tests that import them (#1589); test paths kept
    """--fast accepts source or test paths; a source path maps via testcmd.resolve_related and testcmd.importers."""
    given = [p.replace("\\", "/") for p in paths]  # the spellings as passed, kept for the pass-through
    here = Path.cwd().resolve()
    def key(p: str) -> str:  # the project-relative spelling: ./a/b and an absolute path inside the project equal a/b (F-T3-7)
        for cand in (Path(p), Path(p).resolve()) if Path(p).is_absolute() else ():  # as given, then through symlinks
            try:
                return posixpath.normpath(cand.relative_to(here).as_posix())
            except ValueError:
                continue
        return posixpath.normpath(p)
    rels = [key(p) for p in given]
    spec = testcmd.resolve(".")
    py = spec is None or bool(spec["python"])  # .py maps only for a Python runner
    listed: set[str] | None = None  # the collected test files, read once and only when a path sits under a test folder
    sources: dict[str, bool] = {}  # source path -> the old related mapping applies
    for rel in rels:
        if not Path(rel).is_file():  # dirs and missing paths pass through
            continue
        if testcmd.is_test_path(rel):  # a test folder's support module is a source, a collected test file is not
            if listed is None:
                listed = set(testcmd.test_files("."))
            if rel in listed:
                continue
            sources[rel] = False
        else:
            sources[rel] = (rel.endswith(".py") and py) or testcmd.has_related(".")
    found = testcmd.importers(".", list(sources)) if sources else {}  # one pass for every source path
    out: list[str] = []
    for rel, orig in zip(rels, given):
        if rel not in sources:
            out.append(orig)
            continue
        related: list[str] = []
        missing: FileNotFoundError | None = None
        if sources[rel]:
            try:
                related = testcmd.resolve_related(".", rel)
            except FileNotFoundError as e:
                missing = e
        imp = found.get(rel, [])
        if imp:
            shown = ", ".join(imp[:3]) + (f" (+{len(imp) - 3} more)" if len(imp) > 3 else "")
            print(f"run_tests: --fast {rel}: runs {len(imp)} test file(s) that import it: {shown}", file=sys.stderr)
        elif missing is not None and not related:
            raise missing
        out.extend(dict.fromkeys([*related, *imp]) or [orig])  # nothing found: the path passes through as given
    return out


def stable_plan() -> str | None:  # the plan path `plan_tools lint --stable` recorded, else None
    try:
        data: dict[str, Any] = json.loads((state.default_dir() / "stable.json").read_text(encoding="utf-8"))
        return data.get("plan") or None  # ty: ignore[unsound-return]  # raw JSON value on purpose: a non-string plan must fail in task_plan as at base (#1360)
    except (OSError, ValueError, AttributeError):
        return None


def task_plan(a: argparse.Namespace) -> tuple[str | None, str]:  # (plan path or None, the `tried` text): --plan a file, --plan a folder (its run's plan), else stable.json's plan, else the default
    given: str | None = a.plan
    if given:
        if Path(given).is_dir():
            from superlite.core.plan import run_plan  # noqa: PLC0415 | lazy
            found = run_plan(Path(given))
            return (str(found) if found else None), given
        return (given if Path(given).is_file() else None), given
    sp = stable_plan()
    plan: str | None = next((p for p in (sp, nt.DEFAULT_PLAN) if p and Path(p).is_file()), None)
    return plan, ", ".join(x for x in (sp and f"{sp} (.superlite/stable.json)", nt.DEFAULT_PLAN) if x)


def mutation_plan(project: str | Path) -> str | None:  # the plan a mutation tree reads: the project's stable.json plan, else <project>/.superlite/plan.md, else None (#1387)
    try:
        named = json.loads((Path(project) / ".superlite" / "stable.json").read_text(encoding="utf-8")).get("plan")
    except (OSError, ValueError, AttributeError):
        named = None
    return next((str(p) for p in (named and str(Path(project) / named), Path(project) / nt.DEFAULT_PLAN) if p and Path(p).is_file()), None)


def mutation_task(plan: str, paths: list[str]) -> str | None:  # the one task that owns every path and has a `cmd=`, else None (#1387)
    try:  # an unreadable plan picks no task
        info = nt.parse_plan(plan)
    except Exception:
        return None
    owners = [t for t in info if paths and all(nt.owns_match(p, info[t]["owns"]) for p in paths)]
    if len(owners) != 1 or not testcmd.task_command(nt._field(info[owners[0]]["body"], "Tests")):
        return None
    return owners[0]


def task_note(a: argparse.Namespace, text: str, quiet: bool = False) -> None:  # the one stderr line for a --task run that got no cmd= lookup; it joins the summary warning
    global WARNING
    note = f"--task {a.task}: {text}; ran the project's test command, not a **Tests:** cmd="
    if quiet:  # the background parent only looks; the child says it once, in its log
        return
    print(f"run_tests: {note}", file=sys.stderr)
    WARNING = f"{WARNING}; {note}" if WARNING else note


def project_spec(root: str | Path = ".") -> dict[str, Any]:  # the project's resolved test config, {} when none or unreadable
    try:
        return testcmd.resolve(root, ()) or {}
    except Exception:
        return {}


def setup_marker(cwd: str | Path | None = None) -> Path:  # the once-per-run-directory setup marker: the tree's own, else the state dir's
    return Path(cwd) / ".superlite-setup.done" if cwd else state.default_dir() / "setup.done"


def task_cmd_spec(a: argparse.Namespace, quiet: bool = False) -> dict[str, Any] | None:  # the spec of the `cmd=` in --task's plan **Tests:** field, else None; quiet: no stderr note
    if not getattr(a, "task", None):
        return None
    plan, tried = task_plan(a)
    if not plan or not Path(plan).is_file():
        task_note(a, f"no plan found (tried {tried})", quiet)
        return None
    try:
        info = nt.parse_plan(plan)
    except Exception:  # an unreadable plan is the old path's usage error, not ours
        return None
    if a.task not in info:
        task_note(a, f"not in {plan}", quiet)
        return None
    cmd = testcmd.task_command(nt._field(info[a.task]["body"], "Tests"))
    if not cmd:
        return None
    base = project_spec(".")
    conf = testcmd.config_source(Path("."))[0] or {}
    fast_cmd = conf.get("test_file") or conf.get("test")  # the project's fast command (#1617)
    bare = cmd  # the cmd= before the remote wrapper: --fast paths are compared with it (F-T3-8)
    wrapped = remote_wrap(fast_cmd, cmd) if isinstance(fast_cmd, str) else None
    if wrapped:
        if not quiet:
            print(f"run_tests: {a.task}'s **Tests:** cmd= runs through {ship_tool.name()} remote, as the project's fast command does: {wrapped}", file=sys.stderr)
        cmd = wrapped
    return {"language": "task", "python": False, "command": cmd, "junit": "", "env": base.get("env") or {}, "setup": base.get("setup") or "",
            "source": "plan", "origin": f"{plan}: {a.task} **Tests:** cmd=", "isolate": bool(base.get("isolate")), "bare": bare}


def affected_files(a: argparse.Namespace) -> tuple[str | None, list[str]]:  # two spawns: (base or None, changed files) for --affected; raises ValueError with the usage-error text
    if a.files:  # --files replaces git
        root = os.getcwd()
        rel = lambda p: os.path.relpath(p, root).replace(os.sep, "/") if os.path.isabs(p) and os.path.commonpath([root, p]) == root and p != root else p  # an absolute path under the root becomes root-relative
        return None, [rel(p) for chunk in a.files for p in split_fast(chunk)]
    base: str | None = a.base
    if not base and a.task:  # the run's start, so a re-run after the task's checkpoint still sees its change
        from superlite.gitops import autocommit  # noqa: E402  # lazy: only --affected --task needs it
        st = autocommit.load_state()
        base = autocommit.base_of(st) if isinstance(st, dict) else None
    base = base or trees.base_commit(".")
    try:
        listed = trees.split_z(trees.git(".", "diff", "--name-only", "--relative", "--no-renames", "-z", base)) + trees.split_z(trees.git(".", "ls-files", "-o", "--exclude-standard", "-z"))
    except RuntimeError as e:
        why = str(e).split("failed: ", 1)[-1].strip().splitlines()
        raise ValueError(f"--affected: cannot diff against {base}: {why[0] if why else 'git failed'}")
    keep = (".superlite/test-cmd.json", ".superlite/test-map.json")
    changed: list[str] = list(dict.fromkeys(p for p in listed if not p.startswith(".superlite/") or p in keep))
    if a.task:  # only the task's own files, the owns the --task tree code uses (also-claims included)
        plan, tried = task_plan(a)
        if not plan or not Path(plan).is_file():
            raise ValueError(f"--task {a.task} needs its plan: pass --plan PLAN (tried {tried}, not found)")
        info = nt.parse_plan(plan)
        if a.task not in info:
            raise ValueError(f"unknown task {a.task} in {plan}")
        ct.add_also_owns(info, a.ledger)
        changed = [p for p in changed if nt.owns_match(p, info[a.task]["owns"])]
    if not changed:
        raise ValueError(f"--affected: no changed files since {base[:12]}")
    return str(base), changed


def run_affected(a: argparse.Namespace, tspec: dict[str, Any] | None) -> tuple[list[str], str, str | None]:  # turns --affected into a.fast paths or a full run: (paths, label, error text or None)
    global AFFECTED
    if tspec:  # the task's own command runs as today
        print(f"run_tests: --affected: {a.task} runs its **Tests:** cmd=; no selection", file=sys.stderr)
        return [], "fast", None
    try:
        base, changed = affected_files(a)
    except ValueError as e:
        return [], "fast", str(e)
    sel = testcmd.select_affected(".", changed)
    AFFECTED = {"base": base, "changed": len(changed), "selected": sel["selected"], "reasons": sel["reasons"], "untested": sel["untested"]}
    where = f"base {base[:12]}" if base else "--files"
    more = sel["untested"][:10]
    tail = f"; untested: {', '.join(more)}" + (f" (+{len(sel['untested']) - 10} more)" if len(sel["untested"]) > 10 else "") if more else ""
    print(f"run_tests: --affected: {len(changed)} changed, {len(sel['selected'])} selected ({where}){tail}", file=sys.stderr)
    if sel.get("full"):  # shared setup: the whole suite, as --full does
        AFFECTED["trigger"] = sel["trigger"]
        a.affected = False  # the run is a whole-command run from here on
        if a.marker or passthrough_selects(a):  # narrowed: the label follows run()'s rule for -m
            print(f"run_tests: --affected: {sel['trigger']} changed: the whole command runs, narrowed by -m or pass-through args", file=sys.stderr)
            return [], "fast", None
        print(f"run_tests: --affected: {sel['trigger']} changed: the whole suite runs", file=sys.stderr)
        return [], "full", None
    if not sel["selected"]:
        if not sel["untested"]:
            names = ", ".join(changed[:10]) + (f" (+{len(changed) - 10} more)" if len(changed) > 10 else "")
            return [], "fast", f"--affected: no test covers the change; changed: {names}; run --fast PATHS or --full"
        return [], "fast", f"--affected: no test covers the change; untested: {', '.join(sel['untested'])}; write a test or run --fast PATHS"
    return list(sel["selected"]), "fast", None


def tree_info(a: argparse.Namespace) -> dict[str, dict[str, Any]]:  # the plan's tasks with also-claims and fleet report files in their owns; ValueError: the usage text
    plan, tried = task_plan(a)  # --plan (a file or a run folder), else the first existing of stable.json's plan and the default
    if not a.task:  # a worker has no task of its own: no plan just means no unfinished tasks to hold back
        info = dict[str, dict[str, Any]](nt.parse_plan(plan)) if plan and Path(plan).is_file() else {}
    elif not plan or not Path(plan).is_file():
        raise ValueError(f"--task {a.task} needs its plan: pass --plan PLAN (tried {tried}, not found)")
    else:
        info = dict[str, dict[str, Any]](nt.parse_plan(plan))
        if a.task not in info:
            raise ValueError(f"unknown task {a.task} in {plan}")
    ct.add_also_owns(info, a.ledger)  # --also and --claim rulings own their files too (#239)
    add_report_owns(info, ct.committed_tasks(a.ledger), Path(".superlite"))  # an unfinished task's fleet report files count as its owns (#1179)
    return info


def drop_held_picks(a: argparse.Namespace, paths: list[str]) -> tuple[list[str], str | None]:  # five spawns: (--affected picks the isolated task or worker tree tests, usage text when none is left) (#1555)
    global AFFECTED
    try:  # a config read, no paths
        spec = testcmd.resolve(".")
    except (testcmd.UnknownTestName, RunFolderError, ValueError):  # the later fast_spec names it
        return paths, None
    key = a.task or worker_tree_name(worker=a.worker)
    if not spec or spec.get("python") or not spec.get("isolate", False) or not key:  # an in-place run tests every pick
        return paths, None
    if a.marker and with_marker(spec["command"], a.marker) is None:  # a non-pytest command: -m runs test_file or the local pytest runner (#638)
        try:
            fallback = marker_spec(spec, paths, a.marker) if spec.get("source") != "plan" else None
        except (RunFolderError, ValueError):  # the run's marker block names it
            return paths, None
        if fallback is None or fallback[0].get("python"):  # no runner, or the local runner: no tree
            return paths, None
    try:
        info = tree_info(a)
    except ValueError as e:
        return paths, str(e)
    try:
        overlay, held = fast_overlay(".", a.task, info, a.ledger) if a.task else worker_overlay(".", key, info, a.ledger)  # --affected's picks are no asked files (#1508)
    except (RuntimeError, OSError) as err:
        return paths, f"isolated tree for {key} not prepared: {err}"
    a.held_overlay = (info, overlay, held)  # the tree block reuses it, no second overlay
    dropped = {p: held[p] for p in paths if p in held}  # root-relative posix on both sides
    if not dropped:
        return paths, None
    if AFFECTED is not None:
        AFFECTED["held"] = dropped
    named = ", ".join(f"{p} ({owners_phrase(o)})" for p, o in dropped.items())
    left = [p for p in paths if p not in dropped]
    if not left:
        tail = f"if {a.task} needs one, rerun with --also F" if a.task else "they stay at base while their task or worker is busy; rerun after it commits"
        return [], f"--affected: every selected test file is kept at base in {key}'s tree: {named}; {tail}"
    try:  # a command that takes no paths runs whole, held tests included, at their base copy
        spec = testcmd.resolve(".", left)
        whole = bool(spec and spec.get("paths_dropped"))
    except (testcmd.UnknownTestName, RunFolderError, ValueError):
        whole = False
    what = "dropped from the selection (the command takes no paths and runs whole, held files at base)" if whole else "not run"
    print(f"run_tests: --affected: kept at base in {key}'s tree, {what}: {named}", file=sys.stderr)
    return left, None


def owners_phrase(owners: Iterable[str]) -> str:  # `of unfinished T2 T3, of busy W1` for held-file owners
    every = set(owners)
    ids, busy = sorted(t for t in every if not t.startswith("busy ")), sorted(t[5:] for t in every if t.startswith("busy "))
    return ", ".join(x for x in (f"of unfinished {' '.join(ids)}" if ids else "", f"of busy {' '.join(busy)}" if busy else "") if x)


def paths_not_named(paths: list[str], cmd: str) -> list[str]:  # the --fast paths no word of the task cmd= names (#1579): equal after normalising
    try:
        words = shlex.split(cmd)
    except ValueError:
        words = cmd.split()
    norm = {posixpath.normpath(w) for w in words if w}
    out: list[str] = []
    for p in paths:
        if posixpath.normpath(p) not in norm:
            out.append(p)
    return out


def leftover_split(a: argparse.Namespace, tspec: dict[str, Any], left: list[str]) -> tuple[list[str], list[str]]:  # (leftovers the fast runner takes, leftovers that stay named), order kept (#1782)
    if not left or a.record or a.marker or getattr(a, "passthrough", None) or tspec.get("isolate"):  # these calls keep today's naming (lead's rulings)
        return [], left
    kept, _skipped = skip_non_test(left)
    try:
        spec = fast_spec(kept, quiet=True) if kept else None
    except Exception:  # an unresolvable runner keeps the naming
        spec = None
    if spec is None or (not spec["python"] and spec.get("paths_dropped")):  # no runner, or one that would run the whole command (plan pass astra-2)
        return [], left
    bad = set(missing_fast_paths(kept))  # any missing leftover stays named, whatever the runner's own check takes (a no-task run would refuse or widen it)
    bad |= set(uncollectable_paths(kept)) if spec["python"] else set()
    ok = [p for p in kept if p not in bad]
    ok = drop_unfiltered(ok)[0] if ok else ok  # a Swift path in no test target stays named
    return ok, [p for p in left if p not in ok]


def half_run(a: argparse.Namespace, half: str, fast: list[str], scratch: Path, **extra: object) -> tuple[int, argparse.Namespace]:  # one half on a copy of a: a scratch summary, no run id or publish, finish_run deferred (#1782)
    b = argparse.Namespace(**vars(a))
    b.summary, b.run_id, b.publish, b.half, b.defer, b.fast, b.also = str(scratch), None, None, half, True, fast, []
    for k, v in extra.items():
        setattr(b, k, v)
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):  # the half prints no count line of its own: the call prints one (#1782)
            rc = run(b)
    finally:
        a.worktree_run = bool(getattr(a, "worktree_run", False) or getattr(b, "worktree_run", False))  # a limit kill or crash leaves the half's copy behind: run_main reads a (#1372)
        lines = buf.getvalue().splitlines()
        b.count_line = next((ln for ln in reversed(lines) if re.fullmatch(r"\d+ \d+ \d+ [\d.]+", ln)), None)
        rest = [ln for ln in lines if ln != b.count_line]
        if rest:
            print("\n".join(rest))
    return rc, b


def run_halves(a: argparse.Namespace, tspec: dict[str, Any], paths: list[str], runnable: list[str]) -> int:  # Tn's cmd=, then the leftover paths through the fast runner; one merged summary, ledger line and incident append (#1782)
    global OUTPUT, EXIT_CAUSE
    real = Path(a.summary)
    tok = f"{os.getpid()}-{uuid.uuid4().hex[:6]}"  # this call's own scratch names: a file already there, or another run's, is never touched
    cmd_sum, paths_sum = real.with_name(f"{real.stem}.cmd-{tok}.json"), real.with_name(f"{real.stem}.paths-{tok}.json")
    try:  # the scratch summaries go whatever happens
        try:  # a stop or crash of the cmd= half reaches run_main: the leftovers stay named on stderr first (#1782)
            rc1, b = half_run(a, "cmd", paths, cmd_sum, half_spec=tspec, run_after=runnable)
        except BaseException:
            print(f"run_tests: --fast paths not run: {', '.join(runnable)} ({a.task}'s **Tests:** cmd= runs instead); run them without --task: run_tests --fast {' '.join(runnable)}", file=sys.stderr)
            raise
        first: Half | None = getattr(b, "deferred", None)
        if first is None:  # the cmd= half stopped: its summary is the call's, every leftover named, as today
            if cmd_sum.is_file():
                atomic_write(real, cmd_sum.read_text(encoding="utf-8"))
                WRITTEN.add(real.resolve())
                publish_summary(a)
            print(f"run_tests: --fast paths not run: {', '.join(runnable)} ({a.task}'s **Tests:** cmd= runs instead); run them without --task: run_tests --fast {' '.join(runnable)}", file=sys.stderr)  # the cmd= half stopped: the leftovers it would have run next stay named (#1782)
            if b.count_line:  # the call's one count line
                print(b.count_line)
            return rc1
        named = [p for p in PATHS_NOT_RUN if p not in runnable]
        PATHS_NOT_RUN[:] = named  # a leftover stop names only what stays unrun
        print(f"run_tests: --fast paths not in {a.task}'s **Tests:** cmd=, run next through the project's fast runner: {', '.join(runnable)}", file=sys.stderr)
        rc2, c = 0, None
        signalled: Stopped | None = None  # a signal ends the process after the merged summary is written
        stop: dict[str, Any] = {}
        try:  # a stop or crash in the leftover half keeps the cmd= half's results (#1782)
            rc2, c = half_run(a, "paths", runnable, paths_sum)
        except (LimitHit, Stopped, Exception) as e:
            rc2 = 2
            if isinstance(e, LimitHit):
                queued = not_started(e.text) if e.waiting else None  # a kill while queued at a build gate: no test ran, no incident (#1372)
                reason = f"not started: queued at the build gate when the wall-clock limit ({e.seconds:g} s) stopped the run: {queued}" if queued else f"wall-clock limit: test run killed after {e.seconds:g} s (run_tests --limit S; 0 = none)"
                print("run_tests: no test ran: the command was still queued at a build gate; rerun when the gate is free" if queued else f"run_tests: {reason}", file=sys.stderr)
                save_output(argparse.Namespace(summary=str(paths_sum)), e.command, -9, e.text)  # the leftover half's own log name
                if not queued:
                    record_no_result(a, reason, e.command, -9, e.text.splitlines(), None, kind="wall-clock limit")  # incident before the merged summary (#1789)
                stop = {"error": reason, "seconds": e.seconds, "output": OUTPUT}
            elif isinstance(e, Stopped):
                signalled = e
                stop = {"error": f"run_tests stopped by {e}; its test processes were killed"}
            else:
                traceback.print_exc()
                print(f"run_tests: crashed in the leftover --fast run: {e!r}", file=sys.stderr)
                stop = {"error": f"run_tests crashed in the leftover --fast run: {e!r}"[:200]}
        second: Half | None = getattr(c, "deferred", None)
        if second is None and not stop:  # the leftover half stopped: its error, exit and output join the cmd= half's counts
            try:
                stop = json.loads(paths_sum.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                stop = {"error": "leftover --fast run stopped with no summary"}
        part: Half = second or {"counts": {"passed": 0, "failed": 0, "skipped": 0, "skipped_tests": []}, "failures": [], "files": {}, "seconds": float(stop.get("seconds") or 0.0), "returncode": 0, "covered": None, "output": stop.get("output") or "", "cause": ""}
        counts = {k: first["counts"][k] + part["counts"][k] for k in ("passed", "failed", "skipped")}
        counts["skipped_tests"] = [*first["counts"]["skipped_tests"], *part["counts"]["skipped_tests"]]
        failures = [*first["failures"], *part["failures"]]  # cmd= half first
        files: FileCounts = {f: list(v) for f, v in first["files"].items()}
        for f, (ok, bad) in part["files"].items():
            cur = files.setdefault(f, [0, 0])
            cur[0], cur[1] = cur[0] + ok, cur[1] + bad
        covers = [x for x in (first["covered"], part["covered"]) if x is not None]
        covered = True if True in covers else [f for x in covers if isinstance(x, list) for f in x] if covers else None
        seconds = first["seconds"] + part["seconds"]
        EXIT_CAUSE = first["cause"] or part["cause"]
        OUTPUTS[:] = [x for x in (first["output"], part["output"]) if x]
        OUTPUT = first["output"]  # the summary's `output` is the cmd= log
        PATHS_RUN_AFTER[:] = runnable
        if second is not None:  # both halves reached a verdict: finish_run writes incidents, ledger and summary once
            a.unit_snap = None
            return finish_run(a, "fast", counts, failures, files, seconds, max(first["returncode"], part["returncode"]), covered=covered)
        add_incidents(a.log, [(f, line, ctx, "test-failure", "open") for f, line, ctx in failures], a.task)  # the stop's own no-result incident is already logged; no closing, no ledger line (#1789)
        write_summary(a.summary, "fast", counts, failures, seconds, error=str(stop.get("error") or "leftover --fast run stopped"), files=files, started=getattr(a, "started", None))
        publish_summary(a)
        print(f"{counts['passed']} {counts['failed']} {counts['skipped']} {seconds:.1f}")
        if signalled is not None:  # run_main ends the process as for any signal; the written summary stays
            raise signalled
        return rc2  # the stop's exit
    finally:
        cmd_sum.unlink(missing_ok=True)
        paths_sum.unlink(missing_ok=True)


def run(a: argparse.Namespace) -> int:
    global DROPPED, TESTED, ARTIFACTS, WORKTREE
    paths = [p for chunk in (a.fast or []) for p in split_fast(chunk)]
    if a.record and a.task:  # an absolute path under the root names the tree's copy (#1176)
        paths = [rel_under_root(p) for p in paths]
    label = "fast" if paths or a.fast is not None or a.marker or passthrough_selects(a) else "full"
    if label == "full" and ENV_RUN:
        print(f"run_tests: --env {', '.join(ENV_RUN)}: not the suite verdict (no unit stamp, no test-summary-full.json) (#1413)", file=sys.stderr)
    if a.worker is not None and not WORKER_NAME.fullmatch(a.worker):
        return usage_error(a, label, f"--worker NAME: 1 to 64 letters, digits, - or _ (got {a.worker[:80]!r})")
    if a.also and not a.task:
        return usage_error(a, label, "--also needs --task Tn")
    tree_key = a.task or (worker_tree_name(worker=a.worker) if paths or a.affected else None)  # a task or worker tree run; --affected picks its paths later
    other = worktree.other_checkout(Path.cwd(), a.plan, {"SUPERLITE_STATE_DIR": str(state.default_dir())}) if tree_key else None  # the run's state folder in another checkout: no claim, reap or tree here (#1508)
    if other is not None:
        return usage_error(a, label, f"{tree_key}: the run's state folder is in {other}, another checkout than the cwd's {Path.cwd()}; run it there (sl -C {other} run_tests ...) or pass --plan with that checkout's run folder (#1508)")
    if a.also:  # the claim is recorded before any runner or tree, so the tree below holds the file
        also_claims(a)
    mutation = getattr(a, "mutate", None)
    if mutation:  # the plan of the project, the task the paths belong to (#1387)
        a.plan = a.plan or mutation_plan(mutation[0])
        owner = None if a.task or not paths or not a.plan else mutation_task(a.plan, paths)
        if owner:
            a.task = owner
            print(f"run_tests: mutation tree: {', '.join(paths)} belong to {owner}; runs its test command", file=sys.stderr)
    half = getattr(a, "half", None)  # "cmd" or "paths": one half of a task cmd= plus leftover run (#1782)
    tspec = a.half_spec if half == "cmd" else None if half == "paths" else task_cmd_spec(a)  # the task's own **Tests:** cmd=; the leftover half runs as a task without one
    if tspec and paths and not half and not mutation:  # the paths cmd= does not name run next through the fast runner (#1782)
        runnable, _named = leftover_split(a, tspec, paths_not_named(paths, tspec.get("bare") or tspec["command"]))
        if runnable:
            return run_halves(a, tspec, paths, runnable)
    if a.fast is not None and not paths and not tspec:  # a bare --fast runs only a task's cmd= (#1617)
        return usage_error(a, label, "--fast needs PATHS; only --task Tn whose **Tests:** line has cmd= runs without them")
    if tspec:  # a fast run of the named command; --fast paths are not handed to it
        label = "fast"
        print(f"run_tests: {a.task} runs its **Tests:** cmd: {tspec['command']}", file=sys.stderr)
        if paths:
            print(f"run_tests: --fast paths are not passed to {a.task}'s **Tests:** cmd=", file=sys.stderr)
            PATHS_NOT_RUN[:] = paths_not_named(paths, tspec.get("bare") or tspec["command"])  # every leftover: a cmd= half that stops names them all (#1782)
            after = getattr(a, "run_after", None) or []
            shown = [p for p in PATHS_NOT_RUN if p not in after]
            if shown:
                print(f"run_tests: --fast paths not run: {', '.join(shown)} ({a.task}'s **Tests:** cmd= runs instead); run them without --task: run_tests --fast {' '.join(shown)}", file=sys.stderr)
        paths = []
    if mutation:  # a mutation tree has no task tree, task ledger or disk check: --task only picked the command (#1387)
        a.task = None
    if a.affected:  # the selected test files become the --fast paths; a setup change runs the whole suite
        paths, label, bad = run_affected(a, tspec)
        if bad:
            return usage_error(a, label, bad)
        if tspec:
            label = "fast"
        if paths and not tspec and not mutation:  # a pick the task or worker tree keeps at base never reaches the runner (#1555)
            paths, bad = drop_held_picks(a, paths)
            if bad:
                return usage_error(a, label, bad)
    if paths and not tspec:  # a workflow, config or doc file is no test (#597)
        paths, skipped = skip_non_test(paths)
        if skipped:
            print(f"run_tests: --fast skips non-test paths: {', '.join(skipped)}", file=sys.stderr)
        if (refusal_text := non_test_reason(paths, skipped)):
            return usage_error(a, label, refusal_text)
    if paths:
        try:
            paths = expand_fast_paths(paths)
        except FileNotFoundError as e:
            reason = str(e)
            return no_result(a, label, reason, 0.0, 1)
    unmapped: list[str] = []  # --fast paths in no test target, named in the summary warning (#1119)
    if paths and not tspec:
        paths, unmapped = drop_unfiltered(paths)
        for p in unmapped:
            print(f"run_tests: --fast {p} is in no test target, so it maps to no test filter; skipped, never widened to the whole suite (#1119)", file=sys.stderr)
        if unmapped and not paths:
            return usage_error(a, label, unfiltered_reason(unmapped))
    if paths and not tspec and (only := passthrough_only(getattr(a, "passthrough", None))):  # the --fast filter and a pass-through selector would disagree (#1371)
        return usage_error(a, label, passthrough_only_reason(only))
    if unmapped:  # the summary names what was skipped
        global WARNING
        note = f"skipped --fast paths in no test target: {', '.join(unmapped)} (#1119)"
        WARNING = f"{WARNING}; {note}" if WARNING else note
    in_place = getattr(a, "mutate", None)  # a mutation tree is the run's own tree: no worker tree, no suite stamp (#1178)
    a.unit_snap = None if tspec or in_place or half else unit_snapshot(a, label)  # before the runner touches anything
    spec: dict[str, Any] | None
    try:  # a test name no Swift target declares is refused, never widened
        spec = tspec or fast_spec(paths)  # .superlite/test-cmd.json, else marker files
    except (testcmd.UnknownTestName, RunFolderError) as e:
        return usage_error(a, label, str(e))
    if spec is None:  # no test command: exit 2 with a clear summary
        hint = getattr(testcmd, "missing_reason", None)  # T3's text when present
        reason = hint(Path(".")) if hint else ("no test command found: add .superlite/test-cmd.json "
                  '{"language","test","test_file","junit","setup"} or a package.json scripts.test, go.mod, Cargo.toml, *.csproj or pytest project')
        if a.task:  # a task run names the plan-side fix too (#566)
            reason += f"; or name {a.task}'s own command on its Tests line: **Tests:** fast cmd=<command>"
        return no_result(a, label, reason)
    gate = placeholder_line(Path("."), spec)
    if gate:  # a Swift placeholder in a project without Swift files: exit 2, no incident
        return usage_error(a, label, gate)
    if in_place and not spec["python"]:  # links follow the command this run executes (#1419)
        link_node_modules(in_place[0], in_place[1], spec)
    node_gone = node_install_line(Path.cwd(), spec)
    if node_gone:  # no install yet: a usage error, not a test failure (#269)
        return usage_error(a, label, node_gone)
    resolved = spec["command"]  # the command before -m or a honoured marker narrows it (#714)
    a.suite_command = suite_key(a, spec) if resolved else resolved  # the command a suite time row names, pass-through args included (#1509)
    if label == "full" and not a.task:  # HEAD and a clean tree, taken before the test command (#1509)
        suite_start(a)
    if a.marker and not spec["python"]:  # a test-cmd.json command takes the marker only when it is pytest
        marked = with_marker(spec["command"], a.marker)
        if marked is not None:
            spec = {**spec, "command": marked}
        else:  # a remote or wrapped `test`: the marker runs through test_file or the local pytest runner (#638)
            try:  # a bad test-cmd.json "cwd" is a usage error
                fallback = marker_spec(spec, paths, a.marker) if spec.get("source") != "plan" else None
            except RunFolderError as e:
                return usage_error(a, label, str(e))
            if fallback is None:
                return usage_error(a, label, f"-m EXPR selects pytest markers; the {spec['language']} test command `{spec['command']}` is not pytest")
            spec = fallback[0]
            print(fallback[1], file=sys.stderr)
    elif not a.marker and not spec["python"] and paths and spec.get("source") != "plan":  # a --fast test file with a deselected marker, in a pytest test-cmd.json command (#593)
        honoured = honoured_marker(paths, ".")
        marked = with_marker(spec["command"], honoured[0]) if honoured else None
        if marked is not None and honoured:
            spec = {**spec, "command": marked}
            print(honoured[1], file=sys.stderr)
    if paths and (spec["python"] or label == "fast"):  # a missing path is a usage error, not a no-result stop (#235)
        gone = missing_line(paths, getattr(a, "cwd", Path.cwd()), Path.cwd(), bool(spec["python"]), pytest=not spec["python"] and is_pytest_command(spec["command"]))
        if gone:
            return usage_error(a, label, gone)
        bad = uncollectable_line(paths) if spec["python"] else None  # the built-in pytest runner cannot run a .sh test
        if bad:
            return usage_error(a, label, bad)
    if paths and not spec["python"] and spec.get("paths_dropped"):  # the command takes no paths: it runs whole, and says so (#708)
        DROPPED = dropped_note(spec)
        print(f"run_tests: {DROPPED}; the whole command runs: {spec['command']}", file=sys.stderr)
    whole = bool(DROPPED) and not a.marker and not passthrough_selects(a) and spec["command"] == resolved  # a dropped run of the whole command takes the full-run gate (#714)
    refusal = remote_full_refusal(spec, label, whole, tspec)  # before any setup, tree or test command (#1362)
    if refusal:
        return usage_error(a, label, refusal)
    if label == "full" and not a.task and not tspec and not in_place and not getattr(a, "destination", None) and not getattr(a, "passthrough", None) and not spec["python"] and not getattr(a, "cli_env", None):  # a green maxapp test stamp answers a full run (#639) | a stamped result ran without --env (#1405)
        hit = stamp_hit(a, spec, label)
        if hit is not None:
            return hit
    worker = None if in_place else worker_tree_name(worker=a.worker)
    if worker and a.worker and worker != f"worker-{a.worker}":  # the fleet worker id won over --worker (#1372)
        print(f"run_tests: --worker {a.worker} ignored: fleet worker {os.environ.get('SUPERLITE_FLEET_WORKER')} tests in tree {worker}", file=sys.stderr)
    refused = free_disk(a, {k for k in (a.task, worker) if k})  # before any tree or build
    if refused:
        return usage_error(a, label, refused)
    if RECORDING and (spec["python"] or not spec.get("isolate", False)):
        return usage_error(a, label, f"--record needs an isolated stack (test-cmd.json \"isolate\": true); in place run: run_tests --fast PATHS --task {a.task} --env SNAPSHOT_TESTING_RECORD=all")
    if not spec["python"]:
        with contextlib.ExitStack() as stack:  # the tree is busy from before prepare to the end of the run (#574)
            tree = None
            overlay_now: list[str] = []
            info: dict[str, dict[str, Any]] = {}
            key = a.task or (worker if paths and spec.get("isolate", False) else None)  # a fleet worker's --fast run without --task gets worker-<Wn> (#479)
            if key and spec.get("isolate", False):  # compiled stack: test own files only, in an isolated tree
                pre = getattr(a, "held_overlay", None)  # --affected already read the plan and the overlay (#1555)
                if pre:
                    info = pre[0]
                else:
                    try:
                        info = tree_info(a)
                    except ValueError as e:
                        return usage_error(a, label, str(e))
                held: dict[str, list[str]] = {}
                overlay: list[str] = []
                try:
                    if paths and pre:
                        overlay, held = pre[1], pre[2]
                    elif paths:  # a --fast run tests every working-tree change except the files of unfinished siblings
                        asked = paths if a.fast else []  # the files the caller named, not --affected's picks (#1508)
                        overlay, kept = fast_overlay(".", a.task, info, a.ledger, asked) if a.task else worker_overlay(".", key, info, a.ledger, asked)
                        held = kept  # {path: sorted owner ids}
                    stack.enter_context(trees.busy(".", key))
                    tree = trees.prepare(".", key, overlay if paths else full_overlay(".", a.task, info, a.ledger))  # a --full run tests the task's own files and the siblings it shares a file with
                except (RuntimeError, OSError) as err:
                    return usage_error(a, label, f"isolated tree for {key} not prepared: {err}")
                _link_dir(Path.cwd() / ".superlite", Path(tree) / ".superlite")  # the tree reaches the root's .superlite/ (#511)
                try:
                    overlay_now = json.loads(trees.overlay_file(".", key).read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    overlay_now = []
                refresh_mtimes(tree, key, overlay_now)
                announce_tree(tree, key, bool(paths), held)
                link_node_modules(Path.cwd(), tree, spec)
                tree_gone = node_install_line(tree, spec)  # a tree without node_modules fails like the root
                if tree_gone:
                    return usage_error(a, label, tree_gone)
                if RECORDING:  # the old references of the --fast test files go, so a dropped test's reference goes too
                    dropped = trees.drop_references(Path(tree), paths, info[a.task]["owns"]) if paths else []
                    REF_DROP.update(at=time.time(), paths=dropped)
                    if dropped:
                        print(f"run_tests: record: dropped {len(dropped)} old reference file(s) in {a.task}'s tree", file=sys.stderr)
            home = tree or (in_place[1] if in_place else None)  # the tree the run builds in: an isolated one, or the mutation tree itself
            if home:  # the build output lives in the tree and goes with it (#574)
                built = with_derived_data(spec["command"], home)
                if built != spec["command"] or (spec.get("setup") and with_derived_data(spec["setup"], home) != spec["setup"]):
                    spec = {**spec, "command": built, "setup": with_derived_data(spec["setup"], home) if spec.get("setup") else spec.get("setup")}  # setup builds there too
                    print(f"run_tests: build output in {trees.derived_data_path(home)} (removed with the tree)", file=sys.stderr)
                else:  # a wrapped build the rewrite cannot reach: warn once per command
                    warning = wrapped_build_warning(spec["command"], home, Path.cwd(), spec.get("language"))
                    if warning:
                        warn_once(spec["command"], warning)
                ARTIFACTS = snapshot_artifacts_path(home)  # only this run's images (#1203)
                shutil.rmtree(ARTIFACTS, ignore_errors=True)
                ARTIFACTS.mkdir(parents=True, exist_ok=True)
                spec = {**spec, "env": {"SUPERLITE_DERIVED_DATA_PATH": str(trees.derived_data_path(home)),
                                        "SNAPSHOT_ARTIFACTS": str(ARTIFACTS), "TEST_RUNNER_SNAPSHOT_ARTIFACTS": str(ARTIFACTS),
                                        **(spec.get("env") or {})}}
            if tree:  # the run names the tree it tests and the changed files that tree lacks (#818)
                try:
                    lacks = outside_tree(".", overlay_now)
                except (RuntimeError, OSError):
                    lacks = []
                try:
                    shown = Path(tree).resolve().relative_to(Path.cwd().resolve()).as_posix()
                except ValueError:
                    shown = str(tree)
                TESTED = {"tree": shown, "lacks": lacks, "path": str(tree), "overlay": overlay_now}
                if lacks and not a.task and key == worker:  # a worker tree without its task: its own files may be missing (#1372)
                    own_task, own = caller_owns(info, None, a.worker, fleet_label(), paths)
                    mine = [f for f in lacks if nt.owns_match(f, own)]
                    if mine and own_task:
                        TESTED["lacks_own"] = {"task": own_task, "files": mine}
                        note = lacks_own_note(own_task, mine)
                        print(f"run_tests: WARNING: {note}", file=sys.stderr)
                        WARNING = f"{WARNING}; {note}" if WARNING else note
            elif not in_place and (a.task or worker):  # a task or worker run in the run root (#1372)
                a.worktree_caller = True  # run_other sets worktree_run when its command starts: a stop at the gate tested nothing (#1372)
            with full_run_gate(a, "full" if whole else label, lock_toolchain(spec), spec.get("lock", True)) as gate:
                rc = run_other(a, spec, paths, label, cwd=tree, gate=gate)
            try:  # one line naming the tree and the result bundle of this run (#818)
                written = json.loads(Path(a.summary).read_text(encoding="utf-8"))
                tail = tested_tail(written)
            except (OSError, ValueError):
                written, tail = {}, ""
            if tail:
                print(f"run_tests: {'tested ' if tree else ''}{tail}", file=sys.stderr)
            if rc != 0 and not RECORDING and artifacts_line(written):  # a red run names its failed-snapshot images (#1203)
                print(artifacts_line(written), file=sys.stderr)
            if tree and rc == 1:  # a red tree run names the changed files the tree lacks (#517)
                try:
                    out = outside_tree(".", overlay_now)
                except (RuntimeError, OSError):
                    out = []
                if out:
                    more = f" (+{len(out) - 5} more)" if len(out) > 5 else ""
                    tail = f"if {a.task} needs one, rerun with --also F" if a.task else "kept at base while their task or worker is busy"
                    print(f"run_tests: {len(out)} changed file(s) not in {key}'s tree: {', '.join(out[:5])}{more}; {tail}", file=sys.stderr)
                drift = tree_drift(".", tree, overlay_now)
                if drift:
                    more = f" (+{len(drift) - 5} more)" if len(drift) > 5 else ""
                    print(f"run_tests: changed in the run root while the tests ran: {', '.join(drift[:5])}{more}; the tree tested the earlier copy, rerun to test the current files", file=sys.stderr)
            if RECORDING and tree:
                return record_finish(a, tree, list[str](info[a.task]["owns"]), rc)
            return rc

    with tempfile.TemporaryDirectory() as tmp:
        xml_path = Path(tmp) / "junit.xml"
        marker = a.marker
        if not marker and paths:  # a file marked with a marker the addopts deselect runs its tests (#593)
            honoured = honoured_marker(paths, ".")
            if honoured:
                marker = honoured[0]
                print(honoured[1], file=sys.stderr)
        try:
            cmd = [*testcmd.python_command(Path("."), paths, marker, str(xml_path)), *(getattr(a, "passthrough", None) or [])]  # -rP: a passing test's prints reach the output log (#501) | + at most one probe spawn
        except pyrun.PytestUnavailable as e:
            return usage_error(a, label, str(e))  # the summary is written too
        worktree_run = not in_place and bool(a.task or worker_tree_name(worker=a.worker))  # a task or worker pytest run in the run root; set once the command ran: a lock or admission stop tested nothing (#1372)
        a.suite_command = getattr(a, "suite_command", "") or suite_key(a, spec, cmd, str(xml_path))  # the built-in runner's command, its temp report path made stable (#1509)
        with full_run_gate(a, label, enabled=spec.get("lock", True) if spec else True) as gate:
            py_env = child_env(getattr(a, "cli_env", None))  # read inside the gate: it exports the lock marker
            uv_cmd, uv_add, uv_note = pyrun.uv_project_env(shlex.join(cmd), Path.cwd(), Path.cwd(), py_env)  # #1120
            if uv_note:
                cmd = shlex.split(uv_cmd)
                py_env = {**py_env, **uv_add}
                print(f"run_tests: {uv_note}", file=sys.stderr)
            t0 = time.monotonic()
            a.worktree_run = worktree_run  # the command starts now: a limit kill or stop from here on tested the run root (#1372)
            r = gate.run(cmd, limit=a.limit, env=py_env)  # no SUPERLITE_FLEET_* in the pytest run (#219)
            WORKTREE = WORKTREE or worktree_run  # the command returned: the run root was tested (#1372)
            seconds = time.monotonic() - t0 - gate.waited  # the admission wait is not test time
            save_output(a, shlex.join(cmd), r.returncode, r.stdout + r.stderr)
            if r.returncode == 4:  # pytest's usage error (#1173)
                return usage_error(a, label, pytest_usage_reason(r.stdout + r.stderr, Path.cwd()))
            has_xml = xml_path.exists() and xml_path.stat().st_size > 0
            parsed = collection_report(xml_path) if r.returncode == 2 and has_xml else None  # a collection error stops pytest with exit 2 (#196)
            if parsed is None and r.returncode in (2, 3) and has_xml:  # an interrupt or internal error after counted tests is a red result (#1491)
                try:  # a cut-off report stays no result
                    partial = parse_junit(xml_path)
                    parsed = partial if any(partial[0][k] for k in ("passed", "failed", "skipped")) else None
                except ET.ParseError:
                    parsed = None
            if parsed is None and (r.returncode not in (0, 1) or not has_xml):
                tail = (r.stdout + r.stderr).strip().splitlines()[-5:]
                cause = nothing_collected(strip_ansi(r.stdout + r.stderr), paths, a.marker, Path(".")) if r.returncode == 5 else None
                sig = signal_name(r.returncode) if parsed is None else None
                reason = f"pytest collected nothing (exit 5): {cause}" if cause else killed_reason(sig, r.returncode) if sig else f"pytest produced no results (exit {r.returncode}): " + (" | ".join(tail) or "no output")
                print(reason, file=sys.stderr)
                return no_result(a, label, reason, seconds, 1 if r.returncode == 5 else 2, say=False,
                                 record={"reason": reason, "command": shlex.join(cmd), "rc": r.returncode, "lines": (r.stdout + r.stderr).splitlines(),
                                         "cause": cause, "sig": sig, "kind": f"killed by {sig}" if sig else "pytest produced no results"})
            counts, failures, files = parsed or parse_junit(xml_path)
            gate_exit_red(a, r.returncode, counts, failures, r.stdout + r.stderr)  # a pass-through gate that fails pytest is red (F-T1-1)
            exit_red(r.returncode, counts, failures, r.stdout + r.stderr, shlex.join(cmd))
            if check_due(a, spec, label):  # inside the gate: the check holds the full-suite lock too (#1299)
                run_check(a, spec, None, py_env, gate, counts, failures)
    rc = finish_run(a, label, counts, failures, files, seconds, r.returncode)
    if WORKTREE:  # the built-in pytest path names the worktree it tested, as the configured-command path does (#1372)
        print(f"run_tests: {tested_tail({'worktree': True})}", file=sys.stderr)
    return rc


def record_finish(a: argparse.Namespace, tree: str | Path, owns: list[str], rc: int) -> int:  # copy the tree's new, changed and dropped references back to the run root; the exit code of a record run
    data = read_summary(Path(a.summary)) or {}
    real = [f for f in data.get("failures") or [] if not str(f).startswith("-::") and not str(f).partition("::")[2].startswith("build error:")]  # a failure of a test, not of the run (exit code, build error, also one located in a file)
    counted = (data.get("passed", 0) + data.get("skipped", 0) + len(real)) > 0 and not data.get("error")  # a run that counted a test
    keep_unwritten(tree)
    refs = trees.sync_back(Path.cwd(), Path(tree), owns, counted)
    data["mode"], data["references"] = "record", refs
    done = record_green(refs)
    if not done:
        data["error"] = f"record run recorded nothing under {a.task}'s Owns"
    atomic_write(a.summary, json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    publish_summary(a)
    for line in record_lines(refs):
        print(line, file=sys.stderr)
    if done:
        again = f"--fast {shlex.join(a.fast)}" if a.fast else "--full"  # --fast takes at least one path
        more = f" -- {shlex.join(a.passthrough)}" if a.passthrough else ""  # the pass-through the record run took
        print(f"next: {SCRIPTS / 'sl'} run_tests {again} --task {a.task} to test against the new references{more}", file=sys.stderr)
    else:
        print(f"run_tests: {data['error']}", file=sys.stderr)
    return 0 if done else 1


def rel_under_root(p: str) -> str:  # an absolute path below the working folder as a root-relative one, else p unchanged
    head, sep, tail = p.partition("::")
    try:
        return Path(head).resolve().relative_to(Path.cwd().resolve()).as_posix() + sep + tail if Path(head).is_absolute() else p
    except ValueError:
        return p


def keep_unwritten(tree: str | Path) -> list[str]:  # restore the dropped references whose folder the run never wrote a file in; their paths
    stamp, gone = REF_DROP["at"], REF_DROP["paths"]
    keep: list[str] = [p for p in gone if not any(f.is_file() and f.stat().st_mtime >= stamp for f in (Path(tree) / Path(p).parent).glob("*"))]
    if keep:
        for p in keep:  # the run root's copy, not the tree index: an unstaged overlay leaves the index at base
            if (Path.cwd() / p).is_file():  # one deleted in the root during the run stays gone
                (Path(tree) / p).parent.mkdir(parents=True, exist_ok=True)  # the run may have removed the folder
                shutil.copy2(Path.cwd() / p, Path(tree) / p)
        folders = list(dict.fromkeys(Path(p).parent.as_posix() for p in keep))
        print(f"run_tests: record kept {len(keep)} dropped reference(s) in folders the run wrote nothing into: {', '.join(folders[:3])}", file=sys.stderr)
    return keep


def record_green(refs: dict[str, Any]) -> bool:  # a record run is green when it copied or removed a file, whatever its error (#1176)
    return bool(refs.get("copied") or refs.get("removed"))


def record_lines(refs: dict[str, Any]) -> list[str]:  # the stderr lines of a record result: the counts, then up to 5 entries of each non-empty list
    out = [f"run_tests: record: copied {len(refs['copied'])}, removed {len(refs['removed'])}, not copied {len(refs['not_copied'])}"]
    for key in ("copied", "removed", "not_copied"):
        if refs[key]:
            more = f" (+{len(refs[key]) - 5} more)" if len(refs[key]) > 5 else ""
            out.append(f"run_tests:   {key.replace('_', ' ')}: {', '.join(refs[key][:5])}{more}")
    return out


def unfinished_owners(path: str, task: str, info: dict[str, dict[str, Any]], done: Collection[str]) -> list[str]:  # the other uncommitted plan tasks owning path; [] when task owns it too (done: committed task ids)
    if nt.owns_match(path, info[task]["owns"]):
        return []
    return sorted(t for t in info if t != task and t not in done and nt.owns_match(path, info[t]["owns"]))


def add_report_owns(info: dict[str, dict[str, Any]], done: Collection[str], sd: Path) -> None:  # append the newest fleet report files of each unfinished task to its owns, once each (#1179)
    for t in info:
        if t in done:
            continue
        for f in ct.report_files(sd, t):
            if f not in info[t]["owns"]:
                info[t]["owns"] = info[t]["owns"] + [f]


def running_siblings(task: str | None, info: dict[str, dict[str, Any]], done: Collection[str], pulled: Mapping[str, str], paths: list[str], sd: Path) -> list[str]:  # sorted unfinished siblings at work: a changed owned file, a fresh dispatch or a busy agent (#1508)
    fresh: set[str] = set()
    try:  # a missing log names no task
        lines = (sd / "dispatch-log.jsonl").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []
    for ln in lines:
        try:  # a bad line names no task
            fresh.update(t for t in json.loads(ln)["fresh"] if isinstance(t, str))
        except (ValueError, KeyError, TypeError):
            continue
    return [t for t in sorted(info) if t != task and t not in done and t not in pulled
            and (any(nt.owns_match(p, info[t]["owns"]) for p in paths) or t in fresh or ct.task_running(sd, str(sd / "pool.json"), t))]


def named_by_started(paths: list[str], new: set[str], task: str, info: dict[str, dict[str, Any]], running: list[str]) -> dict[str, list[str]]:  # {changed path no task owns: running siblings whose plan text names it}; empty when the task's own text names its path (#1179), or a new file's name (#1508)
    out = {}
    own = info[task].get("body", "")
    for p in paths:
        if any(nt.owns_match(p, info[t]["owns"]) for t in info) or ct.brief_names(own, p) or (p in new and names_file(own, p)):
            continue
        names = [t for t in running if ct.brief_names(info[t].get("body", ""), p)]
        if names:
            out[p] = names
    return out


def names_file(text: str, p: str) -> bool:  # True when text names the path p or its file name as a whole word (#1508)
    name = posixpath.basename(p)
    return ct.brief_names(text, p) or re.search(r"(?<![\w.-])" + re.escape(name) + r"(?![\w-])", text) is not None


def new_file_holders(paths: list[str], new: set[str], task: str | None, info: dict[str, dict[str, Any]], running: list[str]) -> dict[str, list[str]]:  # {new path no task owns: running siblings pointing at it by folder or text}; empty when the task's own text names it (#1508)
    out: dict[str, list[str]] = {}
    for p in paths:
        if p not in new or any(nt.owns_match(p, info[t]["owns"]) for t in info):
            continue
        folder = posixpath.dirname(p)
        if task and names_file(info[task].get("body", ""), p):
            continue
        in_folder = re.compile(r"(?<![\w./-])" + re.escape(folder) + r"(?:/|(?![\w-]))")
        holders = [s for s in running if (folder and any(posixpath.dirname(o) == folder for o in info[s]["owns"]))
                   or names_file(info[s].get("body", ""), p) or (folder and in_folder.search(info[s].get("body", "")))]
        if holders:
            out[p] = holders
    return out


def shared_siblings(paths: list[str], task: str, info: dict[str, dict[str, Any]], done: Collection[str]) -> dict[str, str]:  # {unfinished sibling id: first shared changed path} for the siblings a changed file of task, or of an already pulled sibling, ties to; repeats until nothing changes
    pulled: dict[str, str] = {}
    group = {task}
    grew = True
    while grew:
        grew = False
        for p in sorted(paths):
            if not any(nt.owns_match(p, info[t]["owns"]) for t in group):
                continue
            for t in sorted(info):
                if t not in group and t not in done and nt.owns_match(p, info[t]["owns"]):
                    pulled[t] = p
                    group.add(t)
                    grew = True
    return pulled


def say_pulled(task: str, pulled: Mapping[str, str]) -> None:  # one stderr line per sibling the task's tree takes whole
    for t, p in sorted(pulled.items()):
        print(f"run_tests: {task}'s tree takes {t} whole: it shares {p}", file=sys.stderr)


def asked_files(asked: Iterable[str]) -> set[str]:  # the root-relative files of the --fast paths a caller named, without their ::selectors
    return {posixpath.normpath(rel_under_root(p).partition("::")[0]) for p in asked}


def _tree_changes(root: str | Path, ledger: str | Path) -> tuple[str, set[str], list[str]]:  # (base commit, committed tasks, the changed paths sorted): what fast_overlay and worker_overlay start from
    base = trees.base_commit(root)
    copy, delete = trees.own_changes(root, base, ["**/*"])
    return base, ct.committed_tasks(ledger), sorted(set(copy) | set(delete))  # one ledger read per run


def _split_held(paths: Iterable[str], owners_of: Callable[[str], list[str]]) -> tuple[list[str], dict[str, list[str]]]:  # (paths to overlay, {path: owners}): a path with an owner is held at base
    overlay: list[str] = []
    held: dict[str, list[str]] = {}
    for p in paths:
        owners = owners_of(p)
        if owners:
            held[p] = owners
        else:
            overlay.append(p)
    return overlay, held


def fast_overlay(root: str | Path, task: str, info: dict[str, dict[str, Any]], ledger: str | Path, asked: Iterable[str] = ()) -> tuple[list[str], dict[str, list[str]]]:  # five spawns: (paths to overlay, paths kept at base), both sorted; a new file in `asked` is no sibling's (#1508)
    base, done, paths = _tree_changes(root, ledger)
    pulled = shared_siblings(paths, task, info, done)
    say_pulled(task, pulled)
    sd = Path(root) / ".superlite"
    running = running_siblings(task, info, done, pulled, paths, sd)
    new = trees.new_files(root, base)
    mine = new & asked_files(asked)  # a new file the caller asks to test stays in its tree
    named = {p: ts for p, ts in named_by_started(paths, new, task, info, running).items() if p not in mine}
    fresh = new_file_holders(paths, new - mine, task, info, running)
    busy = busy_held(Path(root) / ".superlite", os.environ.get("SUPERLITE_FLEET_WORKER", ""), paths)

    def owners_of(p: str) -> list[str]:
        owners = sorted(set([t for t in unfinished_owners(p, task, info, done) if t not in pulled]) | set(named.get(p, [])) | set(fresh.get(p, [])))
        if not nt.owns_match(p, info[task]["owns"]) and not any(nt.owns_match(p, info[t]["owns"]) for t in pulled):  # the task's and a pulled sibling's own files are never held
            owners += [f"busy {w}" for w in busy.get(p, [])]
        return owners
    return _split_held(paths, owners_of)


def tree_drift(root: str | Path, tree: str | Path, paths: Iterable[str]) -> list[str]:  # sorted overlaid paths whose bytes differ between tree and root now; a path on one side only counts
    out = []
    for p in paths:
        a, b = Path(root) / p, Path(tree) / p
        try:
            same = a.read_bytes() == b.read_bytes()
        except OSError:
            same = not a.exists() and not b.exists()
        if not same:
            out.append(p)
    return sorted(out)


def full_overlay(root: str | Path, task: str, info: dict[str, dict[str, Any]], ledger: str | Path) -> list[str]:  # two spawns: task's owns plus the changed files of the siblings its tree takes whole
    copy, delete = trees.own_changes(root, trees.base_commit(root), ["**/*"])
    paths = sorted(set(copy) | set(delete))
    pulled = shared_siblings(paths, task, info, ct.committed_tasks(ledger))
    say_pulled(task, pulled)
    extra = [p for p in paths if any(nt.owns_match(p, info[t]["owns"]) for t in pulled)]
    owns: list[str] = list(info[task]["owns"])
    return owns + [p for p in extra if p not in info[task]["owns"]]


def worker_tree_name(env: Mapping[str, str] | None = None, worker: str | None = None) -> str | None:  # `worker-<Wn>` for a fleet worker that tests (not a lead), else `worker-<worker>` from --worker (#826), else None
    env = os.environ if env is None else env
    wid, agent = env.get("SUPERLITE_FLEET_WORKER") or "", (env.get("SUPERLITE_FLEET_AGENT") or "").split(":")[-1]
    if not re.fullmatch(r"[A-Za-z0-9_-]+", wid) or env.get("SUPERLITE_FLEET_ROLE") == "lead" or agent in ("", "lead"):
        return f"worker-{worker}" if worker and WORKER_NAME.fullmatch(worker) else None
    return f"worker-{wid}"


def fleet_label(env: Mapping[str, str] | None = None, sd: str | Path = ".superlite") -> str | None:  # the task label of this fleet worker in fleet.json (read only), None for none (#1372)
    env = os.environ if env is None else env
    wid = env.get("SUPERLITE_FLEET_WORKER") or ""
    try:  # an unreadable fleet.json names no label
        w = (json.loads((Path(sd) / "fleet.json").read_text(encoding="utf-8")).get("workers") or {}).get(wid) or {}
        label = w.get("label") or w.get("task")
    except (OSError, ValueError, AttributeError):
        return None
    return label if isinstance(label, str) and label else None


def caller_owns(info: dict[str, dict[str, Any]], task: str | None, worker: str | None, fleet_label: str | None, paths: Iterable[str]) -> tuple[str | None, list[str]]:  # (first task id or None, sorted own files + paths): the files the caller is on the hook for (#1372)
    ids = [task] if task else [t.strip() for t in (fleet_label or "").split(",") if t.strip() in info]
    if not ids and worker in info:  # a --worker that names a plan task
        ids = [worker]
    ids = [t for t in ids if t in info]
    owned = [o for t in ids for o in info[t]["owns"]]
    return (ids[0] if ids else None), sorted(set(owned) | set(paths))


def lacks_own_note(task: str, files: list[str]) -> str:  # the summary-line warning for own files a tree run lacks (#1372)
    shown = ", ".join(files[:3]) + (f" +{len(files) - 3} more" if len(files) > 3 else "")
    return f"tested without your changes to {len(files)} file{'' if len(files) == 1 else 's'} ({shown}); rerun with --task {task}"


def busy_held(sd: Path, me: str, paths: Iterable[str], read: Mapping[str, tuple[str, str]] | None = None) -> dict[str, list[str]]:  # the paths another busy fixer's or reviewer's brief names, {path: [worker ids]}; a path me's own brief names is not held; `read`: busy_briefs already read
    briefs = dict(ct.busy_briefs(sd, None) if read is None else read)
    mine = briefs.pop(me, None)
    out: dict[str, list[str]] = {}
    for p in paths:
        if mine and ct.brief_names(mine[1], p):
            continue
        owners = sorted(wid for wid, (_label, text) in briefs.items() if ct.brief_names(text, p))
        if owners:
            out[p] = owners
    return out


def worker_overlay(root: str | Path, key: str, info: dict[str, dict[str, Any]], ledger: str | Path, asked: Iterable[str] = ()) -> tuple[list[str], dict[str, list[str]]]:  # five spawns: (paths to overlay, {path: owners}) for a worker's tree; owners are unfinished task ids and `busy Wn`
    base, done, paths = _tree_changes(root, ledger)
    sd = Path(root) / ".superlite"
    me = key.removeprefix("worker-")
    briefs = ct.busy_briefs(sd, None)
    busy = busy_held(sd, me, paths, briefs)
    mine = briefs.get(me)  # the calling worker's own brief: a new file it names is never held (#1508)
    fresh = new_file_holders(paths, trees.new_files(root, base) - asked_files(asked), None, info, running_siblings(None, info, done, {}, paths, sd))
    fresh = {p: ts for p, ts in fresh.items() if not (mine and names_file(mine[1], p))}
    return _split_held(paths, lambda p: sorted(t for t in info if t not in done and nt.owns_match(p, info[t]["owns"])) + fresh.get(p, []) + [f"busy {w}" for w in busy.get(p, [])])


def announce_tree(tree: str | Path, task: str, fast: bool, held: Mapping[str, list[str]] | None = None) -> None:  # name the isolated tree and how many files it overlays on stderr
    try:
        n = len(json.loads(trees.overlay_file(".", task).read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):  # an unreadable overlay counts 0
        n = 0
    try:
        rel = Path(tree).resolve().relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        rel = Path(tree).as_posix()
    what = "all working-tree changes (--fast)" if fast else f"{task}'s own changes"
    kept = ""
    if held:
        what_held = owners_phrase(t for owners in held.values() for t in owners)
        kept = f"; kept at base: {len(held)} file{'' if len(held) == 1 else 's'} {what_held}"
    print(f"run_tests: tree {rel} = base + {what}: {n} file{'' if n == 1 else 's'}{kept}", file=sys.stderr)


def plain_full(a: argparse.Namespace, label: str = "full") -> bool:  # the pre-run parts of suite_time_eligible: a full run with no task, worker tree, --env, --record, mutation tree or --destination (#1703)
    if label != "full" or a.task or worker_tree_name(worker=getattr(a, "worker", None)) or env_keys(a) or ENV_RUN or RECORDING or getattr(a, "record", False):
        return False
    return not (getattr(a, "mutate", None) or getattr(a, "destination", None) or getattr(a, "remote", None) is not None or getattr(a, "run_cmd", None) is not None)  # a --remote or --run CMD runs its own command, never the default suite's (#1703)


SAFE_JUNIT = "/tmp/superlite-junit.xml"  # the report path of a suite key before {junit} replaces it: shell-safe, so shlex.join never quotes it


def suite_key(a: argparse.Namespace, spec: dict[str, Any] | None, argv: Sequence[str] | None = None, junit: str | None = None) -> str:  # the one command key a suite-time row names: a test-cmd.json command plus ` -- <pass-through>`, else the built-in runner's argv (the child passes the one it built, its report path `junit`) with the report as {junit} (#1509, #1703)
    words = list(getattr(a, "passthrough", None) or [])
    if spec and spec.get("command"):
        return f"{spec['command']} -- {shlex.join(words)}" if words else str(spec["command"])
    if argv is None:  # the parent has no argv yet: it asks the runner once, for the safe report path
        argv = [*testcmd.python_command(Path("."), [], getattr(a, "marker", None), SAFE_JUNIT), *words]
    safe = [w.replace(junit, SAFE_JUNIT) if junit else w for w in argv]  # the report path is made safe before quoting: a path with spaces or backslashes never leaves quotes round {junit}
    return shlex.join(safe).replace(SAFE_JUNIT, "{junit}")


def suite_time_eligible(a: argparse.Namespace, label: str, counts: Counts) -> bool:  # True for a green plain full run: no task, worker tree, --env, stamp answer, --record, exit cause, mutation tree or --destination (#1509)
    if not plain_full(a, label) or STAMP or EXIT_CAUSE:
        return False
    return not counts["failed"] and bool(counts["passed"])


def suite_dirty() -> str:  # spawn: the whole checkout's porcelain status, not only the project folder's; the checkout's and the project's .superlite left out (#1509)
    return trees.git(".", "status", "--porcelain", "--", ":/", ":(top,exclude).superlite", ":(exclude).superlite").strip()


def suite_start(a: argparse.Namespace) -> None:  # two spawns: a.suite_start = (HEAD sha, clean tree) before the test command of a full run (#1509); None on a git error
    try:
        head = trees.git(".", "rev-parse", "HEAD").strip()
        clean = not suite_dirty()
        a.suite_start = (head, clean)
    except (RuntimeError, OSError):
        a.suite_start = None


def suite_time_check(a: argparse.Namespace, label: str, counts: Counts, seconds: float) -> None:  # spawns: a green plain full run's time against its base run, then its own row on a clean tree (#1509); an error skips silently
    global WARNING, SUITE_TIME
    if not suite_time_eligible(a, label, counts):
        return
    try:  # never changes the exit code
        top = state.git_root(Path.cwd())  # the checkout root: a project may sit below it
        repo = state.common_dir(top) if top else None
        if repo is None:
            return
        host = socket.gethostname()
        command = str(getattr(a, "suite_command", "") or "")
        path = suite_time.default_path()
        base, why = base_commit_of(".")
        if base:
            pairs = [x.split() for x in trees.git(".", "log", "--format=%H %T", "--max-count=200", base).splitlines() if x.strip()]  # spawn: commit and tree in one spawn
            ancestors = [x[0] for x in pairs]
            line, warning, SUITE_TIME = suite_time.compare(seconds, suite_time.base_row(suite_time.load(path), ancestors, str(repo), command, host, trees={x[0]: x[1] for x in pairs if len(x) > 1}))
            print(line, file=sys.stderr)
            if warning:
                print(f"run_tests: WARNING: {warning}", file=sys.stderr)
                WARNING = f"{WARNING}; {warning}" if WARNING else warning
        else:
            print(f"run_tests: suite time {seconds:.1f} s, no base commit: {why}", file=sys.stderr)
            SUITE_TIME = {"seconds": seconds, "base_seconds": None, "base_commit": None, "percent": None}
        start = getattr(a, "suite_start", None)  # (HEAD, clean) before the test command
        if not start or not start[1]:  # a tree dirty at the start never becomes a base
            return
        if suite_dirty():  # a dirty checkout never becomes a base
            return
        head = trees.git(".", "rev-parse", "HEAD").strip()
        if head != start[0]:  # HEAD moved during the run: the time belongs to no one commit
            return
        tree = trees.git(".", "rev-parse", "HEAD^{tree}").strip()
        suite_time.record(path, {"repo": str(repo), "commit": head, "tree": tree, "seconds": round(seconds, 1), "host": host, "command": command,
                                 "tests": counts["passed"] + counts["failed"] + counts["skipped"], "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
    except (RuntimeError, OSError, ValueError):
        return


def finish_run(a: argparse.Namespace, label: str, counts: Counts, failures: list[Failure], files: FileCounts, seconds: float, returncode: int, covered: list[str] | bool | None = None) -> int:  # one incident append
    if getattr(a, "defer", False):  # one half of a task cmd= plus leftover run: run_halves writes incidents, ledger and summary once (#1782)
        a.deferred = {"counts": counts, "failures": failures, "files": files, "seconds": seconds, "returncode": returncode, "covered": covered, "output": OUTPUT, "cause": EXIT_CAUSE}
        return 1 if counts["failed"] or not (counts["passed"] or counts["skipped"]) else 0
    suite_time_check(a, label, counts, seconds)  # before the summary: its warning and suite_time go in (#1509)
    items: list[tuple[Any, ...]] = [(f, line, ctx, "test-failure", "open") for f, line, ctx in failures]
    if label == "full" and not ENV_RUN and not EXIT_CAUSE:  # an exit-red run verifies nothing (#1491)
        seen = existing_verified(a.log)
        for f, (ok, bad) in sorted(files.items()):
            ctx = f"run_tests full: {ok} tests pass"
            if ok and not bad and (f, ctx) not in seen:  # set lookup
                items.append((f, 0, ctx, "verified", None))
    add_incidents(a.log, items, a.task)
    if not EXIT_CAUSE:  # a cut-off run closes nothing: a test it never reached is not passing (#1491)
        resolve_passed(a.log, a.task, failures, files, green=not (counts["failed"] or not (counts["passed"] or counts["skipped"])), full=label == "full" and not ENV_RUN, started=getattr(a, "started", None), covered=covered, offset=getattr(a, "log_offset", None), ident=getattr(a, "log_ident", None))  # a green run closes stale failures (#180, #380)
    ct.append_ledger(a.ledger, f"- tests {'record' if RECORDING else ENV_MODE if label == 'full' and ENV_RUN else label} passed={counts['passed']} "
                     f"failed={counts['failed']} skipped={counts['skipped']} "
                     f"seconds={seconds:.1f}")  # the ledger line and the incidents are on disk before the summary a --wait returns on (#1789)
    write_summary(a.summary, label, counts, failures, seconds, files=files, started=getattr(a, "started", None))
    publish_summary(a)
    if not a.run_id and label == "full" and not ENV_RUN and not RECORDING:
        clear_stale_pointer(a.summary, getattr(a, "started", None), CURRENT_RUN_ID, mode="full")
    print(f"{counts['passed']} {counts['failed']} {counts['skipped']} {seconds:.1f}")
    red = counts["failed"] or not (counts["passed"] or counts["skipped"])
    if not STAMP and not RECORDING:  # a run answered from a stamp ran nothing; a record run is no verdict
        try:  # telemetry never changes the exit
            from superlite.core import telemetry
            telemetry.emit("tests", sd=Path(a.summary).parent, mode=ENV_MODE if label == "full" and ENV_RUN else label, passed=counts["passed"], failed=counts["failed"],
                           skipped=counts["skipped"], seconds=round(seconds, 3), task=a.task)
        except BaseException:  # fail open
            pass
    if not red and not RECORDING:
        stamp_unit(getattr(a, "unit_snap", None))
    return 1 if red else 0


if __name__ == "__main__":
    sys.exit(main())
