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
_INTERRUPTED = "[Tool call interrupted"
_REJECTED = "The user doesn't want to proceed"


def _result_text(content: object) -> str:
    if isinstance(content, list):
        return " ".join(str(b.get("text", "")) for b in content if isinstance(b, dict))
    return str(content or "")


def tool_events(path: str) -> list[tuple[str, str]]:
    """(timestamp, tool) per tool error, refusal and retry in a transcript, oldest first; [] when it cannot be read.
    A retry is a call with the same tool and input as an earlier failed one. A user's rejection and an interrupted call
    never count; a Bash command's own non-zero exit (`Exit code N`) counts only when the same command is retried."""
    out: list[tuple[str, str]] = []
    calls: dict[str, tuple[str, str]] = {}
    failed: set[str] = set()
    try:
        f = open(path, encoding="utf-8", errors="replace")
    except (OSError, ValueError):
        return []
    with f:
        for line in f:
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
            ts = str(rec.get("timestamp") or "")[:19]
            for b in content:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "tool_use":
                    name = str(b.get("name") or "")
                    key = json.dumps([name, b.get("input")], sort_keys=True)
                    if key in failed:
                        out.append((ts, name))
                    calls[str(b.get("id"))] = (name, key)
                elif b.get("type") == "tool_result" and b.get("is_error") is True:
                    text = _result_text(b.get("content"))
                    if text.startswith(_INTERRUPTED) or _REJECTED in text:
                        continue
                    name, key = calls.get(str(b.get("tool_use_id")), ("", ""))
                    if key:
                        failed.add(key)
                    if not (name == "Bash" and text.startswith("Exit code ")):
                        out.append((ts, name))
    return out


def last_logged(sid: str) -> str:
    """The date of this session's newest `sl feedback add` entry in the inbox (YYYY-MM-DDTHH:MM:SS), "" when none."""
    try:
        from superlite.feedback.cli import session_ids
        ids = session_ids(sid)
    except Exception:  # noqa: BLE001  the session's own id still matches
        ids = {sid}
    newest = ""
    for line in read(f"{state.home()}/feedback.jsonl").splitlines():
        if not any(i in line for i in ids):
            continue
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if isinstance(e, dict) and isinstance(e.get("session"), str) and e["session"] in ids and e.get("kind") != "auto":
            newest = max(newest, str(e.get("date") or "")[:19])
    return newest


def sampled(sid: str) -> bool:
    return int(hashlib.sha256(sid.encode("utf-8")).hexdigest()[:8], 16) % SAMPLE == 0


def feedback_reminder(ctx: Ctx) -> None:
    """feedback-reminder: block a stop when the transcript holds a tool error, refusal or retry that no `sl feedback add`
    of this session logged after it, once per such event; a sampled session gets the general reminder once (#1951)."""
    if env("CLAUDE_CODE_ENTRYPOINT").startswith("sdk-") or ctx.has(_ACTIVE):
        ctx.exit(0)
    if state.harness() in ("fleet-worker", "fleet-lead", "t3-child"):
        ctx.exit(0)
    sid = ctx.sid()
    if not sid:
        ctx.exit(0)
    marker = f"{state.home()}/telemetry/sessions/{sid}.fbremind"  # holds the newest event already reminded of
    seen = first_line(marker) if os.path.isfile(marker) else ""
    tr = ctx.jstr("transcript_path")
    events = tool_events(tr) if tr else []
    if events:
        floor = max(seen, last_logged(sid))
        events = [e for e in events if e[0] > floor]
    if not events and (os.path.exists(marker) or not sampled(sid)):
        ctx.exit(0)
    try:
        os.makedirs(os.path.dirname(marker), exist_ok=True)
        with open(marker, "w", encoding="utf-8") as f:
            f.write(max(e[0] for e in events) + "\n" if events else "\n")
    except OSError:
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
