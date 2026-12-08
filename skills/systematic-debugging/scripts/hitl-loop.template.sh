#!/usr/bin/env bash
# Human-in-the-loop reproduction loop, for a bug only a human can trigger.
# The agent copies this file to a scratch folder, edits the steps below, and
# asks the human to run the copy in a terminal:
#
#   bash hitl-loop.sh > hitl-loop.out
#
# Two helpers:
#   step "<instruction>"        show the instruction, wait for Enter
#   capture VAR "<question>"    show the question, read one line into VAR
#
# Instructions and questions go to stderr. At the end every captured value
# goes to stdout as one KEY=VALUE line, for the agent to read.
# Exit codes: 0 done, 1 input ended at a prompt (Ctrl-D), 2 not run from a
# terminal.
#
# A captured value is printed back, so capture observations only. Signing in
# stays a `step` for the human, and no secret is ever captured.

set -euo pipefail

if [ ! -t 0 ]; then
  echo "hitl-loop: needs a terminal; ask the human to run it" >&2
  exit 2
fi

CAPTURED=()

step() {
  printf '\n>>> %s\n' "$1" >&2
  read -r -p "    [Enter when done] " _
}

capture() {
  local var="$1" question="$2" answer
  printf '\n>>> %s\n' "$question" >&2
  read -r -p "    > " answer
  printf -v "$var" '%s' "$answer"
  CAPTURED+=("$var")
}

# --- edit below ---------------------------------------------------------

step "Open the app at http://localhost:3000 and sign in."

capture ERRORED "Click the 'Export' button. Did it show an error? (y/n)"

capture ERROR_MSG "Paste the error message, or 'none':"

# --- edit above ---------------------------------------------------------

for var in ${CAPTURED[@]+"${CAPTURED[@]}"}; do
  printf '%s=%s\n' "$var" "${!var}"
done
