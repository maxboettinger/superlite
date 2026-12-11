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
from __future__ import annotations

import datetime
import json
import os
import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence
    from pathlib import Path

COMMANDS = frozenset({"cp", "mv", "rm", "rmdir", "unlink", "shred", "tee", "install", "ln", "touch", "dd",
                      "truncate", "rsync", "patch", "sed", "perl"})

# per command: short options taking a value (the rest of the cluster, else the next word), short options taking
# only the rest of the cluster (sed/perl -i[SUFFIX]), long options taking a value (--name=V or --name V)
_RSYNC = frozenset({"--rsh", "--rsync-path", "--exclude", "--include", "--exclude-from", "--include-from",
                    "--files-from", "--filter", "--port", "--bwlimit", "--backup-dir", "--suffix", "--temp-dir",
                    "--partial-dir", "--log-file", "--log-file-format", "--link-dest", "--compare-dest",
                    "--copy-dest", "--timeout", "--contimeout", "--address", "--sockopts", "--max-size",
                    "--min-size", "--modify-window", "--chmod", "--chown", "--usermap", "--groupmap",
                    "--read-batch", "--write-batch", "--only-write-batch", "--password-file", "--out-format",
                    "--info", "--debug", "--iconv", "--checksum-choice", "--compress-level", "--compress-choice",
                    "--block-size", "--skip-compress", "--remote-option", "--max-delete", "--stop-after",
                    "--stop-at", "--outbuf", "--protocol"})
_PATCH = frozenset({"--backup-prefix", "--directory", "--input", "--output", "--strip", "--reject-file",
                    "--version-control", "--suffix", "--prefix", "--basename-prefix", "--reject-format", "--fuzz",
                    "--get", "--read-only", "--debug"})
_SPEC = {
    "cp": ("tS", "", frozenset({"--target-directory", "--suffix", "--no-preserve", "--sparse"})),
    "mv": ("tS", "", frozenset({"--target-directory", "--suffix"})),
    "install": ("mgoStBf", "", frozenset({"--mode", "--group", "--owner", "--suffix", "--target-directory",
                                          "--strip-program"})),
    "ln": ("St", "", frozenset({"--suffix", "--target-directory"})),
    "rm": ("", "", frozenset()),
    "rmdir": ("", "", frozenset()),
    "unlink": ("", "", frozenset()),
    "tee": ("", "", frozenset()),
    "shred": ("ns", "", frozenset({"--iterations", "--size", "--random-source"})),
    "touch": ("dtrA", "", frozenset({"--date", "--reference", "--time"})),
    "truncate": ("sr", "", frozenset({"--size", "--reference"})),
    "rsync": ("efBMT@", "", _RSYNC),
    "patch": ("BdDFgiopVrxzY", "", _PATCH),
    "sed": ("efl", "i", frozenset({"--expression", "--file", "--line-length"})),
    "perl": ("eE", "iIMmxdDFCV", frozenset()),
}
_HELP = ("--help", "--version")


def _parse(words: list[str], name: str, permute: bool = True, slots: list[int] | None = None) -> tuple[list[tuple[str, str | None]], list[str]]:  # (opts [(name, value or None)], operands); short names are bare chars
    sv, sr, lv = _SPEC[name]
    opts: list[tuple[str, str | None]] = []
    ops: list[str] = []
    end = False
    i, n = 1, len(words)
    while i < n:
        w = words[i]
        i += 1
        if end or len(w) < 2 or w[0] != "-":  # an operand (a lone "-" too)
            if slots is not None and not end:  # an operand where an option may stand
                slots.append(i - 1)
            ops.append(w)
            end = end or not permute
            continue
        if w == "--":
            end = True
            continue
        if slots is not None:  # an option word
            slots.append(i - 1)
        if w[1] == "-":
            key, eq, val = w.partition("=")
            if eq:
                opts.append((key, val))
            elif key in lv and i < n:
                opts.append((key, words[i]))
                i += 1
            else:
                opts.append((key, None))
            continue
        j = 1  # a cluster of short options
        while j < len(w):
            c = w[j]
            j += 1
            if c in sv:  # the rest of the cluster is the value, else the next word
                if j < len(w):
                    opts.append((c, w[j:]))
                elif i < n:
                    opts.append((c, words[i]))
                    i += 1
                else:
                    opts.append((c, None))
                break
            if c in sr:  # the rest of the cluster is a suffix (sed -i'' on BSD takes an empty next word)
                opts.append((c, w[j:]))
                if j >= len(w) and name == "sed" and i < n and words[i] == "":
                    i += 1
                break
            opts.append((c, None))
    return opts, ops


# per command: the bare options an unknown word in option position may be (#727)
_MAY_BE = {"sed": ("-i", "-e1"), "perl": ("-i", "-e1"), "cp": ("-t", "-s"), "mv": ("-t",), "ln": ("-t",),
           "install": ("-t", "-d"), "rsync": ("--remove-source-files",)}
_MAX_UNKNOWN = 8  # more unknown option words than this: the target is unknown


def _unknown(w: str, d: bool) -> bool:  # a word the guard cannot read that may be an option: "?", or (dynamic) an expansion first or in an option's name
    if w == "?":
        return True
    if not d or not w:
        return False
    head = w.partition("=")[0]
    return w[0] in "$`" or (w[0] == "-" and ("$" in head or "`" in head))


def _slots(words: list[str], dyn: Sequence[bool], name: str) -> list[int]:  # indices of the unknown words _parse reads where an option may stand
    pos = []
    _parse(words, name, permute=(name != "perl"), slots=pos)
    return [k for k in pos if _unknown(words[k], k < len(dyn) and dyn[k])]


def _readings(words: list[str], dyn: Sequence[bool] | None, name: str) -> list[list[str]] | None:  # word lists: as written, then each unknown option word as each _MAY_BE option, alone and with a second; None over _MAX_UNKNOWN
    may = _MAY_BE.get(name, ())
    dyn = list(dyn) if dyn is not None else []
    first = _slots(words, dyn, name) if may else []
    if len(first) > _MAX_UNKNOWN:
        return None
    out = [words]
    for k in first:
        for o in may:
            w1 = words[:k] + [o] + words[k + 1:]
            out.append(w1)
            for j in _slots(w1, dyn[:k] + [False] + dyn[k + 1:], name):
                for o2 in may:
                    out.append(w1[:j] + [o2] + w1[j + 1:])
    return out


def _union(lists: Iterable[list[str]]) -> list[str]:  # the items of every list, first-seen order, no repeats
    out = []
    for ts in lists:
        for t in ts:
            if t not in out:
                out.append(t)
    return out


def _has(opts: list[tuple[str, str | None]], *names: str) -> bool:
    return any(k in names for k, _ in opts)


def _val(opts: list[tuple[str, str | None]], *names: str) -> str | None:  # the last value of any of the options, or None
    found = None
    for k, v in opts:
        if k in names and v is not None:
            found = v
    return found


def _real(p: str) -> bool:  # a word that names a file (/dev/../x leaves /dev)
    return bool(p) and p != "-" and (not p.startswith("/dev/") or ".." in p.replace("\\", "/").split("/"))


def _dir(d: str) -> str:
    return d if d.endswith("/") else d + "/"


def _remote(p: str) -> bool:  # an rsync operand on another host (host:path, host::module, rsync://), not a drive letter
    if p.startswith("rsync://"):
        return True
    k = p.find(":")
    if k < 0 or "/" in p[:k]:
        return False
    return not (k == 1 and p[0].isalpha())


def _copy(words: list[str], name: str) -> list[str]:  # cp, mv, install, ln
    opts, ops = _parse(words, name)
    if _has(opts, *_HELP):
        return []
    if name == "install" and _has(opts, "d", "--directory"):  # every operand is a directory to create
        return [p for p in ops if _real(p)]
    d = _val(opts, "t", "--target-directory")
    srcs = ops
    if d is not None:
        out = [_dir(d)] if _real(d) else []
    elif name == "ln" and len(ops) == 1:  # a link named after the operand, made in the working directory
        base = os.path.basename(ops[0].rstrip("/"))
        out = [] if base in ("", ".", "..") else [base]
        srcs = []
    elif len(ops) >= 2:
        out, srcs = [ops[-1]], ops[:-1]
    else:  # a missing destination
        return []
    if name != "mv":  # only mv removes its sources
        srcs = []
    return [p for p in srcs + out if _real(p)]


def _is_link_opt(k: str) -> bool:  # -l, -s or a (GNU-abbreviated) --link / --symbolic-link of cp
    return k in ("l", "s") or (k.startswith("--") and (len(k) >= 3 and "--link".startswith(k)
                                                        or len(k) >= 4 and "--symbolic-link".startswith(k)))


def link_sources(words: list[str], dyn: Sequence[bool] | None = None) -> list[str]:  # the sources a link-making ln or cp -l/-s names, as written (the link's content)
    if not words:
        return []
    name = words[0].replace("\\", "/").rsplit("/", 1)[-1].removesuffix(".exe")
    if name not in ("ln", "cp"):
        return []
    rs = _readings(words, dyn, name) or [words]
    if len(rs) == 1:
        return _link_one(words, name)
    return _union(_link_one(w, name) for w in rs)


def _link_one(words: list[str], name: str) -> list[str]:  # link_sources for one reading
    opts, ops = _parse(words, name)
    if _has(opts, *_HELP) or (name == "cp" and not any(_is_link_opt(k) for k, _ in opts)):
        return []
    if _val(opts, "t", "--target-directory") is None and len(ops) >= 2:  # the last operand is the link, else all are sources
        ops = ops[:-1]
    return [p for p in ops if _real(p)]


def _every(words: list[str], name: str) -> list[str]:  # rm, rmdir, unlink, shred, tee, touch, truncate: every operand
    opts, ops = _parse(words, name)
    if _has(opts, *_HELP):
        return []
    return [p for p in ops if _real(p)]


def _dd(words: list[str]) -> list[str]:  # each of= value
    return [w[3:] for w in words[1:] if w.startswith("of=") and _real(w[3:])]


def _rsync(words: list[str]) -> list[str]:  # a local last operand
    opts, ops = _parse(words, "rsync")
    if _has(opts, *_HELP, "V") or len(ops) < 2:  # a listing writes nothing
        return []
    out = [ops[-1]] if _real(ops[-1]) and not _remote(ops[-1]) else []
    if _has(opts, "--remove-source-files", "--remove-sent-files"):  # the sources are deleted after the transfer
        out = [p for p in ops[:-1] if _real(p) and not _remote(p)] + out
    return out


def _patch(words: list[str]) -> list[str]:  # -o FILE, else the file operand, else "?" (the files are named inside the patch)
    opts, ops = _parse(words, "patch")
    if _has(opts, *_HELP, "v", "--dry-run"):
        return []
    if _has(opts, "d", "--directory"):  # paths are relative to another directory
        return ["?"]
    out = _val(opts, "o", "--output")
    if out is not None:
        return [out] if _real(out) else []
    if ops:
        return [ops[0]] if _real(ops[0]) else []
    return ["?"]


_SED_W = re.compile(r"(?:^|[;{}\n])[ \t]*(?:\d+|\$|/(?:[^/\\\n]|\\.)*/)?(?:[ \t]*,[ \t]*(?:\d+|\$|/(?:[^/\\\n]|\\.)*/))?"
                    r"[ \t]*!?[ \t]*[wW][ \t]*([^\n]+)")  # the w and W commands write the file named to the end of the line
_SED_SW = re.compile(r"(?:^|[;{}\n])[^;\n]*?\bs([^\w\s\\])(?:\[[^\]\n]*\]|(?!\1)[^\\\n]|\\.)*\1(?:\[[^\]\n]*\]|(?!\1)[^\\\n]|\\.)*\1[a-zA-Z0-9]*w[ \t]*([^\n]+)")
_SED_E = re.compile(r"(?:^|[;{}\n])[ \t]*(?:\d+|\$|/(?:[^/\\\n]|\\.)*/)?[ \t]*!?[ \t]*e[ \t]+\S|\bs([^\w\s\\])(?:\[[^\]\n]*\]|(?!\1)[^\\\n]|\\.)*\1(?:\[[^\]\n]*\]|(?!\1)[^\\\n]|\\.)*\1[a-zA-Z0-9]*e")


def _sed_scripts(opts: list[tuple[str, str | None]], ops: list[str]) -> tuple[list[str], list[str]]:  # the script texts: every -e / --expression value, else the first operand
    sc = [v for k, v in opts if k in ("e", "--expression") and v is not None]
    if sc:
        return sc, ops
    return ([ops[0]], ops[1:]) if ops else ([], ops)


def _sed_writes(opts: list[tuple[str, str | None]], ops: list[str]) -> list[str]:  # files a sed script writes without -i (w, W, s///w) or "?" for e (a shell command)
    out: list[str] = []
    for sc in _sed_scripts(opts, ops)[0]:
        for rx in (_SED_W, _SED_SW):
            out.extend(m.group(m.lastindex or 0).strip() for m in rx.finditer(sc))
        if _SED_E.search(sc):
            out.append("?")
    return out


def _inplace(words: list[str], name: str) -> list[str]:  # sed, perl: the operands after the script, only with -i
    opts, ops = _parse(words, name, permute=(name == "sed"))
    if _has(opts, *_HELP):
        return []
    wr = [p for p in _sed_writes(opts, ops) if p == "?" or _real(p)] if name == "sed" else []
    if not _has(opts, "i", "--in-place"):
        return wr
    script = _has(opts, "e", "f", "--expression", "--file") if name == "sed" else _has(opts, "e", "E")
    return wr + [p for p in (ops if script else ops[1:]) if _real(p)]


def targets(words: list[str], dyn: Sequence[bool] | None = None) -> list[str]:  # the paths `words` (one simple command, decoded) writes, as written; "?" when unknown
    if not words:
        return []
    name = words[0].replace("\\", "/").rsplit("/", 1)[-1].removesuffix(".exe")
    if name not in COMMANDS:
        return []
    rs = _readings(words, dyn, name)
    if rs is None:
        return ["?"]
    if len(rs) == 1:
        return _one(words, name)
    return _union(_one(w, name) for w in rs)


def _one(words: list[str], name: str) -> list[str]:  # targets for one reading
    if name in ("cp", "mv", "install", "ln"):
        return _copy(words, name)
    if name == "dd":
        return _dd(words)
    if name == "rsync":
        return _rsync(words)
    if name == "patch":
        return _patch(words)
    if name in ("sed", "perl"):
        return _inplace(words, name)
    return _every(words, name)


_MAGIC = (b"\x7fELF", b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xce\xfa\xed\xfe", b"\xcf\xfa\xed\xfe",
          b"\xca\xfe\xba\xbe", b"MZ")


def script_text(path: str | Path, limit: int = 65536) -> tuple[str, None] | tuple[None, str]:  # (text, None), or (None, why): "binary", "over N characters", ...
    try:
        with open(path, "rb") as f:
            data = f.read(4 * limit + 1)
    except OSError as e:
        return None, "unreadable: " + (e.strerror or type(e).__name__)
    if data.startswith(_MAGIC) or b"\x00" in data:
        return None, "binary"
    over = "over %d characters" % limit
    if len(data) > 4 * limit:
        return None, over
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None, "not UTF-8 text"
    if len(text) > limit:
        return None, over
    return text, None


_LANGS = {"sh": "sh", "bash": "sh", "zsh": "sh", "ksh": "sh", "dash": "sh", "uv": "py", "node": "js", "nodejs": "js",
          "bun": "js", "perl": "pl", "ruby": "rb", "php": "php"}


def script_lang(text: str) -> tuple[str | None, str]:  # (language, interpreter name) from the first line: sh, py, js, pl, rb, php; None if unknown
    first = text.split("\n", 1)[0]
    if not first.startswith("#!"):
        return "sh", "sh"
    words = first[2:].split()
    if not words:
        return None, ""
    name = words[0].rsplit("/", 1)[-1]
    if name == "env":
        name, i = "", 1
        while i < len(words):
            w = words[i]
            i += 1
            if w == "-u" or w == "--unset":
                i += 1
            elif w.startswith("-") or re.match(r"[A-Za-z_]\w*=", w):
                continue
            else:
                name = w.rsplit("/", 1)[-1]
                break
        if not name:
            return None, ""
    if name.startswith(("python", "pypy")):
        return "py", name
    return _LANGS.get(name), name


def session_start(transcript: str | Path | None) -> float | None:  # epoch seconds: the earlier of the file's birth time and its first timestamp
    if not transcript:
        return None
    try:
        st = os.stat(transcript)
        with open(transcript, "rb") as f:
            head = f.read(65536)
    except OSError:
        return None
    found: list[float] = []
    birth = getattr(st, "st_birthtime", None)
    if birth is not None:
        found.append(birth)
    for line in head.decode("utf-8", "replace").split("\n"):
        try:
            rec = json.loads(line)
            stamp = rec["timestamp"]
            when = datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            if when.tzinfo is None:
                when = when.replace(tzinfo=datetime.timezone.utc)
            found.append(when.timestamp())
            break
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    return min(found) if found else None
