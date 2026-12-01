- start 57c0600f73fca5e0c5ab6883587204ce87e4b751
- unblocked: dispatched T1 at 01:11:23; waiting on fixes: none
- tests fast passed=7 failed=13 skipped=0 seconds=0.6
- tests fast passed=18 failed=2 skipped=0 seconds=0.3
- tests fast passed=19 failed=1 skipped=0 seconds=0.3
- tests fast passed=5540 failed=1 skipped=1 seconds=286.5
Ruling: T1 `?` test uses a plain variable in the f-string (the argv form makes guard_tools read a bare `?`) - the case must reach the `?` branch - cost if wrong: the `?` branch loses its pin.
Ruling: link sources keep `..` uniformly; a source ending in `..` may block at the ln itself (fail-closed); the alias and escape tests use `../sub` and `../a.py` sources so each runs red - cost if wrong: one test form changed.
Ruling: _alias_record takes the single folder reading only when the kernel and the lexical view both say folder (old OR new) - cost if wrong: one extra alias key.
- tests fast passed=20 failed=1 skipped=0 seconds=0.3
- tests fast passed=7 failed=14 skipped=0 seconds=0.3
- tests fast passed=21 failed=0 skipped=0 seconds=0.5
- tests fast passed=5542 failed=0 skipped=1 seconds=312.5
- commit T1 5a77b4c3ee guard follows links before dotdot
- tests fast passed=23 failed=8 skipped=0 seconds=5.1
- tests fast passed=22 failed=9 skipped=0 seconds=1.4
- tests fast passed=26 failed=4 skipped=0 seconds=0.9
- tests fast passed=30 failed=0 skipped=0 seconds=0.9
- tests fast passed=31 failed=0 skipped=0 seconds=1.1
- tests fast passed=30 failed=1 skipped=0 seconds=1.0
- tests fast passed=5551 failed=1 skipped=1 seconds=278.5
- tests fast passed=5552 failed=0 skipped=1 seconds=282.7
- commit T1 ba143c2c67 guard follows links before dotdot
- tests full passed=15827 failed=0 skipped=12 seconds=391.0
Ruling: [scope] adjacent fix: the same lexical `..` fold sat in guard_judge's lone-dot-glob check, ln's outside-destination list, _link_escape's source, _alias_record/_alias_set, _copy_alias, _link_copy and _check's written-path record; all now judge the kernel's place too - same defect, same file, no new decision - cost if wrong: extra blocks on writes through links after `..`.
Ruling: package review (lead accepted): a verdict carries the other places' verdicts (`also`) and housekeeping must pass each, since T1 let a git-ignored kernel place stand for a blocked lexical place; a kernel-place alias key that already names another link becomes unknown - cost if wrong: extra blocks.
