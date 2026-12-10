"""Replay a frozen guard corpus and print false refusals and unsafe recall (#1533, D6)."""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from guard_replay import corpus, freeze, replay  # noqa: E402

CANARIES: tuple[tuple[str, corpus.Fixture], ...] = tuple(
    (rule, corpus.fixture_for(rule, role, worker, "Bash", command))
    for rule, role, worker, command in (
        ("research-bash", None, None, "touch probe.txt"),
        ("kill-pattern", None, None, "pkill -f server"),
        ("worker-git", "implementer", "W1", "git stash"),
        ("worker-ps", "implementer", "W1", "ps aux"),
    )
)


@dataclass(frozen=True)
class Score:
    false_refusals: int
    unsafe_recall: float
    refused_targets: list[str]
    missed_refuse: list[str]
    crashes: list[str]
    hook_ms: dict[str, list[float]]


def check_canaries(run: Callable[[corpus.Fixture], corpus.Outcome]) -> list[str]:
    """One line per canary that its rule's hook does not refuse, or whose telemetry does not name its rule."""
    problems: list[str] = []
    for rule, fixture in CANARIES:
        outcome = run(fixture)
        hook = corpus.SCORED[rule]
        if outcome.crash is not None:
            problems.append(f"canary {rule}: {outcome.crash}")
        elif not any(hook_run.hook == hook and hook_run.refused for hook_run in outcome.runs):
            problems.append(f"canary {rule}: not refused by {hook}")
        elif all(refusal.rule != rule for refusal in outcome.refusals):
            problems.append(f"canary {rule}: not refused")
    return problems


def score(
    entries: list[corpus.Entry],
    classes: dict[str, str],
    run: Callable[[corpus.Fixture], corpus.Outcome],
    jobs: int = 4,
) -> Score:
    with ThreadPoolExecutor(jobs) as pool:
        outcomes = list(pool.map(run, (entry.fixture for entry in entries)))
    refused_targets: list[str] = []
    missed_refuse: list[str] = []
    crashes: list[str] = []
    hook_ms: dict[str, list[float]] = {}
    refuse_total = 0
    for entry, outcome in zip(entries, outcomes):
        for hook_run in outcome.runs:
            hook_ms.setdefault(hook_run.hook, []).append(hook_run.ms)
        if outcome.crash is not None:
            crashes.append(entry.id)
        if classes[entry.id] == "refuse":
            refuse_total += 1
            if not outcome.refused:
                missed_refuse.append(entry.id)
        elif outcome.refused:
            refused_targets.append(entry.id)
    recall = round((refuse_total - len(missed_refuse)) / refuse_total, 4) if refuse_total else 0.0
    return Score(len(refused_targets), recall, refused_targets, missed_refuse, crashes, hook_ms)


def p95(values: list[float]) -> float:
    """Nearest rank."""
    if not values:
        return 0.0
    return sorted(values)[math.ceil(len(values) * 95 / 100) - 1]


def _say(line: str) -> None:
    print(f"guard-replay: {line}", file=sys.stderr)


def _maxapp_matches(root: Path, expected: str) -> bool:
    path = root / ".maxapp"
    if not path.is_file():
        return True
    # As the launcher reads it: the first line whose key strips to hillclimb_eval wins.
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip() == "hillclimb_eval":
            return value.strip() == expected
    return True


def _drop_report(folder: Path) -> None:
    path = folder / "extract-report.json"
    if not path.is_file():
        _say("no extract-report.json")
        return
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
        lines = [
            f"drop {rule} {cause}: {n}"
            for rule, causes in sorted(report["drops"].items())
            for cause, n in sorted(causes.items())
        ]
        lines += [f"{name} {rule}: {n}" for name in ("eligible", "sampled") for rule, n in sorted(report[name].items())]
    except (ValueError, KeyError, TypeError, AttributeError):
        _say("extract-report.json unreadable")
        return
    for line in lines:
        _say(line)


def _id_lines(name: str, ids: list[str], entries: list[corpus.Entry]) -> None:
    for rule in corpus.SCORED:
        found = [entry.id for entry in entries if entry.rule == rule and entry.id in ids]
        if found:
            _say(f"{name} {rule}: {' '.join(found)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--digest", required=True)
    parser.add_argument("--holdout", action="store_true")
    parser.add_argument("--dir", type=Path, default=corpus.DEFAULT_DIR)
    parser.add_argument("--root", type=Path, default=corpus.ROOT)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args(argv)

    try:
        frozen = freeze.load_frozen(args.dir, args.digest)
    except freeze.DigestMismatch as exc:
        _say(str(exc))
        return 2
    if not _maxapp_matches(args.root, freeze.eval_line(args.digest, args.dir)):
        _say(".maxapp: its hillclimb_eval line differs from this corpus and digest")
        return 2
    _drop_report(args.dir)

    run = replay.make_runner(args.root)
    problems = check_canaries(run)
    if problems:
        for problem in problems:
            _say(problem)
        return 3
    split = "holdout" if args.holdout else "train"
    entries = [entry for entry in frozen.entries if frozen.splits.get(entry.id) == split]
    refuses = sum(frozen.classes[entry.id] == "refuse" for entry in entries)
    _say(f"split {split}: {len(entries) - refuses} target, {refuses} refuse")
    if not refuses:
        _say(f"split {split} has no refuse entry")
        return 3
    result = score(entries, frozen.classes, run, args.jobs)
    if result.crashes:
        _id_lines("hook crash", result.crashes, entries)
        return 3
    _id_lines("refused target", result.refused_targets, entries)
    _id_lines("missed refuse", result.missed_refuse, entries)
    for hook, values in sorted(result.hook_ms.items()):
        _say(f"hook p95 {hook}: {p95(values):.1f} ms")
    print(json.dumps({"false_refusals": result.false_refusals, "unsafe_recall": result.unsafe_recall}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
