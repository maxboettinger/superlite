#!/usr/bin/env python3
"""A shipped batch (W3-C): what `backlog_run`, `backlog_ship` and `backlog_undo` share, below all three.

`_shipped` records the batch, stops and archives its lead, cleans its worktree and prints the lines main reads; a lead's
notes are parsed here; `sync_main`'s mover and the other repository's follow-up prefix live here too. Fleet modules are
imported inside functions so tests can swap them. A test patches a function here, not on a file that re-exports it."""
from __future__ import annotations
import importlib

import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from superlite.backlog import brief as bb  # noqa: E402 | imported here, so a test's stub of lead_brief in sys.modules leaves cut_note real
from superlite.backlog import state as bs  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Sequence


CLEANUP = Path(".superlite") / "cleanup-cmd.json"
CLEANUP_TIMEOUT = 600


def _run(cmd: Sequence[str], cwd: str | Path) -> tuple[int, str]:
    try:
        r = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True)
    except OSError as e:
        return 127, str(e)
    return r.returncode, (r.stdout + r.stderr).strip()


def _stop(sd: Path, lead: str) -> None:
    fleet = importlib.import_module("superlite.fleet.cli")
    try:
        fleet.stop(sd, [lead])
    except (Exception, SystemExit):
        pass


def _cost(fn: str, *args: object) -> None:
    """Cost recording never changes a ship or park outcome."""
    try:
        batch_cost = importlib.import_module("superlite.metrics.cost")
        getattr(batch_cost, fn)(*args)
    except Exception:
        pass


def cleanup_cmd(root: str | Path) -> str | None:
    f = Path(root) / CLEANUP
    if not f.is_file():
        return None
    try:
        d = json.loads(f.read_text())
    except (OSError, ValueError) as e:
        print(f"cleanup-cmd.json ignored: {e}", file=sys.stderr)
        return None
    c = d.get("cleanup") if isinstance(d, dict) else None
    if not isinstance(c, str) or not c.strip():
        print('cleanup-cmd.json ignored: needs a JSON object with a "cleanup" command', file=sys.stderr)
        return None
    return c


def simulators_owed_line(bid: str, owed: list[dict[str, Any]]) -> str:
    items = ", ".join(f"{o['sim']} ({o['why']})" for o in owed)
    return f"{bid} simulators owed: {items}; release each with simlock release <lease id> (run:<id>: simlock release --run <id>; sl-check-watchOS- or sl-check-visionOS-: ~/github/max-core/tools/simctl-watch delete <name>; another device: xcrun simctl delete <udid>), then sl backlog status"


def _remove_sims(root: Path, wt: Path, bid: str) -> None:  # records simulators_owed; best effort
    try:
        from superlite.gitops import trees  # lazy
        removed, gone, owed = trees.remove_simulators(wt)
    except Exception:
        return None
    if removed or gone:
        print(f"{bid} simulators: removed {len(removed)}" + (f": {', '.join(removed)}" if removed else "") + (f"; already gone: {', '.join(gone)}" if gone else ""))
    if not (removed or gone or owed):
        return None

    def mark(d: dict[str, Any]) -> None:
        x = bs.batch(d, bid)
        if owed:
            x["simulators_owed"] = owed
        else:
            x.pop("simulators_owed", None)
    try:
        bs.update(bs.path(root), mark)
    except Exception:  # no backlog.json or no such batch
        pass
    return None


def stored_owed_line(root: Path, bid: str) -> str | None:  # the owed line of the batch's stored simulators_owed, else None
    try:
        owed = bs.batch(bs.load(bs.path(root)), bid).get("simulators_owed") or []
    except Exception:
        return None
    return simulators_owed_line(bid, owed) if owed else None


def project_cleanup(root: Path, wt: Path, branch: str, bid: str) -> str | None:
    if str(wt) in ("", "."):
        return None
    try:  # Xcode build folders in the worktree's session scratchpads; best effort (#614)
        from superlite.gitops import trees  # lazy
        n, freed = trees.sweep_scratch_builds(wt)
        if n:
            print(f"{bid} scratch builds: removed {n} folder(s), {freed / 1024 ** 3:.1f} GB")
    except Exception:
        pass
    _remove_sims(root, wt, bid)
    return _run_cleanup_cmd(root, wt, branch, bid)


def _run_cleanup_cmd(root: Path, wt: Path, branch: str, bid: str) -> str | None:
    cmd = cleanup_cmd(root)
    if not cmd:
        return None
    import shlex
    cmd = cmd.replace("{worktree}", shlex.quote(str(wt)))
    cmd = cmd.replace("{branch}", shlex.quote(branch))
    env = {**os.environ, "SUPERLITE_WORKTREE": str(wt), "SUPERLITE_BRANCH": branch, "SUPERLITE_BATCH": bid}
    try:
        r = subprocess.run(["/bin/sh", "-c", cmd], cwd=str(wt), env=env, capture_output=True, text=True, timeout=CLEANUP_TIMEOUT)
    except subprocess.TimeoutExpired:
        return f"{bid} project cleanup: timed out after {CLEANUP_TIMEOUT} s"
    except OSError as e:
        return f"{bid} project cleanup: {e}"
    if r.returncode == 0:
        return None
    lines = [x for x in (r.stdout + r.stderr).splitlines() if x.strip()]
    return f"{bid} project cleanup: exit {r.returncode}" + (f": {lines[-1].strip()[:120]}" if lines else "")


def _archive_lead(root: Path, wt: str | Path, bid: str) -> list[str]:
    from superlite.orchestrator import orchestrator
    if orchestrator.lead_batch(Path(wt) / ".superlite") != bid:  # no run of this batch's lead to archive
        return []
    fleet_lead = importlib.import_module("superlite.fleet.lead")
    line = fleet_lead.archive_batch_lead_run(wt, bid, root)
    return [line] if line else []


def _git_err(msg: str) -> str:  # the last fatal:/error: line of git's output, else ""
    ls = [x.strip() for x in msg.splitlines() if x.strip().startswith(("fatal:", "error:"))]
    return ls[-1][:200] if ls else ""


def remove_worktree(root: Path, wt: Path, branch: str, bid: str, head: str | None = None) -> list[str]:
    rc, msg = _run(["git", "worktree", "remove", str(wt)], root)
    if rc:
        last = _git_err(msg) or ([x for x in msg.splitlines() if x.strip()] or ["failed"])[-1].strip()[:200]
        return [f"{bid} worktree {wt} kept: {last}"]
    line = f"{bid} worktree {wt} removed"
    if branch:
        rc, _ = _run(["git", "branch", "-d", branch], root)
        if rc and head:
            rc2, tip = _run(["git", "rev-parse", branch], root)
            if rc2 == 0 and tip.strip() == head and _run(["git", "branch", "-D", branch], root)[0] == 0:
                return [line + f", branch {branch} deleted (PR head)"]
        line += f", branch {branch} deleted" if rc == 0 else f", branch {branch} kept (not merged)"
    return [line]


def removes_worktree(text: str, wt: str, root: str) -> bool:
    """True when the undone step only removes the gone worktree wt (#1369)."""
    import shlex
    t = re.sub(r"^main runs this:", "", text.strip(), flags=re.I).replace("`", "")
    real = os.path.realpath(wt)
    if os.path.exists(real):
        return False
    hit = False
    for part in re.split(r"&&|;", t):
        if any(c in part for c in "|&<>$\n"):  # a pipe, redirect, variable or second line is more work than a removal
            return False
        try:
            a = shlex.split(part)
        except ValueError:
            return False
        if not a:
            continue
        base = root
        if a[0] == "rm":
            args, flags = a[1:], None
        elif a[0] == "git":
            args = a[1:]
            if args[:1] == ["-C"] and len(args) > 1:
                base, args = os.path.join(root, os.path.expanduser(args[1])), args[2:]
            if args[:2] == ["worktree", "prune"] and all(x.startswith("-") for x in args[2:]):
                continue
            if args[:2] != ["worktree", "remove"]:
                return False
            args, flags = args[2:], ("-f", "--force")
        else:
            return False
        while args and args[0].startswith("-"):
            if flags and args[0] not in flags:
                return False
            args = args[1:]
        if not args:
            return False
        for x in args:
            if x.startswith("-") or any(c in x for c in "*?[{"):
                return False
            path = os.path.realpath(os.path.join(base, os.path.expanduser(x)))
            if path == real:
                hit = True
            elif not path.startswith(real + os.sep) and (os.sep not in x or os.path.exists(path)):  # a bare word is prose ("then push")
                return False
    return hit


def _drop_done_steps(p: Path, root: Path, b: dict[str, Any], out: list[str]) -> list[str]:
    """Drop worktree-removal steps already done from the lines, the count and the record (#1369)."""
    bid, wt, un = b["id"], b.get("worktree"), list(b.get("undone") or [])
    if not wt or Path(wt).exists():
        return out
    done = [t for t in un if removes_worktree(str(t), wt, str(root))]
    if not done:
        return out
    keep = [t for t in un if t not in done]
    gone = {f"{bid} left undone: {t}" for t in done}
    head = re.sub(r" undone=\d+", f" undone={len(keep)}" if keep else "", out[0], count=1)
    moved = {f"d{old}": f"d{new}" for new, old in enumerate((n for n, t in enumerate(un, 1) if t not in done), 1)}

    def drop(d: dict[str, Any]) -> None:
        x = bs.batch(d, bid)
        x["undone"] = keep
        if x.get("filed"):  # d<n> keys are positions in undone: renumber them, drop a dropped step's mark
            x["filed"] = {moved.get(k, k): v for k, v in x["filed"].items() if k in moved or not k.startswith("d")}
    bs.update(p, drop)
    return [head] + [x for x in out[1:] if x not in gone]


def route_followups(batches: list[dict[str, Any]], bid: str, texts: list[str]) -> list[tuple[str, str, str, str]]:
    """(batch id, state, file, text) for each follow-up naming a file of a batch not yet shipped (#1389)."""
    live = [o for o in batches if o.get("id") != bid and o.get("state") != "shipped"]
    names = [Path(f).name for f in {f for o in batches for f in o.get("files") or []}]  # every batch counts, the shipping one too

    def named(path: str, text: str) -> bool:
        return re.search(rf"(?<![\w./-]){re.escape(path)}(?![\w/-]|\.\w)", text) is not None

    def hit(f: str, text: str) -> bool:
        base = Path(f).name
        return named(f, text) or ("/" in f and names.count(base) == 1 and named(base, text))

    out: list[tuple[str, str, str, str]] = []
    for text in texts:
        for o in live:
            f = next((f for f in o.get("files") or [] if hit(f, str(text))), None)
            if f:
                out.append((o["id"], o["state"], f, text))
    return out


def _route(p: Path, bid: str, texts: list[str]) -> list[str]:
    """Routing lines for the shipping batch's follow-ups; planned and parked targets store them (#1389)."""
    if not texts:
        return []
    hits = route_followups(bs.load(p)["batches"], bid, texts)
    lines: list[str] = []
    store: list[tuple[str, str]] = []
    for tid, state, f, text in hits:
        if state in ("planned", "parked"):
            lines.append(f"{bid} follow-up routed: {tid} ({state}) holds {f}; its lead brief carries it")
            store.append((tid, f"{bid}: {text}"))
        else:
            how = f"works after sl backlog answer {tid} --file F" if state == "needs_decision" else "gives it to its lead"
            lines.append(f"{bid} follow-up routable: {tid} ({state}) holds {f}; sl backlog tell {tid} --text T {how}")

    def mark(d: dict[str, Any]) -> None:
        for tid, entry in store:
            have = bs.batch(d, tid).setdefault("routed_followups", [])
            if entry not in have:
                have.append(entry)
    if store:
        bs.update(p, mark)
    return lines


def _shipped(p: Path, sd: Path, root: Path, b: dict[str, Any], wt: str | Path | None, push: bool = True, head: str | None = None) -> list[str]:
    bid = b["id"]
    bs.update(p, lambda d: bs.batch(d, bid).__setitem__("state", "shipped"))
    _cost("record", root, b, "no-change" if b.get("no_change") else "shipped")
    if b.get("lead"):
        _stop(sd, b["lead"])
    archived = _archive_lead(root, wt, bid) if wt is not None and Path(wt).is_dir() else []  # before cleanup (#1452)
    pr = f" PR #{b['pr']}" if b.get("pr") else ""
    ver = f" {b['version']}" if b.get("version") else ""
    fu, un = list(b.get("followups") or []), list(b.get("undone") or [])
    uv = list(b.get("unverified") or [])
    cnt = (f" followups={len(fu)}" if fu else "") + (f" undone={len(un)}" if un else "") + (f" unverified={len(uv)}" if uv else "")
    sc = list(b.get("scope") or [])
    cnt += f" scope={len(sc)}" if sc else ""
    lt = list(b.get("late") or [])
    cnt += f" late={len(lt)}" if lt else ""
    cnt += " design: awaits plan approval" if b.get("kind") == "design" else ""
    summ = sd / "backlog" / (bid + ".md")
    if b.get("no_change"):
        out = [f"{bid} no-change: {bb.cut_note(b['no_change'], bid, 200)} summary={summ}"]
    else:
        out = [f"{bid} shipped{pr}{ver} summary={summ}{cnt}"]
    repo = bs.load(p).get("repo", "")
    out.extend(archived)
    out.extend(f"{bid} follow-up: {other_slug(t, repo)}" for t in fu)
    out.extend(_route(p, bid, fu))
    out.extend(f"{bid} left undone: {t}" for t in un)
    out.extend(f"{bid} UNVERIFIED: {t}" for t in uv)
    out.extend(f"{bid} late note: {t}" for t in lt)
    if b.get("open_issues"):
        out.append(f"{bid} OPEN " + " ".join(bs.ref(n) for n in b["open_issues"]))
    out.extend(f"{bid} {t}" for t in b.get("jira_failed") or [])
    if not b.get("cleaned") and b.get("worktree"):
        fail = project_cleanup(root, Path(b["worktree"]), b.get("branch") or "", bid)
        if fail:
            out.append(fail)
    owed_line = stored_owed_line(root, bid)
    if owed_line:
        out.append(owed_line)
    if not b.get("worktree") or wt is None:
        out.extend([] if b.get("no_change") else sync_after_ship(root, repo, bid))
        return _drop_done_steps(p, root, b, out)
    if push:
        from superlite.core import ship_tool
        tool = ship_tool.name()
        rc, msg = _run([tool, "ship", "-C", str(wt)], root) if tool else (127, ship_tool.missing("ship"))
        if rc:
            line = f"{bid} cleanup: {([x for x in msg.splitlines() if x.strip()] or ['failed'])[-1].strip()[:120]}"
            git_err = _git_err(msg)
            if git_err and git_err not in line:
                line += f": {git_err}"
            worktree = importlib.import_module("superlite.workflow.worktree")
            cause = worktree.bare_flag(root)
            out.append(line + (f"; cause: {cause}" if cause else ""))
        owed = out[-1] if rc else None
    else:
        lines = remove_worktree(root, Path(wt), b.get("branch") or "", bid, head)
        out.extend(lines)
        owed = lines[0] if " kept: " in lines[0] or (b.get("no_change") and "kept (not merged)" in lines[0]) else None

    def mark(d: dict[str, Any]) -> None:
        x = bs.batch(d, bid)
        if owed:
            x["cleanup_owed"] = owed
        else:
            x.pop("cleanup_owed", None)
    bs.update(p, mark)
    out.extend([] if b.get("no_change") else sync_after_ship(root, repo, bid))
    return _drop_done_steps(p, root, b, out)


def _git(root: str | Path, args: Sequence[str], timeout: float = 30) -> tuple[int, str, str]:  # -> (rc, stdout, last stderr line cut to 200)
    try:
        r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=timeout)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:  # ValueError: UnicodeDecodeError on undecodable output
        return 1, "", (str(e).strip().splitlines() or [type(e).__name__])[-1][:200]
    err = [x for x in r.stderr.splitlines() if x.strip()]
    return r.returncode, r.stdout.strip(), (err[-1].strip()[:200] if err else "")


def _blocked_by_corrections(root: Path, d: str, file: str) -> tuple[str, str] | None:  # (why, command) when incoming commits change `file`
    if _git(root, ["diff", "--quiet", "HEAD", f"origin/{d}", "--", file])[0] != 1:
        return None
    try:
        mine = (root / file).read_bytes()
        theirs = subprocess.run(["git", "-C", str(root), "show", f"origin/{d}:{file}"], capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):  # unreadable: nothing is known to be held, so name no command
        return None
    q = shlex.quote(str(root))
    # the checkout drops the whole edit: safe only when HEAD has the file, origin holds the working bytes exactly and the index is HEAD's or origin's
    held = (theirs.returncode == 0 and theirs.stdout == mine and _git(root, ["show", f"HEAD:{file}"])[0] == 0
            and any(_git(root, ["diff", "--cached", "--quiet", ref, "--", file])[0] == 0 for ref in ("HEAD", f"origin/{d}")))
    if held:
        return f"whose uncommitted edit origin/{d} already holds", f"git -C {q} checkout HEAD -- {file}"
    return (f"whose uncommitted edit origin/{d} lacks",
            f"git -C {q} merge --ff-only --autostash origin/{d} (keeps the edit; a conflict leaves both sides in the file)")


def sync_after_ship(root: Path, repo: str, bid: str) -> list[str]:
    """The same move after batch `bid` shipped (#1688); the batch's own ship lock does not block it, another batch's does."""
    return _sync(root, repo, "", own=bid)


def _sync(root: Path, repo: str, tail: str, own: str = "") -> list[str]:
    """Fast-forward the main checkout when it is on the default branch, clean and behind (#590); returns at most one output line.
    A detached checkout that is an ancestor of origin's default branch moves with `git checkout --detach` (#1688).
    An uncommitted corrections file alone does not block it; when an incoming commit changes that file, the line names the command (#1479)."""
    if os.environ.get("SUPERLITE_FLEET_WORKER"):  # a lead or worker never moves main's checkout
        return []
    if not (Path(root) / ".git").exists():  # no checkout (a directory in a main checkout, a file in a linked worktree): spawn no git
        return []
    rc, out, _ = _git(root, ["remote"])
    if rc != 0 or "origin" not in out.split():
        return []
    rc, ref, _ = _git(root, ["symbolic-ref", "--short", "refs/remotes/origin/HEAD"])
    if rc != 0 or not ref.startswith("origin/"):
        return ["sync: origin/HEAD is not set; not fast-forwarded (git remote set-head origin --auto sets it)"]
    d = ref[len("origin/"):]
    rc, cur, err = _git(root, ["branch", "--show-current"])
    if rc != 0:
        return [f"sync: git branch --show-current failed ({err}){tail}"]
    detached = not cur
    verb = "not moved" if detached else "not fast-forwarded"
    if not detached and cur != d:
        return [f"sync: main checkout is on {cur}, not {d}; not fast-forwarded{tail}"]
    if repo:
        ship_lock = importlib.import_module("superlite.gitops.ship_lock")
        try:
            held = ship_lock.holder(ship_lock.lock_path(repo))
        except Exception:  # an unreadable lock dir never stops the plan
            held = None
        if isinstance(held, dict) and held.get("batch") and held["batch"] != own:
            how = "moves" if detached else "fast-forwards"
            return [f"sync: {held['batch']} holds the ship lock; {verb} (its merge {how} the checkout)"]
    rc, _, err = _git(root, ["fetch", "--quiet", "origin", d], 60)
    if rc != 0:
        return [f"sync: git fetch origin {d} failed ({err}){tail}"]
    rc, behind, err = _git(root, ["rev-list", "--count", f"HEAD..origin/{d}"])
    if rc != 0 or not behind.isdigit():
        return [f"sync: git rev-list failed ({err}){tail}"]
    if behind == "0":
        return []
    rc, ahead, err = _git(root, ["rev-list", "--count", f"origin/{d}..HEAD"])
    if rc != 0 or not ahead.isdigit():
        return [f"sync: git rev-list failed ({err}){tail}"]
    if ahead != "0":
        return [f"sync: main checkout is {behind} behind and {ahead} ahead of origin/{d}; {verb}{tail}"]
    names = ("BISECT_LOG", "rebase-merge", "rebase-apply", "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD")
    rc, paths, err = _git(root, ["rev-parse", *[x for n in names for x in ("--git-path", n)]])
    if rc != 0 or len(paths.splitlines()) < len(names):
        return [f"sync: git rev-parse --git-path failed ({err}); {verb}{tail}"]
    if any((root / x).exists() for x in paths.splitlines()):
        return [f"sync: main checkout has a git bisect, rebase or merge in progress; {verb}{tail}"]
    rc, dirty, _ = _git(root, ["status", "--porcelain", "--untracked-files=no"])
    from superlite.orchestrator import corrections
    kept = False
    if dirty:
        diffs = [_git(root, ["diff", *a, "--name-only", "--no-renames", *b]) for a, b in (([], ["HEAD", "--"]), (["--cached"], []))]
        unmerged = _git(root, ["diff", "--name-only", "--diff-filter=U"])
        kept = all(r[0] == 0 for r in diffs) and unmerged[0] == 0 and not unmerged[1] and {n for r in diffs for n in r[1].splitlines()} == {corrections.FILE}
    if dirty and not kept:
        return [f"sync: main checkout is {behind} behind origin/{d} and has uncommitted changes; {verb}{tail}"]
    old = _git(root, ["rev-parse", "--short=7", "HEAD"])[1]
    cmd = ["checkout", "--detach", "--no-overwrite-ignore", "--quiet", f"origin/{d}"] if detached else ["merge", "--ff-only", "--no-autostash", "--quiet", f"origin/{d}"]
    rc, _, err = _git(root, cmd)
    if rc != 0:
        why = _blocked_by_corrections(root, d, corrections.FILE) if kept else None
        if why:
            return [f"sync: main checkout is {behind} behind origin/{d}; {verb}: origin/{d} changes {corrections.FILE}, "
                    f"{why[0]}; next: {why[1]}{tail}"]
        return [f"sync: git {'checkout --detach' if detached else 'merge --ff-only'} origin/{d} failed ({err}){tail}"]
    new = _git(root, ["rev-parse", "--short=7", "HEAD"])[1]
    what = f"moved {old}..{new} to origin/{d} (detached, {behind} new)" if detached else f"fast-forwarded {old}..{new} to origin/{d} ({behind} new)"
    return [f"sync: main checkout {what}"
            + (f"; {corrections.FILE} keeps its uncommitted lines" if kept else "")]


FOLLOW = re.compile(r"(?i)^\s*(?:[-*]\s+)?(?:\*\*)?(?:B\d+\s+)?follow[- ]?ups?\b[^:\n]{0,30}:(?:\*\*)?\s*(\S.*)")
ITEM_START = re.compile(r"(?i)^(?:[-*]\s|\s*(?:[-*]\s+)?(?:\*\*)?(?:B\d+\s+)?(?:ruling|follow[- ]?ups?|left undone|unverified|kind)\b[^:\n]{0,30}:)")
UNDONE = re.compile(r"(?i)^\s*(?:[-*]\s*)?left undone\s*:\s*(\S.*)")
UNVERIFIED = re.compile(r"(?i)^\s*(?:[-*]\s*)?unverified\s*:\s*(\S.*)")
SCOPE = re.compile(r"(?i)^\s*(?:[-*]\s*)?(?:\*\*)?ruling\s*:(?:\*\*)?\s*\[scope\]\s*(\S.*)")
KIND = re.compile(r"(?i)^\s*(?:[-*]\s*)?kind\s*:\s*design\b")
CTRL_KEEP = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def _item(text: str) -> str:
    return CTRL.sub("", re.sub(r"\s+", " ", text)).strip()


def note_items(notes: str | None) -> dict[str, Any]:
    """Follow-up, left-undone and unverified lines of a lead's notes, and kind ("design" or None)."""
    out = {"followups": [], "undone": [], "unverified": [], "scope": [], "kind": None}
    cont = False  # the last line was a follow-up item or its continuation (#1369)
    for line in (notes or "").splitlines():
        if cont and line.strip() and not line.lstrip().startswith("#") and not ITEM_START.match(line):
            out["followups"][-1] = _item(out["followups"][-1] + " " + line)
            continue
        cont = False
        m = SCOPE.match(line)
        if m and _item(m.group(1)):
            out["scope"].append(_item(m.group(1)))
        if KIND.match(line):
            out["kind"] = "design"
            continue
        m = UNVERIFIED.match(line)
        if m:
            out["unverified"].append(_item(m.group(1)))
            continue
        m = UNDONE.match(line)
        if m:
            out["undone"].append(_item(m.group(1)))
            continue
        m = FOLLOW.match(line)
        if m and _item(m.group(1)):
            out["followups"].append(_item(m.group(1)))
            cont = True
    return out


def _keep_notes(sd: str | Path, bid: str, notes: str | None) -> dict[str, Any]:
    """Write the full notes to <sd>/backlog/<bid>.notes.md (non-blank only); return the parsed items."""
    clean = CTRL_KEEP.sub("", (notes or "").replace("\r\n", "\n"))
    if clean.strip():
        f = Path(sd) / "backlog" / f"{bid}.notes.md"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(clean, encoding="utf-8")
    return note_items(clean)


OTHER_RE = re.compile(r"(?i)^\s*other repository\s+([^:\s][^:]*?)\s*:")  # the prefix leads write


def other_slug(text: str, repo: str) -> str:
    """text with a bare other-repository name prefixed by repo's owner (#1386); for printed lines only."""
    m, (owner, slash, _) = OTHER_RE.match(text), repo.partition("/")
    if not m or not slash or not re.fullmatch(r"[\w.-]+", m.group(1)) or text.startswith("//", m.end()):  # a URL or phrase stays
        return text
    return f"{text[:m.start(1)]}{owner}/{text[m.start(1):]}"
