#!/usr/bin/env python3
"""Automatic placement of fleet workers (#919): which machine, this one or a saved Herdr machine, a new worker starts on.

`room(sd)` runs the `remote_room` command of `<home>/machine.json` (cached in `<sd>/room.json` for 60 s) and maps its machines to
`{"local": {...}, "<label>": {"state", "room"}}`; any failure means `{"local": unknown}`. `choose(sd, role, project)` returns a machine label or None (local):
a remote scores its room minus its live workers minus a margin (`remote_margin` of machine.json, an int, default 2), local scores its room minus its live workers, ties go local.
`skip(sd, label, why)` keeps a machine out of placement for some minutes; `set_mode(sd, "local"|"spread")` is the `placement` key of fleet.json.
A failure here never raises: it means local.
A research worker whose brief names a path from the lead brief's research line (`brief_rules.research_reads`) stays local; without the brief, every research worker of such a lead does (#1111).
A brief that names git-ignored files (its `Output:` path, read as spawn reads it with `fleet.labels.output_line`, the first labelled line (#1400), or an existing file it reads), or a run folder outside the project, keeps its worker local: a remote tree neither carries nor brings them back (`local_only`, #1177).
A write worker under `"lock": false` is probed for the first words of test_file and setup only and stays local (LOCK_LINE) without a test_file or when every remote lacks a word (#1362); otherwise a remote is chosen for it only after `command -v` finds the first word of test, test_file and setup there (cached in `<sd>/probe.json`) (#1265). test-cmd.json `"platform"` keeps a write worker off a remote whose `uname -s` is not listed (#1265).
A project keeps machines out of its fleet with `.superlite/placement.json` `{"exclude": ["<label>", ...]}` (the project's and, from a linked worktree, the main checkout's; a malformed file keeps every worker local) (#1096).
"""
from __future__ import annotations
from superlite.core.harness import PLUGIN_ROOT
import json
import os
import platform
import re
import secrets
import shlex
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from superlite.fleet import labels as _fleet_labels  # noqa: E402
from superlite.fleet import state as fs  # noqa: E402
from superlite.backends import herdr as hc  # noqa: E402
from superlite.core import jsonfile  # noqa: E402
from superlite.core import state  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence
    from contextlib import AbstractContextManager

MARGIN = 2  # a remote must beat local by this much: the push and the pull cost something
TIMEOUT = 20  # seconds for the room command
LIVE = ("ready", "busy", "starting")
ROLES = ("implementer", "fixer", "package-reviewer", "final-reviewer", "research")  # roles that may run remote
PAIR_MINUTES = 15.0  # a signed-out (machine, account) pair stays out this long
MODES = ("spread", "local")
GIT_TIMEOUT_S = 10  # seconds for git check-ignore
NAMED = re.compile(r"(?<![^\s`'\"(\[{<=,>])(?:file://)?((?:~/|/|\.{1,2}/)?[\w.@%+#~-]+(?:/[\w.@%+#~-]+)+)")
UNKNOWN = {"local": {"state": "unknown", "room": None}}
WRITE_ROLES = ("implementer", "fixer", "package-reviewer")  # roles that run the test command
PROBE_KEYS = ("test", "test_file", "setup")  # the test-cmd.json commands whose first word a remote needs
LOCK_KEYS = ("test_file", "setup")  # the commands a write worker runs when test-cmd.json's `test` goes through another machine (#1362)
PROBE_TTL = 3600.0  # seconds a probe answer is reused
PROBE_ERROR_TTL = 600.0  # seconds a failed probe is reused
PROBE_S = 20  # seconds for the answer of the remote probe
PROBE_POLL_S = 1.0  # seconds between two reads of that answer
LOCK_LINE = 'placement: {role} worker stays local: test-cmd.json sets "lock": false, so its test command runs through another machine and may not start on a remote one (#1265)'

PLATFORM_LINE = 'placement: {role} worker stays local: test-cmd.json "platform" must be an OS name or a list of them, like "darwin" (#1265)'


def platforms(cfg: dict[str, Any]) -> tuple[str, ...] | None:  # the OS names of test-cmd.json "platform" (lowercase, macos is darwin), None when unset; ValueError when malformed
    raw = cfg.get("platform")
    if raw is None:
        return None
    items = [raw] if isinstance(raw, str) else raw
    if not isinstance(items, list) or not items or not all(isinstance(x, str) and x.strip() for x in items):
        raise ValueError("platform must be an OS name or a non-empty list of them")
    names = {"darwin" if x.strip().lower() == "macos" else x.strip().lower() for x in items}
    return tuple(sorted(names))


def _this_os() -> str:  # this machine's OS name (a function, so probe's `platform` parameter does not hide the module)
    return platform.system()


def _machine_cfg(key: str) -> list[str] | None:  # an argv list of machine.json or None
    v = jsonfile.read_object(state.home() / "machine.json").get(key)
    return list(v) if isinstance(v, list) and v and all(isinstance(x, str) for x in v) else None


def _margin() -> int:  # remote_margin of machine.json, an int (negative allowed); anything else means MARGIN
    v = jsonfile.read_object(state.home() / "machine.json").get("remote_margin")
    return v if isinstance(v, int) and not isinstance(v, bool) else MARGIN


def _local_names() -> set[str]:
    try:
        h = socket.gethostname().strip().lower()
    except OSError:
        return set()
    return {h, h.split(".")[0]} - {""}


def _write(p: str | Path, data: object) -> None:  # replace a json file whole through a temp file in its folder, so a reader sees the old or the new content
    jsonfile.write_atomic(p, json.dumps(data), mode=0o600, mkdir=False)


def _lock(sd: str | Path) -> AbstractContextManager[None]:  # wait: its own lock file, so a caller holding fs.locked(sd) cannot deadlock here
    return jsonfile.locked(Path(sd) / "room-skip.json.lock")


def _fetch() -> dict[str, Any] | None:  # the mapped room of one command run, or None
    argv = _machine_cfg("remote_room")
    if not argv:
        return None
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=TIMEOUT)
        if r.returncode != 0:
            return None
        rows = json.loads(r.stdout)["machines"]
        names, out = _local_names(), {}
        for row in rows:
            name = str(row["name"])
            room = row.get("room")
            out["local" if name.lower() in names else name] = {"state": str(row.get("state", "unknown")), "room": room if isinstance(room, (int, float)) else None}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
        return None
    out.setdefault("local", dict(UNKNOWN["local"]))
    return out


def room(sd: str | Path, ttl: float = 60.0, now: float | None = None) -> dict[str, Any]:
    now = time.time() if now is None else now
    cache = Path(sd) / "room.json"
    c = jsonfile.read_object(cache)
    if isinstance(c.get("room"), dict) and isinstance(c.get("at"), (int, float)) and 0 <= now - c["at"] < ttl:
        return c["room"]
    got = _fetch()
    if got is None:
        return {"local": dict(UNKNOWN["local"])}
    try:
        _write(cache, {"at": now, "room": got})
    except OSError:
        pass
    return got


def enabled(sd: str | Path) -> bool:
    mode: object = fs.load(sd).get("placement")
    return bool(_machine_cfg("remote_room") and _machine_cfg("remote_tree")) and mode != "local"


def set_mode(sd: str | Path, mode: str) -> None:
    if mode not in MODES:
        raise ValueError("placement mode must be one of %s, not %r" % (", ".join(MODES), mode))
    with fs.locked(sd):
        data = fs.load(sd)
        data["placement"] = mode
        fs.save(sd, data)


def _skips(sd: str | Path) -> dict[str, Any]:
    return jsonfile.read_object(Path(sd) / "room-skip.json")


def signed_out_pairs(sd: str | Path, label: str, now: float | None = None) -> set[str]:  # accounts recorded signed out on a machine and not yet expired
    now = time.time() if now is None else now
    accs = (_skips(sd).get(label) or {}).get("accounts")
    return {a for a, t in accs.items() if isinstance(t, (int, float)) and t > now} if isinstance(accs, dict) else set()


def skip(sd: str | Path, label: str, why: str, minutes: float = 10.0, now: float | None = None) -> None:  # a sign-in reason skips the (machine, account) pair, any other reason the machine
    from superlite.fleet import remote_account as fra  # noqa: PLC0415
    now = time.time() if now is None else now
    name, named = fra.signed_out_account(why), False
    try:
        with _lock(sd):  # the read-modify-write of two parallel rounds must not drop an entry
            d = _skips(sd)
            prev = d.get(label)
            old = prev if isinstance(prev, dict) else {}
            if name:
                acc = old.get("accounts")
                accs = acc if isinstance(acc, dict) else {}
                named = name not in accs
                d[label] = {**old, "accounts": {**accs, name: now + PAIR_MINUTES * 60}}
            else:
                d[label] = {**old, "until": now + minutes * 60, "why": why}
            _write(Path(sd) / "room-skip.json", d)
    except OSError:
        return
    if named:
        print(f"placement: account {name} is signed out on {label}; {label} stays in placement with its other accounts; "
              f"sign {name} in there once (claude, then /login)", file=sys.stderr)


def skip_gone(sd: str | Path, label: str, wids: Sequence[str], now: float | None = None, minutes: float = 10.0) -> str:  # skip a machine whose worker panes vanished before their reports (#1292); the notice line
    skip(sd, label, "panes of " + " ".join(wids) + " vanished", minutes=minutes, now=now)
    return f"placement: {label} skipped for {int(minutes)} min: panes of {' '.join(wids)} vanished before their reports"


def _swift(project: str | Path) -> bool:
    p = Path(project)
    try:
        if (p / "Package.swift").exists() or any(c.suffix in (".xcodeproj", ".xcworkspace") for c in p.iterdir()):
            return True
    except OSError:
        return False
    language: object = jsonfile.read_object(p / ".superlite" / "test-cmd.json").get("language")
    return language == "swift"


def _run_file(out: list[Path], sd: str | Path | None) -> list[Path]:  # OUT plus the run folder's placement.json unless it is already listed
    if sd is not None:
        f = Path(sd) / "placement.json"
        if f.resolve() not in {x.resolve() for x in out}:
            out.append(f)
    return out


def config_files(project: str | Path, sd: str | Path | None = None) -> list[Path]:  # the project's placement.json, then the main checkout's when project is a linked worktree, then the run folder's
    p = Path(project)
    out = [p / ".superlite" / "placement.json"]
    try:
        r = subprocess.run(["git", "-C", str(p), "rev-parse", "--path-format=absolute", "--git-common-dir"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return _run_file(out, sd)
    if r.returncode != 0 or not r.stdout.strip():
        return _run_file(out, sd)
    main = Path(r.stdout.strip()).parent
    if main.resolve() != p.resolve():
        out.append(main / ".superlite" / "placement.json")
    return _run_file(out, sd)


def excluded(project: str | Path, sd: str | Path | None = None) -> tuple[set[str], list[Path], str | None]:  # (excluded names, config files that exist, first error or None)
    names: set[str] = set()
    files: list[Path] = []
    err: str | None = None
    for path in config_files(project, sd):
        if not path.exists():
            continue
        files.append(path)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except OSError:
            err = err or f"{path}: unreadable"
            continue
        except ValueError:
            err = err or f"{path}: not valid JSON"
            continue
        if not isinstance(data, dict):
            err = err or f"{path}: not a JSON object"
            continue
        items = data.get("exclude", [])
        if not isinstance(items, list) or not all(isinstance(i, str) and i.strip() for i in items):
            err = err or f"{path}: exclude must be a list of machine names"
            continue
        names |= {i.strip().lower() for i in items}
    return names, files, err


def add_excluded(sd: str | Path, labels: Iterable[str]) -> tuple[Path, list[str]]:  # add LABELS to the run folder's placement.json exclude list -> (file, the whole list); ValueError when the file is not usable
    path = Path(sd) / "placement.json"
    data = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except OSError as e:
            raise ValueError(f"{path}: unreadable") from e
        except ValueError as e:
            raise ValueError(f"{path}: not JSON") from e
        if not isinstance(data, dict):
            raise ValueError(f"{path}: not a JSON object")
    items = data.get("exclude", [])
    if not isinstance(items, list) or not all(isinstance(i, str) and i.strip() for i in items):
        raise ValueError(f"{path}: exclude must be a list of machine names")
    out: list[str] = [i.strip().lower() for i in items]
    for label in labels:
        name = label.strip().lower()
        if name and not is_excluded(name, set(out)):
            out.append(name)
    Path(sd).mkdir(parents=True, exist_ok=True)
    _write(path, {**data, "exclude": out})
    return path, out


def is_excluded(label: str, names: Iterable[str]) -> bool:
    return label.strip().lower().split(".")[0] in {n.split(".")[0] for n in names}


def machine_refusal(project: str | Path, machine: str | None, sd: str | Path | None = None) -> str | None:  # why an explicit --machine is refused, or None
    if not machine or machine == "local":
        return None
    names, files, err = excluded(project, sd)
    if err:
        return f"error: {err}; fix it before a remote spawn (#1096)"
    if is_excluded(machine, names):
        return f"error: machine {machine} is excluded from this project's fleet by {', '.join(str(f) for f in files)}; drop --machine or pass --machine local (#1096)"
    return None


def _live(sd: str | Path) -> dict[str | None, int]:  # live workers per machine, None key = local
    out: dict[str | None, int] = {}
    for w in fs.load(sd).get("workers", {}).values():
        if isinstance(w, dict) and w.get("state") in LIVE:
            out[w.get("machine") or None] = out.get(w.get("machine") or None, 0) + 1
    return out


def research_local(sd: str | Path, project: str | Path, brief: str | Path | None = None) -> bool:  # True when a research worker may need a read-only reference path only this machine has (#1111)
    try:
        from superlite.fleet import brief_rules  # noqa: PLC0415
        reads = [Path(x).resolve() for x in brief_rules.research_reads(Path(sd))]
    except Exception:  # a failing reader means no reads
        reads = []
    if not reads:
        return False
    if brief is None:
        return True
    try:
        from superlite.workflow import briefs as workflow_briefs  # noqa: PLC0415
        text = Path(brief).read_text(encoding="utf-8", errors="replace")
        for t in workflow_briefs.brief_outside(text, project, sd):
            p = Path(workflow_briefs.local_path(t, project)).resolve()
            if any(p == r or r in p.parents for r in reads):
                return True
    except Exception:  # an unreadable brief or a failing helper means local
        return True
    return False


def _unfenced(text: str) -> str:  # TEXT without fenced code blocks
    keep: list[str] = []
    fence: tuple[str, int] | None = None
    for line in text.splitlines(keepends=True):
        s = line.strip()
        if fence is None:
            if s.startswith("```") or s.startswith("~~~"):
                fence = (s[0], len(s) - len(s.lstrip(s[0])))
            else:
                keep.append(line)
        elif s.startswith(fence[0] * fence[1]) and not s.strip(fence[0]):
            fence = None
    return "".join(keep)


def _resolve(tok: str, project: str | Path) -> Path:
    p = os.path.expanduser(tok)
    return Path(p if os.path.isabs(p) else os.path.join(str(project), p)).resolve()


def local_only(sd: str | Path, project: str | Path, brief: str | Path) -> list[str]:  # paths a brief names that a remote tree neither carries nor brings back (#1177)
    try:
        text = Path(brief).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return [str(brief)]
    try:
        b = Path(brief).resolve()
        own = {b} | ({b.with_name("review-packet-tests.md").resolve()} if b.name == "review-packet.md" else set())
        toks = [_fleet_labels.output_line(text)[0] or ""]  # the path spawn reads
        for m in NAMED.finditer(_unfenced(text)):
            tok = m.group(1).rstrip(".")
            if tok and os.path.isfile(_resolve(tok, project)):
                toks.append(tok)
        proj, sdr, cands = Path(project).resolve(), Path(sd).resolve(), []
        for tok in toks:
            if not tok:
                continue
            p = _resolve(tok, project)
            if p not in own and p not in cands:
                cands.append(p)
        inside = [p for p in cands if p == proj or proj in p.parents]
        ignored: set[str] = set()  # only read for a path inside, which sets it first
        if inside:
            rels = [p.relative_to(proj).as_posix() for p in inside]
            try:
                r = subprocess.run(["git", "-C", str(proj), "check-ignore", "--stdin", "-z"], input="\0".join(rels) + "\0", capture_output=True, text=True, timeout=GIT_TIMEOUT_S)
                ignored = {x for x in r.stdout.split("\0") if x} if r.returncode == 0 else (set() if r.returncode == 1 else set(rels))
            except (OSError, subprocess.SubprocessError):
                ignored = set(rels)
        out: list[str] = []
        for p in cands:
            if p in inside:
                rel = p.relative_to(proj).as_posix()
                if rel in ignored:
                    out.append(rel)
            elif sdr == p or sdr in p.parents:
                out.append(str(p))
        return out
    except Exception:  # never raises: a failure keeps the worker local
        return [str(brief)]


def test_cmd(sd: str | Path, project: str | Path) -> dict[str, Any]:  # the run folder's test-cmd.json, else the project's (the file a remote worker gets); {} when unreadable or not an object
    p = Path(sd) / "test-cmd.json"
    return jsonfile.read_object(p if p.exists() else Path(project) / ".superlite" / "test-cmd.json")


def platform_cfg(sd: str | Path, project: str | Path) -> dict[str, Any]:  # {"platform": v} from the first test-cmd.json with that key (the run folder's, the project's, the main checkout's when the project is a linked worktree, #638), else {}
    for p in (Path(sd) / "test-cmd.json", Path(project) / ".superlite" / "test-cmd.json"):
        cfg = jsonfile.read_object(p)
        if "platform" in cfg:
            return {"platform": cfg["platform"]}
    from superlite.core import git as core_git  # noqa: PLC0415
    main = core_git._main_checkout_root(Path(project))  # the main checkout's file, looked up only when the two above lack the key
    cfg = jsonfile.read_object(main / ".superlite" / "test-cmd.json") if main else {}
    return {"platform": cfg["platform"]} if "platform" in cfg else {}


def probe_words(sd: str | Path, project: str | Path, keys: Iterable[str] = PROBE_KEYS) -> list[str]:  # the first words of the test commands that a remote machine has to provide itself
    cfg, words = test_cmd(sd, project), set()
    mapped = (project, sd, PLUGIN_ROOT)  # folders a remote worker gets under another path
    roots = {r for f in mapped for r in (Path(os.path.abspath(f)), Path(f).resolve())}
    for key in keys:
        v = cfg.get(key)
        if not isinstance(v, str) or not v:
            continue
        try:
            lex = shlex.shlex(v, posix=True, punctuation_chars=True)
            lex.whitespace_split = True
            toks = list(lex)
        except ValueError:  # an unbalanced quote
            toks = v.split()
        word = next((t for t in toks if not re.match(r"[A-Za-z_][A-Za-z0-9_]*=", t)), "")
        if not re.fullmatch(r"[\w.@%+~/-]+", word):
            continue
        if "/" in word:
            if not word.startswith(("/", "~/")):  # relative to the tree
                continue
            full = os.path.expanduser(word)
            if any(p == r or r in p.parents for p in (Path(os.path.abspath(full)), Path(full).resolve()) for r in roots):
                continue
        words.add(word)
    return sorted(words)


def _probe_remote(label: str, words: list[str]) -> tuple[list[str], str]:  # (the words `command -v` does not find on the machine, its `uname -s`); raises when it cannot tell
    from superlite.fleet import remote as fr  # noqa: PLC0415
    from superlite.fleet import remote_shell as rw  # noqa: PLC0415
    plugin = fr.plugin(label, rw.SUPERLITE_ROOT)
    out = f"{plugin}/.superlite/probe/{secrets.token_hex(6)}.out"
    checks = []
    for w in words:
        sh = '"$HOME"/' + shlex.quote(w[2:]) if w.startswith("~/") else shlex.quote(w)
        checks.append(f"command -v {sh} >/dev/null 2>&1 || echo {shlex.quote(w)}")
    script = "; ".join(['echo "os $(uname -s)"', *checks])
    ws = rw.run_script(label, plugin, script, out, "sl:probe")
    try:
        end = time.monotonic() + PROBE_S
        while (got := rw.script_result(label, out)) is None:  # reads
            if time.monotonic() >= end:
                raise TimeoutError(f"no answer within {PROBE_S} s")
            time.sleep(PROBE_POLL_S)
    finally:
        rw.close_script(label, ws)
    code, text = got
    if code != 0:
        raise RuntimeError(f"exit {code}")
    rows = text.split("\n")
    found = next((r[3:].strip() for r in rows if r.startswith("os ")), "")
    lines = set(rows)
    return [w for w in words if w in lines], found


def probe(sd: str | Path, label: str, words: list[str], now: float | None = None, platform: Sequence[str] | None = None) -> str:  # "" when the test command can start on the machine, else why not
    now = time.time() if now is None else now
    cache = Path(sd) / "probe.json"
    e: Any = jsonfile.read_object(cache).get(label)
    fresh = (isinstance(e, dict) and e.get("words") == words and "os" in e and isinstance(e.get("at"), (int, float))
             and 0 <= now - e["at"] < (PROBE_ERROR_TTL if e.get("error") else PROBE_TTL))
    if not fresh:
        missing, error, found = [], "", ""
        try:
            missing, found = _probe_remote(label, words)
        except Exception as x:  # any failure fails this machine only
            error = str(x) or type(x).__name__
        entry: dict[str, Any] = {"words": list(words), "missing": missing, "error": error, "os": found, "at": now}
        e = entry
        try:
            with _lock(sd):  # two parallel rounds must not drop an entry
                _write(cache, {**jsonfile.read_object(cache), label: e})
        except OSError:
            pass
        if not error and not platform and found and found.lower() != _this_os().lower():
            print(f'placement: {label} runs {found}, this machine {_this_os()}; a test command that needs {_this_os()} sets "platform": "{_this_os().lower()}" in test-cmd.json (#1265)', file=sys.stderr)
    if e.get("error"):
        return f"the test command check failed there ({e['error']})"
    os_name = str(e.get("os") or "")
    if platform and os_name.lower() not in platform:
        return f'test-cmd.json "platform" is {"/".join(platform)} and the machine runs {os_name or "an unknown OS"}'
    if e.get("missing"):
        return f"its test command cannot start there (command not found: {', '.join(e['missing'])})"
    return ""


def choose(sd: str | Path, role: str, project: str | Path, now: float | None = None, brief: str | Path | None = None) -> str | None:
    try:
        if role not in ROLES or not enabled(sd) or _swift(project):
            return None
        names, _files, err = excluded(project, sd)
        if err:
            print(f"placement: {err}; every worker of this project stays local (#1096)", file=sys.stderr)
            return None
        if role == "research" and research_local(sd, project, brief):
            print("placement: research worker stays local: its brief may name a read-only reference path from the lead brief's research line, which only this machine has (#1111)", file=sys.stderr)
            return None
        if brief is not None:
            paths = local_only(sd, project, brief)
            if paths:
                named = ", ".join(paths[:3]) + (f" and {len(paths) - 3} more" if len(paths) > 3 else "")
                print(f"placement: {role} worker stays local: its brief names git-ignored {named}, which a remote tree neither carries nor brings back (#1177)", file=sys.stderr)
                return None
        words, lock_off, plat = [], False, None
        if role in WRITE_ROLES:
            cfg = test_cmd(sd, project)
            try:
                plat = platforms(platform_cfg(sd, project))
            except ValueError:
                print(PLATFORM_LINE.format(role=role), file=sys.stderr)
                return None
            lock_off = cfg.get("lock") is False
            tf = cfg.get("test_file")
            if lock_off and not (isinstance(tf, str) and tf.strip()):
                print(LOCK_LINE.format(role=role), file=sys.stderr)
                return None
            words = probe_words(sd, project, LOCK_KEYS if lock_off else PROBE_KEYS)
        now = time.time() if now is None else now
        rm, live, skips = room(sd, now=now), _live(sd), _skips(sd)
        saved = {m.get("label") for m in hc.machines() if m.get("enabled")} if len(rm) > 1 else set()
        loc = rm.get("local", {}).get("room")
        local_score = (loc if isinstance(loc, (int, float)) else 0) - live.get(None, 0)  # a tie keeps local
        cands = []
        margin = _margin()
        for label, info in rm.items():
            if label == "local" or label not in saved or info.get("state") != "ready" or not isinstance(info.get("room"), (int, float)):
                continue
            if is_excluded(label, names):
                continue
            until = (skips.get(label) or {}).get("until")
            if isinstance(until, (int, float)) and until > now:
                continue
            score = info["room"] - live.get(label, 0) - margin
            if score > 0 and score > local_score:
                cands.append((score, label))
        skipped = 0
        for _score, label in sorted(cands, key=lambda c: -c[0]):  # stable: ties keep room order
            why = probe(sd, label, words, now, plat) if words or plat else ""
            if not why:
                return label
            skipped += 1
            print(f"placement: {role} worker skips {label}: {why} (#1265)", file=sys.stderr)
        if lock_off and skipped:
            print(LOCK_LINE.format(role=role), file=sys.stderr)
        return None
    except Exception:  # placement never blocks a spawn
        return None
