#!/usr/bin/env bash
set -euo pipefail
mkdir -p src/tasks tests
cat > pyproject.toml <<'TOML'
[project]
name = "tasks"
version = "0.4.0"

[tool.pytest.ini_options]
pythonpath = ["src"]
TOML
touch src/tasks/__init__.py
cat > src/tasks/store.py <<'PY'
import json


def load(path):
    with open(path) as f:
        return json.load(f)


def save(path, items):
    with open(path, "w") as f:
        json.dump(items, f)
PY
for name in add list done remove show export; do
cat > "src/tasks/cmd_${name}.py" <<PY
from tasks import store

PATH = "tasks.json"


def register(sub):
    sub.add_parser("${name}")


def run(args):
    items = store.load(PATH)
    for item in items:
        print(item["id"], item["title"], "${name}")
PY
done
cat > src/tasks/cli.py <<'PY'
import argparse

from tasks import cmd_add, cmd_done, cmd_export, cmd_list, cmd_remove, cmd_show

MODULES = {
    "add": cmd_add,
    "list": cmd_list,
    "done": cmd_done,
    "remove": cmd_remove,
    "show": cmd_show,
    "export": cmd_export,
}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="tasks")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for module in MODULES.values():
        module.register(sub)
    args = parser.parse_args(argv)
    MODULES[args.cmd].run(args)


if __name__ == "__main__":
    main()
PY
cat > tests/test_store.py <<'PY'
from tasks import store


def test_round_trip(tmp_path):
    path = tmp_path / "t.json"
    store.save(path, [{"id": 1, "title": "a"}])
    assert store.load(path) == [{"id": 1, "title": "a"}]
PY
cat > tasks.json <<'JSON'
[{"id": 1, "title": "write docs"}, {"id": 2, "title": "fix bug"}]
JSON
