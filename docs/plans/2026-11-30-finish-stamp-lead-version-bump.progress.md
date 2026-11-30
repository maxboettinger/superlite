- start 0b115de6bdd9bdc959a28a182929dcd642b0dbce
- unblocked: dispatched T1 T2 at 22:11:48; waiting on fixes: none
Ruling: accept predicted 12 min - T1 is one finish.py change and its tests, nothing to split - cost: one minute
- tests fast passed=14 failed=2 skipped=0 seconds=1.5
- tests fast passed=33 failed=0 skipped=0 seconds=0.6
- tests fast passed=12 failed=11 skipped=0 seconds=5.4
- tests fast passed=22 failed=1 skipped=0 seconds=6.3
- tests fast passed=23 failed=0 skipped=0 seconds=6.5
- tests fast passed=182 failed=0 skipped=0 seconds=20.3
- commit T1 cba9bbf58d finish stamp line on every path
- commit T2 83572092cf lead brief texts
- tests fast passed=26 failed=0 skipped=0 seconds=7.0
- tests fast passed=1740 failed=0 skipped=0 seconds=104.9
Ruling: with a ship gate and no archive commit (unchanged, nothing archived) finish names the gate run 'unless they already ran green on it' instead of stamp: none, since finish cannot know whether HEAD has a stamp (package review W3) - cost if wrong: one extra maxapp test run
- tests fast passed=19 failed=4 skipped=0 seconds=6.6
- tests fast passed=23 failed=0 skipped=0 seconds=7.0
- commit T1 21bcb9b274 finish stamp line on every path
- tests full passed=15455 failed=0 skipped=12 seconds=367.2
