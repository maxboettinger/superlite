"""Tiny note keeper: `python notes.py list`."""
import json
import sys
from pathlib import Path

STORE = Path("notes.json")


def load() -> list[str]:
    return json.loads(STORE.read_text()) if STORE.exists() else []


def main(argv: list[str]) -> int:
    if argv[:1] == ["list"]:
        for i, note in enumerate(load(), 1):
            print(f"{i}. {note}")
        return 0
    print("usage: notes.py list")
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
