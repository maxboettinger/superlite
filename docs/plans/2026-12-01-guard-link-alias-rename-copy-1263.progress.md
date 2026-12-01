- start 57c0600f73fca5e0c5ab6883587204ce87e4b751
- unblocked: dispatched T1 at 01:13:41; waiting on fixes: none
- tests fast passed=146 failed=28 skipped=0 seconds=0.7
- tests fast passed=174 failed=0 skipped=0 seconds=0.5
- tests fast passed=567 failed=0 skipped=0 seconds=2.8
- commit T1 8d83982539 module aliases and pax are read
- unblocked: dispatched T2 at 01:16:04; waiting on fixes: none
- tests fast passed=224 failed=30 skipped=0 seconds=0.7
- tests fast passed=254 failed=0 skipped=0 seconds=0.7
- tests fast passed=822 failed=0 skipped=0 seconds=30.3
- tests fast passed=74 failed=2 skipped=0 seconds=4.0
- tests fast passed=2675 failed=0 skipped=0 seconds=113.2
- commit T2 f608177a64 moved and copied code links keep their alias
- tests fast passed=995 failed=0 skipped=0 seconds=32.7
- commit T2 461ae27f3f moved and copied code links keep their alias
- tests full passed=15877 failed=0 skipped=12 seconds=340.1
- tests fast passed=82 failed=2 skipped=0 seconds=0.8
- tests fast passed=264 failed=0 skipped=0 seconds=1.5
- commit T2 5517e7ccee moved and copied code links keep their alias
- tests full passed=15879 failed=0 skipped=12 seconds=355.6
Ruling: [scope] adjacent fix: every Python `import M as X` reads `X.` as `M.` (not only os) - shutil/subprocess aliases hid deletes the same way - a false block if an alias name is reused as a plain variable
Ruling: [scope] adjacent fix: a Python rename/move names its literal source as a target like mv - the mechanism that judges a rename of a shell-made link at its source - a block on moving a project file out by Python
Ruling: [scope] cross-segment Python link-keeping copies are a follow-up - needs guard_judge.py (B390) - such a copy of a shell-made link stays unaliased until then
