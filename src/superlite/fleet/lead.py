"""Spawn a batch lead: a fleet worker of main's run, role `lead`, in its own worktree with its own run state.

Not a CLI. `backlog_run` calls `spawn_lead`. A lead gets no prime and no pool entry; its brief arrives as the first message.
A lead starts with `--autocompact` set to main's window (`main_window`, #464). A start that stays slow is retried once on another account (#454).
A pane still no shell after that retry is closed and the lead starts once more in a fresh pane (#551).
A folder trust dialog still open after a successful start is accepted (#514).
The lead's fleet.json record carries `launch` ({argv, env, cwd}: the exact start, #577) and `session` (its Claude session id, when herdr reports one) so `fleet restore` can resume it.
A lead whose spawner pins GH_CONFIG_DIR (a sealed golden run) starts with `--settings <lead state>/gh-seal-settings.json`, whose env clears each GitHub token variable the spawner lacks and pins GH_CONFIG_DIR, since a pane's shell profile or a Claude settings env would beat the herdr --env value (#1041).
A sealed lead also starts with `--plugin-dir <the checkout whose scripts spawn it>` (when it holds .claude-plugin/plugin.json), so a golden run, also on `--machine M`, runs the commit under test rather than the plugin installed on the machine (#1051).
"""
from __future__ import annotations
import importlib
from superlite.core.harness import SCRIPTS
import json
import os
import shutil
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from superlite.fleet import panes  # noqa: E402
from superlite.fleet import io as fleet_io  # noqa: E402
from superlite.core import run_config  # noqa: E402
from superlite.core.jsonfile import read_json  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence


NoShell = panes.NoShell  # moved to fleet.panes: workers retry in a fresh pane too


DEFAULT_WINDOW = 400000  # the window /superlite:setup offers
OWNER_WAIT_S = 5.0  # how long a stopped lead's session may take to end before its run is kept open (#1418)
_sleep = time.sleep  # tests replace it
GH_TOKENS = panes.GH_TOKENS  # the seal helpers live in fleet.py beside PASS_THROUGH (#1049)
GH_SEAL_FILE = panes.GH_SEAL_FILE
PLUGIN_ROOT = panes.PLUGIN_ROOT
gh_seal_env = panes.gh_seal_env
write_gh_seal = panes.write_gh_seal
plugin_dir = panes.plugin_dir


def _pos(v: object) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else None


def main_window(env: Mapping[str, str], model: str) -> int:  # main's auto-compact window: env variable, user settings, model settings, else the default
    try:
        n = _pos(int(env.get("CLAUDE_CODE_AUTO_COMPACT_WINDOW", "")))
    except ValueError:
        n = None
    if n:
        return n
    cdir = env.get("CLAUDE_CONFIG_DIR")
    path = Path(cdir) / "settings.json" if cdir else Path(env.get("HOME") or Path.home()) / ".claude" / "settings.json"
    data = read_json(path)
    if not isinstance(data, dict):
        return DEFAULT_WINDOW
    n = _pos(data.get("autoCompactWindow"))
    if n:
        return n
    ms = data.get("modelSettings")
    if isinstance(ms, dict):
        for key in sorted(ms):
            if model in key and isinstance(ms[key], dict) and _pos(ms[key].get("autoCompactWindow")):
                window: int = ms[key]["autoCompactWindow"]
                return window
    return DEFAULT_WINDOW


def lead_argv(sl_path: str | Path, model: str, window: int | None = None, effort: str | None = None, deny: Iterable[str] | None = None, mcp_config: str | Path | None = None, ship: bool = True, settings: str | Path | None = None, plugin_dir: str | Path | None = None) -> list[str]:
    argv = ["--model", model] + (["--effort", effort] if effort else [])
    argv += ["--permission-mode", "auto"]
    if settings:  # a sealed lead's gh seal file (#1041)
        argv += ["--settings", str(settings)]
    if plugin_dir:  # a sealed lead loads the plugin of the commit under test (#1051)
        argv += ["--plugin-dir", str(plugin_dir)]
    if ship:  # a plan lead never ships: main decides the integration (#906)
        from superlite.core import ship_tool
        tool = ship_tool.name()
        argv += ["--allowedTools", *([f"Bash({tool} ship *)"] if tool else []), f"Bash({sl_path} backlog ship *)"]
    if deny is not None or mcp_config:  # a lean start: only the servers named, no browser bridge
        argv += ["--strict-mcp-config"] + (["--mcp-config", str(mcp_config)] if mcp_config else []) + ["--no-chrome"]
    argv += ["--disallowedTools", "AskUserQuestion", *dict.fromkeys(d for d in (deny or []) if d != "AskUserQuestion")]
    if window is not None:
        argv += ["--autocompact", f"{window // 1000}k" if window % 1000 == 0 else str(window)]
    return argv


def lead_env(main_sd: str | Path, lead_sd: str | Path, wid: str, config_dir: str, base_env: Mapping[str, str], accounts: Sequence[str], ttl: str | None = None) -> dict[str, str]:
    env = {"SUPERLITE_FLEET_WORKER": wid, "SUPERLITE_FLEET_AGENT": "lead", "SUPERLITE_FLEET_ROLE": "lead",
           "SUPERLITE_STATE_DIR": str(Path(lead_sd).resolve()), "SUPERLITE_FLEET_PARENT_DIR": str(Path(main_sd).resolve()),
           "CLAUDE_CODE_ENABLE_PROMPT_SUGGESTION": "0"}
    from superlite.gitops import trees  # noqa: PLC0415
    env["SUPERLITE_DISK_FLOOR_MIN_GB"] = f"{trees.floor_of(base_env):g}"  # the floor main started the lead with: the lead cannot lower it (#1374)
    if ttl:  # the lead's main-conversation cache TTL, set explicitly
        env["CLAUDE_CODE_PROMPT_CACHE_TTL"] = ttl
    if accounts:
        env["SUPERLITE_FLEET_ACCOUNTS"] = ",".join(accounts)
    if not panes.ac.is_default_dir(config_dir, base_env):
        env["CLAUDE_CONFIG_DIR"] = config_dir
    for k in panes.PASS_THROUGH:
        if base_env.get(k):
            env[k] = base_env[k]
    return env


def _lead_mcp(rc: dict[str, Any], wid: str, worktree: str | Path, lsd: str | Path, cdir: str, base: Mapping[str, str]) -> str | Path | None:  # the --mcp-config path for the servers the lead keeps, or None; never raises
    want = rc["lead"].get("mcp")
    if not want:
        return None
    try:  # an MCP error never stops a lead: it starts lean
        from superlite.fleet import mcp as fleet_mcp  # noqa: E402
        from superlite.fleet import mcp_check  # noqa: E402
        cj = panes.claude_json(cdir, base)
        found, notes = fleet_mcp.servers("implementer", worktree, cj) if want == "project" else fleet_mcp.named(list(want), worktree, cj)
        kept = {}
        for n, d in found.items():
            why = mcp_check.check(n, d, lsd, worktree)
            if why:
                notes.append(f"mcp: {n} left out: {why}")
            else:
                kept[n] = d
        for note in notes:
            print(f"{wid} {note}", file=sys.stderr)
        return fleet_mcp.write_config(lsd, kept) if kept else None
    except Exception as e:  # noqa: BLE001
        print(f"{wid} mcp: none: {e}", file=sys.stderr)
        return None


def _record_session(main_sd: str | Path, wid: str, session: str) -> None:
    with panes.fs.locked(main_sd):
        data = panes.fs.load(main_sd)
        if wid in data["workers"]:
            data["workers"][wid]["session"] = session
            panes.fs.save(main_sd, data)


def release_run(lsd: str | Path) -> str | None:  # hand the lead's run folder over (#1367): the released owner's session id, or None
    """None without an owner, or while another session that owns lsd still runs; never raises for those."""
    from superlite.orchestrator import orchestrator  # lazy
    from superlite.core import state  # lazy
    owner = state.owner(lsd)
    if owner is None or orchestrator.alive_owner(Path(lsd)):
        return None
    state.unbind(lsd, owner)
    return owner


def spawn_lead(main_sd: str | Path, worktree: str | Path, model: str | None = None, env: Mapping[str, str] | None = None, rc: dict[str, Any] | None = None, plan: str | Path | None = None, ship: bool = True) -> dict[str, Any]:
    base = dict(os.environ) if env is None else env
    rc = rc or run_config.resolve()
    model = model or rc["lead"]["model"]
    try:
        return _spawn_lead(main_sd, worktree, model, base, None, rc, plan, ship)
    except (panes._Slow, NoShell) as first:
        return _spawn_lead(main_sd, worktree, model, base, first, rc, plan, ship)


def _spawn_lead(main_sd: str | Path, worktree: str | Path, model: str, base: Mapping[str, str], after: panes._Slow | panes.NoShell | None, rc: dict[str, Any], plan: str | Path | None = None, ship: bool = True) -> dict[str, Any]:
    fs, hc = panes.fs, panes.hc
    main_sd, worktree = Path(main_sd), Path(worktree)
    fresh = isinstance(after, NoShell)
    tail = "" if after is None else f"; retried in a fresh pane after {after.wid}" if fresh else f"; retried after {after.wid} on {after.account}"
    account, cdir, shared = panes.choose_account(main_sd, model, base, lead=True) if after is None or fresh else panes._retry_account(main_sd, model, base, after.account, lead=True)
    if fresh:
        print(f"{after.wid} {after.why}; retrying in a fresh pane", file=sys.stderr)
    elif after is not None:
        print(f"{after.wid} account {after.account} {after.why}; retrying on account {account}", file=sys.stderr)
    wid = fs.next_id(main_sd)
    name = fs.agent_name(main_sd, wid, root=worktree, ident="lead", taken=panes._live_names())
    worktree.mkdir(parents=True, exist_ok=True)
    lsd = worktree / ".superlite"
    lsd.mkdir(parents=True, exist_ok=True)
    released = release_run(lsd)  # the lead's first `orchestrator set` must own it (#1367)
    if released:
        print(f"lead run {lsd}: released from session {released}", file=sys.stderr)
    wt, lsd_s = str(worktree.resolve()), str(lsd.resolve())
    lead = rc["lead"]
    seal = write_gh_seal(Path(lsd_s), base)
    wenv = lead_env(main_sd, lsd, wid, cdir, base, fs.load(main_sd).get("accounts") or [], (rc.get("cache_ttl") or {}).get("lead"))
    sl = str(SCRIPTS / "sl")
    mcp = _lead_mcp(rc, wid, worktree, lsd, cdir, base)
    argv = lead_argv(sl, model, lead.get("autocompact") or main_window(base, model), lead.get("effort"), list(lead.get("deny") or []), mcp, ship, settings=seal, plugin_dir=plugin_dir() if seal else None)
    run_config.write_active(lsd, rc)  # the run's config snapshot, read by the lead's workers
    record = {"name": name, "account": account, "agent": "lead", "tier": model, "state": "starting", "task": None, "role": "lead", "profile": shared,
              "one_turn": False, "lead_sd": lsd_s, "worktree": wt, "run_config": rc.get("id"), "launch": {"argv": argv, "env": wenv, "cwd": wt}}
    record["spawned"] = int(time.time() * 1000)  # ms
    if plan:  # the plan this lead builds (#906)
        record["plan"] = str(Path(plan).resolve())
    try:
        pane = panes.open_pane(main_sd, wid, wt, wenv, record)
        panes._inflight(main_sd, wid, pane)  # a Gone from here on closes this pane (#1341)
        try:
            fs.register_agent(name, shared)
        except OSError:
            pass
    except hc.HerdrError as e:
        panes._blocked(main_sd, wid, account, f"startup: {e.message or e.code}{tail}")

    def fail(why: str, screen: str | None = None, slow: bool = False, shell: bool = False, signed_out: bool = False) -> None:
        fs.set_state(main_sd, wid, "blocked")
        panes._INFLIGHT.clear()  # only now: a vanished record leaves the pane to the Gone handler (#1341)
        if signed_out:
            panes.mark_signed_out(main_sd, account)
            why = panes.SIGNED_OUT_WHY
        try:
            hc.close_pane(pane)
        except hc.HerdrError:
            pass
        if signed_out and after is None:  # the caller starts it once more on another account
            panes._keep(main_sd, wid, why, screen, "fleet spawn retry")
            raise panes._SignedOut(wid, account, why)
        if signed_out:
            var = "" if panes.ac.is_default_dir(cdir, base) else f"CLAUDE_CONFIG_DIR={cdir} "
            why += f"; sign in once ({var}claude, then /login), then rerun"
        if slow and after is None:  # the caller starts it once more on another account
            panes._keep(main_sd, wid, why, screen, "fleet spawn retry")
            raise panes._Slow(wid, account, why)
        if shell and after is None:  # the caller starts it once more in a fresh pane
            panes._keep(main_sd, wid, why, screen, "fleet spawn retry")
            raise NoShell(wid, account, why)
        panes._blocked(main_sd, wid, account, why + tail, screen)

    seen = ""  # the screen after a start with no trust dialog; a failed read is an empty screen
    try:
        try:
            panes.start_on_shell(name, pane, argv)
        except hc.HerdrError as e:
            screen = ""
            try:
                screen = hc.read_screen(name, panes.SCREEN_ROWS)
            except hc.HerdrError:
                pass
            if panes.ac.sign_in_screen(screen):  # the account is signed out (#880)
                fail("", screen, signed_out=True)
            if e.code != "agent_not_ready" or panes.TRUST not in screen:
                shell = panes.no_shell(getattr(e, "message", ""))
                first = next((x.strip() for x in screen.splitlines() if x.strip()), e.message or e.code)
                fail(f"startup: {e.message + getattr(e, 'retried', '') if shell else first}", screen, slow=panes._slow(e), shell=shell)
            hc.send_keys(name, ["Down", "Enter"])
            hc.wait_state(name, ["idle"], 60000)
        else:
            try:
                screen = hc.read_screen(name, panes.SCREEN_ROWS)
            except hc.HerdrError:
                screen = ""
            if panes.TRUST in screen and not panes._is_ready(screen):
                hc.send_keys(name, ["Down", "Enter"])
                hc.wait_state(name, ["idle"], 60000)
            else:
                seen = screen
    except hc.HerdrError as e:
        fail(f"startup: {e}", slow=panes._slow(e))
    if panes.ac.sign_in_screen(seen):  # the start left the sign-in screen up (#880)
        fail("", seen, signed_out=True)
    fs.set_state(main_sd, wid, "ready")
    sid = panes._hc_call("agent_session", name)
    if isinstance(sid, str) and sid:
        _record_session(main_sd, wid, sid)
    panes._launch_line(main_sd, wid, "lead", model, account, pane)
    panes._INFLIGHT.clear()
    print(f"{wid} account={account} pane={pane} agent=lead role=lead")
    return {"id": wid, "name": name, "account": account, "pane_id": pane, "agent": "lead", "model": model, "role": "lead", "lead_sd": lsd_s, "config": rc.get("id")}


def plan_brief(plan: str | Path, worktree: str | Path, sl: str | Path) -> str:  # the first message of a lead started for a plan (#906)
    from superlite.fleet import brief_rules as fleet_brief_rules  # noqa: PLC0415
    return "\n".join([
        f"# Lead brief: plan {plan}",
        f"You are a lead started by `sl fleet spawn --role lead`: build the plan {plan} in the worktree {worktree} with your own fleet, review it and run its test layers. Main reads your progress with `sl fleet status` and waits for your Status line; it never reads your transcript.",
        "Your run: the worktree you start in, state in .superlite/; pass --plan .superlite to every sl call.",
        f"First: `{sl} orchestrator set ai --plan .superlite`, then `{sl} fleet on --plan .superlite`.",
        fleet_brief_rules.CODE_RULE.format(sl=sl),
        fleet_brief_rules.HOST_RULE.format(sl=sl),
        fleet_brief_rules.GATE_RULE.format(sl=sl),
        fleet_brief_rules.CONFLICT_RULE,
        f"Build: run the plan {plan} (a file without a `%% taskgraph` line is no superlite plan: write the plan from it with superlite:writing-plans first, in docs/plans/ of this worktree) with " + fleet_brief_rules.BUILD_TAIL,
        f"Simulators: a checker follows the platform rules of agents/checker.md (Simulators), which lease an iOS or iPadOS simulator from Simlock (rules: ~/github/max-core/environment/simlock.md) and keep a named device for watchOS and visionOS; {fleet_brief_rules.CHECKER_RUNTIME}; no one else creates, clones, boots or erases a simulator; append each lease id as soon as Simlock grants it, and each run id and each watchOS or visionOS device name before its first use (a checker appends its own), as one line to {worktree}/.superlite/simulators.txt; never list one that is not yours; before you end your turn with DONE, release each listed lease (`simlock release <lease id>`) and run (`simlock release --run <run id>`) and delete each listed device (`~/github/max-core/tools/simctl-watch delete <name>`), where one already gone counts as done; copy this sentence into every worker brief.",
        fleet_brief_rules.WAVE_WAIT.format(sl=sl),
        'Never ask the user (AskUserQuestion is off): a major decision or an uncertainty goes to .superlite/question.json ({"questions": [...]}, the AskUserQuestion shape, 1 to 4 questions, your recommended option first and labelled "(Recommended)"); let running workers finish, then end your turn with Status: NEEDS_DECISION. Main answers with a message; continue from it. Rule minor and medium choices yourself and write each as one `Ruling: ...` line in .superlite/notes.md.',
        f"Commit every task with commit_task on this worktree's branch ({fleet_brief_rules.CHECKPOINT_RULE.format(sl=sl)}). Never push, merge, open a pull request, bump a version (unless a plan task says to) or ship: main decides the integration after your DONE.",
        f"Archive: after `{sl} finish` and the run its `stamp:` line names, and before Status: DONE, run `{sl} orchestrator end --plan .superlite` as your last command: it moves this run's records (progress, incidents, metrics, briefs, test summaries, with the plan and its build report) into the main checkout's .superlite/runs/ so they outlive this worktree. If you forget, `sl fleet stop` archives a finished run left open. A fix round main sends after DONE reopens the run first with `{sl} orchestrator set ai --plan .superlite` and ends it the same way.",
        fleet_brief_rules.FIX_ROUND.format(sl=sl),
        "End: Status: DONE once every plan task is committed, the final review approved and every test layer the changed paths require ran green; Status: DONE_WITH_CONCERNS with one `Not run: <check> - <why>` line per check you could not run; Status: NEEDS_DECISION as above; otherwise Status: BLOCKED with the reason. Then the JSON block.",
    ]) + "\n"


def archive_lead_run(w: Mapping[str, Any]) -> str | None:  # the line to print for a stopped plan lead's run, None when there is none (#1418)
    """A plan lead's run (record `w` with `plan` and `lead_sd`) whose built plan (`lead_view.lead_plan`, else the spawn plan) holds
    a build report written since the run started is archived with `orchestrator.end`; an open run, or one whose session still runs after OWNER_WAIT_S, is kept and the line
    names the end command; no run: None."""
    plan, lsd = w.get("plan"), w.get("lead_sd")
    if not plan or not lsd or not Path(lsd).is_dir():
        return None
    from superlite.orchestrator import orchestrator  # noqa: PLC0415
    from superlite.core import paths as core_paths  # noqa: PLC0415
    lsd = Path(lsd)
    if orchestrator.lead_batch(lsd):  # a batch lead's run is the backlog's to end (#933): its ship path archives it (#1452)
        return None
    start = orchestrator.run_start(lsd)
    cands: list[Path] = []  # the plan the lead built first, then the spawn plan (#1471)
    try:
        from superlite.fleet import lead_view  # noqa: PLC0415
        built = lead_view.lead_plan(dict(w))  # before orchestrator.end moves stable.json
        if built is not None:
            cands.append(Path(built))
    except Exception:  # noqa: BLE001
        pass
    if Path(plan) not in cands:
        cands.append(Path(plan))
    chosen = None
    seen = set()
    for cand in cands:
        try:
            key = cand.resolve()
            if key in seen:
                continue
            seen.add(key)
            rep = core_paths.stored_paths(cand)[0]
            if rep.is_file() and (start is None or rep.stat().st_mtime >= start - 2):
                chosen = cand
                break
        except OSError:
            continue
    if chosen is not None:
        owner = orchestrator.alive_owner(lsd)
        for _ in range(int(OWNER_WAIT_S / 0.25)):  # the closed lead's process may still be ending
            if not owner:
                break
            _sleep(0.25)
            owner = orchestrator.alive_owner(lsd)
        if owner:  # never move the files of a run its session still works in
            return f"lead run {lsd} kept open: its session {owner[0]} still runs (pid {owner[1]}); once that session ended: sl orchestrator takeover --plan {lsd}, then sl orchestrator end --plan {lsd}"
        line = orchestrator.end(lsd, str(chosen))
        try:  # the dead lead's session file goes with its run
            release_run(lsd)
        except Exception:  # noqa: BLE001
            pass
        return None if "nothing to end" in line else f"lead run archived: {line}"
    if (lsd / "orchestrator.json").exists() or (lsd / "stable.json").exists():
        return f"lead run {lsd} kept open: no build report of this run yet; to archive it anyway: sl orchestrator takeover --plan {lsd}, then sl orchestrator end --plan {lsd}"
    return None


fleet_io.on_lead_stop(lambda w: archive_lead_run(w))  # fleet_io stops a plan lead; its run archive lives here (late-bound: a patch of archive_lead_run holds)


def archive_batch_lead_run(wt: str | Path, bid: str, root: str | Path | None = None) -> str | None:  # the line to print, None when there is nothing of bid's run to archive (#1452)
    """End the batch lead's run in `<wt>/.superlite` before the worktree goes; never the main checkout's, never raises."""
    try:
        lsd = Path(wt) / ".superlite"
        if not lsd.is_dir() or (root is not None and Path(wt).resolve() == Path(root).resolve()):
            return None
        from superlite.orchestrator import orchestrator  # noqa: PLC0415
        if orchestrator.lead_batch(lsd) != bid:
            return None
        line = orchestrator.end(lsd)
        return None if "nothing to end" in line else f"{bid} lead run archived: {line}"
    except Exception as e:  # noqa: BLE001
        return f"{bid} lead run not archived: {e}"


def _err(msg: object) -> tuple[int, None]:
    print(f"error: {msg}", file=sys.stderr)
    return 2, None


def start_plan_lead(sd: str | Path, plan: str, brief: str | Path | None = None, label: str = "", over: bool = False, machine_wait: float = 100.0) -> tuple[int, str | None]:  # spawn: (exit code, worker id or None)
    """`fleet spawn --role lead --plan P`: a lead for plan P in P's own worktree, with its own fleet (#906)."""
    machine_load = importlib.import_module("superlite.core.machine_load")  # noqa: PLC0415
    from superlite.core import plan as core_plan  # noqa: PLC0415
    from superlite.core import state  # noqa: PLC0415
    from superlite.gitops import trees  # noqa: PLC0415
    pre = f"--role lead --plan {plan}"
    P = Path(plan)
    if not P.exists():
        return _err(f"{pre}: not found")
    wt = state.git_root(P)
    if wt is None:
        return _err(f"{pre}: not inside a git checkout")
    wt = Path(wt).resolve()
    lsd = wt / ".superlite"
    if lsd.resolve() == Path(sd).resolve():
        return _err(f"{pre}: the plan lies in this run's own worktree {wt}; a lead runs a plan in another worktree")
    for wid, w in panes.fs.workers(sd).items():
        if w.get("role") == "lead" and w.get("state") not in ("stopped", "blocked") and w.get("lead_sd") and Path(w["lead_sd"]).resolve() == lsd.resolve():
            return _err(f"{wid} already leads {wt}; stop it first: sl fleet stop {wid}")
    planf = None
    bf = Path()  # set below whenever brief is
    if brief:
        bf = Path(brief).resolve()
        if not bf.is_file():
            return _err(f"brief not found: {bf}")
    else:
        try:
            planf = core_plan.resolve_plan(plan)
        except core_plan.PlanError as e:
            return _err(f"{pre}: {e}; pass a plan file, or --brief F")
    level, dline = trees.disk_gate(wt)
    if level == "refuse":
        print(f"BLOCKED: lead for {wt} not started: {dline.removeprefix('disk: ')}")
        return 3, None
    if level == "warn":
        print(dline)
    busy = machine_load.gate("fleet spawn (lead)", machine_wait, over)
    if busy:
        print(f"BLOCKED: lead for {wt} not started: {busy}; rerun, or --over-limit")
        return 3, None
    bpath = lsd / "briefs" / "lead.md"
    bpath.parent.mkdir(parents=True, exist_ok=True)
    if brief:
        if not (bpath.exists() and os.path.samefile(bf, bpath)):
            tmpb = bpath.with_name(f".lead.md.{os.getpid()}.tmp")
            shutil.copyfile(bf, tmpb)
            os.replace(tmpb, bpath)  # atomic; never writes through a link on lead.md
    else:
        assert planf is not None  # no brief: resolve_plan above set it
        planf = Path(planf).resolve()
        bpath.write_text(plan_brief(planf, wt, str(SCRIPTS / "sl")), encoding="utf-8")
    rc = run_config.resolve(None, wt)
    try:
        rec = spawn_lead(sd, wt, rc=rc, plan=planf or P.resolve(), ship=False)
    except SystemExit as e:
        return (e.code if isinstance(e.code, int) else 3), None
    label = label or f"lead-{wt.name}"
    try:
        fleet_io.send_brief(sd, rec["id"], str(bf if brief else bpath), label)
    except (panes.hc.HerdrError, OSError, KeyError) as e:
        if rec["id"] not in panes.fs.workers(sd):  # stop() cannot close the pane of a vanished record (#1341)
            panes._inflight(sd, rec["id"], rec["pane_id"])
            raise panes.fs.Gone(rec["id"], panes.fs.path(sd))
        fleet_io.stop(sd, [rec["id"]])
        print(f"BLOCKED: {rec['id']} {label} not sent ({getattr(e, 'message', '') or e}); lead stopped")
        return 3, None
    wid: str = rec["id"]
    print(f"{wid} lead {wt}: progress: sl fleet status; run state: sl status --plan {wt}/.superlite; wait: sl fleet wait {wid} --timeout 0 as a background command (no time limit; returns at DONE, NEEDS_DECISION or BLOCKED); answer: sl fleet send {wid} --text T")
    return 0, wid


def backlog_hint(sd: str | Path, cwd: str | Path) -> str | None:
    """One `backlog:` line naming the leads a backlog in the main checkout runs, or None."""
    if os.environ.get("SUPERLITE_FLEET_WORKER"):
        return None
    from superlite.core import git as core_git
    from superlite.core.stores import backlog as backlog_store
    try:
        root = core_git.main_root(Path(cwd))
    except RuntimeError:
        return None
    if Path(sd).resolve() == (root / ".superlite").resolve():
        return None
    rows = [f"{b['id']} {b['lead']}" for b in backlog_store.load(backlog_store.path(root)).get("batches", []) if b.get("state") in ("running", "needs_decision") and b.get("lead")]
    if not rows:
        return None
    one = len(rows) == 1
    return f"backlog: {len(rows)} lead{'' if one else 's'} run{'s' if one else ''} in {root}/.superlite ({', '.join(rows)}); sl backlog status lists {'it' if one else 'them'}, sl backlog tell B --text T messages {'it' if one else 'one'}"
