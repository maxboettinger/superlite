"""Extract the guard refusals the unchanged hooks still refuse into the replay corpus (#1533, D2)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from guard_replay import corpus, decode, replay  # noqa: E402


def _cause(entry: corpus.Entry, outcome: corpus.Outcome) -> str:
    refusing = [run.hook for run in outcome.runs if run.refused]
    if outcome.crash is not None:
        return "hook-crash"
    if any(hook != entry.hook for hook in [*refusing, *(r.hook for r in outcome.refusals)]):
        return "out-of-scope-refusal"
    if not refusing and not outcome.refusals:
        return "no-refusal"
    if not outcome.refusals or any(r.rule != entry.rule for r in outcome.refusals):
        return "rule-changed"
    # A research target names the refused segment, which a changed parser cuts differently.
    if entry.rule == "research-bash" and all(r.target != entry.target for r in outcome.refusals):
        return "target-changed"
    return "eligible"


def fidelity(
    entries: list[corpus.Entry], run: Callable[[corpus.Fixture], corpus.Outcome], jobs: int = 4
) -> tuple[list[corpus.Entry], Counter[tuple[str, str]]]:
    """The entries the hooks still refuse as logged, in input order, and the count per (rule, cause)."""
    with ThreadPoolExecutor(jobs) as pool:
        outcomes = list(pool.map(run, (entry.fixture for entry in entries)))
    kept: list[corpus.Entry] = []
    report: Counter[tuple[str, str]] = Counter()
    for entry, outcome in zip(entries, outcomes):
        cause = _cause(entry, outcome)
        report[entry.rule, cause] += 1
        if cause == "eligible":
            kept.append(entry)
    return kept, report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--events", type=Path, action="append")
    parser.add_argument("--since", default="2026-11-16")
    parser.add_argument("--until", default="2026-12-08")
    parser.add_argument("--dir", type=Path, default=corpus.DEFAULT_DIR)
    parser.add_argument("--root", type=Path, default=corpus.ROOT)
    parser.add_argument("--seed", type=int, default=1533)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)

    # Private rows never land in a checkout, so --force does not lift this.
    if args.dir.resolve().is_relative_to(args.root.resolve()):
        print("--dir is inside --root", file=sys.stderr)
        return 2
    if not (args.force or args.dry_run) and (args.dir / "manifest.json").exists():
        print("--dir holds a frozen corpus; --force overwrites it", file=sys.stderr)
        return 2
    home = Path(os.environ.get("SUPERLITE_HOME") or Path.home() / ".superlite")
    paths = args.events or decode.event_files(home)
    if not paths or not all(path.is_file() for path in paths):
        print("no event file", file=sys.stderr)
        return 2

    entries, report = decode.extract(decode.read_events(paths), args.since, args.until)
    kept, causes = fidelity(entries, replay.make_runner(args.root), args.jobs)
    sampled = decode.sample(kept, args.seed)
    eligible_by_rule = Counter(e.rule for e in kept)
    sampled_by_rule = Counter(e.rule for e in sampled)
    drops = Counter({key: n for key, n in (report + causes).items() if key[1] not in ("extracted", "eligible")})
    drops.update({(rule, "sampled-out"): n for rule, n in (eligible_by_rule - sampled_by_rule).items()})

    lines = decode.report_lines(drops)
    for name, counts in (("eligible", eligible_by_rule), ("sampled", sampled_by_rule)):
        lines += [f"{name} {rule}: {n}" for rule, n in sorted(counts.items())]
    print("\n".join(lines), file=sys.stderr)
    if args.dry_run:
        return 0

    by_rule: dict[str, dict[str, int]] = {}
    for (rule, cause), n in drops.items():
        by_rule.setdefault(rule, {})[cause] = n
    corpus.write_jsonl(args.dir / "corpus.jsonl", [corpus.entry_to_row(e) for e in sampled])
    summary = {"drops": by_rule, "eligible": eligible_by_rule, "sampled": sampled_by_rule}
    report_path = args.dir / "extract-report.json"
    tmp = report_path.with_name(report_path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        # Private also when the .tmp file or the folder already existed with wider modes.
        os.fchmod(f.fileno(), 0o600)
        f.write(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    os.replace(tmp, report_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
