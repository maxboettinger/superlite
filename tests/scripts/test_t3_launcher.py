"""hooks/t3-claude-launch: steps 1 to 6 of the T3 worker launch, and the probe split in superlite-state.sh."""
from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from test_plan_tools import ROOT, SCRIPTS

sys.path.insert(0, str(SCRIPTS))
import t3_registry as reg  # noqa: E402

LAUNCH = ROOT / "hooks" / "t3-claude-launch"
STATE = ROOT / "hooks" / "superlite-state.sh"
BASH = shutil.which("bash") or "bash"
GIT_VARS = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")
SCRUB = ("SUPERLITE_HARNESS", "SUPERLITE_FLEET_WORKER", "SUPERLITE_FLEET_ROLE", "CLAUDE_CODE_ENTRYPOINT", "T3CODE_THREAD_ID",
         "T3CODE_CLI_PATH", "SUPERLITE_T3_BIN", "SUPERLITE_HOME", "SUPERLITE_STATE_DIR", "SUPERLITE_FLEET_AGENT",
         "SUPERLITE_FINAL_REVIEW", "SUPERLITE_FLEET_ROOT_SESSION")
N = "0123456789abcdef"
TITLE = f"sl-r-main-w1 writer {N}"
TOP = '{"thread":{"threadId":"thr-1","title":"%s","relationshipToParent":null}}'
CHILD = '{"thread":{"threadId":"thr-1","title":"Sub","relationshipToParent":"subagent"}}'


class World:
    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.bin = tmp / "bin"
        self.bin.mkdir()
        self.home = tmp / "sl"
        self.show = tmp / "show.json"
        self.t3log = tmp / "t3.log"
        self.out = tmp / "claude"
        self.t3 = self._script("t3", f'printf \'%s\\n\' "$*" >> \'{self.t3log}\'\n'
                               f'[ -f \'{self.show}\' ] || exit 1\ncat \'{self.show}\'\n')
        self._script("claude", f'printf \'%s\\n\' "$@" > \'{self.out}.argv\'\nenv > \'{self.out}.env\'\n')

    def _script(self, name: str, body: str) -> Path:
        p = self.bin / name
        p.write_text("#!/bin/bash\n" + body)
        p.chmod(p.stat().st_mode | stat.S_IEXEC)
        return p

    def set_show(self, text: str | None) -> None:
        if text is None:
            self.show.unlink(missing_ok=True)
        else:
            self.show.write_text(text)

    def run(self, *args: str, thread: str | None = "thr-1", **env: str) -> subprocess.CompletedProcess[str]:
        for f in (Path(f"{self.out}.argv"), Path(f"{self.out}.env")):
            f.unlink(missing_ok=True)
        e = {k: v for k, v in os.environ.items() if k not in SCRUB + GIT_VARS}
        e.update(HOME=str(self.tmp / "home"), SUPERLITE_HOME=str(self.home), SUPERLITE_T3_BIN=str(self.t3),
                 PATH=f"{self.bin}:{e['PATH']}")
        if thread is not None:
            e["T3CODE_THREAD_ID"] = thread
        e.update(env)
        return subprocess.run([str(LAUNCH), *args], capture_output=True, text=True, env=e, timeout=30)

    def claude_argv(self) -> list[str] | None:
        p = Path(f"{self.out}.argv")
        return p.read_text().splitlines() if p.exists() else None

    def claude_env(self) -> dict[str, str]:
        p = Path(f"{self.out}.env")
        return dict(line.split("=", 1) for line in p.read_text().splitlines() if "=" in line) if p.exists() else {}

    def t3_calls(self) -> list[str]:
        return self.t3log.read_text().splitlines() if self.t3log.exists() else []

    def cache(self, key: str = "thr-1") -> Path:
        return self.home / "harness" / key

    def entry(self, argv: list[str] | None = None, env: dict[str, str] | None = None, nonce: str = N) -> Path:
        os.environ["SUPERLITE_HOME"] = str(self.home)
        return reg.write(nonce, env if env is not None else {"SUPERLITE_FLEET_WORKER": "W1"},
                         argv if argv is not None else ["--agent", "superlite:writer", "--permission-mode", "default"],
                         {"role": "writer", "wid": "W1"})


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    monkeypatch.setenv("SUPERLITE_HOME", str(tmp_path / "sl"))
    return World(tmp_path)


def test_no_thread_execs_plain(w: World) -> None:
    r = w.run("--print", "x y", thread=None)
    assert r.returncode == 0, r.stderr
    assert w.claude_argv() == ["--print", "x y"] and w.t3_calls() == []
    r = w.run("--print", SUPERLITE_FLEET_WORKER="W1")
    assert r.returncode == 0, r.stderr
    assert w.claude_argv() == ["--print"] and w.t3_calls() == []


@pytest.mark.parametrize("word", ["t3", "t3-child"])
def test_cached_t3_no_probe(w: World, word: str) -> None:
    w.cache().parent.mkdir(parents=True)
    w.cache().write_text(word + "\n")
    assert w.run("--print").returncode == 0
    assert w.claude_argv() == ["--print"] and w.t3_calls() == []


def test_plain_thread_writes_cache(w: World) -> None:
    w.set_show(TOP % "Fix bug")
    assert w.run("--print").returncode == 0
    assert w.cache().read_text() == "t3\n" and w.claude_argv() == ["--print"]
    w.cache().unlink()
    w.set_show(CHILD)
    assert w.run("--print").returncode == 0
    assert w.cache().read_text() == "t3-child\n"
    w.cache().unlink()
    w.set_show(None)
    r = w.run("--print")
    assert r.returncode == 0 and w.claude_argv() == ["--print"] and not w.cache().exists()


def test_worker_title_binds_and_execs(w: World) -> None:
    w.entry()
    w.set_show(TOP % TITLE)
    r = w.run("--resume", "abc")
    assert r.returncode == 0, r.stderr
    assert w.claude_argv() == ["--resume", "abc", "--agent", "superlite:writer", "--permission-mode", "default"]
    assert w.claude_env()["SUPERLITE_FLEET_WORKER"] == "W1"
    assert (w.home / "harness" / "workers" / N / "thread").read_text() == "thr-1"
    assert (w.home / "harness" / "workers" / "by-thread" / "thr-1").read_text().strip() == N
    assert not w.cache().exists()


def test_resume_uses_binding(w: World) -> None:
    w.entry()
    w.set_show(TOP % TITLE)
    assert w.run("--resume", "abc").returncode == 0
    first = w.claude_argv()
    assert len(w.t3_calls()) == 1
    w.set_show(None)
    assert w.run("--resume", "abc").returncode == 0
    assert w.claude_argv() == first and len(w.t3_calls()) == 1


def test_retired_refuses(w: World) -> None:
    w.entry()
    w.set_show(TOP % TITLE)
    assert w.run().returncode == 0
    reg.retire(N)
    r = w.run("--resume", "abc")
    assert r.returncode == 1 and "retired" in r.stderr and N in r.stderr and w.claude_argv() is None


def test_refuses_foreign_bound(w: World) -> None:
    w.entry()
    assert reg.bind(N, "thr-2")
    w.set_show(TOP % TITLE)
    r = w.run("--print")
    assert r.returncode == 1 and w.claude_argv() is None
    assert len(r.stderr.strip().splitlines()) == 1 and r.stderr.startswith("t3-claude-launch: ")
    assert reg.thread_of(N) == "thr-2"


def test_refuses_unknown_flag_or_env(w: World) -> None:
    d = w.entry()
    w.set_show(TOP % TITLE)
    (d / "argv").write_bytes(b"--agent\0superlite:writer\0--dangerously-skip-permissions\0")
    r = w.run("--print")
    assert r.returncode == 1 and "--dangerously-skip-permissions" in r.stderr and w.claude_argv() is None
    assert len(r.stderr.strip().splitlines()) == 1
    (d / "argv").write_bytes(b"--agent\0superlite:writer\0")
    (d / "env").write_bytes(b"SUPERLITE_FLEET_WORKER=W1\0EVIL=1\0")
    r = w.run("--print")
    assert r.returncode == 1 and "EVIL" in r.stderr and w.claude_argv() is None
    assert not (d / "thread").exists()


def test_flag_value_is_not_a_flag(w: World) -> None:
    w.entry(argv=["--agent", "--weird", "--add-dir", "--x"])
    w.set_show(TOP % TITLE)
    r = w.run("--print")
    assert r.returncode == 0, r.stderr
    assert w.claude_argv() == ["--print", "--agent", "--weird", "--add-dir", "--x"]


def test_permission_flags(w: World) -> None:
    t3 = ["--permission-mode=bypassPermissions", "--allow-dangerously-skip-permissions", "--print"]
    w.entry(argv=["--agent", "superlite:implementer", "--disallowedTools", "AskUserQuestion"])
    w.set_show(TOP % TITLE)
    assert w.run(*t3).returncode == 0
    assert w.claude_argv() == ["--print", "--agent", "superlite:implementer", "--disallowedTools", "AskUserQuestion"]
    # the two-word form goes too
    shutil.rmtree(w.home / "harness")
    w.entry(argv=["--agent", "superlite:implementer"])
    assert w.run("--permission-mode", "bypassPermissions", "--print").returncode == 0
    assert w.claude_argv() == ["--print", "--agent", "superlite:implementer"]
    # a role with its own mode keeps T3's flags and appends its own after them
    shutil.rmtree(w.home / "harness")
    w.entry()
    assert w.run(*t3).returncode == 0
    assert w.claude_argv() == [*t3, "--agent", "superlite:writer", "--permission-mode", "default"]


def test_missing_entry_refuses(w: World) -> None:
    w.set_show(TOP % TITLE)
    r = w.run("--print")
    assert r.returncode == 1 and w.claude_argv() is None and len(r.stderr.strip().splitlines()) == 1


def _list(name: str) -> set[str]:
    text = LAUNCH.read_text()
    block = text.split("# allowlist:begin")[1].split("# allowlist:end")[0]
    m = re.search(name + r"=\(([^)]*)\)", block)
    assert m, name
    return set(re.sub(r"#[^\n]*", "", m.group(1)).split())


def test_allowlists_match_python() -> None:
    assert _list("SL_ARGV_FLAGS") == set(reg.ARGV_FLAGS)
    assert _list("SL_ENV_KEYS") == set(reg.ENV_KEYS)


def _check(w: World, **env: str) -> subprocess.CompletedProcess[str]:
    e = {k: v for k, v in os.environ.items() if k not in SCRUB + GIT_VARS}
    e.update(HOME=str(w.tmp / "home"), SUPERLITE_HOME=str(w.home), PATH=f"{w.bin}:{e['PATH']}",
             CLAUDE_CODE_ENTRYPOINT="t3-code", T3CODE_THREAD_ID="thr-1", **env)
    return subprocess.run([BASH, "-c", f". '{STATE}'; superlite_harness_check; printf %s \"$SL_HARNESS\""],
                          capture_output=True, text=True, env=e, timeout=30)


def test_harness_check_unchanged(w: World) -> None:
    w.set_show(TOP % "Fix bug")
    r = _check(w, SUPERLITE_T3_BIN=str(w.t3))
    assert r.stdout == "t3" and w.cache().read_text() == "t3\n"
    w.cache().unlink()
    w.set_show(CHILD)
    r = _check(w, SUPERLITE_T3_BIN=str(w.t3))
    assert r.stdout == "t3-child" and w.cache().read_text() == "t3-child\n"
    # SUPERLITE_T3_BIN wins over T3CODE_CLI_PATH
    w.cache().unlink()
    w.t3log.unlink()
    r = _check(w, SUPERLITE_T3_BIN=str(w.t3), T3CODE_CLI_PATH=str(w.bin / "nope"))
    assert r.stdout == "t3-child" and len(w.t3_calls()) == 1
    # T3CODE_CLI_PATH alone still works
    w.cache().unlink()
    r = _check(w, T3CODE_CLI_PATH=str(w.t3))
    assert r.stdout == "t3-child"


def test_probe_writes_nothing(w: World) -> None:
    w.set_show(TOP % "Fix bug")
    e = {k: v for k, v in os.environ.items() if k not in SCRUB + GIT_VARS}
    e.update(HOME=str(w.tmp / "home"), SUPERLITE_HOME=str(w.home), SUPERLITE_T3_BIN=str(w.t3), T3CODE_THREAD_ID="thr-1")
    r = subprocess.run([BASH, "-c", f". '{STATE}'; superlite_t3_probe; printf '%s|%s' \"$SL_T3_WORD\" \"$SL_T3_TITLE\""],
                       capture_output=True, text=True, env=e, timeout=30)
    assert r.stdout == "t3|Fix bug" and not (w.home / "harness").exists()


def test_long_thread_id_still_binds(w: World) -> None:
    tid = "t" * 300
    w.entry()
    w.set_show(TOP % TITLE)
    r = w.run("--print", thread=tid)
    assert r.returncode == 0, r.stderr
    assert w.claude_argv() == ["--print", "--agent", "superlite:writer", "--permission-mode", "default"]
