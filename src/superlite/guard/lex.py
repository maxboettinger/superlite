"""Turn shell command text into segments, one per simple command, for the coordinator guard (guard_judge.py).

    split(text) -> list[Segment]

A Segment holds the decoded words (quotes, backslashes and `$'...'` removed; a `$` expansion or backtick is kept as
written and flags the word in `dyn`), the redirects split off even when glued to a word (`rm>/dev/null x`; an fd number
or `{name}` before the operator is no word and is kept in Redirect.fd), the heredoc bodies in order, the bodies of `$(...)`, backtick, `<(...)` and
`>(...)` substitutions (also those inside an unquoted heredoc body and in a redirect target), a `( ... )` group as one
`subshell` body, and `sep`, the separator after it (`&&`, `||`, `;`, `|`, `&`, a newline as `\\n`, or `""` for the last).
`{ ...; }` is flattened, comments and line continuations are dropped, CRLF reads as LF, `;;` and a stray `)` (a case
pattern) read as `;`. Nothing raises: an unterminated quote, `$(` or `${` makes the rest of the text one dyn word, and
nesting deeper than MAX_DEPTH does the same, so the caller sees an unknown word instead of a crash. No `shlex`: it cannot
keep redirects or heredocs. Stdlib only. A heredoc is read at the next newline of the same level. Each word and redirect
target carries a glob/brace flag (Segment.globs, Redirect.glob): its decoded text is a pattern, not the file it names.
"""
from __future__ import annotations

import re

from superlite.guard.types import Redirect, Segment

__all__ = ["Redirect", "Segment", "split", "MAX_DEPTH"]

MAX_DEPTH = 64  # nested `$(`, `(` and `<(` levels lexed before the rest becomes one dyn word
_BLANK = " \t"
_WORD_END = " \t\n;&|()<>"  # characters that end an unquoted word
_NAME0 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_"
_SPECIAL = "@*#?-!$0123456789"  # `$` followed by one of these (or a name start) is an expansion
_FD = re.compile(r"\d+|\{[A-Za-z_][A-Za-z0-9_]*\}")  # an fd number or {name} glued before a redirect operator
_ANSI = {"a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v",
         "\\": "\\", "'": "'", '"': '"', "?": "?"}  # `$'...'` single-character escapes
_HEX = "0123456789abcdefABCDEF"
_CONTROL = {"if", "then", "elif", "else", "do", "while", "until", "!", "time", "coproc"}  # words before a command word
_ASSIGN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\+?=")  # a leading `NAME=value` word


def _lead(words: list[str]) -> list[str]:
    """The first words left after the control words and `NAME=value` assignments that may precede a command word
    (at most three: enough to see `function NAME`)."""
    k = 0
    while k < len(words) and (words[k] in _CONTROL or _ASSIGN.match(words[k])):
        k += 1
    return words[k:k + 3]


def _empty(seg: Segment) -> bool:
    return not (seg.words or seg.redirects or seg.subshell is not None or seg.arith is not None)


def _new() -> Segment:
    return Segment([], [], [], [], [], None, "")


class _Lex:  # over one text, each character read once per nesting level it sits in
    def __init__(self, text: str) -> None:
        self.s = text
        self.n = len(text)
        self.i = 0
        self.depth = 0
        self.glob = False  # the last word read has an unquoted `*`, `?` or `[...]`
        self.flag = ""  # the last word read: its Segment.globs flag
        self.bare = False  # the last word read: an expansion sits outside double quotes
        self.close_at = 0  # index of the `)` that ended the last nested parse (n when none)
        self.arith_memo: dict[tuple[int, int], tuple[tuple[str, int] | None, list[str]]] = {}  # (start, depth) -> _arith result

    # ---- words -------------------------------------------------------------------------------------------------
    def _backtick(self, i: int, bodies: list[str]) -> tuple[str, int]:
        """`i` is after the opening backtick: (original text through the closing one, index after it)."""
        s, n, j, out = self.s, self.n, i, []
        while j < n and s[j] != "`":
            if s[j] == "\\" and j + 1 < n and s[j + 1] in "`\\$":
                out.append(s[j + 1])
                j += 2
            else:
                out.append(s[j])
                j += 1
        bodies.append("".join(out))
        return s[i - 1:j + 1], min(j + 1, n)

    def _paren(self, i: int, bodies: list[str]) -> tuple[str, int, bool]:
        """`i` is after `$(`, `<(` or `>(`: (original text through the `)`, index after it, deeper than MAX_DEPTH)."""
        if self.depth >= MAX_DEPTH:  # too deep to lex: the rest stays visible to the caller as one body
            bodies.append(self.s[i:])
            return self.s[i - 2:], self.n, True
        self.i = i
        self._parse(True)
        end = self.close_at
        bodies.append(self.s[i:end])
        return self.s[i - 2:end + 1], min(end + 1, self.n), end >= self.n

    def _subst(self, i: int, bodies: list[str]) -> tuple[str, int, bool]:
        """`s[i]` is `$` and `s[i+1]` is `(`: an arithmetic `$(( ))` (text kept, only its substitutions run) or `$( )`."""
        got = self._arith(i + 3, bodies) if self.s.startswith("$((", i) else None
        if got is not None:
            return self.s[i:got[1]], got[1], False
        return self._paren(i + 2, bodies)

    def _arith(self, i: int, bodies: list[str]) -> tuple[str, int] | None:
        """`i` is after `((`: (inner text, index after the closing `))`), or None when the parens do not close as `))`.
        Substitution bodies inside reach `bodies` only on success."""
        if self.depth >= MAX_DEPTH:
            return None
        key = (i, self.depth)  # each start index is tried as arithmetic once per depth, so a failed `$((` or `((` retried as a substitution or group costs no second scan
        if key not in self.arith_memo:
            self.depth += 1
            scratch: list[str] = []
            try:
                self.arith_memo[key] = (self._arith_scan(i, scratch), scratch)
            finally:
                self.depth -= 1
        got, scratch = self.arith_memo[key]
        if got is not None:
            bodies.extend(scratch)
        return got

    def _arith_scan(self, i: int, bodies: list[str]) -> tuple[str, int] | None:
        s, n, j, depth = self.s, self.n, i, 0
        while j < n:
            c = s[j]
            if c == "\\":
                j += 2
            elif c == "'":
                k = s.find("'", j + 1)
                j = n if k < 0 else k + 1
            elif c == '"':
                j, _, _ = self._dquote(j + 1, [], bodies)
            elif c == "`":
                _, j = self._backtick(j + 1, bodies)
            elif c == "$" and s[j + 1:j + 2] == "{":
                _, j, _ = self._brace(j + 2, bodies)
            elif c == "$" and s[j + 1:j + 2] == "(":
                _, j, _ = self._subst(j, bodies)
            elif c == "(":
                depth += 1
                j += 1
                if depth >= MAX_DEPTH:  # too deep to read as arithmetic: the caller lexes a group or substitution
                    return None
            elif c == ")":
                if depth > 0:
                    depth -= 1
                    j += 1
                elif s[j + 1:j + 2] == ")":
                    return s[i:j], j + 2
                else:
                    return None
            else:
                j += 1
        return None

    def _brace(self, i: int, bodies: list[str], in_dq: bool = False) -> tuple[str, int, bool]:
        """`i` is after `${`: (original text through the matching `}`, index after it, unterminated). In double
        quotes a `'` is a plain character. Nesting through quotes counts toward MAX_DEPTH."""
        if self.depth >= MAX_DEPTH:  # too deep to lex: the rest stays visible to the caller as one body
            bodies.append(self.s[i:])
            return self.s[i - 2:], self.n, True
        self.depth += 1
        try:
            return self._brace_scan(i, bodies, in_dq)
        finally:
            self.depth -= 1

    def _brace_scan(self, i: int, bodies: list[str], in_dq: bool) -> tuple[str, int, bool]:
        s, n, j, depth = self.s, self.n, i, 1
        while j < n:
            c = s[j]
            if c == "\\":
                j += 2
            elif c == "'" and not in_dq:
                k = s.find("'", j + 1)
                j = n if k < 0 else k + 1
            elif c == '"':
                j, _, _ = self._dquote(j + 1, [], bodies)
            elif c == "`":
                _, j = self._backtick(j + 1, bodies)
            elif c == "$" and s[j + 1:j + 2] == "(":
                _, j, _ = self._subst(j, bodies)
            elif c == "{":
                depth += 1
                j += 1
            elif c == "}":
                depth -= 1
                j += 1
                if depth == 0:
                    return s[i - 2:j], j, False
            else:
                j += 1
        return s[i - 2:], n, True

    def _dollar(self, i: int, parts: list[str], bodies: list[str], in_dq: bool) -> tuple[int, bool, bool]:
        """`s[i]` is `$`: appends its text to parts; returns (next index, dyn, unterminated)."""
        s = self.s
        nx = s[i + 1:i + 2]
        if nx == "(":
            text, j, bad = self._subst(i, bodies)
            parts.append(text)
            return j, True, bad
        if nx == "{":
            text, j, bad = self._brace(i + 2, bodies, in_dq)
            parts.append(text)
            return j, True, bad
        if nx and (nx in _NAME0 or nx in _SPECIAL or nx == "["):
            parts.append("$" + nx)
            return i + 2, True, False
        if nx == "'" and not in_dq:
            text, j, bad = self._ansi(i + 2)
            parts.append(text)
            return j, bad, bad
        parts.append("$")
        return i + 1, False, False

    def _ansi(self, i: int) -> tuple[str, int, bool]:
        """`i` is after `$'`: (decoded text, index after the closing quote, unterminated). A NUL ends the text like bash."""
        s, n, j = self.s, self.n, i
        out: list[str] = []
        raw = bytearray()  # \x80..\xff bytes, decoded as UTF-8 when text follows
        cut = -1  # chunks kept when a NUL was seen

        def flush() -> None:
            if raw:
                out.append(raw.decode("utf-8", "replace"))
                raw.clear()

        while j < n and s[j] != "'":
            c = s[j]
            e = s[j + 1] if c == "\\" and j + 1 < n else ""
            if not e:  # a plain character, or a backslash at the very end
                flush()
                out.append(c)
                j += 1
            elif e in _ANSI:
                flush()
                out.append(_ANSI[e])
                j += 2
            elif e in "x01234567uU":  # \xHH, \NNN, \uHHHH, \UHHHHHHHH
                k, limit, digits = (j + 1, 3, "01234567") if e in "01234567" else (
                    j + 2, {"x": 2, "u": 4, "U": 8}[e], _HEX)
                m = k
                while m < n and m - k < limit and s[m] in digits:
                    m += 1
                if m == k:  # no digits: the escape stays as written
                    flush()
                    out.append(s[j:j + 2])
                    j += 2
                    continue
                v = int(s[k:m], 8 if e in "01234567" else 16)
                j = m
                if e in "uU":
                    flush()
                    out.append(chr(v) if 0 < v < 0x110000 else "\ufffd" if v else "")
                    cut = len(out) if v == 0 and cut < 0 else cut
                elif v & 0xFF == 0:
                    flush()
                    cut = len(out) if cut < 0 else cut
                elif v & 0xFF < 0x80:
                    flush()
                    out.append(chr(v & 0xFF))
                else:  # a byte of a multi-byte character
                    raw.append(v & 0xFF)
            elif e == "c" and j + 2 < n:
                flush()
                out.append(chr(ord(s[j + 2]) & 0x1F))
                j += 3
            else:  # an unknown escape keeps its backslash
                flush()
                out.append(s[j:j + 2])
                j += 2
        flush()
        return "".join(out if cut < 0 else out[:cut]), min(j + 1, n), j >= n

    def _dquote(self, i: int, parts: list[str], bodies: list[str]) -> tuple[int, bool, bool]:
        """`i` is after the opening `"`: appends the decoded text; returns (index after the closing quote, dyn, unterminated)."""
        s, n, j, dyn = self.s, self.n, i, False
        buf: list[str] = []
        while j < n:
            c = s[j]
            if c == '"':
                parts.append("".join(buf))
                return j + 1, dyn, False
            if c == "\\" and j + 1 < n:
                e = s[j + 1]
                if e == "\n":
                    pass  # a continuation joins the lines
                elif e in '$`"\\':
                    buf.append(e)
                else:
                    buf.append("\\" + e)
                j += 2
            elif c == "$":
                part: list[str] = []
                j, d, bad = self._dollar(j, part, bodies, True)
                buf.extend(part)
                dyn = dyn or d
                if bad:
                    parts.append("".join(buf))
                    return self.n, True, True
            elif c == "`":
                text, j = self._backtick(j + 1, bodies)
                buf.append(text)
                dyn = True
            else:
                buf.append(c)
                j += 1
        parts.append("".join(buf))
        return n, True, True

    def _word(self, bodies: list[str]) -> tuple[str, bool, bool]:
        """Read one word from self.i: (decoded text, dyn, any part quoted or escaped). Collects substitution bodies."""
        s, n = self.s, self.n
        parts: list[str] = []
        dyn = quoted = bare = False
        unq: list[str] = []  # the unquoted literal characters, for brace expansion and globs
        while self.i < n:
            i = self.i
            c = s[i]
            if c in _WORD_END:
                break
            if c == "\\":
                if i + 1 >= n:
                    parts.append("\\")
                    self.i = n
                elif s[i + 1] == "\n":  # a continuation inside a word
                    self.i = i + 2
                else:
                    parts.append(s[i + 1])
                    quoted = True
                    self.i = i + 2
            elif c == "'":
                quoted = True
                k = s.find("'", i + 1)
                if k < 0:
                    parts.append(s[i + 1:])
                    self.i = n
                    dyn = True
                else:
                    parts.append(s[i + 1:k])
                    self.i = k + 1
            elif c == '"':
                quoted = True
                self.i, d, bad = self._dquote(i + 1, parts, bodies)
                dyn = dyn or d or bad
            elif c == "$":
                if s[i + 1:i + 2] in ("'", '"'):
                    quoted = True
                if s[i + 1:i + 2] == '"':  # `$"..."`: drop the `$`, then the quoted string
                    self.i = i + 1
                    continue
                self.i, d, bad = self._dollar(i, parts, bodies, False)
                dyn = dyn or d or bad
                bare = bare or (d and s[i + 1:i + 2] != "'")
            elif c == "`":
                text, self.i = self._backtick(i + 1, bodies)
                parts.append(text)
                dyn = True
                bare = True
            else:
                parts.append(c)
                unq.append(c)
                self.i = i + 1
        u = "".join(unq)
        self.glob = "*" in u or "?" in u or ("[" in u and "]" in u[u.index("[") + 1:])  # a lone `[` is no glob
        brace = "{" in u and "}" in u
        self.flag = ("u" if quoted else "b") if brace else ("g" if self.glob else "")
        self.bare = bare
        if "{" in u and ("," in u or ".." in u):  # brace expansion `{rm,x}` builds words the text does not show
            dyn = True
        return "".join(parts), dyn, quoted

    # ---- heredocs ----------------------------------------------------------------------------------------------
    def _substitutions(self, body: str) -> list[str]:
        """Command substitutions an unquoted heredoc body runs: `$(...)` and backticks, `\\` escapes the next character."""
        lx = _Lex(body)
        out: list[str] = []
        i, n = 0, len(body)
        while i < n:
            c = body[i]
            if c == "\\":
                i += 2
            elif c == "$" and body[i + 1:i + 2] == "(":
                _, i, _ = lx._subst(i, out)
            elif c == "`":
                _, i = lx._backtick(i + 1, out)
            else:
                i += 1
        return out

    def _heredocs(self, pending: list[tuple[Segment, str, bool, bool]]) -> None:
        """Read each pending body, in order, from self.i (the start of the line after the operators' line)."""
        s, n = self.s, self.n
        for seg, delim, strip, quoted in pending:
            lines: list[str] = []
            while self.i < n:
                j = s.find("\n", self.i)
                end = n if j < 0 else j
                line = s[self.i:end]
                self.i = end + 1 if j >= 0 else n
                if strip:
                    line = line.lstrip("\t")
                if line == delim:  # a heredoc ends only on its exact delimiter line
                    break
                lines.append(line + "\n")
            body = "".join(lines)
            seg.heredocs.append(body)
            if not quoted:
                seg.bodies.extend(self._substitutions(body))

    # ---- segments ----------------------------------------------------------------------------------------------
    def _redirect(self, cur: Segment, op: str, pending: list[tuple[Segment, str, bool, bool]], fd: str = "") -> None:
        """self.i is after the operator: read the target word and record the redirect (and a heredoc to read later)."""
        s, n = self.s, self.n
        while self.i < n and (s[self.i] in _BLANK or s.startswith("\\\n", self.i)):
            self.i += 2 if s[self.i] == "\\" else 1
        target, _, quoted = self._word(cur.bodies)
        cur.redirects.append(Redirect(op, target, self.flag, self.bare, fd))
        if op in ("<<", "<<-"):
            pending.append((cur, target, op == "<<-", quoted))

    def _parse(self, nested: bool) -> list[Segment]:  # over the characters it consumes
        """Lex from self.i. A nested parse stops after the `)` that closes it and records close_at."""
        s, n = self.s, self.n
        self.depth += 1
        segs: list[Segment] = []
        cur = _new()
        pending: list[tuple[Segment, str, bool, bool]] = []  # heredocs waiting for the end of their line
        closed = False  # the current segment is a finished `( ... )` group: a word starts a new one
        found = -1  # index of the `)` that ended a nested parse
        lastw = (-1, "", False)  # (end index, text, quoted) of the last word: an fd number glues to a redirect

        groups: list[tuple[int, bool]] = []  # open `{` groups: (index of the first segment, piped into)
        pclose: tuple[int, bool] | None = None  # (start, piped) of the `}` that ended the current segment's group
        stray = False  # a `}` without a group or a `{` that never closes: every closer reaches the whole list

        def finish(sep: str) -> None:
            nonlocal cur, closed, pclose
            if pclose is not None and not cur.words and cur.subshell is None:  # a group's wordless closing segment
                cur.group = pclose[0]
            pclose = None
            cur.sep = sep
            segs.append(cur)
            cur = _new()
            closed = False

        while self.i < n:
            i = self.i
            c = s[i]
            if c in _BLANK:
                self.i = i + 1
            elif c == "\\" and s[i + 1:i + 2] == "\n":
                self.i = i + 2
            elif c == "#":  # a comment runs to the end of the line
                k = s.find("\n", i)
                self.i = n if k < 0 else k
            elif c == "\n":
                self.i = i + 1
                if pending:
                    self._heredocs(pending)
                    pending = []
                if not _empty(cur) or (pclose is not None and pclose[1]):
                    finish("\n")
            elif c == ";":  # `;;`, `;&` and `;;&` end a case clause like `;`
                self.i = i + (3 if s.startswith(";;&", i) else 2 if s[i + 1:i + 2] in (";", "&") else 1)
                if not _empty(cur) or (pclose is not None and pclose[1]):
                    finish(";")
            elif c == "&" and s[i + 1:i + 2] == ">":  # `&>` and `&>>`
                op = "&>>" if s[i + 2:i + 3] == ">" else "&>"
                self.i = i + len(op)
                self._redirect(cur, op, pending)
            elif c == "&" or c == "|":
                two = s[i + 1:i + 2]
                if c == "&" and two == "&":
                    sep, step = "&&", 2
                elif c == "|" and two == "|":
                    sep, step = "||", 2
                elif c == "|" and two == "&":  # `|&` pipes stderr too
                    sep, step = "|", 2
                else:
                    sep, step = c, 1
                self.i = i + step
                if not _empty(cur) or (pclose is not None and (pclose[1] or sep == "|")):  # a group piped into or out of
                    finish(sep)
            elif c == ")":
                self.i = i + 1
                if nested:
                    found = i
                    break
                if not _empty(cur) or (pclose is not None and pclose[1]):  # a stray `)` ends a case pattern
                    finish(";")
            elif c == "(" and s[i + 1:i + 2] == "(" and not closed and (
                    cur.words == ["for"] or all(w in _CONTROL for w in cur.words)) \
                    and (got := self._arith(i + 2, cur.bodies)) is not None:  # `(( ))` command or `for (( ))` header
                cur.arith = got[0]
                self.i = got[1]
                closed = True
            elif c == "(":  # a group, or the `()` of a function definition
                if not _empty(cur):
                    finish(";")
                if self.depth >= MAX_DEPTH:  # too deep to lex: the rest is one group body for the caller
                    cur.subshell = s[i + 1:].strip()
                    closed = True
                    self.i = n
                    continue
                self.i = i + 1
                self._parse(True)
                body = s[i + 1:self.close_at].strip()
                if body:  # an empty `()` is a function definition's parens
                    cur.subshell = body
                    closed = True
            elif c in "<>" and s[i + 1:i + 2] == "(":  # process substitution: a word of its own
                text, j, _ = self._paren(i + 2, cur.bodies)
                self.i = j
                if closed:
                    finish(";")
                cur.words.append(text)
                cur.dyn.append(True)
                cur.quoted.append(False)
                cur.globs.append("")
                cur.bare.append(True)
                lastw = (j, text, True)
            elif c in "<>":  # a redirect operator
                if s.startswith("<<<", i):
                    op = "<<<"
                elif s.startswith("<<-", i):
                    op = "<<-"
                elif s.startswith("<<", i) or s.startswith(">>", i):
                    op = s[i:i + 2]
                elif s[i:i + 2] in ("<&", "<>", ">&", ">|"):
                    op = s[i:i + 2]
                else:
                    op = c
                fd = ""
                if lastw[0] == i and not lastw[2] and _FD.fullmatch(lastw[1]) and cur.words \
                        and cur.words[-1] == lastw[1]:  # an fd number glued before the operator is no word
                    fd = cur.words.pop()
                    cur.dyn.pop()
                    cur.quoted.pop()
                    cur.globs.pop()
                    cur.bare.pop()
                self.i = i + len(op)
                self._redirect(cur, op, pending, fd)
            else:  # a word
                text, dyn, quoted = self._word(cur.bodies)
                flag = self.flag
                lastw = (self.i, text, quoted)
                if closed:
                    finish(";")
                lead = _lead(cur.words) if self.glob or text == "{" else ["-"]
                if self.glob and not lead:  # a glob in command position can name any program
                    dyn = True
                if not quoted and text == "{" and (not lead or lead[0] == "function" and len(lead) == 2):
                    if lead:  # `function f {`: the definition ends here, its body is the next segment
                        finish(";")
                    groups.append((len(segs), bool(segs) and segs[-1].sep == "|" and _empty(cur)))
                    continue  # `{ ...; }` is flattened, also after `then`, `time`, `!`
                if not cur.words and not quoted and text == "}":
                    if groups:
                        o = groups.pop()
                        pclose = o if pclose is None else (min(o[0], pclose[0]), o[1] or pclose[1])
                    else:
                        stray = True
                    continue
                cur.words.append(text)
                cur.dyn.append(dyn)
                cur.quoted.append(quoted)
                cur.globs.append(flag)
                cur.bare.append(self.bare)
        if pending:  # a heredoc whose body never started
            for seg, _, _, _ in pending:
                seg.heredocs.append("")
        if nested:
            self.close_at = found if found >= 0 else n
        self.depth -= 1
        if not _empty(cur) or (pclose is not None and pclose[1]):
            finish("")
        elif segs and segs[-1].sep == "\n":  # a trailing newline separates nothing
            segs[-1].sep = ""
        if stray or groups:  # the bounds are unknown: every closing segment reaches the whole list
            for x in segs:
                if x.group >= 0 or (not x.words and x.subshell is None and (x.heredocs or any(r.op == "<<<" for r in x.redirects))):
                    x.group = 0
        return segs


def split(text: str) -> list[Segment]:
    """Segments of the command text, one per simple command; see the module docstring."""
    return _Lex(text.replace("\r\n", "\n"))._parse(False)
