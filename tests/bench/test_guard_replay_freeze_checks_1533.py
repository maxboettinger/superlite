"""Guard replay freeze: eval line, label checks, private files (#1533, D5)."""

import json
import os
import shlex
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bench"))

from guard_replay import corpus, freeze  # noqa: E402


def make_entry(i: int) -> corpus.Entry:
    command = f"pkill -f synthetic-{i}"
    fixture = corpus.fixture_for("kill-pattern", None, None, "Bash", command)
    eid = corpus.entry_id("kill-pattern", None, "Bash", command)
    return corpus.Entry(eid, "kill-pattern", corpus.SCORED["kill-pattern"], command, False, fixture)


def split_entries(n: int) -> tuple[list[corpus.Entry], list[corpus.Entry]]:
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


def good_labels(entries: list[corpus.Entry]) -> list[dict]:
    train, holdout = split_entries(2)
    return [
        {"id": train[0].id, "label": "allow", "tag": "misfire", "cluster": "c1"},
        {"id": train[1].id, "label": "refuse"},
        {"id": holdout[0].id, "label": "allow", "tag": "policy", "cluster": "c2", "approved": True},
        {"id": holdout[1].id, "label": "refuse"},
    ]


@pytest.fixture
def low_floors(monkeypatch):
    monkeypatch.setattr(freeze, "MIN_TRAIN", 1)
    monkeypatch.setattr(freeze, "MIN_HOLDOUT", 1)


@pytest.fixture
def good(tmp_path, low_floors):
    train, holdout = split_entries(2)
    entries = train + holdout
    write_folder(tmp_path, entries, good_labels(entries))
    return tmp_path, entries


def test_eval_line(tmp_path, monkeypatch):
    assert freeze.eval_line("ab12", corpus.DEFAULT_DIR) == "python3 bench/guard_replay/eval.py --digest ab12"
    d = tmp_path / "g"
    assert freeze.eval_line("ab12", d) == "python3 bench/guard_replay/eval.py --digest ab12 --dir " + shlex.quote(str(d.resolve()))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(corpus, "DEFAULT_DIR", tmp_path / ".superlite" / "hillclimb" / "guard")
    assert freeze.eval_line("ab12", Path("~/.superlite/hillclimb/guard")) == (
        "python3 bench/guard_replay/eval.py --digest ab12"
    )


def test_eval_line_keeps_spaced_dir_as_one_argument(tmp_path):
    # `.maxapp` values run through `sh -c`, which splits an unquoted path at each space.
    d = tmp_path / "my guard"
    assert shlex.split(freeze.eval_line("ab12", d))[-2:] == ["--dir", str(d.resolve())]


def test_main_prints_eval_line_with_dir(good, capsys):
    d, _ = good
    assert freeze.main(["--dir", str(d)]) == 0
    out, err = capsys.readouterr()
    digest = out.strip()
    assert f"hillclimb_eval={freeze.eval_line(digest, d)}" in err.splitlines()
    assert "--dir" in err


def _check_rejected(d: Path, capsys) -> None:
    with pytest.raises(freeze.FreezeError) as exc:
        freeze.freeze(d)
    assert exc.value.code == 2
    assert freeze.main(["--dir", str(d)]) == 2
    assert capsys.readouterr().out == ""
    assert not (d / "manifest.json").exists()


@pytest.mark.parametrize("bad", ["empty", "missing"])
def test_label_shape_errors_cluster(good, capsys, bad):
    d, entries = good
    labels = good_labels(entries)
    row = {"id": entries[0].id, "label": "allow", "tag": "policy", "approved": True}
    if bad == "empty":
        row["cluster"] = ""
    labels[0] = row
    corpus.write_jsonl(d / "labels.jsonl", labels)
    _check_rejected(d, capsys)


@pytest.mark.parametrize("same", [True, False])
def test_label_shape_errors_duplicate(good, capsys, same):
    d, entries = good
    labels = good_labels(entries)
    labels.append(dict(labels[1]) if same else {"id": labels[1]["id"], "label": "unclear"})
    corpus.write_jsonl(d / "labels.jsonl", labels)
    _check_rejected(d, capsys)


def test_label_shape_errors_not_json(good, capsys):
    d, _ = good
    with (d / "labels.jsonl").open("a", encoding="utf-8") as f:
        f.write("not json\n")
    _check_rejected(d, capsys)


@pytest.mark.parametrize("line", ["[1]", "5", '{"id": ["a"], "label": "refuse"}'])
def test_label_shape_errors_not_an_object(good, capsys, line):
    d, _ = good
    with (d / "labels.jsonl").open("a", encoding="utf-8") as f:
        f.write(line + "\n")
    _check_rejected(d, capsys)


@pytest.mark.parametrize("name", ["corpus.jsonl", "labels.jsonl"])
def test_missing_input_file_is_refused(good, capsys, name):
    d, _ = good
    (d / name).unlink()
    _check_rejected(d, capsys)


@pytest.mark.parametrize("other", [{}, {"approved": "yes"}])
def test_cluster_partly_approved_is_refused(good, capsys, other):
    d, entries = good
    labels = good_labels(entries)
    # labels[2] approves cluster c2; a second row of c2 without that ruling would score as refuse.
    labels[1] = {"id": labels[1]["id"], "label": "allow", "tag": "policy", "cluster": "c2", **other}
    corpus.write_jsonl(d / "labels.jsonl", labels)
    _check_rejected(d, capsys)


@pytest.mark.parametrize("name", ["corpus.jsonl", "labels.jsonl"])
def test_malformed_frozen_files_jsonl(good, name):
    d, _ = good
    digest = freeze.freeze(d)
    with (d / name).open("a", encoding="utf-8") as f:
        f.write("not json\n")
    with pytest.raises(freeze.DigestMismatch):
        freeze.load_frozen(d, digest)


def test_malformed_frozen_files_splits(good):
    d, _ = good
    digest = freeze.freeze(d)
    (d / "splits.json").write_text(json.dumps([1, 2]), encoding="utf-8")
    with pytest.raises(freeze.DigestMismatch):
        freeze.load_frozen(d, digest)


def test_frozen_files_private(good):
    d, _ = good
    freeze.freeze(d)
    for name in ("splits.json", "manifest.json"):
        assert (d / name).stat().st_mode & 0o777 == 0o600
    assert os.name == "posix"
