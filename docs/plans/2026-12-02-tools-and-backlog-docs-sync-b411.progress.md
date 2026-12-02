- start 776d8bbd645ca452b2c83c1f1c35ace462d451b1
- unblocked: dispatched T1 T2 at 00:54:56; waiting on fixes: none
- tests fast passed=0 failed=4 skipped=0 seconds=0.5
- tests fast passed=1 failed=2 skipped=0 seconds=0.3
- tests fast passed=45 failed=4 skipped=0 seconds=1.4
- tests fast passed=24 failed=1 skipped=0 seconds=1.1
- tests fast passed=49 failed=0 skipped=0 seconds=1.3
- tests fast passed=1869 failed=2 skipped=0 seconds=91.6
Ruling: E5 starts with a capital `Exit 3` instead of `exit 3`, and test_docs_b411_backlog.py pins `Exit 3` - the rules_684 splitter starts a sentence only before a capital, so a lowercase start merged E5 into the pinned "`merge [--title T] ...` ... rerun." sentence - cost if wrong: one capital letter.
Ruling: [scope] T2 also edits tests/scripts/test_docs_b26.py: its B_DONE pin holds the whole backlog-main.md step-6 line, so it gains E6's two new sentences verbatim, nothing else - listed by no started batch; B195 and B202 updated this pin the same way - cost if wrong: one pinned constant.
- Ruling: T2 also commits tests/scripts/test_docs_b26.py - T2 updates the B_DONE pin with E6's two new sentences (the pin holds the whole step-6 line); no started batch lists the file
- tests fast passed=30 failed=0 skipped=0 seconds=3.2
- tests fast passed=1959 failed=0 skipped=4 seconds=208.0
- tests fast passed=1871 failed=0 skipped=0 seconds=86.2
- commit T1 27556e8b8c tools rows and pins
- commit T2 84024f8cc3 backlog rules and pins
- tests full passed=16748 failed=0 skipped=12 seconds=388.0
- tests fast passed=4 failed=0 skipped=0 seconds=22.0
