#!/usr/bin/env python3
"""Backlog state (phase 3): `<main root>/.superlite/backlog.json`, locked read-modify-write, questions, status lines.

An `outside[]` entry with a non-empty string `reason` is a left-out issue (the plan did not take it): it never becomes an
Admit question and `status_lines` prints it grouped by reason. An entry without one is an outside-author issue.
A parked batch's unanswered plan questions are open questions like a planned batch's (#1073).
`status_lines` collapses the shipped batches of earlier plan rounds into one `earlier rounds: N shipped` line; `status --all` lists them (#406).
A running batch's row names a lead that wrote question.json or stopped; the stop check needs the fleet folder `sd` (#1308)."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar

import backlog_checks
import jsonfile
import ship_tool
import usage_limits
import backlog_brief  # imported here, so a test's stub of lead_brief in sys.modules leaves cut_note real

SHIP_Q = ("Approve that every batch lead ships its own batch (rebase, version bump, " + (ship_tool.name() or "the ship tool") + " ship into the default "
          "branch) under the ship lock?")
SHIP_OK, SHIP_NO = "Approve shipping", "Not yet"
SHIP_MAIN = ("ship: main cannot rule the ship approval; ask the user, or record an approval the user's prompt gave with "
             "sl backlog decide --approve-ship --source prompt")
ACTIVE = ("running", "needs_decision")

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

_T = TypeVar("_T")


def main_root(start: Path) -> Path:
    try:
        r = subprocess.run(["git", "-C", str(start), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                           capture_output=True, text=True, check=True)
    except (subprocess.CalledProcessError, OSError):
        raise RuntimeError("not in a git repository") from None
    return Path(r.stdout.strip()).parent.resolve()


def path(root: str | Path) -> Path:
    return Path(root) / ".superlite" / "backlog.json"


def default() -> dict[str, Any]:
    return {"version": 1, "repo": "", "approved_ship": None, "titles": {}, "outside": [], "admitted": [],
            "skipped": [], "batches": []}


def load(p: str | Path) -> dict[str, Any]:
    try:
        d = json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return default()
    return d if isinstance(d, dict) else default()


def update(p: str | Path, fn: Callable[[dict[str, Any]], _T]) -> _T:
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    with jsonfile.locked(p.with_name(p.name + ".lock")):
        d = load(p)
        before = {b.get("id"): b.get("state") for b in d.get("batches", []) if isinstance(b, dict)}
        res = fn(d)
        jsonfile.write_atomic(p, json.dumps(d, indent=2))
        _telemetry(p, d, before)
        return res


def _telemetry(p: Path, d: dict[str, Any], before: dict[str, Any]) -> None:  # one batch line per changed state; never raises
    try:
        import telemetry
        root = p.parent.parent
        for b in d.get("batches", []):
            if not isinstance(b, dict):
                continue
            bid, state = b.get("id"), b.get("state")
            if state == before.get(bid) or not state:
                continue
            leads = [x for x in b.get("leads") or [] if isinstance(x, dict)]
            model = leads[-1].get("model") if leads else None
            reason = None  # park and no-change reasons are agent prose: they stay in backlog.json
            telemetry.emit("batch", cwd=str(root), batch=bid, state=state, lead_model=model,
                           pr=b.get("pr"), reason=reason)
            end = ("done" if b.get("no_change") else "shipped") if state == "shipped" else "parked" if state == "parked" else None
            if end:
                telemetry.finish_deferred(telemetry.batch_key(root, bid), end, reason)
    except BaseException:
        pass


def batch(data: dict[str, Any], bid: str) -> dict[str, Any]:
    for b in data.get("batches", []):
        if b.get("id") == bid:
            return b
    raise KeyError(f"unknown batch {bid}")


def _qs(b: dict[str, Any]) -> list[dict[str, Any]]:
    return [q for dec in b.get("decisions", []) for q in dec.get("questions", [])]


def _unanswered(b: dict[str, Any]) -> list[dict[str, Any]]:
    return [q for q in _qs(b) if not b.get("answers", {}).get(q["question"])]


def _id_key(bid: str) -> tuple[int, str]:
    m = re.search(r"\d+", bid)
    return (int(m.group()) if m else 0, bid)


def _shipped(data: dict[str, Any], bid: str) -> bool:
    return any(b["id"] == bid and b["state"] == "shipped" for b in data["batches"])


def _clash(b: dict[str, Any], others: list[dict[str, Any]]) -> dict[str, Any] | None:
    for o in others:
        if backlog_checks.serial_files(b, o):
            return o
    return None


def resumable(data: dict[str, Any], b: dict[str, Any]) -> bool:
    """A parked batch whose `after` batches all shipped (#1365)."""
    after = b.get("after")
    return bool(b.get("state") == "parked" and bool(after) and all(_shipped(data, a) for a in after))


def _queued(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Planned and resumable batches, in id order."""
    qs = (b for b in data.get("batches", []) if b["state"] == "planned" or resumable(data, b))
    return sorted(qs, key=lambda b: _id_key(b["id"]))


def startable(data: dict[str, Any], cap: int = 2) -> list[str]:
    bs = data.get("batches", [])
    active = [b for b in bs if b["state"] in ACTIVE]
    room, chosen = cap - len(active), []
    out: list[str] = []
    for b in _queued(data):
        if len(out) >= room:
            break
        if not all(_shipped(data, d) for d in b.get("depends", [])) or _unanswered(b):
            continue
        if _clash(b, active + chosen):
            continue
        chosen.append(b)
        out.append(b["id"])
    return out


def holds(data: dict[str, Any]) -> dict[str, str]:
    bs = data.get("batches", [])
    active = [b for b in bs if b["state"] in ACTIVE]
    chosen = []
    out: dict[str, str] = {}
    for b in _queued(data):
        if not all(_shipped(data, d) for d in b.get("depends", [])) or _unanswered(b):
            continue
        c = _clash(b, active + chosen)
        if c:
            out[b["id"]] = c["id"]
        else:
            chosen.append(b)
    return out


def _title(t: object) -> str:
    return re.sub(r"[\x00-\x1f\x7f]", " ", str(t))[:80]


def _left_out(o: dict[str, Any]) -> bool:
    return isinstance(o.get("reason"), str) and bool(o["reason"])


def admit_entries(data: dict[str, Any]) -> list[dict[str, Any]]:
    return [o for o in data.get("outside", []) if not _left_out(o)]


def ref(n: object) -> str:
    """An issue as shown: #12 for a number, the key itself (PIX-4) for a Jira key."""
    return f"#{n}" if isinstance(n, int) else str(n)


def left_out_lines(data: dict[str, Any]) -> list[str]:
    """One `<reason>: refs` line per reason; an issue already in a batch is not listed (#483), except a pinned entry whose batches all shipped (#1298); rounds above 1 show as `(N rounds)`; cap hints close the list."""
    held = {i for b in data.get("batches", []) for i in b.get("issues", [])}
    busy = {i for b in data.get("batches", []) if b.get("state") != "shipped" for i in b.get("issues", [])}
    groups = {}
    for o in data.get("outside", []):
        if _left_out(o) and o.get("number") not in (busy if o.get("pinned") else held):
            r = o.get("rounds")
            tag = f" ({r} rounds)" if isinstance(r, int) and not isinstance(r, bool) and r > 1 else ""
            groups.setdefault(_title(o["reason"]), []).append(ref(o["number"]) + tag)
    lines = [f"{r}: {' '.join(ns)}" for r, ns in groups.items()]
    if any(r.startswith("not planned (cap)") for r in groups):
        m = data.get("max_batches")
        m = m if isinstance(m, int) and not isinstance(m, bool) else 7
        lines.append(f"cap: a plan round holds at most {m} batches (sl backlog plan --max-batches N raises it, up to 20); capped issues rank first in the next round")
    ks = list(dict.fromkeys(m.group(1) for r in groups if (m := re.match(r"^not triaged \((\d+) cap\)$", r))))
    for k in ks:
        lines.append(f"cap: a plan round triages only the first {k} open issues; the rest rank first in the next round")
    return lines


def _admit_q(o: dict[str, Any]) -> str:
    return f"Admit outside issue #{o['number']} ({_title(o.get('title', ''))}, by {o.get('author', '')}) into the backlog?"


def open_questions(data: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for o in admit_entries(data):
        out.append({"question": _admit_q(o), "header": f"#{o['number']}", "multiSelect": False, "options": [
            {"label": "Admit", "description": "triaged on the next sl backlog plan"},
            {"label": "Skip", "description": "stays out of this backlog"}]})
    for b in data.get("batches", []):
        if b["state"] in ("planned", "parked"):
            out.extend({**q, "question": f"{b['id']}: {q['question']}"} for q in _unanswered(b))
    if data.get("approved_ship") is None and data.get("batches"):
        out.append({"question": SHIP_Q, "header": "Ship", "multiSelect": False, "options": [
            {"label": SHIP_OK + backlog_checks.REC, "description": "one yes for every batch of this plan round; a new plan asks again"},
            {"label": SHIP_NO, "description": "leads stop before ship"}]})
    return out


def answer(data: dict[str, Any], answers: Mapping[str, str], by: str | Mapping[str, str], now: str) -> list[str]:
    qs = {q["question"] for q in open_questions(data)}
    errs: list[str] = []
    outside = {_admit_q(o): o for o in admit_entries(data)}
    legacy = isinstance(by, str)
    who = (lambda q: "user") if legacy else (lambda q: by.get(q, "user"))
    for q, a in answers.items():
        if q not in qs:
            errs.append(f"no open question: {q}")
        elif q == SHIP_Q:
            if a in (SHIP_OK, SHIP_OK + backlog_checks.REC):
                if who(q) == "main":
                    errs.append(SHIP_MAIN)
                else:
                    data["approved_ship"] = {"by": by if legacy else "AskUserQuestion", "time": now}
            elif a != SHIP_NO:
                errs.append(f"ship: answer must be {SHIP_OK} or {SHIP_NO}")
        elif q in outside:
            o = outside[q]
            if a not in ("Admit", "Skip"):
                errs.append(f"#{o['number']}: answer must be Admit or Skip")
                continue
            data["admitted" if a == "Admit" else "skipped"].append(o["number"])
            data["outside"] = [x for x in data["outside"] if x is not o]
        else:
            bid, _, text = q.partition(": ")
            if a:
                bt = batch(data, bid)
                bt.setdefault("answers", {})[text] = a
                bt.setdefault("answered_by", {})[text] = who(q)
    return errs


def approve_ship(data: dict[str, Any], source: str, now: str) -> str:
    if source != "prompt":
        raise ValueError("--source: only prompt (an AskUserQuestion answer goes through decide --file)")
    if not data.get("batches"):
        raise ValueError("no batch planned: run sl backlog plan first")
    ap = data.get("approved_ship")
    if ap:
        return f"ship already approved ({ap['by']} {ap['time']})"
    data["approved_ship"] = {"by": "prompt", "time": now}
    return f"ship approved (prompt {now}): every batch of this plan round may ship"


def waits_for(data: dict[str, Any], b: dict[str, Any]) -> str:
    dep: str | None = next((d for d in b.get("depends", []) if not _shipped(data, d)), None)
    if dep is None:
        return ""
    why = b.get("depends_why")
    why = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", str(why.get(dep) or "")).split()) if isinstance(why, dict) else ""
    return f"{dep}: {why}" if why else dep


def skip_pick(data: dict[str, Any], n: int | str) -> dict[str, Any] | None:
    """The batch a skip takes n out of: the first unshipped one holding it, else the shipped one (a re-pinned issue has both, #1298)."""
    held = [b for b in data.get("batches", []) if n in b.get("issues", [])]
    return next((b for b in held if b["state"] != "shipped"), held[0] if held else None)


def skip_issue(data: dict[str, Any], n: int | str) -> str:
    hit = skip_pick(data, n)
    if hit is None:
        msg = f"skipped {ref(n)} (in no batch)"
    elif hit["state"] == "shipped" and any(o.get("number") == n for o in data.get("outside", [])):  # re-pinned, then left out (#1298)
        msg = f"skipped {ref(n)} (left out; shipped in {hit['id']})"  # the shipped batch stays as it is
    else:
        if hit["state"] not in ("planned", "parked"):
            raise ValueError(f"{ref(n)} is in {hit['id']}, which is {hit['state']}")
        hit["issues"] = [i for i in hit["issues"] if i != n]
        if hit["issues"]:
            msg = f"skipped {ref(n)} ({hit['id']} keeps " + " ".join(ref(i) for i in hit["issues"]) + ")"
        else:
            data["batches"] = [b for b in data["batches"] if b is not hit]
            for b in data["batches"]:
                b["depends"] = [d for d in b.get("depends", []) if d != hit["id"]]
                if isinstance(b.get("depends_why"), dict):
                    b["depends_why"].pop(hit["id"], None)
                    if not b["depends_why"]:
                        del b["depends_why"]
                if "after" in b:
                    b["after"] = [a for a in b["after"] if a != hit["id"]]
                    if not b["after"]:
                        del b["after"]
            keep = f"; its worktree {hit['worktree']} stays" if hit["state"] == "parked" and hit.get("worktree") else ""
            msg = f"skipped {ref(n)} ({hit['id']} dropped{keep})"
    data["outside"] = [o for o in data.get("outside", []) if o.get("number") != n]
    if n not in data["skipped"]:
        data["skipped"].append(n)
    return msg


NOTE_MAX = 2000
NOTE_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def read_note(path: str) -> str:
    try:
        raw = Path(path).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as e:
        raise ValueError(f"--note {path} unreadable: {e}") from None
    t = NOTE_CTRL.sub("", raw.replace("\r\n", "\n").replace("\r", "\n"))
    t = "\n".join(ln.rstrip() for ln in t.split("\n")).strip()
    if len(t) > NOTE_MAX:
        raise ValueError(f"--note {path}: {len(t)} characters, at most 2000")
    return t


def set_note(data: dict[str, Any], text: str, src: str, now: str) -> str:
    if not text:
        data.pop("note", None)
        return "note: cleared; lead briefs carry no note"
    data["note"] = {"text": text, "file": src, "time": now}
    n = len(text.split("\n"))
    return f"note: stored from {src} ({n} line{'' if n == 1 else 's'}, {len(text)} of {NOTE_MAX} characters); every lead brief from now on carries it"


def note_line(data: dict[str, Any]) -> str | None:
    nt = data.get("note")
    if not isinstance(nt, dict) or not isinstance(nt.get("text"), str) or not nt["text"]:
        return None
    n = len(nt["text"].split("\n"))
    return (f"note: {n} line{'' if n == 1 else 's'} ({len(nt['text'])} of {NOTE_MAX} characters) from {nt.get('file')} ({nt.get('time')}) go into every lead brief "
            "(sl backlog note FILE replaces it, an empty file clears it)")


def _and(ids: list[str]) -> str:
    return " and ".join([", ".join(ids[:-1]), ids[-1]] if len(ids) > 1 else ids)


def _waits_on(data: dict[str, Any], start: str, bid: str) -> bool:
    """Whether start waits for bid, directly or through `depends` and `after`."""
    by_id = {b["id"]: b for b in data["batches"]}
    seen, todo = set(), [start]
    while todo:
        b = by_id.get(todo.pop(), {})
        for x in [*b.get("depends", []), *b.get("after", [])]:
            if x == bid:
                return True
            if x not in seen:
                seen.add(x)
                todo.append(x)
    return False


def park(data: dict[str, Any], bid: str, reason: str | None = None, after: list[str] | None = None) -> str:
    """Park a planned batch, or set or drop a parked batch's `after` link (#1365); a refusal changes nothing."""
    b = batch(data, bid)
    parked = b["state"] == "parked"
    if b["state"] != "planned" and not (parked and (after or b.get("after"))):
        raise ValueError(f"{bid} is {b['state']}; only a planned batch can be parked")
    after = list(dict.fromkeys(after or []))
    for a in after:
        if a == bid:
            raise ValueError(f"{bid} cannot wait for itself")
        batch(data, a)
        if _shipped(data, a):
            raise ValueError(f"{a} is already shipped")
        if _waits_on(data, a, bid):
            raise ValueError(f"{a} already waits for {bid}")
    kept = parked and reason is None
    if reason is None and after and not parked:
        reason = f"waits for {_and(after)}"
    if not kept and (not isinstance(reason, str) or not 1 <= len(reason) <= 200 or re.search(r"[\x00-\x1f\x7f]", reason)):
        raise ValueError("reason: 1 to 200 characters, no control characters")
    old = b.pop("after", None)
    if not parked:
        b["state"], b["parked_by"] = "parked", "main"
    if not kept:
        b["reason"] = reason
    msg = f"{bid} parked: {b.get('reason') or '-'}"
    if after:
        b["after"] = after
        return f"{msg}; sl backlog run resumes it once {_and(after)} shipped"
    return f"{msg}; no longer waits for {_and(old)}" if old else msg


def owed(b: dict[str, Any]) -> bool:  # a shipped batch whose worktree cleanup failed and whose folder still exists
    return bool(b.get("cleanup_owed")) and bool(b.get("worktree")) and Path(b["worktree"]).is_dir()


def in_round(data: dict[str, Any], b: dict[str, Any]) -> bool:
    if b["state"] != "shipped" or owed(b):
        return True
    if isinstance(data.get("round"), list):
        return b["id"] in data["round"]
    titles = data.get("titles") or {}
    return not titles or any(str(i) in titles for i in b.get("issues", []))


def _word40(text: object) -> str:
    t = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", str(text)).split())
    if len(t) <= 40:
        return t
    cut = t[:41].rsplit(" ", 1)[0] if " " in t[:41] else t[:40]
    return cut[:40]


def step_lines(rows: Iterable[dict[str, Any]]) -> list[str]:
    """One `step <id>: <who> runs this: <command> (<source>)` line per stored main step of an unshipped batch."""
    out = []
    for b in rows:
        if b.get("state") == "shipped":
            continue
        for x in b.get("main_steps") or []:
            if not (isinstance(x, dict) and x.get("runs") in ("main", "user") and isinstance(x.get("command"), str)):
                continue
            why = backlog_checks._word(str(x["why"]), 80) if x.get("why") else ""
            nums = " ".join(ref(n) for n in x.get("issues") or [])
            if nums:
                src = nums + (": " + why if why else "")
            elif x.get("question"):
                src = "decision: " + backlog_checks._word(str(x["question"]), 60) + (": " + why if why else "")
            else:
                src = why
            line = f"step {b['id']}: {backlog_checks.step_line(x)}" + (f" ({src})" if src else "")
            out.append(" ".join(re.sub(r"[\x00-\x1f\x7f]", " ", line).split()))
    return out


def _question_state(b: dict[str, Any]) -> tuple[bool, bool]:  # (fresh, answered) of the lead's question.json; unreadable or empty counts as unanswered
    try:
        f = Path(b["worktree"]) / ".superlite" / "question.json"
        fresh = f.stat().st_mtime * 1000 >= b.get("since", 0)
    except (OSError, TypeError, KeyError):
        return False, False
    try:
        qs = [q.get("question") for q in json.loads(f.read_text(encoding="utf-8")).get("questions") or []]
        done = bool(qs) and all(isinstance(q, str) and (b.get("answers") or {}).get(q) for q in qs)
    except (OSError, ValueError, AttributeError, TypeError, RecursionError):
        done = False
    return fresh, done


def _lead_released(rec: dict[str, Any], agent: str | None) -> bool:  # fleet_io.bg_released for a lead's bg stop; herdr is read only for an old one with a transcript (#1415)
    import fleet_io
    if not rec.get("transcript") or fleet_io.now_ms() - int(rec["t"]) < fleet_io.BG_MS:
        return False
    import herdr_client
    try:
        st = herdr_client.agent_states().get(agent)
    except herdr_client.HerdrError:
        st = None  # unreachable counts as not working
    return bool(fleet_io.bg_released(rec, st, fleet_io.now_ms()))


def _lead_hint(b: dict[str, Any], sd: Path | None) -> str:  # a running row's next: names a lead that wrote an unanswered question.json or stopped (#1308, #1377)
    lead, since = b.get("lead"), b.get("since", 0)
    who = f"lead {lead}" if lead else "lead"
    fresh, answered = _question_state(b)
    fresh = fresh and not answered
    stop = False
    if sd is not None and lead:
        try:
            import fleet_io
            rec = fleet_io.latest_stop(sd, lead, since)
            stop = rec is not None and (not fleet_io.waiting_bg(rec) or _lead_released(rec, b.get("agent")))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
    if fresh and stop:
        return f"{who} stopped with question.json: run sl backlog wait"
    if fresh:
        return f"{who} wrote question.json, still running: sl backlog wait"
    return f"{who} stopped: run sl backlog wait" if stop else "sl backlog wait"


def _undone_ids(b: dict[str, Any]) -> list[str]:  # ids B.dN of the left-undone steps not marked done, filed or dropped
    gone = b.get("undone_done") or []
    closed = {*(b.get("filed") or {}), *(b.get("dropped") or {})}
    return [f"{b['id']}.d{n}" for n, t in enumerate(b.get("undone") or [], 1) if t not in gone and f"d{n}" not in closed]


def _unverified_ids(b: dict[str, Any]) -> list[str]:  # ids B.uN of the unverified steps not marked verified, filed or dropped
    gone = b.get("unverified_done") or []
    closed = {*(b.get("filed") or {}), *(b.get("dropped") or {})}
    return [f"{b['id']}.u{n}" for n, t in enumerate(b.get("unverified") or [], 1) if t not in gone and f"u{n}" not in closed]


def status_lines(data: dict[str, Any], all_: bool = False, sd: Path | None = None) -> list[str]:
    bs = data.get("batches", [])
    ship = data.get("approved_ship")
    sh = f"ship approved ({ship['by']} {ship['time']})" if ship else "ship not approved"
    repo = f" {data['repo']}" if data.get("repo") else ""
    cnt = lambda st: sum(1 for b in bs if b["state"] == st)
    mid = "".join(f", {cnt(st)} {st}" for st in ("needs_decision", "parked") if cnt(st))
    head = f"backlog{repo}: {len(bs)} batches, {cnt('running')} running{mid}, {cnt('shipped')} shipped, {sh}"
    nl = note_line(data)
    if not bs:
        return [head] + left_out_lines(data) + ([nl] if nl else [])
    active = [b for b in bs if b["state"] in ACTIVE]
    rows = bs if all_ else [b for b in bs if in_round(data, b)]
    lines = [head]
    if len(rows) < len(bs):
        lines.append(f"earlier rounds: {len(bs) - len(rows)} shipped (sl backlog status --all lists them)")
    if rows:
        lines.append("batch | issues | state | lead | PR | next")
    held = holds(data)
    for b in rows:
        s = b["state"]
        if s == "planned":
            dep = waits_for(data, b).split(":")[0]
            h = held.get(b["id"])
            hold = f"clash {h}" if any(o["id"] == h for o in active) else f"start, or after {h}"
            nxt = f"waits {dep}" if dep else "decide" if _unanswered(b) else hold if h else "start"
        elif s == "running":
            nxt = f"paused: usage limit of {b.get('limited_account') or 'its account'} until {usage_limits.clock(b['limited_until'])}" if b.get("limited_until") else _lead_hint(b, sd)
        elif s == "needs_decision":
            nxt = f"sl backlog decide --print --batch {b['id']}"
        elif s == "parked":
            nxt = _word40(b.get("reason") or "-")
            if b.get("after"):
                left = ", ".join(a for a in b["after"] if not _shipped(data, a))
                nxt = (f"after {left}; " if left else "resumes next start; ") + nxt
        else:
            nxt = ("no-change" if b.get("no_change") else b.get("version") or "-") + "".join(f" {k}={n}" for k, n in (("followups", len(b.get("followups") or [])), ("undone", len(_undone_ids(b))), ("unverified", len(_unverified_ids(b)))) if n) + (" design: awaits plan approval" if b.get("kind") == "design" else "") + (" OPEN " + " ".join(ref(i) for i in b["open_issues"]) if b.get("open_issues") else "")
        issues = " ".join(ref(i) for i in b.get("issues", []))
        nxt += " cleanup owed" if s == "shipped" and owed(b) else ""
        lines.append(f"{b['id']} | {issues} | {s} | {b.get('lead') or '-'} | {'#%s' % b['pr'] if b.get('pr') else '-'} | {nxt}")
    for b in rows:
        if b["state"] == "shipped" and owed(b):
            lines.append(f"cleanup owed: {b['id']} {b['worktree']}: {b['cleanup_owed']}; fix it, then {ship_tool.name() or 'the ship tool'} ship -C {b['worktree']}")
    for b in rows:
        if b["state"] == "parked" and len(str(b.get("reason") or "")) > 40:
            reason = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", str(b["reason"])).split())  # no backslash inside the f-string below: Python 3.10 and 3.11 reject it (#1354)
            lines.append(f"reason {b['id']}: {backlog_brief.cut_note(reason, b['id'])}")
    for b in rows:
        w = waits_for(data, b) if b["state"] == "planned" else ""
        if ": " in w:
            lines.append(f"{b['id']} waits for {w}")
    todo = [i for b in rows if b["state"] == "shipped" and in_round(data, b) for i in _undone_ids(b)]
    if todo:
        lines.append("undone: " + " ".join(todo[:5]) + (f" (+{len(todo) - 5} more)" if len(todo) > 5 else "") + ": sl backlog owed --done <id> marks a step done")
    lines.extend(step_lines(rows))
    lines.extend(left_out_lines(data))
    if nl:
        lines.append(nl)
    n = len(open_questions(data))
    if n:
        lines.append(f"questions: {n} open (sl backlog decide --print)")
    return lines
