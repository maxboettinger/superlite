"""Shared pytest options for the whole suite: `--shard K/N` splits the collected tests over N machines (CI runs 4 shards)."""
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
    # every item the hook receives, before the filter: tests/scripts/test_guard_parity.py counts these files as collected
    config._superlite_shard_paths = {Path(str(item.path)).resolve() for item in items}
    kept = [item for item in items if zlib.crc32(item.nodeid.encode()) % n == k - 1]
    dropped = [item for item in items if zlib.crc32(item.nodeid.encode()) % n != k - 1]
    if dropped:
        config.hook.pytest_deselected(items=dropped)
    items[:] = kept
