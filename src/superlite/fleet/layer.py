#!/usr/bin/env python3
"""Layer runner: one test layer (headless, tui, evals, bench) in a Herdr shell pane, on the account with the most headroom.

    fleet_layer.py --layer headless|tui|evals|bench [--plan P]

Prints `Wn layer-<L> started account=<a> pane=<p>`. The pane's shell runs `scripts/test_layers.py run <L>`, writes
`<sd>/fleet/layers/<Wn>-<L>.log` and, when it ends, the exit code to `<Wn>-<L>.exit`; `result` reads both for `fleet wait`.
The shell first writes its own pid to `<Wn>-<L>.pid`; `alive` reads it so a restore can tell a dead layer run.
Exit 2 for a bad layer or a missing scripts/test_layers.py, 3 with a `BLOCKED: ...` line when no pane can be opened.
"""

from __future__ import annotations

import argparse
import os
import shlex
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from superlite.core import accounts as ac  # noqa: E402
from superlite.fleet import panes  # noqa: E402
from superlite.fleet import state as fs  # noqa: E402
from superlite.backends import herdr as hc  # noqa: E402
from superlite.core import state  # noqa: E402
from superlite.backends.herdr import HerdrError  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Sequence

LAYERS = ("headless", "tui", "evals", "bench")
LAST_MAX = 200  # longest `last` line


def _dir(sd: str | Path) -> Path:
    return Path(sd) / "fleet" / "layers"


def _files(sd: str | Path, wid: str, layer: str) -> tuple[Path, Path]:
    d = _dir(sd)
    return d / f"{wid}-{layer}.log", d / f"{wid}-{layer}.exit"


def _pid_file(sd: str | Path, wid: str, layer: str) -> Path:
    return _dir(sd) / f"{wid}-{layer}.pid"


def alive(sd: str | Path, wid: str, w: dict[str, Any]) -> bool | None:
    """Whether the layer shell of worker `wid` still runs: True or False by its pid file, None when there is none or it is unreadable."""
    try:
        pid = int(_pid_file(sd, wid, w.get("layer", "")).read_text().strip())
    except (OSError, ValueError):
        return None
    if pid <= 0:
        return None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return None
    return True


def run(sd: str | Path, layer: str, root: str | Path, env: dict[str, str] | None = None) -> dict[str, Any]:
    sd = Path(sd)  # as given, never resolved: main passes a resolved one
    if layer not in LAYERS:
        raise ValueError(f"unknown layer {layer} ({', '.join(LAYERS)})")
    script = Path(root) / "scripts" / "test_layers.py"
    if not script.is_file():
        raise FileNotFoundError(f"no scripts/test_layers.py in {root}")
    base = dict(os.environ) if env is None else env
    account, cdir, _ = panes.choose_account(sd, None, base)  # its SystemExit(3) passes through
    pane_env = {}  # a layer's own e2e Claude sessions must not look like fleet workers: only the account and pass-through
    if not ac.is_default_dir(cdir, base):  # the default dir is chosen by leaving the variable unset
        pane_env["CLAUDE_CONFIG_DIR"] = cdir
    for k in panes.PASS_THROUGH:
        if base.get(k):
            pane_env[k] = base[k]
    wid = fs.next_id(sd)
    record = {"role": "layer", "layer": layer, "account": account, "agent": None, "tier": None, "one_turn": True,
              "state": "busy", "task": f"layer-{layer}", "sent": int(time.time() * 1000)}
    log, ex = _files(sd, wid, layer)
    log.parent.mkdir(parents=True, exist_ok=True)
    ex.unlink(missing_ok=True)  # a stale exit file would read as finished
    pidf = _pid_file(sd, wid, layer)
    pidf.unlink(missing_ok=True)  # a stale pid would read as a live shell
    q = shlex.quote
    command = f"echo $$ > {q(str(pidf))}; cd {q(str(root))} && {q(sys.executable)} -u scripts/test_layers.py run {layer} > {q(str(log))} 2>&1; echo $? > {q(str(ex))}"
    try:
        pane = panes.open_pane(sd, wid, str(root), pane_env, record)
    except HerdrError as e:
        print(f"BLOCKED: {wid} layer {layer} {e}")
        raise SystemExit(3)
    try:
        hc.run_in_pane(pane, command)
    except HerdrError as e:
        try:  # the shell pane stays open otherwise
            hc.close_pane(pane)
        except HerdrError:
            pass
        try:  # the pane is open and registered: a busy record nobody finishes would hold its account for good
            fs.set_state(sd, wid, "blocked")
        except KeyError:
            pass
        print(f"BLOCKED: {wid} layer {layer} {e}")
        raise SystemExit(3)
    return {"id": wid, "account": account, "pane_id": pane, "layer": layer, "log": str(log), "exit": str(ex)}


def result(sd: str | Path, wid: str, w: dict[str, Any]) -> dict[str, Any] | None:
    """The finished layer of worker `wid` as {"status": GREEN|RED, "exit", "last", "log"}, or None while it still runs."""
    log, ex = _files(sd, wid, w.get("layer", ""))
    try:  # a missing or half-written (empty) exit file reads as still running
        code = int(ex.read_text().strip())
    except (OSError, ValueError):
        return None
    last = "(no log)"
    try:
        lines = [x.strip() for x in log.read_text(errors="replace").splitlines() if x.strip()]
        if lines:
            last = lines[-1][:LAST_MAX]
    except OSError:
        pass
    return {"status": "GREEN" if code == 0 else "RED", "exit": code, "last": last, "log": str(log)}


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="fleet_layer.py")
    p.add_argument("--layer", required=True)
    p.add_argument("--plan")
    a = p.parse_args(sys.argv[1:] if argv is None else list(argv))
    sd = Path(state.resolve(a.plan)).resolve()
    root = Path(state.git_root(sd) or sd.parent)
    try:
        r = run(sd, a.layer, root)
    except (ValueError, FileNotFoundError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(f"{r['id']} layer-{r['layer']} started account={r['account']} pane={r['pane_id']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
