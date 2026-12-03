"""File utilities: name the paths a simple command writes.

Library: targets(words) -> the paths the command writes, as written (not resolved); "?" for a write whose target
is unknown (patch with no named file). COMMANDS is the set of command names handled. Words come decoded from guard_lex;
words[0] is the command (a path or `.exe` suffix is dropped). Rules:
- a target-directory form (-t DIR, --target-directory DIR) names DIR with a trailing "/"; without it the last operand
  of cp, mv, install and ln is the destination (ln with one operand makes a link named after it in the working dir);
- mv also names its sources (they are removed); cp, install, ln and rsync do not; rsync names a local last operand;
- rm, rmdir, unlink, shred, tee, touch, truncate: every operand; dd: each of= value; install -d: every operand;
- sed and perl write only with -i (--in-place); the operands after the script are the files; sed also writes the file of
  a `w`/`W` command or an `s///w` flag, and "?" for an `e` command or `s///e` flag (a shell command), with or without -i;
- unknown option words ("?", or with dyn an expansion first or in an option's name) are read as each bare writing option
  (sed/perl -i and -e SCRIPT, cp/mv/ln/install -t, cp -s, install -d, rsync --remove-source-files), alone and in pairs,
  and the targets are the union; over 8 such words "?"; an option whose value sits in the unknown word is not read (#727);
- link_sources(words) names the sources of a link-making command (ln, cp -l/-s/--link/--symbolic-link): a link to a
  protected file is a way to write it, so the judge checks them too (`link` is read as `ln` by the judge);
- `-`, an empty word and a /dev/ path are not targets; --help, --version and a missing operand write nothing;
- script_text(path), script_lang(text) and session_start(transcript) read a script file, its `#!` language and the
  session start for the judge (#693).
Options follow getopt: clusters (-rfv), a value attached or in the next word (-t d, -td, --size 0, --size=0), `--` ends
options; GNU permutes options after operands, perl stops its switches at the first operand.
"""
# Complexity notation:
#   n = words in the command, m = length of the longest word
from __future__ import annotations  # O(1)

import datetime  # O(1)
import json  # O(1)
import os  # O(1)
import re  # O(1)
from typing import TYPE_CHECKING  # O(1)

if TYPE_CHECKING:  # O(1)
    from collections.abc import Iterable, Sequence  # O(1)
    from pathlib import Path  # O(1)

COMMANDS = frozenset({"cp", "mv", "rm", "rmdir", "unlink", "shred", "tee", "install", "ln", "touch", "dd",  # O(1)
                      "truncate", "rsync", "patch", "sed", "perl"})  # O(1)

# per command: short options taking a value (the rest of the cluster, else the next word), short options taking
# only the rest of the cluster (sed/perl -i[SUFFIX]), long options taking a value (--name=V or --name V)
_RSYNC = frozenset({"--rsh", "--rsync-path", "--exclude", "--include", "--exclude-from", "--include-from",  # O(1)
                    "--files-from", "--filter", "--port", "--bwlimit", "--backup-dir", "--suffix", "--temp-dir",  # O(1)
                    "--partial-dir", "--log-file", "--log-file-format", "--link-dest", "--compare-dest",  # O(1)
                    "--copy-dest", "--timeout", "--contimeout", "--address", "--sockopts", "--max-size",  # O(1)
                    "--min-size", "--modify-window", "--chmod", "--chown", "--usermap", "--groupmap",  # O(1)
                    "--read-batch", "--write-batch", "--only-write-batch", "--password-file", "--out-format",  # O(1)
                    "--info", "--debug", "--iconv", "--checksum-choice", "--compress-level", "--compress-choice",  # O(1)
                    "--block-size", "--skip-compress", "--remote-option", "--max-delete", "--stop-after",  # O(1)
                    "--stop-at", "--outbuf", "--protocol"})  # O(1)
_PATCH = frozenset({"--backup-prefix", "--directory", "--input", "--output", "--strip", "--reject-file",  # O(1)
                    "--version-control", "--suffix", "--prefix", "--basename-prefix", "--reject-format", "--fuzz",  # O(1)
                    "--get", "--read-only", "--debug"})  # O(1)
_SPEC = {  # O(1)
    "cp": ("tS", "", frozenset({"--target-directory", "--suffix", "--no-preserve", "--sparse"})),  # O(1)
    "mv": ("tS", "", frozenset({"--target-directory", "--suffix"})),  # O(1)
    "install": ("mgoStBf", "", frozenset({"--mode", "--group", "--owner", "--suffix", "--target-directory",  # O(1)
                                          "--strip-program"})),  # O(1)
    "ln": ("St", "", frozenset({"--suffix", "--target-directory"})),  # O(1)
    "rm": ("", "", frozenset()),  # O(1)
    "rmdir": ("", "", frozenset()),  # O(1)
    "unlink": ("", "", frozenset()),  # O(1)
    "tee": ("", "", frozenset()),  # O(1)
    "shred": ("ns", "", frozenset({"--iterations", "--size", "--random-source"})),  # O(1)
    "touch": ("dtrA", "", frozenset({"--date", "--reference", "--time"})),  # O(1)
    "truncate": ("sr", "", frozenset({"--size", "--reference"})),  # O(1)
    "rsync": ("efBMT@", "", _RSYNC),  # O(1)
    "patch": ("BdDFgiopVrxzY", "", _PATCH),  # O(1)
    "sed": ("efl", "i", frozenset({"--expression", "--file", "--line-length"})),  # O(1)
    "perl": ("eE", "iIMmxdDFCV", frozenset()),  # O(1)
}  # O(1)
_HELP = ("--help", "--version")  # O(1)


def _parse(words: list[str], name: str, permute: bool = True, slots: list[int] | None = None) -> tuple[list[tuple[str, str | None]], list[str]]:  # O(n*m) | (opts [(name, value or None)], operands); short names are bare chars
    sv, sr, lv = _SPEC[name]  # O(1)
    opts: list[tuple[str, str | None]] = []  # O(1)
    ops: list[str] = []  # O(1)
    end = False  # O(1)
    i, n = 1, len(words)  # O(1)
    while i < n:  # O(n)
        w = words[i]  # O(1)
        i += 1  # O(1)
        if end or len(w) < 2 or w[0] != "-":  # an operand (a lone "-" too) | O(1)
            if slots is not None and not end:  # an operand where an option may stand | O(1)
                slots.append(i - 1)  # O(1)
            ops.append(w)  # O(1)
            end = end or not permute  # O(1)
            continue  # O(1)
        if w == "--":  # O(1)
            end = True  # O(1)
            continue  # O(1)
        if slots is not None:  # an option word | O(1)
            slots.append(i - 1)  # O(1)
        if w[1] == "-":  # O(m)
            key, eq, val = w.partition("=")  # O(m)
            if eq:  # O(1)
                opts.append((key, val))  # O(1)
            elif key in lv and i < n:  # O(1)
                opts.append((key, words[i]))  # O(1)
                i += 1  # O(1)
            else:  # O(1)
                opts.append((key, None))  # O(1)
            continue  # O(1)
        j = 1  # a cluster of short options | O(1)
        while j < len(w):  # O(m)
            c = w[j]  # O(1)
            j += 1  # O(1)
            if c in sv:  # the rest of the cluster is the value, else the next word | O(1)
                if j < len(w):  # O(1)
                    opts.append((c, w[j:]))  # O(m)
                elif i < n:  # O(1)
                    opts.append((c, words[i]))  # O(1)
                    i += 1  # O(1)
                else:  # O(1)
                    opts.append((c, None))  # O(1)
                break  # O(1)
            if c in sr:  # the rest of the cluster is a suffix (sed -i'' on BSD takes an empty next word) | O(1)
                opts.append((c, w[j:]))  # O(m)
                if j >= len(w) and name == "sed" and i < n and words[i] == "":  # O(1)
                    i += 1  # O(1)
                break  # O(1)
            opts.append((c, None))  # O(1)
    return opts, ops  # O(1)


# per command: the bare options an unknown word in option position may be (#727)
_MAY_BE = {"sed": ("-i", "-e1"), "perl": ("-i", "-e1"), "cp": ("-t", "-s"), "mv": ("-t",), "ln": ("-t",),  # O(1)
           "install": ("-t", "-d"), "rsync": ("--remove-source-files",)}  # O(1)
_MAX_UNKNOWN = 8  # O(1) | more unknown option words than this: the target is unknown


def _unknown(w: str, d: bool) -> bool:  # O(m) | a word the guard cannot read that may be an option: "?", or (dynamic) an expansion first or in an option's name
    if w == "?":  # O(1)
        return True  # O(1)
    if not d or not w:  # O(1)
        return False  # O(1)
    head = w.partition("=")[0]  # O(m)
    return w[0] in "$`" or (w[0] == "-" and ("$" in head or "`" in head))  # O(m)


def _slots(words: list[str], dyn: Sequence[bool], name: str) -> list[int]:  # O(n*m) | indices of the unknown words _parse reads where an option may stand
    pos = []  # O(1)
    _parse(words, name, permute=(name != "perl"), slots=pos)  # O(n*m)
    return [k for k in pos if _unknown(words[k], k < len(dyn) and dyn[k])]  # O(n*m)


def _readings(words: list[str], dyn: Sequence[bool] | None, name: str) -> list[list[str]] | None:  # O(u^2 * n*m) | word lists: as written, then each unknown option word as each _MAY_BE option, alone and with a second; None over _MAX_UNKNOWN
    may = _MAY_BE.get(name, ())  # O(1)
    dyn = list(dyn) if dyn is not None else []  # O(n)
    first = _slots(words, dyn, name) if may else []  # O(n*m)
    if len(first) > _MAX_UNKNOWN:  # O(1)
        return None  # O(1)
    out = [words]  # O(1)
    for k in first:  # O(u)
        for o in may:  # O(1)
            w1 = words[:k] + [o] + words[k + 1:]  # O(n)
            out.append(w1)  # O(1)
            for j in _slots(w1, dyn[:k] + [False] + dyn[k + 1:], name):  # O(u * n*m)
                for o2 in may:  # O(1)
                    out.append(w1[:j] + [o2] + w1[j + 1:])  # O(n)
    return out  # O(1)


def _union(lists: Iterable[list[str]]) -> list[str]:  # O(r * t^2) | the items of every list, first-seen order, no repeats
    out = []  # O(1)
    for ts in lists:  # O(r)
        for t in ts:  # O(t)
            if t not in out:  # O(t)
                out.append(t)  # O(1)
    return out  # O(1)


def _has(opts: list[tuple[str, str | None]], *names: str) -> bool:  # O(len(opts) * len(names))
    return any(k in names for k, _ in opts)  # O(len(opts) * len(names))


def _val(opts: list[tuple[str, str | None]], *names: str) -> str | None:  # O(len(opts) * len(names)) | the last value of any of the options, or None
    found = None  # O(1)
    for k, v in opts:  # O(len(opts))
        if k in names and v is not None:  # O(len(names))
            found = v  # O(1)
    return found  # O(1)


def _real(p: str) -> bool:  # O(m) | a word that names a file (/dev/../x leaves /dev)
    return bool(p) and p != "-" and (not p.startswith("/dev/") or ".." in p.replace("\\", "/").split("/"))  # O(m)


def _dir(d: str) -> str:  # O(m)
    return d if d.endswith("/") else d + "/"  # O(m)


def _remote(p: str) -> bool:  # O(m) | an rsync operand on another host (host:path, host::module, rsync://), not a drive letter
    if p.startswith("rsync://"):  # O(m)
        return True  # O(1)
    k = p.find(":")  # O(m)
    if k < 0 or "/" in p[:k]:  # O(m)
        return False  # O(1)
    return not (k == 1 and p[0].isalpha())  # O(1)


def _copy(words: list[str], name: str) -> list[str]:  # O(n*m) | cp, mv, install, ln
    opts, ops = _parse(words, name)  # O(n*m)
    if _has(opts, *_HELP):  # O(1)
        return []  # O(1)
    if name == "install" and _has(opts, "d", "--directory"):  # every operand is a directory to create | O(1)
        return [p for p in ops if _real(p)]  # O(n*m)
    d = _val(opts, "t", "--target-directory")  # O(len(opts))
    srcs = ops  # O(1)
    if d is not None:  # O(1)
        out = [_dir(d)] if _real(d) else []  # O(m)
    elif name == "ln" and len(ops) == 1:  # a link named after the operand, made in the working directory | O(1)
        base = os.path.basename(ops[0].rstrip("/"))  # O(m)
        out = [] if base in ("", ".", "..") else [base]  # O(1)
        srcs = []  # O(1)
    elif len(ops) >= 2:  # O(1)
        out, srcs = [ops[-1]], ops[:-1]  # O(n)
    else:  # a missing destination | O(1)
        return []  # O(1)
    if name != "mv":  # only mv removes its sources | O(1)
        srcs = []  # O(1)
    return [p for p in srcs + out if _real(p)]  # O(n*m)


def _is_link_opt(k: str) -> bool:  # O(m) | -l, -s or a (GNU-abbreviated) --link / --symbolic-link of cp
    return k in ("l", "s") or (k.startswith("--") and (len(k) >= 3 and "--link".startswith(k)
                                                        or len(k) >= 4 and "--symbolic-link".startswith(k)))  # O(m)


def link_sources(words: list[str], dyn: Sequence[bool] | None = None) -> list[str]:  # O(n*m) | the sources a link-making ln or cp -l/-s names, as written (the link's content)
    if not words:  # O(1)
        return []  # O(1)
    name = words[0].replace("\\", "/").rsplit("/", 1)[-1].removesuffix(".exe")  # O(m)
    if name not in ("ln", "cp"):  # O(1)
        return []  # O(1)
    rs = _readings(words, dyn, name) or [words]  # O(u^2 * n*m)
    if len(rs) == 1:  # O(1)
        return _link_one(words, name)  # O(n*m)
    return _union(_link_one(w, name) for w in rs)  # O(r * n*m)


def _link_one(words: list[str], name: str) -> list[str]:  # O(n*m) | link_sources for one reading
    opts, ops = _parse(words, name)  # O(n*m)
    if _has(opts, *_HELP) or (name == "cp" and not any(_is_link_opt(k) for k, _ in opts)):  # O(n*m)
        return []  # O(1)
    if _val(opts, "t", "--target-directory") is None and len(ops) >= 2:  # the last operand is the link, else all are sources | O(1)
        ops = ops[:-1]  # O(n)
    return [p for p in ops if _real(p)]  # O(n*m)


def _every(words: list[str], name: str) -> list[str]:  # O(n*m) | rm, rmdir, unlink, shred, tee, touch, truncate: every operand
    opts, ops = _parse(words, name)  # O(n*m)
    if _has(opts, *_HELP):  # O(1)
        return []  # O(1)
    return [p for p in ops if _real(p)]  # O(n*m)


def _dd(words: list[str]) -> list[str]:  # O(n*m) | each of= value
    return [w[3:] for w in words[1:] if w.startswith("of=") and _real(w[3:])]  # O(n*m)


def _rsync(words: list[str]) -> list[str]:  # O(n*m) | a local last operand
    opts, ops = _parse(words, "rsync")  # O(n*m)
    if _has(opts, *_HELP, "V") or len(ops) < 2:  # a listing writes nothing | O(1)
        return []  # O(1)
    out = [ops[-1]] if _real(ops[-1]) and not _remote(ops[-1]) else []  # O(m)
    if _has(opts, "--remove-source-files", "--remove-sent-files"):  # the sources are deleted after the transfer | O(1)
        out = [p for p in ops[:-1] if _real(p) and not _remote(p)] + out  # O(n*m)
    return out  # O(1)


def _patch(words: list[str]) -> list[str]:  # O(n*m) | -o FILE, else the file operand, else "?" (the files are named inside the patch)
    opts, ops = _parse(words, "patch")  # O(n*m)
    if _has(opts, *_HELP, "v", "--dry-run"):  # O(1)
        return []  # O(1)
    if _has(opts, "d", "--directory"):  # paths are relative to another directory | O(1)
        return ["?"]  # O(1)
    out = _val(opts, "o", "--output")  # O(len(opts))
    if out is not None:  # O(1)
        return [out] if _real(out) else []  # O(m)
    if ops:  # O(1)
        return [ops[0]] if _real(ops[0]) else []  # O(m)
    return ["?"]  # O(1)


_SED_W = re.compile(r"(?:^|[;{}\n])[ \t]*(?:\d+|\$|/(?:[^/\\\n]|\\.)*/)?(?:[ \t]*,[ \t]*(?:\d+|\$|/(?:[^/\\\n]|\\.)*/))?"
                    r"[ \t]*!?[ \t]*[wW][ \t]*([^\n]+)")  # O(1) | the w and W commands write the file named to the end of the line
_SED_SW = re.compile(r"(?:^|[;{}\n])[^;\n]*?\bs([^\w\s\\])(?:\[[^\]\n]*\]|(?!\1)[^\\\n]|\\.)*\1(?:\[[^\]\n]*\]|(?!\1)[^\\\n]|\\.)*\1[a-zA-Z0-9]*w[ \t]*([^\n]+)")  # O(1)
_SED_E = re.compile(r"(?:^|[;{}\n])[ \t]*(?:\d+|\$|/(?:[^/\\\n]|\\.)*/)?[ \t]*!?[ \t]*e[ \t]+\S|\bs([^\w\s\\])(?:\[[^\]\n]*\]|(?!\1)[^\\\n]|\\.)*\1(?:\[[^\]\n]*\]|(?!\1)[^\\\n]|\\.)*\1[a-zA-Z0-9]*e")  # O(1)


def _sed_scripts(opts: list[tuple[str, str | None]], ops: list[str]) -> tuple[list[str], list[str]]:  # O(n*m) | the script texts: every -e / --expression value, else the first operand
    sc = [v for k, v in opts if k in ("e", "--expression") and v is not None]  # O(len(opts))
    if sc:  # O(1)
        return sc, ops  # O(1)
    return ([ops[0]], ops[1:]) if ops else ([], ops)  # O(1)


def _sed_writes(opts: list[tuple[str, str | None]], ops: list[str]) -> list[str]:  # O(n*m) | files a sed script writes without -i (w, W, s///w) or "?" for e (a shell command)
    out: list[str] = []  # O(1)
    for sc in _sed_scripts(opts, ops)[0]:  # O(n)
        for rx in (_SED_W, _SED_SW):  # O(1)
            out.extend(m.group(m.lastindex or 0).strip() for m in rx.finditer(sc))  # O(m)
        if _SED_E.search(sc):  # O(m)
            out.append("?")  # O(1)
    return out  # O(1)


def _inplace(words: list[str], name: str) -> list[str]:  # O(n*m) | sed, perl: the operands after the script, only with -i
    opts, ops = _parse(words, name, permute=(name == "sed"))  # O(n*m)
    if _has(opts, *_HELP):  # O(1)
        return []  # O(1)
    wr = [p for p in _sed_writes(opts, ops) if p == "?" or _real(p)] if name == "sed" else []  # O(n*m)
    if not _has(opts, "i", "--in-place"):  # O(len(opts))
        return wr  # O(1)
    script = _has(opts, "e", "f", "--expression", "--file") if name == "sed" else _has(opts, "e", "E")  # O(len(opts))
    return wr + [p for p in (ops if script else ops[1:]) if _real(p)]  # O(n*m)


def targets(words: list[str], dyn: Sequence[bool] | None = None) -> list[str]:  # O(n*m) | the paths `words` (one simple command, decoded) writes, as written; "?" when unknown
    if not words:  # O(1)
        return []  # O(1)
    name = words[0].replace("\\", "/").rsplit("/", 1)[-1].removesuffix(".exe")  # O(m)
    if name not in COMMANDS:  # O(1)
        return []  # O(1)
    rs = _readings(words, dyn, name)  # O(u^2 * n*m)
    if rs is None:  # O(1)
        return ["?"]  # O(1)
    if len(rs) == 1:  # O(1)
        return _one(words, name)  # O(n*m)
    return _union(_one(w, name) for w in rs)  # O(r * n*m)


def _one(words: list[str], name: str) -> list[str]:  # O(n*m) | targets for one reading
    if name in ("cp", "mv", "install", "ln"):  # O(1)
        return _copy(words, name)  # O(n*m)
    if name == "dd":  # O(1)
        return _dd(words)  # O(n*m)
    if name == "rsync":  # O(1)
        return _rsync(words)  # O(n*m)
    if name == "patch":  # O(1)
        return _patch(words)  # O(n*m)
    if name in ("sed", "perl"):  # O(1)
        return _inplace(words, name)  # O(n*m)
    return _every(words, name)  # O(n*m)


_MAGIC = (b"\x7fELF", b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xce\xfa\xed\xfe", b"\xcf\xfa\xed\xfe",  # O(1)
          b"\xca\xfe\xba\xbe", b"MZ")  # O(1)


def script_text(path: str | Path, limit: int = 65536) -> tuple[str, None] | tuple[None, str]:  # O(limit) | (text, None), or (None, why): "binary", "over N characters", ...
    try:  # O(1)
        with open(path, "rb") as f:  # O(1)
            data = f.read(4 * limit + 1)  # O(limit)
    except OSError as e:  # O(1)
        return None, "unreadable: " + (e.strerror or type(e).__name__)  # O(1)
    if data.startswith(_MAGIC) or b"\x00" in data:  # O(limit)
        return None, "binary"  # O(1)
    over = "over %d characters" % limit  # O(1)
    if len(data) > 4 * limit:  # O(1)
        return None, over  # O(1)
    try:  # O(1)
        text = data.decode("utf-8")  # O(limit)
    except UnicodeDecodeError:  # O(1)
        return None, "not UTF-8 text"  # O(1)
    if len(text) > limit:  # O(1)
        return None, over  # O(1)
    return text, None  # O(1)


_LANGS = {"sh": "sh", "bash": "sh", "zsh": "sh", "ksh": "sh", "dash": "sh", "uv": "py", "node": "js", "nodejs": "js",  # O(1)
          "bun": "js", "perl": "pl", "ruby": "rb", "php": "php"}  # O(1)


def script_lang(text: str) -> tuple[str | None, str]:  # O(m) | (language, interpreter name) from the first line: sh, py, js, pl, rb, php; None if unknown
    first = text.split("\n", 1)[0]  # O(m)
    if not first.startswith("#!"):  # O(1)
        return "sh", "sh"  # O(1)
    words = first[2:].split()  # O(m)
    if not words:  # O(1)
        return None, ""  # O(1)
    name = words[0].rsplit("/", 1)[-1]  # O(m)
    if name == "env":  # O(1)
        name, i = "", 1  # O(1)
        while i < len(words):  # O(m)
            w = words[i]  # O(1)
            i += 1  # O(1)
            if w == "-u" or w == "--unset":  # O(1)
                i += 1  # O(1)
            elif w.startswith("-") or re.match(r"[A-Za-z_]\w*=", w):  # O(1)
                continue  # O(1)
            else:  # O(1)
                name = w.rsplit("/", 1)[-1]  # O(1)
                break  # O(1)
        if not name:  # O(1)
            return None, ""  # O(1)
    if name.startswith(("python", "pypy")):  # O(1)
        return "py", name  # O(1)
    return _LANGS.get(name), name  # O(1)


def session_start(transcript: str | Path | None) -> float | None:  # O(1) | epoch seconds: the earlier of the file's birth time and its first timestamp
    if not transcript:  # O(1)
        return None  # O(1)
    try:  # O(1)
        st = os.stat(transcript)  # O(1)
        with open(transcript, "rb") as f:  # O(1)
            head = f.read(65536)  # O(1)
    except OSError:  # O(1)
        return None  # O(1)
    found: list[float] = []  # O(1)
    birth = getattr(st, "st_birthtime", None)  # O(1)
    if birth is not None:  # O(1)
        found.append(birth)  # O(1)
    for line in head.decode("utf-8", "replace").split("\n"):  # O(1)
        try:  # O(1)
            rec = json.loads(line)  # O(1)
            stamp = rec["timestamp"]  # O(1)
            when = datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00"))  # O(1)
            if when.tzinfo is None:  # O(1)
                when = when.replace(tzinfo=datetime.timezone.utc)  # O(1)
            found.append(when.timestamp())  # O(1)
            break  # O(1)
        except (ValueError, KeyError, TypeError, AttributeError):  # O(1)
            continue  # O(1)
    return min(found) if found else None  # O(1)
