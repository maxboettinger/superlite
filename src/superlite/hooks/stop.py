"""Turn ends and session edges: the final-review check and the feedback reminder (Stop), the compaction instructions
(PreCompact), the session's end line (SessionEnd), a fleet worker's permission answer (PermissionRequest) and the
researcher's read-only allowlist (PreToolUse).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from superlite.hooks import state
from superlite.hooks.base import python_set_broken, S, SL_REL, Ctx, hook_root, call, emit, env, first_line, read, strip_nl, tel_value

_ACTIVE = '"stop_hook_active"' + S + "*:" + S + "*true"
_BAD_REF = re.compile(r"\.\.|@\{| |~|\^|:|\?|\*|\[|\\|^/|/$|//|\.$|^\.|/\.|\.lock$|\.lock/|[\x00-\x1f\x7f]")


def _git(cwd: str, *args: str) -> tuple[int, str]:
    try:
        r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, errors="replace")
    except OSError:
        return 1, ""
    return r.returncode, r.stdout


def _branch_from_files(top: str) -> tuple[str, str, bool]:
    """(branch, default branch, detached) read from git's own files; "" where git must answer."""
    branch = default = ""
    com, gitdir = state.common(top)
    if not gitdir or os.path.islink(gitdir + "/HEAD"):
        return "", "", False
    line = first_line(gitdir + "/HEAD")
    if line == "ref: refs/heads/.invalid":
        pass
    elif line.startswith("ref: refs/heads/") and len(line) > len("ref: refs/heads/"):
        branch = line[len("ref: refs/heads/"):]
        branch = "" if _BAD_REF.search(branch) else branch
    elif re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", line):
        return "", "", True
    if branch and com:
        ref = f"{com}/refs/heads/{branch}"
        if os.path.islink(ref) or first_line(ref).startswith("ref: "):
            branch = ""
    if branch and com and not os.path.islink(f"{com}/refs/remotes/origin/HEAD"):
        line = first_line(f"{com}/refs/remotes/origin/HEAD")
        if line.startswith("ref: refs/remotes/origin/") and len(line) > len("ref: refs/remotes/origin/"):
            default = line[len("ref: refs/remotes/origin/"):]
            default = "" if _BAD_REF.search(default) else default
        if default:
            ref = f"{com}/refs/remotes/origin/{default}"
            if os.path.islink(ref) or first_line(ref).startswith("ref: "):
                default = ""
    return branch, default, False


def _verdict(path: str, bms: int, branch: str | None = None) -> bool:
    if not os.path.isfile(path):
        return False
    bq = bc = ""
    if branch is not None:
        b = branch.replace("\\", "\\\\").replace('"', '\\"')
        bc, bq = f'"branch":"{b}"', f'"branch": "{b}"'
    for line in read(path).splitlines():
        if '"ev":"stop"' not in line and '"ev": "stop"' not in line:
            continue
        if not any(f'"type":{sp}"{t}"' in line for sp in ("", " ") for t in ("superlite:final-reviewer", "fleet:superlite:final-reviewer")):
            continue
        if ('"type":"fleet:' in line or '"type": "fleet:' in line) and not re.search('"last"' + S + "*:" + S + r'*"(?:[^"\\]|\\.)*Verdict:', line):
            continue
        if branch is not None and bq not in line and bc not in line:
            continue
        m = re.search('"t"' + S + "*:" + S + "*([0-9]+)", line)
        if m and int(m.group(1)) > bms:
            return True
    return False


def final_review_check(ctx: Ctx) -> None:
    """final-review-check: once per branch, block the stop of a sizeable branch with no final-reviewer verdict."""
    if env("SUPERLITE_FINAL_REVIEW") == "off" or ctx.has(_ACTIVE):
        ctx.exit(0)
    if state.harness() == "t3-child":
        ctx.exit(0)
    proj = state.launch(ctx.raw)
    st = state.resolve(ctx.raw)
    if st is None or not os.path.isdir(proj):
        ctx.exit(0)
    here = os.path.realpath(proj)
    branch = default = ""
    if not any(k in os.environ for k in ("GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE")) and (t := state.top(here)):
        branch, default, detached = _branch_from_files(t)
        if detached:
            ctx.exit(0)
    if not branch:
        if _git(here, "rev-parse", "--is-inside-work-tree")[1].strip() != "true":
            ctx.exit(0)
        branch = _git(here, "symbolic-ref", "--short", "-q", "HEAD")[1].strip()
        if not branch:
            ctx.exit(0)
        default = ""
    if default and branch == default:
        ctx.exit(0)
    sd = st.sd
    if not sd:
        ctx.exit(0)
    warned = f"{sd}/final-review-warned"
    if os.path.isfile(warned) and branch in [ln.rstrip("\r") for ln in read(warned).split("\n")]:
        ctx.exit(0)
    if not default:
        default = _git(here, "symbolic-ref", "-q", "refs/remotes/origin/HEAD")[1].strip().removeprefix("refs/remotes/origin/")
        if not default:
            if _git(here, "rev-parse", "--verify", "-q", "refs/heads/main")[0] == 0:
                default = "main"
            elif _git(here, "rev-parse", "--verify", "-q", "refs/heads/master")[0] == 0:
                default = "master"
            else:
                ctx.exit(0)
        if branch == default:
            ctx.exit(0)
    local, origin = f"refs/heads/{default}", f"refs/remotes/origin/{default}"
    rc, base = _git(here, "merge-base", "--all", "HEAD", local, origin)
    base = strip_nl(base)
    if rc == 0:
        if "\n" in base:
            rc, base = _git(here, "merge-base", "HEAD", origin)
            base = strip_nl(base)
            if rc != 0:
                ctx.exit(0)
    else:
        rc, refs = _git(here, "for-each-ref", "--format=%(refname)", local, origin)
        if rc != 0:
            ctx.exit(0)
        names = strip_nl(refs).split("\n")
        e = origin if origin in names else ""
        if local in names:
            if e:
                ctx.exit(0)
            e = local
        if not e:
            ctx.exit(0)
        rc, base = _git(here, "merge-base", "HEAD", e)
        base = strip_nl(base)
        if rc != 0:
            ctx.exit(0)
    if not base:
        ctx.exit(0)
    files = lines = 0
    for row in _git(here, "diff", "--numstat", base, "--", ".", ":(exclude)docs", ":(exclude).superlite")[1].split("\n"):
        parts = row.split("\t", 2)
        if len(parts) < 3 or not parts[2]:
            continue
        files += 1
        lines += sum(int(x) for x in parts[:2] if x.isdigit())
    if files < 5 and lines < 150:
        for p in _git(here, "ls-files", "--others", "--exclude-standard", "--", ".", ":(exclude)docs", ":(exclude).superlite")[1].split("\n"):
            full = os.path.join(here, p)
            if not p or not os.path.isfile(full):
                continue
            files += 1
            try:
                with open(full, "rb") as f:
                    data = f.read(1048577)
                if len(data) <= 1048576:
                    lines += data.count(b"\n")
            except OSError:
                pass
            if files >= 5 or lines >= 150:
                break
    if files < 5 and lines < 150:
        ctx.exit(0)
    bt = _git(here, "log", "-1", "--format=%ct", base)[1].strip()
    if bt.isdigit():
        bms = int(bt) * 1000
        if _verdict(f"{sd}/metrics.jsonl", bms) or _verdict(f"{sd}/final-reviews.jsonl", bms, branch):
            ctx.exit(0)
        remote = f"{sd}/remote"
        for wid in sorted(os.listdir(remote)) if os.path.isdir(remote) else []:
            if _verdict(f"{remote}/{wid}/metrics.jsonl", bms):
                ctx.exit(0)
    if not os.path.isdir(sd):
        try:
            os.makedirs(sd, exist_ok=True)
        except OSError:
            ctx.exit(0)
        if sd == proj + "/.superlite":
            state.exclude(proj)
    try:
        with open(warned, "a", encoding="utf-8") as f:
            f.write(branch + "\n")
    except OSError:
        ctx.exit(0)
    ctx.sd = sd
    ctx.gate("final-review-check", "warn", "final-review-missing", "", branch)
    b = branch.replace("\\", "\\\\").replace('"', '\\"')
    ctx.say('{"decision":"block","reason":"Branch %s changes %d files, %d lines with no final review. Run superlite:final-reviewer on a '
            'packet, or state why not, then stop again. Shown once per branch."}' % (b, files, lines))


SAMPLE = 10  # one session in SAMPLE gets the general reminder once, with no event in its transcript (#1951)
OPEN_CAP = 200  # calls whose result the scan has not seen yet, kept in the marker between stops
_INTERRUPTED = "[Tool call interrupted"
_DECLINED = "The user doesn't want to"  # a rejected call ("... to proceed with this tool use") or one stopped with Esc ("... to take this action right now")
_TS = re.compile(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(\.\d+)?(Z|[+-]\d\d:?\d\d)?", re.I)


def utc_seconds(text: object) -> float | None:
    """An ISO 8601 date (`2026-12-11T10:00:01.234Z`, `2026-12-11T11:00:01+01:00`; no zone means UTC) as epoch seconds; None when unreadable."""
    m = _TS.fullmatch(str(text or "").strip())
    if not m:
        return None
    try:
        d = datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    zone = (m.group(3) or "Z").upper()
    try:
        if zone != "Z":
            sign, hours, minutes = -1 if zone[0] == "-" else 1, int(zone[1:3]), int(zone[-2:])
            if hours > 23 or minutes > 59:
                return None
            d -= sign * timedelta(hours=hours, minutes=minutes)
        return d.timestamp() + (float(m.group(2)) if m.group(2) else 0.0)
    except (OverflowError, ValueError):  # a zone that moves the date past year 1 or 9999
        return None


def _result_text(content: object) -> str:
    if isinstance(content, list):
        return " ".join(str(b.get("text", "")) for b in content if isinstance(b, dict))
    return str(content or "")


def fresh_scan(path: str = "", ident: str = "") -> dict[str, Any]:
    return {"path": path, "file": ident, "offset": 0, "prev": "", "prev_id": "", "prev_err": False, "open": {}}


def _usable(scan: dict[str, Any] | None, path: str, ident: str, size: int) -> bool:
    """A kept scan fits this transcript: same path, same file (device, inode and first line) and an offset inside it."""
    return bool(isinstance(scan, dict) and scan.get("path") == path and scan.get("file") == ident and isinstance(scan.get("offset"), int)
            and 0 <= scan["offset"] <= size and isinstance(scan.get("prev"), str) and isinstance(scan.get("prev_id"), str)
            and isinstance(scan.get("prev_err"), bool) and isinstance(scan.get("open"), dict))


def tool_events(path: str, scan: dict[str, Any] | None = None) -> tuple[list[tuple[float, str]], dict[str, Any] | None]:
    """(epoch seconds, tool) per tool error, refusal and retry in the transcript lines past `scan`'s offset, oldest first,
    and the scan state to resume from; ([], scan) unchanged when the transcript cannot be read. A retry is a call with the same tool
    and input as the call right before it, which failed: a fix in between (a failed test, an Edit, the test again) is no
    retry. A declined or interrupted call never counts; a Bash command's own non-zero exit (`Exit code N`) counts only
    when it is retried. A transcript that is new, replaced (another device, inode or first line) or shorter than the
    offset is read from its start."""
    out: list[tuple[float, str]] = []
    try:
        with open(path, "rb") as f:
            info = os.fstat(f.fileno())
            head = f.read(65536).split(b"\n", 1)[0]
            ident = f"{info.st_dev}:{info.st_ino}:{hashlib.sha256(head).hexdigest()[:16]}"  # a replaced or rewritten transcript starts over
            st = dict(scan) if scan is not None and _usable(scan, path, ident, info.st_size) else fresh_scan(path, ident)
            f.seek(st["offset"])
            data = f.read()
    except (OSError, ValueError):
        return [], scan
    cut = data.rfind(b"\n") + 1  # a half-written last line waits for the next stop
    st["offset"] += cut
    calls: dict[str, list[str]] = dict(st.get("open") or {})
    for line in data[:cut].decode("utf-8", "replace").splitlines():
        if '"tool_use"' not in line and '"tool_result"' not in line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        msg = rec.get("message") if isinstance(rec, dict) else None
        content = msg.get("content") if isinstance(msg, dict) else None
        if not isinstance(content, list):
            continue
        ts = utc_seconds(rec.get("timestamp"))
        when = ts if ts is not None else float("inf")  # no date: no feedback entry can cover it
        for b in content:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use":
                name = str(b.get("name") or "")
                key = hashlib.sha256(json.dumps([name, b.get("input")], sort_keys=True).encode("utf-8")).hexdigest()[:16]  # the marker keeps keys, not inputs
                if st["prev_err"] and key == st["prev"]:
                    out.append((when, name))
                cid = str(b.get("id"))
                st.update(prev=key, prev_id=cid, prev_err=False)
                calls[cid] = [name, key]
            elif b.get("type") == "tool_result":
                cid = str(b.get("tool_use_id"))
                name = (calls.pop(cid, None) or ["", ""])[0]
                if b.get("is_error") is not True:
                    continue
                text = _result_text(b.get("content"))
                if text.startswith(_INTERRUPTED) or text.startswith(_DECLINED):
                    continue
                if cid == st["prev_id"]:
                    st["prev_err"] = True
                if not (name == "Bash" and text.startswith("Exit code ")):
                    out.append((when, name))
    st["open"] = dict(list(calls.items())[-OPEN_CAP:])
    return out, st


def last_logged(sid: str) -> float | None:
    """Epoch seconds of this session's newest `sl feedback add` entry in the inbox, None when it has none."""
    try:
        from superlite.feedback.cli import session_ids
        ids = session_ids(sid)
    except Exception:  # noqa: BLE001  the session's own id still matches
        ids = {sid}
    newest: float | None = None
    for line in read(f"{state.home()}/feedback.jsonl").splitlines():
        if not any(i in line for i in ids):
            continue
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if isinstance(e, dict) and isinstance(e.get("session"), str) and e["session"] in ids and e.get("kind") != "auto":
            when = utc_seconds(e.get("date"))
            if when is not None and (newest is None or when > newest):
                newest = when
    return newest


def sampled(sid: str) -> bool:
    return int(hashlib.sha256(sid.encode("utf-8")).hexdigest()[:8], 16) % SAMPLE == 0


def _load_marker(path: str) -> dict[str, Any]:
    """The marker's state: the transcript scan to resume and whether this session had its reminder. An older marker
    (an empty or a date line) means the session was reminded."""
    if not os.path.isfile(path):
        return {"reminded": False, "scan": None}
    try:
        got = json.loads(read(path))
    except ValueError:
        got = None
    if not isinstance(got, dict) or not isinstance(got.get("scan"), dict):
        return {"reminded": True, "scan": None}
    return {"reminded": bool(got.get("reminded")), "scan": got["scan"]}


def feedback_reminder(ctx: Ctx) -> None:
    """feedback-reminder: block a stop when the transcript holds a tool error, refusal or retry that no `sl feedback add`
    of this session logged after it, once per such event; a sampled session gets the general reminder once (#1951).
    The marker keeps the scan's byte offset, so each stop reads only the transcript lines added since the last one."""
    if env("CLAUDE_CODE_ENTRYPOINT").startswith("sdk-") or ctx.has(_ACTIVE):
        ctx.exit(0)
    if state.harness() in ("fleet-worker", "fleet-lead", "t3-child"):
        ctx.exit(0)
    sid = ctx.sid()
    if not sid:
        ctx.exit(0)
    marker = f"{state.home()}/telemetry/sessions/{sid}.fbremind"
    old = _load_marker(marker)
    tr = ctx.jstr("transcript_path")
    events: list[tuple[float, str]] = []
    scan = old["scan"]
    try:  # a scan or inbox error never escapes the Stop hook: the stop goes through
        if tr:
            events, scan = tool_events(tr, scan)
        if events:
            floor = last_logged(sid)
            events = [e for e in events if floor is None or e[0] >= floor + 1]  # inbox dates have whole seconds
    except Exception:  # noqa: BLE001
        ctx.exit(0)
    sample = not events and not old["reminded"] and sampled(sid)
    new = {"reminded": old["reminded"] or bool(events) or sample, "scan": scan}
    if new != old:
        try:
            os.makedirs(os.path.dirname(marker), exist_ok=True)
            tmp = f"{marker}.{os.getpid()}.tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(json.dumps(new) + "\n")
            os.replace(tmp, marker)
        except OSError:
            ctx.exit(0)  # no marker, no reminder: it would repeat at every stop
    if not events and not sample:
        ctx.exit(0)
    s = hook_root() + SL_REL
    tail = (f"File each problem now: {s} feedback add [--target NAME] \"<what, where, expected>\"; it reaches GitHub at once. "
            "Nothing to report: end your turn.")
    if events:
        tools = ", ".join(list(dict.fromkeys(n or "a tool" for _, n in events))[:5])
        reason = (f"superlite: {len(events)} tool error(s), refusal(s) or retried call(s) this session ({tools}) have no sl feedback add "
                  f"entry. Did superlite, or a tool that {s} feedback targets lists, cause one? " + tail)
    else:
        reason = (f"superlite: did a tool fail or confuse you this session (superlite, or one that {s} feedback targets lists)? " + tail)
    ctx.say(json.dumps({"decision": "block", "reason": reason}, separators=(",", ":")))


def pre_compact(ctx: Ctx) -> None:
    """pre-compact: the summary instructions for a session that runs superlite."""
    if env("SUPERLITE_NO_AUTOCOMPACT") == "1" or (env("SUPERLITE_FLEET_WORKER") and env("SUPERLITE_FLEET_ROLE") != "lead"):
        ctx.exit(0)
    if state.harness() == "t3-child":
        ctx.exit(0)
    st = state.resolve(ctx.raw)
    if st is None or not (state.has_run(st.sd) or os.path.isfile(f"{st.sd}/worktree.json")):
        ctx.exit(0)
    if python_set_broken():
        ctx.exit(0)
    from superlite.reporting import compact_text
    rc, out, _ = call(compact_text.main, ["instructions"])
    text = strip_nl(out)
    if rc == 0 and text:
        ctx.say(text)


def session_end(ctx: Ctx) -> None:
    """session-end: the `session_end` line, the session's marker files gone, a pending feedback retry started."""
    sid = ctx.sid()
    m = re.search('"reason"' + S + "*:" + S + r'*"([^"\\]*)"', ctx.raw)
    reason = m.group(1) if m else ""
    c = re.search('"cwd"' + S + "*:" + S + r'*"([^"\\]+)"', ctx.raw)
    base = f"{state.home()}/telemetry/sessions/{sid}" if sid else ""
    dur: int | None = None
    if base and os.path.isfile(base + ".start"):
        t0 = first_line(base + ".start")
        if t0.isdigit() and int(time.time()) - int(t0) >= 0:
            dur = int(time.time()) - int(t0)
    emit("session_end", ctx.raw, cwd=c.group(1) if c else "", session=sid, reason=tel_value(reason), duration_s=dur)
    for ext in ("start", "mode", "fbremind") if base else ():
        try:
            os.unlink(f"{base}.{ext}")
        except OSError:
            pass
    if not env("SUPERLITE_FLEET_WORKER") and os.path.exists(f"{state.home()}/feedback-pending"):
        try:
            subprocess.Popen(["bash", hook_root() + SL_REL, "feedback", "retry", "--quiet"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            pass


DENY = ('{"hookSpecificOutput":{"hookEventName":"PermissionRequest","decision":{"behavior":"deny","message":"No human watches this '
        "pane: permission dialogs are answered no. Do not retry: a lead writes .superlite/question.json and ends with Status: "
        'NEEDS_DECISION; any other worker ends with Status: BLOCKED and the command it needed."}}}')


def deny_worker_permission(ctx: Ctx) -> None:
    """deny-worker-permission: in a fleet pane every permission dialog is answered no (hooks/dispatch answers it in bash)."""
    if not env("SUPERLITE_FLEET_WORKER"):
        ctx.exit(0)
    t = ctx.search('"tool_name"' + S + "*:" + S + '*"([A-Za-z]+)"')
    ctx.gate("deny-worker-permission", "deny", "worker-permission", t.group(1) if t else "", "")
    ctx.say(DENY)


FAILED = ("Blocked: the researcher call could not be checked (hooks/researcher-bash, #1538): {tool}.\n"
          "The check helper failed or Python 3.10+ is missing, so the call is refused (fail closed).\n"
          "A refused call is an answer: say what you could not do and never retry it another way.")
NOTEBOOK = ("Blocked: NotebookEdit is refused for the researcher outside a fleet research worker (hooks/researcher-bash, #1252): {tool}.\n"
            "Only NotebookEdit is refused: the researcher may still write its brief's `Output:` file and use WebSearch and WebFetch.\n"
            "A refused call is an answer: say what you could not do and never retry it another way.")


def researcher_bash(ctx: Ctx) -> None:
    """researcher-bash: the in-process researcher's Bash, Write, Edit and NotebookEdit calls held to its allowlist; fails closed."""
    if not ctx.has('"agent_type"' + S + "*:" + S + '*"superlite:researcher"'):
        ctx.exit(0)
    t = ctx.search('"tool_name"' + S + "*:" + S + '*"([A-Za-z_]+)"')
    tool = t.group(1) if t else "Bash"
    fleet = env("SUPERLITE_FLEET_ROLE") == "research"
    if tool == "NotebookEdit":
        if fleet:
            ctx.exit(0)
        msg = NOTEBOOK.format(tool=tool) + "\n"
    elif tool in ("Write", "Edit", "Bash"):
        if fleet and tool != "Bash":
            ctx.exit(0)
        try:
            from superlite.fleet import roles
            rc, msg = roles.research_hook(ctx.raw)
        except Exception:  # noqa: BLE001  a failed check refuses the call
            rc, msg = 1, ""
        if rc == 0:
            ctx.exit(0)
        if rc != 2 or not msg.startswith("Blocked: the researcher "):
            msg = FAILED.format(tool=tool)
    else:
        ctx.exit(0)
    msg = msg.rstrip("\n")
    reason = msg.split("\n", 1)[0]
    reason = reason.split("): ", 1)[1] if "): " in reason else reason
    ctx.gate("researcher-bash", "block", "research-bash" if tool == "Bash" else "research-tools", tool, reason.removesuffix("."))
    ctx.warn(msg)
    ctx.exit(2)
