"""The scaffolding behind the shared fixtures of tests/conftest.py: a throwaway git repository and the `sl` runner."""

import os
from pathlib import Path
import subprocess

from helpers import SCRIPTS
from helpers.hooks import BASH

_IDENTITY = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t",
             "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}


class GitRepo:
    """A repository on branch `main` with one empty commit; the host's git config and git variables stay out."""

    def __init__(self, path: Path) -> None:
        self.path = path
        path.mkdir(parents=True, exist_ok=True)
        self.git("init", "-q", "-b", "main")
        self.git("commit", "-q", "--allow-empty", "-m", "init")

    def git(self, *args: object) -> str:
        env = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, **_IDENTITY}
        done = subprocess.run(["git", *map(str, args)], cwd=self.path, env=env, capture_output=True, text=True, encoding="utf-8")
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()

    def write(self, rel: str, text: str) -> Path:
        file = self.path / rel
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")
        return file

    def commit(self, message: str, files: dict[str, str] | None = None) -> str:
        """Write `files`, stage everything, commit, and return the new sha."""
        for rel, text in (files or {}).items():
            self.write(rel, text)
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")


def run_sl(*args: object, cwd: Path, env: dict[str, str], input: str | None = None, timeout: float = 120) -> subprocess.CompletedProcess:
    """`bash sl <args>` with exactly `env`."""
    return subprocess.run([BASH, str(SCRIPTS / "sl"), *map(str, args)], cwd=cwd, env=env, input=input, capture_output=True,
                          text=True, encoding="utf-8", timeout=timeout)
