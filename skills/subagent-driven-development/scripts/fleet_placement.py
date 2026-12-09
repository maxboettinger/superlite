#!/usr/bin/env python3
"""Automatic placement of fleet workers (#919): which machine, this one or a saved Herdr machine, a new worker starts on.

`room(sd)` runs the `remote_room` command of `<home>/machine.json` (cached in `<sd>/room.json` for 60 s) and maps its machines to
`{"local": {...}, "<label>": {"state", "room"}}`; any failure means `{"local": unknown}`. `choose(sd, role, project)` returns a machine label or None (local):
a remote scores its room minus its live workers minus a margin (`remote_margin` of machine.json, an int, default 2), local scores its room minus its live workers, ties go local.
`skip(sd, label, why)` keeps a machine out of placement for some minutes; `set_mode(sd, "local"|"spread")` is the `placement` key of fleet.json.
A failure here never raises: it means local.
A research worker whose brief names a path from the lead brief's research line (`backlog_brief.research_reads`) stays local; without the brief, every research worker of such a lead does (#1111).
A brief that names git-ignored files (its `Output:` path, read as spawn reads it with `fleet_roles.output_line`, the first labelled line (#1400), or an existing file it reads), or a run folder outside the project, keeps its worker local: a remote tree neither carries nor brings them back (`local_only`, #1177).
A write worker under `"lock": false` is probed for the first words of test_file and setup only and stays local (LOCK_LINE) without a test_file or when every remote lacks a word (#1362); otherwise a remote is chosen for it only after `command -v` finds the first word of test, test_file and setup there (cached in `<sd>/probe.json`) (#1265). test-cmd.json `"platform"` keeps a write worker off a remote whose `uname -s` is not listed (#1265).
A project keeps machines out of its fleet with `.superlite/placement.json` `{"exclude": ["<label>", ...]}` (the project's and, from a linked worktree, the main checkout's; a malformed file keeps every worker local) (#1096).
"""
# Complexity notation:
# w = workers, m = machines, k = keys of a json file, n = probe words
from __future__ import annotations  # O(1)
import json  # O(1)
import os  # O(1)
import platform  # O(1)
import re  # O(1)
import secrets  # O(1)
import shlex  # O(1)
import socket  # O(1)
import subprocess  # O(1)
import sys  # O(1)
import time  # O(1)
from pathlib import Path  # O(1)
from typing import TYPE_CHECKING, Any  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
import fleet_roles  # noqa: E402 | O(1)
import fleet_state as fs  # noqa: E402 | O(1)
import herdr_client as hc  # noqa: E402 | O(1)
import jsonfile  # noqa: E402 | O(1)
import state  # noqa: E402 | O(1)

if TYPE_CHECKING:  # O(1)
    from collections.abc import Iterable, Sequence  # O(1)
    from contextlib import AbstractContextManager  # O(1)

MARGIN = 2  # O(1) a remote must beat local by this much: the push and the pull cost something
TIMEOUT = 20  # O(1) seconds for the room command
LIVE = ("ready", "busy", "starting")  # O(1)
ROLES = ("implementer", "fixer", "package-reviewer", "final-reviewer", "research")  # O(1) roles that may run remote
PAIR_MINUTES = 15.0  # O(1) a signed-out (machine, account) pair stays out this long
MODES = ("spread", "local")  # O(1)
GIT_TIMEOUT_S = 10  # O(1) seconds for git check-ignore
NAMED = re.compile(r"(?<![^\s`'\"(\[{<=,>])(?:file://)?((?:~/|/|\.{1,2}/)?[\w.@%+#~-]+(?:/[\w.@%+#~-]+)+)")  # O(1)
UNKNOWN = {"local": {"state": "unknown", "room": None}}  # O(1)
WRITE_ROLES = ("implementer", "fixer", "package-reviewer")  # O(1) roles that run the test command
PROBE_KEYS = ("test", "test_file", "setup")  # O(1) the test-cmd.json commands whose first word a remote needs
LOCK_KEYS = ("test_file", "setup")  # O(1) the commands a write worker runs when test-cmd.json's `test` goes through another machine (#1362)
PROBE_TTL = 3600.0  # O(1) seconds a probe answer is reused
PROBE_ERROR_TTL = 600.0  # O(1) seconds a failed probe is reused
PROBE_S = 20  # O(1) seconds for the answer of the remote probe
PROBE_POLL_S = 1.0  # O(1) seconds between two reads of that answer
LOCK_LINE = 'placement: {role} worker stays local: test-cmd.json sets "lock": false, so its test command runs through another machine and may not start on a remote one (#1265)'  # O(1)

PLATFORM_LINE = 'placement: {role} worker stays local: test-cmd.json "platform" must be an OS name or a list of them, like "darwin" (#1265)'  # O(1)


def platforms(cfg: dict[str, Any]) -> tuple[str, ...] | None:  # O(p log p): the OS names of test-cmd.json "platform" (lowercase, macos is darwin), None when unset; ValueError when malformed
    raw = cfg.get("platform")  # O(1)
    if raw is None:  # O(1)
        return None  # O(1)
    items = [raw] if isinstance(raw, str) else raw  # O(1)
    if not isinstance(items, list) or not items or not all(isinstance(x, str) and x.strip() for x in items):  # O(p)
        raise ValueError("platform must be an OS name or a non-empty list of them")  # O(1)
    names = {"darwin" if x.strip().lower() == "macos" else x.strip().lower() for x in items}  # O(p)
    return tuple(sorted(names))  # O(p log p)


def _this_os() -> str:  # O(1): this machine's OS name (a function, so probe's `platform` parameter does not hide the module)
    return platform.system()  # O(1)


def _machine_cfg(key: str) -> list[str] | None:  # O(k): an argv list of machine.json or None
    v = jsonfile.read_object(state.home() / "machine.json").get(key)  # O(k)
    return list(v) if isinstance(v, list) and v and all(isinstance(x, str) for x in v) else None  # O(1)


def _margin() -> int:  # O(k): remote_margin of machine.json, an int (negative allowed); anything else means MARGIN
    v = jsonfile.read_object(state.home() / "machine.json").get("remote_margin")  # O(k)
    return v if isinstance(v, int) and not isinstance(v, bool) else MARGIN  # O(1)


def _local_names() -> set[str]:  # O(1)
    try:  # O(1)
        h = socket.gethostname().strip().lower()  # O(1)
    except OSError:  # O(1)
        return set()  # O(1)
    return {h, h.split(".")[0]} - {""}  # O(1)


def _write(p: str | Path, data: object) -> None:  # O(k): replace a json file whole through a temp file in its folder, so a reader sees the old or the new content
    jsonfile.write_atomic(p, json.dumps(data), mode=0o600, mkdir=False)  # O(k)


def _lock(sd: str | Path) -> AbstractContextManager[None]:  # O(1) plus wait: its own lock file, so a caller holding fs.locked(sd) cannot deadlock here
    return jsonfile.locked(Path(sd) / "room-skip.json.lock")  # O(1)


def _fetch() -> dict[str, Any] | None:  # O(m): the mapped room of one command run, or None
    argv = _machine_cfg("remote_room")  # O(k)
    if not argv:  # O(1)
        return None  # O(1)
    try:  # O(1)
        r = subprocess.run(argv, capture_output=True, text=True, timeout=TIMEOUT)  # O(1) bounded
        if r.returncode != 0:  # O(1)
            return None  # O(1)
        rows = json.loads(r.stdout)["machines"]  # O(m)
        names, out = _local_names(), {}  # O(1)
        for row in rows:  # O(m)
            name = str(row["name"])  # O(1)
            room = row.get("room")  # O(1)
            out["local" if name.lower() in names else name] = {"state": str(row.get("state", "unknown")), "room": room if isinstance(room, (int, float)) else None}  # O(1)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):  # O(1)
        return None  # O(1)
    out.setdefault("local", dict(UNKNOWN["local"]))  # O(1)
    return out  # O(1)


def room(sd: str | Path, ttl: float = 60.0, now: float | None = None) -> dict[str, Any]:  # O(m)
    now = time.time() if now is None else now  # O(1)
    cache = Path(sd) / "room.json"  # O(1)
    c = jsonfile.read_object(cache)  # O(k)
    if isinstance(c.get("room"), dict) and isinstance(c.get("at"), (int, float)) and 0 <= now - c["at"] < ttl:  # O(1)
        return c["room"]  # O(1)
    got = _fetch()  # O(m)
    if got is None:  # O(1)
        return {"local": dict(UNKNOWN["local"])}  # O(1)
    try:  # O(1)
        _write(cache, {"at": now, "room": got})  # O(m)
    except OSError:  # O(1)
        pass  # O(1)
    return got  # O(1)


def enabled(sd: str | Path) -> bool:  # O(w)
    mode: object = fs.load(sd).get("placement")  # O(w)
    return bool(_machine_cfg("remote_room") and _machine_cfg("remote_tree")) and mode != "local"  # O(k)


def set_mode(sd: str | Path, mode: str) -> None:  # O(w)
    if mode not in MODES:  # O(1)
        raise ValueError("placement mode must be one of %s, not %r" % (", ".join(MODES), mode))  # O(1)
    with fs.locked(sd):  # O(1)
        data = fs.load(sd)  # O(w)
        data["placement"] = mode  # O(1)
        fs.save(sd, data)  # O(w)


def _skips(sd: str | Path) -> dict[str, Any]:  # O(k)
    return jsonfile.read_object(Path(sd) / "room-skip.json")  # O(k)


def signed_out_pairs(sd: str | Path, label: str, now: float | None = None) -> set[str]:  # O(k): accounts recorded signed out on a machine and not yet expired
    now = time.time() if now is None else now  # O(1)
    accs = (_skips(sd).get(label) or {}).get("accounts")  # O(k)
    return {a for a, t in accs.items() if isinstance(t, (int, float)) and t > now} if isinstance(accs, dict) else set()  # O(a)


def skip(sd: str | Path, label: str, why: str, minutes: float = 10.0, now: float | None = None) -> None:  # O(k): a sign-in reason skips the (machine, account) pair, any other reason the machine
    import fleet_remote_account as fra  # noqa: PLC0415 | O(1)
    now = time.time() if now is None else now  # O(1)
    name, named = fra.signed_out_account(why), False  # O(len)
    try:  # O(1)
        with _lock(sd):  # the read-modify-write of two parallel rounds must not drop an entry | O(1) plus wait
            d = _skips(sd)  # O(k)
            prev = d.get(label)  # O(1)
            old = prev if isinstance(prev, dict) else {}  # O(1)
            if name:  # O(1)
                acc = old.get("accounts")  # O(1)
                accs = acc if isinstance(acc, dict) else {}  # O(1)
                named = name not in accs  # O(1)
                d[label] = {**old, "accounts": {**accs, name: now + PAIR_MINUTES * 60}}  # O(a)
            else:  # O(1)
                d[label] = {**old, "until": now + minutes * 60, "why": why}  # O(1)
            _write(Path(sd) / "room-skip.json", d)  # O(k)
    except OSError:  # O(1)
        return  # O(1)
    if named:  # O(1)
        print(f"placement: account {name} is signed out on {label}; {label} stays in placement with its other accounts; "
              f"sign {name} in there once (claude, then /login)", file=sys.stderr)  # O(1)


def skip_gone(sd: str | Path, label: str, wids: Sequence[str], now: float | None = None, minutes: float = 10.0) -> str:  # O(k): skip a machine whose worker panes vanished before their reports (#1292); the notice line
    skip(sd, label, "panes of " + " ".join(wids) + " vanished", minutes=minutes, now=now)  # O(k)
    return f"placement: {label} skipped for {int(minutes)} min: panes of {' '.join(wids)} vanished before their reports"  # O(w)


def _swift(project: str | Path) -> bool:  # O(entries)
    p = Path(project)  # O(1)
    try:  # O(1)
        if (p / "Package.swift").exists() or any(c.suffix in (".xcodeproj", ".xcworkspace") for c in p.iterdir()):  # O(entries)
            return True  # O(1)
    except OSError:  # O(1)
        return False  # O(1)
    language: object = jsonfile.read_object(p / ".superlite" / "test-cmd.json").get("language")  # O(k)
    return language == "swift"  # O(1)


def _run_file(out: list[Path], sd: str | Path | None) -> list[Path]:  # O(f): OUT plus the run folder's placement.json unless it is already listed
    if sd is not None:  # O(1)
        f = Path(sd) / "placement.json"  # O(1)
        if f.resolve() not in {x.resolve() for x in out}:  # O(f)
            out.append(f)  # O(1)
    return out  # O(1)


def config_files(project: str | Path, sd: str | Path | None = None) -> list[Path]:  # O(1): the project's placement.json, then the main checkout's when project is a linked worktree, then the run folder's
    p = Path(project)  # O(1)
    out = [p / ".superlite" / "placement.json"]  # O(1)
    try:  # O(1)
        r = subprocess.run(["git", "-C", str(p), "rev-parse", "--path-format=absolute", "--git-common-dir"], capture_output=True, text=True, timeout=10)  # O(1) bounded
    except (OSError, subprocess.SubprocessError):  # O(1)
        return _run_file(out, sd)  # O(f)
    if r.returncode != 0 or not r.stdout.strip():  # O(1)
        return _run_file(out, sd)  # O(f)
    main = Path(r.stdout.strip()).parent  # O(1)
    if main.resolve() != p.resolve():  # O(1)
        out.append(main / ".superlite" / "placement.json")  # O(1)
    return _run_file(out, sd)  # O(f)


def excluded(project: str | Path, sd: str | Path | None = None) -> tuple[set[str], list[Path], str | None]:  # O(f * k): (excluded names, config files that exist, first error or None)
    names: set[str] = set()  # O(1)
    files: list[Path] = []  # O(1)
    err: str | None = None  # O(1)
    for path in config_files(project, sd):  # O(f)
        if not path.exists():  # O(1)
            continue  # O(1)
        files.append(path)  # O(1)
        try:  # O(1)
            data = json.loads(path.read_text(encoding="utf-8"))  # O(k)
        except OSError:  # O(1)
            err = err or f"{path}: unreadable"  # O(1)
            continue  # O(1)
        except ValueError:  # O(1)
            err = err or f"{path}: not valid JSON"  # O(1)
            continue  # O(1)
        if not isinstance(data, dict):  # O(1)
            err = err or f"{path}: not a JSON object"  # O(1)
            continue  # O(1)
        items = data.get("exclude", [])  # O(1)
        if not isinstance(items, list) or not all(isinstance(i, str) and i.strip() for i in items):  # O(k)
            err = err or f"{path}: exclude must be a list of machine names"  # O(1)
            continue  # O(1)
        names |= {i.strip().lower() for i in items}  # O(k)
    return names, files, err  # O(1)


def add_excluded(sd: str | Path, labels: Iterable[str]) -> tuple[Path, list[str]]:  # O(k + n): add LABELS to the run folder's placement.json exclude list -> (file, the whole list); ValueError when the file is not usable
    path = Path(sd) / "placement.json"  # O(1)
    data = {}  # O(1)
    if path.exists():  # O(1)
        try:  # O(1)
            data = json.loads(path.read_text(encoding="utf-8"))  # O(k)
        except OSError as e:  # O(1)
            raise ValueError(f"{path}: unreadable") from e  # O(1)
        except ValueError as e:  # O(1)
            raise ValueError(f"{path}: not JSON") from e  # O(1)
        if not isinstance(data, dict):  # O(1)
            raise ValueError(f"{path}: not a JSON object")  # O(1)
    items = data.get("exclude", [])  # O(1)
    if not isinstance(items, list) or not all(isinstance(i, str) and i.strip() for i in items):  # O(k)
        raise ValueError(f"{path}: exclude must be a list of machine names")  # O(1)
    out: list[str] = [i.strip().lower() for i in items]  # O(k)
    for label in labels:  # O(n)
        name = label.strip().lower()  # O(1)
        if name and not is_excluded(name, set(out)):  # O(k)
            out.append(name)  # O(1)
    Path(sd).mkdir(parents=True, exist_ok=True)  # O(1)
    _write(path, {**data, "exclude": out})  # O(k)
    return path, out  # O(1)


def is_excluded(label: str, names: Iterable[str]) -> bool:  # O(n)
    return label.strip().lower().split(".")[0] in {n.split(".")[0] for n in names}  # O(n)


def machine_refusal(project: str | Path, machine: str | None, sd: str | Path | None = None) -> str | None:  # O(f * k): why an explicit --machine is refused, or None
    if not machine or machine == "local":  # O(1)
        return None  # O(1)
    names, files, err = excluded(project, sd)  # O(f * k)
    if err:  # O(1)
        return f"error: {err}; fix it before a remote spawn (#1096)"  # O(1)
    if is_excluded(machine, names):  # O(n)
        return f"error: machine {machine} is excluded from this project's fleet by {', '.join(str(f) for f in files)}; drop --machine or pass --machine local (#1096)"  # O(f)
    return None  # O(1)


def _live(sd: str | Path) -> dict[str | None, int]:  # O(w): live workers per machine, None key = local
    out: dict[str | None, int] = {}  # O(1)
    for w in fs.load(sd).get("workers", {}).values():  # O(w)
        if isinstance(w, dict) and w.get("state") in LIVE:  # O(1)
            out[w.get("machine") or None] = out.get(w.get("machine") or None, 0) + 1  # O(1)
    return out  # O(1)


def research_local(sd: str | Path, project: str | Path, brief: str | Path | None = None) -> bool:  # O(len + t * r): True when a research worker may need a read-only reference path only this machine has (#1111)
    try:  # O(1)
        import backlog_brief as bb  # noqa: PLC0415 | O(1)
        reads = [Path(x).resolve() for x in getattr(bb, "research_reads", lambda _sd: [])(Path(sd))]  # O(r)
    except Exception:  # O(1) a failing reader means no reads
        reads = []  # O(1)
    if not reads:  # O(1)
        return False  # O(1)
    if brief is None:  # O(1)
        return True  # O(1)
    try:  # O(1)
        import fleet_io  # noqa: PLC0415 | O(1)
        text = Path(brief).read_text(encoding="utf-8", errors="replace")  # O(len)
        for t in fleet_io.brief_outside(text, project, sd):  # O(t)
            p = Path(fleet_io.local_path(t, project)).resolve()  # O(len)
            if any(p == r or r in p.parents for r in reads):  # O(r)
                return True  # O(1)
    except Exception:  # O(1) an unreadable brief or a failing helper means local
        return True  # O(1)
    return False  # O(1)


def _unfenced(text: str) -> str:  # O(len): TEXT without fenced code blocks
    keep: list[str] = []  # O(1)
    fence: tuple[str, int] | None = None  # O(1)
    for line in text.splitlines(keepends=True):  # O(len)
        s = line.strip()  # O(1)
        if fence is None:  # O(1)
            if s.startswith("```") or s.startswith("~~~"):  # O(1)
                fence = (s[0], len(s) - len(s.lstrip(s[0])))  # O(1)
            else:  # O(1)
                keep.append(line)  # O(1)
        elif s.startswith(fence[0] * fence[1]) and not s.strip(fence[0]):  # O(1)
            fence = None  # O(1)
    return "".join(keep)  # O(len)


def _resolve(tok: str, project: str | Path) -> Path:  # O(len)
    p = os.path.expanduser(tok)  # O(len)
    return Path(p if os.path.isabs(p) else os.path.join(str(project), p)).resolve()  # O(len)


def local_only(sd: str | Path, project: str | Path, brief: str | Path) -> list[str]:  # O(len + c): paths a brief names that a remote tree neither carries nor brings back (#1177)
    try:  # O(1)
        text = Path(brief).read_text(encoding="utf-8", errors="replace")  # O(len)
    except OSError:  # O(1)
        return [str(brief)]  # O(1)
    try:  # O(1)
        b = Path(brief).resolve()  # O(1)
        own = {b} | ({b.with_name("review-packet-tests.md").resolve()} if b.name == "review-packet.md" else set())  # O(1)
        toks = [fleet_roles.output_line(text)[0] or ""]  # the path spawn reads | O(len)
        for m in NAMED.finditer(_unfenced(text)):  # O(len)
            tok = m.group(1).rstrip(".")  # O(1)
            if tok and os.path.isfile(_resolve(tok, project)):  # O(1)
                toks.append(tok)  # O(1)
        proj, sdr, cands = Path(project).resolve(), Path(sd).resolve(), []  # O(1)
        for tok in toks:  # O(c)
            if not tok:  # O(1)
                continue  # O(1)
            p = _resolve(tok, project)  # O(len)
            if p not in own and p not in cands:  # O(c)
                cands.append(p)  # O(1)
        inside = [p for p in cands if p == proj or proj in p.parents]  # O(c)
        ignored: set[str] = set()  # only read for a path inside, which sets it first | O(1)
        if inside:  # O(1)
            rels = [p.relative_to(proj).as_posix() for p in inside]  # O(c)
            try:  # O(1)
                r = subprocess.run(["git", "-C", str(proj), "check-ignore", "--stdin", "-z"], input="\0".join(rels) + "\0", capture_output=True, text=True, timeout=GIT_TIMEOUT_S)  # O(1) bounded
                ignored = {x for x in r.stdout.split("\0") if x} if r.returncode == 0 else (set() if r.returncode == 1 else set(rels))  # O(c)
            except (OSError, subprocess.SubprocessError):  # O(1)
                ignored = set(rels)  # O(c)
        out: list[str] = []  # O(1)
        for p in cands:  # O(c)
            if p in inside:  # O(c)
                rel = p.relative_to(proj).as_posix()  # O(1)
                if rel in ignored:  # O(1)
                    out.append(rel)  # O(1)
            elif sdr == p or sdr in p.parents:  # O(1)
                out.append(str(p))  # O(1)
        return out  # O(1)
    except Exception:  # O(1) never raises: a failure keeps the worker local
        return [str(brief)]  # O(1)


def test_cmd(sd: str | Path, project: str | Path) -> dict[str, Any]:  # O(k): the run folder's test-cmd.json, else the project's (the file a remote worker gets); {} when unreadable or not an object
    p = Path(sd) / "test-cmd.json"  # O(1)
    return jsonfile.read_object(p if p.exists() else Path(project) / ".superlite" / "test-cmd.json")  # O(k)


def platform_cfg(sd: str | Path, project: str | Path) -> dict[str, Any]:  # O(k + m): {"platform": v} from the first test-cmd.json with that key (the run folder's, the project's, the main checkout's when the project is a linked worktree, #638), else {}
    for p in (Path(sd) / "test-cmd.json", Path(project) / ".superlite" / "test-cmd.json"):  # O(1)
        cfg = jsonfile.read_object(p)  # O(k)
        if "platform" in cfg:  # O(1)
            return {"platform": cfg["platform"]}  # O(1)
    import testcmd  # noqa: PLC0415 | O(1)
    main = testcmd._main_checkout_root(Path(project))  # the main checkout's file, looked up only when the two above lack the key | O(1)
    cfg = jsonfile.read_object(main / ".superlite" / "test-cmd.json") if main else {}  # O(k)
    return {"platform": cfg["platform"]} if "platform" in cfg else {}  # O(1)


def probe_words(sd: str | Path, project: str | Path, keys: Iterable[str] = PROBE_KEYS) -> list[str]:  # O(k): the first words of the test commands that a remote machine has to provide itself
    cfg, words = test_cmd(sd, project), set()  # O(k)
    mapped = (project, sd, Path(__file__).resolve().parents[3])  # O(1) folders a remote worker gets under another path
    roots = {r for f in mapped for r in (Path(os.path.abspath(f)), Path(f).resolve())}  # O(1)
    for key in keys:  # O(1)
        v = cfg.get(key)  # O(1)
        if not isinstance(v, str) or not v:  # O(1)
            continue  # O(1)
        try:  # O(1)
            lex = shlex.shlex(v, posix=True, punctuation_chars=True)  # O(1)
            lex.whitespace_split = True  # O(1)
            toks = list(lex)  # O(k)
        except ValueError:  # O(1) an unbalanced quote
            toks = v.split()  # O(k)
        word = next((t for t in toks if not re.match(r"[A-Za-z_][A-Za-z0-9_]*=", t)), "")  # O(k)
        if not re.fullmatch(r"[\w.@%+~/-]+", word):  # O(len)
            continue  # O(1)
        if "/" in word:  # O(len)
            if not word.startswith(("/", "~/")):  # O(1) relative to the tree
                continue  # O(1)
            full = os.path.expanduser(word)  # O(len)
            if any(p == r or r in p.parents for p in (Path(os.path.abspath(full)), Path(full).resolve()) for r in roots):  # O(len)
                continue  # O(1)
        words.add(word)  # O(1)
    return sorted(words)  # O(n log n)


def _probe_remote(label: str, words: list[str]) -> tuple[list[str], str]:  # O(n + B): (the words `command -v` does not find on the machine, its `uname -s`); raises when it cannot tell
    import fleet_remote as fr  # noqa: PLC0415 | O(1)
    import fleet_remote_worker as rw  # noqa: PLC0415 | O(1) imports this module at its top
    plugin = fr.plugin(label, rw.SUPERLITE_ROOT)  # O(1)
    out = f"{plugin}/.superlite/probe/{secrets.token_hex(6)}.out"  # O(1)
    checks = []  # O(1)
    for w in words:  # O(n)
        sh = '"$HOME"/' + shlex.quote(w[2:]) if w.startswith("~/") else shlex.quote(w)  # O(len)
        checks.append(f"command -v {sh} >/dev/null 2>&1 || echo {shlex.quote(w)}")  # O(len)
    script = "; ".join(['echo "os $(uname -s)"', *checks])  # O(n)
    ws = rw.run_script(label, plugin, script, out, "sl:probe")  # O(n)
    try:  # O(1)
        end = time.monotonic() + PROBE_S  # O(1)
        while (got := rw.script_result(label, out)) is None:  # O(PROBE_S / PROBE_POLL_S) reads
            if time.monotonic() >= end:  # O(1)
                raise TimeoutError(f"no answer within {PROBE_S} s")  # O(1)
            time.sleep(PROBE_POLL_S)  # O(1)
    finally:  # O(1)
        rw.close_script(label, ws)  # O(1)
    code, text = got  # O(1)
    if code != 0:  # O(1)
        raise RuntimeError(f"exit {code}")  # O(1)
    rows = text.split("\n")  # O(B)
    found = next((r[3:].strip() for r in rows if r.startswith("os ")), "")  # O(B)
    lines = set(rows)  # O(B)
    return [w for w in words if w in lines], found  # O(n)


def probe(sd: str | Path, label: str, words: list[str], now: float | None = None, platform: Sequence[str] | None = None) -> str:  # O(k + n): "" when the test command can start on the machine, else why not
    now = time.time() if now is None else now  # O(1)
    cache = Path(sd) / "probe.json"  # O(1)
    e: Any = jsonfile.read_object(cache).get(label)  # O(k)
    fresh = (isinstance(e, dict) and e.get("words") == words and "os" in e and isinstance(e.get("at"), (int, float))  # O(n)
             and 0 <= now - e["at"] < (PROBE_ERROR_TTL if e.get("error") else PROBE_TTL))  # O(1)
    if not fresh:  # O(1)
        missing, error, found = [], "", ""  # O(1)
        try:  # O(1)
            missing, found = _probe_remote(label, words)  # O(n + B)
        except Exception as x:  # O(1) any failure fails this machine only
            error = str(x) or type(x).__name__  # O(1)
        entry: dict[str, Any] = {"words": list(words), "missing": missing, "error": error, "os": found, "at": now}  # O(n)
        e = entry  # O(1)
        try:  # O(1)
            with _lock(sd):  # two parallel rounds must not drop an entry | O(1) plus wait
                _write(cache, {**jsonfile.read_object(cache), label: e})  # O(k)
        except OSError:  # O(1)
            pass  # O(1)
        if not error and not platform and found and found.lower() != _this_os().lower():  # O(1)
            print(f'placement: {label} runs {found}, this machine {_this_os()}; a test command that needs {_this_os()} sets "platform": "{_this_os().lower()}" in test-cmd.json (#1265)', file=sys.stderr)  # O(1)
    if e.get("error"):  # O(1)
        return f"the test command check failed there ({e['error']})"  # O(1)
    os_name = str(e.get("os") or "")  # O(1)
    if platform and os_name.lower() not in platform:  # O(p)
        return f'test-cmd.json "platform" is {"/".join(platform)} and the machine runs {os_name or "an unknown OS"}'  # O(p)
    if e.get("missing"):  # O(1)
        return f"its test command cannot start there (command not found: {', '.join(e['missing'])})"  # O(n)
    return ""  # O(1)


def choose(sd: str | Path, role: str, project: str | Path, now: float | None = None, brief: str | Path | None = None) -> str | None:  # O(w + m log m + m * probe)
    try:  # O(1)
        if role not in ROLES or not enabled(sd) or _swift(project):  # O(entries)
            return None  # O(1)
        names, _files, err = excluded(project, sd)  # O(f * k)
        if err:  # O(1)
            print(f"placement: {err}; every worker of this project stays local (#1096)", file=sys.stderr)  # O(1)
            return None  # O(1)
        if role == "research" and research_local(sd, project, brief):  # O(len + t * r)
            print("placement: research worker stays local: its brief may name a read-only reference path from the lead brief's research line, which only this machine has (#1111)", file=sys.stderr)  # O(1)
            return None  # O(1)
        if brief is not None:  # O(1)
            paths = local_only(sd, project, brief)  # O(len + c)
            if paths:  # O(1)
                named = ", ".join(paths[:3]) + (f" and {len(paths) - 3} more" if len(paths) > 3 else "")  # O(1)
                print(f"placement: {role} worker stays local: its brief names git-ignored {named}, which a remote tree neither carries nor brings back (#1177)", file=sys.stderr)  # O(1)
                return None  # O(1)
        words, lock_off, plat = [], False, None  # O(1)
        if role in WRITE_ROLES:  # O(1)
            cfg = test_cmd(sd, project)  # O(k)
            try:  # O(1)
                plat = platforms(platform_cfg(sd, project))  # O(k + p log p)
            except ValueError:  # O(1)
                print(PLATFORM_LINE.format(role=role), file=sys.stderr)  # O(1)
                return None  # O(1)
            lock_off = cfg.get("lock") is False  # O(1)
            tf = cfg.get("test_file")  # O(1)
            if lock_off and not (isinstance(tf, str) and tf.strip()):  # O(1)
                print(LOCK_LINE.format(role=role), file=sys.stderr)  # O(1)
                return None  # O(1)
            words = probe_words(sd, project, LOCK_KEYS if lock_off else PROBE_KEYS)  # O(k)
        now = time.time() if now is None else now  # O(1)
        rm, live, skips = room(sd, now=now), _live(sd), _skips(sd)  # O(w + m)
        saved = {m.get("label") for m in hc.machines() if m.get("enabled")} if len(rm) > 1 else set()  # O(m)
        loc = rm.get("local", {}).get("room")  # O(1)
        local_score = (loc if isinstance(loc, (int, float)) else 0) - live.get(None, 0)  # a tie keeps local | O(1)
        cands = []  # O(1)
        margin = _margin()  # O(k)
        for label, info in rm.items():  # O(m)
            if label == "local" or label not in saved or info.get("state") != "ready" or not isinstance(info.get("room"), (int, float)):  # O(1)
                continue  # O(1)
            if is_excluded(label, names):  # O(n)
                continue  # O(1)
            until = (skips.get(label) or {}).get("until")  # O(1)
            if isinstance(until, (int, float)) and until > now:  # O(1)
                continue  # O(1)
            score = info["room"] - live.get(label, 0) - margin  # O(1)
            if score > 0 and score > local_score:  # O(1)
                cands.append((score, label))  # O(1)
        skipped = 0  # O(1)
        for _score, label in sorted(cands, key=lambda c: -c[0]):  # O(m log m) stable: ties keep room order
            why = probe(sd, label, words, now, plat) if words or plat else ""  # O(probe)
            if not why:  # O(1)
                return label  # O(1)
            skipped += 1  # O(1)
            print(f"placement: {role} worker skips {label}: {why} (#1265)", file=sys.stderr)  # O(1)
        if lock_off and skipped:  # O(1)
            print(LOCK_LINE.format(role=role), file=sys.stderr)  # O(1)
        return None  # O(1)
    except Exception:  # O(1) placement never blocks a spawn
        return None  # O(1)
