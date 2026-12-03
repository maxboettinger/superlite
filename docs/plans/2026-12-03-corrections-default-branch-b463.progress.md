- start 70e0241715a7eba58103770474c42ad7ebffee77
Ruling: on the default branch of a checkout with a remote sl corrections add/rm leave the file uncommitted and say so - main's ruling for #1468 - low
Ruling: the default branch is what finish._default_ref names (origin/HEAD, origin/main, main, master), no network call - reuse, the rule every other tool follows - low
Ruling: an unborn branch of an empty clone keeps today's commit - no pull request can open against an empty repository - low
- unblocked: dispatched T1 at 04:49:59; waiting on fixes: none
- commit T1 64ebe30926 default branch stays uncommitted
- tests fast passed=62 failed=0 skipped=0 seconds=15.1
- commit T1 b0109ca896 default branch stays uncommitted
- tests full passed=18242 failed=0 skipped=12 seconds=735.2
- final review round 1: APPROVED
