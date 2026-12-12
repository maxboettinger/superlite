#!/usr/bin/env python3
"""Fleet worker reports: parse a worker's reply into one dict, and build the one-line brief message.

    fleet_report.parse(text, label="", allow_json=True) -> {"status", "files", "tests", "red", "reds", "findings", "summary", "concerns", "valid"}
    (adds optional "unverified_files" only when ambiguous or prose file entries were excluded from "files")
    fleet_report.brief_message(role, path, full=False) -> one line telling a worker to read PATH and how to end its reply (a lead's follows its brief's End line; O(size of the brief), as it reads the brief file)

`parse` never raises. Only a valid last fenced json block sets `valid` True; the last `Status:` line of the reply wins over earlier ones
(a line that starts with it, marks but no `>` before it, beats a mid-line mention; one inside a fenced block counts only when the reply has no other). The fallbacks (a `Verdict:` line with
finding lines, then a `Status:` line, then a status token) read the labelled form outside fenced blocks: `Files changed:`,
`Test:`/`Tests:`/`Test result:`, `Summary:` and `Concerns:`/`Open questions:` lines (bold, backticked or bulleted labels),
each with an inline value or the list items under it; `concerns` is the list of those entries (the json block's
non-empty `concerns` list wins). `full` makes a final-reviewer brief ask for a full review, not the fast path.
`red` is the json block's non-empty `red` string, else the reply's last `Red run:` line, else ""; a `red` that is neither a string nor an object of strings breaks the block.
`reds` is a batch worker's red run per task id: `Red run Tn:` lines, `Red run:` header items (`- Tn: text`) and the json `red` object.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any, Sequence

from superlite.metrics import usage as mx  # noqa: E402

STATUSES = ("APPROVED", "CHANGES_REQUESTED", "DONE_WITH_CONCERNS", "DONE", "NEEDS_CONTEXT", "NEEDS_DECISION", "BLOCKED")
BLOCK = re.compile(r"^[ \t]*```json[^\n]*\n(.*?)\n?^[ \t]*```[ \t]*$", re.DOTALL | re.M)  # a fenced json block; only a fence line closes it, so a fence inside a string does not
FENCED = re.compile(r"^[ \t]*```[^\n]*\n.*?^[ \t]*```[ \t\r]*$", re.DOTALL | re.M)  # a closed fenced block of any language
OWN_STATUS = re.compile(r"^[^\w\n>]*" + mx.STATUS.pattern, re.I | re.M)  # a line that starts with `Status: X`, after markdown or screen marks; a `>` quote is none
VERDICT = re.compile(r"^\s*\**Verdict:\**\s*(APPROVED|CHANGES_REQUESTED)\b", re.M)
PARTIAL = re.compile(r"^\s*\**Verdict:\**\s*APPROVED\s*\(partial\b", re.M | re.I)
NOT_RUN = ("Run every check your brief names (a running-app check on a simulator or the Mac, a launch, a named command). "
           "For each one you did not run, write one line `Not run: <check> - <why>` before the Status line, and end DONE_WITH_CONCERNS, never DONE.")
NOT_RUN_LINE = re.compile(r"^[ \t]*(?:(?:[-*+]|\d+[.)])[ \t]+)?[*`]*not run[*`]*[ \t]*:[*`]*[ \t]*(.*?)[ \t]*\r?$", re.I)  # a `Not run:` line, bullet and bold allowed
NOT_RUN_NONE = ("none", "nothing", "n/a", "no", "-")
RED_LINE = re.compile(r"^[ \t]*(?:[-*][ \t]+)?([*`]*)Red run([*`]*):([*`]*)[ \t]*(\S.*?)[ \t]*\r?$", re.M)
TID = r"[A-Z]{1,3}\d+[A-Za-z]?"  # a plan task id
RED_TASK = re.compile(r"^[ \t]*(?:[-*][ \t]+)?([*`]*)Red run[ \t]+\(?(" + TID + r")\)?[*`]*:[*`]*[ \t]*(\S.*?)[ \t]*\r?$", re.M)  # `Red run Tn: text`
RED_HEAD = re.compile(r"^[ \t]*(?:[-*][ \t]+)?[*`]*Red runs?[*`]*:[*`]*[ \t]*(.*?)[ \t]*\r?$")  # a `Red run:` header, with or without a value
RED_ITEM = re.compile(r"^[ \t]*(?:(?:[-*+]|\d+[.)])[ \t]+)?[*`]*(" + TID + r")[*`]*:[*`]*[ \t]*(\S.*?)[ \t]*\r?$")  # a per-task item under a header
FINDING_LINE = re.compile(r"^\s*(?:[-*]\s+)?(\S+?):(\d+)\s+-\s+(.+?)\s+-\s+(.+?)\s+-\s+tier\s+([123])(?:\s+-\s+quote:[ \t]*(.*?))?\s*$", re.M)  # the first `- tier N` followed by the quote tail or the line end ends the fix
LABEL = re.compile(r"^[ \t]*(?:[-*+][ \t]+)?([*_`]*)(files changed|changed files|files touched|files|tests?(?: command| results?)?|results?|summary|concerns|open questions|questions)"
                   r"[*_`]*[ \t]*:([*_`]*)[ \t]*(.*)$", re.I)  # a label line, preserving an opening value backtick when the label had none (#2001)
ITEM = re.compile(r"^[ \t]*(?:[-*+]|\d+[.)])[ \t]+(.*)$")  # a list item under a label
NONE_WORDS = ("none", "(none)", "-", "n/a")
FULL = "Full review: the packet's FAST PATH line does not apply; review every section and the diff."
WORK = ("End your reply with the line `Status: <DONE|DONE_WITH_CONCERNS|NEEDS_CONTEXT|BLOCKED>`, then one fenced json block: "
        '{"status": "<that word>", "files": ["<path changed>"], "tests": "<test command and result line, with the tree and result bundle run_tests named>", '
        '"red": "<the summary line of the run that saw your new tests fail, or none - no test>", '
        '"findings": [{"file": "<path>", "line": <int>, "problem": "<text>", "fix": "<text>", "tier": <1|2|3>, "quote": "<the exact text of that source line>"}], '
        '"summary": "<one line>"}. `findings` lists only the findings still open; `tier` is the integer 1, 2 or 3 (fixing.md).')
RED_ONE = '"red": "<the summary line of the run that saw your new tests fail, or none - no test>"'
RED_MANY = '"red": {"<task id>": "<the summary line of the run that saw that task\'s new tests fail, or none - no test>"}'
WORK_BATCH = WORK.replace(RED_ONE, RED_MANY, 1)  # a batch worker's red is an object keyed by task id
RESEARCH_WORK = (WORK.replace('"summary"', '"concerns": ["<one line per concern or unchecked claim>"], "summary"', 1)
                 + " `concerns` holds each concern or unchecked claim, one line each; DONE_WITH_CONCERNS needs at least one.")
PLANNED = WORK.replace("`Status: <DONE|", "`Status: <DONE planned: <plan path>|DONE|", 1)
PLANNED_END = "End: Status: DONE planned:"
LEAD_WORK = WORK.replace("NEEDS_CONTEXT|BLOCKED>", "NEEDS_CONTEXT|NEEDS_DECISION|BLOCKED>", 1)  # a lead may stop to ask main
REVIEW = ("After the `Checked:` lines (outside the 300-word cap), end with one fenced json block: "
          '{"status": "<APPROVED|CHANGES_REQUESTED>", "files": [], "tests": "", '
          '"findings": [{"file": "<path>", "line": <int>, "problem": "<text>", "fix": "<text>", "tier": <1|2|3>, "quote": "<the exact text of that source line>"}], '
          '"summary": "<one line>"}, one finding entry per finding line; `tier` is the integer 1, 2 or 3.')


def _int(v: object, lo: int, hi: int | None = None) -> bool:
    """An int (not a bool) of at least LO and, when HI is given, at most HI."""
    return isinstance(v, int) and not isinstance(v, bool) and v >= lo and (hi is None or v <= hi)


def _finding_ok(f: object) -> bool:
    return (isinstance(f, dict) and isinstance(f.get("file"), str) and bool(f["file"])
            and _int(f.get("line"), 0) and isinstance(f.get("problem"), str) and isinstance(f.get("fix"), str)
            and _int(f.get("tier"), 1, 3) and isinstance(f.get("quote", ""), str))


def _finding(g: Sequence[str]) -> dict[str, Any]:  # a finding from FINDING_LINE's groups; one pair of wrapping backticks leaves the quote
    quote = (g[5] or "").strip()
    if len(quote) >= 2 and quote[0] == quote[-1] == "`":
        quote = quote[1:-1]
    return {"file": g[0], "line": int(g[1]), "problem": g[2], "fix": g[3], "tier": int(g[4]), "quote": quote}


def _red_line(text: str) -> str:
    """The last `Red run:` line's text, else ""."""
    found = RED_LINE.findall(text)
    if not found:
        return ""
    opener, _, _, value = found[-1]
    value = str(value)
    if opener.startswith("**") and value.endswith("**"):  # a fully bold line closes its stars after the value
        value = value[:-2].rstrip()
    return value


def _red_tasks(text: str) -> dict[str, str]:
    """Per-task red runs: the `Red run Tn:` lines and the items under `Red run:` headers, a later entry for an id winning."""
    out: dict[str, str] = {}
    head, first = False, True  # head = inside a header's item list, first = no item read yet
    for line in text.split("\n"):
        m = RED_TASK.match(line)
        if m:
            value = m.group(3).strip()
            if m.group(1).startswith("**") and value.endswith("**"):  # a fully bold line closes its stars after the value
                value = value[:-2].rstrip()
            out[m.group(2)] = value
            head = False
            continue
        if RED_HEAD.match(line):
            head, first = True, True
            continue
        if head:
            if first and not line.strip():  # blank lines count only before the first item
                continue
            m = RED_ITEM.match(line)
            if m:
                out[m.group(1)] = m.group(2).strip()
                first = False
                continue
            head = False  # the first other line ends the list
    return out


def _none(s: str) -> bool:
    """True for a none word with its trailing punctuation or markup (`None.`, `(none).`, `n/a.`, `**none.**`); a longer text is not one."""
    return s.replace("**", "").replace("`", "").strip().rstrip(".;:!").strip().lower() in NONE_WORDS


_FINAL_EXT = re.compile(r"[^\s/\\]\.[A-Za-z0-9]{1,12}$")  # final-segment extension, numeric man-page suffixes included
_LETTER_EXT = re.compile(r"[^\s/\\]\.[A-Za-z0-9]*[A-Za-z][A-Za-z0-9]*$")  # extension with at least one letter (not a bare version token like v1.2)
_DOTFILE = re.compile(r"^\.[A-Za-z0-9][A-Za-z0-9._-]*$")
_URL = re.compile(r"^(?:https?|ftp|file)://|^mailto:", re.I)
_DESC_COLON = re.compile(r":(?:\s|$)")
_DESC_DASH = re.compile(r"\s+(?:[-—–]+|->|→)\s+")
_TRAILING_PAREN = re.compile(r"\s+\([^()]*\)\s*$")
_DELIM_AFTER = frozenset(":,;(-—–")
_LEADING_EMPH = re.compile(r"^(\*\*|__|\*)([^\n]+?)\1(?=$|[\s:,;(\-—–])")  # anchored leading markdown emphasis
_CONVENTIONAL_ROOT = frozenset({
    "Makefile", "makefile", "GNUmakefile", "Dockerfile", "Containerfile",
    "Justfile", "Gemfile", "Procfile", "Rakefile", "Vagrantfile", "Brewfile",
    "CODEOWNERS", "LICENSE", "README",
})


def _last_seg(s: str) -> str:
    return s.replace("\\", "/").rsplit("/", 1)[-1]


def _has_final_ext(s: str) -> bool:
    return bool(_FINAL_EXT.search(_last_seg(s)))


def _has_letter_ext(s: str) -> bool:
    seg = _last_seg(s)
    return bool(_FINAL_EXT.search(seg) and _LETTER_EXT.search(seg))


def _is_dotfile(s: str) -> bool:
    return bool(_DOTFILE.match(_last_seg(s)))


def _has_sep(s: str) -> bool:
    return ("/" in s or "\\" in s) and not s.endswith(("/", "\\")) and " / " not in s and " \\ " not in s


def _path_shaped(s: str) -> bool:
    return _has_sep(s) or _has_final_ext(s) or _is_dotfile(s)


def _always_bad(s: str) -> bool:
    return (not s or _none(s) or any(ord(c) < 32 or ord(c) == 127 for c in s)
            or bool(_URL.match(s)) or s.endswith(("/", "\\")) or " / " in s or " \\ " in s)


def _at_delim(s: str, idx: int) -> bool:
    return idx >= len(s) or s[idx].isspace() or s[idx] in _DELIM_AFTER


def _find_closing_quote(s: str, quote: str, start: int) -> int:
    """First matching QUOTE at or after START followed by EOL, whitespace or a delimiter; -1 when none."""
    i = start
    while True:
        j = s.find(quote, i)
        if j == -1:
            return -1
        if _at_delim(s, j + 1):
            return j
        i = j + 1


def _split_inline(value: str) -> list[str]:
    """Split an inline `Files:` value on commas outside backticks, boundary-quoted spans and spaced parentheticals."""
    out: list[str] = []
    start, i, n = 0, 0, len(value)
    while i < n:
        ch = value[i]
        if ch == "`":
            delim = "``" if value.startswith("``", i) else "`"
            end = value.find(delim, i + len(delim))
            if end != -1:
                i = end + len(delim)
                continue
        elif ch in ('"', "'") and (i == 0 or value[i - 1].isspace() or value[i - 1] in ",:"):
            end = _find_closing_quote(value, ch, i + 1)
            if end != -1:
                i = end + 1
                continue
        elif ch == "(" and i > 0 and value[i - 1].isspace():
            end = value.find(")", i + 1)
            if end != -1:
                i = end + 1
                continue
        elif ch == ",":
            out.append(value[start:i])
            start = i + 1
        i += 1
    out.append(value[start:])
    return out


def _unwrap_leading_emphasis(part: str) -> str:
    m = _LEADING_EMPH.match(part)
    if not m:
        return part
    return str(m.group(2)).strip() + part[m.end():]


def _leading_delimited(part: str, allow_quotes: bool) -> tuple[str | None, str]:
    """Extract a leading backticked (or quoted when ALLOW_QUOTES) path span; returns (inner, rest) or (None, part)."""
    if part.startswith("``"):
        end = part.find("``", 2)
        if end != -1 and _at_delim(part, end + 2):
            return part[2:end].strip(), part[end + 2:]
    elif part.startswith("`"):
        end = part.find("`", 1)
        if end != -1 and _at_delim(part, end + 1):
            return part[1:end].strip(), part[end + 1:]
    elif allow_quotes and part[:1] in ('"', "'"):
        end = _find_closing_quote(part, part[0], 1)
        if end != -1:
            return part[1:end].strip(), part[end + 1:]
    return None, part


def _validate_explicit(cand: str) -> tuple[str | None, bool]:
    """Validate an explicitly delimited (backticked/quoted) path candidate; returns (path, is_ambiguous)."""
    if not cand or _none(cand):
        return None, False
    if _always_bad(cand):
        return None, True
    if not any(c.isspace() for c in cand):
        return cand, False
    if (": " in cand or "; " in cand) and not _path_shaped(cand):
        return None, True
    if not _has_sep(cand) and not _has_letter_ext(cand) and not _is_dotfile(cand):
        return None, True
    return cand, False


def _validate_unquoted_head(head: str, had_desc: bool) -> tuple[str | None, bool]:
    """Validate an unquoted leading path head (after description split and trailing parenthetical strip)."""
    head = _TRAILING_PAREN.sub("", head).strip().rstrip(":,;")
    if not head or _none(head):
        return None, False
    if not any(c.isspace() for c in head):
        if _always_bad(head):
            return None, True
        if had_desc and not (_path_shaped(head) or head in _CONVENTIONAL_ROOT):
            return None, True
        return head, False
    toks = head.split()
    first = toks[0].rstrip(":,;")
    if _has_letter_ext(first) or _is_dotfile(first):
        return (None, True) if _always_bad(first) else (first, False)
    if (("/" in toks[0] or "\\" in toks[0]) and _has_letter_ext(toks[-1])
            and not any(_has_letter_ext(t.rstrip(":,;")) for t in toks[:-1])):
        sep_idx = [i for i, t in enumerate(toks) if "/" in t or "\\" in t]
        if sep_idx == list(range(len(sep_idx))) and not _always_bad(head):
            return head, False
    return None, True


def _first_desc_sep(part: str) -> re.Match[str] | None:
    m_col, m_dash = _DESC_COLON.search(part), _DESC_DASH.search(part)
    if m_col and m_dash:
        return m_col if m_col.start() <= m_dash.start() else m_dash
    return m_col or m_dash


def _parse_text_file(part: str) -> tuple[str | None, bool]:
    """Parse one text `Files:` entry into (verified_path, is_ambiguous); never reads mid-line backticks (#2001)."""
    raw = part.strip()
    if not raw or _none(raw):
        return None, False
    s = _unwrap_leading_emphasis(raw)
    inner, _ = _leading_delimited(s, allow_quotes=True)
    if inner is not None:
        return _validate_explicit(inner)
    m = _first_desc_sep(s)
    head, had_desc = (s[:m.start()].strip(), True) if m else (s, False)
    path, bad = _validate_unquoted_head(head, had_desc)
    if path is None and not bad and had_desc:
        return None, True
    return path, bad


def _file_entry(part: str) -> str:
    """A text files entry: the verified leading path, else ""."""
    path, _ = _parse_text_file(part)
    return path or ""


def _valid_bare_json_path(s: str) -> bool:
    if _always_bad(s):
        return False
    if not any(c.isspace() for c in s):
        return True
    toks = s.split()
    return _has_final_ext(s) and not any(_has_letter_ext(t.rstrip(":,;")) for t in toks[:-1])


def _parse_json_file(raw: str) -> tuple[str | None, bool]:
    """Parse one JSON `files` string into (verified_path, is_ambiguous) (#2001)."""
    s = raw.strip()
    if not s or _none(s):
        return None, False
    if s.startswith("``") and s.endswith("``") and len(s) > 4 and "``" not in s[2:-2]:
        return _validate_explicit(s[2:-2].strip())
    if s.startswith("`") and s.endswith("`") and len(s) > 2 and "`" not in s[1:-1]:
        return _validate_explicit(s[1:-1].strip())
    inner, rest = _leading_delimited(s, allow_quotes=False)
    if inner is not None and (not rest or _DESC_COLON.match(rest) or _DESC_DASH.match(rest) or rest[:1].isspace() and rest.lstrip().startswith("(")):
        return _validate_explicit(inner)
    m_col = _DESC_COLON.search(s)
    if m_col:
        path, bad = _validate_unquoted_head(s[:m_col.start()].strip(), had_desc=True)
        return (path, False) if path is not None else (None, True)
    m_dash = _DESC_DASH.search(s)
    if m_dash:
        left_raw = s[:m_dash.start()].strip()
        left_clean = _TRAILING_PAREN.sub("", left_raw).strip()
        right_toks = s[m_dash.end():].split()
        should_split = (
            _has_letter_ext(left_clean) or _is_dotfile(left_clean)
            or not _has_final_ext(s)
            or (_path_shaped(left_clean) and len(right_toks) >= 2 and any("/" in t or "\\" in t for t in right_toks[1:]))
        )
        if should_split:
            path, bad = _validate_unquoted_head(left_raw, had_desc=True)
            return (path, False) if path is not None else (None, True)
    if _valid_bare_json_path(s):
        return s, False
    if _TRAILING_PAREN.search(s):
        stripped = _TRAILING_PAREN.sub("", s).strip()
        if stripped and not _none(stripped) and _valid_bare_json_path(stripped):
            return stripped, False
    return None, True


def _labelled(text: str) -> dict[str, Any]:
    """Files, tests, summary, concerns and finding lines read from the labelled lines outside fenced blocks."""
    files, tests, summaries, concerns, findings = [], [], [], [], []
    cur: list[Any] | None
    seen, fenced, cur, cur_ind = set(), False, None, None  # cur = [kind, inline value, items] of the open label; cur_ind = its bullet indent, None when not bulleted
    for raw in text.split("\n"):
        line = raw.rstrip()
        if line.lstrip().startswith("```"):  # a fence line toggles
            fenced, cur, cur_ind = not fenced, None, None
            continue
        if fenced:
            continue
        if cur is not None and not line.strip() and not cur[1] and not cur[2]:  # a blank line keeps an empty label open
            continue
        bullet = cur is not None and ITEM.match(line)
        sibling = bool(bullet) and cur_ind is not None and len(line) - len(line.lstrip()) <= cur_ind  # a bullet no deeper than a bulleted open label is a sibling
        head = RED_HEAD.match(line)
        if cur is not None and (RED_TASK.match(line) or (head and (sibling or not head.group(1)))):  # a red header or per-task line, or a sibling `Red run:`, closes the open label
            cur, cur_ind = None, None
            continue
        m = LABEL.match(line) if not bullet or sibling else None  # else a bullet under an open label is an item
        if m:
            opener, name, post, val = m.group(1), m.group(2).lower(), m.group(3), m.group(4).strip()
            if "`" in post and "`" not in opener:  # keep an opening backtick that starts the value (#2001)
                val = post[post.index("`"):] + val
            kind = "files" if name.startswith(("file", "changed")) else "tests" if name.startswith(("test", "result")) else "summary" if name == "summary" else "concerns"
            cur = [kind, val, []]
            cur_ind = len(line) - len(line.lstrip()) if ITEM.match(line) else None
            (files if kind == "files" else tests if kind == "tests" else summaries if kind == "summary" else concerns).append(cur)
            continue
        f = FINDING_LINE.match(line)
        if f:
            findings.append(_finding(f.groups()))
        m = ITEM.match(line)
        if m and cur is not None:
            cur[2].append(m.group(1).strip())
        else:  # a blank or other line ends the items
            cur, cur_ind = None, None
    out_files: list[str] = []
    unverified: list[str] = []
    seen_bad: set[str] = set()
    for _, value, items in files:
        for part in (_split_inline(value) if value else []) + items:
            raw = part.strip()
            entry, bad = _parse_text_file(raw)
            if entry:
                if entry not in seen:
                    seen.add(entry)
                    out_files.append(entry)
            elif bad and raw and raw not in seen_bad:
                seen_bad.add(raw)
                unverified.append(raw)
    first = lambda block: block[1] or (block[2][0] if block[2] else "")
    out_tests = [t for t in (first(b) for b in tests) if t]
    out_concerns = []
    for _, value, items in concerns:
        for part in ([value] if value else []) + items:
            part = part.replace("**", "").strip()
            if part and not _none(part):
                out_concerns.append(part)
    return {"files": out_files, "unverified_files": unverified, "tests": "; ".join(out_tests), "summary": first(summaries[0]) if summaries else "", "concerns": out_concerns, "findings": findings}


def _from_json(text: str) -> dict[str, Any] | None:
    """The last fenced json block as a report, or None when it is missing, broken or the wrong shape."""
    found = None
    for found in BLOCK.finditer(text):  # the last match counts
        pass
    if found is None:
        return None
    try:
        obj = json.loads(found.group(1))
    except (ValueError, RecursionError):  # not json, or nested too deep
        return None
    if not isinstance(obj, dict):
        return None
    status = obj.get("status")
    status = status.upper() if isinstance(status, str) else None
    red = obj.get("red", "")
    json_reds = {}
    if isinstance(red, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in red.items()):  # a batch worker's object keyed by task id
        json_reds = {k.strip(): v.strip() for k, v in red.items() if k.strip() and v.strip()}
        red = ""
    files, tests, summary, findings = obj.get("files", []), obj.get("tests", ""), obj.get("summary", ""), obj.get("findings", [])
    if (status not in STATUSES or not isinstance(files, list) or not all(isinstance(x, str) for x in files)
            or not isinstance(tests, str) or not isinstance(red, str) or not isinstance(summary, str) or not isinstance(findings, list)
            or not all(_finding_ok(f) for f in findings)):  # one bad finding breaks the block
        return None
    out_files: list[str] = []
    unverified: list[str] = []
    seen, seen_bad = set(), set()
    for item in files:
        raw = item.strip()
        entry, bad = _parse_json_file(raw)
        if entry:
            if entry not in seen:
                seen.add(entry)
                out_files.append(entry)
        elif bad and raw and raw not in seen_bad:
            seen_bad.add(raw)
            unverified.append(raw)
    concerns = obj.get("concerns")
    if isinstance(concerns, list) and concerns and all(isinstance(x, str) for x in concerns):
        concerns = [c for c in concerns if not _none(c)]  # a none word is no concern
    else:  # else the labelled lines
        concerns = _labelled(text)["concerns"]
    out: dict[str, Any] = {"status": status, "files": out_files, "tests": tests, "red": red or _red_line(text), "reds": {**_red_tasks(text), **json_reds}, "findings": findings, "summary": summary, "concerns": concerns, "valid": True}
    if unverified:
        out["unverified_files"] = unverified
    return out


def _unrun_item(v: str) -> str:  # one named check, markup stripped; "" for a none word
    v = v.replace("`", "").strip("* \t")
    return "" if v.rstrip(".").strip().lower() in NOT_RUN_NONE else v


def not_run(text: str) -> list[str]:  # the checks a reply names as not run, in order
    out: list[str] = []
    lines = (text if isinstance(text, str) else "").splitlines()
    fence, i = False, 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if line.lstrip().startswith("```"):
            fence = not fence
            continue
        m = None if fence else NOT_RUN_LINE.match(line)
        if not m:
            continue
        if m.group(1).strip("*` \t"):
            v = _unrun_item(m.group(1))
            if v:
                out.append(v)
            continue
        while i < len(lines) and (it := ITEM.match(lines[i])):  # the bullets right below an empty label
            v = _unrun_item(it.group(1))
            if v:
                out.append(v)
            i += 1
    return out


def partial(text: str) -> bool:  # an APPROVED verdict that left packet lines unread
    return bool(PARTIAL.search(text if isinstance(text, str) else ""))


def _status_line(text: str) -> str | None:
    """The status of the reply's last own `Status:` line: a match that starts its line beats a mid-line mention, and one
    inside a fenced block counts only when the reply has no other. None without any `Status:` match."""
    bare = FENCED.sub("", text)
    found = list(OWN_STATUS.finditer(bare)) or list(mx.STATUS.finditer(bare)) or list(mx.STATUS.finditer(text))
    return str(found[-1].group(1)).upper() if found else None


def parse(text: str, label: str = "", allow_json: bool = True) -> dict[str, Any]:
    """A worker's reply as a report. Order: the last json block (when ALLOW_JSON), a `Verdict:` line with its finding
    lines, a `Status:` line or leading status token, the label's own `Tn ... STATUS`, else UNKNOWN."""
    text = text if isinstance(text, str) else ""
    report = _from_json(text) if allow_json else None
    if report:
        return report
    lab = _labelled(text)
    base: dict[str, Any] = {"files": lab["files"], "tests": lab["tests"], "red": _red_line(text), "reds": _red_tasks(text), "findings": [], "summary": lab["summary"], "concerns": lab["concerns"], "valid": False}
    if lab["unverified_files"]:
        base["unverified_files"] = lab["unverified_files"]
    m = VERDICT.search(text)
    if m:
        found = [_finding(g) for g in FINDING_LINE.findall(text)]
        return {**base, "status": m.group(1), "findings": found}
    status = _status_line(text) or mx.status_of(text)  # the last `Status: X` line wins, else a status token on the first line
    if not status and label:
        tid = label.split(",")[0].strip()  # the label's first id
        m = re.search(mx.TASK_STATUS.format(re.escape(tid)), text)  # `T4 gallery: BLOCKED by the API`
        status = m.group(1).upper() if m else None
    return {**base, "status": status or "UNKNOWN", "findings": lab["findings"]}


def _planning(path: str) -> bool:
    """True when the brief at PATH holds a line starting with PLANNED_END (a plan-phase lead brief)."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return any(line.startswith(PLANNED_END) for line in fh)
    except OSError:
        return False


def brief_message(role: str, path: str, full: bool = False) -> str:
    """`_brief_line` plus, for every role but the final reviewer, the brief check's note (stderr gets each problem too)."""
    text = _brief_line(role, path, full)
    if role == "final-reviewer":
        return text
    try:  # a failing check leaves the text unchanged
        from superlite.plan import brief_check as bc  # noqa: E402
        found = bc.problems(path)
        for item in found:
            print(f"brief check: {path}: {item}", file=sys.stderr)
        return f"{text} {bc.note(found)}" if found else text
    except Exception:
        return text


def _brief_line(role: str, path: str, full: bool = False) -> str:
    """The one line a worker gets for a brief file: read PATH, then how to end the reply (the final reviewer has its
    own, a packet and a json block after its `Checked:` lines; a lead whose brief holds the plan-phase End line gets
    PLANNED, naming `DONE planned: <plan path>`). FULL asks a final reviewer for a full review."""
    if role == "final-reviewer":
        return f"Review the packet {path} as your instructions say. {FULL + ' ' if full else ''}{REVIEW}"
    if role == "lead" and _planning(path):
        return f"Read {path} and do what it says. {PLANNED}"
    if role == "lead":
        return f"Read {path} and do what it says. {LEAD_WORK}"
    if role == "package-reviewer":
        return f"Read {path} and do what it says. {WORK} {NOT_RUN}"
    if role == "research":
        return f"Read {path} and do what it says. {RESEARCH_WORK}"
    return f"Read {path} and do what it says. {WORK}"
