# How the rules are enforced

Instructions drift. Scripts and hooks do not. These gates run on every build:

| Gate | What it enforces | How |
|---|---|---|
| **The coordinator cannot write code** | Every change goes to a fix-only or implementer agent, by tier; the block message says which | `block-coordinator-edits` hook |
| **No unsafe kills** | No `pkill` or `taskkill /IM`; only PIDs the run started | `block-unsafe-kill` hook |
| **The researcher stays read-only** | The in-process researcher's Bash runs only the read-only allowlist (git log, show, diff and the like, also behind `-C <dir>`, `-c core.quotepath=off` or `--no-pager`, ls, cd, xcrun simctl list); anything else is refused. Since #1538 it also allows read-only gh, `gh api` GET, grep and find, WebSearch and WebFetch, and Write or Edit of the one file its brief's `Output:` line names; NotebookEdit and any other write stay refused (#1252) | `researcher-bash` hook |
| **Tests never block the coordinator** | A raw `pytest`, `npm test`, `go test` and so on is rewritten into a background `sl run_tests` | `rewrite-test-runs` hook |
| **A plan must lint before work starts** | Stable tasks dispatch at once; others wait with a reason. Size band, frozen interfaces, and chain rulings that must carry the id lint printed | `lint --stable` |
| **A refactor keeps its pin** | A plan with `**Pin:**`: every task that changes source depends on the pin task, and the review packet lists each pin file as unchanged, changed after the pin, ruled or missing; a change without a `Ruling: pin <file> - <why>` line is a final-review finding | lint `PIN:`, packet section 0d |
| **Same plan, same agents** | Task features pick the agent tier from `routing.json`; Haiku only for mechanical tasks off the critical path, never for fixes | `routing.py` |
| **Agents stay in their tier** | A task goes only to an idle agent of its own tier; nothing queues behind a busy one | `dispatch` |
| **Cost caps are enforced** | Warns at 70% of the cap; over the cap it pauses the run (`dispatch`, `fleet spawn` exit 3); `budget extend` once for an AI orchestrator, `budget raise` by the user | `sl budget` |
| **Every run is measured** | Each agent's tokens, cost and time are captured automatically and feed the next run's predictions | capture hooks, `~/.superlite/history.jsonl` |
| **No agent spawns agents** | Subagents get explicit tool lists with no `Agent` | agent definitions |

---
