import importlib
import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPT = (Path(__file__).resolve().parents[2] / "skills" / "subagent-driven-development" / "scripts" / "feedback.py")


def entry(eid, text, **extra):
    return {"v": 1, "id": eid, "date": "2026-12-01T10:00:00Z", "host": "h", "kind": "bug", "text": text,
            "version": "1.6.10", "harness": "claude-code", "project": "p", "session": "s", "plan": "", **extra}


def hold(home, entries):
    """Entries naming a repository are in the retry queue (left out of triage) unless the filing state holds them."""
    side = home / "feedback-filing.json"
    if not side.exists():
        side.write_text(json.dumps({e["id"]: {"status": "held"} for e in entries if e.get("file_repo")}), encoding="utf-8")


def run(tmp_path, entries, *args):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    hold(home, entries)
    (home / "feedback.jsonl").write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
    (tmp_path / "issues.json").write_text("[]", encoding="utf-8")
    env = dict(os.environ, SUPERLITE_HOME=str(home))
    return subprocess.run([sys.executable, str(SCRIPT), "triage", "--repo", "o/superlite", "--issues",
                           str(tmp_path / "issues.json"), *args], capture_output=True, text=True, cwd=tmp_path, env=env, encoding="utf-8")


TEXT = "zebra planner crashes on empty neon table"


def test_other_repo_not_grouped(tmp_path):
    r = run(tmp_path, [entry("aaa1", TEXT, file_repo="o/superlite"), entry("bbb2", TEXT, file_repo="o/max-core")], "--json")
    d = json.loads(r.stdout)
    assert [g["ids"] for g in d["groups"]] == [["aaa1"]]
    assert d["held_other"] == {"o/max-core": ["bbb2"]}


def test_legacy_entries_unchanged(tmp_path):
    r = run(tmp_path, [entry("aaa1", TEXT), entry("bbb2", TEXT)], "--json")
    d = json.loads(r.stdout)
    assert [g["ids"] for g in d["groups"]] == [["aaa1", "bbb2"]]
    assert "held_other" not in d


def test_held_line_names_repo(tmp_path):
    r = run(tmp_path, [entry("aaa1", TEXT), entry("bbb2", TEXT, file_repo="o/max-core")])
    assert r.stdout.rstrip().splitlines()[-1] == ("held for o/max-core: 1 entries (sl feedback show bbb2)")


def test_brief_leaves_out_other_repo(tmp_path):
    r = run(tmp_path, [entry("aaa1", TEXT, file_repo="o/superlite"), entry("bbb2", TEXT, file_repo="o/max-core")], "--brief", "1")
    assert r.returncode == 0, r.stderr
    folder = Path(r.stdout.split(" briefs in ")[1].split()[0])
    blob = "".join(p.read_text(encoding="utf-8") for p in folder.rglob("*") if p.is_file())
    assert "Feedback triage brief" in blob and "bbb2" not in blob


def _inproc(tmp_path, monkeypatch, entries, args, plugin_root=None, cwd=None):
    import contextlib
    import io
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    hold(home, entries)
    (home / "feedback.jsonl").write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
    (tmp_path / "issues.json").write_text("[]", encoding="utf-8")
    mod = _load()
    for m in (mod, importlib.import_module("superlite.feedback.store")):  # cli and store each read it
        monkeypatch.setattr(m, "PLUGIN_ROOT", plugin_root or tmp_path)  # no git origin there
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    if cwd:
        monkeypatch.chdir(cwd)
    buf, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
        rc = mod.main(args)
    return rc, buf.getvalue(), err.getvalue()


def _git_origin(path, url):
    path.mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "init", "-q", str(path)], check=True, env=env)
    subprocess.run(["git", "-C", str(path), "remote", "add", "origin", url], check=True, env=env)
    return path


def test_no_triage_repo_refuses_and_asks_for_repo(tmp_path, monkeypatch):
    es = [entry("aaa1", TEXT, file_repo="o/superlite"), entry("bbb2", TEXT, file_repo="o/max-core")]
    foreign = _git_origin(tmp_path / "foreign", "https://github.com/o/foreign.git")  # the cwd has an origin: never used
    for extra in ([], ["--json"], ["--brief", "1"]):
        rc, out, err = _inproc(tmp_path, monkeypatch, es, ["triage", "--issues", str(tmp_path / "issues.json"), *extra], cwd=foreign)
        assert rc == 2 and out == "" and "pass --repo OWNER/NAME" in err and err.count("\n") == 1


def test_triage_repo_is_the_plugin_origin_not_the_cwd(tmp_path, monkeypatch):
    plugin = _git_origin(tmp_path / "plugin", "https://github.com/o/superlite.git")
    foreign = _git_origin(tmp_path / "foreign", "https://github.com/o/foreign.git")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(f"#!/bin/sh\necho \"$@\" >> {tmp_path}/gh.log\necho '[]'\n", encoding="utf-8")
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    es = [entry("aaa1", TEXT, file_repo="o/superlite"), entry("bbb2", TEXT, file_repo="o/foreign")]
    rc, out, err = _inproc(tmp_path, monkeypatch, es, ["triage", "--json"], plugin_root=plugin, cwd=foreign)
    assert rc == 0, err
    assert [g["ids"] for g in json.loads(out)["groups"]] == [["aaa1"]]
    assert all("--repo o/superlite" in ln for ln in (tmp_path / "gh.log").read_text().splitlines())


def test_legacy_inbox_without_triage_repo_keeps_working(tmp_path, monkeypatch):
    rc, out, err = _inproc(tmp_path, monkeypatch, [entry("aaa1", TEXT), entry("bbb2", TEXT)],
                           ["triage", "--issues", str(tmp_path / "issues.json"), "--json"])
    assert rc == 0 and [g["ids"] for g in json.loads(out)["groups"]] == [["aaa1", "bbb2"]]


def test_merge_refuses_without_triage_repo(tmp_path, monkeypatch):
    es = [entry("aaa1", TEXT, file_repo="o/max-core")]
    rc, out, err = _inproc(tmp_path, monkeypatch, es, ["triage", "--issues", str(tmp_path / "issues.json"), "--repo", "o/max-core", "--brief", "1"])
    assert rc == 0, err
    folder = out.split(" briefs in ")[1].split()[0]
    a = json.loads((Path(folder) / "assign.json").read_text())
    a.pop("repo")
    (Path(folder) / "assign.json").write_text(json.dumps(a))
    rc, out, err = _inproc(tmp_path, monkeypatch, es, ["triage", "--merge", folder])
    assert rc == 2 and "pass --repo OWNER/NAME" in err


def _load():
    sys.path.insert(0, str(SCRIPT.parent))
    return importlib.import_module("feedback")  # the shim: superlite.feedback.cli with its flat loaders registered


def fake_ssh(tmp_path, fail=""):
    """A host: each call runs its command in FAKE_DIR (holding .superlite/) and lands in ssh.log; `fail` names a state of its own."""
    ssh = tmp_path / "fakessh"
    ssh.write_text("#!/bin/sh\necho \"$1\" >> \"$FAKE_DIR/../ssh.log\"\ncd \"$FAKE_DIR\" && exec sh -c \"$2\"\n", encoding="utf-8")
    ssh.chmod(0o755)
    return ssh


def host_dir(tmp_path, es, triaged=None, filing=None):
    fake = tmp_path / "fake"
    (fake / ".superlite").mkdir(parents=True, exist_ok=True)
    (fake / ".superlite" / "feedback.jsonl").write_text("".join(json.dumps(e) + "\n" for e in es), encoding="utf-8")
    if triaged is not None:
        (fake / ".superlite" / "feedback-triaged.json").write_text(triaged, encoding="utf-8")
    if filing is not None:
        (fake / ".superlite" / "feedback-filing.json").write_text(filing, encoding="utf-8")
    return fake


def triage_host(tmp_path, fake, *args, ssh=None):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    (tmp_path / "issues.json").write_text("[]", encoding="utf-8")
    env = dict(os.environ, SUPERLITE_HOME=str(home), SUPERLITE_SSH=str(ssh or fake_ssh(tmp_path)), FAKE_DIR=str(fake))
    cmd = [sys.executable, str(SCRIPT), "triage", "--repo", "o/superlite", "--issues", str(tmp_path / "issues.json"), "--host", "box", "--json", *args]
    return subprocess.run(cmd, capture_output=True, text=True, cwd=tmp_path, env=env, encoding="utf-8")


def test_remote_done_ids_dropped(tmp_path):
    es = [entry("rrr1", TEXT + " one"), entry("rrr2", TEXT + " two"), entry("rrr3", TEXT + " three", file_repo="o/max-core"),
          entry("rrr4", TEXT + " four"), entry("rrr5", TEXT + " five"), entry("rrr6", TEXT + " six")]
    fake = host_dir(tmp_path, es, json.dumps({"ids": ["rrr1"]}),
                    json.dumps({"rrr2": {"status": "filed"}, "rrr3": {"status": "filed"}, "rrr4": {"status": "offline"},
                                "rrr5": {"status": "held"}, "rrr6": {"status": "commented"}}))
    d = json.loads(triage_host(tmp_path, fake).stdout)
    assert sorted(i for g in d["groups"] for i in g["ids"]) == ["rrr4", "rrr5"]  # held and offline stay eligible
    assert "held_other" not in d
    d = json.loads(triage_host(tmp_path, fake, "--all").stdout)
    assert sorted(i for g in d["groups"] for i in g["ids"]) == ["rrr1", "rrr2", "rrr4", "rrr5", "rrr6"]


def test_one_ssh_call_per_host(tmp_path):
    fake = host_dir(tmp_path, [entry("rrr1", TEXT)], json.dumps({"ids": []}), "{}")
    r = triage_host(tmp_path, fake)
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "ssh.log").read_text().splitlines() == ["box"]


def test_host_without_state_files_counts_as_empty(tmp_path):
    fake = host_dir(tmp_path, [entry("rrr1", TEXT)])
    d = json.loads(triage_host(tmp_path, fake).stdout)
    assert [g["ids"] for g in d["groups"]] == [["rrr1"]]


def test_unreadable_state_skips_the_host_with_one_line(tmp_path):
    fake = host_dir(tmp_path, [entry("rrr1", TEXT)], "{not json", "{}")
    r = triage_host(tmp_path, fake)
    assert json.loads(r.stdout)["groups"] == []
    assert [ln for ln in r.stderr.splitlines() if "box" in ln] == ["feedback: host box state file feedback-triaged.json unreadable, skipped"]


def test_failed_ssh_skips_the_host_with_one_line(tmp_path):
    ssh = tmp_path / "failssh"
    ssh.write_text("#!/bin/sh\nexit 255\n", encoding="utf-8")
    ssh.chmod(0o755)
    r = triage_host(tmp_path, host_dir(tmp_path, [entry("rrr1", TEXT)]), ssh=ssh)
    assert json.loads(r.stdout)["groups"] == []
    assert [ln for ln in r.stderr.splitlines() if "box" in ln] == ["feedback: host box unreachable (exit 255), skipped"]


def test_next_steps_carry_repo(tmp_path):
    r = run(tmp_path, [entry("aaa1", TEXT), entry("bbb2", TEXT, file_repo="o/max-core")])
    assert "sl feedback check --repo o/superlite <draft>" in r.stdout
    assert "--body-file <draft> --repo o/superlite" in r.stdout
    assert "sl feedback mark <ids> --repo o/superlite" in r.stdout
    assert "next: sl feedback triage --repo o/max-core" in r.stdout


def test_add_writes_marker_before_append(tmp_path, monkeypatch):
    mod = _load()
    home = tmp_path / "home"
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    seen = {}

    def boom(path, entries):
        seen["marker"] = (home / "feedback-pending").exists()
        seen["inbox"] = (home / "feedback.jsonl").exists() and "zzz9" in (home / "feedback.jsonl").read_text(encoding="utf-8")
        raise RuntimeError("crash")

    monkeypatch.setattr(mod, "append", boom)
    try:
        mod.file_new(entry("zzz9", "x", file_repo="o/superlite"))
    except RuntimeError:
        pass
    assert seen == {"marker": True, "inbox": False}
    assert (home / "feedback-pending").exists()


def test_mark_takes_filing_lock(tmp_path, monkeypatch):
    mod = _load()
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("SUPERLITE_HOME", str(home))
    (home / "feedback.jsonl").write_text(json.dumps(entry("mmm1", "x")) + "\n", encoding="utf-8")
    waits = []
    real = mod.filing_lock
    monkeypatch.setattr(mod, "filing_lock", lambda w: (waits.append(w), real(w))[1])
    assert mod.main(["mark", "mmm1"]) == 0
    assert waits and waits[0] == float("inf")
    assert json.loads((home / "feedback-triaged.json").read_text(encoding="utf-8"))["ids"] == ["mmm1"]


def test_add_without_target_attribute(tmp_path, monkeypatch):
    import argparse
    mod = _load()
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("SUPERLITE_FEEDBACK_FILING", "off")
    assert mod.cmd_add(argparse.Namespace(file=None, text="old caller words", kind="bug", plan=None)) == 0


def _brief(tmp_path, monkeypatch, es, *args):
    rc, out, err = _inproc(tmp_path, monkeypatch, es, ["triage", "--issues", str(tmp_path / "issues.json"), *args])
    assert rc == 0, err
    return Path(out.split(" briefs in ")[1].split()[0]), out


def test_brief_saves_the_resolved_repo_and_merge_carries_it(tmp_path, monkeypatch):
    plugin = _git_origin(tmp_path / "plugin", "https://github.com/o/superlite.git")
    es = [entry("aaa1", TEXT, file_repo="o/superlite")]
    rc, out, err = _inproc(tmp_path, monkeypatch, es, ["triage", "--issues", str(tmp_path / "issues.json"), "--brief", "1"], plugin_root=plugin)
    assert rc == 0, err
    folder = Path(out.split(" briefs in ")[1].split()[0])
    assert json.loads((folder / "assign.json").read_text())["repo"] == "o/superlite"
    (folder / "proposal-1.json").write_text(json.dumps({"brief": 1, "items": [
        {"ids": ["aaa1"], "verdict": "new", "title": "t", "body": "b"}]}), encoding="utf-8")
    rc, out, err = _inproc(tmp_path, monkeypatch, es, ["triage", "--merge", str(folder)], plugin_root=tmp_path)  # no origin: the saved repo serves
    assert rc == 0, err
    nxt = out.splitlines()[-1]
    assert "check --repo o/superlite" in nxt and "--body-file <draft> --repo o/superlite" in nxt and "mark <ids> --repo o/superlite" in nxt


def test_merge_refuses_another_repo(tmp_path, monkeypatch):
    es = [entry("aaa1", TEXT, file_repo="o/superlite")]
    folder, _ = _brief(tmp_path, monkeypatch, es, "--repo", "o/superlite", "--brief", "1")
    rc, out, err = _inproc(tmp_path, monkeypatch, es, ["triage", "--merge", str(folder), "--repo", "o/max-core"])
    assert rc == 2 and "o/max-core differs from o/superlite" in err
    (folder / "entries.json").write_text(json.dumps([entry("aaa1", TEXT, file_repo="o/max-core")]), encoding="utf-8")
    rc, out, err = _inproc(tmp_path, monkeypatch, es, ["triage", "--merge", str(folder)])
    assert rc == 2 and "o/max-core, not o/superlite" in err


def test_merge_of_an_older_folder_carries_the_validated_repo(tmp_path, monkeypatch):
    plugin = _git_origin(tmp_path / "plugin", "https://github.com/o/superlite.git")
    es = [entry("aaa1", TEXT, file_repo="o/superlite")]
    folder, _ = _brief(tmp_path, monkeypatch, es, "--repo", "o/superlite", "--brief", "1")
    a = json.loads((folder / "assign.json").read_text())
    a.pop("repo")
    (folder / "assign.json").write_text(json.dumps(a))
    (folder / "proposal-1.json").write_text(json.dumps({"brief": 1, "items": [
        {"ids": ["aaa1"], "verdict": "new", "title": "t", "body": "b"}]}), encoding="utf-8")
    rc, out, err = _inproc(tmp_path, monkeypatch, es, ["triage", "--merge", str(folder)], plugin_root=plugin)
    assert rc == 0, err
    assert "mark <ids> --repo o/superlite" in out.splitlines()[-1]


def test_merge_refuses_entries_that_are_not_records(tmp_path, monkeypatch):
    es = [entry("aaa1", TEXT, file_repo="o/superlite")]
    folder, _ = _brief(tmp_path, monkeypatch, es, "--repo", "o/superlite", "--brief", "1")
    for bad in ("{}", '["x"]', "not json"):
        (folder / "entries.json").write_text(bad, encoding="utf-8")
        rc, out, err = _inproc(tmp_path, monkeypatch, es, ["triage", "--merge", str(folder)])
        assert rc == 2 and "entries.json" in err


def test_pending_entry_has_one_filing_owner(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    (home / "feedback-filing.json").write_text(json.dumps({"bbb2": {"status": "held", "why": "x"}}), encoding="utf-8")
    es = [entry("aaa1", "zebra planner crashes", file_repo="o/superlite"), entry("bbb2", "neon table crashes", file_repo="o/superlite"),
          entry("ccc3", "legacy inbox crashes")]
    d = json.loads(run(tmp_path, es, "--json").stdout)
    assert sorted(i for g in d["groups"] for i in g["ids"]) == ["bbb2", "ccc3"] and d["entries"] == 2
    assert "aaa1" not in run(tmp_path, es).stdout
    r = run(tmp_path, es, "--brief", "1")
    folder = Path(r.stdout.split(" briefs in ")[1].split()[0])
    blob = "".join(p.read_text(encoding="utf-8") for p in folder.rglob("*") if p.is_file())
    assert "bbb2" in blob and "aaa1" not in blob


def test_remote_pending_entries_are_left_out_of_triage(tmp_path):
    es = [entry("rrr1", TEXT + " one", file_repo="o/superlite"), entry("rrr2", TEXT + " two", file_repo="o/superlite"),
          entry("rrr3", TEXT + " three"), entry("rrr4", TEXT + " four", file_repo="o/superlite", kind="auto")]
    fake = host_dir(tmp_path, es, json.dumps({"ids": []}), json.dumps({"rrr2": {"status": "held"}}))
    d = json.loads(triage_host(tmp_path, fake).stdout)
    assert sorted(i for g in d["groups"] for i in g["ids"]) == ["rrr2", "rrr3", "rrr4"]  # rrr1 waits in that host's retry queue; held, legacy and auto entries stay


def test_remote_state_read_failure_skips_the_host_with_one_line(tmp_path):
    fake = host_dir(tmp_path, [entry("rrr1", TEXT)], "{}", "{}")
    (fake / ".superlite" / "feedback-triaged.json").unlink()
    (fake / ".superlite" / "feedback-triaged.json").mkdir()  # exists, cannot be read as a file
    r = triage_host(tmp_path, fake)
    assert json.loads(r.stdout)["groups"] == []
    assert [ln for ln in r.stderr.splitlines() if "box" in ln] == ["feedback: host box file feedback-triaged.json unreadable, skipped"]


def test_target_without_repo_is_held_out_of_groups(tmp_path):
    r = run(tmp_path, [entry("aaa1", TEXT), entry("bbb2", TEXT, file_target="council")], "--json")
    d = json.loads(r.stdout)
    assert [g["ids"] for g in d["groups"]] == [["aaa1"]]
    assert d["held_target"] == {"council": ["bbb2"]}
    r = run(tmp_path, [entry("aaa1", TEXT), entry("bbb2", TEXT, file_target="council")])
    assert "held for target council: 1 entries" in r.stdout and "bbb2" in r.stdout.splitlines()[-1]


def test_target_entry_is_grouped_once_the_targets_file_is_repaired(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    (home / "feedback-targets.json").write_text(json.dumps({"targets": {"council": {"repo": "o/superlite"}}}), encoding="utf-8")
    r = run(tmp_path, [entry("bbb2", TEXT, file_target="council")], "--json")
    d = json.loads(r.stdout)
    assert [g["ids"] for g in d["groups"]] == [["bbb2"]] and "held_target" not in d


def test_brief_leaves_held_target_out_of_triage_json(tmp_path, monkeypatch):
    es = [entry("aaa1", TEXT), entry("bbb2", "other words entirely", file_target="council")]
    folder, _ = _brief(tmp_path, monkeypatch, es, "--brief", "1")
    report = json.loads((folder / "triage.json").read_text())
    assert "held_target" not in report and "held_other" not in report


def test_remote_target_only_entry_stays_held_under_the_local_targets_config(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    (home / "feedback-targets.json").write_text(json.dumps({"targets": {"council": {"repo": "o/superlite"}}}), encoding="utf-8")
    fake = host_dir(tmp_path, [entry("rrr1", TEXT, file_target="council")])
    d = json.loads(triage_host(tmp_path, fake).stdout)
    assert d["groups"] == [] and d["held_target"] == {"council": ["rrr1"]}


def test_targets_config_is_read_only_for_local_target_only_entries(tmp_path, monkeypatch):
    import feedback_target
    reads = []
    sys.path.insert(0, str(SCRIPT.parent))
    real = feedback_target.read_targets
    monkeypatch.setattr(feedback_target, "read_targets", lambda h: reads.append(h) or real(h))
    fake = host_dir(tmp_path, [entry("rrr1", TEXT, file_target="council")])
    monkeypatch.setenv("SUPERLITE_SSH", str(fake_ssh(tmp_path)))
    monkeypatch.setenv("FAKE_DIR", str(fake))
    _inproc(tmp_path, monkeypatch, [entry("aaa1", TEXT)], ["triage", "--repo", "o/superlite", "--issues", str(tmp_path / "issues.json"), "--host", "box", "--json"])
    assert reads == []  # only a remote entry names a target: its own host resolves it
    _inproc(tmp_path, monkeypatch, [entry("aaa1", TEXT, file_target="council")], ["triage", "--repo", "o/superlite", "--issues", str(tmp_path / "issues.json"), "--json"])
    assert len(reads) == 1
