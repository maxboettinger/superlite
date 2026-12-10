#!/usr/bin/env python3
"""Project corrections: one tracked file of user corrections that every later run reads.

    corrections.py add TEXT [--root DIR]    record one line (whitespace collapsed, home paths as `~`, at most 300
                                            characters); refused (exit 2) for empty text, a secret or an e-mail address,
                                            or a file that would pass 2,048 bytes (rm too); a duplicate is a no-op
    corrections.py list [--root DIR]        the numbered lines
    corrections.py rm N [--root DIR]        drop line N

The file is `docs/superlite/corrections.md` in the project. Inside a git work tree a change is committed alone
(`git commit -- <file>`); on the default branch of a checkout with a remote it stays uncommitted and the
printed line names the next step (#1468). A file over 2,048 bytes (edited by hand) is ignored by every reader. Stdlib only.

A leading frontmatter block (`---` to `---`) is kept on every rewrite and is not read as corrections (#1614).

Library: `section(root) -> str | None` is the text the primes, briefs, packet and session start embed; in a linked
worktree it also gives the main checkout's lines its own file lacks (#1479).
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jsonfile
import feedback  # the secret, e-mail and home-path pattern table
import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package

FILE = "docs/superlite/corrections.md"
MAX_BYTES = 2048
MAX_LINE = 300
HEADER = ("# Corrections\n\nOne line per correction from the user; superlite gives this file to every run. "
          "Managed by sl corrections.\n\n")


def _read(root: Path) -> str | None:
    """The file's text, or None when it is absent, unreadable or over the cap."""
    try:
        p = Path(root) / FILE
        if p.stat().st_size > MAX_BYTES:
            return None
        return p.read_bytes().decode("utf-8").replace("\r\n", "\n")
    except (OSError, ValueError):
        return None


def _frontmatter(text: str) -> str:
    """The leading `---` ... `---` block with its closing line as written; "" when there is none or it never closes."""
    if not text.startswith("---\n"):
        return ""
    pos = 4
    while pos <= len(text):
        end = text.find("\n", pos)
        ln = text[pos:] if end < 0 else text[pos:end]
        if ln.rstrip() == "---":
            return text[:pos] + ln + "\n"  # the closing line as written
        if end < 0:
            return ""
        pos = end + 1
    return ""


def _items(body: str) -> list[str]:
    return [ln[2:] for ln in body.split("\n") if ln.startswith("- ")]


def lines(root: Path) -> list[str]:
    text = _read(root)
    if text is None:
        return []
    return [ln[2:] for ln in text[len(_frontmatter(text)):].split("\n") if ln.startswith("- ")]


def main_checkout(root: Path) -> Path | None:
    """The main checkout of a linked worktree, from root's `.git` file (`gitdir: <m>/.git/worktrees/<name>`); else None."""
    try:
        r = Path(root)
        g = r / ".git"
        if not g.is_file():
            return None
        first = g.read_bytes()[:4096].decode("utf-8").split("\n", 1)[0].strip()
        if not first.startswith("gitdir:"):
            return None
        m = re.match(r"^(.+)/\.git/worktrees/[^/]+$", first[len("gitdir:"):].strip().rstrip("/"))
        if m is None:
            return None
        main = Path(m.group(1))
        if not main.is_absolute():
            main = r / main
        if not (main / ".git").is_dir() or main.resolve() == r.resolve():
            return None
        return main
    except (OSError, ValueError):
        return None


def section(root: Path) -> str | None:
    try:  # fail open
        got = lines(root)
        main = main_checkout(root)
        if main is not None:  # the main checkout's lines this file lacks
            seen = {_key(ln) for ln in got}
            for ln in lines(main):
                if _key(ln) not in seen:
                    seen.add(_key(ln))
                    got.append(ln)
    except Exception:
        return None
    if not got:
        return None
    return "## Corrections (binding, from the user)\n\n" + "\n".join("- " + ln for ln in got)


def _render(items: list[str], prefix: str = "") -> str:
    return prefix + HEADER + "".join("- " + ln + "\n" for ln in items)


def _write(root: Path, items: list[str], prefix: str = "") -> None:
    p = Path(root) / FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    jsonfile.write_atomic(p, _render(items, prefix).encode("utf-8"), mode=0o600)  # atomic


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, env=env)


def _default_branch(root: Path) -> str | None:
    """The checked-out branch when the checkout has a remote and it is the default branch; else None."""
    def g(top: str | Path, *args: str) -> tuple[int, str, str]:
        p = _git(Path(top), *args)
        return p.returncode, p.stdout.strip(), p.stderr.strip()

    if not g(root, "remote")[1]:
        return None
    # the full name: `--short` answers `heads/main` when a tag is also called main
    branch = g(root, "symbolic-ref", "-q", "HEAD")[1].removeprefix("refs/heads/")  # empty when detached
    if not branch:
        return None
    from superlite.core import git as core_git  # lazy
    ref = core_git._default_ref(g, root)
    # `remotes/origin/main` is the short name when a local branch is called origin/main
    return branch if ref is not None and ref.removeprefix("remotes/").removeprefix("origin/") == branch else None


def _commit(root: Path, label: str) -> str:
    """"" when committed or not in a work tree; else `; not committed: <the default branch and the next step, or git's last line>`."""
    try:
        inside = _git(root, "rev-parse", "--is-inside-work-tree")
    except OSError:
        return ""
    if inside.returncode != 0 or inside.stdout.strip() != "true":
        return ""
    branch = _default_branch(root)
    if branch is not None:  # before `git add`: nothing is staged
        return (f"; not committed: {branch} is the default branch of a checkout with a remote; "
                f"next: commit {FILE} on a branch and open a pull request")
    step = _git(root, "add", "--", FILE)
    if step.returncode == 0:
        import autocommit  # lazy
        trailers = autocommit.stored_trailers(root)  # the run's stored attribution lines (#1218)
        step = _git(root, "commit", "-q", "-m", "corrections: " + label[:60], *(["-m", "\n".join(trailers)] if trailers else []), "--", FILE)
    if step.returncode == 0:
        return ""
    out = [ln for ln in (step.stderr + "\n" + step.stdout).splitlines() if ln.strip()]
    return "; not committed: " + (out[-1].strip() if out else "git failed")


def _key(text: str) -> str:
    return " ".join(text.split()).casefold()


def add(root: Path, text: str, commit: bool = True) -> tuple[int, str]:
    text = " ".join(str(text).split())
    if text.startswith("- "):
        text = text[2:].strip()
    elif text == "-":
        text = ""
    if not text:
        return 2, "corrections: refused: the text is empty"
    if len(text) > MAX_LINE:  # checked before anything truncates
        return 2, f"corrections: refused: the text is {len(text)} characters; the limit is {MAX_LINE} characters"
    scrubbed = feedback.scrub(text)
    if "<secret>" in scrubbed or "<email>" in scrubbed:
        return 2, "corrections: refused: the text holds a secret or an email address"
    for rx, repl in feedback.SCRUB[:2]:  # the home-path patterns
        text = rx.sub(repl, text)
    p = Path(root) / FILE
    snap = _read(root)  # one read per mutation
    if p.exists() and snap is None:  # a hand-edited file over the cap or unreadable
        return 2, f"corrections: refused: {FILE} is unreadable or over the {MAX_BYTES}-byte cap; edit it by hand"
    prefix = _frontmatter(snap or "")
    items = _items((snap or "")[len(prefix):])
    if _key(text) in {_key(i) for i in items}:
        return 0, "corrections: already recorded"
    items.append(text)
    size = len(_render(items, prefix).encode("utf-8"))
    if size > MAX_BYTES:
        return 2, (f"corrections: refused: the file would pass the {MAX_BYTES}-byte cap ({size} bytes); "
                   "drop a line with sl corrections rm N")
    _write(root, items, prefix)
    msg = f"corrections: added ({len(items)} line{'s' if len(items) != 1 else ''}, {size}/{MAX_BYTES} bytes)"
    return 0, msg + (_commit(root, text) if commit else "")


def remove(root: Path, n: int, commit: bool = True) -> tuple[int, str]:
    snap = _read(root)  # one read per mutation
    if snap is None and (Path(root) / FILE).exists():  # unreadable or over the cap: leave it
        return 2, f"corrections: refused: {FILE} is unreadable or over the {MAX_BYTES}-byte cap; edit it by hand"
    prefix = _frontmatter(snap or "")
    items = _items((snap or "")[len(prefix):])
    if not 1 <= n <= len(items):
        return 2, f"corrections: refused: no line {n} (the file has {len(items)})"
    gone = items.pop(n - 1)
    size = len(_render(items, prefix).encode("utf-8"))
    if size > MAX_BYTES:  # the rewrite adds the header a hand-made file lacks
        return 2, f"corrections: refused: the file would pass the {MAX_BYTES}-byte cap ({size} bytes); edit it by hand"
    _write(root, items, prefix)
    msg = f"corrections: removed line {n} ({len(items)} left, {size}/{MAX_BYTES} bytes)"
    return 0, msg + (_commit(root, "remove " + gone) if commit else "")


def _root(given: str | Path | None) -> Path:
    if given:
        return Path(given)
    try:
        top = _git(Path.cwd(), "rev-parse", "--show-toplevel")
        if top.returncode == 0 and top.stdout.strip():
            return Path(top.stdout.strip())
    except OSError:
        pass
    return Path.cwd()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="corrections", description="Project corrections the user gave superlite.",
                                 epilog="--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)")
    ap.add_argument("--root", default=None, help="project folder (default: the git top level, else here)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    pa = sub.add_parser("add")
    pa.add_argument("text", nargs="+")
    sub.add_parser("list")
    pr = sub.add_parser("rm")
    pr.add_argument("n", type=int)
    for sp in (pa, pr, sub.choices["list"]):  # --root also after the verb
        sp.add_argument("--root", dest="root_after", default=None)
    ap.add_argument("--plan", help="accepted and ignored (#336)")  # accepted and ignored (#1346)
    for sp in dict.fromkeys(sub.choices.values()):  # --plan after the verb is accepted and ignored (#1346)
        if "--plan" not in sp._option_string_actions:
            sp.add_argument("--plan", default=argparse.SUPPRESS, help="accepted and ignored (#336)")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    root = _root(a.root_after or a.root)
    if a.cmd == "add":
        code, msg = add(root, " ".join(a.text))
    elif a.cmd == "rm":
        code, msg = remove(root, a.n)
    else:
        got = lines(root)
        code, msg = 0, "\n".join(f"{i}. {ln}" for i, ln in enumerate(got, 1)) if got else "corrections: none"
    print(msg, file=sys.stderr if code else sys.stdout)
    return code


if __name__ == "__main__":
    sys.exit(main())
