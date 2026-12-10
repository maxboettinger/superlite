- start aec92a8de56eab42f5316a071c61eb626562b3e2
- unblocked: dispatched T1 at 12:30:49; waiting on fixes: none
- tests fast passed=77 failed=13 skipped=1 seconds=10.6
- tests fast passed=90 failed=0 skipped=1 seconds=9.4
- tests fast passed=1338 failed=4 skipped=1 seconds=237.8
- tests fast passed=1340 failed=2 skipped=1 seconds=280.2
- tests fast passed=23 failed=1 skipped=0 seconds=56.1
Ruling: parse_sig returns None for an item whose leading backticked span is followed by `,`, `and`, `&`, `+` or `/` and another backticked span (a list of names such as `Foo.bar()` and `Baz: View`), so planned_items' name branch reads each name as before; every other note is cut as parse_signature cuts it - test_pt_review_noise_batch.py::test_planned_items_one_per_name pins the list behaviour - cost if wrong: a list item written with another connector reads only its first name (superseded)
- tests fast passed=116 failed=4 skipped=1 seconds=10.5
- tests fast passed=120 failed=0 skipped=1 seconds=10.6
- commit T1 b151bf9b4e parse_sig cuts Produces notes
- tests fast passed=93 failed=0 skipped=1 seconds=10.5
- tests full passed=23036 failed=2 skipped=14 seconds=2013.3
- tests fast passed=35 failed=2 skipped=0 seconds=43.1
- tests fast passed=99 failed=0 skipped=1 seconds=9.6
- commit T1 f465594458 parse_sig cuts Produces notes
- tests fast passed=126 failed=0 skipped=1 seconds=9.8
Ruling: parse_sig returns None for an item whose leading backticked span or unticked call `name(args)` is followed by `,`, `and`, `or`, `&`, `+` or `/` and another backticked span, so planned_items' name branch reads each name as at base - sol review-1-sol-1 showed `or` and an unticked leading call regressed - cost if wrong: a list with another connector reads only its first name
- final review round 1: CHANGES_REQUESTED (FR1: 2 machine-only red tests outside the batch, sent to main; sol: 1 fixed as F-T1-1, 3 rejected)
- final review round 2: APPROVED
