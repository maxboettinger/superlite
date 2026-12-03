#!/usr/bin/env python3
"""Build the Wave 0 (skeleton) brief from the plan alone; the coordinator authors nothing.

    wave0.py --plan PLAN [--out .superlite/briefs/wave0.md]

Writes `.superlite/briefs/wave0.md` (+ `wave0.json`: task id and owned paths) and prints the exact
Agent call line for superlite:implementer-haiku. The brief holds: the plan's Global constraints and
stack lines, the language facts the plan states (or the rule to infer them from the repo's marker
files), the Wave 0 task's Owns (the plan's own mechanical skeleton task, else a synthesized T0),
a language-neutral YAML stub spec from every task's Produces lines, and the done criteria.
Nothing here assumes a language. Stdlib only.
"""
# Complexity notation:
#   n = tasks in the plan, q = Produces items overall, L = plan text size
from __future__ import annotations  # O(1)
import argparse  # O(1)
import json  # O(1)
import re  # O(1)
import sys  # O(1)
import time  # O(1)
from pathlib import Path  # O(1)
from typing import TYPE_CHECKING, Any  # O(1)

if TYPE_CHECKING:  # O(1)
    from collections.abc import Sequence  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
import plan_tools as pt  # noqa: E402 | O(1)
import worktree  # noqa: E402 | O(1)

SUPERLITE = Path(__file__).resolve().parents[3]  # plugin root | O(1)
MANIFESTS = ("package.json", "pyproject.toml", "go.mod", "Cargo.toml", "Makefile", "pom.xml", "build.gradle", "Gemfile")  # O(1)
TEST_PATH = re.compile(r"(^|/)(tests?|__tests__)/|\.(test|spec)\.|(^|/)test_")  # O(1)
# Lockfile -> the command that installs from it, in the order the first match wins (#141); nothing is copied or installed globally.
LOCKFILES = [("uv.lock", "uv sync"), ("package-lock.json", "npm ci"), ("pnpm-lock.yaml", "pnpm install --frozen-lockfile"),  # O(1)
             ("bun.lock", "bun install --frozen-lockfile"), ("bun.lockb", "bun install --frozen-lockfile"),
             ("yarn.lock", "yarn install --frozen-lockfile")]
SKELETON = re.compile(r"wave\s*0|skeleton|scaffold|bootstrap", re.I)  # O(1)
LANGS = [("TypeScript", r"typescript|\btsc\b|\.tsx?\b"), ("JavaScript", r"javascript|\bnode(?:\.js)?\b|\.m?jsx?\b"),  # O(1)
         ("Python", r"python|pyproject|pytest|\.py\b"), ("Go", r"\bgolang\b|\bgo\.mod\b|\.go\b"),
         ("Rust", r"\brust\b|cargo|\.rs\b"), ("C#", r"c#|(?<!\w)\.net\b|\bdotnet\b|csproj|\.cs\b"), ("Java", r"\bjava\b|\.java\b"),
         ("Ruby", r"\bruby\b|\.rb\b"), ("Swift", r"\bswift\b|\.swift\b|xcodebuild|xcodeproj"),
         ("Kotlin", r"\bkotlin\b|\.kts?\b"), ("PHP", r"\bphp\b|composer\.json|\.php\b")]
# `sl testcmd` language id -> display name
PRETTY = {"python": "Python", "typescript": "TypeScript", "javascript": "JavaScript", "go": "Go", "rust": "Rust", "swift": "Swift",  # O(1)
          "csharp": "C#", "kotlin": "Kotlin", "php": "PHP", "java": "Java", "ruby": "Ruby"}
# Root-level and glob paths a synthesized T0 owns (commit_task matches `*` patterns; files another task owns are left alone).
SYNTH_OWNS = ["package.json", "package-lock.json", "tsconfig*.json", "pyproject.toml", "uv.lock", "go.mod", "go.sum", "Cargo.toml",  # O(1)
              "Cargo.lock", "Makefile", "*.csproj", "*.sln", "pom.xml", "build.gradle", "Gemfile", ".gitignore",
              "jest.config.*", "vitest.config.*", "pytest.ini", "tox.ini", "conftest.py", ".eslintrc*",
              "**/__init__.py", "**/errors.*", "**/types.*", "**/models.*"]


def bootstrap_lock(root: Path) -> tuple[str, str] | None:  # O(1) stats
    """(lockfile, command) for a linked worktree `root` that holds a known lockfile, else None."""
    if not worktree.is_linked(root):  # O(1) file read
        return None  # O(1)
    return next(((lock, cmd) for lock, cmd in LOCKFILES if (Path(root) / lock).is_file()), None)  # O(1) stats


def bootstrap_command(root: Path) -> str | None:  # O(1) stats
    """The install command for the lockfile in a linked worktree (`uv sync`), None in a main checkout or without a lockfile."""
    found = bootstrap_lock(root)  # O(1) stats
    return found[1] if found else None  # O(1)


def sl_dir(plan_path: str) -> Path:  # O(1)
    return pt.stable_root(plan_path) / ".superlite"  # O(1)


def is_wave0(task: pt.Task) -> bool:  # O(k*s)
    if task.field_text("kind").strip().lower() != "mechanical":  # O(k*s)
        return False  # O(1)
    owns = task.owns  # O(k*s)
    return bool(SKELETON.search(task.heading + " " + task.title)  # O(s)
                or any(o.rsplit("/", 1)[-1] in MANIFESTS for o in owns))  # O(o)


def find_wave0(plan: pt.Plan) -> pt.Task | None:  # O(n)
    for t in plan.tasks:  # O(n)
        if is_wave0(t):  # O(k*s)
            return t  # O(1)
    return None  # O(1)


def constraint_lines(plan: pt.Plan) -> list[str]:  # O(L)
    """Global constraints, Tech stack and Architecture lines as the plan states them, plus a `## Global constraints` section."""
    out: list[str] = []  # O(1)
    in_sec, bullets = False, False  # O(1)
    for ln in plan.lines:  # O(L)
        if bullets and re.match(r"^\s*[-*]\s+\S", ln):  # a bullet under a label line is part of it | O(1)
            out.append(ln.rstrip())  # O(1)
            continue  # O(1)
        bullets = False  # O(1)
        if re.match(r"^#{1,4}\s+global constraints", ln, re.I):  # O(1)
            in_sec = True  # O(1)
            continue  # O(1)
        if in_sec and re.match(r"^#{1,4}\s", ln):  # O(1)
            in_sec = False  # O(1)
        if in_sec or re.match(r"^(?:\*\*)?(?:Global constraints|Tech stack|Architecture|Stack|Language)\b", ln, re.I):  # O(1)
            if ln.strip():  # O(1)
                out.append(ln.rstrip())  # O(1)
                bullets = not in_sec  # O(1)
        if ln.startswith("```mermaid") or re.match(r"^###\s+T\d+", ln):  # constraints precede the diagram and tasks | O(1)
            if out:  # O(1)
                break  # O(1)
    return out  # O(1)


def resolved_language(root: Path | None) -> str:  # O(m + f)
    """The language `sl testcmd` resolves for `root` (config file or marker files), "" when none."""
    if root is None:  # O(1)
        return ""  # O(1)
    try:  # O(1)
        import testcmd  # O(1)
        found: dict[str, Any] | None = testcmd.resolve(root)  # O(m + f)
    except Exception:  # an unreadable root never stops the brief | O(1)
        return ""  # O(1)
    lang: str = ((found or {}).get("language") or "").strip()  # O(1)
    return "" if lang.lower() == "unknown" else lang  # O(1)


def language_facts(lines: list[str], plan: pt.Plan, root: Path | None = None) -> str:  # O(L)
    lang = resolved_language(root)  # O(m + f)
    if lang:  # the repo's own resolved language names it alone | O(1)
        return (f"The project's language: {PRETTY.get(lang.lower(), lang)} (its resolved test command, `sl testcmd`). "
                "Use the tooling the plan's constraints name; where they are silent, "
                "use the project's own declared tooling found in the repo (package.json, go.mod, Cargo.toml, pyproject.toml, "
                "*.csproj, Makefile).")  # O(1)
    stated = " ".join(lines)  # O(L)
    if not stated.strip():  # O(1)
        stated = " ".join(plan.lines[:40])  # O(1)
    names = [n for n, rx in LANGS if re.search(rx, stated, re.I)]  # O(1)
    if names:  # O(1)
        return ("The plan names: " + ", ".join(names) + ". Use the tooling the plan's constraints name; where they are silent, "
                "use the project's own declared tooling found in the repo (package.json, go.mod, Cargo.toml, pyproject.toml, "
                "*.csproj, Makefile).")  # O(1)
    return ("The plan and SPEC name no language. Infer it from the repo's marker files and the project's own declared tooling "
            "(package.json, go.mod, Cargo.toml, pyproject.toml, *.csproj, Makefile) and the file extensions the tasks' Owns lines use. "
            "Do not assume Python.")  # O(1)


def raw_items(task: pt.Task, name: str) -> list[str]:  # O(k*s)
    """A task field's items as the plan writes them: split on ` · `, bullet marks dropped, backticks kept (balanced)."""
    out: list[str] = []  # O(1)
    for raw in task.fields.get(name, []):  # O(k) iterations
        for part in re.split(r"\s+·\s+", raw.strip()):  # O(s)
            part = part.lstrip("-* ").strip()  # O(s)
            if part:  # O(1)
                out.append(part)  # O(1)
    return out  # O(k*s)


def raw_examples(task: pt.Task) -> list[str]:  # O(k*s)
    return [x.strip() for x in task.fields.get("e.g.", []) if x.strip()]  # O(k*s)


def quote(s: str) -> str:  # O(s)
    return json.dumps(s, ensure_ascii=False)  # JSON strings are valid YAML | O(s)


def seam_names(plan: pt.Plan) -> set[str]:  # O(q*s)
    """Names (full and last segment) of every Consumes item: the cross-task seams that need a stub."""
    names: set[str] = set()  # O(1)
    for t in plan.tasks:  # O(n)
        for it in t.consumes:  # O(q) iterations
            sig = pt.parse_signature(it)  # O(s)
            if sig:  # O(1)
                names.update((sig["name"], sig["name"].rsplit(".", 1)[-1]))  # O(1)
            names.add(pt.strip_ticks(it))  # O(s)
    return names  # O(1)


def stub_items(task: pt.Task, seams: set[str]) -> list[str]:  # O(k*s)
    """The task's Produces items another task consumes, as the plan writes them (backticks kept)."""
    return [it for it in raw_items(task, "produces")  # O(k*s)
            if pt.strip_ticks(it) in seams or ((pt.parse_signature(it) or {}).get("name") in seams)]


def exists_under(root: Path | None, path: str) -> bool:  # O(1)
    """A plain path (no `*`, no trailing `/`) that is a file under `root`; nothing exists without a root."""
    if root is None or "*" in path or path.endswith("/"):  # O(1)
        return False  # O(1)
    return (Path(root) / path).is_file()  # O(1)


def stub_picks(plan: pt.Plan, root: Path | None = None) -> list[tuple[pt.Task, list[str], list[str]]]:  # O(n*q*s)
    """(task, consumed Produces items, files to stub) per task that needs a stub: at least one signature item and one
    non-test Owns file that does not exist yet."""
    out: list[tuple[pt.Task, list[str], list[str]]] = []  # O(1)
    seams = seam_names(plan)  # O(q*s)
    for t in plan.tasks:  # O(n)
        items = stub_items(t, seams)  # O(k*s)
        files = [o for o in t.owns if not TEST_PATH.search(o) and not exists_under(root, o)]  # O(o)
        if files and any(pt.parse_signature(it) for it in items):  # O(k*s)
            out.append((t, items, files))  # O(1)
    return out  # O(n)


def stubbed_ids(plan: pt.Plan, root: Path | None = None) -> set[str]:  # O(n*q*s)
    """Ids of the tasks Wave 0 stubs: none when the plan header says `**Wave0:** none`, else the `stub_picks` tasks
    that have a file in the run's Wave 0 record `stubs` list (all of them when there is no usable record)."""
    if plan.header_wave0_off():  # O(L)
        return set()  # O(1)
    rec = pending_info(str(plan.path)) if getattr(plan, "path", None) else None  # O(size)
    listed = rec.get("stubs") if rec else None  # O(1)
    picks = stub_picks(plan, root)  # O(n*q*s)
    if not isinstance(listed, list):  # O(1)
        return {t.id for t, _, _ in picks}  # O(n)
    return {t.id for t, _, files in picks if any(f in listed for f in files)}  # O(n*o*l)


def stub_files(plan: pt.Plan, root: Path | None = None) -> list[str]:  # O(n*q*s)
    """Non-test files of every task that needs a stub, in plan order, deduped."""
    out: list[str] = []  # O(1)
    for _, _, files in stub_picks(plan, root):  # O(n)
        out += [f for f in files if f not in out]  # O(o^2)
    return out  # O(1)


def wait_tasks(plan: pt.Plan, stubs: list[str], wid: str) -> list[str]:  # O(n*o*f)
    """Ids of the tasks (not `wid`) that own a stub file: they wait until T0 commits."""
    import next_tasks  # O(1)
    return [t.id for t in plan.tasks if t.id != wid and any(next_tasks.owns_match(f, t.owns) for f in stubs)]  # O(n*o*f)


def stub_spec(plan: pt.Plan, root: Path | None = None) -> str:  # O(q*s)
    """Language-neutral YAML: per producing task, its files and the signatures another task consumes."""
    out = ["tasks:"]  # O(1)
    for t, items, files in stub_picks(plan, root):  # O(n)
        out.append(f"  - id: {t.id}")  # O(1)
        out.append(f"    contract: {quote(t.title or t.id)}")  # O(s)
        out.append(f"    files: [{', '.join(quote(o) for o in files)}]")  # O(o)
        out.append("    produces:")  # O(1)
        for it in items:  # O(q) iterations
            sig = pt.parse_signature(it)  # O(s)
            if not sig:  # no full signature: nothing to stub | O(1)
                out.append(f"      - {{no_stub: {quote(it)}}}")  # O(s)
                continue  # O(1)
            params = [p.strip() for p in pt.split_top_level(sig["args"]) if p.strip()]  # O(s)
            out.append(f"      - name: {quote(sig['name'])}")  # O(1)
            out.append(f"        params: [{', '.join(quote(p) for p in params)}]")  # O(s)
            out.append(f"        returns: {quote(sig['ret'] or '')}")  # O(1)
        if raw_examples(t):  # the plan's hand-built examples: what the producer returns | O(k)
            out.append("    examples:")  # O(1)
            out += [f"      - {quote(ex)}" for ex in raw_examples(t)]  # O(k)
    return "\n".join(out) + "\n"  # O(out)


OWNS_SYNTH = ("manifest, package/module initialisers, test-runner config, shared error and data types "  # O(1)
              "(only the files the stub spec below needs to import)")


def build_brief(plan: pt.Plan, plan_path: str, task: pt.Task | None, tid: str) -> str:  # O(L + q*s)
    root = pt.stable_root(plan_path)  # O(d)
    lines = constraint_lines(plan)  # O(L)
    if task is not None:  # O(1)
        owns_txt = "The plan's own Wave 0 task, verbatim:\n\n" + task.text.strip() + "\n"  # O(block)
    else:  # O(1)
        owns_txt = (f"The plan has no Wave 0 task, so you own: {OWNS_SYNTH}. Project manifest, package/module "
                    "initialisers, test-runner config, and one file of shared error/data types per source directory the stub spec names.\n")  # O(1)
    found = bootstrap_lock(pt.stable_root(plan_path))  # the plan's root, when it is a linked worktree | O(d)
    boot = f"Bootstrap: run `{found[1]}` in the worktree before anything else (lockfile {found[0]}).\n\n" if found else ""  # O(1)
    return f"""# {tid}: Wave 0 skeleton

You are {tid}, a one-off skeleton task. This message is your whole task, not the shared plan: do not reply READY. Plan: `{plan_path}`. Edit only the files you own.

{boot}## Global constraints and stack (as the plan states them)

{chr(10).join(lines) if lines else "(the plan states none)"}

## Language and layout

{language_facts(lines, plan, root)}

## What you own

{owns_txt}
## Stub spec (language-neutral)

Write one stub per `produces` item below that has a `name` (a `no_stub` item has no full signature: write nothing for it; only the signatures another task consumes; an empty list means no stubs) in the project's own language, in the files listed, with exactly these names, parameters and return types (map the types to the language). Each stub fails with a clear not-implemented error naming its task id (never returns a plausible value). Keep it to signatures: no logic. Everything you need is in this brief: read no SPEC or plan section, search nothing, and create the files in as few tool calls as you can. If a listed file already exists, an implementer is building it: leave it untouched, never overwrite.

```yaml
{stub_spec(plan, root)}```

## Done when

1. The project installs (the manifest is valid and dependencies resolve with the project's own tool).
2. Check the stubs, not the suite: run the fastest import or compile check the language has on the files you wrote (Python: `python -m py_compile` plus an import of each module; TypeScript: `tsc --noEmit`; Go: `go build ./...`; Rust: `cargo check`). It takes seconds; never run the test suite or `run_tests`.
3. Run `"$SL" testcmd` (it resolves the test command and runs nothing). It prints a command: run_tests already detects the stack, so never create, change or narrow `.superlite/test-cmd.json`. It prints null: write `.superlite/test-cmd.json`: `{{"language","test","test_file","junit","setup"}}` (JSON; `test` runs everything, `test_file` takes `{{files}}`, `junit` is the report path or `{{junit}}` for the one run_tests supplies, `setup` installs dependencies). When the package root is neither the repository root nor `src/`, add `"pythonpath": ["<repo-relative dir>", ...]` so every check can import it. Run `"$SL" testcmd` again: it must print your command.
4. Never run `git add`, `commit`, `switch` or `checkout`; the coordinator runs `"$SL" commit_task {tid} --plan PLAN`.

Reply in at most 200 words: Status (DONE, DONE_WITH_CONCERNS, NEEDS_CONTEXT or BLOCKED), files changed (paths only), test or build command and its result line, concerns.
"""  # O(L + q*s)


def synth_info(plan_path: str) -> dict[str, Any] | None:  # O(1) + file read
    """{"id", "title", "owns"} of a synthesized T0 recorded by `wave0`, else None."""
    f = sl_dir(plan_path) / "briefs" / "wave0.json"  # O(1)
    try:  # O(1)
        d = json.loads(f.read_text(encoding="utf-8"))  # O(size)
    except (OSError, ValueError):  # O(1)
        return None  # O(1)
    return d if d.get("synthetic") else None  # O(1)


def pending_info(plan_path: str) -> dict[str, Any] | None:  # O(1) + file read
    """The `wave0.json` record `wave0` wrote (a synthesized T0 or the plan's own Wave 0 task, with `id`), else None."""
    f = sl_dir(plan_path) / "briefs" / "wave0.json"  # O(1)
    try:  # O(1)
        d = json.loads(f.read_text(encoding="utf-8"))  # O(size)
    except (OSError, ValueError):  # O(1)
        return None  # O(1)
    return d if isinstance(d, dict) and isinstance(d.get("id"), str) else None  # O(1)


def agent_line(brief: Path, tid: str) -> str:  # O(1)
    sl = (SUPERLITE / "skills" / "subagent-driven-development" / "scripts" / "sl").as_posix()  # O(1)
    prompt = (f"Your sl command is `{sl}`; type that absolute path in every command (on Permission denied, prefix bash to it). This message is your whole task, not the shared plan: do not reply READY. "
              f"Read {brief.as_posix()} and do it. Reply in the implementer report format.")  # O(1)
    return f'Agent(subagent_type="superlite:implementer-haiku", description="{tid} Wave 0 skeleton", prompt={json.dumps(prompt)})'  # O(1)


def write_brief(plan_path: str, out_path: str | None = None) -> tuple[str, str, pt.Task | None, Path]:  # O(L + q*s)
    """Write the brief and its json; (agent line, task id, plan task or None, brief path)."""
    plan = pt.Plan.load(plan_path)  # O(L)
    task = find_wave0(plan)  # O(n)
    tid = task.id if task else "T0"  # O(1)
    out = Path(out_path) if out_path else sl_dir(plan_path) / "briefs" / "wave0.md"  # O(1)
    out.parent.mkdir(parents=True, exist_ok=True)  # O(1)
    out.write_text(build_brief(plan, plan_path, task, tid), encoding="utf-8", newline="\n")  # O(size)
    stubs = stub_files(plan, pt.stable_root(plan_path))  # O(n*q*s)
    meta = {"id": tid, "synthetic": task is None, "title": "Wave 0 skeleton", "owns": SYNTH_OWNS if task is None else task.owns,  # O(1)
            "stubs": stubs, "wait": wait_tasks(plan, stubs, tid)}
    out.with_suffix(".json").write_text(json.dumps(meta, indent=1), encoding="utf-8")  # O(1)
    return agent_line(out.resolve(), tid), tid, task, out  # O(1)


def main(argv: Sequence[str] | None = None) -> int:  # O(L + q*s)
    t0 = time.perf_counter()  # O(1)
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])  # O(1)
    ap.add_argument("--plan", required=True)  # O(1)
    ap.add_argument("--out", help="brief path (default .superlite/briefs/wave0.md next to the plan's root)")  # O(1)
    a = ap.parse_args(argv)  # O(1)
    import orchestrator  # O(1)
    blocked = orchestrator.require(a.plan, "wave0")  # human mode waits for approval | O(file)
    if blocked:  # O(1)
        return blocked  # O(1)
    try:  # O(1)
        line, tid, task, out = write_brief(a.plan, a.out)  # O(L + q*s)
    except (pt.PlanError, OSError) as e:  # O(1)
        print(f"error: {e}", file=sys.stderr)  # O(1)
        return 2  # O(1)
    print(line)  # O(1)
    print(f"wave0: {tid} brief {out.as_posix()} ({'plan task' if task else 'synthesized'}) in {(time.perf_counter() - t0) * 1000:.0f} ms")  # O(1)
    return 0  # O(1)


if __name__ == "__main__":  # O(1)
    sys.exit(main())  # O(1)
