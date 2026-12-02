- start be65187fd36f37b5652ab22399b969e91fd946a8
- unblocked: dispatched T1 at 18:06:38; waiting on fixes: none
- tests fast passed=2 failed=17 skipped=0 seconds=5.3
- tests fast passed=19 failed=0 skipped=0 seconds=4.9
- tests fast passed=133 failed=0 skipped=0 seconds=38.2
- commit T1 c156eb974b remote env prefix
- tests fast passed=20 failed=6 skipped=0 seconds=6.1
- tests fast passed=140 failed=0 skipped=0 seconds=33.1
Ruling: the --env prefix is added after the {junit} and .superlite/ path rewriting (package review), not right after remote_junit as planned - a value must never be path-rewritten - cost if wrong: none, the rewritten command is the same otherwise
Ruling: a one-word remote command that expands $K for an --env key K gets export K=V; (package review) - a K=V prefix is set after the word's own $K expands - cost if wrong: a longer prefix
- commit T1 1e5963134a remote env prefix
- tests full passed=17383 failed=6 skipped=12 seconds=454.0
- tests fast passed=26 failed=0 skipped=0 seconds=4.1
- commit T1 64a253abfe remote env prefix
- F-T1-1 FIXED: tests drop the conftest disk floor; remote red 6 failed -> 26 passed
- tests full passed=17389 failed=0 skipped=12 seconds=386.7
- Ruling: finding bd7dd549a7 skills/subagent-driven-development/scripts/run_tests.py:2324 dismissed - no defect: maxapp remote takes no --opt=value form (max-core tools/maxapp-remote:153 'unknown option', exit 2), so --timeout=40 fails in maxapp itself; refusing --env there names the one-quoted-word form
Ruling: FR1's --timeout=40 finding dismissed - maxapp remote rejects every --opt=value form itself (maxapp-remote: unknown option, exit 2) - cost if wrong: an --env run with a glued option exits 2 instead of running
Ruling: [scope] adjacent fix: a full run with --env takes no maxapp test stamp hit, and --base-skips passes --env to its base run (locally, and as the maxapp remote prefix); both returned a result the variable never reached (lead's ruling, #1405).
