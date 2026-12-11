#!/usr/bin/env python3
"""T3 provider instances and Claude accounts: which T3 instance runs which config folder, whether each instance's
wrapper runs the superlite launcher, and how many registry workers of other fleets are live per account.

Library: settings_path(), instances(), instance_for_dir(), account_of_instance(), launcher_problems(), live_counts().
Reads T3's settings.json (`providerInstances.<id>`: `driver`, `enabled`, `config.homePath`, `config.binaryPath`).
"""
from __future__ import annotations
from superlite.core.harness import PLUGIN_ROOT

import json
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from superlite.backends import t3 as t3_client  # noqa: E402
from superlite.backends import t3_registry  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Container, Mapping

LAUNCHER = PLUGIN_ROOT / "hooks" / "t3-claude-launch"  # plugin root is three levels above scripts/
_NAME = "t3-claude-launch"  # a wrapper that names this runs the launcher


def settings_path() -> Path:  # SUPERLITE_T3_SETTINGS, then $T3CODE_HOME/userdata/settings.json, then $HOME/.t3/userdata/settings.json
    env = os.environ.get("SUPERLITE_T3_SETTINGS")
    if env:
        return Path(env)
    home = os.environ.get("T3CODE_HOME")
    if home:
        return Path(home) / "userdata" / "settings.json"
    return Path(os.path.expanduser("~")) / ".t3" / "userdata" / "settings.json"


def _norm(p: str) -> str:
    return os.path.normpath(os.path.expanduser(p))


def _claude_instances(path: str | Path | None) -> dict[str, dict[str, Any]]:  # enabled claudeAgent instances by id; {} when the file is unreadable
    try:
        data = json.loads(Path(path or settings_path()).read_text(encoding="utf-8"))
        rows = data["providerInstances"]
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for iid, row in rows.items() if isinstance(rows, dict) else ():
        if isinstance(row, dict) and row.get("driver") == "claudeAgent" and row.get("enabled") is not False:
            cfg = row.get("config")
            out[str(iid)] = cfg if isinstance(cfg, dict) else {}
    return out


def instances(path: str | Path | None = None) -> dict[str, str]:  # claude instance id -> its config folder
    out: dict[str, str] = {}
    for iid, cfg in _claude_instances(path).items():
        home = cfg.get("homePath")
        out[iid] = _norm(home) if isinstance(home, str) and home else _norm("~/.claude")
    return out


def instance_for_dir(cdir: str, inst: Mapping[str, str] | None = None) -> str | None:
    want = _norm(cdir)
    for iid, d in (instances() if inst is None else inst).items():
        if d == want:
            return iid
    return None


def account_of_instance(instance: str, listing: Mapping[str, Any] | None, inst: Mapping[str, str] | None = None) -> str | None:  # the claude-profile name of the instance's folder, else the folder, else None
    d = (instances() if inst is None else inst).get(instance)
    if d is None:
        return None
    for a in (listing or {}).get("accounts") or []:
        if isinstance(a, dict) and isinstance(a.get("dir"), str) and _norm(a["dir"]) == d:
            return str(a.get("name") or d)
    return d


def _names_launcher(binary: str, launcher: Path) -> bool:  # the wrapper is the launcher or a file that names it
    p = Path(_norm(binary))
    try:
        if p.resolve() == launcher.resolve():
            return True
        return _NAME.encode() in p.read_bytes()
    except OSError:
        return False


def launcher_problems(path: str | Path | None = None, launcher: str | Path | None = None) -> list[str]:  # one line per instance whose wrapper does not run the launcher
    f = Path(path or settings_path())
    lp = Path(launcher) if launcher else LAUNCHER
    try:
        rows = json.loads(f.read_text(encoding="utf-8"))["providerInstances"]
        if not isinstance(rows, dict):
            raise TypeError(type(rows).__name__)
    except (OSError, ValueError, KeyError, TypeError):
        return [f"{f}: T3 settings are missing or unreadable, so no Claude instance can be checked for {lp}"]
    out: list[str] = []
    claude = _claude_instances(f)
    if not claude:
        return [f"{f}: no enabled Claude instance, so no worker can run the launcher {lp}"]
    for iid, cfg in claude.items():
        binary = cfg.get("binaryPath")
        if not isinstance(binary, str) or not binary:
            out.append(f"{iid}: has no binaryPath, so T3 runs claude directly; set it to a wrapper that runs {lp}")
        elif not _names_launcher(binary, lp):
            out.append(f'{iid}: {binary} does not run {lp}; add this line before its exec claude: [ -x "{lp}" ] && exec "{lp}" "$@"')
    return out


def live_counts(own: Container[str], listing: Mapping[str, Any] | None, inst: Mapping[str, str] | None = None) -> dict[str, int]:  # running or waiting registry workers outside OWN, per account
    inst = instances() if inst is None else inst
    wanted: dict[str, set[str]] = {}  # project -> thread ids
    for e in t3_registry.entries():
        proj, thread = (e.get("meta") or {}).get("project"), e.get("thread")
        if e.get("retired") or not proj or not thread or thread in own:
            continue
        wanted.setdefault(str(proj), set()).add(str(thread))
    counts: dict[str, int] = {}
    for proj, threads in wanted.items():
        try:
            rows = t3_client.thread_list(proj)  # one call per project
        except t3_client.T3Error:
            continue  # a failing list skips that project
        for row in rows:
            if row.get("threadId") in threads and row.get("status") in ("running", "waiting"):
                acct = account_of_instance(str(row.get("providerInstanceId") or ""), listing, inst)
                if acct:
                    counts[acct] = counts.get(acct, 0) + 1
    return counts
