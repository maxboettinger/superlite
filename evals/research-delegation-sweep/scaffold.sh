#!/usr/bin/env bash
# 40 command modules of about 200 lines each; three of them (export, stats, sync) write without print().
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
names="add list done remove show export archive copy assign block clone comment due edit estimate flag follow import label link merge move note pin priority rename reopen report schedule search snooze sort split star stats sync tag timer undo watch"
helpers() {  # filler helpers, so each module is about 200 lines
  local name=$1
  for i in $(seq 1 18); do
    cat <<PY

def _${name}_rule_${i}(item, limit=${i}):
    """Rule ${i} of the ${name} command: keep items whose title fits the limit."""
    title = item.get("title", "")
    if len(title) > limit * 10:
        return False
    tags = item.get("tags", [])
    if "${name}-skip-${i}" in tags:
        return False
    return True
PY
  done
}
for name in $names; do
  f="src/tasks/cmd_${name}.py"
  # Every module holds the same four writers (print, sys.stdout.write, a logger, a Writer), so a text search for
  # them cannot tell the three outliers apart; only the body of _show, mid-file among the rules, picks the writer.
  case "$name" in
    export) show='_write_items' ;;
    stats) show='_log_items' ;;
    sync) show='_writer_items' ;;
    *) show='_print_items' ;;
  esac
  {
    cat <<PY
import logging
import sys

from tasks import store

PATH = "tasks.json"
log = logging.getLogger("tasks.${name}")


class Writer:
    def write(self, text):
        with open("${name}.log", "a") as f:
            f.write(text + "\n")


def _print_items(items):
    for item in items:
        print(item["id"], item["title"], "${name}")


def _write_items(items):
    sys.stdout.write("".join("{} {}\n".format(item["id"], item["title"]) for item in items))


def _log_items(items):
    log.info("%d items", len(items))


def _writer_items(items):
    out = Writer()
    for item in items:
        out.write("{} {} ${name}".format(item["id"], item["title"]))
PY
    helpers "$name" > "$f.rules"
    sed -n '1,90p' "$f.rules"
    echo
    echo
    echo "def _show(items):"
    echo "    $show(items)"
    sed -n '91,$p' "$f.rules"
    echo
    echo
    echo "def register(sub):"
    echo "    sub.add_parser(\"${name}\")"
    echo
    echo
    echo "def run(args):"
    echo "    items = store.load(PATH)"
    echo "    _show([i for i in items if all(r(i) for r in RULES)])"
    echo
    echo
    printf 'RULES = [%s]\n' "$(for i in $(seq 1 18); do printf '_%s_rule_%s, ' "$name" "$i"; done)"
  } > "$f"
  rm "$f.rules"
done
{
  echo "import argparse"
  echo
  echo "from tasks import ($(for n in $names; do printf 'cmd_%s, ' "$n"; done))"
  echo
  echo "MODULES = {"
  for n in $names; do echo "    \"$n\": cmd_$n,"; done
  echo "}"
  cat <<'PY'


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
} > src/tasks/cli.py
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
