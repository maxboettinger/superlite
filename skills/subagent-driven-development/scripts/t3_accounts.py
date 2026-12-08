#!/usr/bin/env python3
"""T3 provider instances and Claude accounts: which T3 instance runs which config folder, whether each instance's
wrapper runs the superlite launcher, and how many registry workers of other fleets are live per account.

Library: settings_path(), instances(), instance_for_dir(), account_of_instance(), launcher_problems(), live_counts().
Reads T3's settings.json (`providerInstances.<id>`: `driver`, `enabled`, `config.homePath`, `config.binaryPath`).
"""
# Complexity notation:
# i = provider instances, a = listed accounts, e = registry entries, p = projects, r = rows in one thread list, l = file size
from __future__ import annotations  # O(1)

import json  # O(1)
import os  # O(1)
import sys  # O(1)
from pathlib import Path  # O(1)
from typing import TYPE_CHECKING, Any  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
import t3_client  # noqa: E402 | O(1)
import t3_registry  # noqa: E402 | O(1)

if TYPE_CHECKING:  # O(1)
    from collections.abc import Container, Mapping  # O(1)

LAUNCHER = Path(__file__).resolve().parents[3] / "hooks" / "t3-claude-launch"  # O(1) plugin root is three levels above scripts/
_NAME = "t3-claude-launch"  # O(1) a wrapper that names this runs the launcher


def settings_path() -> Path:  # SUPERLITE_T3_SETTINGS, then $T3CODE_HOME/userdata/settings.json, then $HOME/.t3/userdata/settings.json | O(1)
    env = os.environ.get("SUPERLITE_T3_SETTINGS")  # O(1)
    if env:  # O(1)
        return Path(env)  # O(1)
    home = os.environ.get("T3CODE_HOME")  # O(1)
    if home:  # O(1)
        return Path(home) / "userdata" / "settings.json"  # O(1)
    return Path(os.path.expanduser("~")) / ".t3" / "userdata" / "settings.json"  # O(1)


def _norm(p: str) -> str:  # O(l)
    return os.path.normpath(os.path.expanduser(p))  # O(l)


def _claude_instances(path: str | Path | None) -> dict[str, dict[str, Any]]:  # enabled claudeAgent instances by id; {} when the file is unreadable | O(i + l)
    try:  # O(1)
        data = json.loads(Path(path or settings_path()).read_text(encoding="utf-8"))  # O(l)
        rows = data["providerInstances"]  # O(1)
    except (OSError, ValueError, KeyError, TypeError):  # O(1)
        return {}  # O(1)
    out: dict[str, dict[str, Any]] = {}  # O(1)
    for iid, row in rows.items() if isinstance(rows, dict) else ():  # O(i)
        if isinstance(row, dict) and row.get("driver") == "claudeAgent" and row.get("enabled") is not False:  # O(1)
            cfg = row.get("config")  # O(1)
            out[str(iid)] = cfg if isinstance(cfg, dict) else {}  # O(1)
    return out  # O(i)


def instances(path: str | Path | None = None) -> dict[str, str]:  # claude instance id -> its config folder | O(i + l)
    out: dict[str, str] = {}  # O(1)
    for iid, cfg in _claude_instances(path).items():  # O(i)
        home = cfg.get("homePath")  # O(1)
        out[iid] = _norm(home) if isinstance(home, str) and home else _norm("~/.claude")  # O(1)
    return out  # O(i)


def instance_for_dir(cdir: str, inst: Mapping[str, str] | None = None) -> str | None:  # O(i + l)
    want = _norm(cdir)  # O(l)
    for iid, d in (instances() if inst is None else inst).items():  # O(i)
        if d == want:  # O(1)
            return iid  # O(1)
    return None  # O(1)


def account_of_instance(instance: str, listing: Mapping[str, Any] | None, inst: Mapping[str, str] | None = None) -> str | None:  # the claude-profile name of the instance's folder, else the folder, else None | O(i + a + l)
    d = (instances() if inst is None else inst).get(instance)  # O(i + l)
    if d is None:  # O(1)
        return None  # O(1)
    for a in (listing or {}).get("accounts") or []:  # O(a)
        if isinstance(a, dict) and isinstance(a.get("dir"), str) and _norm(a["dir"]) == d:  # O(l)
            return str(a.get("name") or d)  # O(1)
    return d  # O(1)


def _names_launcher(binary: str, launcher: Path) -> bool:  # the wrapper is the launcher or a file that names it | O(l)
    p = Path(_norm(binary))  # O(l)
    try:  # O(1)
        if p.resolve() == launcher.resolve():  # O(1)
            return True  # O(1)
        return _NAME.encode() in p.read_bytes()  # O(l)
    except OSError:  # O(1)
        return False  # O(1)


def launcher_problems(path: str | Path | None = None, launcher: str | Path | None = None) -> list[str]:  # one line per instance whose wrapper does not run the launcher | O(i * l)
    f = Path(path or settings_path())  # O(1)
    lp = Path(launcher) if launcher else LAUNCHER  # O(1)
    try:  # O(1)
        rows = json.loads(f.read_text(encoding="utf-8"))["providerInstances"]  # O(l)
        if not isinstance(rows, dict):  # O(1)
            raise TypeError(type(rows).__name__)  # O(1)
    except (OSError, ValueError, KeyError, TypeError):  # O(1)
        return [f"{f}: T3 settings are missing or unreadable, so no Claude instance can be checked for {lp}"]  # O(1)
    out: list[str] = []  # O(1)
    claude = _claude_instances(f)  # O(i + l)
    if not claude:  # O(1)
        return [f"{f}: no enabled Claude instance, so no worker can run the launcher {lp}"]  # O(1)
    for iid, cfg in claude.items():  # O(i)
        binary = cfg.get("binaryPath")  # O(1)
        if not isinstance(binary, str) or not binary:  # O(1)
            out.append(f"{iid}: has no binaryPath, so T3 runs claude directly; set it to a wrapper that runs {lp}")  # O(1)
        elif not _names_launcher(binary, lp):  # O(l)
            out.append(f'{iid}: {binary} does not run {lp}; add this line before its exec claude: [ -x "{lp}" ] && exec "{lp}" "$@"')  # O(1)
    return out  # O(i)


def live_counts(own: Container[str], listing: Mapping[str, Any] | None, inst: Mapping[str, str] | None = None) -> dict[str, int]:  # running or waiting registry workers outside OWN, per account | O(e + p * r)
    inst = instances() if inst is None else inst  # O(i + l)
    wanted: dict[str, set[str]] = {}  # O(1) project -> thread ids
    for e in t3_registry.entries():  # O(e)
        proj, thread = (e.get("meta") or {}).get("project"), e.get("thread")  # O(1)
        if e.get("retired") or not proj or not thread or thread in own:  # O(1)
            continue  # O(1)
        wanted.setdefault(str(proj), set()).add(str(thread))  # O(1)
    counts: dict[str, int] = {}  # O(1)
    for proj, threads in wanted.items():  # O(p)
        try:  # O(1)
            rows = t3_client.thread_list(proj)  # O(r) one call per project
        except t3_client.T3Error:  # O(1)
            continue  # O(1) a failing list skips that project
        for row in rows:  # O(r)
            if row.get("threadId") in threads and row.get("status") in ("running", "waiting"):  # O(1)
                acct = account_of_instance(str(row.get("providerInstanceId") or ""), listing, inst)  # O(i + a)
                if acct:  # O(1)
                    counts[acct] = counts.get(acct, 0) + 1  # O(1)
    return counts  # O(p)
