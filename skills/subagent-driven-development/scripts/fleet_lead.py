"""Spawn a batch lead: a fleet worker of main's run, role `lead`, in its own worktree with its own run state.

Not a CLI. `backlog_run` calls `spawn_lead`. A lead gets no prime and no pool entry; its brief arrives as the first message.
A lead starts with `--autocompact` set to main's window (`main_window`, #464). A start that stays slow is retried once on another account (#454).
A pane still no shell after that retry is closed and the lead starts once more in a fresh pane (#551).
A folder trust dialog still open after a successful start is accepted (#514).
The lead's fleet.json record carries `launch` ({argv, env, cwd}: the exact start, #577) and `session` (its Claude session id, when herdr reports one) so `fleet restore` can resume it.
A lead whose spawner pins GH_CONFIG_DIR (a sealed golden run) starts with `--settings <lead state>/gh-seal-settings.json`, whose env clears each GitHub token variable the spawner lacks and pins GH_CONFIG_DIR, since a pane's shell profile or a Claude settings env would beat the herdr --env value (#1041).
A sealed lead also starts with `--plugin-dir <the checkout whose scripts spawn it>` (when it holds .claude-plugin/plugin.json), so a golden run, also on `--machine M`, runs the commit under test rather than the plugin installed on the machine (#1051).
"""
import json  # O(1)
import os  # O(1)
import sys  # O(1)
import time  # O(1)
from pathlib import Path  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
import fleet  # noqa: E402 | O(1)
import run_config  # noqa: E402 | O(1)


NoShell = fleet.NoShell  # moved to fleet.py: workers retry in a fresh pane too | O(1)


DEFAULT_WINDOW = 400000  # O(1) the window /superlite:setup offers
OWNER_WAIT_S = 5.0  # O(1) how long a stopped lead's session may take to end before its run is kept open (#1418)
_sleep = time.sleep  # O(1) tests replace it
GH_TOKENS = fleet.GH_TOKENS  # O(1) the seal helpers live in fleet.py beside PASS_THROUGH (#1049)
GH_SEAL_FILE = fleet.GH_SEAL_FILE  # O(1)
PLUGIN_ROOT = fleet.PLUGIN_ROOT  # O(1)
gh_seal_env = fleet.gh_seal_env  # O(1)
write_gh_seal = fleet.write_gh_seal  # O(1)
plugin_dir = fleet.plugin_dir  # O(1)


def _pos(v):  # O(1)
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else None  # O(1)


def main_window(env, model):  # O(k) main's auto-compact window: env variable, user settings, model settings, else the default
    try:  # O(1)
        n = _pos(int(env.get("CLAUDE_CODE_AUTO_COMPACT_WINDOW", "")))  # O(1)
    except ValueError:  # O(1)
        n = None  # O(1)
    if n:  # O(1)
        return n  # O(1)
    cdir = env.get("CLAUDE_CONFIG_DIR")  # O(1)
    path = Path(cdir) / "settings.json" if cdir else Path(env.get("HOME") or Path.home()) / ".claude" / "settings.json"  # O(1)
    try:  # O(1)
        data = json.loads(path.read_text(encoding="utf-8"))  # O(file)
    except (OSError, ValueError):  # O(1)
        return DEFAULT_WINDOW  # O(1)
    if not isinstance(data, dict):  # O(1)
        return DEFAULT_WINDOW  # O(1)
    n = _pos(data.get("autoCompactWindow"))  # O(1)
    if n:  # O(1)
        return n  # O(1)
    ms = data.get("modelSettings")  # O(1)
    if isinstance(ms, dict):  # O(1)
        for key in sorted(ms):  # O(k log k)
            if model in key and isinstance(ms[key], dict) and _pos(ms[key].get("autoCompactWindow")):  # O(1)
                return ms[key]["autoCompactWindow"]  # O(1)
    return DEFAULT_WINDOW  # O(1)


def lead_argv(sl_path, model, window=None, effort=None, deny=None, mcp_config=None, ship=True, settings=None, plugin_dir=None):  # O(d)
    argv = ["--model", model] + (["--effort", effort] if effort else [])  # O(1)
    argv += ["--permission-mode", "auto"]  # O(1)
    if settings:  # a sealed lead's gh seal file (#1041) | O(1)
        argv += ["--settings", str(settings)]  # O(1)
    if plugin_dir:  # a sealed lead loads the plugin of the commit under test (#1051) | O(1)
        argv += ["--plugin-dir", str(plugin_dir)]  # O(1)
    if ship:  # a plan lead never ships: main decides the integration (#906) | O(1)
        argv += ["--allowedTools", "Bash(maxapp ship *)", f"Bash({sl_path} backlog ship *)"]  # O(1)
    if deny is not None or mcp_config:  # a lean start: only the servers named, no browser bridge | O(1)
        argv += ["--strict-mcp-config"] + (["--mcp-config", str(mcp_config)] if mcp_config else []) + ["--no-chrome"]  # O(1)
    argv += ["--disallowedTools", "AskUserQuestion", *dict.fromkeys(d for d in (deny or []) if d != "AskUserQuestion")]  # O(d)
    if window is not None:  # O(1)
        argv += ["--autocompact", f"{window // 1000}k" if window % 1000 == 0 else str(window)]  # O(1)
    return argv  # O(1)


def lead_env(main_sd, lead_sd, wid, config_dir, base_env, accounts, ttl=None):  # O(a)
    env = {"SUPERLITE_FLEET_WORKER": wid, "SUPERLITE_FLEET_AGENT": "lead", "SUPERLITE_FLEET_ROLE": "lead",  # O(1)
           "SUPERLITE_STATE_DIR": str(Path(lead_sd).resolve()), "SUPERLITE_FLEET_PARENT_DIR": str(Path(main_sd).resolve()),
           "CLAUDE_CODE_ENABLE_PROMPT_SUGGESTION": "0"}
    import trees  # noqa: PLC0415 | O(1)
    env["SUPERLITE_DISK_FLOOR_MIN_GB"] = f"{trees.floor_of(base_env):g}"  # the floor main started the lead with: the lead cannot lower it (#1374) | O(1)
    if ttl:  # the lead's main-conversation cache TTL, set explicitly | O(1)
        env["CLAUDE_CODE_PROMPT_CACHE_TTL"] = ttl  # O(1)
    if accounts:  # O(1)
        env["SUPERLITE_FLEET_ACCOUNTS"] = ",".join(accounts)  # O(a)
    if not fleet.ac.is_default_dir(config_dir, base_env):  # O(1)
        env["CLAUDE_CONFIG_DIR"] = config_dir  # O(1)
    for k in fleet.PASS_THROUGH:  # O(1)
        if base_env.get(k):  # O(1)
            env[k] = base_env[k]  # O(1)
    return env  # O(1)


def _lead_mcp(rc, wid, worktree, lsd, cdir, base):  # O(n + f) the --mcp-config path for the servers the lead keeps, or None; never raises
    want = rc["lead"].get("mcp")  # O(1)
    if not want:  # O(1)
        return None  # O(1)
    try:  # an MCP error never stops a lead: it starts lean | O(1)
        import fleet_mcp  # noqa: E402 | O(1)
        import mcp_check  # noqa: E402 | O(1)
        cj = fleet.claude_json(cdir, base)  # O(1)
        found, notes = fleet_mcp.servers("implementer", worktree, cj) if want == "project" else fleet_mcp.named(list(want), worktree, cj)  # O(n + f)
        kept = {}  # O(1)
        for n, d in found.items():  # O(k)
            why = mcp_check.check(n, d, lsd, worktree)  # O(1)
            if why:  # O(1)
                notes.append(f"mcp: {n} left out: {why}")  # O(1)
            else:  # O(1)
                kept[n] = d  # O(1)
        for note in notes:  # O(k)
            print(f"{wid} {note}", file=sys.stderr)  # O(1)
        return fleet_mcp.write_config(lsd, kept) if kept else None  # O(k)
    except Exception as e:  # noqa: BLE001 | O(1)
        print(f"{wid} mcp: none: {e}", file=sys.stderr)  # O(1)
        return None  # O(1)


def _session(name):  # O(1) the agent's Claude session id, or None; never raises (older herdr clients lack agent_session)
    try:  # O(1)
        fn = getattr(fleet.hc, "agent_session", None)  # O(1)
        return fn(name) if fn else None  # O(1)
    except Exception:  # noqa: BLE001 | O(1)
        return None  # O(1)


def _record_session(main_sd, wid, session):  # O(w)
    with fleet.fs.locked(main_sd):  # O(1)
        data = fleet.fs.load(main_sd)  # O(w)
        if wid in data["workers"]:  # O(1)
            data["workers"][wid]["session"] = session  # O(1)
            fleet.fs.save(main_sd, data)  # O(w)


def release_run(lsd):  # O(d) hand the lead's run folder over (#1367): the released owner's session id, or None
    """None without an owner, or while another session that owns lsd still runs; never raises for those."""
    import orchestrator  # O(1) lazy
    import state  # O(1) lazy
    owner = state.owner(lsd)  # O(1)
    if owner is None or orchestrator.alive_owner(Path(lsd)):  # O(d)
        return None  # O(1)
    state.unbind(lsd, owner)  # O(d)
    return owner  # O(1)


def spawn_lead(main_sd, worktree, model=None, env=None, rc=None, plan=None, ship=True):  # O(a * e + w) plus herdr calls
    base = dict(os.environ) if env is None else env  # O(env)
    rc = rc or run_config.resolve()  # O(f)
    model = model or rc["lead"]["model"]  # O(1)
    try:  # O(1)
        return _spawn_lead(main_sd, worktree, model, base, None, rc, plan, ship)  # O(a * e + w)
    except (fleet._Slow, NoShell) as first:  # O(1)
        return _spawn_lead(main_sd, worktree, model, base, first, rc, plan, ship)  # O(a * e + w)


def _spawn_lead(main_sd, worktree, model, base, after, rc, plan=None, ship=True):  # O(a * e + w) plus herdr calls
    fs, hc = fleet.fs, fleet.hc  # O(1)
    main_sd, worktree = Path(main_sd), Path(worktree)  # O(1)
    fresh = isinstance(after, NoShell)  # O(1)
    tail = "" if after is None else f"; retried in a fresh pane after {after.wid}" if fresh else f"; retried after {after.wid} on {after.account}"  # O(1)
    account, cdir, shared = fleet.choose_account(main_sd, model, base, lead=True) if after is None or fresh else fleet._retry_account(main_sd, model, base, after.account, lead=True)  # O(a * e + w)
    if fresh:  # O(1)
        print(f"{after.wid} {after.why}; retrying in a fresh pane", file=sys.stderr)  # O(1)
    elif after is not None:  # O(1)
        print(f"{after.wid} account {after.account} {after.why}; retrying on account {account}", file=sys.stderr)  # O(1)
    wid = fs.next_id(main_sd)  # O(w)
    name = fs.agent_name(main_sd, wid, root=worktree, ident="lead", taken=fleet._live_names())  # O(a)
    worktree.mkdir(parents=True, exist_ok=True)  # O(1)
    lsd = worktree / ".superlite"  # O(1)
    lsd.mkdir(parents=True, exist_ok=True)  # O(1)
    released = release_run(lsd)  # the lead's first `orchestrator set` must own it (#1367) | O(d)
    if released:  # O(1)
        print(f"lead run {lsd}: released from session {released}", file=sys.stderr)  # O(1)
    wt, lsd_s = str(worktree.resolve()), str(lsd.resolve())  # O(1)
    lead = rc["lead"]  # O(1)
    seal = write_gh_seal(Path(lsd_s), base)  # O(1)
    wenv = lead_env(main_sd, lsd, wid, cdir, base, fs.load(main_sd).get("accounts") or [], (rc.get("cache_ttl") or {}).get("lead"))  # O(w)
    sl = str(Path(__file__).resolve().parent / "sl")  # O(1)
    mcp = _lead_mcp(rc, wid, worktree, lsd, cdir, base)  # O(n + f)
    argv = lead_argv(sl, model, lead.get("autocompact") or main_window(base, model), lead.get("effort"), list(lead.get("deny") or []), mcp, ship, settings=seal, plugin_dir=plugin_dir() if seal else None)  # O(k)
    run_config.write_active(lsd, rc)  # the run's config snapshot, read by the lead's workers | O(f)
    record = {"name": name, "account": account, "agent": "lead", "tier": model, "state": "starting", "task": None, "role": "lead",  # O(1)
              "one_turn": False, "lead_sd": lsd_s, "worktree": wt, "run_config": rc.get("id"), "launch": {"argv": argv, "env": wenv, "cwd": wt}}
    record["spawned"] = int(time.time() * 1000)  # ms | O(1)
    if plan:  # the plan this lead builds (#906) | O(1)
        record["plan"] = str(Path(plan).resolve())  # O(1)
    try:  # O(1)
        pane = fleet.open_pane(main_sd, wid, wt, wenv, record)  # O(w + p)
        fleet._inflight(main_sd, wid, pane)  # a Gone from here on closes this pane (#1341) | O(1)
        try:  # O(1)
            fs.register_agent(name, shared)  # O(1)
        except OSError:  # O(1)
            pass  # O(1)
    except hc.HerdrError as e:  # O(1)
        fleet._blocked(main_sd, wid, account, f"startup: {e.message or e.code}{tail}")  # O(1)

    def fail(why, screen=None, slow=False, shell=False, signed_out=False):  # O(s + w)
        fs.set_state(main_sd, wid, "blocked")  # O(w)
        fleet._INFLIGHT.clear()  # only now: a vanished record leaves the pane to the Gone handler (#1341) | O(1)
        if signed_out:  # O(1)
            fleet.mark_signed_out(main_sd, account)  # O(w)
            why = fleet.SIGNED_OUT_WHY  # O(1)
        try:  # O(1)
            hc.close_pane(pane)  # O(1)
        except hc.HerdrError:  # O(1)
            pass  # O(1)
        if signed_out and after is None:  # the caller starts it once more on another account | O(1)
            fleet._keep(main_sd, wid, why, screen, "fleet spawn retry")  # O(s)
            raise fleet._SignedOut(wid, account, why)  # O(1)
        if signed_out:  # O(1)
            var = "" if fleet.ac.is_default_dir(cdir, base) else f"CLAUDE_CONFIG_DIR={cdir} "  # O(1)
            why += f"; sign in once ({var}claude, then /login), then rerun"  # O(1)
        if slow and after is None:  # the caller starts it once more on another account | O(1)
            fleet._keep(main_sd, wid, why, screen, "fleet spawn retry")  # O(s)
            raise fleet._Slow(wid, account, why)  # O(1)
        if shell and after is None:  # the caller starts it once more in a fresh pane | O(1)
            fleet._keep(main_sd, wid, why, screen, "fleet spawn retry")  # O(s)
            raise NoShell(wid, account, why)  # O(1)
        fleet._blocked(main_sd, wid, account, why + tail, screen)  # O(s)

    seen = ""  # the screen after a start with no trust dialog; a failed read is an empty screen | O(1)
    try:  # O(1)
        try:  # O(1)
            retried = fleet.start_on_shell(name, pane, argv)  # O(1)
        except hc.HerdrError as e:  # O(1)
            screen = ""  # O(1)
            try:  # O(1)
                screen = hc.read_screen(name, fleet.SCREEN_ROWS)  # O(s)
            except hc.HerdrError:  # O(1)
                pass  # O(1)
            if fleet.ac.sign_in_screen(screen):  # the account is signed out (#880) | O(s)
                fail("", screen, signed_out=True)  # O(s)
            if e.code != "agent_not_ready" or fleet.TRUST not in screen:  # O(s)
                shell = fleet.no_shell(getattr(e, "message", ""))  # O(len)
                first = next((x.strip() for x in screen.splitlines() if x.strip()), e.message or e.code)  # O(s)
                fail(f"startup: {e.message + getattr(e, 'retried', '') if shell else first}", screen, slow=fleet._slow(e), shell=shell)  # O(s)
            hc.send_keys(name, ["Down", "Enter"])  # O(1)
            hc.wait_state(name, ["idle"], 60000)  # O(1)
        else:  # O(1)
            try:  # O(1)
                screen = hc.read_screen(name, fleet.SCREEN_ROWS)  # O(s)
            except hc.HerdrError:  # O(1)
                screen = ""  # O(1)
            if fleet.TRUST in screen and not fleet._is_ready(screen):  # O(s)
                hc.send_keys(name, ["Down", "Enter"])  # O(1)
                hc.wait_state(name, ["idle"], 60000)  # O(1)
            else:  # O(1)
                seen = screen  # O(1)
    except hc.HerdrError as e:  # O(1)
        fail(f"startup: {e}", slow=fleet._slow(e))  # O(1)
    if fleet.ac.sign_in_screen(seen):  # the start left the sign-in screen up (#880) | O(s)
        fail("", seen, signed_out=True)  # O(s)
    fs.set_state(main_sd, wid, "ready")  # O(w)
    sid = _session(name)  # O(1)
    if sid:  # O(1)
        _record_session(main_sd, wid, sid)  # O(w)
    fleet._launch_line(main_sd, wid, "lead", model, account, pane)  # O(1)
    fleet._INFLIGHT.clear()  # O(1)
    print(f"{wid} account={account} pane={pane} agent=lead role=lead")  # O(1)
    return {"id": wid, "name": name, "account": account, "pane_id": pane, "agent": "lead", "model": model, "role": "lead", "lead_sd": lsd_s, "config": rc.get("id")}  # O(1)


def plan_brief(plan, worktree, sl):  # O(1) the first message of a lead started for a plan (#906)
    import backlog_brief as bb  # noqa: PLC0415 | O(1)
    return "\n".join([  # O(1)
        f"# Lead brief: plan {plan}",
        f"You are a lead started by `sl fleet spawn --role lead`: build the plan {plan} in the worktree {worktree} with your own fleet, review it and run its test layers. Main reads your progress with `sl fleet status` and waits for your Status line; it never reads your transcript.",
        "Your run: the worktree you start in, state in .superlite/; pass --plan .superlite to every sl call.",
        f"First: `{sl} orchestrator set ai --plan .superlite`, then `{sl} fleet on --plan .superlite`.",
        bb.CODE_RULE.format(sl=sl),
        bb.HOST_RULE.format(sl=sl),
        bb.GATE_RULE.format(sl=sl),
        bb.CONFLICT_RULE,
        f"Build: run the plan {plan} (a file without a `%% taskgraph` line is no superlite plan: write the plan from it with superlite:writing-plans first, in docs/plans/ of this worktree) with " + bb.BUILD_TAIL,
        f"Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to {worktree}/.superlite/simulators.txt; never list one you did not create; shut down and delete each listed one before you end your turn with DONE; copy this sentence into every worker brief.",
        bb.WAVE_WAIT.format(sl=sl),
        'Never ask the user (AskUserQuestion is off): a major decision or an uncertainty goes to .superlite/question.json ({"questions": [...]}, the AskUserQuestion shape, 1 to 4 questions, your recommended option first and labelled "(Recommended)"); let running workers finish, then end your turn with Status: NEEDS_DECISION. Main answers with a message; continue from it. Rule minor and medium choices yourself and write each as one `Ruling: ...` line in .superlite/notes.md.',
        "Commit every task with commit_task on this worktree's branch. Never push, merge, open a pull request, bump a version (unless a plan task says to) or ship: main decides the integration after your DONE.",
        f"Archive: after `{sl} finish` and the run its `stamp:` line names, and before Status: DONE, run `{sl} orchestrator end --plan .superlite` as your last command: it moves this run's records (progress, incidents, metrics, briefs, test summaries, with the plan and its build report) into the main checkout's .superlite/runs/ so they outlive this worktree. If you forget, `sl fleet stop` archives a finished run left open. A fix round main sends after DONE reopens the run first with `{sl} orchestrator set ai --plan .superlite` and ends it the same way.",
        bb.FIX_ROUND.format(sl=sl),
        "End: Status: DONE once every plan task is committed, the final review approved and every test layer the changed paths require ran green; Status: DONE_WITH_CONCERNS with one `Not run: <check> - <why>` line per check you could not run; Status: NEEDS_DECISION as above; otherwise Status: BLOCKED with the reason. Then the JSON block.",
    ]) + "\n"


def archive_lead_run(w):  # O(files): the line to print for a stopped plan lead's run, None when there is none (#1418)
    """A plan lead's run (record `w` with `plan` and `lead_sd`) that holds a build report written since the run started is
    archived with `orchestrator.end`; an open run, or one whose session still runs after OWNER_WAIT_S, is kept and the line
    names the end command; no run: None."""
    plan, lsd = w.get("plan"), w.get("lead_sd")  # O(1)
    if not plan or not lsd or not Path(lsd).is_dir():  # O(1)
        return None  # O(1)
    import orchestrator  # noqa: PLC0415 | O(1)
    import report  # noqa: PLC0415 | O(1)
    lsd = Path(lsd)  # O(1)
    if orchestrator.lead_batch(lsd):  # a batch lead's run is the backlog's to end (#933): its ship path archives it (#1452) | O(1)
        return None  # O(1)
    start = orchestrator.run_start(lsd)  # O(file)
    try:  # O(1)
        rep = report.stored_paths(plan)[0]  # O(1)
        finished = rep.is_file() and (start is None or rep.stat().st_mtime >= start - 2)  # O(1)
    except OSError:  # O(1)
        finished = False  # O(1)
    if finished:  # O(files)
        owner = orchestrator.alive_owner(lsd)  # O(d)
        for _ in range(int(OWNER_WAIT_S / 0.25)):  # the closed lead's process may still be ending | O(1)
            if not owner:  # O(1)
                break  # O(1)
            _sleep(0.25)  # O(1)
            owner = orchestrator.alive_owner(lsd)  # O(d)
        if owner:  # never move the files of a run its session still works in | O(1)
            return f"lead run {lsd} kept open: its session {owner[0]} still runs (pid {owner[1]}); sl orchestrator end --plan {lsd} archives it once that session ended"  # O(1)
        line = orchestrator.end(lsd, str(plan))  # O(files)
        return None if "nothing to end" in line else f"lead run archived: {line}"  # O(1)
    if (lsd / "orchestrator.json").exists() or (lsd / "stable.json").exists():  # O(1)
        return f"lead run {lsd} kept open: no build report of this run yet; sl orchestrator end --plan {lsd} archives it"  # O(1)
    return None  # O(1)


def archive_batch_lead_run(wt, bid, root=None):  # O(files): the line to print, None when there is nothing of bid's run to archive (#1452)
    """End the batch lead's run in `<wt>/.superlite` before the worktree goes; never the main checkout's, never raises."""
    try:  # O(1)
        lsd = Path(wt) / ".superlite"  # O(1)
        if not lsd.is_dir() or (root is not None and Path(wt).resolve() == Path(root).resolve()):  # O(1)
            return None  # O(1)
        import orchestrator  # noqa: PLC0415 | O(1)
        if orchestrator.lead_batch(lsd) != bid:  # O(1)
            return None  # O(1)
        line = orchestrator.end(lsd)  # O(files)
        return None if "nothing to end" in line else f"{bid} lead run archived: {line}"  # O(1)
    except Exception as e:  # noqa: BLE001 | O(1)
        return f"{bid} lead run not archived: {e}"  # O(1)


def _err(msg):  # O(1)
    print(f"error: {msg}", file=sys.stderr)  # O(1)
    return 2, None  # O(1)


def start_plan_lead(sd, plan, brief=None, label="", over=False, machine_wait=100.0):  # O(w) plus spawn: (exit code, worker id or None)
    """`fleet spawn --role lead --plan P`: a lead for plan P in P's own worktree, with its own fleet (#906)."""
    import fleet_io  # noqa: PLC0415 | O(1)
    import machine_load  # noqa: PLC0415 | O(1)
    import plan_tools  # noqa: PLC0415 | O(1)
    import state  # noqa: PLC0415 | O(1)
    import trees  # noqa: PLC0415 | O(1)
    pre = f"--role lead --plan {plan}"  # O(1)
    P = Path(plan)  # O(1)
    if not P.exists():  # O(1)
        return _err(f"{pre}: not found")  # O(1)
    wt = state.git_root(P)  # O(d)
    if wt is None:  # O(1)
        return _err(f"{pre}: not inside a git checkout")  # O(1)
    wt = Path(wt).resolve()  # O(1)
    lsd = wt / ".superlite"  # O(1)
    if lsd.resolve() == Path(sd).resolve():  # O(1)
        return _err(f"{pre}: the plan lies in this run's own worktree {wt}; a lead runs a plan in another worktree")  # O(1)
    for wid, w in fleet.fs.workers(sd).items():  # O(w)
        if w.get("role") == "lead" and w.get("state") not in ("stopped", "blocked") and w.get("lead_sd") and Path(w["lead_sd"]).resolve() == lsd.resolve():  # O(1)
            return _err(f"{wid} already leads {wt}; stop it first: sl fleet stop {wid}")  # O(1)
    planf = None  # O(1)
    if brief:  # O(1)
        bf = Path(brief).resolve()  # O(1)
        if not bf.is_file():  # O(1)
            return _err(f"brief not found: {bf}")  # O(1)
    else:  # O(1)
        try:  # O(1)
            planf = plan_tools.resolve_plan(plan)  # O(d)
        except plan_tools.PlanError as e:  # O(1)
            return _err(f"{pre}: {e}; pass a plan file, or --brief F")  # O(1)
    level, dline = trees.disk_gate(wt)  # O(1)
    if level == "refuse":  # O(1)
        print(f"BLOCKED: lead for {wt} not started: {dline.removeprefix('disk: ')}")  # O(1)
        return 3, None  # O(1)
    if level == "warn":  # O(1)
        print(dline)  # O(1)
    busy = machine_load.gate("fleet spawn (lead)", machine_wait, over)  # O(wait)
    if busy:  # O(1)
        print(f"BLOCKED: lead for {wt} not started: {busy}; rerun, or --over-limit")  # O(1)
        return 3, None  # O(1)
    if brief:  # O(1)
        bpath = bf  # O(1)
    else:  # O(1)
        assert planf is not None  # no brief: resolve_plan above set it | O(1)
        planf = Path(planf).resolve()  # O(1)
        bpath = lsd / "briefs" / "lead.md"  # O(1)
        bpath.parent.mkdir(parents=True, exist_ok=True)  # O(1)
        bpath.write_text(plan_brief(planf, wt, str(Path(__file__).resolve().parent / "sl")), encoding="utf-8")  # O(len)
    rc = run_config.resolve(None, wt)  # O(f)
    try:  # O(1)
        rec = spawn_lead(sd, wt, rc=rc, plan=planf or P.resolve(), ship=False)  # O(a * e + w)
    except SystemExit as e:  # O(1)
        return (e.code if isinstance(e.code, int) else 3), None  # O(1)
    label = label or f"lead-{wt.name}"  # O(1)
    try:  # O(1)
        fleet_io.send_brief(sd, rec["id"], str(bpath), label)  # O(w)
    except (fleet.hc.HerdrError, OSError, KeyError) as e:  # O(1)
        if rec["id"] not in fleet.fs.workers(sd):  # stop() cannot close the pane of a vanished record (#1341) | O(w)
            fleet._inflight(sd, rec["id"], rec["pane_id"])  # O(1)
            raise fleet.fs.Gone(rec["id"], fleet.fs.path(sd))  # O(1)
        fleet.stop(sd, [rec["id"]])  # O(w)
        print(f"BLOCKED: {rec['id']} {label} not sent ({getattr(e, 'message', '') or e}); lead stopped")  # O(1)
        return 3, None  # O(1)
    wid = rec["id"]  # O(1)
    print(f"{wid} lead {wt}: progress: sl fleet status; run state: sl status --plan {wt}/.superlite; wait: sl fleet wait {wid} --timeout 0 as a background command (no time limit; returns at DONE, NEEDS_DECISION or BLOCKED); answer: sl fleet send {wid} --text T")  # O(1)
    return 0, wid  # O(1)


def backlog_hint(sd, cwd):  # O(b)
    """One `backlog:` line naming the leads a backlog in the main checkout runs, or None."""
    if os.environ.get("SUPERLITE_FLEET_WORKER"):  # O(1)
        return None  # O(1)
    import backlog_state as bs  # O(1)
    try:  # O(1)
        root = bs.main_root(Path(cwd))  # O(1)
    except RuntimeError:  # O(1)
        return None  # O(1)
    if Path(sd).resolve() == (root / ".superlite").resolve():  # O(1)
        return None  # O(1)
    rows = [f"{b['id']} {b['lead']}" for b in bs.load(bs.path(root)).get("batches", []) if b.get("state") in ("running", "needs_decision") and b.get("lead")]  # O(b)
    if not rows:  # O(1)
        return None  # O(1)
    one = len(rows) == 1  # O(1)
    return f"backlog: {len(rows)} lead{'' if one else 's'} run{'s' if one else ''} in {root}/.superlite ({', '.join(rows)}); sl backlog status lists {'it' if one else 'them'}, sl backlog tell B --text T messages {'it' if one else 'one'}"  # O(b)
