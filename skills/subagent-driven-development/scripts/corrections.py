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
# Complexity notation:
#   b = bytes of the corrections file (at most 2048), n = lines in it
from __future__ import annotations  # O(1)

import argparse  # O(1)
import os  # O(1)
import re  # O(1)
import subprocess  # O(1)
import sys  # O(1)
from pathlib import Path  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
import jsonfile  # O(1)
import feedback  # the secret, e-mail and home-path pattern table | O(1)

FILE = "docs/superlite/corrections.md"  # O(1)
MAX_BYTES = 2048  # O(1)
MAX_LINE = 300  # O(1)
HEADER = ("# Corrections\n\nOne line per correction from the user; superlite gives this file to every run. "
          "Managed by sl corrections.\n\n")  # O(1)


def _read(root: Path) -> str | None:  # O(b)
    """The file's text, or None when it is absent, unreadable or over the cap."""
    try:  # O(1)
        p = Path(root) / FILE  # O(1)
        if p.stat().st_size > MAX_BYTES:  # O(1)
            return None  # O(1)
        return p.read_bytes().decode("utf-8").replace("\r\n", "\n")  # O(b)
    except (OSError, ValueError):  # O(1)
        return None  # O(1)


def _frontmatter(text: str) -> str:  # O(b)
    """The leading `---` ... `---` block with its closing line as written; "" when there is none or it never closes."""
    if not text.startswith("---\n"):  # O(1)
        return ""  # O(1)
    pos = 4  # O(1)
    while pos <= len(text):  # O(b)
        end = text.find("\n", pos)  # O(b)
        ln = text[pos:] if end < 0 else text[pos:end]  # O(b)
        if ln.rstrip() == "---":  # O(1)
            return text[:pos] + ln + "\n"  # the closing line as written | O(b)
        if end < 0:  # O(1)
            return ""  # O(1)
        pos = end + 1  # O(1)
    return ""  # O(1)


def _items(body: str) -> list[str]:  # O(b)
    return [ln[2:] for ln in body.split("\n") if ln.startswith("- ")]  # O(b)


def lines(root: Path) -> list[str]:  # O(b)
    text = _read(root)  # O(b)
    if text is None:  # O(1)
        return []  # O(1)
    return [ln[2:] for ln in text[len(_frontmatter(text)):].split("\n") if ln.startswith("- ")]  # O(b)


def main_checkout(root: Path) -> Path | None:  # O(1), file reads only
    """The main checkout of a linked worktree, from root's `.git` file (`gitdir: <m>/.git/worktrees/<name>`); else None."""
    try:  # O(1)
        r = Path(root)  # O(1)
        g = r / ".git"  # O(1)
        if not g.is_file():  # O(1)
            return None  # O(1)
        first = g.read_bytes()[:4096].decode("utf-8").split("\n", 1)[0].strip()  # O(1)
        if not first.startswith("gitdir:"):  # O(1)
            return None  # O(1)
        m = re.match(r"^(.+)/\.git/worktrees/[^/]+$", first[len("gitdir:"):].strip().rstrip("/"))  # O(1)
        if m is None:  # O(1)
            return None  # O(1)
        main = Path(m.group(1))  # O(1)
        if not main.is_absolute():  # O(1)
            main = r / main  # O(1)
        if not (main / ".git").is_dir() or main.resolve() == r.resolve():  # O(1)
            return None  # O(1)
        return main  # O(1)
    except (OSError, ValueError):  # O(1)
        return None  # O(1)


def section(root: Path) -> str | None:  # O(b)
    try:  # fail open | O(1)
        got = lines(root)  # O(b)
        main = main_checkout(root)  # O(1)
        if main is not None:  # the main checkout's lines this file lacks | O(b)
            seen = {_key(ln) for ln in got}  # O(n)
            for ln in lines(main):  # O(n)
                if _key(ln) not in seen:  # O(1)
                    seen.add(_key(ln))  # O(1)
                    got.append(ln)  # O(1)
    except Exception:  # O(1)
        return None  # O(1)
    if not got:  # O(1)
        return None  # O(1)
    return "## Corrections (binding, from the user)\n\n" + "\n".join("- " + ln for ln in got)  # O(b)


def _render(items: list[str], prefix: str = "") -> str:  # O(b)
    return prefix + HEADER + "".join("- " + ln + "\n" for ln in items)  # O(b)


def _write(root: Path, items: list[str], prefix: str = "") -> None:  # O(b)
    p = Path(root) / FILE  # O(1)
    p.parent.mkdir(parents=True, exist_ok=True)  # O(1)
    jsonfile.write_atomic(p, _render(items, prefix).encode("utf-8"), mode=0o600)  # atomic | O(b)


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:  # O(1) + one git process
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}  # O(1)
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, env=env)  # O(1)


def _default_branch(root: Path) -> str | None:  # O(1) + up to six git processes
    """The checked-out branch when the checkout has a remote and it is the default branch; else None."""
    def g(top: str | Path, *args: str) -> tuple[int, str, str]:  # O(1) + one git process
        p = _git(Path(top), *args)  # O(1)
        return p.returncode, p.stdout.strip(), p.stderr.strip()  # O(1)

    if not g(root, "remote")[1]:  # O(1)
        return None  # O(1)
    # the full name: `--short` answers `heads/main` when a tag is also called main | O(1)
    branch = g(root, "symbolic-ref", "-q", "HEAD")[1].removeprefix("refs/heads/")  # empty when detached | O(1)
    if not branch:  # O(1)
        return None  # O(1)
    import finish  # lazy | O(1)
    ref = finish._default_ref(g, root)  # O(1)
    # `remotes/origin/main` is the short name when a local branch is called origin/main | O(1)
    return branch if ref is not None and ref.removeprefix("remotes/").removeprefix("origin/") == branch else None  # O(1)


def _commit(root: Path, label: str) -> str:  # O(1) + up to nine git processes
    """"" when committed or not in a work tree; else `; not committed: <the default branch and the next step, or git's last line>`."""
    try:  # O(1)
        inside = _git(root, "rev-parse", "--is-inside-work-tree")  # O(1)
    except OSError:  # O(1)
        return ""  # O(1)
    if inside.returncode != 0 or inside.stdout.strip() != "true":  # O(1)
        return ""  # O(1)
    branch = _default_branch(root)  # O(1)
    if branch is not None:  # before `git add`: nothing is staged | O(1)
        return (f"; not committed: {branch} is the default branch of a checkout with a remote; "
                f"next: commit {FILE} on a branch and open a pull request")  # O(1)
    step = _git(root, "add", "--", FILE)  # O(1)
    if step.returncode == 0:  # O(1)
        import autocommit  # lazy | O(1)
        trailers = autocommit.stored_trailers(root)  # the run's stored attribution lines (#1218) | O(file)
        step = _git(root, "commit", "-q", "-m", "corrections: " + label[:60], *(["-m", "\n".join(trailers)] if trailers else []), "--", FILE)  # O(1)
    if step.returncode == 0:  # O(1)
        return ""  # O(1)
    out = [ln for ln in (step.stderr + "\n" + step.stdout).splitlines() if ln.strip()]  # O(1)
    return "; not committed: " + (out[-1].strip() if out else "git failed")  # O(1)


def _key(text: str) -> str:  # O(w)
    return " ".join(text.split()).casefold()  # O(w)


def add(root: Path, text: str, commit: bool = True) -> tuple[int, str]:  # O(b) + git processes
    text = " ".join(str(text).split())  # O(w)
    if text.startswith("- "):  # O(1)
        text = text[2:].strip()  # O(w)
    elif text == "-":  # O(1)
        text = ""  # O(1)
    if not text:  # O(1)
        return 2, "corrections: refused: the text is empty"  # O(1)
    if len(text) > MAX_LINE:  # checked before anything truncates | O(1)
        return 2, f"corrections: refused: the text is {len(text)} characters; the limit is {MAX_LINE} characters"  # O(1)
    scrubbed = feedback.scrub(text)  # O(w)
    if "<secret>" in scrubbed or "<email>" in scrubbed:  # O(w)
        return 2, "corrections: refused: the text holds a secret or an email address"  # O(1)
    for rx, repl in feedback.SCRUB[:2]:  # the home-path patterns | O(1)
        text = rx.sub(repl, text)  # O(w)
    p = Path(root) / FILE  # O(1)
    snap = _read(root)  # one read per mutation | O(b)
    if p.exists() and snap is None:  # a hand-edited file over the cap or unreadable | O(b)
        return 2, f"corrections: refused: {FILE} is unreadable or over the {MAX_BYTES}-byte cap; edit it by hand"  # O(1)
    prefix = _frontmatter(snap or "")  # O(b)
    items = _items((snap or "")[len(prefix):])  # O(b)
    if _key(text) in {_key(i) for i in items}:  # O(n)
        return 0, "corrections: already recorded"  # O(1)
    items.append(text)  # O(1)
    size = len(_render(items, prefix).encode("utf-8"))  # O(b)
    if size > MAX_BYTES:  # O(1)
        return 2, (f"corrections: refused: the file would pass the {MAX_BYTES}-byte cap ({size} bytes); "
                   "drop a line with sl corrections rm N")  # O(1)
    _write(root, items, prefix)  # O(b)
    msg = f"corrections: added ({len(items)} line{'s' if len(items) != 1 else ''}, {size}/{MAX_BYTES} bytes)"  # O(1)
    return 0, msg + (_commit(root, text) if commit else "")  # O(1)


def remove(root: Path, n: int, commit: bool = True) -> tuple[int, str]:  # O(b) + git processes
    snap = _read(root)  # one read per mutation | O(b)
    if snap is None and (Path(root) / FILE).exists():  # unreadable or over the cap: leave it | O(b)
        return 2, f"corrections: refused: {FILE} is unreadable or over the {MAX_BYTES}-byte cap; edit it by hand"  # O(1)
    prefix = _frontmatter(snap or "")  # O(b)
    items = _items((snap or "")[len(prefix):])  # O(b)
    if not 1 <= n <= len(items):  # O(1)
        return 2, f"corrections: refused: no line {n} (the file has {len(items)})"  # O(1)
    gone = items.pop(n - 1)  # O(n)
    size = len(_render(items, prefix).encode("utf-8"))  # O(b)
    if size > MAX_BYTES:  # the rewrite adds the header a hand-made file lacks | O(1)
        return 2, f"corrections: refused: the file would pass the {MAX_BYTES}-byte cap ({size} bytes); edit it by hand"  # O(1)
    _write(root, items, prefix)  # O(b)
    msg = f"corrections: removed line {n} ({len(items)} left, {size}/{MAX_BYTES} bytes)"  # O(1)
    return 0, msg + (_commit(root, "remove " + gone) if commit else "")  # O(1)


def _root(given: str | Path | None) -> Path:  # O(1) + one git process
    if given:  # O(1)
        return Path(given)  # O(1)
    try:  # O(1)
        top = _git(Path.cwd(), "rev-parse", "--show-toplevel")  # O(1)
        if top.returncode == 0 and top.stdout.strip():  # O(1)
            return Path(top.stdout.strip())  # O(1)
    except OSError:  # O(1)
        pass  # O(1)
    return Path.cwd()  # O(1)


def main(argv: list[str] | None = None) -> int:  # O(b) + git processes
    ap = argparse.ArgumentParser(prog="corrections", description="Project corrections the user gave superlite.",
                                 epilog="--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)")  # O(1)
    ap.add_argument("--root", default=None, help="project folder (default: the git top level, else here)")  # O(1)
    sub = ap.add_subparsers(dest="cmd", required=True)  # O(1)
    pa = sub.add_parser("add")  # O(1)
    pa.add_argument("text", nargs="+")  # O(1)
    sub.add_parser("list")  # O(1)
    pr = sub.add_parser("rm")  # O(1)
    pr.add_argument("n", type=int)  # O(1)
    for sp in (pa, pr, sub.choices["list"]):  # --root also after the verb | O(1)
        sp.add_argument("--root", dest="root_after", default=None)  # O(1)
    ap.add_argument("--plan", help="accepted and ignored (#336)")  # accepted and ignored (#1346) | O(1)
    for sp in dict.fromkeys(sub.choices.values()):  # --plan after the verb is accepted and ignored (#1346) | O(1)
        if "--plan" not in sp._option_string_actions:  # O(1)
            sp.add_argument("--plan", default=argparse.SUPPRESS, help="accepted and ignored (#336)")  # O(1)
    try:  # O(1)
        a = ap.parse_args(argv)  # O(1)
    except SystemExit as e:  # O(1)
        return 2 if e.code else 0  # O(1)
    root = _root(a.root_after or a.root)  # O(1)
    if a.cmd == "add":  # O(1)
        code, msg = add(root, " ".join(a.text))  # O(b)
    elif a.cmd == "rm":  # O(1)
        code, msg = remove(root, a.n)  # O(b)
    else:  # O(1)
        got = lines(root)  # O(b)
        code, msg = 0, "\n".join(f"{i}. {ln}" for i, ln in enumerate(got, 1)) if got else "corrections: none"  # O(b)
    print(msg, file=sys.stderr if code else sys.stdout)  # O(1)
    return code  # O(1)


if __name__ == "__main__":  # O(1)
    sys.exit(main())  # O(1)
