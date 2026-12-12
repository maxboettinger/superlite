#!/usr/bin/env bash
# evals.sh - run the eval suite against the plugin in this repo.
# Usage: scripts/evals.sh [claude plugin eval args, e.g. --case brainstorm-first --runs 1]
# A red run reruns, once, each failing case whose with-plugin runs disagreed.
set -euo pipefail
cd "$(dirname "$0")/.."
export SUPERLITE_FEEDBACK_FILING=off  # an eval agent never files on the public default repo
if [ "$(git rev-parse --is-inside-work-tree 2>/dev/null)" != true ]; then
  echo "evals: $PWD is not a git checkout; evals.sh runs on a copy of the files git lists" >&2
  exit 2
fi
mkdir -p evals/results
# The CLI counts ignored folders toward its 20000-entry limit and runs case folders it finds in them, so it runs on a copy.
copy=$(mktemp -d)
trap 'rm -rf "$copy"' EXIT
git ls-files -z --cached --others --exclude-standard -- . ':(exclude).superlite' | {
  while IFS= read -r -d '' f; do
    if [ -f "$f" ] || [ -L "$f" ]; then printf '%s\0' "$f"; fi
  done
} | tar --null -T - -cf - | tar -xpf - -C "$copy"
stamp=$(date -u +%Y-%m-%dT%H-%M-%SZ)-$$
run() {
  local out=$1
  shift
  if ! python3 -I src/superlite/core/claude_auth.py; then
    set -- --max-cost-usd 5 "$@"
  fi
  claude plugin eval "$copy" --trust-plugin --no-publish --scaffold --judge-model haiku \
    --keep-temp --output-dir "$out" \
    --allow-tools "Bash(pytest:*)" "Bash(python3:*)" Edit Write "$@"
}
keep() {  # keep RESULT_JSON OUT: copy failed with-plugin traces, remove kept folders; never changes the exit code
  python3 scripts/evals_traces.py "$1" "$2/traces" || echo "evals: keeping traces failed for $1" >&2
}
out="$PWD/evals/results/$stamp"
rm -f evals/results/last.json
rc=0
run "$out" --json evals/results/last.json "$@" || rc=$?
keep evals/results/last.json "$out"
[ "$rc" -eq 1 ] || exit "$rc"
cases=$(python3 scripts/evals_retry.py evals/results/last.json) || exit 1
red=""
for c in $cases; do
  echo "evals: retry once: $c (its runs disagreed)" >&2
  rrc=0
  rm -f "evals/results/retry-$c.json"
  run "$out-retry-$c" "$@" --case "$c" --json "evals/results/retry-$c.json" || rrc=$?
  keep "evals/results/retry-$c.json" "$out-retry-$c"
  [ "$rrc" -eq 0 ] && continue
  [ "$rrc" -eq 1 ] || exit 1
  red="$red $c"
done
if [ -n "$red" ]; then
  echo "evals: still red after one retry:$red" >&2
  exit 1
fi
echo "evals: green after one retry of: $(echo $cases)" >&2
