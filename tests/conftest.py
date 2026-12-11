"""Shared pytest options and fixtures for the whole suite: `--shard K/N` splits the collected tests over N machines (CI
runs the whole suite in one job with `-n auto`; tests/unit/test_repo_and_ci.py covers the option).

The fixtures at the end build the usual test scaffolding. They import `helpers` inside the function: no product module
loads at collection time, before the folder conftests have set their environment."""
import functools
import json
import os
import zlib
from pathlib import Path

import pytest

os.environ["SUPERLITE_SHIP_TOOL"] = "maxapp"  # the suite runs with a configured ship tool, never the real machine's
os.environ["SUPERLITE_FEEDBACK_FILING"] = "off"  # and never files on GitHub


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--shard", action="store", default=None, metavar="K/N",
                     help="run only shard K of N (1-based): a test stays when crc32(node id) % N == K - 1")


def parse_shard(spec: str) -> tuple[int, int]:
    try:
        k_text, n_text = spec.split("/")
        k, n = int(k_text), int(n_text)
    except ValueError:
        raise pytest.UsageError(f"--shard must look like K/N with 1 <= K <= N, got {spec!r}") from None
    if not 1 <= k <= n:
        raise pytest.UsageError(f"--shard must look like K/N with 1 <= K <= N, got {spec!r}")
    return k, n


def pytest_configure(config: pytest.Config) -> None:
    spec = config.getoption("--shard")
    if spec is not None:
        parse_shard(spec)


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    spec = config.getoption("--shard")
    if spec is None:
        return
    k, n = parse_shard(spec)
    # every item the hook receives, before the filter: a test reads which files were collected (test_repo_and_ci.py)
    config._superlite_shard_paths = {Path(str(item.path)).resolve() for item in items}
    kept = [item for item in items if zlib.crc32(item.nodeid.encode()) % n == k - 1]
    dropped = [item for item in items if zlib.crc32(item.nodeid.encode()) % n != k - 1]
    if dropped:
        config.hook.pytest_deselected(items=dropped)
    items[:] = kept


# --- shared fixtures ----------------------------------------------------------------------------------------------------
# A module that defines a fixture of the same name keeps its own.


@pytest.fixture
def state_dir(tmp_path: Path) -> Path:
    """An empty state folder, `tmp_path/proj/.superlite`: the state folder of the `git_repo` fixture's repository."""
    path = tmp_path / "proj" / ".superlite"
    path.mkdir(parents=True, exist_ok=True)
    return path


@pytest.fixture
def git_repo(tmp_path: Path):
    """A `helpers.common.GitRepo` in `tmp_path/proj`: `.path`, `.git()`, `.write()`, `.commit()`."""
    from helpers.common import GitRepo
    return GitRepo(tmp_path / "proj")


@pytest.fixture
def make_plan(tmp_path: Path):
    """`make_plan(tasks, edges=(), header="", name="plan.md")` writes a plan file in `tmp_path` and returns its path."""
    from helpers import make_plan as write_plan
    return functools.partial(write_plan, tmp_path)


@pytest.fixture
def fake_herdr(monkeypatch: pytest.MonkeyPatch):
    """The fleet tests' recording fake herdr client, patched in wherever the product holds the real one."""
    from helpers.fleet import FakeHerdr, patch_herdr
    fake = FakeHerdr()
    patch_herdr(monkeypatch, fake)
    return fake


@pytest.fixture
def run_sl(tmp_path: Path):
    """`run_sl(*args, cwd=None, env=None, input=None)` runs `bash sl`, by default in `tmp_path`, with a test home."""
    from helpers.common import run_sl as launch

    def run(*args: object, cwd: Path | None = None, env: dict[str, str] | None = None, input: str | None = None):
        full = {**os.environ, "SUPERLITE_HOME": str(tmp_path / "_sl_home"), **(env or {})}
        return launch(*args, cwd=cwd or tmp_path, env=full, input=input)

    return run


@pytest.fixture
def run_hook(tmp_path: Path):
    """`run_hook(name, payload, env=None, cwd=None)` runs one hook check; the host's SUPERLITE_* variables stay out."""
    from helpers.hooks import run_hook as launch

    def run(name: str, payload: dict | str, env: dict[str, str] | None = None, cwd: Path | None = None):
        stdin = payload if isinstance(payload, str) else json.dumps(payload)
        return launch(name, stdin, {"SUPERLITE_HOME": str(tmp_path / "_sl_home"), **(env or {})}, cwd or tmp_path)

    return run
