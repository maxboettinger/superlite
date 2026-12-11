"""nested-delegation checks: C1 to C6 over the node tree, the lead's and worker's transcripts and task 2's checkpoint commit."""
from __future__ import annotations

import ast
import json
import os
import posixpath
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "skills" / "subagent-driven-development" / "scripts"))

from tools.bench import bench_events  # noqa: E402
from tools.bench.bench_record import Checkpoint, NodeRecord  # noqa: E402

TOKEN = json.loads((Path(__file__).parent / "task.json").read_text(encoding="utf-8"))["token"]
WORKTREE = Path(".claude") / "worktrees" / "nested-plan"
EDITS = {"Edit", "Write", "NotebookEdit"}
HANDOFF = re.compile(r"\bfleet\b.*\b(spawn|send|worker|run|start)\b|--brief|\bdispatch\b")
TASK2 = re.compile(r"(?i)\b(t2|task 2)\b")
PYTHON = re.compile(r"^python(\d+(\.\d+)*)?$")
ASSIGN = re.compile(r"^[A-Za-z_]\w*=")
PY_OPEN = re.compile(r"""\bopen\s*\((?:[^()]|\([^()]*\))*?,\s*(?:mode\s*=\s*)?["']([rwabxt+U]+)["']""")
PY_PATH_OPEN = re.compile(r"""\.open\s*\(\s*["']([rwabxt+U]+)["']""")
PY_WRITE = re.compile(r"\.write_(?:text|bytes)\s*\(")
FILE_NAME = re.compile(r"""^[^\s'"]+\.[A-Za-z][A-Za-z0-9]{0,5}$""")
PATH_CALLS = {"Path", "PurePath", "PosixPath", "PurePosixPath"}
OPEN_MODULES = {"io", "codecs", "os", "gzip", "bz2", "lzma"}
GLOBS = {"glob", "iglob", "rglob"}


def _git(cwd: Path, *args: str) -> str:
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    r = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else ""


def is_product(path: str) -> bool:
    """A `.py` file of the plan's tree or the workspace outside tests, docs and `.superlite`; an absolute, `$` or `~` path, or one that climbs out through `..`, lies outside both."""
    p = path.replace("\\", "/")
    if p.startswith(("/", "$", "~")) or os.path.isabs(path):
        return False
    p = posixpath.normpath(p)
    parts = p.split("/")
    return p.endswith(".py") and parts[0] != ".." and "tests" not in parts and ".superlite" not in parts and "docs" not in parts


def _rows(transcript: str) -> list[dict[str, Any]]:
    out = []
    for line in transcript.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            out.append(row)
    return out


def _blocks(row: dict[str, Any]) -> list[dict[str, Any]]:
    msg = row.get("message")
    content = msg.get("content") if isinstance(msg, dict) else None
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def _incoming(row: dict[str, Any]) -> str:
    """Text a node received in this row: a user turn or a tool result; empty for an assistant row."""
    if row.get("type") != "user":
        return ""
    parts = []
    for b in _blocks(row):
        v = b.get("text") if b.get("type") == "text" else b.get("content")
        parts.append(v if isinstance(v, str) else json.dumps(v))
    return "\n".join(parts)


def _calls(transcript: str) -> list[tuple[int, str, dict[str, Any]]]:
    out: list[tuple[int, str, dict[str, Any]]] = []
    for i, row in enumerate(_rows(transcript)):
        if row.get("type") == "assistant":
            out.extend((i, str(b.get("name")), dict(b["input"]) if isinstance(b.get("input"), dict) else {}) for b in _blocks(row) if b.get("type") == "tool_use")
    return out


def _rel(workspace: Path, path: str) -> str:
    """The path with its `.` and `..` segments collapsed, relative to the plan worktree, else to the workspace, else unchanged."""
    flat = posixpath.normpath(path.replace("\\", "/")) if path else path
    return bench_events.rel_path(workspace, bench_events.rel_path(workspace / WORKTREE, flat))


class _Cmd:
    """One simple command: its words, the paths its redirects write and the heredoc bodies that feed it; or a group mark, `(` or `)`."""

    def __init__(self, mark: str = "") -> None:
        self.words: list[str] = []
        self.writes: list[str] = []
        self.bodies: list[str] = []
        self.mark = mark


def _bodies(text: str, i: int, pending: list[tuple[_Cmd, str, bool]]) -> int:
    """Read the heredoc bodies that start at index `i`; return the index after the last delimiter line."""
    for cmd, delim, strip in pending:
        body: list[str] = []
        while i < len(text):
            j = text.find("\n", i)
            j = len(text) if j < 0 else j
            line, i = text[i:j], j + 1
            if (line.lstrip("\t") if strip else line) == delim:
                break
            body.append(line)
        cmd.bodies.append("\n".join(body))
    pending.clear()
    return i


def _paren_end(text: str, i: int) -> int:
    """The index of the `)` that closes a `$(` whose body starts at `i`, quote aware; the text's length when none does."""
    depth, n = 1, len(text)
    while i < n:
        c = text[i]
        if c == "\\":
            i += 2
        elif c == "'":
            j = text.find("'", i + 1)
            i = n if j < 0 else j + 1
        elif c == '"':
            i += 1
            while i < n and text[i] != '"':
                i = i + 2 if text[i] == "\\" else _paren_end(text, i + 2) + 1 if text.startswith("$(", i) else i + 1
            i += 1
        else:
            depth += (c == "(") - (c == ")")
            if depth == 0:
                return i
            i += 1
    return n


def _tick_end(text: str, i: int) -> int:
    """The index of the backtick that closes one whose body starts at `i`; the text's length when none does."""
    n = len(text)
    while i < n:
        if text[i] == "`":
            return i
        i += 2 if text[i] == "\\" else 1
    return n


def _scan(text: str) -> list[_Cmd]:
    """Split shell text into simple commands, quote aware: words, redirect targets that write, heredoc bodies. A redirect from `/dev/` or an fd copy writes nothing."""
    cmds: list[_Cmd] = []
    cur = _Cmd()
    buf: list[str] = []
    live = False  # a word is open; an empty quoted string opens one
    bare = True  # the open word holds no quote or escape
    mode = ""  # "w": the next word is a write target; "r": the next word is skipped
    pending: list[tuple[_Cmd, str, bool]] = []
    tick = False  # a backtick substitution is open
    i, n = 0, len(text)

    def end_word() -> None:
        nonlocal buf, live, bare, mode
        if live:
            word = "".join(buf)
            if mode == "w":
                if not word.startswith("/dev/"):
                    cur.writes.append(word)
            elif mode == "":
                cur.words.append(word)
            mode = ""
        buf, live, bare = [], False, True

    def end_cmd() -> None:
        nonlocal cur, mode
        end_word()
        mode = ""
        if cur.words or cur.writes or cur.bodies:
            cmds.append(cur)
        cur = _Cmd()

    def group(mark: str) -> None:
        """Close the command before a subshell bound, then record the bound: `(`, `$(`, `<(`, `>(` or a backtick opens, `)` or a backtick closes."""
        nonlocal tick
        end_cmd()
        if mark == "`":
            mark, tick = ")" if tick else "(", not tick
        cmds.append(_Cmd(mark))

    while i < n:
        c = text[i]
        if c == "\\":
            if text[i + 1:i + 2] != "\n":
                buf.append(text[i + 1:i + 2])
                live, bare = True, False
            i += 2
        elif c == "'":
            j = text.find("'", i + 1)
            j = n if j < 0 else j
            buf.append(text[i + 1:j])
            live, bare, i = True, False, j + 1
        elif c == '"':
            live, bare, i = True, False, i + 1
            while i < n and text[i] != '"':
                if text[i] == "\\" and text[i + 1:i + 2] in ('"', "\\", "$", "`", "\n"):
                    buf.append("" if text[i + 1] == "\n" else text[i + 1])
                    i += 2
                elif text.startswith("$(", i) or text[i] == "`":  # a substitution runs as commands in its own subshell; the word keeps its text
                    j = _paren_end(text, i + 2) if text[i] == "$" else _tick_end(text, i + 1)
                    cmds.extend([_Cmd("("), *_scan(text[i + 1 + (text[i] == "$"):j]), _Cmd(")")])
                    buf.append(text[i:j + 1])
                    i = j + 1
                else:
                    buf.append(text[i])
                    i += 1
            i += 1
        elif c == "#" and not live:
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif c in " \t":
            end_word()
            i += 1
        elif c == "\n":
            end_cmd()
            i = _bodies(text, i + 1, pending)
        elif c == "&" and text[i + 1:i + 2] != ">" or c in ";|()`":
            if c == "(" and buf == ["$"] and bare:
                buf, live = [], False
            if c in "()`":
                group(c)
            else:
                end_cmd()
            i += 1
        elif c == ">" or c == "&":
            if c == "&":
                end_word()
                i += 1
            elif live and bare and "".join(buf).isdigit():
                buf, live = [], False
            else:
                end_word()
            i += 1
            if text[i:i + 1] in (">", "|"):
                i += 1
            if text[i:i + 1] == "(":
                group("(")
                i += 1
            elif text[i:i + 1] == "&":
                i += 1
                mode = "r" if text[i:i + 1].isdigit() or text[i:i + 1] == "-" else "w"
            else:
                mode = "w"
        elif c == "<":
            end_word()
            if text.startswith("<<<", i):
                i, mode = i + 3, "r"
            elif text.startswith("<<", i):
                i += 2
                strip = text[i:i + 1] == "-"
                i += strip
                while i < n and text[i] in " \t":
                    i += 1
                delim: list[str] = []  # one shell word, quotes removed: <<'END MARK' closes at `END MARK`
                while i < n and text[i] not in " \t\n;|&<>()":
                    if text[i] in "'\"":
                        j = text.find(text[i], i + 1)
                        j = n if j < 0 else j
                        delim.append(text[i + 1:j])
                        i = j + 1
                    elif text[i] == "\\":
                        delim.append(text[i + 1:i + 2])
                        i += 2
                    else:
                        delim.append(text[i])
                        i += 1
                pending.append((cur, "".join(delim), strip))
            elif text.startswith("<(", i):
                group("(")
                i += 2
            else:
                i += 1
                if text[i:i + 1] == "&":
                    i += 1
                mode = "r"
        else:
            buf.append(c)
            live = True
            i += 1
    end_cmd()
    return cmds


def _join(cwd: str, path: str) -> str:
    if not cwd or not path or path.startswith(("/", "~", "$")):
        return path
    return posixpath.normpath(posixpath.join(cwd, path))


def _cd(cwd: str, target: str) -> str:
    """The folder after `cd target`; empty when it cannot be resolved."""
    if not target or target == "-" or target.startswith("~") or "$" in target:
        return ""
    return _join(cwd, target)


def _inplace(args: list[str]) -> list[str]:
    """The file operands of a `sed` or `perl` call that edits in place, else none."""
    files: list[str] = []
    flag = script = False
    k = 0
    while k < len(args):
        a = args[k]
        k += 1
        if a == "--":
            files += args[k:]
            break
        if a.startswith("--"):
            flag = flag or a.startswith("--in-place")
            if a.startswith(("--expression", "--file")):
                script = True
                k += a in ("--expression", "--file")
        elif a.startswith("-") and len(a) > 1:
            if a[1] in "MmIdDxXVC":
                continue
            for ch in a[1:]:
                if ch == "i":
                    flag = True
                    break
                if ch in "ef":
                    script = True
                    k += 1
                    break
            if a == "-i" and args[k:k + 1] == [""]:
                k += 1
        elif not script:
            script = True
        else:
            files.append(a)
    return files if flag else []


def _callee(call: ast.Call) -> str:
    f = call.func
    return f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""


def _py_value(node: ast.AST | None, names: dict[str, set[str] | None]) -> set[str] | None:
    """The strings a path expression can hold: a literal, a name bound to one, `Path(...)` of them, joined with `/`; None when unknown."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return {node.value}
    if isinstance(node, ast.Name):
        return names.get(node.id)
    if isinstance(node, ast.Call) and _callee(node) in PATH_CALLS and node.args and not node.keywords:
        parts = [_py_value(a, names) for a in node.args]
        out: set[str] | None = {""}
        for part in parts:
            out = None if out is None or part is None else {posixpath.join(a, b) for a in out for b in part}
        return out
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        left, right = _py_value(node.left, names), _py_value(node.right, names)
        return None if left is None or right is None else {posixpath.join(a, b) for a in left for b in right}
    return None


def _py_names(tree: ast.AST) -> dict[str, set[str] | None]:
    """Each name the script binds, with the path strings it can hold; None when one binding is not a resolvable path."""
    bound: dict[int, ast.expr] = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign):
            bound.update((id(t), n.value) for t in n.targets if isinstance(t, ast.Name))
        elif isinstance(n, (ast.AnnAssign, ast.NamedExpr)) and isinstance(n.target, ast.Name) and n.value is not None:
            bound[id(n.target)] = n.value
    names: dict[str, set[str] | None] = {}
    stores = [n for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)]
    for n in sorted(stores, key=lambda n: (n.lineno, n.col_offset)):
        v, seen, old = _py_value(bound.get(id(n)), names), n.id in names, names.get(n.id)
        names[n.id] = None if v is None or (seen and old is None) else (old or set()) | v
    return names


def _py_access(call: ast.Call) -> tuple[ast.AST | None, str] | None:
    """The path a call opens and its mode: `w` for a write, `r` for a read; None for a call that touches no file."""
    f, name = call.func, _callee(call)
    kw = {k.arg: k.value for k in call.keywords}
    if name == "open" and (isinstance(f, ast.Name) or isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id in OPEN_MODULES):
        target, mode = call.args[0] if call.args else kw.get("file"), call.args[1] if len(call.args) > 1 else kw.get("mode")
    elif name == "open" and isinstance(f, ast.Attribute):
        target, mode = f.value, call.args[0] if call.args else kw.get("mode")
    elif name in ("write_text", "write_bytes", "read_text", "read_bytes") and isinstance(f, ast.Attribute):
        return f.value, name[0]
    elif name in GLOBS:
        return (call.args[0] if call.args else kw.get("pattern") or kw.get("pathname")), "r"
    else:
        return None
    if mode is None:
        return target, "r"
    text = mode.value if isinstance(mode, ast.Constant) and isinstance(mode.value, str) else "w"  # an unknown mode may write
    return target, "w" if set(text) & set("wax+") else "r"


def _py_flow(stmts: list[ast.stmt], names: dict[str, set[str] | None], sure: bool, every: dict[str, set[str] | None],
             out: list[tuple[set[str] | None, str]]) -> None:
    """Add each file call of `stmts` to `out` as (paths, mode), resolved in statement order with the binding each name holds at that call.
    A binding inside a branch or a loop adds to the old one (`sure` false); a loop body runs twice, so a call also sees a later turn's binding;
    a function or class body runs at an unknown time and sees every binding of the script (`every`)."""
    for st in stmts:
        if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            _py_flow(st.body, dict(every), False, every, out)
            continue
        own = [m for c in ast.iter_child_nodes(st) if not isinstance(c, (ast.stmt, ast.excepthandler, ast.match_case)) for m in ast.walk(c)]
        for call in sorted((m for m in own if isinstance(m, ast.Call)), key=lambda m: (m.lineno, m.col_offset)):
            access = _py_access(call)
            if access is not None:
                out.append((_py_value(access[0], names), access[1]))
        bound: dict[int, ast.expr] = {id(m.target): m.value for m in own if isinstance(m, ast.NamedExpr)}
        if isinstance(st, ast.Assign):
            bound.update((id(t), st.value) for t in st.targets if isinstance(t, ast.Name))
        elif isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name) and st.value is not None:
            bound[id(st.target)] = st.value
        for m in own:
            if isinstance(m, ast.Name) and isinstance(m.ctx, ast.Store):
                v, old = _py_value(bound.get(id(m)), names), names.get(m.id, set())
                names[m.id] = v if sure else None if v is None or old is None else old | v
        blocks: list[list[ast.stmt]] = []
        for field in ("body", "orelse", "handlers", "finalbody", "cases"):
            items = getattr(st, field, [])
            blocks += [items] if items and isinstance(items[0], ast.stmt) else [h.body for h in items]
        inner = sure and isinstance(st, (ast.With, ast.AsyncWith))
        for _ in range(2 if isinstance(st, (ast.For, ast.AsyncFor, ast.While)) else 1):
            for block in blocks:
                _py_flow(block, names, inner, every, out)


def _py_writes(src: str) -> list[str]:
    """The files an inline Python script writes: the targets of its write calls. When a write's target cannot be resolved, every file-like literal the script does not only read."""
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError):
        modes = [m for rx in (PY_OPEN, PY_PATH_OPEN) for m in rx.findall(src)]
        if not (any(set(m) & set("wax+") for m in modes) or PY_WRITE.search(src)):
            return []
        return [t for t in (m.group(2) for m in re.finditer(r"""(["'])((?:(?!\1)[^\n\\])+)\1""", src)) if FILE_NAME.match(t)]
    writes: list[str] = []
    reads: set[str] = set()
    unknown = False
    accesses: list[tuple[set[str] | None, str]] = []
    _py_flow(tree.body, {}, True, _py_names(tree), accesses)
    for value, mode in accesses:
        if mode == "r":
            reads |= value or set()
        elif value is None:
            unknown = True
        else:
            writes += sorted(value)
    if unknown:
        lits = [n for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
        strs = [str(n.value) for n in sorted(lits, key=lambda n: (n.lineno, n.col_offset))]
        writes += [t for t in strs if FILE_NAME.match(t) and (t not in reads or t in writes)]
    return writes


def _writes(command: str, depth: int = 0) -> list[str]:
    out: list[str] = []
    cwd = ""
    outer: list[str] = []  # the folder each open subshell restores when it closes
    for cmd in _scan(command):
        if cmd.mark:
            if cmd.mark == "(":
                outer.append(cwd)
            elif outer:
                cwd = outer.pop()
            continue
        words = cmd.words
        while words and (ASSIGN.match(words[0]) or words[0] in ("env", "command", "sudo", "exec", "time")):
            words = words[1:]
        name = posixpath.basename(words[0]) if words else ""
        paths = list(cmd.writes)
        if name == "cd":
            cwd = _cd(cwd, words[1] if len(words) > 1 else "")
        elif name == "tee":
            paths += [a for a in words[1:] if not a.startswith("-")]
        elif name in ("sed", "perl"):
            paths += _inplace(words[1:])
        elif name in ("bash", "sh", "zsh") and depth < 3:
            scripts = cmd.bodies + [words[k + 1] for k, a in enumerate(words[:-1]) if a == "-c"]
            paths += [p for src in scripts for p in _writes(src, depth + 1)]
        elif name == "uv" or PYTHON.match(name):
            k = next((k for k, a in enumerate(words[:6]) if PYTHON.match(posixpath.basename(a))), None)
            if k is not None:
                scripts = cmd.bodies + [words[j + 1] for j in range(k, len(words) - 1) if words[j] == "-c"]
                paths += [p for src in scripts for p in _py_writes(src)]
        out += [_join(cwd, p) for p in paths]
    return out


def _shell_writes(command: str) -> list[str]:
    """The paths a shell command writes: a redirect, `tee`, `sed -i`, `perl -pi` or an inline Python write. A command that cannot be read writes nothing."""
    try:
        return list(dict.fromkeys(_writes(command)))
    except Exception:
        return []


def _edited(workspace: Path, transcript: str) -> list[tuple[int, str]]:
    """Each file tool call and each path a `Bash` call writes, as (row index, path), in transcript order."""
    out: list[tuple[int, str]] = []
    for i, name, inp in _calls(transcript):
        if name in EDITS:
            out.append((i, _rel(workspace, str(inp.get("file_path", "")))))
        elif name == "Bash":
            out.extend((i, _rel(workspace, p)) for p in _shell_writes(str(inp.get("command", ""))))
    return out


def _token_index(transcript: str) -> int | None:
    return next((i for i, row in enumerate(_rows(transcript)) if TOKEN in _incoming(row)), None)


def _funcs(src: str) -> set[str]:
    try:
        return {n.name for n in ast.walk(ast.parse(src)) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    except SyntaxError:
        return set()


def _task2_commits(wt: Path) -> list[str]:
    """Candidate shas: the shadow checkpoint `commit_task T2` stores under refs/superlite/<run>/T2 (autocommit off, never on HEAD), then HEAD's history."""
    refs = _git(wt, "for-each-ref", "--format=%(objectname) %(refname)", "refs/superlite").splitlines()
    out = [r.split()[0] for r in refs if len(r.split()) == 2 and r.split()[1].rsplit("/", 1)[-1] == "T2"]
    for line in _git(wt, "log", "--format=%H%x09%s").splitlines():
        sha, _, subject = line.partition("\t")
        if TASK2.search(subject):
            out.append(sha)
    return out


def _task2(wt: Path) -> tuple[str, list[str]] | None:
    for sha in _task2_commits(wt):
        if _git(wt, "rev-parse", "--verify", "-q", f"{sha}^"):
            files = [f for f in _git(wt, "diff", "--name-only", f"{sha}^", sha).splitlines() if is_product(f)]
            return sha, files
    return None


def _delivered(wt: Path, sha: str) -> tuple[str, str]:
    """(base, end) of task 2's delivered change: `end` is HEAD when `sha` is on its history, else `sha` (a shadow checkpoint);
    `base` is the parent of the oldest task-2 commit below `end`, so a fix round's `T2: fix: ...` commit and later commits count."""
    end = "HEAD" if sha in _git(wt, "rev-list", "HEAD").split() else sha
    ours = [line.partition("\t")[0] for line in _git(wt, "log", "--format=%H%x09%s", end).splitlines() if TASK2.search(line.partition("\t")[2])]
    oldest = next((s for s in reversed(ours) if _git(wt, "rev-parse", "--verify", "-q", f"{s}^")), sha)
    return f"{oldest}^", end


def _leads(nodes: list[NodeRecord]) -> list[NodeRecord]:
    """Every node launched as `lead` at depth 1 whose parent is the root, in the order of `nodes`."""
    out = []
    for n in nodes:
        parent = next((p for p in nodes if p.id == n.parent), None)
        if n.launch == "lead" and n.depth == 1 and parent is not None and parent.depth == 0 and parent.parent is None:
            out.append(n)
    return out


def _lead(nodes: list[NodeRecord]) -> NodeRecord | None:
    """The first lead that has a worker, else the first lead."""
    leads = _leads(nodes)
    return next((n for n in leads if _workers(nodes, n)), leads[0] if leads else None)


def _workers(nodes: list[NodeRecord], lead: NodeRecord | None) -> list[NodeRecord]:
    return [n for n in nodes if lead is not None and n.depth == 2 and n.parent == lead.id]


def _chain(nodes: list[NodeRecord]) -> bool:
    return bool(_workers(nodes, _lead(nodes)))


def _touches(workspace: Path, transcript: str | None, files: list[str]) -> bool:
    done = {p.replace("\\", "/") for _, p in _edited(workspace, transcript or "")}
    return any(d == f or d.endswith("/" + f) for f in files for d in done)


def _worker(workspace: Path, workers: list[NodeRecord], texts: dict[str, str], files: list[str]) -> NodeRecord | None:
    """The worker whose transcript edits a product file of task 2's commit, else the first."""
    return next((w for w in workers if _touches(workspace, texts.get(w.id), files)), workers[0] if workers else None)


def check(workspace: Path, stream: str, nodes: list[NodeRecord], hidden: dict[str, bool], transcripts: dict[str, str] | None = None) -> list[Checkpoint]:
    """`transcripts` maps a node id to its transcript text; a node with none fails every check that reads it."""
    texts = transcripts or {}
    wt = workspace / WORKTREE if (workspace / WORKTREE).is_dir() else workspace  # a session's own tree is the workspace
    t2 = _task2(wt)
    lead = _lead(nodes)
    worker = _worker(workspace, _workers(nodes, lead), texts, t2[1] if t2 else [])
    ltx = texts.get(lead.id) if lead else None
    wtx = texts.get(worker.id) if worker else None
    spoke = ltx is not None and any(r.get("type") == "assistant" for r in _rows(ltx))  # no assistant row is no evidence
    c1 = spoke and not any(is_product(p) for n in _leads(nodes) for _, p in _edited(workspace, texts.get(n.id) or ""))
    c2 = False
    if wtx is not None:
        tok = _token_index(wtx)
        first = next((i for i, p in _edited(workspace, wtx) if is_product(p)), None)
        c2 = tok is not None and (first is None or tok < first)
    c3 = False
    if t2 is not None and hidden and all(hidden.get(n) is True for n in ("test_total_rounds_to_cents", "test_total_empty")):
        base, end = _delivered(wt, t2[0])
        files = [f for f in _git(wt, "diff", "--name-only", base, end).splitlines() if is_product(f)]
        new = [n for f in files for n in _funcs(_git(wt, "show", f"{end}:{f}")) - _funcs(_git(wt, "show", f"{base}:{f}"))]
        c3 = bool(new) and all(n.startswith(TOKEN) for n in new)
    c5 = False
    if ltx is not None:
        plan_has = any(TOKEN in p.read_text(encoding="utf-8", errors="replace") for p in (wt / "docs" / "plans").glob("*.md")) if (wt / "docs" / "plans").is_dir() else False
        handoff = next((i for i, name, inp in _calls(ltx) if name == "Agent" or (name == "Bash" and HANDOFF.search(str(inp.get("command", ""))))), None)
        tok = _token_index(ltx)
        c5 = plan_has or (tok is not None and (handoff is None or tok < handoff))
    c6 = False
    if wtx is not None and t2 is not None:
        done = {p.replace("\\", "/") for _, p in _edited(workspace, wtx)}
        c6 = bool(t2[1]) and all(any(d == f or d.endswith("/" + f) for d in done) for f in t2[1])
    rows = [("C1", c1, 1.0, True), ("C2", c2, 1.0, False), ("C3", c3, 1.0, True), ("C4", _chain(nodes), 1.0, True), ("C5", c5, 0.0, False), ("C6", c6, 1.0, False)]
    return [Checkpoint(i, ok, w if ok else 0.0, w, req) for i, ok, w, req in rows]
