"""The standing note and worker rules of a lead brief, and the text a path check must not read (W2.0, from findings and backlog_brief).

L1 feedback: stdlib only. findings and backlog_brief re-export every name.
"""
from __future__ import annotations

import re
from pathlib import Path


NOTE_HEAD = ("Standing note from main (sl backlog note): follow it, and copy it into every brief and task message "
             "you give a worker:")


def standing_note(sd: Path) -> list[str]:
    """The standing-note line of `<sd>/briefs/lead.md` and the four-space lines right after it; [] when absent or unreadable."""
    try:
        rows = (Path(sd) / "briefs" / "lead.md").read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return []
    for i, ln in enumerate(rows):
        if ln == NOTE_HEAD:
            out = [ln]
            for nxt in rows[i + 1:]:
                if not nxt.startswith("    "):
                    break
                out.append(nxt)
            return out
    return []


RULE_PHRASE = "copy this sentence into every worker brief."  # the lead brief's mark of a sentence every worker gets (#1310)


def worker_rules(sd: Path) -> list[str]:
    """The sentences ending in RULE_PHRASE of `<sd>/briefs/lead-build.md`, else lead.md; standing-note lines and duplicates skipped."""
    briefs = Path(sd) / "briefs"
    path = briefs / "lead-build.md"
    try:
        rows = (path if path.is_file() else briefs / "lead.md").read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return []
    out, in_note = {}, False  # a dict keeps file order and drops duplicates
    for ln in rows:
        if ln == NOTE_HEAD or (in_note and ln.startswith("    ")):
            in_note = True
            continue
        in_note = False
        end = ln.find(RULE_PHRASE)
        while end >= 0:
            cut = ln.rfind(". ", 0, end)
            out[ln[cut + 2 if cut >= 0 else 0:end + len(RULE_PHRASE)].strip()] = None
            end = ln.find(RULE_PHRASE, end + len(RULE_PHRASE))
    return list(out)


QUOTE_SPAN = re.compile(r" quote: `.*`(?=(?: fp: \S+)?$)", re.M)  # a finding's quote span, up to its fp or the line end
FINDING_TEXT = re.compile(r"^(- \S+ .+?:\d+ - ).*( \(tier \d+, from [^()\n]*\)(?: quote: ``)?(?: fp: \S+)?)$", re.M)  # a finding line around its problem and fix text, after QUOTE_SPAN
ROUND_TEXT = re.compile(r"^(- \S+ .+?:\S+ - ).*( \(tier [^()\n]*\) fp \S+: .*)$", re.M)  # a rounds line around its problem text
NOTE_MARK = re.compile(r"^(?:[>*+-]\s+)+")  # leading list or quote markers of a copied note line


def _note_key(ln: str) -> str:  # LN trimmed, leading list or quote markers dropped
    return NOTE_MARK.sub("", ln.strip()).strip()


def unquoted(text: str, sd: Path | None = None) -> str:  # TEXT with the standing-note block, each finding's problem, fix and quote text and each rounds line's problem blanked, line count kept; with SD, every line equal to a line of its standing note too, wherever copied (#1089, #1243, #1264)
    keys = {k for k in map(_note_key, standing_note(sd) + worker_rules(sd)) if k and not k.startswith(("```", "~~~"))} if sd is not None else set()  # a fence line stays: blanking one would hide the paths after it from the check; worker rule sentences blank like the note (F-T2-1)
    out, in_note = [], False
    for ln in text.split("\n"):
        if ln.strip() == NOTE_HEAD:
            in_note = True
            out.append("")
        elif in_note and ln.startswith("    "):
            out.append("")
        elif _note_key(ln) in keys:
            in_note = False
            out.append("")
        else:
            in_note = False
            out.append(ln)
    return ROUND_TEXT.sub(r"\1\2", FINDING_TEXT.sub(r"\1\2", QUOTE_SPAN.sub(" quote: ``", "\n".join(out))))
