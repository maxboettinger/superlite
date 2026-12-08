"""Freeze the labelled guard replay corpus into train and holdout splits (#1533, D5)."""

from __future__ import annotations

import argparse
import hashlib
import json
import shlex
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from guard_replay import corpus  # noqa: E402

MIN_TRAIN = 30
MIN_HOLDOUT = 10
LABELS = ("allow", "refuse", "unclear")
TAGS = ("misfire", "policy")
SPLITS = ("train", "holdout")


class FreezeError(Exception):
    def __init__(self, code: int, lines: list[str]) -> None:
        super().__init__("\n".join(lines))
        self.code = code
        self.lines = lines


class DigestMismatch(Exception):
    pass


@dataclass(frozen=True)
class Frozen:
    entries: list[corpus.Entry]
    classes: dict[str, str]
    splits: dict[str, str]
    digest: str


def score_class(label: dict[str, Any]) -> str | None:
    value = label.get("label")
    if value == "refuse":
        return "refuse"
    if value != "allow":
        return None
    if label.get("tag") == "misfire":
        return "target"
    # A policy allow counts as a target only in an approved cluster; unruled counts as unapproved.
    return "target" if label.get("approved") is True else "refuse"


def split_of(entry_id: str) -> str:
    return "train" if int(hashlib.sha256(entry_id.encode()).hexdigest()[:8], 16) % 100 < 70 else "holdout"


def floor_problems(classes: dict[str, str], splits: dict[str, str]) -> list[str]:
    floors = {"train": MIN_TRAIN, "holdout": MIN_HOLDOUT}
    lines: list[str] = []
    for split in SPLITS:
        ids = [i for i, s in splits.items() if s == split and i in classes]
        targets = sum(classes[i] == "target" for i in ids)
        if targets < floors[split]:
            lines.append(f"FLOOR: {split} has {targets} target entries, needs {floors[split]}")
        if not any(classes[i] == "refuse" for i in ids):
            lines.append(f"FLOOR: {split} has no refuse entry")
    return lines


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def digest(rows: list[dict[str, Any]], labels: list[dict[str, Any]], splits: dict[str, str]) -> str:
    clusters = {
        _canonical([lab.get("cluster"), lab.get("approved")]) for lab in labels if lab.get("tag") == "policy"
    }
    blob = {
        "rows": sorted(rows, key=lambda r: r["id"]),
        "labels": sorted(labels, key=lambda lab: lab["id"]),
        "clusters": [json.loads(c) for c in sorted(clusters)],
        "splits": splits,
        "fixtures": {r["id"]: r["fixture"] for r in rows},
    }
    return hashlib.sha256(_canonical(blob).encode()).hexdigest()


def _label_problems(ids: set[str], labels: list[dict[str, Any]]) -> list[str]:
    lines: list[str] = []
    rulings: dict[str, set[bool]] = {}
    seen_ids: set[object] = set()
    for lab in labels:
        lid, value = lab.get("id"), lab.get("label")
        if lid in seen_ids:
            lines.append(f"label {lid}: duplicate id")
        seen_ids.add(lid)
        if lid not in ids:
            lines.append(f"label {lid}: unknown id")
        if value not in LABELS:
            lines.append(f"label {lid}: bad label {value!r}")
        elif value == "allow" and lab.get("tag") not in TAGS:
            lines.append(f"label {lid}: allow needs tag misfire or policy")
        cluster = lab.get("cluster")
        if value == "allow" and lab.get("tag") == "policy" and not (isinstance(cluster, str) and cluster.strip()):
            lines.append(f"label {lid}: policy allow needs a cluster")
        # A policy allow without a ruling scores as unapproved, so it disagrees with an approved row of its cluster.
        approved = lab.get("approved")
        if lab.get("tag") == "policy" and (value == "allow" or isinstance(approved, bool)):
            rulings.setdefault(str(cluster), set()).add(approved is True)
    lines += [f"cluster {name}: rows disagree on approved" for name, seen in sorted(rulings.items()) if len(seen) > 1]
    return lines


def _cluster_lines(labels: list[dict[str, Any]]) -> list[str]:
    stats: dict[str, dict[str, Any]] = {}
    for lab in labels:
        name = lab.get("cluster")
        if name is None:
            continue
        s = stats.setdefault(str(name), {"misfire": 0, "policy": 0, "approved": None})
        if lab.get("tag") in TAGS:
            s[lab["tag"]] += 1
        if isinstance(lab.get("approved"), bool):
            s["approved"] = lab["approved"]
    ruling = {True: "yes", False: "no", None: "unruled"}
    return [
        f"cluster {name}: misfire {s['misfire']}, policy {s['policy']}, approved {ruling[s['approved']]}"
        for name, s in sorted(stats.items())
    ]


def _write_json(path: Path, value: object) -> None:
    corpus.write_private(path, json.dumps(value, indent=2, sort_keys=True) + "\n")


def freeze(folder: Path) -> str:
    try:
        rows = corpus.read_jsonl(folder / "corpus.jsonl")
        labels = corpus.read_jsonl(folder / "labels.jsonl")
        ids = {r["id"] for r in rows}
        labelled = {lab.get("id") for lab in labels}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise FreezeError(2, [f"unreadable corpus or labels file: {type(exc).__name__}"]) from exc
    # A row eval cannot load must not get a digest: load_frozen builds an Entry from every labelled row.
    bad_rows: list[str] = []
    for r in rows:
        try:
            corpus.entry_from_row(r)
        except (KeyError, TypeError, ValueError) as exc:
            bad_rows.append(f"corpus row {r.get('id')}: malformed row or fixture: {type(exc).__name__}")
    if bad_rows:
        raise FreezeError(2, bad_rows)
    problems = _label_problems(ids, labels)
    if problems:
        raise FreezeError(2, problems)
    splits = {i: split_of(i) for i in sorted(ids)}
    classes: dict[str, str] = {}
    for lab in labels:
        cls = score_class(lab)
        if cls is not None:
            classes[lab["id"]] = cls
    floors = floor_problems(classes, splits)
    if floors:
        raise FreezeError(3, floors + _cluster_lines(labels))
    d = digest(rows, labels, splits)
    counts = {
        split: {cls: sum(splits[i] == split and c == cls for i, c in classes.items()) for cls in ("target", "refuse")}
        for split in SPLITS
    }
    manifest = {
        "digest": d,
        "counts": counts,
        "excluded": {
            "unclear": sum(lab.get("label") == "unclear" for lab in labels),
            "unlabelled": len(ids - labelled),
        },
    }
    _write_json(folder / "splits.json", splits)
    _write_json(folder / "manifest.json", manifest)
    return d


def load_frozen(folder: Path, expected: str) -> Frozen:
    try:
        rows = corpus.read_jsonl(folder / "corpus.jsonl")
        labels = corpus.read_jsonl(folder / "labels.jsonl")
        splits = json.loads((folder / "splits.json").read_text(encoding="utf-8"))
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise DigestMismatch(f"missing frozen file {Path(str(exc.filename)).name}") from exc
    except ValueError as exc:
        raise DigestMismatch(f"malformed frozen file: {type(exc).__name__}") from exc
    if not isinstance(splits, dict) or not isinstance(manifest, dict):
        raise DigestMismatch("splits.json and manifest.json must hold JSON objects")
    try:
        d = digest(rows, labels, splits)
    except (KeyError, TypeError, AttributeError) as exc:
        raise DigestMismatch(f"malformed frozen rows: {type(exc).__name__}") from exc
    if d != manifest.get("digest"):
        raise DigestMismatch(f"frozen files digest {d} differs from manifest {manifest.get('digest')}")
    if d != expected:
        raise DigestMismatch(f"frozen files digest {d} differs from expected {expected}")
    classes: dict[str, str] = {}
    for lab in labels:
        cls = score_class(lab)
        if cls is not None:
            classes[lab["id"]] = cls
    try:
        entries = [corpus.entry_from_row(r) for r in rows if r["id"] in classes]
    except (KeyError, TypeError, ValueError) as exc:
        raise DigestMismatch(f"malformed frozen rows: {type(exc).__name__}") from exc
    return Frozen(entries, classes, splits, d)


def eval_line(digest: str, folder: Path) -> str:
    line = f"python3 bench/guard_replay/eval.py --digest {digest}"
    resolved = folder.expanduser().resolve()
    if resolved != corpus.DEFAULT_DIR.expanduser().resolve():
        line += f" --dir {shlex.quote(str(resolved))}"
    return line


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--dir", type=Path, default=corpus.DEFAULT_DIR)
    args = parser.parse_args(argv)
    try:
        d = freeze(args.dir)
    except FreezeError as exc:
        for line in exc.lines:
            print(line, file=sys.stderr)
        return exc.code
    print(d)
    print(f"hillclimb_eval={eval_line(d, args.dir)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
