- start c99d3b4007a286cefcce5c639794e09d5f6f8edf
Ruling: accept predicted 27 min - one task, one module, nothing to split - a later finish
- unblocked: dispatched T1 at 14:58:52; waiting on fixes: none
- tests fast passed=30 failed=18 skipped=0 seconds=0.7
- tests fast passed=46 failed=2 skipped=0 seconds=0.5
- tests fast passed=48 failed=0 skipped=0 seconds=0.5
- tests fast passed=125 failed=0 skipped=0 seconds=8.6
- commit T1 0c54fdf6b5 mktemp values name a fresh temp folder
- tests fast passed=54 failed=26 skipped=0 seconds=0.8
- tests fast passed=73 failed=9 skipped=0 seconds=0.8
- tests fast passed=82 failed=0 skipped=0 seconds=0.8
- tests fast passed=82 failed=1 skipped=0 seconds=0.7
- tests fast passed=1076 failed=0 skipped=0 seconds=57.0
- tests fast passed=87 failed=3 skipped=0 seconds=1.3
- tests fast passed=89 failed=1 skipped=0 seconds=0.7
- tests fast passed=1082 failed=0 skipped=0 seconds=56.1
- tests fast passed=90 failed=1 skipped=0 seconds=0.7
- tests fast passed=1084 failed=0 skipped=0 seconds=58.1
- tests fast passed=92 failed=0 skipped=0 seconds=0.7
- tests fast passed=91 failed=1 skipped=0 seconds=2.3
- tests fast passed=1085 failed=0 skipped=0 seconds=59.8
Ruling: a PATH assignment met before a mktemp (or a PATH= / env PATH= prefix) keeps its value unknown, as SHADOWED does for other programs; a function, alias or hash -p for mktemp too - lead's ruling (package review) - cost if wrong: a false block on a script that exports PATH before its mktemp
Ruling: two mktemp sites (or one in a loop or function) share the `<root>/?` string: no heredoc text is recorded below it and no subfolder cd is sure; a file form, or GNU -t without XXX outside macOS, makes every cd into a mktemp value unsure - lead's ruling (package review) - cost if wrong: false blocks on scripts with several mktemp folders that run scripts written there
Ruling: the two pre-existing holes the review found (a write through a symlink made in a temp folder; a brace word that hides `..` below a literal temp variable) stay Follow-ups: they predate #1217 and change verdicts for literal temp paths - lead's ruling - cost if wrong: the holes stay until the follow-up
- commit T1 fe3535750b mktemp values name a fresh temp folder
- tests full passed=15072 failed=1 skipped=12 seconds=424.3
- tests fast passed=20 failed=0 skipped=0 seconds=34.8
Ruling: FR1's red test_probe_run.py::test_generated_server_adapter_regression_tests_run_against_the_adapter is flaky: the same tree's rerun of test_probe_run.py passed 20/20, and guard_judge is not on its path - lead's ruling - cost if wrong: the ship-time suite shows it again
- tests fast passed=92 failed=6 skipped=0 seconds=30.7
- tests fast passed=95 failed=3 skipped=0 seconds=30.7
- tests fast passed=97 failed=1 skipped=0 seconds=30.8
- tests fast passed=98 failed=0 skipped=0 seconds=0.8
- commit T1 d13d8d04ea mktemp values name a fresh temp folder
- tests fast passed=99 failed=0 skipped=0 seconds=0.9
- tests fast passed=99 failed=1 skipped=0 seconds=0.8
- tests fast passed=100 failed=0 skipped=0 seconds=1.5
- tests fast passed=100 failed=0 skipped=0 seconds=0.7
- commit T1 310c723901 mktemp values name a fresh temp folder
