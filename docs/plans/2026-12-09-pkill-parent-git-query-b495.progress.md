- start 790f8a3f81b44bf5d0f9a322ef3dbb1b351dd8a1
- tests fast passed=0 failed=2 skipped=0 seconds=0.6
- tests fast passed=34 failed=31 skipped=0 seconds=1.4
- tests fast passed=63 failed=2 skipped=0 seconds=1.2
- tests fast passed=256 failed=0 skipped=0 seconds=13.9
- tests fast passed=48 failed=2 skipped=0 seconds=1.1
- tests fast passed=258 failed=0 skipped=0 seconds=14.5
Ruling: plan pass fixes go to W1 inside T1 before its commit (T1 not committed yet), not to a follow-up task - one worker holds the context - cost if wrong: none, the final review sees the whole diff.
Ruling: globs, brace lists and IFS changes are not judged for pkill -P $$ - the lexer drops quotes and pkill patterns are regexes - cost if wrong: a file named like an option in the cwd could widen a pkill (adversarial only).
- tests fast passed=79 failed=7 skipped=0 seconds=1.6
- tests fast passed=277 failed=0 skipped=0 seconds=14.0
- commit T1 d1cca07063 pkill parent and git query options
- tests fast passed=86 failed=0 skipped=0 seconds=1.4
- tests fast passed=5 failed=0 skipped=0 seconds=34.4
- tests full passed=20285 failed=0 skipped=13 seconds=225.0
- final review round 1: APPROVED
