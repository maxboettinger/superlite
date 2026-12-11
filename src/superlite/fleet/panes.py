"""A fleet worker's Herdr pane: account choice, start argv and env, the pane open and its start checks, the signed-out marks, the gh seal and a dead worker's record (W3-B, from fleet, which re-exports every name).

Every fleet module that starts or restarts a pane (fleet, fleet_layer, fleet_lead, fleet_restore, fleet_resume, fleet_remote_worker, t3_spawn) reads these from here, so none of them imports fleet.
"""
from __future__ import annotations
from superlite.core.harness import PLUGIN_ROOT

import contextlib
import io
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence
    from types import ModuleType

from superlite.fleet import wire  # noqa: E402
from superlite.core import accounts as ac  # noqa: E402
from superlite.fleet import state as fs  # noqa: E402
from superlite.backends import herdr as hc  # noqa: E402
from superlite.core import jsonfile  # noqa: E402
from superlite.orchestrator import pool  # noqa: E402
from superlite.orchestrator import routing  # noqa: E402
from superlite.core import run_config  # noqa: E402
from superlite.core import state  # noqa: E402
from superlite.core import usage_limits  # noqa: E402
from superlite.fleet import worker_backend  # noqa: E402

TRUST = "Yes, I trust this folder"


SHELL_PAUSE_S = 3.0


SHELL_MSG = "not an available shell"


CANON_MSG = "terminal is in canonical mode"  # herdr refuses a start line over the tty's canonical-mode line limit before the shell prompt, #1151


SHELL_MSGS = (SHELL_MSG, CANON_MSG)


PASS_THROUGH = ("CLAUDE_CODE_PLUGIN_CACHE_DIR", "GH_CONFIG_DIR")  # GH_CONFIG_DIR: a sealed golden run's empty gh folder reaches the lead and its workers


GH_TOKENS = ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN")


GH_SEAL_FILE = "gh-seal-settings.json"


PLUGIN_ROOT = PLUGIN_ROOT  # the checkout these scripts belong to


def gh_seal_env(base_env: Mapping[str, str], gh_dir: str | None = None) -> dict[str, str]:  # the settings env of a sealed spawner: {} unless it pins GH_CONFIG_DIR; a token it carries is left out
    if not base_env.get("GH_CONFIG_DIR"):
        return {}
    return {**{k: "" for k in GH_TOKENS if not base_env.get(k)}, "GH_CONFIG_DIR": gh_dir or base_env["GH_CONFIG_DIR"],
            "SUPERLITE_FEEDBACK_FILING": "off"}  # a sealed lead and its workers never file feedback on GitHub


def write_gh_seal(sd: str | Path, base_env: Mapping[str, str]) -> Path | None:  # writes the seal settings file through a temp file; None when the spawner is not sealed
    env = gh_seal_env(base_env)
    if not env:
        return None
    p = Path(sd) / GH_SEAL_FILE
    jsonfile.write_atomic(p, json.dumps({"env": env}, indent=2) + "\n", mkdir=False)  # a lead and its workers share the file: never torn
    return p


def plugin_dir(root: str | Path | None = None) -> Path | None:  # the plugin checkout a sealed spawner loads: root or PLUGIN_ROOT when it holds .claude-plugin/plugin.json, else None
    p = Path(root) if root is not None else PLUGIN_ROOT
    return p if (p / ".claude-plugin" / "plugin.json").is_file() else None


SLOW_MSG = "timed out waiting for app response"


LEAN_FLAGS = ("--strict-mcp-config", "--no-chrome", "--disable-slash-commands")


LEAN_DENY = ("Artifact", "ArtifactComments", "ArtifactData", "ListAgents", "ReadNotifications", "ReportFindings")


SCREEN_ROWS = 1000  # spawn reads the whole pane: the fullscreen TUI pins the prompt to the bottom, READY and the trust dialog sit above it


def _pause(s: float) -> None:  # tests swap it
    time.sleep(s)


def _hc_call(name: str, *args: object) -> object:  # a herdr_client function an older double may lack: its result, None when missing or failing
    fn = getattr(hc, name, None)
    if fn is None:
        return None
    try:
        return fn(*args)
    except Exception:  # noqa: BLE001
        return None


def _store_session(sd: str | Path, wid: str, name: str) -> None:  # the agent's Claude session id into its fleet.json record; never raises
    try:
        sid = _hc_call("agent_session", name)
        if not sid:
            return
        with fs.locked(sd):
            data = fs.load(sd)
            if wid in data["workers"]:
                data["workers"][wid]["session"] = sid
                fs.save(sd, data)
    except Exception:  # noqa: BLE001
        pass


def state_rules(argv: Sequence[str], sd: str | Path, role: str) -> list[str]:  # a copy of argv with Read (and, but for writer and research, Edit) rules for the state folder SD in its one --allowedTools list (#1117)
    base = "Read(/" + Path(sd).as_posix() + "/**)"
    rules = [base] if role in ("writer", "research") else [base, "Edit(/" + Path(sd).as_posix() + "/**)"]
    out: list[str] = list(argv)
    new = [r for r in rules if r not in out]
    if not new:
        return out
    if "--allowedTools" in out:  # the list ends at the next argument that starts with --
        i = out.index("--allowedTools") + 1
        while i < len(out) and not out[i].startswith("--"):
            i += 1
        out[i:i] = new
    elif "--disallowedTools" in out:
        i = out.index("--disallowedTools")
        out[i:i] = ["--allowedTools", *new]
    else:
        out += ["--allowedTools", *new]
    return out


def no_shell(text: str | None) -> bool:  # a pane that is not a shell yet: herdr says `not an available shell` (a freed pane) or `terminal is in canonical mode` (#1151)
    return any(m in (text or "") for m in SHELL_MSGS)


def start_on_shell(name: str, pane: str, argv: Sequence[str]) -> str:  # one start; a freed pane, or one whose shell has not drawn its prompt yet (#1151): one pause, one more start
    try:
        hc.start_agent(name, pane, argv)
        return ""
    except hc.HerdrError as e:
        if not no_shell(getattr(e, "message", "")):
            raise
    _pause(SHELL_PAUSE_S)
    try:
        hc.start_agent(name, pane, argv)
    except hc.HerdrError as e:
        e.retried = "; retried once"
        raise
    return "; retried once"


def root_session(base_env: Mapping[str, str]) -> str:  # main's session when this spawner is a batch lead (its PARENT_DIR fleet file's owner_session), else ""; never raises
    parent = base_env.get("SUPERLITE_FLEET_PARENT_DIR")
    if not parent:
        return ""
    try:
        sid = fs.load(parent).get("owner_session")
    except Exception:
        return ""
    return str(sid.strip()) if isinstance(sid, str) and sid.strip() else ""


def worker_env(sd: str | Path, wid: str, agent: str, config_dir: str, base_env: Mapping[str, str]) -> dict[str, str]:
    env = {"SUPERLITE_FLEET_WORKER": wid, "SUPERLITE_FLEET_AGENT": agent,
           "SUPERLITE_STATE_DIR": str(Path(sd).resolve()), "SUPERLITE_FINAL_REVIEW": "off"}
    if not ac.is_default_dir(config_dir, base_env):  # the default dir is chosen by leaving the variable unset
        env["CLAUDE_CONFIG_DIR"] = config_dir
    for k in PASS_THROUGH:
        if base_env.get(k):
            env[k] = base_env[k]
    root = root_session(base_env)
    if root:
        env["SUPERLITE_FLEET_ROOT_SESSION"] = root
    return env


class NoShell(Exception):  # a start whose pane stayed no shell after the pause: the caller starts once more in a fresh pane
    def __init__(self, wid: str, account: str, why: str) -> None:
        super().__init__(why)
        self.wid, self.account, self.why = wid, account, why


class _Slow(Exception):
    """A start that stayed slow on the first try: `spawn` runs it once more on another account."""

    def __init__(self, wid: str, account: str, why: str) -> None:
        super().__init__(why)
        self.wid, self.account, self.why = wid, account, why


class _SignedOut(_Slow):
    """A start that stands on Claude Code's sign-in screen: the account is marked, `spawn` runs it once more on another account."""


SIGNED_OUT_TTL_MS = 900000  # a signed-out account stays out of `choose_account` this long


SIGNED_OUT_WHY = "signed out: Claude Code sign-in screen"


def mark_signed_out(sd: str | Path, account: str) -> None:
    with fs.locked(sd):
        data = fs.load(sd)
        data["signed_out"] = {**(data.get("signed_out") or {}), account: int(time.time() * 1000)}
        fs.save(sd, data)


def signed_out_accounts(sd: str | Path, now_ms: float | None = None) -> set[str]:  # accounts marked within SIGNED_OUT_TTL_MS
    now = int(time.time() * 1000) if now_ms is None else now_ms
    return {a for a, t in (fs.load(sd).get("signed_out") or {}).items() if isinstance(t, (int, float)) and now - t < SIGNED_OUT_TTL_MS}


def _slow(e: hc.HerdrError) -> bool:
    return e.code in ("agent_prompt_stalled", "timeout") or SLOW_MSG in (getattr(e, "message", "") or "")


def _keep(sd: str | Path, wid: str, why: str, screen: str | None, label: str) -> None:
    """Keep the screen of a worker that did not start and log it."""
    if screen is not None:
        d = Path(sd) / "fleet" / "screens"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{wid}.txt").write_text(screen, encoding="utf-8")
    try:
        from superlite.core.stores import incidents as incident_store
        incident_store.append(Path(sd) / "incidents.jsonl", [incident_store.make_entry(
            "fleet.py", 0, f"{label}: {why}"[:150], agent=wid, kind="workaround")])
    except Exception:  # noqa: BLE001
        pass


def _blocked(sd: str | Path, wid: str, account: str, why: str, screen: str | None = None, named: bool = True) -> NoReturn:
    """Print the BLOCKED line, keep the screen, exit 3."""
    _keep(sd, wid, why, screen, "fleet spawn blocked")
    print(f"BLOCKED: {wid} account {account} {why}" if named else f"BLOCKED: {wid} {why}")
    raise SystemExit(3)


def _launch_line(sd: str | Path, wid: str, agent: str, model: str, account: str, pane: str) -> None:
    line = {"ev": "launch", "t": int(time.time() * 1000), "agent_id": wid, "type": f"fleet:{agent}", "model": model, "desc": f"fleet worker {account} pane {pane}"}
    with open(Path(sd) / "metrics.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(line) + "\n")


def _register_pool(sd: str | Path, wid: str, tier: str | None, account: str | None, current: str | None = None, machine: str | None = None, backend: str = "herdr") -> None:
    with fs.locked(sd):  # two parallel spawns must not drop each other's entry; callers hold no fs lock here
        p = Path(sd) / "pool.json"
        data = pool.load(p)
        ag = pool.add(data, wid, tier, current)
        ag.update({"backend": backend, "account": account, **({"machine": machine} if machine else {})})
        pool.save(p, data)


def _pool_drop(sd: str | Path, wid: str) -> None:  # caller already holds fs.locked(sd)
    p = Path(sd) / "pool.json"
    if p.exists():
        data = pool.load(p)
        if pool.remove(data, wid):
            pool.save(p, data)


def _trust_open(screen: str) -> bool:
    """True when the folder trust dialog is on screen and no READY line is (a ready pane that shows the text is not blocked)."""
    return TRUST in screen and not _is_ready(screen)


def _accept_trust(name: str) -> None:
    hc.send_keys(name, ["Down", "Enter"])
    hc.wait_state(name, ["idle"], 60000)


def _is_ready(screen: str) -> bool:
    """True when a screen line is just READY (TUI bullet and box characters aside); the echoed prime prompt does not count."""
    for line in screen.splitlines():
        t = line.strip(" \t\u23fa\u25cf\u2022\u25e6\u00b7\u25aa\u2502\u2503\u256d\u256e\u2570\u256f\u2500\u2501")
        if "prime" in t.lower() and ".md" in t.lower() or "reply" in t.lower():
            continue
        if t == "READY":
            return True
    return False


def choose_account(sd: str | Path, model: str | None, env: Mapping[str, str] | None, avoid: str | Iterable[str] | None = None, lead: bool = False, instances: Mapping[str, str] | None = None) -> tuple[str, str, str]:
    """The account a new worker starts on: (account, its config dir, the claude-profile account other sessions count it on).

    A lead (`lead`, or SUPERLITE_FLEET_ROLE=lead in os.environ) skips accounts at or above `lead_weekly_max` while another is usable.
    INSTANCES (T3 instance id -> config dir) keeps only the accounts whose config dir is one of its values.
    Exit 3 with a `BLOCKED: ...` line when no account has headroom or no config dir is known."""
    sd = Path(sd)
    data = fs.load(sd)
    usage, listing = ac.read_usage(env), ac.read_listing(env)
    entries = data.get("accounts") or [a["name"] for a in (usage.get("accounts") or listing.get("accounts") or [])] or ["current"]
    skip = {avoid} if isinstance(avoid, str) else set(avoid or ())  # a str is one name
    entries = [e for e in entries if ac.entry_name(e) not in skip]  # the accounts of a slow first try or a signed-out pair
    if instances is not None:  # a T3 worker runs on an account that has an instance
        dirs = {os.path.normpath(os.path.expanduser(d)) for d in instances.values()}
        entries = [e for e in entries if (cd := ac.account_dir(listing, e, env)) is not None and os.path.normpath(os.path.expanduser(cd)) in dirs]
    out = signed_out_accounts(sd)
    entries = [e for e in entries if ac.entry_name(e) not in out]  # accounts that showed the sign-in screen lately
    lim = usage_limits.active()  # accounts a lead stopped on a usage limit, until their reset (#1692)
    alias = ac.aliases(listing, entries, env)  # `current` and config dir entries -> the claude-profile account they use; the limit file names the profile account
    kept = [e for e in entries if ac.entry_name(e) not in lim and alias.get(ac.entry_name(e), ac.entry_name(e)) not in lim]
    if len(kept) != len(entries):
        print(usage_limits.status_line(), file=sys.stderr)
    entries = kept
    allowed = [ac.entry_name(e) for e in entries]  # config dir paths go by basename
    entry_of = {ac.entry_name(e): e for e in entries}
    own = {fs.name_of(sd, k, v) for k, v in data["workers"].items()} | {str(v["thread"]) for v in data["workers"].values() if v.get("backend") == "t3" and v.get("thread")}  # herdr agents and T3 threads of this run: counted below from fleet.json, not from the agent list
    machine = worker_backend.live_by_account(own, hc)  # live workers of every other session on the machine: account -> count; no herdr agent list counts this run only
    running = {}  # live workers of this run per account: a stopped or blocked worker holds no pane
    for v in data["workers"].values():
        if v.get("state") not in ("stopped", "blocked"):
            base = (v.get("account") or "").split("@")[0] or v.get("account")  # a remote record holds `account@label`: it counts on the account
            running[base] = running.get(base, 0) + 1
    for n in allowed:
        if machine.get(alias.get(n, n)):  # accounts nobody else uses stay out of the dict
            running[n] = running.get(n, 0) + machine[alias.get(n, n)]
    lead = lead or os.environ.get("SUPERLITE_FLEET_ROLE") == "lead"
    limit, over = None, {}  # account -> weekly_all percent, for the accounts at or above the lead cap
    if lead:
        from superlite.core import config as core_config  # noqa: PLC0415
        from superlite.orchestrator import history  # noqa: PLC0415
        limit = core_config.machine_cfg(history.home())["lead_weekly_max"]
    if limit is not None:
        by = {u.get("name"): u for u in usage.get("accounts") or []}
        over = {n: ac._pct(by[alias.get(n, n)], "weekly_all") for n in allowed if alias.get(n, n) in by and ac._pct(by[alias.get(n, n)], "weekly_all") >= limit}
    ok = [n for n in allowed if n not in over]
    account = ac.pick_account(usage, ok, running, model, alias)
    if account is None:  # a path entry or `current` unknown to the usage report has no usage data, not a verdict; an aliased one has, and it said no
        known = {u.get("name") for u in usage.get("accounts") or []}
        account = next((ac.entry_name(e) for e in entries if ac.entry_name(e) in ok and (ac.is_path(e) or e == "current") and ac.entry_name(e) not in known and ac.entry_name(e) not in alias), None)
    if account is None and over:  # every usable account is at the cap: the plain pick, with a note
        account = ac.pick_account(usage, allowed, running, model, alias)
        if account is not None and account in over:
            print(f"{account}: weekly_all {over[account]:g}% >= lead_weekly_max {limit:g}%; no account under it", file=sys.stderr)
    if account is not None:  # one stderr line naming the accounts left out and why (#909)
        line = ac.skip_line(usage, allowed, model, alias, sorted(out))
        if line:
            print(line, file=sys.stderr)
    if account is None:
        why = ac.reasons(usage, allowed, model, alias)
        unread = bool(why) and not out and all(r.split(": ", 1)[-1].startswith("usage unreadable") for r in why)  # #917
        print("BLOCKED: usage unreadable for every account (claude-profile usage failed); rerun when sl accounts shows a reading" if unread else "BLOCKED: no account with headroom")
        for r in why:
            print(r)
        for n in sorted(out):
            print(f"{n}: signed out (Claude Code sign-in screen)")
        raise SystemExit(3)
    cdir = ac.account_dir(listing, entry_of.get(account, account), env)
    if cdir is None:
        hint = "" if listing.get("accounts") else " (claude-profile list unavailable; pass a config dir path instead)"
        print(f"BLOCKED: no config dir for account {account}{hint}")
        raise SystemExit(3)
    return account, cdir, alias.get(account, account)


def open_pane(sd: str | Path, wid: str, cwd: str, env: Mapping[str, str], record: dict[str, Any], machine: str | None = None) -> str:
    """Open the pane of worker `wid` (workspace, split or tab), save `record` plus its pane id as the worker, return the pane id.

    With `machine` the pane opens inside `hc.on(machine)`, in that machine's own workspace (`machines.<label>` in fleet.json),
    split from the newest open pane of that machine's workers only; a local spawn never splits from a remote pane.
    A HerdrError propagates; the caller reports it."""
    sd = Path(sd)
    with fs.locked(sd), (hc.on(machine) if machine else contextlib.nullcontext()):  # older doubles have no `on` | # layout decision and herdr call are one step; fs write helpers lock too, so save directly
        data = fs.load(sd)
        pane = ""  # set on every path that leaves the loop
        for attempt in (0, 1):  # a split from a pane closed outside fleet fails once; the retry uses another pane
            live = [v for v in data["workers"].values() if v.get("state") != "stopped" and v.get("machine") == machine]  # this machine's workers only
            src = [v["pane_id"] for v in live if v.get("pane_id") and v.get("state") != "blocked"]  # panes still open; a T3 worker has none (#1641)
            slot = (data.get("machines") or {}).get(machine) or {} if machine else data  # where this machine's workspace id is kept
            if not slot.get("workspace_id") or not src:
                ws, pane = hc.create_workspace(data.get("label") or "sl:fleet", cwd, env)
                if machine:
                    data.setdefault("machines", {})[machine] = {"workspace_id": ws, "root_pane": pane}
                else:
                    data.update({"workspace_id": ws, "root_pane": pane})
                break
            bad, how = src[-1], "tab"  # the pane a failing herdr call points at: the layout read first, then the split
            try:
                panes = [x for x in hc.pane_layout(src[-1]) if x["pane_id"] in src]  # the tab of the newest open pane, minus panes that are not this run's
                how, at = fs.place(panes)
                if how != "tab":
                    bad = at
                    assert at is not None  # place returns a pane for every direction but "tab"
                    pane = hc.split_pane(at, how, cwd, env)
            except hc.HerdrError:
                if attempt:
                    raise
                for k, v in data["workers"].items():  # the pane is dead: stop its worker, drop it from the pool
                    if v.get("pane_id") == bad and v.get("state") != "stopped" and v.get("machine") == machine:
                        v.update({"state": "stopped", "task": None})
                        _pool_drop(sd, k)  # we hold fs.locked(sd); pool.json uses the same lock
                fs.save(sd, data)
                continue
            if how == "tab":  # a full or short tab: the next worker opens a new one in the same workspace
                pane = hc.create_tab(slot["workspace_id"], cwd, env)[1]
            break
        data["workers"][wid] = {**record, "pane_id": pane}
        fs.save(sd, data)
    return pane


def _retry_account(sd: str | Path, model: str, env: Mapping[str, str] | None, avoid: str, lead: bool = False, instances: Mapping[str, str] | None = None) -> tuple[str, str, str]:  # another account than `avoid`, else the same one
    inst: dict[str, Any] = {} if instances is None else {"instances": instances}  # only a set filter is passed on, so a plain double of choose_account still fits
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            return choose_account(sd, model, env, avoid={avoid}, lead=lead, **inst)
    except SystemExit as e:  # no other account has headroom
        if e.code != 3:
            raise
    return choose_account(sd, model, env, lead=lead, **inst)


def claude_json(config_dir: str, env: Mapping[str, str] | None = None) -> Path:  # the .claude.json of a worker account: next to the default dir's home, else inside the dir
    base = os.environ if env is None else env
    if ac.is_default_dir(config_dir, base):
        return Path(base.get("HOME") or os.path.expanduser("~")) / ".claude.json"
    return Path(config_dir) / ".claude.json"


def lean_argv(argv: Sequence[str], mcp_config: str | Path | None = None, deny: Iterable[str] = ()) -> list[str]:  # a copy of argv with the lean flags before the deny list and the lean names added to it, each once
    a = list(argv)
    flags = [f for f in LEAN_FLAGS if f not in a]
    if mcp_config and "--mcp-config" not in a:  # the servers the worker keeps (#576)
        at = flags.index("--strict-mcp-config") + 1 if "--strict-mcp-config" in flags else len(flags)
        flags[at:at] = ["--mcp-config", str(mcp_config)]
    extra = [*LEAN_DENY, *(d for d in deny if d not in LEAN_DENY)]
    if "--disallowedTools" not in a:
        return a + flags + ["--disallowedTools", *extra]
    i = a.index("--disallowedTools")
    j = next((k for k in range(i + 1, len(a)) if a[k].startswith("--")), len(a))  # the deny list ends at the next option
    names = [n for n in extra if n not in a[i + 1:j]]
    return a[:i] + flags + a[i:j] + names + a[j:]


def _live_names() -> set[str]:  # names of the live herdr agents on this machine; no agent list: none
    try:
        return {n for x in hc.agents() if (n := x.get("name"))}
    except hc.HerdrError:
        return set()


def with_model(argv: Sequence[str], model: str) -> list[str]:  # a copy of argv pinned to `model`: replace the value of --model, else insert after --agent NAME, else prepend
    out = list(argv)
    if "--model" in out and out.index("--model") + 1 < len(out):
        out[out.index("--model") + 1] = model
    elif "--agent" in out and out.index("--agent") + 1 < len(out):
        i = out.index("--agent") + 2
        out[i:i] = ["--model", model]
    else:
        out[:0] = ["--model", model]
    return out


def worker_spec(sd: str | Path, plan: str | Path, tier: str | None, project: str | Path, cfg: dict[str, Any] | None, env: Mapping[str, str] | None, role: str, after: _Slow | NoShell | None, output: str | None = None, brief: bool = False, plain: bool = True, web: bool = False, instances: Mapping[str, str] | None = None) -> dict[str, Any]:  # everything a worker needs before a pane or thread exists: account, ids, env, argv, record
    from superlite.fleet import roles as fleet_roles  # noqa: E402
    sd = Path(sd)
    base = dict(os.environ) if env is None else env
    cfg = cfg or routing.load_cfg()
    launch = fleet_roles.launch(role, tier, cfg, output=output, web=web)  # a ValueError (unknown role or tier) reaches `main`
    agent, model = launch["agent"], launch["model"]
    pool_tier = model  # the routing tier the pool files the worker under, whatever the run config pins
    prime = "prime-haiku.md" if model == "haiku" else "prime.md"
    if launch["prime"] and not (sd / prime).is_file() and brief:  # a brief-only task outside a plan run: no prime, one turn, no pool
        launch = fleet_roles.launch(role, tier, cfg, output=output, brief=True, web=web)
    if launch["prime"] and not (sd / prime).is_file():  # no pane, account or worker id for a worker that cannot read its prime
        flag = "--tier haiku " if model == "haiku" else ""
        more = ", or pass --brief FILE for a brief-only task outside a plan run" if plain else ""
        print(f"BLOCKED: no {sd.resolve() / prime}; run build_prime {flag}--plan PLAN first{more}")
        raise SystemExit(3)
    solo = role == "implementer" and not launch["prime"]
    fresh = isinstance(after, NoShell)
    tail = "" if after is None else f"; retried in a fresh pane after {after.wid}" if fresh else f"; retried after {after.wid} on {after.account}"
    rcfg = run_config.active(sd, project)  # the run's snapshot, else the layered default
    pin = rcfg["workers"].get(role)  # a per-role model of the run config
    if pin:
        model = pin  # the prime file above was chosen from the tier's own model
    inst: dict[str, Any] = {} if instances is None else {"instances": instances}
    account, cdir, shared = choose_account(sd, model, base, **inst) if after is None or fresh else _retry_account(sd, model, base, after.account, instances=instances)
    if fresh:
        print(f"{after.wid} {after.why}; retrying in a fresh pane", file=sys.stderr)
    elif after is not None:
        print(f"{after.wid} account {after.account} {after.why}; retrying on account {account}", file=sys.stderr)
    wid = fs.next_id(sd)
    name = fs.agent_name(sd, wid, taken=_live_names())  # herdr rejects `W1`; every herdr agent call below uses this name
    wenv = {**worker_env(sd, wid, agent, cdir, base), **fleet_roles.env(role)}
    if rcfg["cache_ttl"].get("workers"):
        wenv["CLAUDE_CODE_PROMPT_CACHE_TTL"] = rcfg["cache_ttl"]["workers"]
    cwd = str(project)
    kept, names, path = {}, [], None
    try:  # a lookup or check error never stops a spawn: the worker stays lean (#576)
        from superlite.fleet import mcp as fleet_mcp  # noqa: E402
        from superlite.fleet import mcp_check  # noqa: E402
        found, notes = fleet_mcp.servers(role, project, claude_json(cdir, base))
        for n, d in found.items():
            why = mcp_check.check(n, d, sd, project)
            if why:
                notes.append(f"mcp: {n} left out: {why}")
            else:
                kept[n] = d
        for note in notes:
            print(f"{wid} {note}", file=sys.stderr)
        names = sorted(kept)
        path = fleet_mcp.write_config(sd, kept) if names else None
    except Exception as e:  # noqa: BLE001
        kept, names, path = {}, [], None
        print(f"{wid} mcp: none: {e}", file=sys.stderr)
    argv = lean_argv(with_model(launch["argv"], pin) if pin else launch["argv"], path, fleet_mcp.deny(names) if names else ())  # # ty: ignore[possibly-unresolved-reference]  # names is non-empty only after the import above
    argv = fleet_roles.skills_read(argv, project=project)  # the plugin skill files are readable (#905)
    seal = write_gh_seal(sd.resolve(), base)
    if seal is not None:
        argv += ["--settings", str(seal)]
        if plugin_dir() is not None:
            argv += ["--plugin-dir", str(plugin_dir())]
    note = fleet_mcp.usage_note(names, project) if names else ""  # # ty: ignore[possibly-unresolved-reference]  # names is non-empty only after the import above
    if note:
        argv += ["--append-system-prompt", note]
    try:  # a state dir outside the project (a worktree run) is not readable by default
        sd.resolve().relative_to(Path(project).resolve())
    except ValueError:
        if state.private(sd):  # a private folder gets rules, so Claude Code shows no trust dialog (#1117)
            argv = state_rules(argv, sd.resolve(), role)
        else:
            argv += ["--add-dir", str(sd.resolve())]
    record = {"name": name, "account": account, "agent": agent, "tier": tier or model, "model": model, "state": "starting", "task": None, "role": role, "one_turn": launch["one_turn"],
              "run_config": rcfg["id"], "launch": {"argv": argv, "env": wenv, "cwd": cwd}}
    if solo:
        record["brief_only"] = True
    if names:
        record["mcp"] = names
    return {"wid": wid, "name": name, "account": account, "cdir": cdir, "shared": shared, "agent": agent, "model": model, "effort": launch["effort"], "launch": launch, "argv": argv, "wenv": wenv, "cwd": cwd, "record": record, "names": names, "note": note, "prime": prime, "solo": solo, "pool_tier": pool_tier, "tail": tail}


def slash_commands(w: dict[str, Any]) -> bool:  # whether the worker's agent takes slash commands (#930)
    argv = (w.get("launch") or {}).get("argv")
    if isinstance(argv, list):
        return "--disable-slash-commands" not in argv
    return bool(w.get("role") == "lead")  # older records: only a lead keeps slash commands


def agent_gone(name: str, client: ModuleType | None = None) -> bool:  # True only when herdr says the agent does not exist; any other failure is unknown, so False
    c = client or hc
    try:
        c.agent_state(name)
    except Exception as e:  # noqa: BLE001
        return bool(getattr(e, "code", None) == "agent_not_found")
    return False


def _tel_worker_stop(sd: str | Path, w: dict[str, Any], status: str) -> None:  # one agent_stop line (DEAD or STOPPED) for a fleet worker; never raises
    try:
        from superlite.core import telemetry  # noqa: PLC0415
        m = re.match(r"T\d+", str(w.get("task") or ""))
        busy = w.get("state") == "busy" and w.get("sent")
        dur = round((wire.now_ms() - w["sent"]) / 1000, 1) if busy else None
        telemetry.emit("agent_stop", sd=sd, task=m.group(0) if m else None, role=w.get("role") or "implementer", model=w.get("model") or w.get("tier"), effort=None, account=w.get("account"), machine=w.get("machine") or None, duration_s=dur, tokens=None, cost_usd=None, tool_calls=None, status=status, agent_session=w.get("session"))
    except BaseException:  # noqa: BLE001 | a telemetry failure never changes the state change
        pass


def mark_dead(sd: str | Path, wid: str) -> None:  # stopped, dead, off the pool; no pane is closed; one agent_stop DEAD line on the first transition
    sd = Path(sd)
    with fs.locked(sd):
        data = fs.load(sd)
        w = data["workers"].get(wid)
        if w is None:
            return
        before = dict(w)
        w.update({"state": "stopped", "dead": True, "was": w.get("was") if w.get("dead") else w.get("state"), "last_task": w.get("task") or w.get("last_task"), "task": None})
        fs.save(sd, data)
        _pool_drop(sd, wid)
    if not before.get("dead"):
        _tel_worker_stop(sd, before, "DEAD")


def respawn_hint(sd: str | Path, wid: str, plan: str | Path | None = None) -> str:  # the `sl fleet spawn` line that starts a fresh worker like WID; KeyError for an unknown worker
    w = fs.load(Path(sd))["workers"][wid]
    role = w.get("role") or "implementer"
    parts = ["sl fleet spawn"]
    if role != "implementer":
        parts.append(f"--role {role}")
    if w.get("tier") and role in ("implementer", "fixer", "research"):  # other roles take no --tier
        parts.append(f"--tier {w['tier']}")
    if w.get("brief"):
        parts.append(f"--brief {w['brief']}")
    parts.append(f"--plan {plan or sd}")
    return " ".join(parts)


_INFLIGHT = {}  # the worker `_spawn` has a pane for and has not finished: sd, wid, pane


def _inflight(sd: str | Path, wid: str, pane: str, machine: str | None = None, project: str | Path | None = None, name: str | None = None) -> None:  # the one entry of the worker a spawn has a pane for; a remote one names its machine and project
    _INFLIGHT.clear()
    _INFLIGHT.update(sd=sd, wid=wid, pane=pane)
    if machine:
        _INFLIGHT.update(machine=machine, project=str(project), name=name)
