"""Guard replay freeze: classes, split, floors and manifest (#1533, D5)."""

import hashlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bench"))

from guard_replay import corpus, freeze  # noqa: E402


def make_entry(i: int, rule: str = "kill-pattern") -> corpus.Entry:
    command = f"pkill -f synthetic-{i}"
    fixture = corpus.fixture_for(rule, None, None, "Bash", command)
    eid = corpus.entry_id(rule, None, "Bash", command)
    return corpus.Entry(eid, rule, corpus.SCORED[rule], command, False, fixture)


def ids_per_split(n: int) -> tuple[list[corpus.Entry], list[corpus.Entry]]:
    train: list[corpus.Entry] = []
    holdout: list[corpus.Entry] = []
    i = 0
    while len(train) < n or len(holdout) < n:
        e = make_entry(i)
        (train if freeze.split_of(e.id) == "train" else holdout).append(e)
        i += 1
    return train[:n], holdout[:n]


def write_folder(folder: Path, entries: list[corpus.Entry], labels: list[dict]) -> None:
    corpus.write_jsonl(folder / "corpus.jsonl", [corpus.entry_to_row(e) for e in entries])
    corpus.write_jsonl(folder / "labels.jsonl", labels)


def good_folder(folder: Path) -> list[corpus.Entry]:
    """One target and one refuse per split, plus an unclear and an unlabelled entry."""
    train, holdout = ids_per_split(4)
    entries = train + holdout
    labels = [
        {"id": train[0].id, "label": "allow", "tag": "misfire", "cluster": "c1"},
        {"id": train[1].id, "label": "refuse"},
        {"id": holdout[0].id, "label": "allow", "tag": "policy", "cluster": "c2", "approved": True},
        {"id": holdout[1].id, "label": "allow", "tag": "policy", "cluster": "c3", "approved": False},
        {"id": train[2].id, "label": "unclear"},
    ]
    write_folder(folder, entries, labels)
    return entries


@pytest.fixture
def low_floors(monkeypatch):
    monkeypatch.setattr(freeze, "MIN_TRAIN", 1)
    monkeypatch.setattr(freeze, "MIN_HOLDOUT", 1)


def test_score_class():
    assert freeze.score_class({"id": "a", "label": "allow", "tag": "misfire"}) == "target"
    assert (
        freeze.score_class({"id": "a", "label": "allow", "tag": "policy", "cluster": "c1", "approved": False})
        == "refuse"
    )
    assert freeze.score_class({"id": "a", "label": "unclear"}) is None
    assert freeze.score_class({"label": "allow", "tag": "policy", "approved": True}) == "target"
    assert freeze.score_class({"label": "refuse"}) == "refuse"


def test_split_rule():
    ids = [f"id{i}" for i in range(200)]
    for i in ids:
        expected = int(hashlib.sha256(i.encode()).hexdigest()[:8], 16) % 100 < 70
        assert (freeze.split_of(i) == "train") == expected
        assert freeze.split_of(i) in ("train", "holdout")
    train = sum(freeze.split_of(i) == "train" for i in ids)
    assert 120 <= train <= 160


def _classes(train_targets: int, holdout_targets: int, train_refuse: int = 1, holdout_refuse: int = 1):
    classes: dict[str, str] = {}
    splits: dict[str, str] = {}
    for split, targets, refuses in (
        ("train", train_targets, train_refuse),
        ("holdout", holdout_targets, holdout_refuse),
    ):
        for k in range(targets):
            classes[f"{split}-t{k}"] = "target"
            splits[f"{split}-t{k}"] = split
        for k in range(refuses):
            classes[f"{split}-r{k}"] = "refuse"
            splits[f"{split}-r{k}"] = split
    return classes, splits


def test_floor_problems(monkeypatch):
    assert freeze.MIN_TRAIN == 30
    assert freeze.MIN_HOLDOUT == 10
    assert freeze.floor_problems(*_classes(30, 10)) == []
    lines = freeze.floor_problems(*_classes(29, 10))
    assert len(lines) == 1
    assert lines[0].startswith("FLOOR: train")
    assert lines[0] == "FLOOR: train has 29 target entries, needs 30"
    lines = freeze.floor_problems(*_classes(30, 10, holdout_refuse=0))
    assert lines == ["FLOOR: holdout has no refuse entry"]
    lines = freeze.floor_problems(*_classes(30, 9))
    assert lines == ["FLOOR: holdout has 9 target entries, needs 10"]
    monkeypatch.setattr(freeze, "MIN_TRAIN", 31)
    assert freeze.floor_problems(*_classes(30, 10)) == ["FLOOR: train has 30 target entries, needs 31"]
    monkeypatch.setattr(freeze, "MIN_TRAIN", 5)
    monkeypatch.setattr(freeze, "MIN_HOLDOUT", 2)
    assert freeze.floor_problems(*_classes(5, 2)) == []


def test_digest_canonical():
    entries = [make_entry(i) for i in range(3)]
    rows = [corpus.entry_to_row(e) for e in entries]
    labels = [
        {"id": entries[0].id, "label": "allow", "tag": "misfire", "cluster": "c1"},
        {"id": entries[1].id, "label": "allow", "tag": "policy", "cluster": "c2", "approved": True},
        {"id": entries[2].id, "label": "refuse"},
    ]
    splits = {e.id: freeze.split_of(e.id) for e in entries}
    d = freeze.digest(rows, labels, splits)
    assert len(d) == 64 and all(c in "0123456789abcdef" for c in d)

    shuffled_rows = [dict(reversed(list(r.items()))) for r in reversed(rows)]
    shuffled_labels = [dict(reversed(list(lab.items()))) for lab in reversed(labels)]
    shuffled_splits = dict(reversed(list(splits.items())))
    assert freeze.digest(shuffled_rows, shuffled_labels, shuffled_splits) == d

    tag = [dict(lab) for lab in labels]
    tag[0]["tag"] = "policy"
    assert freeze.digest(rows, tag, splits) != d

    other_split = dict(splits)
    first = entries[0].id
    other_split[first] = "holdout" if splits[first] == "train" else "train"
    assert freeze.digest(rows, labels, other_split) != d

    command = [json.loads(json.dumps(r)) for r in rows]
    command[1]["fixture"]["command"] = "pkill -f changed"
    assert freeze.digest(command, labels, splits) != d


def test_freeze_writes_manifest(tmp_path, low_floors):
    entries = good_folder(tmp_path)
    d = freeze.freeze(tmp_path)
    assert len(d) == 64 and all(c in "0123456789abcdef" for c in d)
    splits = json.loads((tmp_path / "splits.json").read_text())
    assert splits == {e.id: freeze.split_of(e.id) for e in entries}
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert manifest["digest"] == d
    assert manifest["counts"] == {
        "train": {"target": 1, "refuse": 1},
        "holdout": {"target": 1, "refuse": 1},
    }
    assert manifest["excluded"] == {"unclear": 1, "unlabelled": 3}
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.parametrize(
    "bad",
    [
        {"id": "nope", "label": "refuse"},
        "maybe",
        "no-tag",
        "cluster-conflict",
    ],
)
def test_freeze_errors(tmp_path, low_floors, bad):
    train, holdout = ids_per_split(4)
    entries = train + holdout
    labels = [
        {"id": train[0].id, "label": "allow", "tag": "misfire"},
        {"id": train[1].id, "label": "refuse"},
        {"id": holdout[0].id, "label": "allow", "tag": "misfire"},
        {"id": holdout[1].id, "label": "refuse"},
    ]
    if bad == "maybe":
        labels.append({"id": train[2].id, "label": "maybe"})
    elif bad == "no-tag":
        labels.append({"id": train[2].id, "label": "allow"})
    elif bad == "cluster-conflict":
        labels.append({"id": train[2].id, "label": "allow", "tag": "policy", "cluster": "c1", "approved": True})
        labels.append({"id": train[3].id, "label": "allow", "tag": "policy", "cluster": "c1", "approved": False})
    else:
        labels.append(bad)
    write_folder(tmp_path, entries, labels)
    with pytest.raises(freeze.FreezeError) as info:
        freeze.freeze(tmp_path)
    assert info.value.code == 2
    assert info.value.lines
    assert not (tmp_path / "manifest.json").exists()


def test_freeze_floor_miss(tmp_path):
    train, holdout = ids_per_split(2)
    labels = [
        {"id": train[0].id, "label": "allow", "tag": "misfire", "cluster": "c1"},
        {"id": train[1].id, "label": "allow", "tag": "policy", "cluster": "c1", "approved": True},
        {"id": holdout[0].id, "label": "refuse"},
    ]
    write_folder(tmp_path, train + holdout, labels)
    with pytest.raises(freeze.FreezeError) as info:
        freeze.freeze(tmp_path)
    assert info.value.code == 3
    lines = info.value.lines
    assert "FLOOR: train has 2 target entries, needs 30" in lines
    assert "FLOOR: train has no refuse entry" in lines
    assert "FLOOR: holdout has 0 target entries, needs 10" in lines
    assert [line for line in lines if line.startswith("cluster c1:")] == [
        "cluster c1: misfire 1, policy 1, approved yes"
    ]
    assert not (tmp_path / "manifest.json").exists()


def test_load_frozen_mismatch(tmp_path, low_floors):
    entries = good_folder(tmp_path)
    d = freeze.freeze(tmp_path)
    frozen = freeze.load_frozen(tmp_path, d)
    assert isinstance(frozen, freeze.Frozen)
    assert frozen.digest == d
    assert len(frozen.entries) == 4
    assert {e.id for e in frozen.entries} == set(frozen.classes)
    assert sorted(frozen.classes.values()) == ["refuse", "refuse", "target", "target"]
    assert frozen.splits == {e.id: freeze.split_of(e.id) for e in entries}

    with pytest.raises(freeze.DigestMismatch):
        freeze.load_frozen(tmp_path, "0" * 64)

    labels_path = tmp_path / "labels.jsonl"
    original = labels_path.read_text()
    lines = original.splitlines()
    lines[0] = lines[0].replace("misfire", "policy")
    labels_path.write_text("\n".join(lines) + "\n")
    with pytest.raises(freeze.DigestMismatch):
        freeze.load_frozen(tmp_path, d)
    labels_path.write_text(original)
    assert freeze.load_frozen(tmp_path, d).digest == d

    (tmp_path / "splits.json").unlink()
    with pytest.raises(freeze.DigestMismatch):
        freeze.load_frozen(tmp_path, d)


def test_main_exit_codes(tmp_path, low_floors, capsys):
    good = tmp_path / "good"
    good_folder(good)
    assert freeze.main(["--dir", str(good)]) == 0
    out, err = capsys.readouterr()
    d = out.strip()
    assert len(d) == 64
    assert f"hillclimb_eval=python3 bench/guard_replay/eval.py --digest {d}" in err

    floor = tmp_path / "floor"
    train, holdout = ids_per_split(1)
    write_folder(floor, train + holdout, [{"id": train[0].id, "label": "refuse"}])
    assert freeze.main(["--dir", str(floor)]) == 3
    out, err = capsys.readouterr()
    assert out == ""
    assert "FLOOR:" in err

    bad = tmp_path / "bad"
    write_folder(bad, train + holdout, [{"id": train[0].id, "label": "maybe"}])
    assert freeze.main(["--dir", str(bad)]) == 2
    out, _ = capsys.readouterr()
    assert out == ""


def test_freeze_rejects_empty_fixture(tmp_path, low_floors):
    """F-T6-1: a labelled row whose fixture is {} must fail freeze with code 2, not publish a digest."""
    entries = good_folder(tmp_path)
    rows = [corpus.entry_to_row(e) for e in entries]
    rows[0]["fixture"] = {}
    corpus.write_jsonl(tmp_path / "corpus.jsonl", rows)
    with pytest.raises(freeze.FreezeError) as info:
        freeze.freeze(tmp_path)
    assert info.value.code == 2
    assert info.value.lines
    assert not (tmp_path / "manifest.json").exists()
    assert not (tmp_path / "splits.json").exists()


def test_load_frozen_empty_fixture_is_mismatch(tmp_path, low_floors):
    """F-T6-1: a frozen folder whose digest matches but whose row fixture is {} raises DigestMismatch."""
    entries = good_folder(tmp_path)
    rows = [corpus.entry_to_row(e) for e in entries]
    rows[0]["fixture"] = {}
    corpus.write_jsonl(tmp_path / "corpus.jsonl", rows)
    labels = corpus.read_jsonl(tmp_path / "labels.jsonl")
    splits = {e.id: freeze.split_of(e.id) for e in entries}
    d = freeze.digest(rows, labels, splits)
    (tmp_path / "splits.json").write_text(json.dumps(splits))
    (tmp_path / "manifest.json").write_text(json.dumps({"digest": d}))
    with pytest.raises(freeze.DigestMismatch):
        freeze.load_frozen(tmp_path, d)
