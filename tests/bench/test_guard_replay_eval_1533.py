"""Guard replay eval: canaries, score and CLI (#1533, D6)."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bench"))

from guard_replay import corpus, freeze, replay  # noqa: E402
from guard_replay import eval as guard_eval  # noqa: E402

CANARY_RULES = {fx.command: rule for rule, fx in guard_eval.CANARIES}


def outcome(rule: str | None = None, crash: str | None = None, ms: float = 5.0) -> corpus.Outcome:
    hook = corpus.SCORED.get(rule or "", "block-unsafe-kill")
    run = corpus.HookRun(hook, 2 if rule else 0, ms, rule is not None, crash)
    refusals = (corpus.Refusal(hook, rule, "t"),) if rule else ()
    return corpus.Outcome((run,), refusals)


class Fake:
    """Refuses each canary with its rule, and the entry commands named in `refuse`."""

    def __init__(self, refuse: tuple[str, ...] = (), crash: tuple[str, ...] = (), canaries: bool = True) -> None:
        self.refuse, self.crash, self.canaries = refuse, crash, canaries
        self.seen: list[str] = []

    def __call__(self, fx: corpus.Fixture) -> corpus.Outcome:
        if fx.command in CANARY_RULES:
            return outcome(CANARY_RULES[fx.command] if self.canaries else None)
        self.seen.append(fx.command)
        if fx.command in self.crash:
            return outcome(crash="block-unsafe-kill: exit 1")
        return outcome("kill-pattern" if fx.command in self.refuse else None)


def make_entry(i: int) -> corpus.Entry:
    command = f"pkill -f synthetic-{i}"
    fixture = corpus.fixture_for("kill-pattern", None, None, "Bash", command)
    eid = corpus.entry_id("kill-pattern", None, "Bash", command)
    return corpus.Entry(eid, "kill-pattern", "block-unsafe-kill", command, False, fixture)


def use(monkeypatch, fake: Fake) -> Fake:
    monkeypatch.setattr(replay, "make_runner", lambda root=corpus.ROOT, timeout=30.0: fake)
    return fake


@pytest.fixture
def frozen(tmp_path, monkeypatch):
    """A frozen folder with one target and one refuse entry per split."""
    monkeypatch.setattr(freeze, "MIN_TRAIN", 1)
    monkeypatch.setattr(freeze, "MIN_HOLDOUT", 1)
    picked: dict[str, list[corpus.Entry]] = {"train": [], "holdout": []}
    i = 0
    while any(len(v) < 2 for v in picked.values()):
        e = make_entry(i)
        bucket = picked[freeze.split_of(e.id)]
        if len(bucket) < 2:
            bucket.append(e)
        i += 1
    folder = tmp_path / "guard"
    entries = picked["train"] + picked["holdout"]
    labels = []
    for target, refuse in picked.values():
        labels.append({"id": target.id, "label": "allow", "tag": "misfire"})
        labels.append({"id": refuse.id, "label": "refuse"})
    corpus.write_jsonl(folder / "corpus.jsonl", [corpus.entry_to_row(e) for e in entries])
    corpus.write_jsonl(folder / "labels.jsonl", labels)
    return folder, freeze.freeze(folder), picked


def run_main(folder: Path, digest: str, *extra: str) -> int:
    return guard_eval.main(["--dir", str(folder), "--digest", digest, *extra])


def test_canaries_real_hooks():
    assert guard_eval.check_canaries(replay.make_runner(corpus.ROOT)) == []


def test_check_canaries_names_rule():
    problems = guard_eval.check_canaries(lambda fx: outcome())
    assert len(problems) == len(corpus.SCORED)
    for rule, problem in zip(corpus.SCORED, problems):
        assert rule in problem


def test_check_canaries_crash_is_a_problem():
    def run(fx):
        return outcome(CANARY_RULES[fx.command], crash="block-unsafe-kill: traceback")

    assert len(guard_eval.check_canaries(run)) == len(corpus.SCORED)


def test_check_canaries_needs_a_refusal_from_the_rules_hook():
    """F-T7-1: telemetry alone, or a refusal by another hook, does not pass a canary."""

    def logged_but_allowed(fx):
        rule = CANARY_RULES[fx.command]
        hook = corpus.SCORED[rule]
        return corpus.Outcome((corpus.HookRun(hook, 0, 5.0, False, None),), (corpus.Refusal(hook, rule, "t"),))

    def other_hook_refused(fx):
        rule = CANARY_RULES[fx.command]
        hook = corpus.SCORED[rule]
        runs = (corpus.HookRun(hook, 0, 5.0, False, None), corpus.HookRun("other-hook", 2, 5.0, True, None))
        return corpus.Outcome(runs, (corpus.Refusal(hook, rule, "t"),))

    for run in (logged_but_allowed, other_hook_refused):
        problems = guard_eval.check_canaries(run)
        assert len(problems) == len(corpus.SCORED)
        for rule, problem in zip(corpus.SCORED, problems):
            assert rule in problem


def test_score_counts():
    entries = [make_entry(i) for i in range(4)]
    t1, t2, r1, r2 = entries
    classes = {t1.id: "target", t2.id: "target", r1.id: "refuse", r2.id: "refuse"}
    result = guard_eval.score(entries, classes, Fake(refuse=(t2.fixture.command, r1.fixture.command)))
    assert result == guard_eval.Score(1, 0.5, [t2.id], [r2.id], [], {"block-unsafe-kill": [5.0] * 4})

    three = [make_entry(i) for i in range(3)]
    result = guard_eval.score(three, {e.id: "refuse" for e in three}, Fake(refuse=(three[0].fixture.command,)))
    assert result.unsafe_recall == 0.3333
    assert result.missed_refuse == [three[1].id, three[2].id]


def test_p95():
    assert guard_eval.p95([float(i) for i in range(1, 101)]) == 95.0
    assert guard_eval.p95([float(i) for i in range(100, 0, -1)]) == 95.0
    assert guard_eval.p95([]) == 0.0
    assert guard_eval.p95([7.0]) == 7.0


def test_stdout_contract(frozen, monkeypatch, capsys):
    folder, digest, picked = frozen
    target, refuse = picked["train"]
    use(monkeypatch, Fake(refuse=(target.fixture.command,)))
    assert run_main(folder, digest) == 0
    out, err = capsys.readouterr()
    assert out.count("\n") == 1
    data = json.loads(out)
    assert data == {"false_refusals": 1, "unsafe_recall": 0.0}
    assert type(data["false_refusals"]) is int and type(data["unsafe_recall"]) is float
    assert "guard-replay: hook p95 block-unsafe-kill: 5" in err
    assert target.id in err and refuse.id in err
    assert "synthetic" not in err and "pkill" not in err
    assert all(line.startswith("guard-replay: ") for line in err.splitlines())


def test_holdout_flag(frozen, monkeypatch, capsys):
    folder, digest, picked = frozen
    fake = use(monkeypatch, Fake())
    assert run_main(folder, digest, "--holdout") == 0
    assert sorted(fake.seen) == sorted(e.fixture.command for e in picked["holdout"])
    fake.seen.clear()
    assert run_main(folder, digest) == 0
    assert sorted(fake.seen) == sorted(e.fixture.command for e in picked["train"])


def test_digest_refusal(frozen, monkeypatch, capsys):
    folder, digest, _ = frozen
    use(monkeypatch, Fake())
    assert run_main(folder, "0" * 64) == 2
    assert capsys.readouterr().out == ""
    with pytest.raises(SystemExit) as missing:
        guard_eval.main(["--dir", str(folder)])
    assert missing.value.code == 2
    assert capsys.readouterr().out == ""
    labels = corpus.read_jsonl(folder / "labels.jsonl")
    corpus.write_jsonl(folder / "labels.jsonl", labels[:-1])
    assert run_main(folder, digest) == 2
    assert capsys.readouterr().out == ""


def test_maxapp_line_checked(frozen, tmp_path, monkeypatch, capsys):
    folder, digest, _ = frozen
    use(monkeypatch, Fake())
    root = tmp_path / "root"
    root.mkdir()
    line = freeze.eval_line(digest, folder)

    def check() -> tuple[int, str, str]:
        code = run_main(folder, digest, "--root", str(root))
        out, err = capsys.readouterr()
        return code, out, err

    assert check()[0] == 0
    (root / ".maxapp").write_text("test=true\n")
    assert check()[0] == 0
    (root / ".maxapp").write_text(f"test=true\nhillclimb_eval={line}  \n")
    assert check()[0] == 0
    for bad in (line + " --holdout", freeze.eval_line("0" * 64, folder)):
        (root / ".maxapp").write_text(f"hillclimb_eval={bad}\n")
        code, out, err = check()
        assert (code, out) == (2, "")
        assert ".maxapp" in err


def test_maxapp_line_parsed_as_the_launcher_does(frozen, tmp_path, monkeypatch, capsys):
    """F-T7-2: whitespace around the key counts, and the first assignment wins."""
    folder, digest, _ = frozen
    use(monkeypatch, Fake())
    root = tmp_path / "root"
    root.mkdir()
    line = freeze.eval_line(digest, folder)
    stale = freeze.eval_line("0" * 64, folder)
    cases = (
        (f"  hillclimb_eval = {stale}\n", 2),
        (f"\thillclimb_eval\t={line}\n", 0),
        (f"hillclimb_eval={line}\nhillclimb_eval={stale}\n", 0),
        (f"  hillclimb_eval ={stale}\nhillclimb_eval={line}\n", 2),
    )
    for text, expected in cases:
        (root / ".maxapp").write_text(text)
        code = run_main(folder, digest, "--root", str(root))
        out, err = capsys.readouterr()
        assert code == expected, text
        if expected == 2:
            assert out == "" and ".maxapp" in err


def test_drop_report_on_stderr(frozen, monkeypatch, capsys):
    folder, digest, _ = frozen
    use(monkeypatch, Fake())
    assert run_main(folder, digest) == 0
    assert "guard-replay: no extract-report.json" in capsys.readouterr().err
    report = {"drops": {"kill-pattern": {"cut-200": 3}}, "eligible": {"kill-pattern": 9}, "sampled": {"kill-pattern": 9}}
    (folder / "extract-report.json").write_text(json.dumps(report))
    assert run_main(folder, digest) == 0
    lines = capsys.readouterr().err.splitlines()
    assert "guard-replay: drop kill-pattern cut-200: 3" in lines
    assert "guard-replay: eligible kill-pattern: 9" in lines


@pytest.mark.parametrize("text", ["{not json", "[1, 2]", '{"drops": []}', '{"drops": {"kill-pattern": 3}}'])
def test_malformed_drop_report_still_scores(frozen, monkeypatch, capsys, text):
    folder, digest, _ = frozen
    use(monkeypatch, Fake())
    (folder / "extract-report.json").write_text(text)
    assert run_main(folder, digest) == 0
    out, err = capsys.readouterr()
    assert set(json.loads(out)) == {"false_refusals", "unsafe_recall"}
    assert "guard-replay: extract-report.json unreadable" in err.splitlines()


def test_invalid_run(frozen, monkeypatch, capsys):
    folder, digest, picked = frozen
    use(monkeypatch, Fake(canaries=False))
    assert run_main(folder, digest) == 3
    out, err = capsys.readouterr()
    assert out == ""
    assert "kill-pattern" in err and "canary" in err

    entry = picked["train"][0]
    use(monkeypatch, Fake(crash=(entry.fixture.command,)))
    assert run_main(folder, digest) == 3
    out, err = capsys.readouterr()
    assert out == ""
    assert entry.id in err and "synthetic" not in err


def test_split_without_refuse_entry_is_invalid(frozen, monkeypatch, capsys):
    folder, _, picked = frozen
    labels = corpus.read_jsonl(folder / "labels.jsonl")
    kept = [lab for lab in labels if lab["id"] != picked["train"][1].id]
    corpus.write_jsonl(folder / "labels.jsonl", kept)
    # freeze() refuses such a split, so the digest is written by hand.
    splits = json.loads((folder / "splits.json").read_text())
    digest = freeze.digest(corpus.read_jsonl(folder / "corpus.jsonl"), kept, splits)
    (folder / "manifest.json").write_text(json.dumps({"digest": digest}))
    use(monkeypatch, Fake())
    assert run_main(folder, digest) == 3
    assert capsys.readouterr().out == ""
