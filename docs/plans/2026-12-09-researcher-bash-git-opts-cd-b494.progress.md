- start afca6d2f9f60342e5bfba453b07248f107f823a2
- unblocked: dispatched T1 at 10:44:40; waiting on fixes: none
- tests fast passed=0 failed=1 skipped=0 seconds=0.0
- tests fast passed=0 failed=1 skipped=0 seconds=0.0
- commit T1 15e4829107 rule tuples and judge
- commit T2 585441b643 docs and agent text
- tests fast passed=157 failed=0 skipped=0 seconds=1.7
- tests full passed=19978 failed=0 skipped=12 seconds=670.8
- tests fast passed=0 failed=1 skipped=0 seconds=0.0
- commit T1 ce7df48ac2 rule tuples and judge
- commit T2 f3f1b2f91a docs and agent text
- tests fast passed=4 failed=0 skipped=0 seconds=23.9
- tests full passed=19980 failed=0 skipped=12 seconds=491.8
- final review round 1: APPROVED (sol: 4 findings, all rejected with reasons)
Ruling: [scope] #1637: `-c` passes only as `-c core.quotepath=off`, and `--git-dir`, `--work-tree` and `git apply --check` behind an option stay refused: any other `-c` pair can run a program (core.fsmonitor), and each extra option would add 20 allow rules that Claude Code flags with a startup warning row; `-C <dir>` reaches the same reads - see notes.md - a later batch reopens it
Ruling: [scope] #1638: `Bash(cd *)` is on RESEARCH_BASH, but Claude Code 2.1.340's own cd-with-git check still refuses `cd <dir> && git ...` into another folder for a fleet research worker under dontAsk (measured); agents/researcher.md points workers to `git -C <dir>` - see notes.md - a later batch reopens it
Ruling: ship git -C and cd for the researcher; -C one word in hook and fleet flags; supersedes B492's ruling (Max, 2026-12-09, answer-1.json)
- tests fast passed=5 failed=0 skipped=0 seconds=31.6
- tests full passed=20152 failed=0 skipped=13 seconds=165.1
- tests fast passed=107 failed=1 skipped=0 seconds=0.8
- tests fast passed=0 failed=1 skipped=0 seconds=0.0
- tests fast passed=24 failed=0 skipped=0 seconds=2.9
- commit T2 6c48257b43 docs and agent text
- commit T1 f4e79e6c7c rule tuples and judge
- final review round 2: CHANGES_REQUESTED (2 wording findings, fixed by F-T1-3 and F-T2-1)
Ruling: evals red on debug-flow and research-delegation (cases B494 does not touch); main stamps the evals layer (main's ruling, answer-2.json)
- tests fast passed=5 failed=0 skipped=0 seconds=42.0
- tests full passed=20197 failed=0 skipped=13 seconds=198.1
