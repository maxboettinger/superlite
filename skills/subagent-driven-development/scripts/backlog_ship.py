#!/usr/bin/env python3
"""sl backlog ship <B> lock|bump|merge|release (phase 3): a batch lead ships its own batch under the ship lock.

`done --pr N [--version X]` runs in the main session: it records a batch main shipped by hand (PR merged); the batch may be planned, with no lead or worktree (#585, #586). It only cleans up (never runs `maxapp ship`; the worktree goes by `git worktree remove`, the branch by `-d`, or `-D` when it is the PR head, #587).
`lock` and `merge --from-main` merge a branch already on origin (`origin/<branch>`, then `origin/<default>`) and rebase an unpushed one (#587); a merge conflict keeps the lock (lock) or runs `git merge --abort` (--from-main).
`--wait` alone waits until the lock is free; the lock is served first come first served and the WAIT line names the queue place (#588). A `maxapp ship` timeout with a healthy PR (open, not DIRTY, no red check) is a RERUN that does not count as a run, up to 30 times (#588).
A check run with a conclusion but a status other than COMPLETED is stuck: merge stops instead (exit 3), parks the batch, releases the lock and names the check and its rerun command (#1291).
A lock rerun after a resolved CONFLICT compares the tree before the first sync (batch key `sync_before_tree`, #1074); `merge` reruns `maxapp ship` once after 15 s on a transient GitHub error (#1075).
`lock` refuses uncommitted work before it takes the lock, and a sync that fails without a conflict is BLOCKED and records no base tree (#1134).
`merge --from-main` runs in the main session: it ships a parked batch (lock as main, rebase, second bump, maxapp ship, then done's bookkeeping).
`notes --add TEXT` runs in the batch's lead after its merge and before its wait line is out: it appends the line to `B.notes.md` and the batch record and rewrites the summary (#1282).
A lead resumed after a crash has no fleet env: its ship call parks the batch and names the start command as the fix.

Exit 0 done, or a wait when the last line starts WAIT: or RERUN: (run the same command again, #1597), 2 refused, 3 BLOCKED, 5 CONFLICT, 6 RED. Stdlib only.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Container, Iterable, Mapping, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package
MAX_RUNS = 5
MAX_WAITS = 30  # healthy maxapp timeouts that are not counted as runs
BAD_CONCLUSIONS = {"FAILURE", "CANCELLED", "TIMED_OUT", "ACTION_REQUIRED", "STARTUP_FAILURE", "ERROR"}


def _root() -> Path:
    import backlog_state
    try:
        return backlog_state.main_root(Path.cwd())
    except (OSError, RuntimeError):  # the lead's worktree may be gone after its merge (#1282)
        sd = os.environ.get("SUPERLITE_FLEET_PARENT_DIR")
        if sd and (Path(sd) / "backlog.json").is_file():
            return Path(sd).resolve().parent
        raise


def _run(cmd: Sequence[str], cwd: str | Path, timeout: float | None = None) -> tuple[int, str]:
    try:
        r = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, str(e)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def _live() -> set[str] | None:
    import herdr_client
    try:
        return {a["name"] for a in herdr_client.agents()}
    except herdr_client.HerdrError:
        return None


def _now_ms() -> int:
    return int(time.time() * 1000)


def _sleep(s: float) -> None:
    time.sleep(s)


def _out(rc: int, text: str) -> int:
    print(text)
    return rc


def _layers(wt: str | Path) -> list[str]:
    """Names of the stale layers (empty when the checker is absent or clean)."""
    if not (Path(wt) / "scripts" / "test_layers.py").is_file():
        return []
    rc, out = _run(["python3", "scripts/test_layers.py", "check"], wt)
    if rc != 2:
        return []
    return [m.group(1) for m in re.finditer(r"^(\S+) stale:", out, re.M)]


def _dotted(obj: object, field: str) -> object:
    for k in field.split("."):
        obj = obj.get(k) if isinstance(obj, dict) else None
    return obj


def _current_version(wt: str | Path) -> str | None:
    try:
        cfg = json.loads((Path(wt) / ".version-bump.json").read_text())
        ent = next(f for f in cfg["files"] if str(f.get("path", "")).endswith(".json"))
        cur = _dotted(json.loads((Path(wt) / ent["path"]).read_text()), ent["field"])
        a, b, c = str(cur).split(".")
        return f"{int(a)}.{int(b)}.{int(c)}"
    except (OSError, ValueError, KeyError, StopIteration, TypeError):
        return None


def _next_version(wt: str | Path) -> str | None:
    cur = _current_version(wt)
    if not cur:
        return None
    a, b, c = cur.split(".")
    return f"{a}.{b}.{int(c) + 1}"


def _tail(out: str, n: int = 3) -> str:
    return " / ".join([x.strip() for x in out.splitlines() if x.strip()][-n:])


def _incident(sd: str | Path, lead: str, text: str) -> None:
    from superlite.core.stores import incidents as incident_store
    e = incident_store.make_entry("backlog_ship.py", 0, text, agent=lead, kind="workaround")
    Path(sd).mkdir(parents=True, exist_ok=True)
    with open(Path(sd) / "incidents.jsonl", "a") as f:
        f.write(json.dumps(e) + "\n")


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


def _set(root: Path, bid: str, **kw: object) -> None:
    import backlog_state as bs
    bs.update(bs.path(root), lambda d: bs.batch(d, bid).update(kw))


def _acquire(a: argparse.Namespace, ctx: dict[str, Any], owner: dict[str, Any], again: str) -> int | None:
    import ship_lock
    bid, waited = ctx["batch"]["id"], 0
    while True:
        r: dict[str, Any] = ship_lock.acquire(ctx["lock"], owner, _live(), _now_ms())
        if r["acquired"]:
            break
        h, f = r["holder"], r["first"]
        if a.wait >= 0 and waited >= a.wait:  # a bare --wait (-1) waits until the lock is free
            place = f"queue place {r['place']} of {r['queued']}"
            who = f"held by {h['batch']} ({h['lead']}), {place}" if h else f"free, {f['batch']} ({f['lead']}) is first in the queue, {place}"
            return _out(0, f"WAIT: ship lock {who}; run sl backlog ship {bid} {again} again, or add --wait to queue until free")
        _sleep(15); waited += 15
    if r["took_over"]:
        h = r["holder"]
        ctx["pre"].append(f"took over the stale ship lock of {h['batch']} ({h['lead']})")
        _incident(ctx["sd"], owner["lead"], f"{bid} took over the stale ship lock of {h['batch']} ({h['lead']})")
    return None


def _sync(ctx: dict[str, Any], default: str, abort: bool) -> str | None:
    """Bring the worktree up to origin/<default>: a branch already on origin is merged (#587), an unpushed one rebased. -> None, or the CONFLICT text."""
    wt, bid = ctx["wt"], ctx["batch"]["id"]
    branch = _run(["git", "rev-parse", "--abbrev-ref", "HEAD"], wt)[1].strip()
    pushed = branch not in ("", "HEAD") and bool(_run(["git", "branch", "-r", "--list", f"origin/{branch}"], wt)[1].strip())
    cmds = [["git", "merge", "--no-edit", f"origin/{branch}"], ["git", "merge", "--no-edit", f"origin/{default}"]] if pushed else [["git", "rebase", f"origin/{default}"]]
    for cmd in cmds:
        rc, out = _run(cmd, wt)
        if rc != 0:
            _, names = _run(["git", "diff", "--name-only", "--diff-filter=U"], wt)
            if not abort and not names.split():
                return f"BLOCKED: {' '.join(cmd)} failed: {_tail(out)}; lock held: fix it, then run sl backlog ship {bid} lock again"
            what, cont = (cmd[1], "git commit") if pushed else ("rebase", "git rebase --continue")
            if abort:
                _run(["git", what, "--abort"], wt)
                return f"CONFLICT: {' '.join(names.split())}; {what} aborted"
            return f"CONFLICT: {' '.join(names.split())}; lock held: resolve with fixers, {cont}, then run lock again"
    if pushed:
        ctx["pre"].append(f"{bid} merged origin/{default} into {branch} (on origin: no rebase)")
    return None


def tree_line(wt: str | Path, before: str | None) -> str | None:
    """The TREE: line saying whether the ship sync changed the tested tree (None when it cannot be told)."""
    if not before:
        return None
    rc, after = _run(["git", "rev-parse", "HEAD^{tree}"], wt)
    if rc != 0 or not after.strip():
        return None
    import suite_stamp, testcmd
    cfg = testcmd.config_source(Path(wt))[0]
    state, paths = suite_stamp.sync_change(wt, before, after.strip(), testcmd.not_code_globs(cfg))
    if state == "unchanged":
        return "TREE: unchanged by the sync: the tested tree ships, no full rerun"
    n = len(paths)
    count = f"{n} file{'' if n == 1 else 's'}"
    if state == "not_code":
        return f"TREE: changed by the sync only in not-code paths ({count}): no full rerun"
    names = paths[:5] + ([f"+{n - 5} more"] if n > 5 else [])
    what = f" ({count}: {', '.join(names)})" if paths else ""
    return f"TREE: changed by the sync{what}: run the full suite once (sl run_tests --full) before bump"


TRANSIENT = re.compile(r"(?i)something went wrong|submitted too quickly|HTTP 5\d\d|returned error: 5\d\d|internal server error|bad gateway|service unavailable|gateway time-?out")


def transient(out: str | None) -> bool:
    """True when a failed maxapp ship run's output names a transient GitHub error (#1075)."""
    return bool(TRANSIENT.search(out or ""))


def _lock(a: argparse.Namespace, ctx: dict[str, Any]) -> int:
    b, wt = ctx["batch"], ctx["wt"]
    owner = {"batch": b["id"], "lead": b["lead"], "agent": b.get("agent"), "repo": ctx["repo"]}
    lines = ctx["pre"] = []
    _, dirty = _run(["git", "status", "--porcelain"], wt)
    paths = [x[3:] for x in dirty.splitlines() if x.strip()]
    if paths:
        import ship_lock
        h = ship_lock.holder(ctx["lock"])
        state = "lock held" if isinstance(h, dict) and h.get("batch") == b["id"] else "lock not taken"
        names = ", ".join(paths[:5] + ([f"+{len(paths) - 5} more"] if len(paths) > 5 else []))
        return _out(2, f"refused: uncommitted changes in the worktree ({names}): commit them first, then run sl backlog ship {b['id']} lock again; {state}")
    rc = _acquire(a, ctx, owner, "lock")
    if rc is not None:
        return rc
    rc, out = _run(["git", "fetch", "origin"], wt)
    if rc != 0:
        return _out(3, "\n".join(lines + [f"BLOCKED: git fetch origin failed: {_tail(out)}; lock held"]))
    _, ref = _run(["git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD"], wt)
    default = (ref.strip().split("/", 1)[-1] if ref.strip() else "") or "main"
    stored = b.get("sync_before_tree")
    before = stored or _run(["git", "rev-parse", "HEAD^{tree}"], wt)[1].strip()
    conflict = _sync(ctx, default, False)
    if conflict and conflict.startswith("BLOCKED:"):
        return _out(3, "\n".join(lines + [conflict]))
    if conflict:
        if not stored and before:
            _set(ctx["root"], b["id"], sync_before_tree=before)
        return _out(5, "\n".join(lines + [conflict]))
    tree = tree_line(wt, before)
    if stored:
        _set(ctx["root"], b["id"], sync_before_tree=None)
    if tree:
        lines.append(tree)
    stale = _layers(wt)
    if stale:
        lines.append("LAYERS: " + " ".join(stale))
    lines.append(f"{b['id']} lock held")
    return _out(0, "\n".join(lines))


def _bump(a: argparse.Namespace, ctx: dict[str, Any]) -> int:
    b, wt = ctx["batch"], ctx["wt"]
    stale = _layers(wt)
    if stale:
        return _out(2, f"refused: stale layers {' '.join(stale)} (run them first)")
    _, st = _run(["git", "status", "--porcelain"], wt)
    if st.strip():
        return _out(2, "refused: uncommitted changes in the worktree")
    if not (Path(wt) / "scripts" / "bump-version.sh").is_file():
        return _out(0, f"{b['id']} bump: skipped (no scripts/bump-version.sh)")
    if b.get("version") and _current_version(wt) == b["version"]:
        return _out(0, f"{b['id']} version {b['version']} (already bumped)")
    v = a.version or _next_version(wt)
    if not v:
        return _out(3, "BLOCKED: cannot work out the next version; pass --version; lock held")
    import release_tag
    if release_tag.level(_current_version(wt) or "", v) != "patch":  # fail closed: unreadable, invalid or equal versions are refused too
        return _out(2, "refused: a lead bumps the patch number only (sl release minor|major)")
    before = _head_tree(wt)
    for cmd in (["bash", "scripts/bump-version.sh", v], ["git", "commit", "-am", f"Bump version to {v}"]):
        rc, out = _run(cmd, wt)
        if rc != 0:
            return _out(3, f"BLOCKED: {' '.join(cmd[:2])} failed: {_tail(out)}; lock held")
    _set(ctx["root"], b["id"], version=v)
    carried = _carry_row(wt, before)
    return _out(0, f"{b['id']} version {v}" + (f"; suite time row carried from {before[0][:7]}" if carried else ""))


def _head_tree(wt: str | Path) -> tuple[str, str]:  # spawn: HEAD and its tree, or ("", "")
    rc, out = _run(["git", "rev-parse", "HEAD", "HEAD^{tree}"], wt)
    parts = out.split()
    return (parts[0], parts[1]) if rc == 0 and len(parts) == 2 else ("", "")


def _carry_row(wt: str | Path, before: tuple[str, str]) -> list[dict[str, Any]]:  # spawns: the pre-bump commit's suite time rows follow a bump commit that changed version files only (#1554); never raises
    try:  # a carry error never changes the exit code
        if not before[0]:
            return []
        cfg = json.loads((Path(wt) / ".version-bump.json").read_text(encoding="utf-8"))
        allowed = {str(f["path"]) for f in cfg["files"]}
        rc, out = _run(["git", "diff", "--name-status", before[0], "HEAD"], wt)
        lines = [x.split("\t") for x in out.splitlines() if x.strip()]
        if rc != 0 or not lines or any(len(x) != 2 or x[0] != "M" or x[1] not in allowed for x in lines):
            return []
        head, tree = _head_tree(wt)
        if not head or head == before[0]:
            return []
        import socket
        import state
        import suite_time
        top = state.git_root(Path(wt))
        repo = state.common_dir(top) if top else None
        if repo is None:
            return []
        return suite_time.carry(suite_time.default_path(), before[0], before[1], head, tree, str(repo), socket.gethostname())
    except (OSError, ValueError, KeyError, TypeError):
        return []


def _ref_pat(n: int | str) -> str:
    return rf"#{n}(?!\d)" if isinstance(n, int) else rf"\b{re.escape(str(n))}\b"


def kept_open(text: str, issues: Iterable[int | str], items: Mapping[str, Any]) -> list[int | str]:
    """Issues that stay open: all of them for a design batch, else those the text Refs and those an Unverified item names."""
    if items.get("kind") == "design":
        return list(issues)
    unv = " ".join(items.get("unverified") or [])
    return [n for n in issues if re.search(rf"(?i)\brefs?:?\s+{_ref_pat(n)}", text) or re.search(_ref_pat(n), unv)]


def _closes(text: str, n: int) -> re.Match[str] | None:
    return re.search(rf"(?i)\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?):?\s+#{n}\b", text)


def with_closes(text: str, issues: Iterable[int | str], keep_open: Container[int | str] = ()) -> str:
    """text plus one `Closes #N` line per GitHub issue number it does not already close or Ref and that is not kept open (Jira keys are ignored)."""
    miss = [n for n in issues if isinstance(n, int) and n not in keep_open and not _closes(text, n) and not re.search(rf"(?i)\brefs?:?\s+#{n}\b", text)]
    if not miss:
        return text
    head = text.rstrip()
    return head + ("\n\n" if head else "") + "".join(f"Closes #{n}\n" for n in miss)


def _gh_open(repo: str, n: int, root: str | Path) -> bool:
    rc, out = _run(["gh", "issue", "view", str(n), "-R", repo, "--json", "state", "-q", ".state"], root, timeout=60)
    return rc != 0 or out.strip() == "OPEN"


def _status_done(out: str) -> bool:
    """True when acli's view JSON holds a status category of done."""
    try:
        d = json.loads(out)
    except ValueError:
        return False
    if isinstance(d, list):
        d = d[0] if d else {}
    cat = _dotted(d, "fields.status.statusCategory")
    return isinstance(cat, dict) and str(cat.get("key") or cat.get("name") or "").lower().replace(" ", "") == "done"


def _jira_open(key: str, root: str | Path) -> bool:
    rc, out = _run(["acli", "jira", "workitem", "view", key, "--fields", "status", "--json"], root, timeout=60)
    return rc != 0 or not _status_done(out)


def open_issues(repo: str, issues: Iterable[int | str], root: str | Path, retry: bool = True) -> list[int | str]:
    """The issues still open: GitHub numbers through gh (one retry after 10 s), Jira keys through acli; a failed read counts as open."""
    left = [n for n in issues if (_gh_open(repo, n, root) if isinstance(n, int) else _jira_open(n, root))]
    if retry and any(isinstance(n, int) for n in left):
        _sleep(10)
        left = [n for n in left if not isinstance(n, int) or _gh_open(repo, n, root)]
    return left


def jira_report(jira: Iterable[str], left: Iterable[int | str], keep: Container[int | str]) -> list[str]:
    """The jira lines to print and store: the failed steps, plus a line for each kept-closed key still not Done without one (#1369)."""
    lines = list(jira)
    for k in left:
        if isinstance(k, str) and k not in keep and not any(l.startswith(f"jira {k}:") for l in lines):
            lines.append(f"jira {k}: no step failed, but it is not Done")
    return lines


def close_jira(repo: str, issues: Iterable[int | str], pr: int, b: dict[str, Any], root: str | Path, keep: Container[int | str] = ()) -> list[str]:
    """Comment the PR link on each Jira key that is not done yet and move it to Done; one line per failed step."""
    lines = []
    ver = f", version {b['version']}" if b.get("version") else ""
    body = f"Shipped in https://github.com/{repo}/pull/{pr} (superlite batch {b['id']}{ver})."
    for k in [n for n in issues if isinstance(n, str) and n not in keep]:
        if not _jira_open(k, root):
            continue
        rc, out = _run(["acli", "jira", "workitem", "comment", "create", "--key", k, "--body", body], root, timeout=60)
        if rc != 0:
            lines.append(f"jira {k}: comment failed: {_tail(out)}")
        rc, out = _run(["acli", "jira", "workitem", "transition", "--key", k, "--status", "Done", "--yes"], root, timeout=60)
        if rc != 0:
            lines.append(f"jira {k}: transition failed: {_tail(out)}")
    return lines


def _refuse(ctx: dict[str, Any], text: str) -> int:
    if ctx.get("main"):
        import ship_lock
        ship_lock.release(ctx["lock"], ctx["batch"]["id"])
    return _out(2, text)


def _give_up(ctx: dict[str, Any], rc: int, text: str) -> int:
    """Main's ship stopped: release the lock, keep the batch parked with the reason."""
    import ship_lock
    bid = ctx["batch"]["id"]
    ship_lock.release(ctx["lock"], bid)
    _set(ctx["root"], bid, state="parked", reason=text, parked_at=_now_ms())
    nxt = f"sl backlog start {bid} resumes its lead to fix it" if rc in (5, 6) else f"run sl backlog ship {bid} merge --from-main again"
    return _out(rc, "\n".join(ctx["pre"] + [f"{text}; lock released, {bid} parked: {nxt}"]))


def _version_tuple(v: object) -> tuple[int, ...] | None:
    try:
        return tuple(int(x) for x in str(v).split("."))
    except ValueError:
        return None


def _second_bump(ctx: dict[str, Any], default: str) -> int | None:
    """After the rebase: bump again when origin/<default> is at or above the batch version. None when fine."""
    b, wt = ctx["batch"], ctx["wt"]
    if not (Path(wt) / "scripts" / "bump-version.sh").is_file():
        return None
    bad = f"BLOCKED: cannot read the version on origin/{default}"
    try:
        cfg = json.loads((Path(wt) / ".version-bump.json").read_text())
        ent = next(f for f in cfg["files"] if str(f.get("path", "")).endswith(".json"))
    except (OSError, ValueError, KeyError, StopIteration, TypeError, AttributeError):
        return _give_up(ctx, 3, bad)
    rc, out = _run(["git", "show", f"origin/{default}:{ent['path']}"], wt)
    try:
        if rc != 0:
            raise ValueError(out)
        base = _version_tuple(_dotted(json.loads(out), ent["field"]))
    except (ValueError, KeyError, TypeError):
        base = None
    if not base or len(base) != 3:
        return _give_up(ctx, 3, bad)
    cur = _version_tuple(_current_version(wt))
    if cur and cur > base:
        return None
    v = f"{base[0]}.{base[1]}.{base[2] + 1}"
    for cmd in (["bash", "scripts/bump-version.sh", v], ["git", "commit", "-am", f"Bump version to {v}"]):
        rc, out = _run(cmd, wt)
        if rc != 0:
            _run(["git", "reset", "--hard", "HEAD"], wt)
            return _give_up(ctx, 3, f"BLOCKED: {' '.join(cmd[:2])} failed: {_tail(out)}")
    _set(ctx["root"], b["id"], version=v)
    ctx["batch"] = {**b, "version": v}
    ctx["pre"].append(f"{b['id']} version {v} (origin/{default} is at {'.'.join(map(str, base))})")
    return None


def _from_main(a: argparse.Namespace, root: Path, data: dict[str, Any], b: dict[str, Any]) -> int:
    """merge --from-main: main ships a parked batch under the ship lock; a rerun after RERUN goes straight to maxapp ship."""
    import ship_lock
    bid, repo, wt = b["id"], data.get("repo"), b.get("worktree")
    if os.environ.get("SUPERLITE_FLEET_WORKER"):
        return _out(2, f"refused: sl backlog ship {bid} merge --from-main runs only in the main session")
    if not data.get("approved_ship"):
        return _out(2, "refused: no ship approval recorded (sl backlog decide)")
    if b.get("state") != "parked":
        return _out(2, f"refused: {bid} is {b.get('state')}, not parked (main ships a parked batch only)")
    if not repo or not wt:
        return _out(2, f"refused: {bid} has no repo or worktree recorded")
    wt = Path(wt)
    if not wt.is_dir():
        return _out(2, f"refused: worktree {wt} is gone")
    if (wt / "scripts" / "bump-version.sh").is_file() and not b.get("version"):
        return _out(2, f"refused: {bid} has no version yet (its lead never ran bump)")
    _, st = _run(["git", "status", "--porcelain"], wt)
    if st.strip():
        return _out(2, "refused: uncommitted changes in the worktree")
    ctx = {"root": root, "sd": root / ".superlite", "batch": b, "wt": wt, "lock": ship_lock.lock_path(repo), "repo": repo, "main": True, "pre": []}
    h = ship_lock.holder(ctx["lock"])
    resume = bool(h) and h.get("batch") == bid and h.get("lead") == "main"
    if h and h.get("batch") == bid and h.get("lead") != "main":
        ship_lock.release(ctx["lock"], bid)
    rc = _acquire(a, ctx, {"batch": bid, "lead": "main", "agent": None, "repo": repo}, "merge --from-main")
    if rc is not None:
        return rc
    if resume:
        return _merge(a, ctx)
    rc, out = _run(["git", "fetch", "origin"], wt)
    if rc != 0:
        return _give_up(ctx, 3, f"BLOCKED: git fetch origin failed: {_tail(out)}")
    _, ref = _run(["git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD"], wt)
    default = (ref.strip().split("/", 1)[-1] if ref.strip() else "") or "main"
    conflict = _sync(ctx, default, True)
    if conflict:
        return _give_up(ctx, 5, conflict)
    bumped = _second_bump(ctx, default)
    if bumped is not None:
        return bumped
    return _merge(a, ctx)


def _stuck(items: Iterable[dict[str, Any]], repo: str) -> str:
    """-> 'stuck check: <names>; rerun: <commands>' for check runs with a conclusion but a status other than COMPLETED, else ''."""
    names, reruns = [], {}
    for i in items:
        status, conclusion = str(i.get("status") or "").upper(), str(i.get("conclusion") or "").upper()
        if not status or status == "COMPLETED" or not conclusion:
            continue
        name, url = i.get("name") or i.get("context") or "check", str(i.get("detailsUrl") or i.get("targetUrl") or "")
        names.append(f"{name} (status {status}, conclusion {conclusion})")
        m = re.search(r"/actions/runs/(\d+)", url)
        reruns[f"gh run rerun {m.group(1)} -R {repo}" if m else f"{name} at {url}" if url else f"{name} on GitHub"] = None  # dict dedupes in rollup order
    if not names:
        return ""
    return f"stuck check{'s' if len(names) > 1 else ''}: {', '.join(names)}; rerun: {', '.join(reruns)}"


def _pr_wait(ctx: dict[str, Any]) -> tuple[str, str]:
    """-> (healthy, stuck): healthy is 'PR #12 BEHIND, 2 checks pending' when the PR of the batch branch is open, not DIRTY and has no red check; stuck is 'PR #12 stuck check: ...' when it is open with a stuck check; each else ''."""
    b, wt = ctx["batch"], ctx["wt"]
    cmd = ["gh", "pr", "view"] + ([b["branch"]] if b.get("branch") else []) + ["-R", ctx["repo"], "--json", "number,state,mergeStateStatus,statusCheckRollup"]
    rc, out = _run(cmd, wt, timeout=60)
    try:
        d = json.loads(out)
        items = [i for i in d.get("statusCheckRollup") or [] if isinstance(i, dict)]
        merge, n = str(d.get("mergeStateStatus") or ""), d["number"]
        vals = [str(i.get("conclusion") or i.get("state") or "").upper() for i in items]
        is_open = rc == 0 and d.get("state") == "OPEN"
        healthy = is_open and merge != "DIRTY" and not any(v in BAD_CONCLUSIONS for v in vals)
        stuck = _stuck(items, ctx["repo"]) if is_open else ""
    except (ValueError, KeyError, AttributeError, TypeError):  # unreadable counts as a run
        return "", ""
    text = f"PR #{n} {merge}, {sum(1 for v in vals if v in ('', 'PENDING', 'EXPECTED'))} checks pending" if healthy else ""
    return text, f"PR #{n} {stuck}" if stuck else ""


def _merge(a: argparse.Namespace, ctx: dict[str, Any]) -> int:
    import backlog_brief
    import ship_lock
    b, wt, root, sd, bid = ctx["batch"], ctx["wt"], ctx["root"], ctx["sd"], ctx["batch"]["id"]
    import backlog_run
    import backlog_state as bs
    # a merge without --title or --body-file reuses the batch's last given one: a rerun must not rename or rewrite the open PR (#1694)
    title = a.title or b.get("ship_title") or f"{bid}: " + " ".join(bs.ref(n) for n in b.get("issues", []))
    body_file, source = "", None
    if a.body_file:
        try:
            source = Path(a.body_file).read_text(encoding="utf-8")
            body_file = str(Path(a.body_file).resolve())  # absolute: merge --from-main runs in the main checkout
        except (OSError, ValueError, RuntimeError):  # ValueError: not UTF-8; RuntimeError: a symlink loop on Python 3.12
            return _refuse(ctx, f"refused: cannot read {a.body_file}")
    elif b.get("ship_body_file"):
        try:
            source = Path(b["ship_body_file"]).read_text(encoding="utf-8")
        except (OSError, ValueError):  # a lead's scratch file may be gone by main's merge --from-main
            ctx.setdefault("pre", []).append(f"{bid} body file {b['ship_body_file']} is unreadable; used .superlite/pr-body.md")
    if source is None:
        pr_body = Path(wt) / ".superlite" / "pr-body.md"
        try:
            source = pr_body.read_text(encoding="utf-8") if pr_body.is_file() else ""
        except (OSError, ValueError):
            return _refuse(ctx, f"refused: cannot read {pr_body}")
    issues = b.get("issues", [])
    try:  # read before the run: maxapp ship -C may remove the lead's own worktree
        notes = (Path(wt) / ".superlite" / "notes.md").read_text(encoding="utf-8")
    except (OSError, ValueError):
        notes = ""
    keep = kept_open(source, issues, note_items(notes))
    for n in keep:
        if isinstance(n, int) and _closes(source, n):
            return _refuse(ctx, f"refused: #{n} stays open (Unverified: note or Kind: design) but the PR body closes it; write Refs #{n} instead")
    body = Path(sd) / "backlog" / f"{bid}.pr-body.md"
    body.parent.mkdir(parents=True, exist_ok=True)
    body.write_text(with_closes(source, issues, keep_open=tuple(keep)), encoding="utf-8")
    stored = {k: v for k, v in (("ship_title", a.title), ("ship_body_file", body_file)) if v}
    if stored:
        _set(root, bid, **stored)
    import ship_tool
    tool = ship_tool.name() or ""  # main() already returned BLOCKED when no ship tool is set
    label = f"{tool} ship"
    cmd = [tool, "ship", "-C", str(wt), "--timeout", "8", "--title", title, "--body-file", str(body)]
    fail = backlog_run.project_cleanup(root, Path(wt), b.get("branch") or "", bid)
    if fail:
        ctx.setdefault("pre", []).append(fail)
    try:  # the worktree may be gone once maxapp ship returns
        import batch_cost
        batch_cost.save_snapshot(root, bid, wt)
    except Exception:
        pass
    import fleet_lead
    line = fleet_lead.archive_batch_lead_run(wt, bid, root)  # maxapp ship may remove the worktree (#1452)
    if line:
        ctx.setdefault("pre", []).append(line)
    archived = line is not None and " lead run archived: " in line
    rc, out = _run(cmd, wt)
    if rc not in (0, 3, 4) and transient(out):
        ctx.setdefault("pre", []).append(f"{label} hit a transient GitHub error; retried once after 15 s")
        _sleep(15)
        rc, out = _run(cmd, wt)
    if rc == 3:
        _set(root, bid, ship_reds=(b.get("ship_reds") or 0) + 1)
    if rc == 0:
        _set(root, bid, cleaned=True)
        m = re.search(r"(?:merged|shipped) #(\d+)", out)
        if not m:
            if ctx.get("main"):
                return _give_up(ctx, 3, f"BLOCKED: {label} gave no merged PR number ({_tail(out)})")
            return _out(3, f"BLOCKED: {label} gave no merged PR number ({_tail(out)}); lock held")
        n = int(m.group(1))
        s = Path(sd) / "backlog" / f"{bid}.md"
        s.parent.mkdir(parents=True, exist_ok=True)
        items = _keep_notes(sd, bid, notes)
        s.write_text(backlog_brief.summary({**b, "pr": n}, notes), encoding="utf-8")
        jira = close_jira(ctx["repo"], issues, n, b, root, keep)
        left = open_issues(ctx["repo"], issues, root)
        jira = jira_report(jira, left, keep)
        _set(root, bid, pr=n, merged=True, open_issues=left, jira_failed=jira, **items)
        if b.get("version"):  # patch tag at ship; a failed tag never changes the exit
            import release_tag
            sha = _run(["gh", "pr", "view", str(n), "-R", ctx["repo"], "--json", "mergeCommit", "-q", ".mergeCommit.oid"], root)[1].strip()
            if re.fullmatch(r"[0-9a-f]{7,40}", sha):
                ctx.setdefault("pre", []).append(release_tag.tag(root, b["version"], sha))
            else:
                ctx.setdefault("pre", []).append(f"tag v{b['version']} skipped: no merge commit")
        ship_lock.release(ctx["lock"], bid)
        if ctx.get("main"):
            import backlog_run
            import backlog_state as bs
            lines = backlog_run._shipped(bs.path(root), Path(sd), root, {**b, "pr": n, "open_issues": left, "jira_failed": jira, "cleaned": True, **items}, wt)
            return _out(0, "\n".join(ctx["pre"] + lines))  # _shipped prints jira_failed (#1369)
        return _out(0, "\n".join(ctx.get("pre", []) + [f"{bid} shipped PR #{n} {b.get('version') or '-'} summary={s}"] + [f"OPEN {bs.ref(i)}" for i in left] + jira))
    if ctx.get("main") and rc == 3:
        return _give_up(ctx, 6, f"RED: {_tail(out)}")
    if rc == 3:
        reopen = " (reopen the run first: sl orchestrator set ai --plan .superlite)" if archived else ""
        return _out(6, f"RED: {_tail(out)}; lock held: fix with fixers{reopen}, commit, run merge again")
    if rc == 4:
        runs = (b.get("ship_runs") or 0) + 1
        again = "merge --from-main" if ctx.get("main") else "merge"
        waits, (text, stuck) = (b.get("ship_waits") or 0), _pr_wait(ctx)
        if stuck:  # a stuck check never finishes: neither a wait nor a run
            if ctx.get("main"):
                return _give_up(ctx, 3, f"BLOCKED: {stuck}")
            _set(root, bid, state="parked", reason=f"BLOCKED: {stuck}", parked_at=_now_ms())
            ship_lock.release(ctx["lock"], bid)
            return _out(3, "\n".join(ctx.get("pre", []) + [f"BLOCKED: {stuck}; lock released, {bid} parked: main runs the rerun, then sl backlog ship {bid} merge --from-main"]))
        if text and waits < MAX_WAITS:  # a healthy slow PR is not a failed run
            _set(root, bid, ship_waits=waits + 1)
            return _out(0, "\n".join(ctx.get("pre", []) + [f"RERUN: sl backlog ship {bid} {again} ({text}; healthy wait {waits + 1} of {MAX_WAITS}, not counted)"]))
        if runs < MAX_RUNS:
            _set(root, bid, ship_runs=runs)
            return _out(0, "\n".join(ctx.get("pre", []) + [f"RERUN: sl backlog ship {bid} {again} (run {runs} of {MAX_RUNS})"]))
        _set(root, bid, ship_runs=runs, state="parked", reason=f"{label} timed out {MAX_RUNS} times", parked_at=_now_ms())
        ship_lock.release(ctx["lock"], bid)
        return _out(3, "\n".join(ctx.get("pre", []) + [f"BLOCKED: {label} timed out {MAX_RUNS} times; lock released"]))
    if ctx.get("main"):
        return _give_up(ctx, 3, f"BLOCKED: {label} failed ({_tail(out)})")
    return _out(3, "\n".join(ctx.get("pre", []) + [f"BLOCKED: {label} failed ({_tail(out)}); lock held"]))


def _release(a: argparse.Namespace, ctx: dict[str, Any]) -> int:
    import ship_lock
    bid = ctx["batch"]["id"]
    held = ship_lock.release(ctx["lock"], bid)
    _set(ctx["root"], bid, sync_before_tree=None)
    text = f"{bid} lock released" if held else f"{bid} lock not held"
    if a.park:
        _set(ctx["root"], bid, state="parked", reason=a.park, parked_at=_now_ms())
        text += ", parked"
    return _out(0, text)


def _done(a: argparse.Namespace, root: Path, data: dict[str, Any], b: dict[str, Any]) -> int:
    import backlog_brief
    import backlog_run
    import backlog_state as bs
    import ship_lock
    bid, n = b["id"], a.pr
    if os.environ.get("SUPERLITE_FLEET_WORKER"):
        return _out(2, f"refused: sl backlog ship {bid} done runs only in the main session")
    if not n or n < 1:
        return _out(2, "refused: done needs --pr N")
    if b.get("state") not in ("planned", "running", "needs_decision", "parked"):
        return _out(2, f"refused: {bid} is {b.get('state')}, not planned, running or parked")
    repo = data.get("repo")
    wt = b.get("worktree") if b.get("worktree") and Path(b["worktree"]).is_dir() else None
    if not repo:
        return _out(2, f"refused: {bid} has no repo recorded")
    rc, out = _run(["gh", "pr", "view", str(n), "-R", repo, "--json", "state", "-q", ".state"], root)
    if rc != 0:
        return _out(3, f"BLOCKED: cannot read PR #{n} ({_tail(out)})")
    if out.strip() != "MERGED":
        return _out(2, f"refused: PR #{n} is {out.strip() or 'unknown'}, not merged")
    rc, oid = _run(["gh", "pr", "view", str(n), "-R", repo, "--json", "headRefOid", "-q", ".headRefOid"], root)
    head = oid.strip() if rc == 0 else ""  # empty: cleanup keeps the branch unless git calls it merged
    v = a.version or b.get("version") or _current_version(wt or root)
    try:
        notes = (Path(wt) / ".superlite" / "notes.md").read_text(encoding="utf-8") if wt else ""
    except (OSError, ValueError):
        notes = ""
    s = root / ".superlite" / "backlog" / f"{bid}.md"
    s.parent.mkdir(parents=True, exist_ok=True)
    items = _keep_notes(root / ".superlite", bid, notes)
    s.write_text(backlog_brief.summary({**b, "pr": n, "version": v}, notes), encoding="utf-8")
    keep = kept_open("", b.get("issues", []), items)
    jira = close_jira(repo, b.get("issues", []), n, {**b, "version": v}, root, keep)
    left = open_issues(repo, b.get("issues", []), root)
    jira = jira_report(jira, left, keep)
    _set(root, bid, pr=n, version=v, merged=True, open_issues=left, jira_failed=jira, **items)
    try:
        ship_lock.release(ship_lock.lock_path(repo), bid)
    except (OSError, ValueError):
        pass
    lines = backlog_run._shipped(bs.path(root), root / ".superlite", root, {**b, "pr": n, "version": v, "open_issues": left, "jira_failed": [], **items}, wt, push=False, head=head or None)
    return _out(0, "\n".join(lines + jira))


def _notes(root: Path, b: dict[str, Any]) -> int:
    """Print the full reason, no-change text and notes of a batch (read-only, any session)."""
    lines = [f"reason: {CTRL_KEEP.sub('', str(b['reason']))}"] if b.get("reason") else []
    if b.get("no_change"):
        lines.append(f"no-change: {CTRL_KEEP.sub('', str(b['no_change']))}")
    text = ""
    for f in (root / ".superlite" / "backlog" / f"{b['id']}.notes.md", *([Path(b["worktree"]) / ".superlite" / "notes.md"] if b.get("worktree") else [])):
        try:
            if f.is_file():
                text = f.read_text(encoding="utf-8"); break
        except (OSError, ValueError):
            continue
    return _out(0, "\n".join(lines + [CTRL_KEEP.sub("", text).rstrip("\n") or "no notes"]))


def _add_notes(a: argparse.Namespace, root: Path, data: dict[str, Any], b: dict[str, Any]) -> int:
    """notes --add: the batch's lead appends note lines after its merge, before the wait line is out (#1282)."""
    import backlog_state as bs
    bid = b["id"]
    if os.environ.get("SUPERLITE_FLEET_ROLE") != "lead" or os.environ.get("SUPERLITE_FLEET_WORKER") != b.get("lead"):
        return _out(2, f"refused: sl backlog ship {bid} notes --add runs only in its lead {b.get('lead')}")
    lines = [_item(t) for t in a.add]
    if not all(lines):
        return _out(2, "refused: --add needs text")
    if any(KIND.match(x) for x in lines):
        return _out(2, "refused: a Kind: design line acts only before the merge; nothing written")
    if b.get("state") == "shipped":
        return _out(2, f"refused: {bid} is shipped and its wait line is out; nothing written")
    if not b.get("merged"):
        return _out(2, f"refused: {bid} is not merged yet: write the line into .superlite/notes.md; merge reads it")
    sd = root / ".superlite" / "backlog"
    f = sd / f"{bid}.notes.md"
    text = f.read_text(encoding="utf-8") if f.is_file() else ""
    if text and not text.endswith("\n"):
        text += "\n"
    text += "".join(x + "\n" for x in lines)
    sd.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")
    new = {"followups": [], "undone": [], "unverified": [], "scope": [], "late": []}
    for line in lines:
        it = note_items(line)
        for k in ("followups", "undone", "unverified", "scope"):
            new[k].extend(it[k])
        if not (it["followups"] or it["undone"] or it["unverified"]):
            new["late"].append(line)

    def mark(d: dict[str, Any]) -> dict[str, Any]:
        x = bs.batch(d, bid)
        for k, v in new.items():
            x[k] = list(x.get(k) or []) + v
        return x
    rec = bs.update(bs.path(root), mark)
    import backlog_brief
    (sd / f"{bid}.md").write_text(backlog_brief.summary(rec, text), encoding="utf-8")
    return _out(0, "\n".join(f"{bid} note added: {x}" for x in lines))


def _env_lost(b: dict[str, Any]) -> bool:
    if os.environ.get("SUPERLITE_FLEET_ROLE") or os.environ.get("SUPERLITE_FLEET_WORKER"):
        return False
    if b.get("state") != "running" or not b.get("worktree"):
        return False
    wt, cwd = Path(b["worktree"]).resolve(), Path.cwd().resolve()
    return cwd == wt or wt in cwd.parents


def main(argv: list[str] | None = None) -> int:
    import backlog_state as bs
    import ship_lock
    p = argparse.ArgumentParser(prog="sl backlog ship")
    p.add_argument("batch"); p.add_argument("action", choices=["lock", "bump", "merge", "release", "done", "notes"])
    p.add_argument("--wait", type=int, nargs="?", const=-1, default=500); p.add_argument("--version"); p.add_argument("--title")
    p.add_argument("--body-file"); p.add_argument("--park"); p.add_argument("--plan"); p.add_argument("--pr", type=int)
    p.add_argument("--from-main", action="store_true"); p.add_argument("--add", action="append")
    a = p.parse_args(argv)
    root = Path(_root())
    data = bs.load(bs.path(root))
    try:
        b = bs.batch(data, a.batch)
    except KeyError:
        return _out(2, f"refused: unknown batch {a.batch}")
    if a.add and a.action != "notes":
        return _out(2, "refused: --add goes only with notes")
    if a.action in ("lock", "bump", "merge"):  # no ship tool: stop before any lock, fetch, sync, bump or worktree step
        import ship_tool
        if not ship_tool.name():
            return _out(3, f"BLOCKED: {ship_tool.missing('ship')}")
    if a.from_main:
        if a.action != "merge":
            return _out(2, "refused: --from-main goes only with merge")
        return _from_main(a, root, data, b)
    if a.action == "notes":
        return _add_notes(a, root, data, b) if a.add else _notes(root, b)
    if a.action == "done":
        return _done(a, root, data, b)
    if os.environ.get("SUPERLITE_FLEET_ROLE") != "lead" or os.environ.get("SUPERLITE_FLEET_WORKER") != b.get("lead"):
        if _env_lost(b):
            if data.get("repo"):
                try:
                    ship_lock.release(ship_lock.lock_path(data["repo"]), a.batch)
                except (OSError, ValueError):
                    pass
            _set(root, a.batch, state="parked", reason=f"lead {b.get('lead')} lost its fleet env (resumed after a crash)", parked_at=_now_ms())
            return _out(2, "refused: this session has no fleet environment (SUPERLITE_FLEET_ROLE and SUPERLITE_FLEET_WORKER unset), as a lead "
                           f"resumed after a crash has none, so it cannot ship as lead {b.get('lead')}; {a.batch} is parked: end your turn with "
                           f"Status: BLOCKED fleet env lost, then main runs sl backlog start {a.batch}")
        return _out(2, f"refused: sl backlog ship {a.batch} runs only in its lead {b.get('lead')}")
    if not data.get("approved_ship"):
        return _out(2, "refused: no ship approval recorded (sl backlog decide)")
    if b.get("state") != "running":
        return _out(2, f"refused: {a.batch} is {b.get('state')}, not running")
    if not data.get("repo") or not b.get("worktree"):
        return _out(2, f"refused: {a.batch} has no repo or worktree recorded")
    lock = ship_lock.lock_path(data["repo"])
    ctx = {"root": root, "sd": root / ".superlite", "batch": b, "wt": Path(b["worktree"]), "lock": lock, "repo": data["repo"], "pre": []}
    if a.action in ("bump", "merge"):
        h = ship_lock.holder(lock)
        if not h or h.get("batch") != a.batch:
            return _out(2, f"refused: {a.batch} does not hold the ship lock (run lock first)")
    return {"lock": _lock, "bump": _bump, "merge": _merge, "release": _release}[a.action](a, ctx)


if __name__ == "__main__":
    sys.exit(main())
