#!/usr/bin/env python3
"""A fleet worker on a saved Herdr machine: spawn, send a brief, read the states, stop (research, final-reviewer, implementer, fixer and package-reviewer roles).

The worker runs in its own tree on the host (`fleet_remote.push`) and loads superlite from a tree of this checkout's commit
(`claude --plugin-dir`); every Herdr call for it runs inside `herdr_client.on(machine)`. Its worker record carries `machine`
and `remote` (label, tree, sd, name, plugin, project, offset, tr); stop records and transcripts are mirrored by `fleet_remote.sync`.
A worker of a sealed spawner (GH_CONFIG_DIR pinned) also starts with `--settings <tree>/.superlite/gh-seal-settings.json`, carried in its start commit, whose env clears the GitHub token variables and points GH_CONFIG_DIR at a folder the host does not have (#1049).
A remote worker also gets the run's current test-cmd.json and stable.json (mapped to its tree) on every send, pushed only when they changed since the last push (#1177).
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fleet  # noqa: E402
import fleet_io as fio  # noqa: E402
import fleet_placement  # noqa: E402
import fleet_remote as fr  # noqa: E402
import fleet_remote_account as fra  # noqa: E402
import fleet_report  # noqa: E402
import fleet_roles  # noqa: E402
import fleet_state as fs  # noqa: E402
import herdr_client as hc  # noqa: E402
import plan_tools as pt  # noqa: E402
import remote_apply as ra  # noqa: E402
import routing  # noqa: E402
import task as taskmod  # noqa: E402
import trees  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping
    from types import TracebackType

WRITE_ROLES = ("implementer", "fixer", "package-reviewer")  # a write worker takes one task or brief; its tree comes home as a snapshot
ROLES = ("research", "final-reviewer") + WRITE_ROLES
GIT_TIMEOUT_S = 30  # bound of each git call of the working-state listing
PLUGIN_MAX_AGE_S = 86400  # an unused plugin tree is dropped only when its commit is older than this
REMOTE_START_MS = 90000  # wait for a new remote agent to be idle before the first prompt
REMOTE_PROMPT_MS = 60000  # wait for a remote agent to start working after a prompt
STATUS_MSG = "timed out waiting for agent status"  # herdr's error for a first prompt whose agent never reported a status in time
SIGNED_OUT = "account_signed_out"  # the error code of a prompt the host's account answered with a sign-in or /login line
SNAPSHOT_MS = 30000  # the stop hook's snapshot bound: a write worker's stop record can lag this much longer
SYNC_POLL_S = 2  # seconds between two mirror syncs of the brief-taken check (each sync is a remote read)
CONFIG_FILES = ("test-cmd.json", "stable.json")  # the run files a remote worker reads from its tree's .superlite, re-synced on every send (#1177)
SUPERLITE_ROOT = str(Path(__file__).resolve().parents[3])  # the checkout whose commit the host loads


def git_ident(project: str | Path) -> dict[str, str]:  # the project's git identity as the four GIT_* variables; either value unset or git failing gives remote_apply's superlite identity (#1112)
    vals = []
    try:
        for key in ("user.name", "user.email"):
            p = subprocess.run(["git", "-C", str(project), "config", key], capture_output=True, text=True, timeout=GIT_TIMEOUT_S)
            vals.append(p.stdout.strip() if p.returncode == 0 else "")
    except (OSError, subprocess.SubprocessError):
        return dict(ra._IDENT)
    if not all(vals):
        return dict(ra._IDENT)
    name, email = vals
    return {"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email, "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": email}


def _blocked(label: str, why: str) -> NoReturn:
    print(f"BLOCKED: fleet spawn: machine {label}: {why}")
    raise SystemExit(3)


def briefs_listing(sd: str | Path) -> dict[str, list[int]]:  # rel posix path -> [size, mtime_ns] of every regular file under <sd>/briefs, symlinks and symlinked folders left out (#1090)
    base = Path(sd).resolve() / "briefs"
    out: dict[str, list[int]] = {}
    for root, _, names in os.walk(base, followlinks=False):
        for n in names:
            p = Path(root) / n
            if p.is_symlink() or not p.is_file():
                continue
            st = p.stat()
            out[p.relative_to(base).as_posix()] = [st.st_size, st.st_mtime_ns]
    return out


def briefs_delta(sd: str | Path, wid: str, skip: frozenset[str] = frozenset()) -> tuple[list[str], dict[str, list[int]]]:  # (rel names new or changed since <sd>/remote/<wid>/briefs-sent.json minus SKIP, the current listing); a missing file counts every file as new (#1090)
    now = briefs_listing(sd)
    try:
        sent = json.loads((Path(sd) / "remote" / wid / "briefs-sent.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        sent = {}
    news = sorted(n for n, v in now.items() if n not in skip and sent.get(n) != v)
    kept = {n: v for n, v in now.items() if n not in skip}  # a skipped name went only as its mapped copy, so it is not recorded as sent raw (F-T1-1)
    kept.update({n: sent[n] for n in skip if n in sent})
    return news, kept


def _briefs_sent(sd: str | Path, wid: str, listing: dict[str, list[int]]) -> None:  # record what a push shipped, after it succeeded (#1090)
    d = Path(sd) / "remote" / wid
    d.mkdir(parents=True, exist_ok=True)
    (d / "briefs-sent.json").write_text(json.dumps(listing, indent=1), encoding="utf-8")


def config_delta(sd: str | Path, wid: str, mapped: Callable[[bytes], bytes]) -> tuple[dict[str, bytes], dict[str, str]]:  # (name -> mapped bytes of each config file whose sha differs from <sd>/remote/<wid>/config-sent.json, name -> sha of every present config file); a missing record counts every file (#1177)
    try:
        sent = json.loads((Path(sd) / "remote" / wid / "config-sent.json").read_text(encoding="utf-8"))
        if not isinstance(sent, dict):
            sent = {}
    except (OSError, ValueError):
        sent = {}
    changed: dict[str, bytes] = {}
    shas: dict[str, str] = {}
    for name in CONFIG_FILES:
        p = Path(sd) / name
        if not p.is_file():
            continue
        data = mapped(p.read_bytes())
        shas[name] = hashlib.sha256(data).hexdigest()
        if sent.get(name) != shas[name]:
            changed[name] = data
    return changed, shas


def _config_sent(sd: str | Path, wid: str, shas: dict[str, str]) -> None:  # record what a push or start commit shipped, after it succeeded (#1177)
    d = Path(sd) / "remote" / wid
    d.mkdir(parents=True, exist_ok=True)
    (d / "config-sent.json").write_text(json.dumps(shas, indent=1), encoding="utf-8")


def _git_out(project: str | Path, *args: str) -> subprocess.CompletedProcess[str]:  # the finished git call in project; a git that cannot run or times out is an OSError (#1177)
    try:
        return subprocess.run(["git", "-C", str(project), *args], capture_output=True, text=True, timeout=GIT_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError) as e:
        raise OSError(f"cannot find the git dir of {project}: {e}") from None


@contextlib.contextmanager
def staged(project: str | Path, files: Mapping[str, bytes]) -> Generator[Path, None, None]:  # a temporary folder whose .git file names the project's git dir and which holds FILES (rel posix path -> bytes); yields it, gone after the block (#1177)
    p = _git_out(project, "rev-parse", "--absolute-git-dir")
    if p.returncode:
        raise OSError(f"cannot find the git dir of {project}: {p.stderr.strip()}")
    link = None  # (HEAD, common dir) when the project's config sets core.worktree (a submodule)
    if _git_out(project, "config", "--get", "core.worktree").returncode == 0:
        q = _git_out(project, "rev-parse", "--path-format=absolute", "--git-common-dir", "HEAD")
        if q.returncode:
            raise OSError(f"cannot find the git dir of {project}: {q.stderr.strip()}")
        common, head = q.stdout.strip().splitlines()
        link = (head, common)
    with tempfile.TemporaryDirectory(prefix="sl-sync-") as tmp:
        root = Path(tmp)
        if link is None:
            (root / ".git").write_text(f"gitdir: {p.stdout.strip()}\n", encoding="utf-8")
        else:  # a .git file would send git to core.worktree, the project's unmapped files; git ignores it in a git dir with a commondir
            (root / ".git").mkdir()
            (root / ".git" / "HEAD").write_text(f"{link[0]}\n", encoding="utf-8")
            (root / ".git" / "commondir").write_text(f"{link[1]}\n", encoding="utf-8")
        for rel, data in files.items():
            dst = root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(data)
        yield root


def sync_config(sd: str | Path, wid: str, rec: dict[str, Any], project: str | Path, mapped: Callable[[bytes], bytes]) -> list[str]:  # push the config files whose mapped bytes changed since the last push, from a staging folder; the files pushed (#1177)
    changed, shas = config_delta(sd, wid, mapped)
    if not changed:
        return []
    files = {f".superlite/{n}": b for n, b in changed.items()}
    try:
        with staged(project, files) as root:
            fr.push(rec["label"], str(root), rec["name"], None, sorted(files))
    except fr.RemoteError as e:
        raise OSError(str(e)) from None
    _config_sent(sd, wid, shas)
    print(f"{wid}: {', '.join(sorted(files))} re-synced to {rec['label']} (#1177)", file=sys.stderr)
    return sorted(files)


def spawn(sd: str | Path, role: str, tier: str | None, project: str | Path, label: str, cfg: dict[str, Any] | None = None, task: str | None = None, plan: str | Path | None = None, brief: str | Path | None = None, web: bool = False) -> dict[str, Any]:
    sd, project = Path(sd), Path(project)
    if role not in ROLES:
        raise ValueError(f"role {role} cannot run on a remote machine yet; remote roles: {', '.join(ROLES)}")
    why = fr.check(label)
    if why:  # no pane, no worker id for a machine that is down
        _blocked(label, why)
    launch = fleet_roles.launch(role, tier, cfg or routing.load_cfg(), brief=bool(brief), web=web)  # a ValueError reaches the caller
    prime = "prime-haiku.md" if launch["model"] == "haiku" else "prime.md"
    if launch["prime"] and not (sd / prime).is_file():  # no pane, account or worker id for a worker that cannot read its prime
        _blocked(label, f"no {sd.resolve() / prime}; run build_prime --plan PLAN first, or pass --brief FILE for a brief-only task")
    wid = fs.next_id(sd)
    name_, write = fr.tree_name(sd, wid), role in WRITE_ROLES
    start_ref = f"refs/superlite/remote/{name_}/start"
    snap_ref = f"refs/superlite/remote/{name_}/stop"
    owns = also = None
    made = maybe = False  # made: the final push is about to run, so a tree may be this spawn's; maybe: a tree may exist that this spawn did not drop
    try:
        plugin = fr.plugin(label, SUPERLITE_ROOT)
        _prune(sd, label, plugin)
        home = fr.host_home(label)
        base = trees.base_commit(project)
        maybe = True  # a failure inside tree_path may leave a tree behind
        tree = fr.tree_path(label, str(project), name_, base)  # the host names its own tree path
        maybe = False  # tree_path dropped its probe tree: no tree exists until the final push
        account, cdir = fra.pick(sd, label, launch["model"] or "sonnet", dict(os.environ), home)  # a SystemExit(3) prints its own BLOCKED line
        mapped = _mapper(sd, project, tree, plugin, plan)
        blobs = {}
        seal = fleet.gh_seal_env(dict(os.environ), gh_dir=f"{tree}/.superlite/gh-config")
        if seal:  # the seal rides in the start commit, unmapped
            blobs[f".superlite/{fleet.GH_SEAL_FILE}"] = (json.dumps({"env": seal}, indent=2) + "\n").encode("utf-8")
        if launch["prime"]:
            blobs[f".superlite/{prime}"] = mapped((sd / prime).read_bytes())
        if plan:
            blobs[f".superlite/{Path(plan).name}"] = mapped(Path(plan).read_bytes())
        for extra in CONFIG_FILES:
            if (sd / extra).is_file():
                blobs[f".superlite/{extra}"] = mapped((sd / extra).read_bytes())
        if brief:  # the mapped brief rides in the start commit
            rel = Path(brief).resolve().relative_to(project.resolve())  # ValueError: outside the project
            blobs[rel.as_posix()] = mapped(Path(brief).read_bytes())
        listing = briefs_listing(sd)
        for name in listing:  # the whole briefs/ folder rides raw, at the same path (#1090)
            key = f".superlite/briefs/{name}"
            if key not in blobs:
                blobs[key] = (sd.resolve() / "briefs" / name).read_bytes()
        if task and plan and role == "implementer":  # the task's own changes only
            t = pt.Plan.load(str(plan)).by_id[task]  # KeyError for an unknown task
            owns, also = list(t.owns), taskmod.also_touches(t)
            also = also + [c for c in fio.claimed_files(sd / "progress.md", [task]) if c not in owns and c not in also]  # ledger claims ride in owns (#1156)
            copy, delete = trees.own_changes(str(project), base, owns)
            files = copy + delete
        else:
            files = _working_files(project, base)
        start = ra.start_commit(str(project), base, files, blobs, start_ref)
        made = True  # armed just before the push: a push that creates the tree and then fails is dropped
        pushed = fr.push(label, str(project), name_, start, [])
        if pushed != tree:  # the mapped prime names the predicted tree
            raise fr.RemoteError(f"tree of {name_} is {pushed}, expected {tree}")
        _briefs_sent(sd, wid, listing)  # what the start commit holds (#1090)
        _config_sent(sd, wid, {n: hashlib.sha256(blobs[f".superlite/{n}"]).hexdigest() for n in CONFIG_FILES if f".superlite/{n}" in blobs})
    except (fr.RemoteError, RuntimeError, OSError, ValueError, KeyError) as e:  # a git failure or timeout is a BLOCKED line
        if made:
            try:
                fr.drop(label, str(project), name_)
            except fr.RemoteError:  # the drop itself failed: the tree stays
                maybe = True
        _blocked(label, (str(e) if not isinstance(e, KeyError) else f"no task {e} in the plan") + (f" (tree {name_} kept on {label})" if maybe else ""))
    name = fs.agent_name(sd, wid)
    argv = ["--plugin-dir", plugin] + (["--settings", f"{tree}/.superlite/{fleet.GH_SEAL_FILE}"] if seal else []) + fleet_roles.skills_read(fleet.lean_argv(launch["argv"]), plugin.rstrip("/") + "/skills")
    env = {**fleet.worker_env(sd, wid, launch["agent"], "", {}), **fleet_roles.env(role)}
    env.pop("CLAUDE_CONFIG_DIR", None)  # the host's default account unless `pick` names a folder
    if cdir:
        env["CLAUDE_CONFIG_DIR"] = cdir
    env["SUPERLITE_STATE_DIR"] = f"{tree}/.superlite"
    if write:  # the stop hook snapshots a write worker's tree under this ref
        env["SUPERLITE_REMOTE_SNAPSHOT"] = snap_ref
        env.update(git_ident(project))  # the host may have no git identity (#1112)
    remote = {"label": label, "tree": tree, "sd": f"{tree}/.superlite", "name": name_, "plugin": plugin, "project": str(project), "offset": 0, "tr": {},
              "write": write, "start": start, "snapshot_ref": snap_ref if write else None, "owns": [*owns, *also, "tests/regression/**"] if owns is not None and also is not None else None}
    record = {"name": name, "account": account, "agent": launch["agent"], "tier": tier or launch["model"], "state": "starting", "task": None, "role": role,
              "one_turn": launch["one_turn"], "launch": {"argv": argv, "env": env, "cwd": tree}, "machine": label, "remote": remote,
              "state_dir": str(sd / "remote" / wid)}
    try:
        pane = fleet.open_pane(sd, wid, tree, env, record, machine=label)
        fleet._inflight(sd, wid, pane, machine=label, project=project, name=name_)  # a Gone from here on closes this pane and drops the tree (#1341)
    except hc.HerdrError as e:
        _drop(label, project, name_)
        fleet._blocked(sd, wid, account, f"startup: {e.message or e.code}")
    ask, screen = f"Read {tree}/.superlite/{prime}, then reply READY", ""
    try:
        with hc.on(label):
            try:
                fleet.start_on_shell(name, pane, argv)
            except hc.HerdrError as e:  # a one-turn worker may stand on the trust dialog at start
                if e.code != "agent_not_ready" or fleet.TRUST not in hc.read_screen(name, fleet.SCREEN_ROWS):
                    raise
                fleet._accept_trust(name)
            hc.wait_state(name, ["idle", "done"], REMOTE_START_MS)
            seen = hc.read_screen(name, fleet.SCREEN_ROWS)
            if fra.login_screen(seen):
                return _signed_out(sd, wid, label, account, pane, project, name_)
            if fleet._trust_open(seen):  # a one-turn worker may stand on the trust dialog
                fleet._accept_trust(name)
            if launch["prime"]:  # an implementer with a plan reads its prime first
                hc.prompt(name, ask, ["idle", "done", "blocked"], 180000)
                screen = hc.read_screen(name, fleet.SCREEN_ROWS)
                if fra.login_screen(screen):
                    return _signed_out(sd, wid, label, account, pane, project, name_)
            fleet._store_session(sd, wid, name)
    except hc.HerdrError as e:
        fs.set_state(sd, wid, "blocked")
        fleet._INFLIGHT.clear()
        with hc.on(label), _quiet():
            hc.close_pane(pane)
        _drop(label, project, name_)
        fleet._blocked(sd, wid, account, f"startup: {e.code}: {e.message}")
    fs.set_state(sd, wid, "ready")
    fleet._launch_line(sd, wid, launch["agent"], launch["model"], account, pane)
    fleet._INFLIGHT.clear()
    print(f"{wid} account={account} pane={pane} agent={launch['agent']} role={role} machine={label}")
    return {"id": wid, "account": account, "pane_id": pane, "agent": launch["agent"], "model": launch["model"], "role": role, "machine": label}


def _foreign_agents(sd: str | Path, label: str) -> list[str]:  # names of live `sl-` agents on the host that are not this run's workers; other runs share the host's plugin store
    own = {fs.name_of(sd, wid, w) for wid, w in fs.workers(sd).items() if w.get("machine") == label and w.get("state") != "stopped"}
    with hc.on(label):
        listed = hc.agent_states()
    return sorted(n for n in listed if n.startswith("sl-") and n not in own)


def _prune(sd: str | Path, label: str, plugin: str) -> None:  # drop the host's old plugin trees, only on a host with no other superlite agent; a failure is one stderr line
    try:
        if _foreign_agents(sd, label):  # another run may still use an older plugin tree: skip this time, no line
            return
        keep = {plugin} | {(v.get("remote") or {}).get("plugin") for v in fs.workers(sd).values() if v.get("state") != "stopped"}
        for t in fr.trees(label, SUPERLITE_ROOT):
            if str(t.get("name", "")).startswith("plugin/") and t.get("path") not in keep and _stale(t.get("base")):
                fr.drop(label, SUPERLITE_ROOT, t["name"])
    except (fr.RemoteError, hc.HerdrError, OSError, ValueError) as e:
        print(f"plugin trees kept on {label}: {e}", file=sys.stderr)


def _committed(base: str | None) -> int | None:  # committer time of a commit in the superlite root; None when unknown
    if not base:
        return None
    try:
        out = subprocess.run(["git", "-C", SUPERLITE_ROOT, "show", "-s", "--format=%ct", str(base)], capture_output=True, text=True, timeout=GIT_TIMEOUT_S)
        return int(out.stdout.strip()) if out.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def _stale(base: str | None) -> bool:  # True when the tree's base commit is known and older than PLUGIN_MAX_AGE_S; other runs may still use a younger one
    ct = _committed(base)
    return ct is not None and time.time() - ct > PLUGIN_MAX_AGE_S


def _prompt(name: str, msg: str, account: str = "") -> None:  # fio._prompt with the remote wait: a new remote agent takes longer to start working
    try:
        hc.prompt(name, msg, ["working"], REMOTE_PROMPT_MS)
        return
    except hc.HerdrError as e:
        _login_after_prompt(name, account)
        text = str(getattr(e, "message", "") or e)
        if getattr(e, "code", "") == fio.STALLED:
            pass
        elif fio.SLOW_MSG in text:
            try:
                state = hc.agent_state(name)
            except hc.HerdrError:
                state = None
            if state == "working":  # the prompt landed
                return
        elif getattr(e, "code", "") == "timeout" or STATUS_MSG in text:  # the first prompt of a fresh host agent: resend only an idle agent with an empty prompt (#931)
            if not _status_resend_ok(name, msg):
                if _state_of(name) == "working":  # the prompt landed late
                    return
                raise
        else:
            raise
    hc.prompt(name, msg, ["working"], REMOTE_PROMPT_MS)  # resent once; a second failure propagates


def _state_of(name: str) -> str | None:  # the agent state, None when unreadable
    try:
        state: str | None = hc.agent_state(name)
        return state
    except hc.HerdrError:
        return None


def _status_resend_ok(name: str, msg: str) -> bool:  # idle or done, and the first 40 characters of the prompt's first line are not on the screen
    if _state_of(name) not in ("idle", "done"):
        return False
    try:
        screen = hc.read_screen(name, fleet.SCREEN_ROWS)
    except hc.HerdrError:
        return False
    first = (msg.strip().splitlines() or [""])[0][:40]
    return not first or first not in screen


def _login_after_prompt(name: str, account: str = "") -> None:  # an account signed out on the host starts fine and answers the first prompt with a /login line: a resend cannot help
    try:
        screen = hc.read_screen(name, fleet.SCREEN_ROWS)
    except hc.HerdrError:  # an unreadable screen leaves the caller's own handling
        return
    if fra.login_screen(screen):
        _raise_signed_out(account)


def _raise_signed_out(account: str) -> NoReturn:  # the one HerdrError of an account whose login expired on the host (#1093)
    who = f"account {account.split('@')[0]} is not signed in on {account.split('@')[1]}" if "@" in account else "the account is signed out on this machine"
    raise hc.HerdrError(SIGNED_OUT, f"{who}; run /login for it there")


def _signed_out(sd: str | Path, wid: str, label: str, account: str, pane: str, project: str | Path, name: str) -> NoReturn:  # the pane closes, the tree goes, the spawn is BLOCKED
    fs.set_state(sd, wid, "blocked")
    fleet._INFLIGHT.clear()
    with _quiet():
        hc.close_pane(pane)
    _drop(label, project, name)
    _blocked(label, f"account {account.split('@')[0]} is not signed in on {label}")


def _pairs(sd: str | Path, project: Path, tree: str, plugin: str, plan: str | Path | None) -> list[tuple[str, str]]:  # (local path, host path) pairs of the run, the ~/ forms of the project and the plugin root included (#1090)
    pairs = [(str(project), tree), (str(project.resolve()), tree), (SUPERLITE_ROOT, plugin)]
    sdr = Path(sd).resolve()
    if sdr != project.resolve() / ".superlite":  # an sd outside the project maps to the host's state dir
        pairs.append((str(sdr), f"{tree}/.superlite"))
    if plan:
        pairs += [(str(Path(plan).resolve()), f"{tree}/.superlite/{Path(plan).name}"), (str(plan), f"{tree}/.superlite/{Path(plan).name}")]
    home = str(Path.home()).rstrip("/")
    for a, b in list(pairs[:3]):  # a path under the home folder is also written ~/...
        if home and a.startswith(home + "/"):
            pairs.append(("~" + a[len(home):], b))
    return list(dict.fromkeys(pairs))


def _mapper(sd: str | Path, project: Path, tree: str, plugin: str, plan: str | Path | None) -> Callable[[bytes], bytes]:  # bytes -> bytes: every local path of the run names its host copy
    text = fr.mapper(_pairs(sd, project, tree, plugin, plan))
    return lambda data: text(data.decode("utf-8", "surrogateescape")).encode("utf-8", "surrogateescape")


def _git_lines(project: str | Path, *args: str) -> list[str]:  # NUL-separated git output as a list, bounded by a timeout
    try:
        p = subprocess.run(["git", "-C", str(project), *args], capture_output=True, timeout=GIT_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        raise fr.RemoteError(f"git {args[0]} in {project} timed out after {GIT_TIMEOUT_S} s") from None
    except OSError as e:
        raise fr.RemoteError(f"git {args[0]} in {project}: {e}") from None
    if p.returncode:
        raise fr.RemoteError(f"git {args[0]} in {project} failed: {p.stderr.decode('utf-8', 'replace').strip()}")
    return [x for x in p.stdout.decode("utf-8", "replace").split("\0") if x]


def _working_files(project: str | Path, base: str) -> list[str]:  # the run's uncommitted state, as paths relative to the project: files changed since base and untracked ones
    names = _git_lines(project, "diff", "--name-only", "-z", "--relative", base) + _git_lines(project, "ls-files", "-z", "--others", "--exclude-standard")
    return [n for n in dict.fromkeys(names) if not n.startswith(".superlite/")]  # a deleted file is removed in the start commit


def _drop(label: str, project: str | Path, name: str) -> None:  # the tree of a worker that never started goes; a host that cannot be reached keeps it
    try:
        fr.drop(label, str(project), name)
    except fr.RemoteError:
        pass


class _quiet:  # swallow a HerdrError of a cleanup call
    def __enter__(self) -> object:
        return self

    def __exit__(self, et: type[BaseException] | None, ev: BaseException | None, tb: TracebackType | None) -> bool:
        return et is not None and issubclass(et, hc.HerdrError)


def _took(sd: str | Path, wid: str, name: str, sent_ms: int, write: bool = False) -> bool | None:  # False when the pane went idle after the send with no turn of its own; a failed wait counts as taken
    try:
        hc.wait_state(name, ["idle", "done"], fio.TOOK_MS)
    except hc.HerdrError:  # a timeout means it is still working
        return True
    end = fio.now_ms() + fio.SETTLE_MS + (SNAPSHOT_MS if write else 0)
    while True:
        try:
            fr.sync(sd, wid)
        except Exception:  # nothing new mirrored
            pass
        if fio.latest_stop(sd, wid, sent_ms) is not None:
            return True
        if fio.now_ms() >= end:
            return False
        fio.sleep(SYNC_POLL_S)


def send_brief(sd: str | Path, wid: str, brief: str | Path, label: str = "") -> str:
    sd = Path(sd)
    w = fs.load(sd)["workers"][wid]  # KeyError for an unknown worker
    rec, role = w["remote"], w.get("role") or "research"
    project = Path(rec.get("project") or fleet.state.git_root(sd) or sd.parent).resolve()
    path = Path(brief).resolve()
    if not path.is_file():
        raise FileNotFoundError(str(brief))
    try:
        path.relative_to(project)
    except ValueError:
        raise OSError(f"brief {brief} must be inside {project} for a remote worker") from None
    pairs = _pairs(sd, project, rec["tree"], rec["plugin"], None)  # the plugin path and the ~/ forms too (#1090)
    with_sd = sd.resolve()
    home = (with_sd if with_sd.is_relative_to(project) else project / ".superlite") / "remote" / wid / "briefs"  # the mapped copies stay inside the project
    sources = [path]
    if path.name == "review-packet.md" and path.with_name("review-packet-tests.md").is_file():  # the packet's tests ride along
        sources.append(path.with_name("review-packet-tests.md"))
    copies = {src: home / src.name for src in sources}
    pairs += [(str(src), f"{rec['tree']}/{dst.relative_to(project).as_posix()}") for src, dst in copies.items()]  # the prompt and the packet name the remote copies
    mapped = fr.mapper(pairs)
    home.mkdir(parents=True, exist_ok=True)
    for src, dst in copies.items():  # the text a remote worker opens names remote paths only
        dst.write_text(mapped(src.read_text(encoding="utf-8", errors="surrogateescape")), encoding="utf-8", errors="surrogateescape")
    shipped = [str(dst.relative_to(project)) for dst in copies.values()]
    listing = None
    if with_sd.is_relative_to(project):  # the briefs/ files new or changed since the last push ride along, never the brief itself (#1090)
        news, listing = briefs_delta(sd, wid, frozenset(p.relative_to(with_sd / "briefs").as_posix() for p in sources if p.is_relative_to(with_sd / "briefs")))
        shipped += [str((with_sd / "briefs" / n).relative_to(project)) for n in news]
    try:
        fr.push(rec["label"], str(project), rec["name"], None, shipped)
    except fr.RemoteError as e:
        raise OSError(str(e)) from None
    if listing is not None:
        _briefs_sent(sd, wid, listing)
    sync_config(sd, wid, rec, project, _mapper(sd, project, rec["tree"], rec["plugin"], None))
    msg = mapped(fleet_report.brief_message(role, str(path)))
    label = label or path.stem
    sent = fio.now_ms()
    name = fs.name_of(sd, wid, w)
    first = bool(w.get("one_turn")) and not w.get("sent")
    with hc.on(rec["label"]):
        _prompt(name, msg, w.get("account") or "")
        if first and not _took(sd, wid, name, sent, bool(rec.get("write"))):
            print(f"{wid}: brief not taken (the pane went idle with no turn); resending once", file=sys.stderr)
            sent = fio.now_ms()
            _prompt(name, msg, w.get("account") or "")
            if not _took(sd, wid, name, sent, bool(rec.get("write"))):
                raise hc.HerdrError("brief_not_taken", "brief not taken after one resend")
        if first and fra.signed_out_stop(fio.latest_stop(sd, wid, sent)):  # the first turn is the login probe: it ended on a sign-in error (#1093)
            _raise_signed_out(w.get("account") or "")
        fio._busy(sd, wid, label, sent, str(path))
        fio.pane_label(sd, wid, fio.pane_title(sd, wid, label))
    print(f"{wid} {label} sent")
    return label


def states(sd: str | Path, sync: bool = True) -> dict[str, str | None]:  # herdr calls; sync=False lists without mirroring stop records (#996)
    sd = Path(sd)
    live = {k: v for k, v in fs.workers(sd).items() if v.get("machine") and v.get("state") != "stopped"}
    for wid, w in live.items():  # a busy worker's stop records are mirrored before its state is read
        if sync and w.get("state") == "busy":
            fr.sync(sd, wid)
    out: dict[str, str | None] = {}
    for m in sorted({v["machine"] for v in live.values()}):
        try:
            with hc.on(m):
                listed = hc.agent_states()
        except hc.HerdrError:  # an unreachable machine is unknown, never dead
            listed = None
        for wid, w in live.items():
            if w["machine"] != m:
                continue
            name = fs.name_of(sd, wid, w)
            if listed is None:
                out[name] = None
            elif name in listed:
                out[name] = listed[name]
                if w.get("state") == "busy" and listed[name] in ("idle", "done") and fra.signed_out_stop(fio.latest_stop(sd, wid, int(w.get("sent") or 0))):  # a turn that ended on a sign-in error is blocked, not asked (#1093)
                    out[name] = "blocked"
                    acct = w.get("account") or ""
                    fleet_placement.skip(sd, m, f"account {acct.split('@')[0]} is not signed in on {m}")  # named once on stderr
    return out


def stop(sd: str | Path, wid: str) -> None:
    sd = Path(sd)
    w = fs.load(sd)["workers"][wid]  # KeyError for an unknown worker
    rec, was = w["remote"], w.get("state")
    fr.sync(sd, wid)  # the last stop record and transcript stay on this machine
    with hc.on(rec["label"]):
        with _quiet():
            hc.exit_agent(fs.name_of(sd, wid, w))
        with _quiet():
            hc.close_pane(w["pane_id"])
    fs.set_state(sd, wid, "stopped")
    if was != "stopped":
        import fleet  # noqa: PLC0415 | lazy
        fleet._tel_worker_stop(sd, w, "STOPPED")
    try:
        fr.drop(rec["label"], rec.get("project") or str(sd.resolve().parent), rec["name"])
    except fr.RemoteError as e:
        print(f"{wid} tree kept on {rec['label']}: {e}", file=sys.stderr)


def send_task(sd: str | Path, wid: str, plan: str | Path, tasks: list[str], sl_path: str | Path) -> None:
    sd = Path(sd)
    w = fs.load(sd)["workers"][wid]  # KeyError for an unknown worker
    rec, project = w["remote"], Path(w["remote"]["project"])
    mapped = _mapper(sd, project, rec["tree"], rec["plugin"], plan)
    msg = mapped(fio.task_message(plan, tasks, sl_path, SUPERLITE_ROOT, w.get("tier", "sonnet"), ledger=sd / "progress.md").encode("utf-8", "surrogateescape")).decode("utf-8", "surrogateescape")
    if sd.resolve().is_relative_to(project.resolve()):  # the briefs/ files written since the last push ride along (#1090)
        news, listing = briefs_delta(sd, wid)
        try:
            if news:
                fr.push(rec["label"], str(project), rec["name"], None, [str((sd.resolve() / "briefs" / n).relative_to(project.resolve())) for n in news])
        except fr.RemoteError as e:
            raise OSError(str(e)) from None
        _briefs_sent(sd, wid, listing)
    sync_config(sd, wid, rec, project, mapped)
    label, sent = ",".join(tasks), fio.now_ms()
    with hc.on(rec["label"]):
        _prompt(fs.name_of(sd, wid, w), msg, w.get("account") or "")
        pt.record_sent(sd, str(plan), tasks)  # the blocks as sent, for lint --stable (#1315)
        fio._busy(sd, wid, label, sent)
        fio.pane_label(sd, wid, fio.pane_title(sd, wid, label))
    print(f"{wid} {label} sent")


def run_script(label: str, cwd: str, script: str, out: str, title: str) -> str:  # a Herdr workspace on the host runs `script` in cwd under sh; output and a final "exit N" line go to out; returns the workspace id
    q = shlex.quote
    d = os.path.dirname(out) or "."
    full = f'mkdir -p {q(d)}; ( cd {q(cwd)} && {script} ) > {q(out + ".tmp")} 2>&1; echo "exit $?" >> {q(out + ".tmp")}; mv {q(out + ".tmp")} {q(out)}'  # a subshell: an `exit` of the script still leaves the exit line
    with hc.on(label):
        ws, pane = hc.create_workspace(title, cwd, {})
        try:
            hc.run_in_pane(pane, f"sh -c {q(full)}")
        except hc.HerdrError:  # the caller never got the workspace id: close it here
            with _quiet():
                hc.close_workspace(ws)
            raise
    workspace: str = ws
    return workspace


def script_result(label: str, out: str) -> tuple[int, str] | None:  # (exit code, output) once the script ended, None while out is absent or partial; a RemoteError propagates
    parts, offset = [], 0
    while True:  # fr.read returns one chunk per offset: read until an empty chunk
        data = fr.read(label, out, offset)
        if not data:
            break
        parts.append(data)
        offset += len(data)
    text = b"".join(parts).decode("utf-8", errors="replace").rstrip("\n")
    lines = text.split("\n")
    m = re.fullmatch(r"exit (\d+)", lines[-1]) if text else None
    if not m:
        return None
    return int(m.group(1)), "\n".join(lines[:-1])


def close_script(label: str, ws: str) -> None:  # close the script's workspace; a HerdrError is swallowed
    with hc.on(label), _quiet():
        hc.close_workspace(ws)
