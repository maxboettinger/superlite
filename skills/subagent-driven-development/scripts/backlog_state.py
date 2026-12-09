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
                           capture_output=True, text=True, check=True)  # O(1)
    except (subprocess.CalledProcessError, OSError):
        raise RuntimeError("not in a git repository") from None
    return Path(r.stdout.strip()).parent.resolve()  # O(1)


def path(root: str | Path) -> Path:
    return Path(root) / ".superlite" / "backlog.json"  # O(1)


def default() -> dict[str, Any]:
    return {"version": 1, "repo": "", "approved_ship": None, "titles": {}, "outside": [], "admitted": [],
            "skipped": [], "batches": []}  # O(1)


def load(p: str | Path) -> dict[str, Any]:
    try:
        d = json.loads(Path(p).read_text())  # O(size)
    except (OSError, ValueError):
        return default()
    return d if isinstance(d, dict) else default()


def update(p: str | Path, fn: Callable[[dict[str, Any]], _T]) -> _T:
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    with jsonfile.locked(p.with_name(p.name + ".lock")):  # O(wait)
        d = load(p)
        before = {b.get("id"): b.get("state") for b in d.get("batches", []) if isinstance(b, dict)}  # O(batches)
        res = fn(d)
        jsonfile.write_atomic(p, json.dumps(d, indent=2))  # O(size)
        _telemetry(p, d, before)  # O(batches)
        return res


def _telemetry(p: Path, d: dict[str, Any], before: dict[str, Any]) -> None:  # one batch line per changed state; never raises | O(batches)
    try:
        import telemetry
        root = p.parent.parent
        for b in d.get("batches", []):  # O(batches)
            if not isinstance(b, dict):
                continue
            bid, state = b.get("id"), b.get("state")
            if state == before.get(bid) or not state:
                continue
            leads = [x for x in b.get("leads") or [] if isinstance(x, dict)]  # O(leads)
            model = leads[-1].get("model") if leads else None
            reason = None  # park and no-change reasons are agent prose: they stay in backlog.json | O(1)
            telemetry.emit("batch", cwd=str(root), batch=bid, state=state, lead_model=model,
                           pr=b.get("pr"), reason=reason)
            end = ("done" if b.get("no_change") else "shipped") if state == "shipped" else "parked" if state == "parked" else None
            if end:
                telemetry.finish_deferred(telemetry.batch_key(root, bid), end, reason)
    except BaseException:
        pass


def batch(data: dict[str, Any], bid: str) -> dict[str, Any]:
    for b in data.get("batches", []):  # O(batches)
        if b.get("id") == bid:
            return b
    raise KeyError(f"unknown batch {bid}")


def _qs(b: dict[str, Any]) -> list[dict[str, Any]]:
    return [q for dec in b.get("decisions", []) for q in dec.get("questions", [])]  # O(questions)


def _unanswered(b: dict[str, Any]) -> list[dict[str, Any]]:
    return [q for q in _qs(b) if not b.get("answers", {}).get(q["question"])]  # O(questions)


def _id_key(bid: str) -> tuple[int, str]:
    m = re.search(r"\d+", bid)
    return (int(m.group()) if m else 0, bid)


def _shipped(data: dict[str, Any], bid: str) -> bool:
    return any(b["id"] == bid and b["state"] == "shipped" for b in data["batches"])  # O(batches)


def _clash(b: dict[str, Any], others: list[dict[str, Any]]) -> dict[str, Any] | None:
    for o in others:  # O(batches * files)
        if backlog_checks.serial_files(b, o):
            return o
    return None


def resumable(data: dict[str, Any], b: dict[str, Any]) -> bool:
    """A parked batch whose `after` batches all shipped (#1365)."""
    after = b.get("after")  # O(1)
    return bool(b.get("state") == "parked" and bool(after) and all(_shipped(data, a) for a in after))  # O(after * batches)


def _queued(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Planned and resumable batches, in id order."""
    qs = (b for b in data.get("batches", []) if b["state"] == "planned" or resumable(data, b))  # O(b * after)
    return sorted(qs, key=lambda b: _id_key(b["id"]))  # O(b log b)


def startable(data: dict[str, Any], cap: int = 2) -> list[str]:
    bs = data.get("batches", [])
    active = [b for b in bs if b["state"] in ACTIVE]
    room, chosen = cap - len(active), []
    out: list[str] = []
    for b in _queued(data):  # O(b log b)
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
    bs = data.get("batches", [])  # O(1)
    active = [b for b in bs if b["state"] in ACTIVE]  # O(batches)
    chosen = []  # O(1)
    out: dict[str, str] = {}  # O(1)
    for b in _queued(data):  # O(b log b)
        if not all(_shipped(data, d) for d in b.get("depends", [])) or _unanswered(b):  # O(batches)
            continue  # O(1)
        c = _clash(b, active + chosen)  # O(batches * files)
        if c:  # O(1)
            out[b["id"]] = c["id"]  # O(1)
        else:  # O(1)
            chosen.append(b)  # O(1)
    return out  # O(1)


def _title(t: object) -> str:
    return re.sub(r"[\x00-\x1f\x7f]", " ", str(t))[:80]  # O(len)


def _left_out(o: dict[str, Any]) -> bool:
    return isinstance(o.get("reason"), str) and bool(o["reason"])  # O(1)


def admit_entries(data: dict[str, Any]) -> list[dict[str, Any]]:
    return [o for o in data.get("outside", []) if not _left_out(o)]  # O(outside)


def ref(n: object) -> str:
    """An issue as shown: #12 for a number, the key itself (PIX-4) for a Jira key."""
    return f"#{n}" if isinstance(n, int) else str(n)  # O(1)


def left_out_lines(data: dict[str, Any]) -> list[str]:
    """One `<reason>: refs` line per reason; an issue already in a batch is not listed (#483), except a pinned entry whose batches all shipped (#1298); rounds above 1 show as `(N rounds)`; cap hints close the list."""
    held = {i for b in data.get("batches", []) for i in b.get("issues", [])}  # O(batches * issues)
    busy = {i for b in data.get("batches", []) if b.get("state") != "shipped" for i in b.get("issues", [])}  # O(batches * issues)
    groups = {}
    for o in data.get("outside", []):  # O(outside)
        if _left_out(o) and o.get("number") not in (busy if o.get("pinned") else held):  # O(1)
            r = o.get("rounds")
            tag = f" ({r} rounds)" if isinstance(r, int) and not isinstance(r, bool) and r > 1 else ""  # O(1)
            groups.setdefault(_title(o["reason"]), []).append(ref(o["number"]) + tag)  # O(1)
    lines = [f"{r}: {' '.join(ns)}" for r, ns in groups.items()]  # O(groups)
    if any(r.startswith("not planned (cap)") for r in groups):  # O(groups)
        m = data.get("max_batches")
        m = m if isinstance(m, int) and not isinstance(m, bool) else 7  # O(1)
        lines.append(f"cap: a plan round holds at most {m} batches (sl backlog plan --max-batches N raises it, up to 20); capped issues rank first in the next round")  # O(1)
    ks = list(dict.fromkeys(m.group(1) for r in groups if (m := re.match(r"^not triaged \((\d+) cap\)$", r))))  # O(groups)
    for k in ks:  # O(ks)
        lines.append(f"cap: a plan round triages only the first {k} open issues; the rest rank first in the next round")  # O(1)
    return lines


def _admit_q(o: dict[str, Any]) -> str:
    return f"Admit outside issue #{o['number']} ({_title(o.get('title', ''))}, by {o.get('author', '')}) into the backlog?"


def open_questions(data: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for o in admit_entries(data):  # O(outside)
        out.append({"question": _admit_q(o), "header": f"#{o['number']}", "multiSelect": False, "options": [
            {"label": "Admit", "description": "triaged on the next sl backlog plan"},
            {"label": "Skip", "description": "stays out of this backlog"}]})
    for b in data.get("batches", []):  # O(batches * questions)
        if b["state"] in ("planned", "parked"):  # O(1)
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
    legacy = isinstance(by, str)  # O(1)
    who = (lambda q: "user") if legacy else (lambda q: by.get(q, "user"))  # O(1)
    for q, a in answers.items():  # O(answers * batches)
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
    if source != "prompt":  # O(1)
        raise ValueError("--source: only prompt (an AskUserQuestion answer goes through decide --file)")
    if not data.get("batches"):  # O(1)
        raise ValueError("no batch planned: run sl backlog plan first")
    ap = data.get("approved_ship")
    if ap:  # O(1)
        return f"ship already approved ({ap['by']} {ap['time']})"
    data["approved_ship"] = {"by": "prompt", "time": now}
    return f"ship approved (prompt {now}): every batch of this plan round may ship"


def waits_for(data: dict[str, Any], b: dict[str, Any]) -> str:
    dep: str | None = next((d for d in b.get("depends", []) if not _shipped(data, d)), None)  # O(depends * batches)
    if dep is None:  # O(1)
        return ""  # O(1)
    why = b.get("depends_why")  # O(1)
    why = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", str(why.get(dep) or "")).split()) if isinstance(why, dict) else ""  # O(len)
    return f"{dep}: {why}" if why else dep  # O(1)


def skip_pick(data: dict[str, Any], n: int | str) -> dict[str, Any] | None:
    """The batch a skip takes n out of: the first unshipped one holding it, else the shipped one (a re-pinned issue has both, #1298)."""
    held = [b for b in data.get("batches", []) if n in b.get("issues", [])]  # O(batches * issues)
    return next((b for b in held if b["state"] != "shipped"), held[0] if held else None)  # O(batches)


def skip_issue(data: dict[str, Any], n: int | str) -> str:
    hit = skip_pick(data, n)  # O(batches * issues)
    if hit is None:
        msg = f"skipped {ref(n)} (in no batch)"
    elif hit["state"] == "shipped" and any(o.get("number") == n for o in data.get("outside", [])):  # O(outside) re-pinned, then left out (#1298)
        msg = f"skipped {ref(n)} (left out; shipped in {hit['id']})"  # O(1) the shipped batch stays as it is
    else:
        if hit["state"] not in ("planned", "parked"):
            raise ValueError(f"{ref(n)} is in {hit['id']}, which is {hit['state']}")
        hit["issues"] = [i for i in hit["issues"] if i != n]  # O(issues)
        if hit["issues"]:
            msg = f"skipped {ref(n)} ({hit['id']} keeps " + " ".join(ref(i) for i in hit["issues"]) + ")"
        else:
            data["batches"] = [b for b in data["batches"] if b is not hit]  # O(batches)
            for b in data["batches"]:  # O(batches * depends)
                b["depends"] = [d for d in b.get("depends", []) if d != hit["id"]]
                if isinstance(b.get("depends_why"), dict):  # O(1)
                    b["depends_why"].pop(hit["id"], None)  # O(1)
                    if not b["depends_why"]:  # O(1)
                        del b["depends_why"]  # O(1)
                if "after" in b:  # O(1)
                    b["after"] = [a for a in b["after"] if a != hit["id"]]  # O(after)
                    if not b["after"]:  # O(1)
                        del b["after"]  # O(1)
            keep = f"; its worktree {hit['worktree']} stays" if hit["state"] == "parked" and hit.get("worktree") else ""
            msg = f"skipped {ref(n)} ({hit['id']} dropped{keep})"
    data["outside"] = [o for o in data.get("outside", []) if o.get("number") != n]  # O(outside)
    if n not in data["skipped"]:  # O(skipped)
        data["skipped"].append(n)
    return msg


NOTE_MAX = 2000
NOTE_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def read_note(path: str) -> str:
    try:
        raw = Path(path).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as e:
        raise ValueError(f"--note {path} unreadable: {e}") from None
    t = NOTE_CTRL.sub("", raw.replace("\r\n", "\n").replace("\r", "\n"))  # O(len)
    t = "\n".join(ln.rstrip() for ln in t.split("\n")).strip()  # O(len)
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
    return " and ".join([", ".join(ids[:-1]), ids[-1]] if len(ids) > 1 else ids)  # O(ids)


def _waits_on(data: dict[str, Any], start: str, bid: str) -> bool:
    """Whether start waits for bid, directly or through `depends` and `after`."""
    by_id = {b["id"]: b for b in data["batches"]}  # O(batches)
    seen, todo = set(), [start]  # O(1)
    while todo:  # O(batches * links)
        b = by_id.get(todo.pop(), {})  # O(1)
        for x in [*b.get("depends", []), *b.get("after", [])]:  # O(links)
            if x == bid:  # O(1)
                return True  # O(1)
            if x not in seen:  # O(1)
                seen.add(x)  # O(1)
                todo.append(x)  # O(1)
    return False  # O(1)


def park(data: dict[str, Any], bid: str, reason: str | None = None, after: list[str] | None = None) -> str:
    """Park a planned batch, or set or drop a parked batch's `after` link (#1365); a refusal changes nothing."""
    b = batch(data, bid)  # O(batches)
    parked = b["state"] == "parked"  # O(1)
    if b["state"] != "planned" and not (parked and (after or b.get("after"))):  # O(1)
        raise ValueError(f"{bid} is {b['state']}; only a planned batch can be parked")
    after = list(dict.fromkeys(after or []))  # O(after)
    for a in after:  # O(after * batches * links)
        if a == bid:  # O(1)
            raise ValueError(f"{bid} cannot wait for itself")
        batch(data, a)  # O(batches)
        if _shipped(data, a):  # O(batches)
            raise ValueError(f"{a} is already shipped")
        if _waits_on(data, a, bid):  # O(batches * links)
            raise ValueError(f"{a} already waits for {bid}")
    kept = parked and reason is None  # O(1)
    if reason is None and after and not parked:  # O(1)
        reason = f"waits for {_and(after)}"  # O(after)
    if not kept and (not isinstance(reason, str) or not 1 <= len(reason) <= 200 or re.search(r"[\x00-\x1f\x7f]", reason)):  # O(len)
        raise ValueError("reason: 1 to 200 characters, no control characters")
    old = b.pop("after", None)  # O(1)
    if not parked:  # O(1)
        b["state"], b["parked_by"] = "parked", "main"  # O(1)
    if not kept:  # O(1)
        b["reason"] = reason  # O(1)
    msg = f"{bid} parked: {b.get('reason') or '-'}"  # O(len)
    if after:  # O(1)
        b["after"] = after  # O(1)
        return f"{msg}; sl backlog run resumes it once {_and(after)} shipped"  # O(after)
    return f"{msg}; no longer waits for {_and(old)}" if old else msg  # O(after)


def owed(b: dict[str, Any]) -> bool:  # a shipped batch whose worktree cleanup failed and whose folder still exists
    return bool(b.get("cleanup_owed")) and bool(b.get("worktree")) and Path(b["worktree"]).is_dir()  # O(1)


def in_round(data: dict[str, Any], b: dict[str, Any]) -> bool:
    if b["state"] != "shipped" or owed(b):  # O(1)
        return True  # O(1)
    if isinstance(data.get("round"), list):  # O(1)
        return b["id"] in data["round"]  # O(round)
    titles = data.get("titles") or {}  # O(1)
    return not titles or any(str(i) in titles for i in b.get("issues", []))  # O(issues)


def _word40(text: object) -> str:  # O(len)
    t = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", str(text)).split())  # O(len)
    if len(t) <= 40:  # O(1)
        return t  # O(1)
    cut = t[:41].rsplit(" ", 1)[0] if " " in t[:41] else t[:40]  # O(1)
    return cut[:40]  # O(1)


def step_lines(rows: Iterable[dict[str, Any]]) -> list[str]:
    """One `step <id>: <who> runs this: <command> (<source>)` line per stored main step of an unshipped batch."""
    out = []  # O(1)
    for b in rows:  # O(batches * steps)
        if b.get("state") == "shipped":  # O(1)
            continue
        for x in b.get("main_steps") or []:  # O(steps)
            if not (isinstance(x, dict) and x.get("runs") in ("main", "user") and isinstance(x.get("command"), str)):  # O(1)
                continue
            why = backlog_checks._word(str(x["why"]), 80) if x.get("why") else ""  # O(len)
            nums = " ".join(ref(n) for n in x.get("issues") or [])  # O(i)
            if nums:  # O(1)
                src = nums + (": " + why if why else "")  # O(len)
            elif x.get("question"):  # O(1)
                src = "decision: " + backlog_checks._word(str(x["question"]), 60) + (": " + why if why else "")  # O(len)
            else:  # O(1)
                src = why  # O(1)
            line = f"step {b['id']}: {backlog_checks.step_line(x)}" + (f" ({src})" if src else "")  # O(len)
            out.append(" ".join(re.sub(r"[\x00-\x1f\x7f]", " ", line).split()))  # O(len)
    return out


def _question_state(b: dict[str, Any]) -> tuple[bool, bool]:  # (fresh, answered) of the lead's question.json; unreadable or empty counts as unanswered | O(q)
    try:  # O(1)
        f = Path(b["worktree"]) / ".superlite" / "question.json"  # O(1)
        fresh = f.stat().st_mtime * 1000 >= b.get("since", 0)  # O(1)
    except (OSError, TypeError, KeyError):  # O(1)
        return False, False  # O(1)
    try:  # O(1)
        qs = [q.get("question") for q in json.loads(f.read_text(encoding="utf-8")).get("questions") or []]  # O(q)
        done = bool(qs) and all(isinstance(q, str) and (b.get("answers") or {}).get(q) for q in qs)  # O(q)
    except (OSError, ValueError, AttributeError, TypeError, RecursionError):  # O(1)
        done = False  # O(1)
    return fresh, done  # O(1)


def _lead_released(rec: dict[str, Any], agent: str | None) -> bool:  # fleet_io.bg_released for a lead's bg stop; herdr is read only for an old one with a transcript (#1415) | O(a + T)
    import fleet_io  # O(1)
    if not rec.get("transcript") or fleet_io.now_ms() - int(rec["t"]) < fleet_io.BG_MS:  # O(1)
        return False  # O(1)
    import herdr_client  # O(1)
    try:  # O(1)
        st = herdr_client.agent_states().get(agent)  # O(a)
    except herdr_client.HerdrError:  # O(1)
        st = None  # unreachable counts as not working | O(1)
    return bool(fleet_io.bg_released(rec, st, fleet_io.now_ms()))  # O(T)


def _lead_hint(b: dict[str, Any], sd: Path | None) -> str:  # a running row's next: names a lead that wrote an unanswered question.json or stopped (#1308, #1377) | O(m + w)
    lead, since = b.get("lead"), b.get("since", 0)  # O(1)
    who = f"lead {lead}" if lead else "lead"  # O(1)
    fresh, answered = _question_state(b)  # O(q)
    fresh = fresh and not answered  # O(1)
    stop = False  # O(1)
    if sd is not None and lead:  # O(1)
        try:  # O(1)
            import fleet_io  # O(1)
            rec = fleet_io.latest_stop(sd, lead, since)  # O(m + w)
            stop = rec is not None and (not fleet_io.waiting_bg(rec) or _lead_released(rec, b.get("agent")))  # O(a + T)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):  # O(1)
            pass  # O(1)
    if fresh and stop:  # O(1)
        return f"{who} stopped with question.json: run sl backlog wait"  # O(1)
    if fresh:  # O(1)
        return f"{who} wrote question.json, still running: sl backlog wait"  # O(1)
    return f"{who} stopped: run sl backlog wait" if stop else "sl backlog wait"  # O(1)


def _undone_ids(b: dict[str, Any]) -> list[str]:  # ids B.dN of the left-undone steps not marked done, filed or dropped | O(undone)
    gone = b.get("undone_done") or []  # O(1)
    closed = {*(b.get("filed") or {}), *(b.get("dropped") or {})}  # O(undone)
    return [f"{b['id']}.d{n}" for n, t in enumerate(b.get("undone") or [], 1) if t not in gone and f"d{n}" not in closed]  # O(undone)


def _unverified_ids(b: dict[str, Any]) -> list[str]:  # ids B.uN of the unverified steps not marked verified, filed or dropped | O(unverified)
    gone = b.get("unverified_done") or []  # O(1)
    closed = {*(b.get("filed") or {}), *(b.get("dropped") or {})}  # O(unverified)
    return [f"{b['id']}.u{n}" for n, t in enumerate(b.get("unverified") or [], 1) if t not in gone and f"u{n}" not in closed]  # O(unverified)


def status_lines(data: dict[str, Any], all_: bool = False, sd: Path | None = None) -> list[str]:
    bs = data.get("batches", [])
    ship = data.get("approved_ship")
    sh = f"ship approved ({ship['by']} {ship['time']})" if ship else "ship not approved"
    repo = f" {data['repo']}" if data.get("repo") else ""
    cnt = lambda st: sum(1 for b in bs if b["state"] == st)  # O(batches)
    mid = "".join(f", {cnt(st)} {st}" for st in ("needs_decision", "parked") if cnt(st))  # O(batches)
    head = f"backlog{repo}: {len(bs)} batches, {cnt('running')} running{mid}, {cnt('shipped')} shipped, {sh}"
    nl = note_line(data)
    if not bs:
        return [head] + left_out_lines(data) + ([nl] if nl else [])
    active = [b for b in bs if b["state"] in ACTIVE]
    rows = bs if all_ else [b for b in bs if in_round(data, b)]  # O(batches)
    lines = [head]  # O(1)
    if len(rows) < len(bs):  # O(1)
        lines.append(f"earlier rounds: {len(bs) - len(rows)} shipped (sl backlog status --all lists them)")  # O(1)
    if rows:  # O(1)
        lines.append("batch | issues | state | lead | PR | next")  # O(1)
    held = holds(data)  # O(batches^2 * files)
    for b in rows:  # O(batches)
        s = b["state"]
        if s == "planned":
            dep = waits_for(data, b).split(":")[0]  # O(depends * batches)
            h = held.get(b["id"])  # O(1)
            hold = f"clash {h}" if any(o["id"] == h for o in active) else f"start, or after {h}"  # O(batches)
            nxt = f"waits {dep}" if dep else "decide" if _unanswered(b) else hold if h else "start"
        elif s == "running":
            nxt = f"paused: usage limit of {b.get('limited_account') or 'its account'} until {usage_limits.clock(b['limited_until'])}" if b.get("limited_until") else _lead_hint(b, sd)  # O(m + w)
        elif s == "needs_decision":
            nxt = f"sl backlog decide --print --batch {b['id']}"
        elif s == "parked":
            nxt = _word40(b.get("reason") or "-")  # O(len)
            if b.get("after"):  # O(1)
                left = ", ".join(a for a in b["after"] if not _shipped(data, a))  # O(after * batches)
                nxt = (f"after {left}; " if left else "resumes next start; ") + nxt  # O(len)
        else:
            nxt = ("no-change" if b.get("no_change") else b.get("version") or "-") + "".join(f" {k}={n}" for k, n in (("followups", len(b.get("followups") or [])), ("undone", len(_undone_ids(b))), ("unverified", len(_unverified_ids(b)))) if n) + (" design: awaits plan approval" if b.get("kind") == "design" else "") + (" OPEN " + " ".join(ref(i) for i in b["open_issues"]) if b.get("open_issues") else "")
        issues = " ".join(ref(i) for i in b.get("issues", []))
        nxt += " cleanup owed" if s == "shipped" and owed(b) else ""  # O(1)
        lines.append(f"{b['id']} | {issues} | {s} | {b.get('lead') or '-'} | {'#%s' % b['pr'] if b.get('pr') else '-'} | {nxt}")
    for b in rows:  # O(batches)
        if b["state"] == "shipped" and owed(b):  # O(1)
            lines.append(f"cleanup owed: {b['id']} {b['worktree']}: {b['cleanup_owed']}; fix it, then {ship_tool.name() or 'the ship tool'} ship -C {b['worktree']}")  # O(1)
    for b in rows:  # O(batches)
        if b["state"] == "parked" and len(str(b.get("reason") or "")) > 40:  # O(1)
            reason = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", str(b["reason"])).split())  # no backslash inside the f-string below: Python 3.10 and 3.11 reject it (#1354) | O(len)
            lines.append(f"reason {b['id']}: {backlog_brief.cut_note(reason, b['id'])}")  # O(len)
    for b in rows:  # O(batches)
        w = waits_for(data, b) if b["state"] == "planned" else ""  # O(depends * batches)
        if ": " in w:  # O(1)
            lines.append(f"{b['id']} waits for {w}")  # O(1)
    todo = [i for b in rows if b["state"] == "shipped" and in_round(data, b) for i in _undone_ids(b)]  # O(batches * (round + undone))
    if todo:  # O(1)
        lines.append("undone: " + " ".join(todo[:5]) + (f" (+{len(todo) - 5} more)" if len(todo) > 5 else "") + ": sl backlog owed --done <id> marks a step done")  # O(1)
    lines.extend(step_lines(rows))  # O(batches * steps)
    lines.extend(left_out_lines(data))
    if nl:
        lines.append(nl)
    n = len(open_questions(data))
    if n:
        lines.append(f"questions: {n} open (sl backlog decide --print)")
    return lines
