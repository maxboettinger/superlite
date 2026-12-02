- start c7701e482eeac25667b0d4656bfb72ab12d4c593
- unblocked: dispatched T1 at 21:29:52; waiting on fixes: none
- tests fast passed=1 failed=6 skipped=0 seconds=0.9
- tests fast passed=149 failed=0 skipped=0 seconds=10.4
- commit T1 9fc04b9135 decorated function location
Ruling: where() returns (None, 0) on an __wrapped__ cycle instead of reading the wrapper itself - getsourcelines unwraps too and raises the same ValueError, so the wrapper fallback could only give the wrong file - cost if wrong: a cyclic wrapper gets locate's file and line 1
- tests fast passed=149 failed=0 skipped=0 seconds=13.0
- tests full passed=17898 failed=0 skipped=12 seconds=452.1
