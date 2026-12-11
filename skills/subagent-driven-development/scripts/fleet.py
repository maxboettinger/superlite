#!/usr/bin/env python3
"""Herdr fleet CLI: workers are Claude Code sessions in Herdr panes, one per pane.

    fleet.py on [--accounts A,B] [--plan P] | off | status [--all] [--titles] [--task-ids]
    fleet.py spawn [--role R] [--tier T] --plan P | stop [IDS...] [--all]
    fleet.py spawn --for-dispatch --plan P    (one dispatch round: dispatch, spawn, send)
    fleet.py spawn --role lead --plan P [--brief F] [--label L] [--wait]: a lead for the plan P in P's own worktree, its own session, fleet and run (#906); --plan names the lead's plan, the spawning fleet is the current directory's run
    fleet.py spawn --for-review Tn [Tm ...] | --package X --plan P    (write the review brief, start a package-reviewer, send it)
    fleet.py report IDS... [--plan P]    (print a worker's last report, or a report by label; read-only)
    fleet.py collect WID [--plan P]    (collect a remote write worker's late snapshot from its saved report again; exit 0 collected, 3 still BLOCKED, 2 refused: #984)
    fleet.py brief check FILE [--role R] [--plan P] [--label L] [--machine M]    (spawn's brief checks without a spawn: refusal lines on stderr, exit 2; writes nothing, #1250)
    fleet.py send | keys | wait     (delegated to fleet_io; wait takes --plan once per run, #1251)
    fleet.py run --layer headless|tui|evals|bench     (delegated to fleet_layer)
    fleet.py restore [--plan P]     (after a Herdr restart: delegated to fleet_restore)
    fleet.py resume WID --text T [--plan P]     (continue a stopped one-turn worker's session: delegated to fleet_resume)

Roles: implementer (default), fixer, package-reviewer, final-reviewer, research, checker, writer (see fleet_roles). Exit 2 with
`error: ...` on stderr for an unknown role or tier.
MCP (#576): implementers, fixers and package reviewers get the servers their project names through a generated `--mcp-config`; a server that fails its check is left out with one stderr line.
Exit 3 with a `BLOCKED: ...` line on stdout when a worker cannot start. `--for-dispatch` prints one
`Wn Tn[,Tm] sent` line per worker, `BLOCKED: Tn[,Tm] not sent (<reason>)` for a line that got no worker
(the other lines still go out; exit 3), `QUEUED: Tn[,Tm] not sent (machine busy ...); ...` for a fresh line the machine
gate refused while a worker of the fleet is busy (no wait, no exit 3; the next round sends it, #916); the Wave 0 line
starts a haiku worker and sends it `briefs/wave0.md`.
Every subcommand but name first moves this session's fleet into its folder (#580).
`--plan P` (or `--plan=P`) is checked first, for every subcommand: a path that is neither file nor folder, or whose state folder cannot be
created, prints `error: --plan P: <reason>; ...` on stderr and exits 2, creating nothing (#372).
`spawn --brief F [--label L] [--wait [--timeout T]]` spawns, sends the brief and optionally waits in one call; a failed send stops the worker (`BLOCKED: Wn L not sent (...)`, exit 3) (#578).
A pane still not a shell after the retry (`not an available shell`, or Herdr's canonical-mode refusal, #1151) is closed and started once more in a fresh pane (`NoShell`, #551).
`status` probes each ready or busy worker's agent: a gone one is marked dead (`W1 dead`, hidden after) with its fresh-spawn line, a busy one whose turn ended shows `reported` (#579).
`report W` reads a busy worker's ended but uncollected turn from its transcript, read-only (#579).
A start that fails with `not an available shell` (a freed pane) or Herdr's canonical-mode refusal (`terminal is in canonical mode`, #1151) is retried once after SHELL_PAUSE_S (`start_on_shell`).
`spawn --for-dispatch` also stops the ready implementers an earlier dispatch dropped from pool.json (#424).
`spawn --for-dispatch` sends no task to a worker fleet.json marks busy, such as one still answering a `send --text` (dispatch leaves it out of the idle agents) (#553).
A stalled prime waits up to STALL_WAIT_MS for a late start, then is resent once; a start that stays slow is retried once on another account (#428).
`--for-dispatch` ends with one `review: Tn (<why>); run ... fleet spawn --for-review Tn --plan P` line per committed task that matches a review reason and has no review yet (#422).
A primed worker whose pane shows the folder trust dialog gets Down, Enter and the prime once more; one-turn roles and leads check the screen once after the start; a dialog that stays open is named in the BLOCKED line (#514).
`spawn --for-dispatch|--for-review|--package` accept the run folder as `--plan`: it becomes the plan file stable.json, pool.json or plan.md names, else exit 2 (#508).
While the run's fleet.json says off, `spawn` (both forms) starts nothing: `BLOCKED: fleet is off in <state dir>; run sl fleet on [--plan P] first ...`, exit 3 (#355).
`stop` sends no `/exit` to a lean worker (its pane close ends it) and keeps `/exit` for a lead (#930); a plain `status` in a linked worktree adds a `worktree:` line when that worktree's own fleet disagrees on on/off with the folder it read (#904).
`stop` drops the worker's tree `worker-<id>` unless a live process marks it busy (#614).
While the budget is paused (spend above the cap), every `spawn` that names a `--plan` refuses: `BLOCKED: fleet spawn: budget: paused: ...`, exit 3, before any pane.
`spawn` (not `--for-dispatch`, which dispatch gates itself) refuses on a nearly full disk: `BLOCKED: fleet spawn: disk: ...`, exit 3; below the warn level it warns on stderr (#614). A local spawn from a launchd session other than Aqua, in a project that drives a Mac app, prints one `fleet: warning: launchd session ...` stderr line (#798).
`sl fleet restore` re-launches every worker and lead of the run after a Herdr restart, each resuming its own Claude session, and leaves a lead's ready workers to that lead; `status` names it after a worker found dead or resumed without its launch argv (#577, #1587).
`spawn --for-review|--package ... --note FILE` appends FILE to the generated review brief under `## Coordinator notes` (#604).
`spawn --role final-reviewer --brief F --note FILE` appends FILE to F itself under `## Coordinator notes`, once, before a packet's footer, before the worker starts (#1693).
That brief copies the lead's standing note, then the lead brief's "copy this sentence into every worker brief." sentences, before those notes (#1310).
`spawn --role writer --brief F` needs an `Output: <file>` line in F: the writer may write only that file, inside the project or the run folder (#604).
A remote dispatch write worker gets its pool.json entry, busy on its task, and `--for-dispatch` re-adds a lost one and drops a taskless one first, so a task is never sent twice (#1057).
A worker whose spawner pins GH_CONFIG_DIR (a sealed golden lead) starts with the lead's `--settings <state>/gh-seal-settings.json` and `--plugin-dir <this checkout>` (#1049).
`spawn --brief F` (every role but lead) refuses with exit 2 before any pane when F lies outside the project, the run folder and the plugin skills folder, or when F (with the plan's Global constraints) or a review spawn's `--note` names an existing path outside the project, the run folder and the plugin skills folder outside fenced code blocks; system folders such as /dev and /usr do not count (#1015). A research worker on this machine may name any existing outside path; a remote one keeps the check; spawn keeps such a worker here (#1158).
The brief and note checks read quoted text as text (fenced blocks, the standing-note block, a finding's quote) and skip paths missing on this machine (`fleet_io.brief_outside`, #1089, #1107).
A line outside a fenced block that starts with `Do not touch:` or `Off-limits:` (after an optional bullet, quote mark, number or bold) names a path the worker must not open, so these checks skip that one line (`OFF_LIMITS`, #1219).
`spawn --brief F` (every role but lead) refuses with exit 2 before any pane when F names the worker's own report file (`<run>/fleet/reports/<label>.md` or `.json`): fleet wait overwrites it with the worker's reply (#1094).
A session's private state folder (`<superlite home>/sessions/<sid>.d/.superlite`) spawns its workers in the launch folder's git root (`$CLAUDE_PROJECT_DIR`, else the cwd; `state.project`), and its brief check judges paths against that project (#1088).
A private state folder outside the project gets `Read(//<sd>/**)` (and `Edit(//<sd>/**)` for every role but writer and research) in the worker's one --allowedTools list instead of `--add-dir`, so Claude Code shows no trust dialog for it (#1117).
A machine the project's `.superlite/placement.json` excludes is never placed, and `fleet spawn --machine` naming it exits 2 (#1096).
"""

from __future__ import annotations

import argparse
import contextlib
import importlib
import io
import json
import os
import re
import signal
import sys
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence
    from types import FrameType, ModuleType

sys.path.insert(0, str(Path(__file__).resolve().parent))
import accounts as ac  # noqa: E402
import fleet_state as fs  # noqa: E402
import fleet_waits  # noqa: E402
import herdr_client as hc  # noqa: E402
import jsonfile  # noqa: E402
import machine_load as ml  # noqa: E402
import pool  # noqa: E402
import routing  # noqa: E402
import run_config  # noqa: E402
import state  # noqa: E402
import usage_limits  # noqa: E402
import worker_backend  # noqa: E402

TRUST = "Yes, I trust this folder"
SHELL_PAUSE_S = 3.0
SHELL_MSG = "not an available shell"
CANON_MSG = "terminal is in canonical mode"  # herdr refuses a start line over the tty's canonical-mode line limit before the shell prompt, #1151
SHELL_MSGS = (SHELL_MSG, CANON_MSG)
PASS_THROUGH = ("CLAUDE_CODE_PLUGIN_CACHE_DIR", "GH_CONFIG_DIR")  # GH_CONFIG_DIR: a sealed golden run's empty gh folder reaches the lead and its workers
GH_TOKENS = ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN")
GH_SEAL_FILE = "gh-seal-settings.json"
PLUGIN_ROOT = Path(__file__).resolve().parents[3]  # the checkout these scripts belong to
T3_REFUSALS = {  # the one stderr line a Herdr-only command prints under a T3 fleet (spec 1); `run` takes the layer name. A lead and a remote worker start on Herdr inside a T3 run, as backlog leads do (#1534, #1535)
    "restore": "error: fleet restore: Herdr-only; a T3 worker keeps its own thread, so there is no pane to bring back",
    "resume": "error: fleet resume: Herdr-only; to continue a T3 worker send to its thread with sl fleet send",
    "keys": "error: fleet keys: Herdr-only; a T3 worker has no pane to type into, use sl fleet send",
    "run": "error: fleet run --layer: Herdr-only; run `python3 scripts/test_layers.py run {layer}` as a background command and wait for it with t3_background_wait",
    "sealed": "error: fleet spawn: a sealed run (GH_CONFIG_DIR is set) is Herdr-only; its gh seal has no T3 path",
}
T3_PLACEMENT = "backend: t3 (a worker placed on a machine runs in a Herdr pane there; workers on this machine are T3 threads)"  # `fleet placement`'s second line under a T3 run (#1534)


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
STALL_WAIT_MS = 30000  # herdr's own prompt window is a fixed 5 s; a slow start gets this long to show working or blocked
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


OFF_LIMITS = re.compile(r"^\s*(?:[-*+>]\s+|\d+[.)]\s+)?(?:\*\*|__)?(?:do not touch|off-limits)(?:\*\*|__)?\s*:", re.I)
OUT_TOKEN = re.compile(r"(?<![^\s`'\"(\[{<=,>])(?:file://)?((?:/|~/|\.\./)[\w.@%+#~-][\w.@%+#~/-]*)")
COPY_TOKEN = re.compile(r"(?<![^\s`'\"(\[{<=,>])(?:file://)?((?:/|~/|\.\./|\./|\.superlite/)[\w.@%+#~-][\w.@%+#~/-]*)")  # OUT_TOKEN plus ./ and .superlite/ (#1472)
SYSTEM_TOP = {"dev", "bin", "sbin", "usr", "etc", "System", "Library", "opt", "Applications", "proc", "sys"}


def main_checkout(project: str | Path) -> Path | None:  # the main checkout's root when PROJECT is a linked worktree, else None; reads .git files, no git process (#1067)
    try:
        dot = Path(project) / ".git"
        if not dot.is_file():
            return None
        m = re.match(r"gitdir:\s*(\S.*)", dot.read_text(encoding="utf-8").strip())
        if not m:
            return None
        rel_gitdir: str = m.group(1)
        gitdir = (Path(project) / rel_gitdir).resolve()
        cd = gitdir / "commondir"
        if not cd.is_file():  # a submodule gitdir has no commondir: not a linked worktree
            return None
        common = (gitdir / cd.read_text(encoding="utf-8").strip()).resolve()
        return common.parent if common.name == ".git" and common.is_dir() else None
    except OSError:
        return None


def _plain_text(text: str) -> str:  # TEXT without fenced code blocks and Do not touch: / Off-limits: lines
    keep: list[str] = []
    fence: tuple[str, int] | None = None
    for line in text.splitlines(keepends=True):  # fenced code blocks (diffs, logs) are content, not input paths
        s = line.strip()
        if fence is None:
            if s.startswith("```") or s.startswith("~~~"):
                fence = (s[0], len(s) - len(s.lstrip(s[0])))
            elif not OFF_LIMITS.match(line):  # a Do not touch: / Off-limits: line names paths the worker must not open (#1219)
                keep.append(line)
        elif s.startswith(fence[0] * fence[1]) and not s.strip(fence[0]):  # closing fence: same char, at least as long
            fence = None
    return "".join(keep)


def missing_copies(text: str, sd: str | Path, project: str | Path, output: str | Path | None = None) -> list[str]:  # path tokens of TEXT under <sd>/briefs/ that do not exist, the Output: file excepted, first-seen (#1472)
    import findings  # noqa: E402 | lazy
    import fleet_roles  # noqa: E402 | lazy
    kept = _plain_text(findings.unquoted(text, Path(sd))).splitlines()
    text = "\n".join(line for line in kept if not fleet_roles.OUTPUT_LABEL.match(line))
    briefs = (Path(sd) / "briefs").resolve()
    skip = None if output is None else Path(project, output).resolve()
    out: list[str] = []
    for m in COPY_TOKEN.finditer(text):
        if text[m.end():m.end() + 1] in ("<", "{", "*", "$"):  # a template, not a path
            continue
        tok = m.group(1).rstrip("./")
        if not tok or tok in out:
            continue
        real = Path(project, os.path.expanduser(tok)).resolve()
        if briefs in real.parents and not real.exists() and real != skip:
            out.append(tok)
    return out


def _warn_missing(text: str, sd: str | Path, output: str | Path | None = None) -> None:  # one stderr warning per missing run-folder copy; never raises (#1472)
    try:
        for tok in missing_copies(text, sd, state.project(sd), output):
            print(f"warning: the brief names {tok}, which does not exist under {sd}/briefs/: create the copy before the worker needs it, or drop the path (#1472)", file=sys.stderr)
    except Exception:  # noqa: BLE001 | a warning must not fail the command
        pass


def checkout_hint(paths: Sequence[str], sd: str | Path) -> str:  # per other git checkout the refused PATHS lie in, how to brief a worker there; "" without one (#1472)
    try:
        import fleet_io as fio  # noqa: E402 | lazy
        project = state.project(sd)
        own = {Path(r).resolve() for r in (project, state.git_root(project), main_checkout(project)) if r is not None}
        found: dict[Path, list[str]] = {}
        for tok in paths:
            root = state.git_root(fio.local_path(tok, project))
            if root is not None and root.resolve() not in own:
                found.setdefault(root, []).append(tok)
        return "".join(f"; {', '.join(toks)} {'lies' if len(toks) == 1 else 'lie'} in the git checkout {r}: brief a worker there with sl fleet on --plan {r}/.superlite, "
                       f"the brief under {r}/.superlite/briefs/ and sl fleet spawn --plan {r}/.superlite (#1472)" for r, toks in found.items())
    except Exception:  # noqa: BLE001 | the refusal stays as it was
        return ""


def outside_paths(text: str, project: str | Path, sd: str | Path, skills: str | Path | None = None) -> list[str]:  # path tokens of TEXT that exist (or sit in an existing folder) outside project, sd and the skills folder, first-seen, deduplicated (#1015; #1322: a ../ token only when it exists)
    if skills is None:
        import fleet_roles  # noqa: E402
        skills = fleet_roles.SKILLS
    if state.private(sd):  # a private folder is judged against the launch project (#1088)
        project = state.project(sd)
    bases = [Path(b).resolve() for b in (project, sd, skills)]
    root = main_checkout(project)  # the main checkout's root itself passes (#1067)
    out: list[str] = []
    text = _plain_text(text)
    for m in OUT_TOKEN.finditer(text):
        tok = m.group(1).rstrip("./")
        if not tok or tok in out:
            continue
        p = os.path.expanduser(tok)
        rel = p.startswith("../")
        if rel:
            p = os.path.join(str(project), p)
        p = os.path.normpath(p)
        if p.startswith("//"):
            p = "/" + p.lstrip("/")
        parts = p.split("/")
        if len(parts) > 1 and parts[1] in SYSTEM_TOP:
            continue
        parent = os.path.dirname(p)
        if not (os.path.exists(p) or (not rel and parent != "/" and os.path.isdir(parent))):
            continue
        real = Path(p).resolve()
        if root is not None and real == root:
            continue
        if any(real == b or b in real.parents for b in bases):
            continue
        out.append(tok)
    return out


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


def outside_error(what: str, where: object, paths: Sequence[str], sd: str | Path) -> str:  # the one-line refusal naming at most five outside paths (#1015)
    named = ", ".join(paths[:5]) + (f" and {len(paths) - 5} more" if len(paths) > 5 else "")
    return (f"error: {what} {where} names paths outside the project, the run folder and the plugin skills folder: {named}; "
            f"a worker cannot read them: copy each file into {sd}/briefs/ and name the copy, or drop the path (#1015)"
            '; a path the worker must not read or write may stay on a line that starts with "Do not touch:" or "Off-limits:", and fenced code blocks are not checked (#1219)'
            + checkout_hint(paths, sd))


def report_refusal(sd: str | Path, brief: str | Path, label: str, project: str | Path) -> str | None:  # the refusal when BRIEF names the worker's own report file, which fleet wait overwrites (#1094), else None
    rid = label.split(",")[0]
    rd = Path(sd).resolve() / "fleet" / "reports"
    reserved = {rd / f"{rid}.md", rd / f"{rid}.json"}
    text = Path(brief).read_text(encoding="utf-8", errors="replace")  # an unreadable outside brief keeps its location line (#1363)
    rx = r"(?:file://)?([^\s`'\"()\[\]{}<>,;:=]*fleet/reports/" + re.escape(rid) + r"\.(?:md|json))(?![\w-]|\.\w)"
    for m in re.finditer(rx, text):
        tok = m.group(1)
        p = Path(os.path.expanduser(tok))
        cands = [p] if p.is_absolute() else [Path(project) / tok, Path(sd) / tok, Path(sd).parent / tok]
        if any(c.resolve() in reserved for c in cands):
            return (f"error: brief {Path(brief).resolve()} names {tok}: fleet wait saves the worker's reply as {rd}/{rid}.md and {rd}/{rid}.json "
                    f"and would overwrite a report the worker writes there; name another file, such as {rd}/{rid}-full.md (#1094)")
    return None


def _output_line(brief: str | Path, root: str | Path, sd: str | Path, who: str) -> Path | None:  # the file on BRIEF's `Output:` line, absolute and inside root or sd, or None without the line
    text = Path(brief).read_text(encoding="utf-8")
    import fleet_roles  # noqa: E402 | lazy
    raw, bad = fleet_roles.output_line(text)
    if bad:  # an Output: line without a path is refused, never dropped (#1363)
        raise ValueError(f"{who} brief {Path(brief).resolve()} has an Output: line without a file path: `{bad}`; write Output: <file> with the path as its first word "
                         "(a list marker, bold label, backticks or a trailing note may stay) (#1363)")
    if raw is None:
        return None
    out = Path(os.path.normpath(Path(raw) if os.path.isabs(raw) else Path(root) / raw))
    real = out.resolve()
    for base in (Path(root), Path(sd)):
        b = base.resolve()
        if real == b or b in real.parents:  # resolved containment only: a symlink cannot lead out
            return real
    raise ValueError(f"{who} output {out} is outside {root} and {sd}")


def writer_output(brief: str | Path, root: str | Path, sd: str | Path) -> Path:  # the one file a writer brief names on its `Output:` line, which it must have
    out = _output_line(brief, root, sd, "writer")
    if out is None:
        raise ValueError(f"writer brief {Path(brief).resolve()} names no Output: <file> line")
    return out


def research_output(brief: str | Path, root: str | Path, sd: str | Path) -> Path | None:  # the one file a research brief may name for its worker to write, else None (#1252)
    return _output_line(brief, root, sd, "research")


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


def _late_prime(name: str) -> str | None:  # herdr wait: the state of a prime that started after herdr's stall window, else None
    try:
        st = hc.wait_state(name, ["working", "blocked"], STALL_WAIT_MS)
    except hc.HerdrError as e:
        if e.code != "timeout":
            raise
        return "idle" if _is_ready(hc.read_screen(name, SCREEN_ROWS)) else None
    if st == "working":
        return hc.wait_state(name, ["idle", "done", "blocked"], 180000)
    return "blocked" if st == "blocked" else None


def _keep(sd: str | Path, wid: str, why: str, screen: str | None, label: str) -> None:
    """Keep the screen of a worker that did not start and log it."""
    if screen is not None:
        d = Path(sd) / "fleet" / "screens"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{wid}.txt").write_text(screen, encoding="utf-8")
    try:
        import incident
        incident.append(Path(sd) / "incidents.jsonl", [incident.make_entry(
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


def _sync_remote_pool(sd: str | Path) -> tuple[list[str], list[str]]:  # -> (added ids, dropped ids) of this run's remote implementers' pool entries (#1057)
    sd = Path(sd)
    added: list[str] = []
    dropped: list[str] = []
    with fs.locked(sd):
        mine = {}
        for wid, w in fs.workers(sd).items():
            if w.get("machine") and w.get("role", "implementer") == "implementer":
                if Path(w.get("state_dir") or sd / "remote" / wid).resolve() == (sd / "remote" / wid).resolve():
                    mine[wid] = w
        if not mine:
            return added, dropped
        p = sd / "pool.json"
        data = pool.load(p)
        for ag in list(data.get("agents") or []):
            if ag.get("id") in mine and not pool.currents(ag):  # a remote write worker takes one task; commit_task cleared it
                pool.remove(data, ag["id"])
                dropped.append(ag["id"])
        for wid, w in mine.items():
            if w.get("state") in ("busy", "blocked") and w.get("task") and pool.find(data, wid) is None:
                ag = pool.add(data, wid, w.get("tier") or "sonnet", w["task"])
                ag.update({"backend": "herdr", "account": w.get("account"), "machine": w["machine"]})
                added.append(wid)
        if added or dropped:
            pool.save(p, data)
    return added, dropped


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
        import backlog_cap  # noqa: PLC0415
        import history  # noqa: PLC0415
        limit = backlog_cap.machine_cfg(history.home())["lead_weekly_max"]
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


def live_workers(sd: str | Path) -> int:  # workers of this run that hold a pane: every state but stopped and blocked
    return sum(1 for v in fs.workers(sd).values() if v.get("state") not in ("stopped", "blocked"))


def spawn(sd: str | Path, plan: str | Path, tier: str | None, project: str | Path, cfg: dict[str, Any] | None = None, env: Mapping[str, str] | None = None, role: str = "implementer", over: bool = False, machine_wait: float = 100.0, output: str | None = None, brief: bool = False, plain: bool = True, machine: str | None = None, task: str | None = None, remote_brief: str | None = None, bounds: dict[str, Any] | None = None, web: bool = False) -> dict[str, Any]:
    """One worker; a start that stays slow is retried once on another account.
    Implementers, fixers and package reviewers keep the MCP servers their project names or the stack default (`xcode` for an Xcode project), each checked first (#576).
    Every worker starts lean (#377): no MCP server (`--strict-mcp-config`; the exception is the line above), Chrome, skills or slash commands; Artifact, ListAgents, ReadNotifications and ReportFindings denied (LEAN_FLAGS, LEAN_DENY)."""
    if machine:  # a worker on a saved Herdr machine: its own gates and life, no local machine gate
        import fleet_remote_worker as frw  # noqa: E402 | lazy: it imports this module
        rkw: dict[str, Any] = {**({"task": task, "plan": str(plan)} if task else {}), **({"brief": remote_brief} if remote_brief else {})}  # a write worker's task or brief; a research worker passes none
        if web:  # only a set flag is passed on (#1252)
            rkw["web"] = True
        w = frw.spawn(sd, role, tier, project, machine, cfg, **rkw)
        if task and role == "implementer":  # a dispatch write worker is busy on its task from the start, like a local one (#1057)
            _register_pool(sd, w["id"], tier, w.get("account"), current=task, machine=machine)
        return w
    rank = 0 if role in ("package-reviewer", "final-reviewer") else 1  # a waiting review goes before a waiting implementer (#902)
    busy = ml.gate(f"fleet spawn ({role})", machine_wait, over, rank=rank, bounds=bounds, run_workers=(lambda: live_workers(sd)) if bounds else None)  # the first attempt only; the retry below is the same spawn
    if busy:
        print(f"BLOCKED: {BUSY_HEAD}{busy}{BUSY_TAIL}")
        raise SystemExit(3)  # before any pane
    kw: dict[str, Any] = {**({"output": output} if output is not None else {}), **({"brief": True} if brief else {}), **({"plain": False} if not plain else {}), **({"web": True} if web else {})}  # only the non-default flags, so an older _spawn signature still fits
    try:
        return worker_backend.for_run(sd, hc).spawn(Path(sd), plan, tier, project, cfg, env, role, None, **kw)
    except (_Slow, NoShell) as first:  # _SignedOut is a _Slow
        return worker_backend.for_run(sd, hc).spawn(Path(sd), plan, tier, project, cfg, env, role, first, **kw)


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


def _checker_preface(a: argparse.Namespace) -> str:  # the line a checker's brief earns when it names a simulator, else "" (#1363)
    if a.role != "checker":
        return ""
    import fleet_roles  # noqa: E402
    return fleet_roles.checker_preface(Path(a.brief).read_text(encoding="utf-8", errors="replace"))


def fleet_roles_text(w: dict[str, Any]) -> str:  # the brief-only preface for a worker without prime, else ""
    import fleet_roles  # noqa: E402
    return fleet_roles.BRIEF_ONLY if w.get("brief_only") else ""


def worker_spec(sd: str | Path, plan: str | Path, tier: str | None, project: str | Path, cfg: dict[str, Any] | None, env: Mapping[str, str] | None, role: str, after: _Slow | NoShell | None, output: str | None = None, brief: bool = False, plain: bool = True, web: bool = False, instances: Mapping[str, str] | None = None) -> dict[str, Any]:  # everything a worker needs before a pane or thread exists: account, ids, env, argv, record
    import fleet_roles  # noqa: E402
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
        import fleet_mcp  # noqa: E402
        import mcp_check  # noqa: E402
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


def _spawn(sd: str | Path, plan: str | Path, tier: str | None, project: str | Path, cfg: dict[str, Any] | None, env: Mapping[str, str] | None, role: str, after: _Slow | NoShell | None, output: str | None = None, brief: bool = False, plain: bool = True, web: bool = False) -> dict[str, Any]:
    sd = Path(sd)
    base = dict(os.environ) if env is None else env
    spec = worker_spec(sd, plan, tier, project, cfg, env, role, after, output=output, brief=brief, plain=plain, web=web)
    wid, name, account, cdir, agent, model, launch, argv, wenv, cwd, record = (spec[k] for k in ("wid", "name", "account", "cdir", "agent", "model", "launch", "argv", "wenv", "cwd", "record"))
    names, prime, solo, pool_tier, tail, shared = (spec[k] for k in ("names", "prime", "solo", "pool_tier", "tail", "shared"))
    try:
        pane = open_pane(sd, wid, cwd, wenv, record)
        _inflight(sd, wid, pane)  # a stop from here on blocks this worker and closes its pane (#783)
        with contextlib.suppress(OSError):  # the registry only spreads accounts; an unwritable one must not stop a spawn
            fs.register_agent(name, shared)  # other sessions count this worker on its claude-profile account
    except hc.HerdrError as e:
        _blocked(sd, wid, account, f"startup: {e.message or e.code}{tail}")
    def fail(why: str, screen: str | None = None, named: bool = True, slow: bool = False, shell: bool = False, signed_out: bool = False) -> None:
        fs.set_state(sd, wid, "blocked")
        _INFLIGHT.clear()  # only now: a vanished record leaves the pane to the Gone handler (#1311)
        if signed_out:
            mark_signed_out(sd, account)
            why = SIGNED_OUT_WHY
        try:
            hc.close_pane(pane)
        except hc.HerdrError:
            pass
        if signed_out and after is None:  # the caller starts it once more on another account
            _keep(sd, wid, why, screen, "fleet spawn retry")
            raise _SignedOut(wid, account, why)
        if signed_out:
            var = "" if ac.is_default_dir(cdir, base) else f"CLAUDE_CONFIG_DIR={cdir} "
            why += f"; sign in once ({var}claude, then /login), then rerun"
        if slow and after is None:  # the caller starts it once more on another account
            _keep(sd, wid, why, screen, "fleet spawn retry")
            raise _Slow(wid, account, why)
        if shell and after is None:  # the caller starts it once more in a fresh pane
            _keep(sd, wid, why, screen, "fleet spawn retry")
            raise NoShell(wid, account, why)
        _blocked(sd, wid, account, why + tail, screen, named)

    def first_line(screen: str, e: hc.HerdrError) -> str:
        return next((x.strip() for x in screen.splitlines() if x.strip()), e.message or e.code)

    st, screen, retried = "idle", "", ""
    try:
        try:
            retried = start_on_shell(name, pane, argv)
        except hc.HerdrError as e:
            screen = ""
            try:
                screen = hc.read_screen(name, SCREEN_ROWS)
            except hc.HerdrError:
                pass
            if e.code != "agent_not_ready" or TRUST not in screen:
                shell = no_shell(getattr(e, "message", ""))
                retried = getattr(e, "retried", "")
                fail(f"startup: {e.message if shell else first_line(screen, e)}{retried}", screen, slow=_slow(e), shell=shell)
            _accept_trust(name)
        seen = ""  # a failed read is an empty screen, as in fleet_lead
        try:
            seen = hc.read_screen(name, SCREEN_ROWS)
        except hc.HerdrError:
            pass
        if ac.sign_in_screen(seen):  # the account is signed out (#782)
            fail("", seen, signed_out=True)
        if not launch["prime"]:  # a one-turn worker may stand on the trust dialog too (#514)
            if _trust_open(seen):
                _accept_trust(name)
        if launch["prime"]:  # a one-turn worker gets its brief as the first message, no prime
            ask = f"Read {sd.resolve() / prime}, then reply READY"
            try:
                st = hc.prompt(name, ask, ["idle", "done", "blocked"], 180000)  # a pane on screen settles as idle, never done
            except hc.HerdrError as e:
                if e.code != "agent_prompt_stalled":  # a stall is the one error a second send can fix
                    raise
                st = _late_prime(name) or hc.prompt(name, ask, ["idle", "done", "blocked"], 180000)  # a late start is waited for, else resent once; a second stall is slow
            screen = hc.read_screen(name, SCREEN_ROWS)
            if _trust_open(screen):  # the dialog came up after the first prime: accept it, send the same prime once more
                _accept_trust(name)
                st = hc.prompt(name, ask, ["idle", "done", "blocked"], 180000)
                screen = hc.read_screen(name, SCREEN_ROWS)
    except hc.HerdrError as e:  # a failed key, wait or prime call must not leave a raw traceback
        fail(f"startup: {e.code}: {e.message}", slow=_slow(e))
    if launch["prime"] and (st == "blocked" or not _is_ready(screen)):
        size = ""  # read before `fail` closes the pane
        try:
            mine = next((x for x in hc.pane_layout(pane) if x["pane_id"] == pane), None)
            size = f" (pane {mine['rows']} rows, {mine['cols']} cols)" if mine else ""
        except (hc.HerdrError, KeyError):
            pass
        gone = "" if (sd / prime).is_file() else f"; no {sd.resolve() / prime}"  # the prime vanished while the worker started
        if ac.sign_in_screen(screen):
            fail("", screen, signed_out=True)
        if _trust_open(screen):
            fail(f"no READY: the folder trust dialog is still open in {cwd}; accept it once per account (start claude there on account {account}), then rerun", screen, named=False)
        fail("no READY" + size + gone, screen, named=False)
    if launch["pool"]:  # the pool entry first: a concurrent round must not see a ready worker outside the pool
        _register_pool(sd, wid, pool_tier, account)
    _store_session(sd, wid, name)
    fs.set_state(sd, wid, "ready")
    _launch_line(sd, wid, agent, model, account, pane)
    _INFLIGHT.clear()
    print(f"{wid} account={account} pane={pane} agent={agent}" + ("" if role == "implementer" else f" role={role}") + (f" mcp={','.join(names)}" if names else ""))
    return {"id": wid, "account": account, "pane_id": pane, "agent": agent, "model": model, "role": role, **({"brief_only": True} if solo else {})}


def _machine_line() -> None:  # the machine measurement as the status line; nothing while both checks are off or on any error
    try:
        if ml.enabled():
            print(ml.snapshot_text())
    except Exception:  # noqa: BLE001 | a status line must not fail the status
        pass


BUSY_HEAD, BUSY_TAIL = "fleet spawn: ", "; rerun later, or pass --over-limit"  # the machine gate's BLOCKED reason
QUEUE_TAIL = "the next round sends it once a worker finishes, or pass --over-limit"  # #916


def _in_flight(sd: str | Path) -> bool:  # a worker of this fleet is busy, so a later round gets room or a worker back
    return any(v.get("state") == "busy" for v in fs.workers(sd).values())


def _spawn_quiet(sd: str | Path, plan: str | Path, tier: str | None, project: str | Path, over: bool = False, machine_wait: float = 100.0, bounds: dict[str, Any] | None = None, **extra: str) -> tuple[dict[str, Any] | None, str | None]:  # -> (worker dict, None) or (None, reason of the BLOCKED lines)
    buf = io.StringIO()
    ex: dict[str, Any] = {**({"bounds": bounds} if bounds else {}), **extra}
    try:  # spawn prints its own worker or BLOCKED line; a dispatch round reports one line per dispatch line instead
        with contextlib.redirect_stdout(buf):
            return spawn(sd, plan, tier, project, over=over, machine_wait=machine_wait, plain=False, **ex), None
    except SystemExit as e:
        if e.code != 3:
            raise
        lines = [x.strip() for x in buf.getvalue().splitlines() if x.strip()]
        return None, "; ".join(x[len("BLOCKED: "):] if x.startswith("BLOCKED: ") else x for x in lines) or "spawn blocked"


def _dropped_ready(sd: str | Path) -> list[str]:  # ready implementers pool.json no longer lists (an earlier dispatch evicted them)
    p = Path(sd) / "pool.json"
    if not p.exists():
        return []
    listed = {a.get("id") for a in pool.load(p).get("agents") or []}
    return [k for k, v in fs.workers(sd).items() if v.get("state") == "ready" and (v.get("role") or "implementer") == "implementer" and not v.get("machine") and k not in listed]


def _dispatch_machine(sd: str | Path, plan: str | Path, project: str | Path, machine: str, lines: Sequence[tuple[str, str]], sl: str, fio: ModuleType) -> int:  # each ready task gets its own remote implementer
    import fleet_remote_worker as frw  # noqa: E402 | lazy
    blocked = False
    for tasks, decision in lines:
        if decision.startswith("wave0") or not (decision.startswith(("fresh", "agent=", "poll"))):
            print(f"BLOCKED: {tasks} not sent (no remote dispatch for: {decision}; run Wave 0 without --machine)" if decision.startswith("wave0") else f"BLOCKED: {tasks} not sent (no remote dispatch for: {decision})")
            blocked = True
            continue
        tier = (re.search(r"\btier=(\S+)", decision) or [None, "sonnet"])[1]
        for t in [x for x in tasks.split(",") if x]:  # a batch line is split into single tasks
            w, why = _spawn_quiet(sd, plan, tier, project, machine=machine, task=t)
            if why is None:
                assert w is not None  # a spawn without a reason came back with its worker
                try:
                    frw.send_task(sd, w["id"], plan, [t], sl)
                    print(f"{w['id']} {t} sent machine={machine}")
                    continue
                except (fio.hc.HerdrError, OSError, KeyError) as e:
                    stop(sd, [w["id"]])
                    why = getattr(e, "message", "") or getattr(e, "code", "") or str(e)
            print(f"BLOCKED: {t} not sent ({why})")
            blocked = True  # the next task still goes out
    return 3 if blocked else 0


def _placed(sd: str | Path, role: str, project: str | Path, tier: str | None = None, brief: str | None = None) -> str | None:  # the machine placement picks for a new worker, or None for local; off, or any failure, means local
    try:
        import fleet_placement as fp  # noqa: E402 | lazy; a T3 run places too: the remote worker is a Herdr pane on its machine (#1534)
        if tier == "haiku" or not fp.enabled(sd):
            return None
        return fp.choose(sd, role, project, brief=brief)
    except Exception:  # noqa: BLE001 | placement never blocks a spawn
        return None


def _unavailable(sd: str | Path, machine: str, why: str | None) -> None:  # say the remote start failed and keep the machine out of placement for a while
    why = re.sub(r"^(BLOCKED: )?(fleet spawn: )?(machine " + re.escape(machine) + r": )?", "", why or "").strip() or "failed"
    import fleet_remote_account as fra  # noqa: PLC0415 | lazy
    acct = fra.signed_out_account(why)
    if acct:
        print(f"placement: account {acct} skipped on {machine} (not signed in there); local")
    else:
        print(f"placement: {machine} unavailable ({why}); local")
    try:
        import fleet_placement as fp  # noqa: E402 | lazy
        fp.skip(sd, machine, why)
    except Exception:  # noqa: BLE001
        pass


def _dispatch_placed(sd: str | Path, plan: str | Path, project: str | Path, tasks: str, decision: str, sl: str, fio: ModuleType) -> tuple[str, bool]:  # tasks of a fresh or poll line that placement puts on a machine -> (tasks left for local, blocked)
    tier = (re.search(r"\btier=(\S+)", decision) or [None, "sonnet"])[1]
    left = []
    for t in [x for x in tasks.split(",") if x]:
        m = _placed(sd, "implementer", project, tier)
        if not m:
            left.append(t)
            continue
        w, why = _spawn_quiet(sd, plan, tier, project, machine=m, task=t)
        if why is not None:  # the remote start failed: this task goes local
            _unavailable(sd, m, why)
            left.append(t)
            continue
        assert w is not None  # the start did not fail: its worker is there
        try:
            import fleet_remote_worker as frw  # noqa: E402 | lazy
            frw.send_task(sd, w["id"], plan, [t], sl)
            print(f"{w['id']} {t} sent machine={m}")
        except (fio.hc.HerdrError, OSError, KeyError) as e:  # the task did not land on the machine: it goes local like a failed start
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    stop(sd, [w["id"]])
            except Exception:  # noqa: BLE001 | an unreachable host must not block the task
                pass
            _unavailable(sd, m, f"{w['id']} not sent: {getattr(e, 'message', '') or getattr(e, 'code', '') or str(e)}")
            left.append(t)
    return ",".join(left), False  # a placed task never blocks: every failure sends it local


def for_dispatch(sd: str | Path, plan: str | None, project: str | Path, over: bool = False, machine_wait: float = 100.0, machine: str | None = None, place: bool = True, bounds: dict[str, Any] | None = None) -> int:  # one dispatch round, a line after the other
    import dispatch as dp  # noqa: E402 | lazy: only this command needs it
    import fleet_io as fio  # noqa: E402 | lazy
    import orchestrator  # noqa: E402 | lazy
    sd = Path(sd)
    import plan_tools as pt  # noqa: E402 | lazy
    plan = plan or str(pt.run_plan(sd) or dp.nt.DEFAULT_PLAN)  # as `dispatch`: stable.json, pool.json, plan.md
    shut = orchestrator.require(plan, "dispatch")  # human mode waits for approval, as `dispatch`
    if shut:
        return shut
    _sync_remote_pool(sd)  # a pruned remote entry back, a taskless one out (#1057)
    pp = sd / "pool.json"
    if pp.exists():  # a worker's baseline is what it held at READY; read outside the lock, written under it
        found = {}
        for ag in pool.load(pp).get("agents") or []:
            if ag.get("backend") in ("herdr", "t3") and ag.get("baseline_k") is None:
                k = fio.baseline_k(sd, ag["id"])
                if k is not None:
                    found[ag["id"]] = k
        if found:
            with fs.locked(sd):
                data = pool.load(pp)
                for ag in data.get("agents") or []:
                    if ag["id"] in found:
                        ag["baseline_k"] = found[ag["id"]]
                pool.save(pp, data)
    lines, evict = dp.run(plan, pp, sd / "progress.md", cap=sys.maxsize)  # every ready task goes out, no cap of 10
    dp.render([], evict)  # the `evict=` lines on stderr; the dispatch lines themselves become the worker lines below
    sl, root = str(fio.HERE / "sl"), str(fio.HERE.parents[2])
    if machine:  # remote write workers: one fresh worker per task, never a reused one; each gets a pool entry busy on its task (#1057)
        return _dispatch_machine(sd, plan, project, machine, lines, sl, fio)
    state_of = {k: v.get("state") for k, v in fs.workers(sd).items()}
    ids = [k for k in evict if state_of.get(k) == "ready"]  # an evicted busy worker finishes its task
    ids += [k for k in _dropped_ready(sd) if k not in ids]  # #424: dropped by an earlier round
    for wid in stop(sd, ids):
        print(f"stopped {wid}")
    blocked = False
    deadline = time.monotonic() + machine_wait  # one wait budget for the whole round
    full = None  # the machine-busy reason once the gate refused this round while a worker is busy (#916)

    def fresh(tier: str | None) -> tuple[str | None, str | None, bool]:  # -> (worker id or None, reason or None, queued)
        nonlocal full
        if full is not None:  # no room this round: the later fresh lines wait for the next one, untried
            return None, full, True
        wait = 0.0 if _in_flight(sd) else max(0.0, deadline - time.monotonic())  # a busy worker frees room for the next round: no wait
        bk: dict[str, Any] = {"bounds": bounds} if bounds else {}
        w, why = _spawn_quiet(sd, plan, tier, project, over, wait, **bk)
        if why and why.startswith(BUSY_HEAD + "machine busy") and _in_flight(sd):
            full = why[len(BUSY_HEAD):].removesuffix(BUSY_TAIL)
            return None, full, True
        return (str(w["id"]) if w else None), why, False

    for tasks, decision in lines:
        why, wid, brief, queued = None, None, None, False
        if place and decision.startswith(("fresh", "poll")):  # placement: tasks that go to a machine get a new worker each; the rest stays below
            tasks, placed_blocked = _dispatch_placed(sd, plan, project, tasks, decision, sl, fio)
            blocked = blocked or placed_blocked
            if not tasks:
                continue
        if decision.startswith("wave0"):  # one haiku worker, sent the Wave 0 brief that `wave0 --plan` wrote
            brief = sd / "briefs" / "wave0.md"
            if brief.is_file():  # no worker for a brief that is not there
                tier = (re.search(r"\btier=(\S+)", decision) or [None, "haiku"])[1]
                wid, why, queued = fresh(tier)
            else:
                why = "no .superlite/briefs/wave0.md; run wave0 --plan PLAN"
        elif decision.startswith("fresh"):
            tier = (re.search(r"\btier=(\S+)", decision) or [None, "sonnet"])[1]
            wid, why, queued = fresh(tier)
        elif decision.startswith("agent="):  # an idle worker of an earlier round
            wid = decision.split()[0].split("=", 1)[1]
            why = None if wid in fs.load(sd)["workers"] else f"unknown worker {wid}"
        else:  # `poll ...` never resolves outside fleet mode
            why = f"no fleet decision: {decision}"
        if why is None:
            assert wid is not None  # every branch above that leaves no worker id sets why
            try:
                if brief is not None:
                    fio.send_brief(sd, wid, str(brief), tasks)  # prints `Wn T0 sent`
                else:
                    fio.send(sd, plan, wid, tasks.split(","), sl, root)  # prints `Wn Tn[,Tm] sent`
            except KeyError as e:  # a task id the plan does not know
                why = f"unknown task {e.args[0]}"
            except FileNotFoundError:  # the brief went away between the check and the send
                why = "no .superlite/briefs/wave0.md; run wave0 --plan PLAN"
            except fio.hc.HerdrError as e:
                why = e.message or e.code
        if queued:  # not a block: the tasks stay ready for the next round (#916)
            print(f"QUEUED: {tasks} not sent ({why}); {QUEUE_TAIL}")
        elif why is not None:
            if no_shell(why):
                why += "; rerun sl fleet spawn --for-dispatch"
            print(f"BLOCKED: {tasks} not sent ({why})")
            blocked = True  # the next line still goes out
    try:  # a hint failure must not fail the round
        for line in fio.hint_lines(sd, plan, sl):
            print(line)
    except (ValueError, OSError, KeyError) as e:
        print(f"warning: no review hints ({e})", file=sys.stderr)
    return 3 if blocked else 0


def for_review(sd: str | Path, plan: str | Path | None, project: str | Path, tasks: Sequence[str] | None, package: str | None = None, over: bool = False, machine_wait: float = 100.0, note: str | None = None, machine: str | None = None, bounds: dict[str, Any] | None = None) -> int:  # a package-reviewer for TASKS (or PACKAGE's committed tasks), brief written and sent
    import fleet_io as fio  # noqa: E402 | lazy
    sd = Path(sd)
    import plan_tools as pt  # noqa: E402 | lazy
    plan = plan or str(pt.run_plan(sd) or fio.nt.DEFAULT_PLAN)  # as for_dispatch
    tasks = list(dict.fromkeys(tasks or []))
    if tasks and package:
        print("error: --for-review takes task ids or --package, not both", file=sys.stderr)
        return 2
    if not tasks and not package:
        print("error: --for-review needs task ids or --package", file=sys.stderr)
        return 2
    commits = fio.ledger_commits(sd / "progress.md")
    try:
        if package:
            ids = fio.package_tasks(plan, package)
            if not ids:
                print(f"error: unknown package {package} (packages: {', '.join(fio.package_names(plan))})", file=sys.stderr)
                return 2
            tasks = [t for t in ids if commits.get(t)]
            if not tasks:
                print(f"BLOCKED: no committed task in package {package}")
                return 3
        else:
            by_id = fio.pt.Plan.load(str(plan)).by_id
            for t in tasks:
                if t not in by_id:
                    print(f"error: unknown task {t}", file=sys.stderr)
                    return 2
            for t in tasks:
                if not commits.get(t):
                    print(f"BLOCKED: {t} has no commit line in progress.md; run commit_task {t} first")
                    return 3
    except OSError as e:  # an unreadable plan
        print(f"error: {e}", file=sys.stderr)
        return 2
    try:  # a task that shares a file with an uncommitted one waits for the last commit (#741)
        pl = fio.pt.Plan.load(str(plan))
        held = []
        on_hold = fio.nt.held_tasks(sd / "progress.md")  # a held task is not waited for (#1373)
        for t in tasks:
            waiting = [g for g in fio.share_group(pl, t) if not commits.get(g) and g not in on_hold]
            if waiting:
                files = [f for f in fio._shared_files(pl, fio.share_group(pl, t)) if f in fio._paths(pl.by_id[t])] or fio._paths(pl.by_id[t])
                held.append(f"BLOCKED: {t} shares {', '.join(files)} with {', '.join(waiting)}, not committed yet; run --for-review {t} {' '.join(waiting)} after {', '.join(waiting)} {'commits' if len(waiting) == 1 else 'commit'}")
        if held:
            print("\n".join(held))
            return 3
    except OSError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    label = "review-" + (re.sub(r"[^a-z0-9]+", "-", package.lower()).strip("-") if package else ",".join(tasks))
    f = sd / "briefs" / (label.replace(",", "-") + ".md")
    f.parent.mkdir(parents=True, exist_ok=True)
    body = fio.review_brief(sd, plan, tasks, str(fio.HERE / "sl"), str(fio.HERE.parents[2]), package)
    import orchestrator  # noqa: E402 | lazy
    body = with_constraints(body, orchestrator.plan_file(sd, str(plan)))  # before the notes
    import findings  # noqa: E402 | lazy
    standing = findings.standing_note(sd)
    if standing:  # the lead's standing note, once, after the constraints (#738)
        body = body.rstrip("\n") + "\n\n" + "\n".join(standing) + "\n"
    rules = findings.worker_rules(sd)
    if rules:  # the lead brief's sentences for every worker brief, before the notes (#1310)
        body = body.rstrip("\n") + "\n\n" + "\n".join(rules) + "\n"
    if note and note.strip():
        body = body.rstrip("\n") + "\n\n## Coordinator notes\n\nThese notes add to the review above; review every task and file it lists all the same.\n\n" + note.strip() + "\n"
    f.write_text(body, encoding="utf-8")
    mkw: dict[str, Any] = {"machine": machine, "remote_brief": str(f)} if machine else {}  # the remote reviewer's start commit carries the brief
    bk: dict[str, Any] = {"bounds": bounds} if bounds else {}
    w = spawn(sd, plan, None, project, role="package-reviewer", over=over, machine_wait=machine_wait, **bk, **mkw)  # prints its own Wn or BLOCKED line; exit 3 stays
    try:
        fio.send_brief(sd, w["id"], str(f), label)  # prints `Wn review-.. sent`
    except (fio.hc.HerdrError, OSError, KeyError) as e:
        stop(sd, [w["id"]])  # close the reviewer just spawned, so a rerun does not leave two
        print(f"BLOCKED: {w['id']} {label} not sent ({getattr(e, 'message', '') or getattr(e, 'code', '') or e})")
        return 3
    _report_line(sd, w["id"], label)
    with fs.locked(sd):
        data = fs.load(sd)
        data["workers"][w["id"]]["review"] = tasks
        fs.save(sd, data)
    return 0


def _close_machine_workspace(sd: str | Path, machine: str) -> None:  # the last live worker of `machine` stopped: forget and close its workspace
    with fs.locked(sd):
        data = fs.load(sd)
        if [v for v in data["workers"].values() if v.get("machine") == machine and v.get("state") != "stopped"]:
            return
        slot = (data.get("machines") or {}).pop(machine, None)
        if not slot:
            return
        fs.save(sd, data)  # state first, as for the local workspace
    try:
        with hc.on(machine):
            hc.close_workspace(slot["workspace_id"])
    except hc.HerdrError:
        pass


def slash_commands(w: dict[str, Any]) -> bool:  # whether the worker's agent takes slash commands (#930)
    argv = (w.get("launch") or {}).get("argv")
    if isinstance(argv, list):
        return "--disable-slash-commands" not in argv
    return bool(w.get("role") == "lead")  # older records: only a lead keeps slash commands


def worktree_line(sd: str | Path, on: bool) -> str | None:  # a git call: names the cwd worktree's own fleet when it disagrees with the folder status read (#904)
    try:
        top = state.worktree_top(".")
    except OSError:  # a status line must not fail the status
        return None
    if top is None or not (Path(top) / ".superlite").is_dir():
        return None
    W, S = (Path(top) / ".superlite").resolve(), Path(sd).resolve()
    if W == S or fs.is_on(W) == on:
        return None
    if on:  # the worktree is off
        return f"worktree: fleet is off in {W}, the folder fleet spawn --plan {W} checks (this status read {S}); run sl fleet on --plan {W} first"
    return f"worktree: fleet is on in {W}, the folder fleet spawn --plan {W} uses (this status read {S}); sl fleet status --plan {W} shows its workers"


def other_fleet_lines(sd: str | Path, sid: str | None = None) -> list[str]:  # one line per other fleet of the session that holds workers not stopped (#1471)
    try:
        sid = sid or state.session_id()
        if sid is None:
            return []
        import fleet_io as fio  # noqa: E402 | lazy
        own = fs.path(sd).resolve().parent
        lines: list[str] = []
        for h in fs.session_fleets(sid):
            h = h.resolve()
            if h == own:
                continue
            live = sorted(((k, v) for k, v in fs.workers(h).items() if v.get("state") != "stopped"), key=lambda kv: (len(kv[0]), kv[0]))
            if not live:
                continue
            runs = (fio.run_of(v) for _, v in live)
            run = next((r.resolve() for r in runs if r is not None and fs.path(r).resolve().parent == h), h)
            named = ", ".join(f"{k} {v.get('state')}" for k, v in live)
            lines.append(f"other fleet of this session: {run} has {len(live)} live worker{'s' if len(live) > 1 else ''} ({named}); sl fleet status --plan {run}")
        return lines
    except Exception:  # noqa: BLE001 | a status line must not fail the status
        return []


def _stop_line(w: dict[str, Any]) -> str:  # the t3-stop line the lead model acts on for a stopping T3 worker
    return str(importlib.import_module("fleet_t3").STOP_LINE).format(thread=w.get("thread"))


def _settle_line(w: dict[str, Any]) -> str:  # the t3-settle line the lead model acts on once a T3 worker's thread is done (#1565)
    return str(importlib.import_module("t3_client").settle_line(str(w.get("thread"))))


def _after_stop(sd: Path, wid: str, w: dict[str, Any], pdata: dict[str, Any] | None) -> None:  # the tail of every finished stop: dropped task, telemetry, worker tree, pool entry
    _record_dropped(sd, wid, w)
    _tel_worker_stop(sd, w, "STOPPED")
    if sd.name == ".superlite":  # the worker's tree is no longer needed (#614)
        try:
            import trees  # noqa: E402 | lazy
            if not trees.is_busy(sd.parent, f"worker-{wid}"):
                trees.drop(sd.parent, f"worker-{wid}")
        except Exception:  # noqa: BLE001 | cleanup is best effort
            pass
    if pdata is not None:
        pool.remove(pdata, wid)


def finish_stopping(sd: str | Path) -> list[str]:  # finish every `stopping` T3 worker whose thread is idle or gone: stopped, registry retired, pool entry dropped; one line each (spec 6)
    sd = Path(sd)
    stopping = {k: v for k, v in fs.workers(sd).items() if v.get("state") == "stopping" and worker_backend.of_worker(v) == "t3"}
    if not stopping:
        return []
    sts, listed = worker_backend.get("t3", hc).states([sd])
    p = sd / "pool.json"
    pdata = pool.load(p) if p.exists() else None
    lines: list[str] = []
    for wid, w in stopping.items():
        st, known = worker_backend.lookup(sts, listed, sd, wid, w)
        if not known or st not in (None, "idle"):  # still working, blocked or unreadable: the interrupt is pending
            continue
        with fs.locked(sd):  # one caller finishes a worker: a concurrent wait loop and command both read it `stopping`
            data = fs.load(sd)
            cur = data["workers"].get(wid)
            if cur is None or cur.get("state") != "stopping":
                continue
            cur.update({"state": "stopped", "task": None})
            fs.save(sd, data)
        if w.get("nonce"):
            importlib.import_module("t3_registry").retire(str(w["nonce"]))
        _after_stop(sd, wid, w, pdata)
        lines.append(f"{wid} stopped (thread {w.get('thread')} {'gone' if st is None else st})")
        if st is not None and w.get("thread"):  # an idle thread is settled; a gone one is not in T3 any more (#1565)
            lines.append(_settle_line(w))
    if pdata is not None and lines:
        pool.save(p, pdata)
    return lines


def stop(sd: str | Path, ids: Sequence[str] | None = None, all_: bool = False, keep_workspace: bool = False, every: bool = False) -> list[str]:  # the workers stopped; a T3 worker with a pending interrupt is not in it (see _stop_run)
    return _stop_run(sd, ids, all_, keep_workspace, every)[0]


def _stop_run(sd: str | Path, ids: Sequence[str] | None = None, all_: bool = False, keep_workspace: bool = False, every: bool = False) -> tuple[list[str], list[str]]:  # (stopped ids, ids left `stopping`)
    sd = Path(sd)
    for line in finish_stopping(sd):  # a pending interrupt that landed since the last command
        print(line)
    live = {k: v for k, v in fs.workers(sd).items() if v.get("state") != "stopped"}
    import fleet_io as fio  # noqa: E402 | lazy
    targets: list[str] = ([k for k, v in live.items() if every or fio.of_run(sd, v)] if all_ else [i for i in (ids or []) if i in live])  # all_ stays in this run, every takes all runs (#1164)
    pending: list[str] = []
    p = sd / "pool.json"
    pdata = pool.load(p) if p.exists() else None
    for wid in targets:
        if live[wid].get("machine"):  # a remote worker: exit, close and tree drop run on its machine
            import fleet_remote_worker as frw  # noqa: E402 | lazy
            frw.stop(sd, wid)
            _record_dropped(sd, wid, live[wid])
            if pdata is not None:
                pool.remove(pdata, wid)
            _close_machine_workspace(sd, live[wid]["machine"])
            continue
        if live[wid].get("role") == "lead" and live[wid].get("lead_sd") and Path(live[wid]["lead_sd"]).is_dir():  # a lead's workers exit before the lead
            try:
                stop(Path(live[wid]["lead_sd"]), all_=True)
            except Exception:  # noqa: BLE001
                pass
        if worker_backend.of_worker(live[wid]) == "herdr":  # herdr: exit the agent (a lean agent gets no /exit: close_pane ends it, #930), close the pane
            result = worker_backend.for_worker(live[wid], hc).stop(sd, wid, live[wid])
        else:  # a T3 backend prints its stop line itself; the commands print it with the worker id; a stopped T3 thread gets a t3-settle line (#1565)
            with contextlib.redirect_stdout(io.StringIO()):
                result = worker_backend.for_worker(live[wid], hc).stop(sd, wid, live[wid])
        if result == "stopping":  # an interrupt is pending: the worker stays busy, its task and pool entry stay reserved (spec 6)
            fs.set_state(sd, wid, "stopping", live[wid].get("task"))
            pending.append(wid)
            continue
        fs.set_state(sd, wid, "stopped")
        if worker_backend.of_worker(live[wid]) == "t3" and live[wid].get("thread"):  # the thread is done: print the settle line next to the stop lines (#1565)
            print(_settle_line(live[wid]))
        if live[wid].get("role") == "lead" and live[wid].get("plan") and live[wid].get("lead_sd") and Path(live[wid]["lead_sd"]).is_dir():  # a plan lead's run reaches the main checkout before its worktree can go (#1418)
            try:
                import fleet_lead  # noqa: E402 | lazy
                line = fleet_lead.archive_lead_run(live[wid])
                if line:
                    print(f"{wid} {line}", file=sys.stderr)
            except Exception:  # noqa: BLE001 | never fails the stop
                pass
        _after_stop(sd, wid, live[wid], pdata)
    if pdata is not None and targets:
        pool.save(p, pdata)
    data = fs.load(sd)
    if data.get("workspace_id") and not [v for v in data["workers"].values() if v.get("state") != "stopped" and not v.get("machine")]:
        fs.set_workspace(sd, None, None)  # state first: closing the workspace kills the pane of a caller that runs inside it
        if not keep_workspace:  # `off` closes it itself, after it has said so
            try:
                hc.close_workspace(data["workspace_id"])
            except hc.HerdrError:
                pass
    return [t for t in targets if t not in pending], pending


def _record_dropped(sd: str | Path, wid: str, before: dict[str, Any]) -> None:  # the task a stop left uncollected, kept on the record; a stop with no task clears an older one (#1366)
    with fs.locked(sd):
        data = fs.load(sd)
        w = data["workers"].get(wid)
        if w is None:
            return
        collected = before.get("sent") and w.get("collected") == before.get("sent")  # a wait took the report while the agent exited
        if before.get("task") and not collected:
            w.update({"dropped": before["task"], "dropped_sent": before.get("sent")})
        else:
            w.pop("dropped", None)
            w.pop("dropped_sent", None)
        fs.save(sd, data)


def _dropped_where(sd: str | Path, wid: str, w: dict[str, Any]) -> str:  # where a dropped report can still be read: the last stop record's transcript, else the session
    import fleet_io as fio  # noqa: E402 | lazy
    rec = fio.latest_stop(sd, wid, 0)
    if rec and rec.get("transcript"):
        return f"transcript: {rec['transcript']}"
    return f"session {w['session']}" if w.get("session") else "no transcript recorded"


def _tel_fleet(sd: str | Path, on: bool, accounts: Iterable[str]) -> None:  # the `fleet` event of on and off; never raises
    try:
        import telemetry  # noqa: E402 | lazy
        telemetry.emit("fleet", sd=sd, on=on, accounts=list(accounts))
    except BaseException:  # a telemetry failure never changes the command
        pass


def brief_problems(sd: Path, brief: str | Path, role: str = "implementer", plan_arg: str | None = None, label: str = "", machine: str | None = None) -> list[str]:  # every refusal `spawn --brief` would print for BRIEF, in its order; no print, no write (#1250)
    if not Path(brief).is_file():
        return [f"error: brief not found: {Path(brief).resolve()}"]
    out = []
    if role == "writer":
        try:
            writer_output(brief, state.project(sd), sd)
        except ValueError as e:
            out.append(f"error: {e}")
    if role == "research":
        try:
            named = research_output(brief, state.project(sd), sd)
        except ValueError as e:
            out.append(f"error: {e}")
        else:
            if named is not None and machine not in (None, "local"):  # the file is written here (#1252)
                out.append(f"error: a research brief with an Output: line runs on this machine; drop --machine {machine} (#1252)")
    if role != "lead":  # a lead reads outside its worktree (#1015)
        import orchestrator  # noqa: E402
        try:
            plan = orchestrator.plan_file(sd, plan_arg)
        except Exception:  # noqa: BLE001 | no readable plan: the brief alone is checked
            plan = None
        fio = importlib.import_module("fleet_io")
        why = fio.brief_refusal(sd, brief, role, plan=plan, local=role == "research" and machine in (None, "local"))
        if why:
            out.extend(why.split("\n"))  # the location and named-paths lines are two lines (#1363)
        why = report_refusal(sd, brief, label or Path(brief).stem, state.project(sd))
        if why:
            out.append(why)
    return out


def _sd(a: argparse.Namespace) -> Path:
    return Path(state.resolve(getattr(a, "plan", None))).resolve()


def _brief_arg(argv: Sequence[str]) -> str | None:  # the value of the last --brief X or --brief=X, else None
    found = None
    for i, x in enumerate(argv):
        if x == "--brief" and i + 1 < len(argv):
            found = argv[i + 1]
        elif x.startswith("--brief="):
            found = x[len("--brief="):]
    return found


def before_footer(text: str, block: str) -> str:  # TEXT with BLOCK appended; before a review packet's `End of packet (N lines)` footer, whose counts it updates (#1693)
    body, _, last = text.rstrip("\n").rpartition("\n")
    if not re.fullmatch(r"End of packet \(\d+ lines\)", last):
        return text.rstrip("\n") + "\n\n" + block
    body = body.rstrip("\n") + "\n\n" + block.rstrip("\n")
    n = body.count("\n") + 1 + 2  # the blank line and the End line, as pt_review counts
    head = f"This packet has {n} lines and ends with `End of packet ({n} lines)`"
    body = re.sub(r"This packet has \d+ lines and ends with `End of packet \(\d+ lines\)`", head, body, count=1)  # the head line only, not a quote of it
    return body + f"\n\nEnd of packet ({n} lines)\n"


def with_constraints(text: str, plan: str | Path | None) -> str:  # TEXT with the plan's Global constraints appended as one section; unchanged when it has them, no plan, or none stated (#635); review and fix briefs keep it by ruling (#1059)
    if plan is None or re.search(r"^#{1,4}\s+Global constraints", text, re.I | re.M):
        return text
    import plan_tools  # noqa: E402 | lazy
    import wave0  # noqa: E402 | lazy
    lines = wave0.constraint_lines(plan_tools.Plan.load(str(plan)))
    if not lines:
        return text
    return before_footer(text, "## Global constraints\n\n" + "\n".join(lines) + "\n")


def add_constraints(brief: str | Path, plan: str | Path | None) -> bool:  # rewrite the brief file with the constraints section; whether it changed. Any error leaves it as it was (#635)
    try:
        p = Path(brief)
        old = p.read_text(encoding="utf-8")
        new = with_constraints(old, plan)
        if new == old:
            return False
        p.write_text(new, encoding="utf-8")
    except (Exception, SystemExit):  # noqa: BLE001 | a send never fails on it
        return False
    return True


FINAL_NOTE_INTRO = "These notes add to the review packet above; review everything it lists all the same, and answer each note in a finding or a Checked: line."


def with_note(text: str, note: str) -> str:  # TEXT with the notes block last before its footer (#1693); unchanged for a blank note or when the block is there
    if not note.strip():
        return text
    block = "## Coordinator notes\n\n" + FINAL_NOTE_INTRO + "\n\n" + note.strip() + "\n"
    body, _, last = text.rstrip("\n").rpartition("\n")
    if not re.fullmatch(r"End of packet \(\d+ lines\)", last):
        body = text
    if body.rstrip("\n").endswith(block.rstrip("\n")):  # by position: a quote of the block elsewhere does not count
        return text
    return before_footer(text, block)


def add_note(brief: str | Path, note: str, plan: str | Path | None = None) -> bool:  # give a final reviewer's brief the constraints and the notes block in one atomic write; whether it changed. Read and write errors propagate (#1693)
    p = Path(brief).resolve()  # the replace keeps a symlinked brief a link
    text = p.read_text(encoding="utf-8")
    try:
        new = with_constraints(text, plan)
    except (Exception, SystemExit):  # noqa: BLE001 | a send never fails on the constraints (#635)
        new = text
    new = with_note(new, note)
    if new == text:
        return False
    jsonfile.write_atomic(p, new, mode=p.stat().st_mode & 0o777, mkdir=False)  # a failed write leaves the brief as it was; the brief's permission bits stay
    return True


def _plan_arg(argv: Sequence[str]) -> str | None:  # the value of the last --plan P or --plan=P (argparse's pick), else None
    found = None
    for i, x in enumerate(argv):
        if x == "--plan" and i + 1 < len(argv):
            found = argv[i + 1]
        elif x.startswith("--plan="):
            found = x[len("--plan="):]
    return found


def _plan_args(argv: Sequence[str]) -> list[str]:  # every --plan P / --plan=P value, in order
    found = []
    for i, x in enumerate(argv):
        if x == "--plan" and i + 1 < len(argv):
            found.append(argv[i + 1])
        elif x.startswith("--plan="):
            found.append(x[len("--plan="):])
    return found


def _brief_check(argv: Sequence[str] | None) -> int:  # `brief check FILE`: spawn's brief refusals as lines, nothing written, no pane (#1250)
    p = argparse.ArgumentParser(prog="fleet.py brief")
    p.add_argument("action", choices=("check",))
    p.add_argument("file")
    p.add_argument("--role", default="implementer")
    p.add_argument("--plan")
    p.add_argument("--label", default="")
    p.add_argument("--machine", default=None)
    p.add_argument("--web", action="store_true")  # the research worker would be spawned with --web (#1363)
    a = p.parse_args(argv)
    import fleet_roles  # noqa: E402 | lazy
    a.role = fleet_roles.canon_role(a.role)
    err = fleet_roles.role_error(a.role)  # the text launch() raises for a spawn
    if err:
        print(err, file=sys.stderr)
        return 2
    probs = brief_problems(_sd(a), a.file, a.role, a.plan, a.label, a.machine)
    for line in probs:
        print(line, file=sys.stderr)
    if probs:
        if not probs[0].startswith("error: brief not found:"):
            print(fleet_roles.BRIEF_RULES, file=sys.stderr)
        return 2
    text = Path(a.file).read_text(encoding="utf-8", errors="replace")
    for line in fleet_roles.brief_warnings(text, a.role, a.web, sd=_sd(a)):
        print(line, file=sys.stderr)
    sd = _sd(a)
    output = None
    if a.role in ("writer", "research"):  # the brief passed above
        output = (writer_output if a.role == "writer" else research_output)(a.file, state.project(sd), sd)
    _warn_missing(text, sd, output)
    print(f"brief ok: {Path(a.file).resolve()} (role {a.role})")
    return 0


def _role_arg(argv: Sequence[str]) -> str | None:  # the value of the last --role X or --role=X, else None
    found = None
    for i, x in enumerate(argv):
        if x == "--role" and i + 1 < len(argv):
            found = argv[i + 1]
        elif x.startswith("--role="):
            found = x[len("--role="):]
    return found


def _plan_problem(plan: str | Path) -> str:  # why a --plan value cannot hold a run, or ""
    pp = Path(plan)
    if pp.exists() and not (pp.is_file() or pp.is_dir()):  # e.g. /dev/null
        return "not a plan file or folder"
    sd = state.plan_dir(plan).resolve()
    if sd.is_dir():
        return ""
    d = sd.parent
    while not d.exists() and d != d.parent:  # nearest existing ancestor
        d = d.parent
    return "" if d.is_dir() and os.access(d, os.W_OK) else f"cannot create {sd}"


def agent_gone(name: str, client: ModuleType | None = None) -> bool:  # True only when herdr says the agent does not exist; any other failure is unknown, so False
    c = client or hc
    try:
        c.agent_state(name)
    except Exception as e:  # noqa: BLE001
        return bool(getattr(e, "code", None) == "agent_not_found")
    return False


def _tel_worker_stop(sd: str | Path, w: dict[str, Any], status: str) -> None:  # one agent_stop line (DEAD or STOPPED) for a fleet worker; never raises
    try:
        import fleet_io  # noqa: PLC0415
        import telemetry  # noqa: PLC0415
        m = re.match(r"T\d+", str(w.get("task") or ""))
        busy = w.get("state") == "busy" and w.get("sent")
        dur = round((fleet_io.now_ms() - w["sent"]) / 1000, 1) if busy else None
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


def _is_dropped(w: dict[str, Any]) -> bool:  # stopped before its report was collected; a later send makes the record stale (#1366)
    return bool(w.get("state") == "stopped" and w.get("dropped") and w.get("dropped_sent") == w.get("sent"))


def _pane_state(sd: str | Path, wid: str, w: dict[str, Any], cache: dict[str, Any]) -> str | None:  # the pane's herdr state from one agent listing per command in CACHE; None when herdr is unreachable or lacks the agent (#1415)
    if worker_backend.of_worker(w) != "herdr":  # a T3 worker: its backend lists the states, once per command
        be = worker_backend.for_worker(w, hc)
        if be.name not in cache:
            cache[be.name] = be.states([Path(sd)])
        st, _known = worker_backend.lookup(*cache[be.name], sd, wid, w)
        return st
    if "v" not in cache:
        states = _hc_call("agent_states")
        cache["v"] = states if isinstance(states, dict) else {}
    st = cache["v"].get(fs.name_of(sd, wid, w))
    return st if isinstance(st, str) else None


def _ended_stop(sd: str | Path, wid: str, w: dict[str, Any], states: dict[str, Any] | None = None) -> dict[str, Any] | None:  # the stop record of a busy worker's turn that ended since its send, else None
    if (w.get("state") != "busy" and not _is_dropped(w)) or w.get("role") == "layer":  # a turn that ended before the stop stays readable (#1366)
        return None
    import fleet_io as fio  # noqa: E402 | lazy
    rec = fio.latest_stop(sd, wid, int(w.get("sent") or 0))
    kind = fio.stop_turn(rec["transcript"], rec["t"]) if rec and rec.get("transcript") else "answer"
    if kind == "after" or (kind == "note" and rec is not None and fio.now_ms() - rec["t"] < fio.NOTE_MS):  # a stop of an earlier turn is no answer (#1165)
        return None
    cache = states if states is not None else {}
    return None if _held_bg(rec, w, lambda: _pane_state(sd, wid, w, cache)) else rec  # a turn that ended on background work is no answer, unless released (#1196, #1415)


def _held_bg(rec: dict[str, Any] | None, w: dict[str, Any] | None = None, st: Callable[[], str | None] | None = None) -> bool:  # a bg stop that waits on the worker's own background work: not signed out, not a lead's fresh question
    import fleet_io as fio  # noqa: E402 | lazy
    import fleet_remote_account  # noqa: E402 | lazy
    if not (fio.waiting_bg(rec) and not fleet_remote_account.signed_out_stop(rec) and not (w is not None and fio._asks_main(w))):
        return False
    if st is not None and rec is not None and rec.get("transcript"):
        now = fio.now_ms()
        if now - int(rec["t"]) >= fio.BG_MS and fio.bg_released(rec, st(), now):  # herdr is read only for an old stop (#1415)
            return False
    return True


def _report(sd: Path, ids: Sequence[str]) -> int:  # print each worker's last report or a report by label; read-only
    rd = sd / "fleet" / "reports"
    ws = fs.workers(sd)
    bad = False
    states = {}  # one herdr listing for the whole command (#1415)
    for x in ids:
        label = x
        rd = sd / "fleet" / "reports"
        if x in ws:
            w = ws[x]
            rec = _ended_stop(sd, x, w, states)
            if rec is not None:  # a turn that ended and nobody collected: read it, change nothing
                import fleet_io as fio  # noqa: E402 | lazy
                tr = rec.get("transcript")
                t = (fio.report_text(tr) if tr else "") or ("" if tr else rec.get("last", ""))
                how = "before the stop; read-only" if w.get("state") == "stopped" else f"yet; read-only, collect with sl fleet wait {x}"  # a wait cannot collect a stopped worker
                print(f"{x} {w.get('task') or w.get('dropped') or x}: turn ended, not collected {how}", file=sys.stderr)
                if len(ids) > 1:
                    print(f"== {x} {tr or 'stop record'}")
                print(t, end="" if t.endswith("\n") else "\n")
                continue
            if _is_dropped(w):  # last_task is an older label's report
                print(f"error: {x} {w['dropped']} was stopped before its report was collected; {_dropped_where(sd, x, w)}", file=sys.stderr)
                bad = True
                continue
            if w.get("state") == "busy":
                print(f"error: {x} is busy on {w.get('task')}; run sl fleet wait {x} first", file=sys.stderr)
                bad = True
                continue
            if w.get("state") == "blocked" or w.get("task"):  # a current task: last_task is an older label's report
                print(f"error: {x} is blocked on {w.get('task') or x} (BLOCKED-UI); screen: {sd / 'fleet' / 'screens' / f'{x}.txt'}", file=sys.stderr)
                bad = True
                continue
            if not w.get("last_task"):
                print(f"error: {x} has no collected report; run sl fleet wait {x} first", file=sys.stderr)
                bad = True
                continue
            label = w["last_task"]
            import fleet_io as fio  # noqa: E402 | lazy
            rd = fio.report_dir(sd, w)
        else:  # a label: the report sits in the run of the worker that held it (#1366)
            held = [v for v in ws.values() if x in (str(v.get("task") or "").split(",")[0], str(v.get("last_task") or "").split(",")[0])]
            name = x.split(",")[0]
            if held and not any((rd / f"{name}{ext}").is_file() for ext in (".md", ".json")):  # this run's own report wins; labels repeat across runs
                import fleet_io as fio  # noqa: E402 | lazy
                rd = fio.report_dir(sd, max(held, key=lambda v: (fio.of_run(sd, v), int(v.get("sent") or 0))))
        key = label.split(",")[0]
        f = next((q for q in (rd / f"{key}.md", rd / f"{key}.json") if q.is_file()), None)
        if f is None:
            print(f"error: {x} {label}: no report file in {rd}" if x in ws else f"error: unknown worker or report label {x}", file=sys.stderr)
            bad = True
            continue
        if len(ids) > 1:
            print(f"== {x} {f}")
        t = f.read_text(encoding="utf-8")
        print(t, end="" if t.endswith("\n") else "\n")
    return 1 if bad else 0


def _follow(plan: str | Path | None, named: bool = False) -> None:
    """Move the session's fleet into the folder this command names; one stderr line when it moved, a warning when it failed."""
    try:
        sd = Path(state.resolve(plan)).resolve()
    except (state.Foreign, OSError):
        return
    try:
        r = fs.follow(sd, named=named)
    except Exception as e:  # noqa: BLE001 | a failed move must not stop the command
        print(f"fleet: warning: fleet not moved ({e})", file=sys.stderr)
        return
    if r:
        print(r["line"], file=sys.stderr)


class _Stopped(BaseException):  # a signal during the start phase of `fleet spawn`: not an Exception, so no `except Exception` of a start swallows it
    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.name = name


_INFLIGHT = {}  # the worker `_spawn` has a pane for and has not finished: sd, wid, pane


def _inflight(sd: str | Path, wid: str, pane: str, machine: str | None = None, project: str | Path | None = None, name: str | None = None) -> None:  # the one entry of the worker a spawn has a pane for; a remote one names its machine and project
    _INFLIGHT.clear()
    _INFLIGHT.update(sd=sd, wid=wid, pane=pane)
    if machine:
        _INFLIGHT.update(machine=machine, project=str(project), name=name)


def _raise_stopped(signum: int, frame: FrameType | None) -> NoReturn:
    raise _Stopped(signal.Signals(signum).name)


def _stopped_line(name: str | None, secs: float, text: str | None = None) -> int:  # the one BLOCKED line of a stopped or failed spawn; the worker in flight is set blocked and its pane closed: exit code 3
    left = ""
    cur = dict(_INFLIGHT)
    _INFLIGHT.clear()
    if cur:
        left = f"; {cur['wid']} left blocked"
        gone = False
        try:
            fs.set_state(cur["sd"], cur["wid"], "blocked")
        except fs.Gone:  # the record vanished: nothing is left blocked (#1311)
            left, gone = f"; {cur['wid']} pane closed", True
        except Exception:  # noqa: BLE001
            pass
        with contextlib.suppress(Exception):
            with (hc.on(cur["machine"]) if cur.get("machine") else contextlib.nullcontext()):  # a remote pane closes on its machine; a local entry opens no machine
                hc.close_pane(cur["pane"])
        if gone and cur.get("machine"):  # no record keeps the host tree: it goes with the pane
            import fleet_remote_worker as frw  # noqa: E402 | lazy: it imports fleet
            with contextlib.suppress(Exception):
                frw._drop(cur["machine"], cur["project"], cur["name"])
    if text is None:
        text = f"fleet spawn stopped by {name} after {int(secs)} s{left}; give the Bash call a timeout of 600000 ms, then rerun"
    else:
        text += left
    print(f"BLOCKED: {text}")
    return 3



def _bounds(a: argparse.Namespace) -> dict[str, Any] | None:  # the --max-workers and --min-swap-free-mb values as a dict, or None when neither is set
    if a.max_workers is None and a.min_swap_free_mb is None:
        return None
    return {"max_workers": a.max_workers, "min_swap_free_mb": a.min_swap_free_mb}


def _report_line(sd: str | Path, wid: str, label: str) -> None:  # where the report of the brief just sent lands (#1366)
    import fleet_io as fio  # noqa: E402 | lazy
    record = fs.workers(sd).get(wid) or {}
    print(f"{wid} {label} report: {fio.report_dir(sd, record) / (label.split(',')[0] + '.json')}")


def _spawn_cmd(a: argparse.Namespace, sd: Path, note: str | None, output: str | None, tmo: int, restore: Callable[[], None]) -> int:  # the gate-to-send work of `spawn`: its exit code
    if a.role == "lead":  # a lead for a plan in its own worktree (#906)
        import fleet_lead  # noqa: E402 | lazy
        code, wid = fleet_lead.start_plan_lead(sd, a.plan, brief=a.brief, label=a.label, over=a.over_limit, machine_wait=a.machine_wait)
        if code == 0 and a.wait:
            restore()  # the signal handlers end with the start phase
            assert wid is not None  # start_plan_lead returns code 0 only with its worker id
            importlib.import_module("fleet_io").wait(sd, [wid], tmo)
        return code
    forced = a.machine == "local"  # forces this machine: placement is not asked
    if forced:
        a.machine = None
    if a.machine and (a.package or not (a.for_dispatch or a.for_review is not None or a.brief)):
        print("error: --machine works with --for-dispatch, --for-review Tn or a plain spawn (--role R --brief F)", file=sys.stderr)
        return 2  # before any pane
    if a.machine:
        import fleet_placement  # noqa: E402 | lazy
        why = fleet_placement.machine_refusal(state.project(sd), a.machine, sd)
        if why:
            print(why, file=sys.stderr)
            return 2  # before any pane
    if (a.for_dispatch or a.for_review is not None or a.package) and a.plan and Path(a.plan).is_dir():  # a run folder names its plan file (#508)
        import plan_tools as pt  # noqa: E402 | lazy
        try:
            a.plan = str(pt.resolve_plan(a.plan))
        except pt.PlanError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2  # before dispatch: no pane, no worker id
    if a.plan:  # a spawn that knows its plan stops while the budget is paused; the gate fails open
        try:
            import budget  # noqa: E402 | lazy
            paused = budget.gate(a.plan, str(sd))
        except Exception:  # noqa: BLE001
            paused = None
        if paused:
            print(f"BLOCKED: fleet spawn: {paused}")
            return 3  # before any pane or worker id
    if not a.for_dispatch:  # dispatch gates the disk itself (#614)
        import trees  # noqa: E402 | lazy
        level, line = trees.disk_gate(state.project(sd))
        if level == "refuse":
            print(f"BLOCKED: fleet spawn: {line}")
            return 3  # before any pane
        if level == "warn":
            print(f"fleet: {line}", file=sys.stderr)
    if not a.machine:  # a local worker lands in this launchd session (#798)
        try:  # never blocks a spawn
            import gui_session  # noqa: E402 | lazy
            import testcmd  # noqa: E402 | lazy
            warn = gui_session.spawn_warning(testcmd.read_config(state.project(sd)))
            if warn:
                print(f"fleet: warning: {warn}", file=sys.stderr)
        except Exception:  # noqa: BLE001
            pass
    bkw: dict[str, Any] = {"bounds": _bounds(a)} if _bounds(a) else {}  # only a set bound is passed on
    if a.for_dispatch:
        return for_dispatch(sd, a.plan, state.project(sd), a.over_limit, a.machine_wait, a.machine, not forced, **bkw)
    if a.for_review is not None or a.package:
        ids = [x for v in a.for_review or [] for x in re.split(r"[,\s]+", v) if x]
        return for_review(sd, a.plan, state.project(sd), ids, a.package, a.over_limit, a.machine_wait, note, a.machine, **bkw)
    if note and a.role == "final-reviewer" and a.brief:  # the lead's notes go in before any worker starts (#1693)
        import orchestrator  # noqa: E402 | lazy
        try:
            add_note(a.brief, note, orchestrator.plan_file(sd, a.plan))
        except (OSError, UnicodeError) as e:
            print(f"error: cannot add the note to brief {Path(a.brief).resolve()}: {e}", file=sys.stderr)
            return 2  # before any pane
    placed = False  # the machine came from placement, not from --machine
    web: dict[str, Any] = {"web": True} if a.web else {}  # only a set flag is passed on (#1252)
    if a.brief and not a.machine and not forced and not (a.role == "research" and output):  # an Output: file is written here, so no placement (#1252)
        a.machine = _placed(sd, a.role, state.project(sd), brief=a.brief)
        placed = bool(a.machine)
    mkw: dict[str, Any] = {"machine": a.machine, "remote_brief": a.brief} if a.machine else {}  # only a remote spawn passes it
    if a.machine and a.brief:  # a remote worker's start commit carries the brief, so its constraints go in first
        import orchestrator  # noqa: E402 | lazy
        add_constraints(a.brief, orchestrator.plan_file(sd, a.plan))
    w: dict[str, Any] = {}  # set by the spawn below on every path that reaches its use
    held = ""  # a placed remote worker's spawn output, printed once its brief landed (#1182)
    try:
        if placed:  # a remote failure is not a block: its output is held back and the worker starts here
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf):
                    w = spawn(sd, a.plan or sd, a.tier, state.project(sd), role=a.role, over=a.over_limit, machine_wait=a.machine_wait, output=output, brief=bool(a.brief), **bkw, **mkw, **web)
            except (SystemExit, Exception) as e:  # noqa: BLE001
                if isinstance(e, SystemExit) and e.code != 3:
                    sys.stdout.write(buf.getvalue())  # the held-back lines of a real exit are not lost
                    raise
                if isinstance(e, (ValueError, fs.Gone)):  # a bad role or tier is the caller's error, not a machine failure
                    raise
                _unavailable(sd, a.machine, "; ".join(x.strip() for x in buf.getvalue().splitlines() if x.strip()) or str(e))
                placed, mkw = False, {}
            else:
                held = buf.getvalue()
        if not placed:
            w = spawn(sd, a.plan or sd, a.tier, state.project(sd), role=a.role, over=a.over_limit, machine_wait=a.machine_wait, output=output, brief=bool(a.brief), **bkw, **mkw, **web)
    except ValueError as e:  # an unknown role or tier
        print(f"error: {e}", file=sys.stderr)
        return 2
    if a.brief:
        import fleet_io as fio  # noqa: E402 | lazy
        label = a.label or Path(a.brief).stem
        import orchestrator  # noqa: E402 | lazy
        add_constraints(a.brief, orchestrator.plan_file(sd, a.plan))
        while True:  # at most twice: a placed remote worker whose brief did not land is replaced by a local one
            try:
                pre = "\n\n".join(x for x in (_checker_preface(a), fleet_roles_text(w)) if x)  # the checker's simulator note first (#1363)
                pkw: dict[str, Any] = {"preface": pre} if pre else {}
                sent_buf = io.StringIO()
                with contextlib.redirect_stdout(sent_buf) if placed else contextlib.nullcontext():  # a placed send's output waits for the held worker line
                    fio.send_brief(sd, w["id"], a.brief, a.label, **pkw)
                if placed:
                    sys.stdout.write(held + sent_buf.getvalue())  # the worker line first, then the send's own lines
                    held = ""
                break
            except (hc.HerdrError, OSError, KeyError) as e:  # a worker that got no brief is stopped, not left ready
                why = getattr(e, "message", "") or e
                if w["id"] not in fs.workers(sd):  # stop() cannot close the pane of a vanished record (#1311)
                    _inflight(sd, w["id"], w["pane_id"], machine=w.get("machine"), project=state.project(sd), name=(w.get("remote") or {}).get("name"))
                    raise fs.Gone(w["id"], fs.path(sd))
                if not placed:
                    stop(sd, [w["id"]])
                    print(f"BLOCKED: {w['id']} {label} not sent ({why})")
                    return 3
                try:
                    buf = io.StringIO()
                    with contextlib.redirect_stdout(buf):  # the remote worker's stop lines are not this spawn's result, but its settle line is (#1565)
                        stop(sd, [w["id"]])
                except Exception:  # noqa: BLE001 | an unreachable host must not end the fallback
                    pass
                else:
                    for x in buf.getvalue().splitlines():
                        if x.startswith("t3-settle:"):
                            print(x)
                _unavailable(sd, a.machine, f"{w['id']} not sent: {why}")
                placed, held = False, ""  # the remote worker's line is dropped with the worker
                w = spawn(sd, a.plan or sd, a.tier, state.project(sd), role=a.role, over=a.over_limit, machine_wait=a.machine_wait, output=output, brief=True, **bkw, **web)
            except Exception:  # noqa: BLE001 | a live placed worker is announced before any other failure leaves
                if held:
                    sys.stdout.write(held)
                raise
        _report_line(sd, w["id"], label)
        if a.wait:
            restore()  # the signal handlers end with the start phase
            fio.wait(sd, [w["id"]], tmo)
    return 0


def _flag_arg(argv: Sequence[str], flag: str) -> str | None:  # the value of the last FLAG X or FLAG=X, "" for a FLAG with no value, None when absent
    found: str | None = None
    for i, x in enumerate(argv):
        if x == flag:
            found = argv[i + 1] if i + 1 < len(argv) and not argv[i + 1].startswith("-") else ""
        elif x.startswith(flag + "="):
            found = x.split("=", 1)[1]
    return found


def _t3_refusal(argv: Sequence[str]) -> str | None:  # the T3_REFUSALS line for a Herdr-only command in ARGV, else None
    cmd = argv[0]
    if cmd in ("restore", "resume", "keys"):
        return T3_REFUSALS[cmd]
    if cmd == "run":
        return T3_REFUSALS["run"].format(layer=_flag_arg(argv, "--layer") or "<layer>")
    if cmd == "spawn":  # --machine and --role lead start on Herdr inside the T3 run (#1534, #1535)
        if os.environ.get("GH_CONFIG_DIR"):  # a sealed run pins an empty gh folder for its workers
            return T3_REFUSALS["sealed"]
    return None


def main(argv: Sequence[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    plan = _plan_arg(argv)
    lead = bool(argv) and argv[0] == "spawn" and _role_arg(argv) == "lead"  # --plan names the lead's plan, not this run (#906)
    if lead:
        plan = None
    why = _plan_problem(plan) if plan is not None else ""
    if why:
        print(f"error: --plan {plan}: {why}; pass the plan file or the run's .superlite folder, or leave --plan out to use the current directory's run", file=sys.stderr)
        return 2
    if plan is not None and argv and argv[0] not in ("on", "name") and not argv[0].startswith("-"):  # a missing state folder is refused, nothing created, no fleet moves (#707)
        sd = Path(state.resolve(plan)).resolve()
        if not sd.is_dir():
            print(f"error: --plan {plan}: no run state at {sd}", file=sys.stderr)
            return 2
    if argv and argv[0] == "wait":  # one --plan per run (#1251): every value is checked, as the last one was above
        for extra in _plan_args(argv)[:-1]:
            why = _plan_problem(extra)
            if why:
                print(f"error: --plan {extra}: {why}; pass the plan file or the run's .superlite folder, or leave --plan out to use the current directory's run", file=sys.stderr)
                return 2
            if not Path(state.resolve(extra)).resolve().is_dir():
                print(f"error: --plan {extra}: no run state at {Path(state.resolve(extra)).resolve()}", file=sys.stderr)
                return 2
    if argv and argv[0] == "brief":  # after the --plan checks, before the fleet moves: it reads and writes nothing (#1250)
        return _brief_check(argv[1:])
    if argv and argv[0] != "name" and not argv[0].startswith("-") and not (argv[0] == "wait" and len(_plan_args(argv)) > 1):  # Every subcommand but name first moves this session's fleet into its folder (#580)
        _follow(plan, named=argv[0] == "on")
    if argv and argv[0] in ("spawn", "restore", "resume", "keys", "run"):  # Herdr-only commands: one refusal line under a T3 fleet, before any work (spec 1)
        try:
            t3_run = worker_backend.of_run(Path(state.resolve(plan)).resolve()) == "t3"
        except (state.Foreign, OSError):
            t3_run = False
        refusal = _t3_refusal(argv) if t3_run else None
        if refusal:
            print(refusal, file=sys.stderr)
            return 2
    if argv and argv[0] == "send" and _brief_arg(argv):  # the brief gains the plan's Global constraints once (#635)
        try:
            import orchestrator  # noqa: E402 | lazy
            add_constraints(_brief_arg(argv) or "", orchestrator.plan_file(_sd(argparse.Namespace(plan=plan)), plan))
        except Exception:  # noqa: BLE001 | a send never fails on the constraints
            pass
    if argv and argv[0] in ("send", "keys", "wait"):
        return importlib.import_module("fleet_io").main(argv)  # delegated
    if argv and argv[0] == "run":  # a layer run: a shell pane per layer
        return importlib.import_module("fleet_layer").main(argv[1:])  # delegated
    if argv and argv[0] == "restore":  # after a Herdr restart: every pane again
        return importlib.import_module("fleet_restore").main(argv[1:])  # delegated
    if argv and argv[0] == "resume":  # continue a stopped one-turn worker's session
        return importlib.import_module("fleet_resume").main(argv[1:])  # delegated
    p = argparse.ArgumentParser(prog="fleet.py")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("on", help="turn fleet mode on")
    s.add_argument("--accounts", default="")
    s.add_argument("--plan")
    s.add_argument("--config")  # a named run config (#681); written as the run's snapshot
    s.add_argument("--backend")  # herdr or t3; the default follows the harness profile (spec 2)
    sub.add_parser("off", help="stop every worker and turn fleet mode off").add_argument("--plan")
    s = sub.add_parser("status", help="list the workers")
    s.add_argument("--plan")
    s.add_argument("--all", action="store_true")  # also stopped and blocked workers
    s.add_argument("--task-ids", action="store_true")  # every id in a lead's progress line (#1453)
    s.add_argument("--titles", action="store_true")  # a lead's task title lines under its progress line (#1384)
    s = sub.add_parser("spawn", help="start a worker")
    s.add_argument("--role", default="implementer")  # checked by fleet_roles, which names the valid roles
    s.add_argument("--web", action="store_true")  # research only: WebSearch and WebFetch (#1252)
    s.add_argument("--tier", default=None)  # the implementer's default is sonnet, a fixer's tier is 1/2/3
    s.add_argument("--plan")
    s.add_argument("--for-review", nargs="*", default=None)  # task ids, commas or spaces
    s.add_argument("--package")  # alone it means --for-review of the package's committed tasks
    s.add_argument("--note", metavar="FILE", help="path to a notes file appended as ## Coordinator notes to the review brief (--for-review or --package) or to a final reviewer's --brief F; inline text is not accepted")
    s.add_argument("--brief")  # a plain spawn sends this brief file to the new worker
    s.add_argument("--label", default="")  # the brief's task label
    s.add_argument("--wait", action="store_true")  # then waits for its report
    s.add_argument("--timeout", default=None)  # with --wait: ms, 580s, 9m
    s.add_argument("--over-limit", action="store_true")  # skip the machine gate (memory floor and count cap) for every spawn
    s.add_argument("--max-workers", type=int, default=None)  # bound --over-limit: refuse when this run already has this many live workers
    s.add_argument("--min-swap-free-mb", type=int, default=None)  # bound --over-limit: refuse when swap has less free than this
    s.add_argument("--machine-wait", type=float, default=100.0)  # seconds a spawn waits for room on the machine
    s.add_argument("--machine", default=None)  # a saved Herdr machine: the worker runs there (plain spawn only)
    s.add_argument("--for-dispatch", action="store_true")  # run dispatch, spawn per `fresh` line, send each line's tasks
    s = sub.add_parser("placement", help="show or set where new workers start: spread (the default) or local")
    s.add_argument("mode", nargs="?", choices=("spread", "local", "exclude"))
    s.add_argument("labels", nargs="*")
    s.add_argument("--plan")
    s = sub.add_parser("stop", help="close workers")
    s.add_argument("ids", nargs="*")
    s.add_argument("--all", action="store_true")
    s.add_argument("--plan")
    s = sub.add_parser("name", help="print the full agent name sl:{repo}-{worktree}-{id}")
    s.add_argument("ident", nargs="?", default="")
    s.add_argument("--plan")
    s = sub.add_parser("report", help="print a worker's last report")
    s.add_argument("ids", nargs="+")
    s.add_argument("--plan")
    s = sub.add_parser("collect", help="collect a remote write worker's late snapshot again")
    s.add_argument("id")
    s.add_argument("--plan")
    for n, h in (("send", "send tasks, a brief or text to a worker"), ("keys", "send keys to a worker's pane"),  # delegated before parsing: these feed --help only
                 ("wait", "wait for busy workers to report (--pid N: also for a background process)"), ("brief", "check a brief the way spawn does"), ("run", "run a test layer in a shell pane"),
                 ("restore", "re-launch every worker after a Herdr restart"),
                 ("resume", "continue a stopped one-turn worker's session")):
        sub.add_parser(n, help=h)
    a = p.parse_args(argv)
    sd = Path(state.resolve(None)).resolve() if a.cmd == "spawn" and a.role == "lead" else _sd(a)  # a lead's spawning fleet is the current directory's run (#906)
    if a.cmd == "name":  # before any herdr call; fleet mode may be off
        print(fs.full_name(sd, a.ident))
        return 0
    if a.cmd == "placement":  # before any herdr call; fleet mode may be off
        import fleet_placement as fp  # noqa: E402 | lazy
        if a.mode == "exclude":
            if not a.labels:
                print("error: fleet placement exclude needs at least one machine label", file=sys.stderr)
                return 2
            try:
                path, names = fp.add_excluded(sd, a.labels)
            except ValueError as e:
                print(f"error: {e}; fix or remove it first", file=sys.stderr)
                return 2
            print(f"placement: excluded {', '.join(names)} ({path})")
            return 0
        if a.labels:
            print("error: machine labels go only with exclude", file=sys.stderr)
            return 2
        if a.mode:
            fp.set_mode(sd, a.mode)
            print(f"placement: {a.mode}")
            return 0
        print(f"placement: {fs.load(sd).get('placement') or 'spread'}" + ("" if fp.enabled(sd) else " (off: machine.json names no remote_room and remote_tree, or the mode is local)"))
        if worker_backend.of_run(sd) == "t3":
            print(T3_PLACEMENT)
        names, files, err = fp.excluded(state.project(sd), sd)
        if err:
            print(f"excluded: {err}; every worker of this project stays local")
        elif names:
            print(f"excluded: {', '.join(sorted(names))} ({', '.join(str(f) for f in files)})")
        for label, info in fp.room(sd).items():
            print(f"{label}: {info.get('state')} room {info.get('room') if info.get('room') is not None else '?'}" + (" (excluded)" if label != "local" and fp.is_excluded(label, names) else ""))
        limited = usage_limits.status_line()
        if limited:
            print(limited)
        return 0
    if a.cmd == "on":
        if a.backend is not None and a.backend not in worker_backend.NAMES:
            print(f"error: fleet on: unknown backend {a.backend!r}; use herdr or t3", file=sys.stderr)
            return 2
        prof = state.harness_profile()
        if prof in ("t3-child", "t3-unknown"):  # whatever the backend (spec 2)
            print(f"error: fleet on: this T3 thread is {prof}; fleet runs only in a top-level T3 thread", file=sys.stderr)
            return 2
        backend = a.backend or ("t3" if prof == "t3" else "herdr")
        if backend == "t3":  # every Claude instance must run the launcher (spec 2)
            import t3_accounts  # noqa: E402 | lazy
            problems = t3_accounts.launcher_problems(launcher=PLUGIN_ROOT / "hooks" / "t3-claude-launch")
            if problems:
                for line in problems:
                    print(f"error: fleet on: {line}", file=sys.stderr)
                return 2
        raw = a.accounts or os.environ.get("SUPERLITE_FLEET_ACCOUNTS", "")  # flag wins over env
        accts = [x.strip() for x in raw.split(",") if x.strip()]
        if a.config:
            try:
                cfg_rc = run_config.resolve(a.config, Path(sd).resolve().parent)
            except run_config.ConfigError as e:
                print(f"error: {e}", file=sys.stderr)
                return 2
            run_config.write_active(sd, cfg_rc)
            print(f"fleet: run config {cfg_rc['id']}", file=sys.stderr)
        fs.set_on(sd, fs.full_name(sd), accts, backend=backend)
        if any(not ac.is_path(x) and x != "current" for x in accts) and not ac.read_listing().get("accounts"):
            print("fleet: warning: claude-profile list unavailable; account names cannot be resolved, pass config dir paths instead", file=sys.stderr)
        print(f"fleet: on accounts={','.join(accts) or 'auto'}" + (" backend=t3" if backend == "t3" else ""), file=sys.stderr)  # stdout stays clean for worker lines
        _tel_fleet(sd, True, accts)
    elif a.cmd == "off":
        ws = fs.load(sd).get("workspace_id")  # read before stop clears it
        was = list(fs.load(sd).get("accounts") or [])
        t3_run = worker_backend.of_run(sd) == "t3"  # read before set_off
        pending: list[str] = []
        if t3_run:
            _, pending = _stop_run(sd, all_=True, every=True, keep_workspace=True)
        else:  # herdr: unchanged
            stop(sd, all_=True, every=True, keep_workspace=True)
        if pending:  # an interrupt is pending: the fleet stays on until its thread is idle (spec 6)
            for wid in pending:
                print(f"{wid} stopping: {_stop_line(fs.workers(sd)[wid])}")
            print(f"fleet: still on, {len(pending)} worker{'s' if len(pending) > 1 else ''} stopping; run sl fleet off again once their threads are idle")
            return 3
        if t3_run:  # the run's T3 projects go once every worker is retired (spec 3)
            import t3_projects  # noqa: E402 | lazy
            for line in t3_projects.remove_ours(sd):
                print(line)
        fs.set_off(sd)
        _tel_fleet(sd, False, was)
        print("fleet: off", flush=True)  # said before the workspace closes: a caller inside it dies with its pane
        if ws:
            try:
                hc.close_workspace(ws)
            except hc.HerdrError:
                pass
    elif a.cmd == "status":
        import fleet_lead  # noqa: E402 | lazy
        hint = fleet_lead.backlog_hint(sd, Path.cwd()) if not a.plan else None  # a plain status only; --plan names a run
        if not fs.is_on(sd):
            moved = fs.load(sd).get("moved_to")
            print(f"fleet: off (moved to {moved})" if moved else "fleet: off")
            wl = worktree_line(sd, False) if not a.plan else None
            if wl:
                print(wl)
            for ol in other_fleet_lines(sd) if not a.plan else []:
                print(ol)
            _machine_line()
            if hint:
                print(hint)
            return 0
        print("fleet: on")
        for line in finish_stopping(sd):  # a pending t3-stop interrupt that landed
            print(line)
        wl = worktree_line(sd, True) if not a.plan else None
        if wl:
            print(wl)
        import fleet_io as fio  # noqa: E402 | lazy
        pooled = {x["id"]: x for x in pool.load(sd / "pool.json").get("agents") or []}
        newly, ended, states = [], [], {}  # STATES: one herdr listing for the whole status (#1415)
        for wid, w in fs.workers(sd).items():  # probe: a gone agent is dead, an unreachable herdr changes nothing
            if w.get("state") in ("ready", "busy") and w.get("role") != "layer" and not w.get("machine") and (agent_gone(fs.name_of(sd, wid, w)) if worker_backend.of_worker(w) == "herdr" else worker_backend.for_worker(w, hc).gone(sd, wid, w)):  # herdr keeps its own probe line
                mark_dead(sd, wid)
                newly.append(wid)
        resumed, agents = [], None  # a live local Herdr worker whose claude lacks its launch argv (B508); one agent list per status
        for wid, w in fs.workers(sd).items():
            if w.get("state") in ("ready", "busy") and not w.get("dead") and not w.get("machine") and w.get("role") != "layer" and worker_backend.of_worker(w) == "herdr" and (w.get("launch") or {}).get("argv") and wid not in newly:
                if agents is None:
                    try:
                        agents = hc.agents()
                    except Exception:  # noqa: BLE001
                        agents = []
                name = fs.name_of(sd, wid, w)
                pane = next((x.get("pane_id") for x in agents if x.get("name") == name), None)
                gone = fio._drift(pane, w["launch"]["argv"]) if pane else None  # an unlisted worker is not checked
                if gone:
                    resumed.append(f"{wid} RESUMED (Herdr resumed its session without its launch argv: missing {', '.join(gone)}); run sl fleet restore --plan {sd}")
        try:  # what a busy worker waits on; never stops the status
            waits = fleet_waits.suffixes(sd, fs.workers(sd))
        except Exception:  # noqa: BLE001
            waits = {}
        for wid, w in fs.workers(sd).items():
            if not a.all and wid not in newly and w.get("state") in ("stopped", "blocked"):
                continue
            role = w.get("role")
            tail = ""
            if wid in pooled:
                bk = fio.baseline_k(sd, wid)
                tail = f" context_k={pooled[wid].get('context_k', '-')} baseline_k={'-' if bk is None else bk}"
            shown = "dead" if w.get("dead") and w.get("state") == "stopped" else w.get("state")
            if shown == "busy" and _ended_stop(sd, wid, w, states) is not None:
                shown = "reported"
                ended.append(wid)
            print(f"{wid} {shown} account={w.get('account')} " + (f"thread={w.get('thread')}" if worker_backend.of_worker(w) == "t3" else f"pane={w.get('pane_id')}") + f" task={w.get('task') or '-'}" + (f" role={role}" if role and role != "implementer" else "") + tail + (waits.get(wid, "") if shown == "busy" else ""))
        import status as _status  # noqa: E402 | lazy
        for wid, w in fs.workers(sd).items():  # a lead's own progress line (#906)
            if not a.all and wid not in newly and w.get("state") in ("stopped", "blocked"):
                continue
            pl = _status.lead_progress(wid, w, full=a.task_ids)
            if pl is not None:
                print(pl)
                if a.titles:
                    for tl in _status.task_title_lines(wid, w):
                        print(tl)
        for line in resumed:
            print(line)
        for wid in newly:
            print(f"dead: {wid} (its agent is gone); start a fresh one: {respawn_hint(sd, wid, str(sd))}")
        if any(worker_backend.of_worker(fs.workers(sd)[wid]) == "herdr" for wid in newly):  # a T3 worker has no pane to restore
            print(f"restore: after a Herdr restart, sl fleet restore --plan {sd} resumes the workers in their own sessions")
        for wid in ended:
            print(f"reported: {wid}; collect: sl fleet wait {wid} --plan {sd}")
        for ol in other_fleet_lines(sd) if not a.plan else []:
            print(ol)
        _machine_line()
        if hint:
            print(hint)
    elif a.cmd == "spawn":
        import fleet_roles as fr0  # noqa: E402 | lazy
        a.role = fr0.canon_role(a.role)
        if fr0.role_error(a.role):  # before the fleet-off BLOCKED and any brief check (#1574)
            print(fr0.role_error(a.role), file=sys.stderr)
            return 2
        if _bounds(a) and not a.over_limit:  # before any spawn path
            print("error: --max-workers and --min-swap-free-mb bound --over-limit; pass --over-limit too", file=sys.stderr)
            return 2
        if not fs.is_on(sd):  # a worktree run keeps its own fleet.json: the main checkout's `fleet on` does not reach it (#355)
            hint = "sl fleet on" + (f" --plan {a.plan}" if a.plan and a.role != "lead" else "")  # the same --plan resolves the same state dir
            moved = fs.load(sd).get("moved_to")
            tail = f"this fleet moved to {moved}: pass --plan {moved}" if moved else "a worktree run keeps its own fleet.json"
            print(f"BLOCKED: fleet is off in {sd}; run {hint} first" + (f"; {tail}" if moved else f" ({tail})"))
            return 3  # before dispatch: no task marked, no pane, no worker id
        if a.web and (a.role != "research" or a.for_dispatch or a.for_review is not None or a.package is not None):  # before any pane (#1252)
            print("error: --web works for --role research only", file=sys.stderr)
            return 2
        is_lead = a.role == "lead"
        if is_lead:
            if a.tier or a.machine or a.for_dispatch or a.for_review is not None or a.package or a.note is not None:
                print("error: --role lead takes no --tier, --machine, --for-dispatch, --for-review, --package or --note", file=sys.stderr)
                return 2
            if not a.plan:
                print("error: --role lead needs --plan P (the lead's plan; with --brief F any path inside its worktree)", file=sys.stderr)
                return 2
        if a.cmd == "spawn" and a.wait and not a.brief and not is_lead:  # before any pane
            print("error: --wait needs --brief", file=sys.stderr)
            return 2
        if a.timeout is not None and not a.wait:
            print("error: --timeout needs --wait", file=sys.stderr)
            return 2
        if a.brief and (a.for_dispatch or a.for_review is not None or a.package):
            print("error: --brief is for a plain spawn", file=sys.stderr)
            return 2
        if a.note is not None and a.for_review is None and not a.package and not (a.role == "final-reviewer" and a.brief):
            print("error: --note is for --for-review, --package or --role final-reviewer --brief F", file=sys.stderr)
            return 2
        note = None
        if a.note is not None:  # before any pane
            if not Path(a.note).is_file():
                print(f"error: note not found: {Path(a.note).resolve()}; --note takes the path of a notes file, not inline text: write the notes to a file (for example under .superlite/briefs/) and pass its path", file=sys.stderr)
                return 2
            try:
                note = Path(a.note).read_text(encoding="utf-8")
            except (OSError, UnicodeError) as e:
                print(f"error: cannot read note {Path(a.note).resolve()}: {e}", file=sys.stderr)
                return 2
            bad = importlib.import_module("fleet_io").brief_outside(note, state.project(sd), sd)
            if bad:
                print(outside_error("note", Path(a.note).resolve(), bad, sd), file=sys.stderr)
                return 2
        if a.role == "writer" and not a.brief:
            print("error: --role writer needs --brief naming its Output: file", file=sys.stderr)
            return 2
        if a.brief:  # the writer-output, brief-not-found and brief refusals, before any pane
            probs = brief_problems(sd, a.brief, a.role, a.plan, a.label, a.machine)
            if probs:
                print("\n".join(probs), file=sys.stderr)
                if not probs[0].startswith("error: brief not found:"):
                    print(importlib.import_module("fleet_roles").BRIEF_RULES, file=sys.stderr)
                return 2
        named = writer_output(a.brief, state.project(sd), sd) if a.role == "writer" else research_output(a.brief, state.project(sd), sd) if a.role == "research" and a.brief else None  # it passed above
        output = None if named is None else str(named)
        if a.brief:  # the brief passed: say what the worker may write and which web it has, then warn (#1363)
            fr_ = importlib.import_module("fleet_roles")
            if a.role == "research":
                try:  # a bad tier is the one line, with no write-and-web line before it (#1072)
                    fr_.launch("research", a.tier, routing.load_cfg())
                except ValueError as e:
                    print(f"error: {e}", file=sys.stderr)
                    return 2  # before any pane
                print(f"research worker: writes {output or 'nothing'}; web: {'on' if a.web else 'off'} (#1363)", file=sys.stderr)
            btext = Path(a.brief).read_text(encoding="utf-8", errors="replace")
            for line in fr_.brief_warnings(btext, a.role, a.web, sd=sd):
                print(line, file=sys.stderr)
            _warn_missing(btext, sd, output)
        tmo = 540000
        if a.brief or (is_lead and a.wait):  # before any pane: a missing brief or a bad timeout spawns nothing
            if a.brief and not is_lead:
                import orchestrator  # noqa: E402
                fio = importlib.import_module("fleet_io")
                local = a.role == "research" and a.machine in (None, "local")  # a remote research worker lacks the path (#1158)
                try:
                    plan = orchestrator.plan_file(sd, a.plan)
                except Exception:  # noqa: BLE001
                    plan = None
                if local and a.machine is None and fio.brief_reads(sd, a.brief, plan=plan):  # pin it to this machine (#1158)
                    a.machine = "local"
                    try:
                        import fleet_placement as fp  # noqa: E402 | lazy
                        if fp.enabled(sd):
                            print("placement: research worker stays local: its brief names paths outside the project that only this machine has (#1158)", file=sys.stderr)
                    except Exception:  # noqa: BLE001 | no line
                        pass
            try:
                tmo = importlib.import_module("fleet_io").parse_timeout(a.timeout or "540000")
            except ValueError as e:
                print(f"error: {e}", file=sys.stderr)
                return 2
        saved, t0 = {}, time.monotonic()
        def restore() -> None:
            for s_, h in saved.items():
                signal.signal(s_, h)
            saved.clear()
        if threading.current_thread() is threading.main_thread():  # a handler can only be set there
            for s_ in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
                saved[s_] = signal.signal(s_, _raise_stopped)
        try:
            return _spawn_cmd(a, sd, note, output, tmo, restore)
        except _Stopped as e:
            restore()
            return _stopped_line(e.name, time.monotonic() - t0)
        except fs.Gone as e:
            restore()
            return _stopped_line(None, 0, f"fleet spawn: {e}; another run may share or have replaced this fleet file (#1311): run sl fleet status --plan {sd}, then rerun the spawn")
        except Exception as e:  # noqa: BLE001 | a bug must end as one BLOCKED line, the traceback on stderr
            restore()
            import traceback  # noqa: E402
            traceback.print_exc()
            return _stopped_line(None, 0, f"fleet spawn: {type(e).__name__}: {e}")
        finally:
            restore()
    elif a.cmd == "collect":
        return importlib.import_module("fleet_io").recollect(sd, a.id)
    elif a.cmd == "report":
        return _report(sd, a.ids)
    elif a.cmd == "stop":
        done, pending = _stop_run(sd, a.ids, a.all)
        for wid in done:
            print(f"stopped {wid}")
            w = fs.workers(sd).get(wid) or {}
            if w.get("dropped"):
                print(f"{wid} {w['dropped']}: stopped before its report was collected; {_dropped_where(sd, wid, w)}", file=sys.stderr)
        for wid in pending:  # an interrupt is pending: the lead model sends it (spec 6)
            print(f"{wid} stopping: {_stop_line(fs.workers(sd)[wid])}")
        if pending:
            return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
