#!/usr/bin/env python3
"""Opt-in auto-commit and hidden checkpoints for superlite runs.

    autocommit.py on|off|status         any command also takes --plan P (plan, folder or .superlite): work in P's checkout
    autocommit.py apply [--no-squash|--final-tree] [--trailer "Key: value"]...   real commits on the current branch, one per task
                                        (--no-squash: one per checkpoint; --final-tree: every task from the final tree; each --trailer ends every commit message);
                                        `apply` runs the project's commit hooks before HEAD moves
                                        With no checkpoint recorded, `apply` names the tasks of the plan (--plan, else the run's) whose files changed
    autocommit.py trailers [--trailer "Key: value"]... [--clear]    store (replace), drop or show the run's trailers
    autocommit.py baseline --plan P     read-only: the tree against HEAD plus the run's checkpointed files at the newest checkpoint;
                                        prints a header, then one put-back line per differing path (exit 0 none, 1 some, 2 error)
    autocommit.py clean      delete this run's checkpoint refs (those checkpoints.json records) and the state

Default is OFF: commit_task then records a shadow checkpoint commit (never on HEAD, the
branch or the user's index) under refs/superlite/<run>/<Tn> and the work stays uncommitted
in the tree. `on` (or SUPERLITE_AUTOCOMMIT=1, which overrides the file) makes commit_task
commit on the current branch as before. Library: `held_files(root)` lists the checkpointed files a hook can skip (read-only). State: .superlite/autocommit.json and
.superlite/checkpoints.json. Stdlib only; commits use the user's git identity, trailers from the stored lines (`trailers`) plus `apply --trailer`.
"""
from __future__ import annotations

import contextlib
import functools
import hashlib
import json
import os
import re
import shlex
import stat
import subprocess
import sys
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path, PurePosixPath
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
import jsonfile  # noqa: E402 | O(1)

CONFIG = ".superlite/autocommit.json"
STATE = ".superlite/checkpoints.json"
TEMP_INDEX = ".superlite/checkpoint.index"
STATE_LOCK_NAME = "superlite-checkpoints.lock"  # lives in the git dir: never in `git status`
REF_ROOT = "refs/superlite"
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
LEAF_KINDS = ("blob", "commit")  # ls-tree kinds of a leaf entry: a file, or a submodule (gitlink)
TRUE, FALSE = ("1", "true", "yes", "on"), ("0", "false", "no", "off")
TRAILER = re.compile(r"([A-Za-z0-9][A-Za-z0-9-]*):[ \t]*([^\r\n\x00]+)")
NO_TRAILER_VALUE = "apply: --trailer needs a value: --trailer \"Key: value\""


def git(*args: str, env: Mapping[str, str] | None = None, check: bool = True, input: str | None = None) -> subprocess.CompletedProcess[str]:
    r = subprocess.run(["git", *args], capture_output=True, text=True, encoding="utf-8",
                       env={**os.environ, **env} if env else None, input=input)
    if check and r.returncode != 0:
        sys.exit(f"git {' '.join(args[:2])} failed: {(r.stderr or r.stdout).strip()}")
    return r


def git_version(text: str | None) -> tuple[int, int]:
    """The first two numbers of a `git --version` text as (major, minor); (0, 0) when there are none."""
    m = re.search(r"(\d+)\.(\d+)", text or "")
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def clean_message(text: str) -> str:
    """Commit message text like git's whitespace cleanup: "" when nothing is left, else one trailing newline."""
    lines = [ln.rstrip() for ln in text.splitlines()]
    out: list[str] = []
    for ln in lines:
        if not ln and (not out or not out[-1]):
            continue
        out.append(ln)
    while out and not out[-1]:
        out.pop()
    return "\n".join(out) + "\n" if out else ""


@functools.lru_cache(maxsize=None)
def has_hook_command() -> bool:
    return git_version(git("--version", check=False).stdout) >= (2, 36)


def run_hook(name: str, args: Sequence[str], env: Mapping[str, str]) -> int:
    """Run the commit hook `name` like git would; return its exit status (0 when there is no hook).

    Its output goes to stderr. git before 2.36 has no `git hook run`: the hook file runs from the top folder."""
    sys.stdout.flush()
    sys.stderr.flush()
    full = {**os.environ, **env}
    if has_hook_command():
        return subprocess.run(["git", "hook", "run", "--ignore-missing", name, *(["--", *args] if args else [])],
                              env=full, stdin=subprocess.DEVNULL, stdout=sys.stderr).returncode
    path = Path(git("rev-parse", "--git-path", f"hooks/{name}").stdout.strip()).resolve()
    if not (path.is_file() and os.access(path, os.X_OK)):
        return 0
    top = git("rev-parse", "--show-toplevel").stdout.strip()
    return subprocess.run([str(path), *args], env=full, cwd=top, stdin=subprocess.DEVNULL,
                          stdout=sys.stderr).returncode


def hook_failed(hook: str, rc: int, title: str) -> str:
    return (f"apply: the {hook} hook failed (exit {rc}) for {title}; HEAD and the checkpoints are unchanged: "
            "fix the cause, then rerun `sl autocommit apply` (a file you edit for the fix needs "
            "`sl commit_task` again first, or commit it yourself with `git add -A && git commit`)")


def hook_pass(todo: Sequence[tuple[dict[str, Any], str]], trailers: Sequence[str]) -> list[str]:
    """Run pre-commit, prepare-commit-msg and commit-msg for each (entry, tree) of `todo`; return the messages.

    Each commit's tree is in a temporary index. Any stop exits (code 1) before a commit, ref or state changes."""
    idx = str(Path(".superlite/apply-hook.index").resolve())
    edit = Path(git("rev-parse", "--git-path", "COMMIT_EDITMSG").stdout.strip()).resolve()
    env = {"GIT_INDEX_FILE": idx, "GIT_EDITOR": ":"}
    out: list[str] = []
    Path(idx).parent.mkdir(parents=True, exist_ok=True)
    try:
        for e, tree in todo:
            title = e["title"]
            Path(idx).unlink(missing_ok=True)
            git("read-tree", tree, env=env)
            rc = run_hook("pre-commit", [], env)
            if rc:
                sys.exit(hook_failed("pre-commit", rc, title))
            now = git("write-tree", env=env).stdout.strip()
            if now != tree:
                d = [p for p in git("diff", "--name-only", "-z", tree, now).stdout.split("\0") if p]
                sys.exit(f"apply: the pre-commit hook changed the staged files for {title}: "
                         + ", ".join(d[:8]) + (" ..." if len(d) > 8 else "")
                         + "; HEAD and the checkpoints are unchanged: checkpoint the change with `sl commit_task` "
                         "and rerun `sl autocommit apply`, or commit it yourself with `git add -A && git commit`")
            edit.write_text(title + "\n" + ("\n" + "\n".join(trailers) + "\n" if trailers else ""), encoding="utf-8")
            for hook, args in (("prepare-commit-msg", [str(edit), "message"]), ("commit-msg", [str(edit)])):
                rc = run_hook(hook, args, env)
                if rc:
                    sys.exit(hook_failed(hook, rc, title))
            msg = clean_message(edit.read_text(encoding="utf-8"))
            if not msg:
                sys.exit(f"apply: the commit message for {title} is empty after the commit-msg hook; "
                         "HEAD and the checkpoints are unchanged")
            out.append(msg)
    finally:
        Path(idx).unlink(missing_ok=True)
    return out


def is_on() -> bool:
    """Env SUPERLITE_AUTOCOMMIT wins, then .superlite/autocommit.json; default off."""
    env = os.environ.get("SUPERLITE_AUTOCOMMIT", "").strip().lower()
    if env in TRUE:
        return True
    if env in FALSE:
        return False
    return bool(read_config().get("autocommit"))  # O(file)


def read_config(root: str | Path = ".") -> dict[str, Any]:  # O(file)
    """The CONFIG object under `root`; {} when it is missing, unreadable or no object."""
    return jsonfile.read_object(Path(root) / CONFIG)  # O(file)


def write_config(data: dict[str, Any], root: str | Path = ".") -> None:  # O(file)
    p = Path(root) / CONFIG  # O(1)
    p.parent.mkdir(parents=True, exist_ok=True)  # O(1)
    p.write_text(json.dumps(data) + "\n", encoding="utf-8")  # O(file)


def set_on(value: object) -> None:  # O(file)
    old = read_config()  # O(file)
    write_config({"autocommit": bool(value), **({"trailers": old["trailers"]} if "trailers" in old else {})})  # O(file)


def stored_trailers(root: str | Path = ".") -> list[str]:  # O(file)
    """The run's stored trailer lines (`Key: value`), the invalid items left out; [] without a list."""
    items = read_config(root).get("trailers")  # O(file)
    if not isinstance(items, list):  # O(1)
        return []  # O(1)
    found = (TRAILER.fullmatch(item.strip()) for item in items if isinstance(item, str))  # O(t)
    return [f"{m.group(1)}: {m.group(2)}" for m in found if m]  # O(t)


def with_stored(trailers: list[str], root: str | Path = ".") -> list[str]:  # O(file + t*s)
    """The stored lines, then each of `trailers` not already stored (repeats among `trailers` stay, B96)."""
    stored = stored_trailers(root)  # O(file)
    return stored + [line for line in trailers if line not in stored]  # O(t*s)


def set_trailers(lines: list[str], root: str | Path = ".") -> None:  # O(file)
    """Replace the stored trailer lines (an empty list drops them); the autocommit switch stays."""
    data = {"autocommit": bool(read_config(root).get("autocommit"))}  # O(file)
    if lines:  # O(1)
        data["trailers"] = list(lines)  # O(t)
    write_config(data, root)  # O(file)


def load_state() -> dict[str, Any] | None:
    try:
        return json.loads(Path(STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def save_state(st: dict[str, Any]) -> None:
    jsonfile.write_atomic(STATE, json.dumps(st, indent=1) + "\n")


def held_files(root: str | Path) -> dict[str, list[str]]:  # O(f) plus git calls
    """Files hidden checkpoints already hold under root: {"covered": [...], "edited": [...]}, both sorted.

    covered: working-tree blob equals the newest checkpoint's; edited: differs, or the file is gone.
    Read-only: no index, ref or state file is written. No or unreadable state: both lists empty."""
    from orchestrator import changed_since  # lazy: orchestrator imports autocommit lazily too | O(1)
    try:  # O(1)
        st = json.loads((Path(root) / STATE).read_text(encoding="utf-8"))  # O(file)
        entries = st["entries"]  # O(1)
        files = sorted({f for e in entries for f in e["files"]})  # O(f log f)
        newest = entries[-1]["sha"]  # O(1)
    except (OSError, ValueError, KeyError, IndexError, TypeError):  # O(1)
        return {"covered": [], "edited": []}  # O(1)
    edited = changed_since(Path(root), newest, files)  # O(f) git
    return {"covered": [f for f in files if f not in edited], "edited": edited}  # O(f)


def base_of(st: Mapping[str, Any]) -> str:  # O(1)
    """The run's base commit: `base`, or `head` in states written before `base` existed."""  # O(1)
    base: str = st.get("base") or st.get("head", "")  # O(1)
    return base  # O(1)


def head_sha() -> str:
    r = git("rev-parse", "--verify", "-q", "HEAD", check=False)
    return r.stdout.strip() if r.returncode == 0 else ""


def ticket(plan: str | Path) -> str | None:
    """The first `**Ticket:** KEY` header line of the plan, or None."""
    try:
        for ln in Path(plan).read_text(encoding="utf-8").splitlines():
            if re.match(r"##+\s", ln):  # header block only: a task body never sets the ticket
                break
            m = re.match(r"\s*\*\*Ticket:\*\*\s*(\S.*?)\s*$", ln)
            if m:
                return str(m.group(1))
    except (OSError, TypeError, ValueError):
        pass
    return None


DEFAULT_SUBJECT = "{ticket} {tid}: {title}"
PLACEHOLDER = re.compile(r"\{([A-Za-z][A-Za-z0-9_-]*)\}")
TESTCMD = ".superlite/test-cmd.json"


def clean_value(text: str) -> str:
    """A field value: stripped, one enclosing pair of backticks removed, whitespace runs collapsed."""
    v = text.strip()
    if len(v) >= 2 and v[0] == "`" and v[-1] == "`":
        v = v[1:-1]
    return re.sub(r"\s+", " ", v).strip()


def header_fields(plan: str | Path) -> dict[str, str]:
    """{lowercased name: value} of the `**Name:** value` lines before the plan's first `##+ ` heading; {} when unreadable."""
    out: dict[str, str] = {}
    try:
        for ln in Path(plan).read_text(encoding="utf-8").splitlines():
            if re.match(r"##+\s", ln):
                break
            m = re.match(r"\s*\*\*([A-Za-z][A-Za-z0-9_ -]*):\*\*[ \t]*(.*?)\s*$", ln)
            if m and m.group(2):
                out.setdefault(m.group(1).lower(), m.group(2))
    except (OSError, TypeError, ValueError):
        pass
    return out


def plan_tasks(plan: str | Path | None) -> dict[str, dict[str, Any]] | None:
    """{task id: info} of the plan (next_tasks.parse_plan), or None when the plan is missing or unreadable."""
    try:
        if not plan or not Path(plan).is_file():
            return None
        import next_tasks  # the scripts folder is on sys.path when this runs
        return next_tasks.parse_plan(str(plan))
    except (OSError, ValueError, SystemExit, ImportError):
        return None


def task_value(info: Mapping[str, Any], name: str) -> str:
    """The task block's own unfenced `**Name:**` value (cleaned), or ""."""
    import next_tasks
    return clean_value(next_tasks._field(info["body"], f"(?i:{re.escape(name)})"))


def subject_template(plan: str | Path | None, root: str | Path | None = None, info: Mapping[str, Any] | None = None) -> str:
    """The commit subject template: the task's own **Commit:** (when `info` is given), else the plan header's, else test-cmd.json `commit_subject`, else DEFAULT_SUBJECT."""
    own = task_value(info, "commit") if info else ""
    if own:
        return own
    val = clean_value(header_fields(plan).get("commit", "")) if plan else ""
    if val:
        return val
    base = Path(root) if root else Path.cwd()
    paths = [base / TESTCMD]
    if not paths[0].exists():
        try:
            import testcmd
            main = testcmd._main_checkout_root(base)
            if main:
                paths.append(Path(main) / TESTCMD)
        except Exception:
            pass
    for path in paths[-1:]:
        try:
            v = json.loads(path.read_text(encoding="utf-8")).get("commit_subject")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(v, str) and v.strip():
            found: str = v.strip()
            return found
    return DEFAULT_SUBJECT


def template_fields(template: str) -> list[str]:
    """The placeholder names of a template, lowercased, first-seen order, no repeats."""
    out: list[str] = []
    for m in PLACEHOLDER.finditer(template):
        n = m.group(1).lower()
        if n not in out:
            out.append(n)
    return out


def field_values(plan: str | Path | None, names: Sequence[str]) -> tuple[dict[str, str], dict[str, dict[str, str]]]:
    """(header values, {task id: {"title": t, name: value}}) for the non-empty fields `names` of the plan; ({}, {}) without one."""
    tasks = plan_tasks(plan)
    if tasks is None:
        return {}, {}
    assert plan is not None  # plan_tasks returned tasks: a plan was given
    head = header_fields(plan)
    hv = {n: v for n in names if (v := clean_value(head.get(n.lower(), "")))}
    tv: dict[str, dict[str, str]] = {}
    for tid, info in tasks.items():
        d: dict[str, str] = {"title": info["title"]}
        for n in names:
            v = task_value(info, n)
            if v:
                d[n] = v
        tv[tid] = d
    return hv, tv


def render_subject(template: str, tid: str, title: str, head: Mapping[str, str], info: Mapping[str, Any] | None) -> str:
    """Fill `template` for one task; `head` is header_fields(plan), `info` the task's parse_plan entry or None."""
    def value(m: re.Match[str]) -> str:
        n = m.group(1).lower()
        if n == "tid":
            return tid
        if n == "title":
            return title
        v = task_value(info, n) if info else ""
        return v or clean_value(head.get(n, ""))
    # empty placeholders go from the template text first, so title text is never collapsed
    out = PLACEHOLDER.sub(lambda m: "" if not value(m) else m.group(0), template)
    out = re.sub(r"\(\s*\)", "", out)
    out = re.sub(r"\s+", " ", out).strip()
    out = PLACEHOLDER.sub(value, out)
    return out or f"{tid}: {title}"


def subject(tid: str, title: str, plan: str | Path | None, root: str | Path | None = None) -> str:
    """Commit subject of a task, shaped by the subject template; the default is `KEY Tn: title` / `Tn: title`."""
    if not plan:
        return f"{tid}: {title}"
    tasks = plan_tasks(plan)
    info = (tasks or {}).get(tid)
    return render_subject(subject_template(plan, root, info), tid, title, header_fields(plan), info)


def entry_subjects(entries: Sequence[dict[str, Any]], plan: str | Path | None, root: str | Path | None = None) -> list[str]:
    """The subject of each checkpoint entry rebuilt from the plan; the stored title for an entry the plan does not name."""
    tasks = plan_tasks(plan)
    if tasks is None:
        return [e["title"] for e in entries]
    assert plan is not None  # plan_tasks returned tasks: a plan was given
    head = header_fields(plan)
    out: list[str] = []
    for e in entries:
        if e.get("task") not in tasks:
            out.append(e["title"])
            continue
        mark = entry_fix(e)
        if mark:
            out.append(fix_subject(e["task"], mark, plan, root))
        else:
            out.append(render_subject(subject_template(plan, root, tasks[e["task"]]), e["task"], tasks[e["task"]]["title"], head, tasks[e["task"]]))
    return out


@dataclass(frozen=True)
class FixMark:
    """A fixer's checkpoint: the finding ids it closes and the first finding's problem text."""
    ids: tuple[str, ...]
    summary: str


CONVENTIONAL = re.compile(r"^[a-z]+(\([^)]*\))?!?: ")
FIX_TEXT_MAX = 72


def entry_fix(entry: Mapping[str, Any]) -> FixMark | None:
    """The FixMark a state entry stores under "fix", or None."""
    raw = entry.get("fix")
    if not isinstance(raw, Mapping) or not isinstance(raw.get("ids"), list) or not raw["ids"]:
        return None
    return FixMark(tuple(str(i) for i in raw["ids"]), str(raw.get("summary") or ""))


def fix_text(mark: FixMark) -> str:
    """The title words of a fix subject: the summary's first clause, at most 72 characters, or the ids."""
    text = re.sub(r"\s+", " ", mark.summary).strip()
    text = re.split(r"\. |; ", text, maxsplit=1)[0].rstrip(".").strip()
    if not text:
        return ", ".join(mark.ids)
    if len(text) > FIX_TEXT_MAX:
        cut = text[:FIX_TEXT_MAX]
        if text[FIX_TEXT_MAX] != " " and " " in cut:
            cut = cut.rsplit(" ", 1)[0]
        text = cut.rstrip(" .;,")
    more: str = f" (+{len(mark.ids) - 1} more)" if len(mark.ids) > 1 else ""
    return str(text) + more


def fix_subject(tid: str, mark: FixMark, plan: str | Path | None, root: str | Path | None = None) -> str:
    """The task's subject with the fix text as its title; a conventional type becomes `fix`, else the title starts `fix: `."""
    text = fix_text(mark)
    if not plan:
        return f"{tid}: fix: {text}"
    info = (plan_tasks(plan) or {}).get(tid)
    template, head = subject_template(plan, root, info), header_fields(plan)
    out = render_subject(template, tid, text, head, info)
    m = CONVENTIONAL.match(out)
    if m:
        return str("fix" + (m.group(1) or "") + ": " + out[m.end():])
    return render_subject(template, tid, f"fix: {text}", head, info)


def plan_key(plan: str | Path | None) -> str | Path | None:
    """The plan as an absolute path: `plan.md`, `./plan.md` and `/abs/plan.md` name one run."""
    return str(Path(plan).resolve()) if plan else plan


def stage(files: Sequence[str], env: Mapping[str, str]) -> str:
    """Stage the working-tree state of `files` into the temporary index `env` names; return its tree.

    Each name is a literal pathspec, so `tests/test_[s].py` never matches `tests/test_s.py` (#1557)."""
    lit = {**env, "GIT_LITERAL_PATHSPECS": "1"}  # O(1)
    indexed = set(git("ls-files", "-z", "--", *files, env=lit).stdout.split("\0")) if files else set()  # O(f + i)
    staged = [f for f in files if os.path.lexists(f) or f in indexed
              or any(i.startswith(f.rstrip("/") + "/") for i in indexed)]  # a removed directory stays staged; O(f * i)
    if staged:  # O(1)
        git("add", "-A", "--", *staged, env=lit)  # O(f)
    return git("write-tree", env=env).stdout.strip()  # O(1)


def checkpoint(tid: str, title: str, files: list[str], plan: str | Path | None) -> str:
    """Shadow-commit `files` like `record`; return the sha."""
    return record(tid, title, files, plan)[0]


def run_id(plan: str | Path | None) -> str:  # O(1) plus one git call
    """`<plan stem>-<YYYYMMDD>-<8 hex>`: the hex hashes this checkout's root and the plan path, so checkouts never share refs."""
    top = git("rev-parse", "--show-toplevel", check=False).stdout.strip() or os.getcwd()  # O(1)
    key = f"{Path(top).resolve()}\0{plan_key(plan) or ''}"  # O(1)
    stem = Path(plan).stem if plan else "run"  # O(1)
    return f"{stem}-{date.today():%Y%m%d}-{hashlib.sha1(key.encode('utf-8')).hexdigest()[:8]}"  # O(1)


def record(tid: str, title: str, files: list[str], plan: str | Path | None, fix: FixMark | None = None) -> tuple[str, bool]:
    """Shadow-commit `files` on top of the previous checkpoint (HEAD for the first); return (sha, reused).

    When the staged tree equals the parent's and the task already has an entry, nothing is
    committed: (the task's newest sha, True).

    A temporary index holds the parent's tree plus the owned files, so HEAD, the branch,
    the user's index and the working tree are not touched. A file gone from disk and from
    the parent (moved away in an earlier checkpoint) has nothing left to stage.

    Parallel calls take turns (the state lock): they share the state file and the temporary index."""
    with jsonfile.locked(state_lock_path()):
        return record_locked(tid, title, files, plan, fix)


def record_locked(tid: str, title: str, files: list[str], plan: str | Path | None, fix: FixMark | None) -> tuple[str, bool]:
    """`record` for a caller that holds the state lock."""
    st: dict[str, Any] = load_state() or {}
    if not st or plan_key(st.get("plan")) != plan_key(plan):
        h = head_sha()
        st = {"plan": plan_key(plan), "run": run_id(plan), "base": h, "head": h,
              "branch": git("symbolic-ref", "-q", "HEAD", check=False).stdout.strip(),
              "entries": []}
    parent = st["entries"][-1]["sha"] if st["entries"] else base_of(st)
    idx = str(Path(TEMP_INDEX).resolve())
    Path(idx).parent.mkdir(parents=True, exist_ok=True)
    Path(idx).unlink(missing_ok=True)
    env = {"GIT_INDEX_FILE": idx}
    try:
        git("read-tree", parent, env=env) if parent else git("read-tree", "--empty", env=env)
        tree = stage(files, env)
    finally:
        Path(idx).unlink(missing_ok=True)
    ptree = git("rev-parse", f"{parent}^{{tree}}").stdout.strip() if parent else EMPTY_TREE
    if tree == ptree:
        same = [e for e in st["entries"] if e["task"] == tid]
        if same:
            reused: str = same[-1]["sha"]
            return reused, True
    msg = fix_subject(tid, fix, plan) if fix else subject(tid, title, plan)
    cmd = ["commit-tree", tree, "-m", msg] + (["-p", parent] if parent else [])
    sha = git(*cmd).stdout.strip()
    git("update-ref", f"{REF_ROOT}/{st['run']}/{tid}", sha)
    entry: dict[str, Any] = {"task": tid, "sha": sha, "title": msg, "files": files}
    if fix:
        entry["fix"] = {"ids": list(fix.ids), "summary": fix.summary}
    st["entries"].append(entry)
    save_state(st)
    return sha, False


def split_plan(argv: Sequence[str]) -> tuple[list[str], str | None]:
    """Remove every `--plan P` / `--plan=P`; return (the other items, the last P: None if absent, "" if valueless)."""
    rest: list[str] = []
    plan: str | None = None
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--plan":
            nxt = argv[i + 1] if i + 1 < len(argv) else ""
            if nxt.startswith("--"):  # another option, not a value
                plan, i = "", i + 1
                continue
            plan = nxt
            i += 2
            continue
        if a.startswith("--plan="):
            plan = a[len("--plan="):]
        else:
            rest.append(a)
        i += 1
    return rest, plan


def refs() -> list[str]:
    r = git("for-each-ref", "--format=%(refname)", REF_ROOT, check=False)
    return r.stdout.split()


def plan_stem(plan: str | Path | None) -> str | None:
    """The stored plan relative to the repo without its suffix (`docs/plans/p` for docs/plans/p.md), or None."""
    top = git("rev-parse", "--show-toplevel", check=False)
    if not plan or top.returncode != 0:
        return None
    try:
        rel = Path(plan).resolve().relative_to(Path(top.stdout.strip()).resolve())
    except ValueError:
        return None
    return rel.with_suffix("").as_posix()


def dirty_outside(files: Collection[str], plan: str | Path | None = None) -> list[str]:
    r = git("status", "--porcelain", "-z", "--untracked-files=all", "--no-renames")
    stem = plan_stem(plan)
    bad = []
    for e in r.stdout.split("\0"):
        if len(e) > 3:
            p = e[3:].replace("\\", "/")
            if not p.startswith(".superlite/") and "__pycache__/" not in p \
                    and not p.endswith(".pyc") and p not in files \
                    and not (stem and p.startswith(stem + ".")):
                bad.append(p)
    return bad


@dataclass(frozen=True)
class Baseline:
    header: str
    actions: list[str]


class BaselineError(Exception):
    """A baseline that cannot be computed (main prints it and exits 2)."""


def ls_tree(rev: str, paths: Sequence[str]) -> dict[str, tuple[str, str]]:
    """{path: (mode, blob)} of the files at or under `paths` in `rev` (literal names, recursive)."""
    out: dict[str, tuple[str, str]] = {}
    for i in range(0, len(paths), 200):
        r = git("ls-tree", "-r", "-z", rev, "--", *paths[i:i + 200], env={"GIT_LITERAL_PATHSPECS": "1", "GIT_OPTIONAL_LOCKS": "0"}).stdout
        for line in r.split("\0"):
            if line:
                meta, path = line.split("\t", 1)
                mode, _kind, blob = meta.split()
                out[path] = (mode, blob)
    return out


def baseline(plan: str | None) -> Baseline:
    """The working tree against HEAD plus the run's checkpointed files at the newest checkpoint (read-only).

    `plan` is the plan file (None: any state counts). Actions, sorted by path: `delete P`, `restore REV:P`, `chmod +x P`, `chmod -x P`,
    `blocked P` (a restore that cannot be done: a symlinked folder above P stays, or a folder stands where the baseline holds a file)."""
    env = {"GIT_OPTIONAL_LOCKS": "0"}
    loaded = load_state()
    st: dict[str, Any] = loaded if isinstance(loaded, dict) else {}
    entries = st.get("entries")
    use = bool(entries) and (not plan or plan_key(st.get("plan")) == plan_key(plan))
    head = head_sha()
    header = f"baseline: HEAD {head[:10] if head else 'unborn'}"
    files: list[str] = []
    newest = ""
    if use:
        assert entries is not None
        files = sorted({f for e in entries for f in e["files"]})
        newest = entries[-1]["sha"]
        if git("cat-file", "-e", f"{newest}^{{commit}}", check=False, env=env).returncode != 0:
            raise BaselineError(f"baseline: checkpoint {newest} not found; run sl autocommit status")
        header += f" + {len(files)} checkpointed files at {newest[:10]}"
    stem = plan_stem(plan)

    def skipped(p: str) -> bool:
        return p.startswith(".superlite/") or "__pycache__/" in p or p.endswith(".pyc") or bool(stem and p.startswith(stem + "."))

    def checked(p: str) -> str:
        if "\n" in p:
            raise BaselineError(f"baseline: path with a newline: {json.dumps(p)}")
        return p

    cand: set[str] = set()
    for e in git("status", "--porcelain", "-z", "--untracked-files=all", "--no-renames", env=env).stdout.split("\0"):
        if len(e) > 3:
            p = checked(e[3:])
            if not skipped(p):
                cand.add(p)
    if head:
        staged_out = git("diff", "--cached", "--name-only", "-z", "--no-renames", "HEAD", env=env).stdout
    else:
        staged_out = git("ls-files", "-z", env=env).stdout
    staged = {checked(p) for p in staged_out.split("\0") if p and not skipped(p)}
    held: dict[str, tuple[str, str]] = {}
    if use:
        held = ls_tree(newest, files)
        cand.update(checked(p) for p in held)
        if head:
            cand.update(checked(p) for p in ls_tree("HEAD", files) if not skipped(p))
        cand.update(f for f in files if os.path.isfile(f))
        cand = {p for p in cand if not skipped(p)}  # a run file inside a checkpointed folder is no change either
    fset = set(files)

    def is_held(p: str) -> bool:
        return p in fset or any(str(a) in fset for a in PurePosixPath(p).parents)

    heldp = {p for p in cand if is_held(p)}
    exp: dict[str, tuple[str, str]] = {p: v for p, v in held.items() if p in heldp}
    rest = sorted(cand - heldp)
    if rest and head:
        exp.update(ls_tree("HEAD", rest))
    actual: dict[str, tuple[str, bool, str]] = {}  # path -> (mode, exec, blob)
    regular: list[str] = []
    filemode = git("config", "--bool", "core.fileMode", check=False, env=env).stdout.strip() != "false"  # off: the disk has no exec bit to read

    def links_above(p: str) -> list[str]:
        return [str(a) for a in PurePosixPath(p).parents if str(a) != "." and os.path.islink(str(a))]

    def under_link(p: str) -> bool:
        return bool(links_above(p))

    for p in sorted(cand):
        if under_link(p):
            continue
        try:
            m = os.lstat(p).st_mode
        except OSError:
            continue
        if stat.S_ISLNK(m):
            blob = git("hash-object", "--stdin", input=os.readlink(p), env=env).stdout.strip()
            actual[p] = ("120000", False, blob)
        elif stat.S_ISREG(m):
            want_now = exp.get(p)
            is_exec = bool(m & stat.S_IXUSR) if filemode else bool(want_now and want_now[0] == "100755")
            actual[p] = ("100644", is_exec, "")
            regular.append(p)
    for i in range(0, len(regular), 200):  # names as arguments after `--`: --stdin-paths would unquote a name that starts with `"`
        chunk = regular[i:i + 200]
        hashes = git("hash-object", "--", *chunk, env=env).stdout.split()
        for p, h in zip(chunk, hashes):
            actual[p] = (actual[p][0], actual[p][1], h)
    actions: list[str] = []
    deleted: set[str] = set()
    for p in sorted(cand | staged):
        want = exp.get(p)
        have = actual.get(p)
        skip = p not in cand or (want is not None and want[0] == "160000")
        if not skip and have is None and os.path.lexists(p) and not under_link(p):
            skip = True  # a folder or other non-file: not ours to judge ...
            if want is not None:
                actions.append(f"blocked {p}")  # ... unless the baseline holds a file there: the checker cannot put it back
        if not skip:
            if want is not None and want[0] == "120000":
                if have is None or have[0] != "120000" or have[2] != want[1]:
                    actions.append(f"symlink {p}")
            else:
                if have is not None and have[0] == "120000":
                    actions.append(f"delete {p}")
                    deleted.add(p)
                    have = None
                if want is None:
                    if have is not None:
                        actions.append(f"delete {p}")
                        deleted.add(p)
                elif any(a not in deleted for a in links_above(p)):
                    actions.append(f"blocked {p}")  # a restore would write through a symlinked folder that stays
                else:
                    rev = newest if p in heldp else "HEAD"
                    want_exec = want[0] == "100755"
                    have_exec = have[1] if have is not None else False
                    if have is None or have[2] != want[1]:
                        actions.append(f"restore {rev}:{p}")
                    if want_exec != have_exec:
                        actions.append(f"chmod {'+' if want_exec else '-'}x {p}")
        if p in staged:
            actions.append(f"staged {p}")
    return Baseline(header, actions)


def edited_since(tree: str, files: Sequence[str]) -> list[str]:
    """Sorted `files` whose working-tree state differs from `tree`: staging them again would change it."""
    idx = str(Path(TEMP_INDEX).resolve())  # O(1)
    Path(idx).parent.mkdir(parents=True, exist_ok=True)  # O(1)
    Path(idx).unlink(missing_ok=True)  # O(1)
    env = {"GIT_INDEX_FILE": idx}
    try:
        git("read-tree", tree, env=env)  # O(t)
        now = stage(files, env)  # O(f * i)
    finally:
        Path(idx).unlink(missing_ok=True)  # O(1)
    if now == tree:  # O(1)
        return []
    return sorted(p for p in git("diff", "--name-only", "-z", tree, now).stdout.split("\0") if p)  # O(d)


def moved_overlap(base: str | None, head: str | None, files: Collection[str]) -> list[str]:
    """Checkpointed files touched by the commits in base..head, sorted; [] when HEAD did not move."""
    if base == head or not head or not files:
        return []
    base = base or EMPTY_TREE  # unborn at the start: every file in HEAD now is new since then
    r = git("diff", "--name-only", "-z", base, head, "--", *sorted(files), env={"GIT_LITERAL_PATHSPECS": "1"})
    return sorted(p for p in r.stdout.split("\0") if p)


def moved_conflicts(base: str | None, head: str | None, files: Collection[str]) -> list[str]:
    """Files the commits in base..head added or changed at a parent folder of a checkpointed file, sorted: the replay would replace each by the folder; [] when HEAD did not move."""
    if base == head or not head or not files:
        return []
    base = base or EMPTY_TREE
    above = {a for f in files for a in (PurePosixPath(f.rstrip("/")).parents) if str(a) != "."}
    above = {a.as_posix() for a in above} - set(files)
    if not above:
        return []
    r = git("diff", "--name-only", "-z", base, head, "--", *sorted(above), env={"GIT_LITERAL_PATHSPECS": "1"})
    moved = {p for p in r.stdout.split("\0") if p in above}
    leaves = tree_blobs(head, moved)
    return sorted(p for p in moved if leaves.get(p, ("",))[0] in LEAF_KINDS)


def replay_tree(parent: str | None, entry: Mapping[str, Any]) -> str:
    """Tree of `parent` with each file of the entry taken from the checkpoint (removed when absent there)."""
    idx = str(Path(TEMP_INDEX).resolve())
    Path(idx).parent.mkdir(parents=True, exist_ok=True)
    Path(idx).unlink(missing_ok=True)
    env = {"GIT_INDEX_FILE": idx}
    try:
        git("read-tree", parent, env=env) if parent else git("read-tree", "--empty", env=env)
        lit = {"GIT_LITERAL_PATHSPECS": "1"}
        for f in entry["files"]:
            line = git("ls-tree", "-z", entry["sha"], "--", f, env=lit).stdout.strip("\0")
            meta, path = line.split("\t", 1) if line else ("", "")
            mode, kind, blob = meta.split() if line else ("", "", "")
            if line and kind in LEAF_KINDS:  # a path that is a folder at the sha counts as absent: its files come from the groups that list them
                git("update-index", "--add", "--replace", "--cacheinfo", f"{mode},{blob},{path}", env=env)
            else:
                git("update-index", "--force-remove", "--", f, env=env)
        return git("write-tree", env=env).stdout.strip()
    finally:
        Path(idx).unlink(missing_ok=True)


def tree_blobs(rev: str, files: Collection[str]) -> dict[str, tuple[str, str]]:
    """{path: (kind, object id)} of the given paths at `rev` (a path that is absent is missing)."""
    if not files:
        return {}
    out = git("ls-tree", "-z", rev, "--", *sorted(files), env={"GIT_LITERAL_PATHSPECS": "1"}).stdout
    found = {}
    for line in out.split("\0"):
        if line:
            meta, path = line.split("\t", 1)
            found[path] = (meta.split()[1], meta.split()[2])
    return found


def dropped_files(start: str | None, plan: Sequence[dict[str, Any]], final_sha: str) -> list[str]:
    """Checkpointed files the final checkpoint does not hold as a file, while an entry of `plan` holds them
    as a file with content other than `start`'s (absent at start counts as other content), in first-seen order."""
    files = list(dict.fromkeys(f for e in plan for f in e["files"]))
    final = tree_blobs(final_sha, files)
    gone = [f for f in files if final.get(f, ("",))[0] not in LEAF_KINDS]
    if not gone:
        return []
    base = tree_blobs(start, gone) if start else {}
    held = {e["sha"]: tree_blobs(e["sha"], gone) for e in plan}
    return [f for f in gone if any(held[e["sha"]].get(f, ("",))[0] in LEAF_KINDS and held[e["sha"]][f] != base.get(f)
                                   for e in plan if f in e["files"])]


def replaced_files(st: Mapping[str, Any]) -> list[str]:
    """Files two or more squash groups list whose content at any such group differs from the final checkpoint's, in first-seen order."""
    entries = st.get("entries") or []
    if not entries:
        return []
    groups = squash_entries(entries)
    seen: dict[str, int] = {}
    for g in groups:
        for f in g["files"]:
            seen[f] = seen.get(f, 0) + 1
    many = [f for f, n in seen.items() if n > 1]
    if not many:
        return []
    final = tree_blobs(entries[-1]["sha"], many)
    first = {g["sha"]: tree_blobs(g["sha"], many) for g in groups}
    out = []
    for f in many:
        if final.get(f, ("",))[0] in LEAF_KINDS and any(first[g["sha"]].get(f) != final[f] for g in groups if f in g["files"]):  # a file the final tree lacks is dropped, not replaced
            out.append(f)
    return out


def group_indexes(entries: Sequence[dict[str, Any]]) -> list[list[int]]:
    """Entry positions per commit group, in first-seen order.

    A task whose first entry has no fix mark is one group. A task whose first entry has a fix mark
    starts a group at each entry whose mark ids differ from its current group's; an entry without a mark joins the current group."""
    groups: list[list[int]] = []
    current: dict[str, list[int]] = {}
    for i, e in enumerate(entries):
        g = current.get(e["task"])
        mark, head = entry_fix(e), entry_fix(entries[g[0]]) if g else None
        if g is None or (mark and head and mark.ids != head.ids):
            g = current[e["task"]] = []
            groups.append(g)
        g.append(i)
    return groups


def squash_entries(entries: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """One entry per commit group in first-seen order: newest sha, first title and fix mark, union of files in first-seen order."""
    out = []
    for idx in group_indexes(entries):
        first = entries[idx[0]]
        g = {"task": first["task"], "sha": entries[idx[-1]]["sha"], "title": first["title"], "files": []}
        if "fix" in first:
            g["fix"] = first["fix"]
        for i in idx:
            g["files"] += [f for f in entries[i]["files"] if f not in g["files"]]
        out.append(g)
    return out


def interleaved_file(entries: Sequence[dict[str, Any]]) -> str:
    """First file where another task's entry sits between a group's first and last entry and touches its files."""
    for idx, g in zip(group_indexes(entries), squash_entries(entries)):
        for e in entries[idx[0] + 1:idx[-1]]:
            if e["task"] != g["task"]:
                for f in e["files"]:
                    if f in g["files"]:
                        hit: str = f
                        return hit
    return ""


def build_chain(start: str, entries: Sequence[dict[str, Any]], moved: bool) -> tuple[list[tuple[dict[str, Any], str]], str]:
    """Commit each entry on top of `start`; return (list of (entry, tree), final tree) without writing commits."""
    parent, out = start, []
    for e in entries:
        tree = replay_tree(parent, e) if moved else git("rev-parse", f"{e['sha']}^{{tree}}").stdout.strip()
        out.append((e, tree))
        parent = tree
    return out, parent


def squash_clash(start: str, plan: Sequence[dict[str, Any]], groups: Sequence[dict[str, Any]], moved: bool) -> str:
    """The file that makes a squash fall back to the final tree ("" when the groups apply as they are): where tasks
    interleave, or where the group chain's final tree differs from the checkpoint chain's ("?" when no file names it)."""
    if len(groups) == len(plan):
        return ""
    hit = interleaved_file(plan)
    if hit:
        return hit
    ref, ref_tree = build_chain(start, plan, moved)
    ref_final = ref_tree if moved else git("rev-parse", f"{plan[-1]['sha']}^{{tree}}").stdout.strip()
    chain, final = build_chain(start, groups, True)
    if final == ref_final:
        return ""
    d = git("diff", "--name-only", final, ref_final).stdout.split()
    return d[0] if d else "?"


def apply_options(args: Sequence[str]) -> tuple[bool, list[str], str]:
    """`apply` options: (squash, trailers as `Key: value` in order, error); error is "" when they are valid."""
    squash, i = True, 0  # O(1)
    trailers: list[str] = []  # O(1)
    while i < len(args):  # O(a)
        a = args[i]
        if a == "--no-squash":
            squash = False
        elif a == "--trailer" or a.startswith("--trailer="):
            if a == "--trailer":
                nxt = args[i + 1] if i + 1 < len(args) else None
                value = None if nxt is None or nxt.startswith("--") else nxt  # another option is not a value
                i += value is not None
            else:
                value = a[len("--trailer="):]
            if value is None:
                return squash, trailers, NO_TRAILER_VALUE
            m = TRAILER.fullmatch(value.strip())
            if not m:
                return squash, trailers, f"apply: --trailer takes one line \"Key: value\" (key: letters, digits, -), got {value!r}"
            trailers.append(f"{m.group(1)}: {m.group(2)}")
        else:
            return squash, trailers, f"apply: unknown option {a}"
        i += 1
    return squash, trailers, ""


def trailers_line(root: str | Path = ".") -> str:  # O(file)
    return "trailers: " + ("; ".join(stored_trailers(root)) or "none")  # O(file)


def trailers_command(args: Sequence[str]) -> str:  # O(a + file)
    """`trailers`: store the given lines, `--clear` them or show them; return "" or the error (nothing written then)."""
    clear = "--clear" in args  # O(a)
    squash, lines, error = apply_options([a for a in args if a != "--clear"])  # O(a)
    if not error and not squash:  # `apply`'s own option | O(1)
        error = "trailers: unknown option --no-squash"  # O(1)
    if not error and clear and lines:  # O(1)
        error = "trailers: --clear takes no --trailer"  # O(1)
    if error:  # O(1)
        return "trailers: " + error.removeprefix("apply: ").removeprefix("trailers: ")  # O(1)
    if clear or lines:  # O(1)
        set_trailers(lines)  # O(file)
        print("trailers cleared" if clear else "trailers stored: " + "; ".join(lines))  # O(t)
    else:  # O(1)
        print(trailers_line())  # O(file)
    return ""  # O(1)


def names(files: Sequence[str]) -> str:
    return ", ".join(files[:8]) + (" ..." if len(files) > 8 else "")


def unrecorded(plan: str | None, shown: str | None = None) -> str:
    """The end of apply's "no checkpoints" message: the plan's tasks with changed files and the command that
    records them; "" without a readable plan or such a task. No --plan: the run's plan; a task's files are
    those commit_task counts as its own. The command names `shown`, the --plan value as the caller gave it."""
    import plan_tools
    import state
    sd = state.for_plan(plan) if plan else state.default_dir()  # the run folder commit_task reads
    if plan:
        try:
            file = plan_tools.resolve_plan(plan)
        except plan_tools.PlanError:
            return ""
    else:
        import orchestrator
        found = orchestrator.plan_file(sd)
        if not found:
            return ""
        file = found.resolve()
        shown = str(file)
    tasks = plan_tasks(file)
    if not tasks:
        return ""
    import commit_task  # lazy: commit_task imports autocommit
    from next_tasks import owns_match
    commit_task.add_also_owns(tasks, sd / "progress.md")
    changed = [f for f in dirty_outside((), file) if not commit_task.ignored(f)]  # .superlite/ at any depth
    ids = [tid for tid, info in tasks.items() if any(owns_match(f, info["owns"]) for f in changed)]
    if not ids:
        return ""
    return (f"; {', '.join(ids)} {'has' if len(ids) == 1 else 'have'} changed files and no checkpoint: "
            f"run sl commit_task {' '.join(ids)} --plan {shlex.quote(shown or str(file))} first")


def state_lock_path() -> Path:
    """The lock file in this worktree's git dir (`git rev-parse --git-path`); the lock is never unlinked."""
    return Path(git("rev-parse", "--git-path", STATE_LOCK_NAME).stdout.strip()).resolve()


def state_lock() -> contextlib.AbstractContextManager[None]:
    """The state lock for apply, clean and status; taken also before the first record creates the state folder."""
    return jsonfile.locked(state_lock_path())


def apply(squash: bool = True, trailers: Sequence[str] = (), final_tree: bool = False, *, plan: str | None = None,
          shown: str | None = None) -> int:
    if final_tree and not squash:
        print("apply: --final-tree and --no-squash cannot be combined", file=sys.stderr)
        return 2
    with state_lock():  # a record that lands between load_state and clean would be deleted uncommitted (#1856)
        return apply_locked(squash, trailers, final_tree, plan, shown)


def apply_locked(squash: bool, trailers: Sequence[str], final_tree: bool, plan: str | None, shown: str | None) -> int:
    """`apply` for a caller that holds the state lock."""
    st = load_state()
    if not st or not st.get("entries"):
        sys.exit("apply: no checkpoints recorded (nothing to commit)" + unrecorded(plan, shown))
    if git("symbolic-ref", "-q", "HEAD", check=False).stdout.strip() != st.get("branch", ""):
        sys.exit("apply: refused, the checked-out branch changed since the run started")
    files = {f for e in st["entries"] for f in e["files"]}
    left = dirty_outside(files, st.get("plan"))  # unrelated changes stay in the tree, uncommitted
    moved = head_sha() != base_of(st)
    hit = moved_overlap(base_of(st), head_sha(), files)
    if hit:
        sys.exit("apply: refused, commits made since the run started touched checkpointed files: "
                 + ", ".join(hit[:8]) + (" ..." if len(hit) > 8 else "")
                 + "; commit the files yourself with `git add -A && git commit`")
    clash = moved_conflicts(base_of(st), head_sha(), files)
    if clash:
        sys.exit("apply: refused, commits made since the run started added files where checkpointed files need a folder: "
                 + ", ".join(clash[:8]) + (" ..." if len(clash) > 8 else "")
                 + "; commit the files yourself with `git add -A && git commit`")
    start = head_sha()
    picked, note = st["entries"], ""
    groups = squash_entries(st["entries"]) if squash else picked
    drop = dropped_files(start, groups, picked[-1]["sha"])
    if drop and not squash:
        print(f"apply: warning: --no-squash commits {names(drop)}, which the final tree no longer holds; "
              "apply without --no-squash keeps them out of every commit", file=sys.stderr)
        drop = []
    forced = bool(drop) or final_tree
    hit_file = "" if forced else squash_clash(start, picked, groups, moved)
    if not forced and not hit_file and len(groups) != len(picked):
        picked = groups
    if hit_file or forced:  # the squash is skipped: still one commit per task, each from the final tree
        seen, deduped = set(), []
        for g in groups:
            own = [f for f in g["files"] if f not in seen]
            seen.update(own)
            deduped.append({**g, "files": own, "sha": st["entries"][-1]["sha"]})
        picked = deduped
        if drop:
            note = f"apply: {names(drop)} in an earlier checkpoint but not in the final tree: each task committed from the final tree"
        elif hit_file:
            note = f"tasks interleave on {hit_file}: each task committed from the final tree"
        else:
            note = "--final-tree: each task committed from the final tree"
    parent = start
    chain, final = build_chain(start, picked, moved or picked is not st["entries"])
    edited = edited_since(final, sorted(files))
    if edited:
        sys.exit("apply: refused, files edited after their checkpoint: "
                 + ", ".join(edited[:8]) + (" ..." if len(edited) > 8 else "")
                 + "; checkpoint them again with `sl commit_task`, or commit the files yourself with `git add -A && git commit`")
    ptree = git("rev-parse", f"{start}^{{tree}}").stdout.strip() if start else EMPTY_TREE  # O(1)
    titles = entry_subjects([e for e, _ in chain], st.get("plan"))
    chain = [({**e, "title": t}, tree) for (e, tree), t in zip(chain, titles)]
    todo, skipped = [], []
    for e, tree in chain:
        if tree == ptree:
            skipped.append(e)
            continue
        todo.append((e, tree))
        ptree = tree
    messages = hook_pass(todo, with_stored(list(trailers))) if todo else []  # O(file + t*s) plus hooks
    done = []
    for (e, tree), msg in zip(todo, messages):
        parent = git("commit-tree", tree, "-F", "-", *(["-p", parent] if parent else []), input=msg).stdout.strip()
        done.append(e)
    if done:  # O(1)
        git("update-ref", "-m", "superlite: apply checkpoints", "HEAD", parent, *([start] if start else []))  # O(1)
        git("reset", "-q", "--", *sorted(files), env={"GIT_LITERAL_PATHSPECS": "1"})  # the run's files to the new HEAD; unrelated staged changes stay staged, the tree is untouched  # O(f)
        run_hook("post-commit", [], {"GIT_EDITOR": ":"})  # result ignored
    if note:
        print(note)
    print(f"applied {len(done)} commit(s) on {st.get('branch') or 'HEAD'}:")
    for e in done:
        print(f"- {e['title']}")
    for e in skipped:
        print(f"apply: skipped {e['title']} (no change left)")
    if left:
        print("apply: left uncommitted: " + ", ".join(left[:8]) + (" ..." if len(left) > 8 else ""))
    clean_locked()
    return 0


def own_refs(st: Mapping[str, Any] | None) -> list[tuple[str, str]]:  # O(r)
    """[(ref, sha)] below refs/superlite/<run>/ whose sha one of the state's entries recorded; no run: []."""
    if not st:  # O(1)
        return []  # O(1)
    run = st.get("run")  # O(1)
    if not run:  # O(1)
        return []  # O(1)
    shas = {e.get("sha") for e in st.get("entries", [])}  # O(e)
    out = git("for-each-ref", "--format=%(refname) %(objectname)", f"{REF_ROOT}/{run}/", check=False).stdout  # O(r)
    pairs = [tuple(line.split()) for line in out.splitlines() if len(line.split()) == 2]  # O(r)
    return [(r, sha) for r, sha in pairs if sha in shas]  # O(r)


def clean() -> None:
    with state_lock():
        clean_locked()


def clean_locked() -> None:
    """`clean` for a caller that holds the state lock."""
    for r, sha in own_refs(load_state()):  # O(r)
        git("update-ref", "-d", r, sha, check=False)  # O(1)
    Path(STATE).unlink(missing_ok=True)
    print("checkpoints removed")


def listing() -> str:
    with state_lock():  # squash_clash replays through the temporary index a record uses
        return listing_locked()


def listing_locked() -> str:
    """`listing` for a caller that holds the state lock."""
    st = load_state()
    if not st:
        return "no checkpoints"
    out = [f"checkpoints for run {st['run']} (base {base_of(st)[:10]}):"]
    out += [f"- {e['sha'][:10]} {e['title']} ({len(e['files'])} files)" for e in st["entries"]]
    if st["entries"]:
        drop = dropped_files(head_sha(), squash_entries(st["entries"]), st["entries"][-1]["sha"])
        if drop:
            out.append(f"apply leaves out of every commit: {names(drop)} (in an earlier checkpoint, not in the final tree)")
        head = head_sha()
        clash = squash_clash(head, st["entries"], squash_entries(st["entries"]), head != base_of(st)) if not drop else ""
        again = [] if drop or clash else replaced_files(st)  # a dropped file or an interleave switches apply to final-tree mode: no earlier version lands
        if again:
            out.append(f"apply commits an earlier version of: {names(again)}; apply --final-tree commits only the final content")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    usage = (__doc__.split("\n")[0] + "\nusage: autocommit.py on|off|status|apply [--no-squash|--final-tree] "
             "[--trailer \"Key: value\"]...|trailers [--trailer \"Key: value\"]... [--clear]|baseline --plan P|clean [--plan P]")
    if any(a == "--trailer" and (i + 1 == len(argv) or argv[i + 1].startswith("--"))
           for i, a in enumerate(argv)):  # before split_plan drops a `--plan P` that follows: P's neighbour is no value; O(a)
        named = "trailers:" if split_plan(argv)[0][:1] == ["trailers"] else "apply:"  # O(a)
        print(named + NO_TRAILER_VALUE.removeprefix("apply:"), file=sys.stderr)  # O(1)
        print(usage, file=sys.stderr)
        return 2
    rest, plan = split_plan(argv)
    if plan == "":
        print(usage, file=sys.stderr)
        return 2
    plan_file: str | None = None
    if rest[:1] == ["baseline"]:  # resolve before the chdir below
        if len(rest) > 1 or not plan:
            print(usage, file=sys.stderr)
            return 2
        if not Path(plan).exists():  # before any state is read: another plan's state must not stand in for this one
            print(f"baseline: plan not found: {plan}", file=sys.stderr)
            return 2
        import plan_tools
        try:
            plan_file = str(plan_tools.resolve_plan(plan).resolve())
        except plan_tools.PlanError:
            plan_file = None  # a run folder with no plan file (an inline or debug run): any state counts
    import state
    root = state.git_root(plan) if plan else state.default_root()
    # for apply: the caller's own file wins over a same-named one at the root
    found = str(Path(plan).resolve()) if plan and Path(plan).exists() else plan
    if root and Path(root) != Path("."):
        os.chdir(root)
    cmd = rest[0] if rest else "status"
    if cmd in ("on", "off"):
        set_on(cmd == "on")
        print(f"autocommit {cmd}")
    elif cmd == "status":
        print(f"autocommit: {'on (commit each task on your branch)' if is_on() else 'off (hidden checkpoints, work stays uncommitted)'}")
        print(trailers_line())  # O(file)
        print(listing())
    elif cmd == "trailers":  # O(1)
        error = trailers_command(rest[1:])  # O(a + file)
        if error:  # O(1)
            print(error, file=sys.stderr)  # O(1)
            print(usage, file=sys.stderr)  # O(1)
            return 2  # O(1)
    elif cmd == "apply":
        final_tree = "--final-tree" in rest[1:]
        squash, trailers, error = apply_options([a for a in rest[1:] if a != "--final-tree"])
        if error:
            print(error, file=sys.stderr)
            print(usage, file=sys.stderr)
            return 2
        return apply(squash=squash, trailers=trailers, final_tree=final_tree, plan=found, shown=plan)
    elif cmd == "baseline":
        try:
            result = baseline(plan_file)
        except BaselineError as e:
            print(e, file=sys.stderr)
            return 2
        except SystemExit as e:  # a failed git call exits through sys.exit(message): an error (2), not "some differ" (1)
            if not isinstance(e.code, str):
                raise
            print(e.code, file=sys.stderr)
            return 2
        print("\n".join([result.header, *result.actions]))
        return 1 if result.actions else 0
    elif cmd == "clean":
        clean()
    else:
        print(usage, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
