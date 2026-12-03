"""Shared building blocks for probe modules.

A probe module defines ``CATEGORY`` (str) and ``PROBES`` (list of dicts built with ``P``).

``P(name, entry, make, sizes=(None,), expect=None, check=None, regress=True)``
  entry   "call" | "run" | "request" | "raw"
  make    ``make(size, ctx) -> input`` where the input is
            call    -> str
            run     -> (args, stdin)
            request -> (method, path, body)
            raw     -> bytes (a raw HTTP request, server only)
          or a ``Seq`` of such inputs, run in order (state probes).
  sizes   stepped sizes, tried in order; the probe stops at the first failure.
  expect  {"status": [...]} the only acceptable statuses (request/raw).
  check   ``check(results, ctx) -> None | str``; a string means "inconsistent".
  regress False when the input depends on files made under ``ctx.tmp``.

``ctx`` carries ``adapter``, ``tmp`` (a private temp dir), ``good_input``,
``good_args``, ``good_stdin`` and ``good_path`` (the adapter's GOOD_* values).
Raise ``Skip`` from ``make`` when the probe cannot apply on this machine.
"""
# Complexity notation:
#   s = number of size steps passed to P (at most 3)
from __future__ import annotations  # O(1)
from typing import TYPE_CHECKING, Any  # O(1)

if TYPE_CHECKING:  # O(1)
    from collections.abc import Callable, Sequence  # O(1)


class Seq(list[object]):  # O(1)
    """An ordered list of inputs for one entry kind."""  # O(1)


class Skip(Exception):  # O(1)
    pass  # O(1)


DEEP = (100, 2000, 10000)  # O(1)


def P(name: str, entry: str, make: Callable[..., object], sizes: Sequence[int | None] = (None,), expect: dict[str, Any] | None = None, check: Callable[..., str | None] | None = None, regress: bool = True) -> dict[str, Any]:  # O(s)
    return {"name": name, "entry": entry, "make": make, "sizes": list(sizes),  # O(s)
            "expect": expect, "check": check, "regress": regress}  # O(1)
