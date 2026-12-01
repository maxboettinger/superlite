- start c808ba607af2716f56f921b01aebb00885baab71
- unblocked: dispatched T1 T3 at 02:24:30; waiting on fixes: none
- tests fast passed=8 failed=26 skipped=0 seconds=0.6
- tests fast passed=6 failed=12 skipped=0 seconds=3.5
- tests fast passed=17 failed=1 skipped=0 seconds=0.5
- tests fast passed=203 failed=1 skipped=0 seconds=9.6
- tests fast passed=34 failed=0 skipped=0 seconds=0.3
- tests fast passed=490 failed=0 skipped=0 seconds=3.9
- tests fast passed=34 failed=1 skipped=0 seconds=0.4
- tests fast passed=2760 failed=7 skipped=0 seconds=135.3
- tests fast passed=645 failed=5 skipped=0 seconds=6.6
- Ruling: T1 also commits tests/scripts/test_guard_tools_links_1242.py - #1276: an aliased link function (from os import symlink as s, f = os.link) is now read as a link and judged by ln's gates; its uncalled binding stays unknown, so the 1242 pins that expected only the unknown record change (B389 precedent for import os as o)
- Ruling: T1 also commits tests/scripts/test_guard_code_links_1242.py - #1276: an aliased link function (from os import symlink as s, f = os.link) is now read as a link and judged by ln's gates; its uncalled binding stays unknown, so the 1242 pins that expected only the unknown record change (B389 precedent for import os as o)
Ruling: #1276 aliased link functions (`from os import symlink as s`, `f = os.link`) are read as links and judged by ln's gates; their uncalled binding stays unknown; T1 updates the pins in test_guard_tools_links_1242.py and test_guard_code_links_1242.py (B389 precedent) - the alias reading is #1276's purpose and every changed case still blocks - cost if wrong: two pins to restore.
Ruling: T3's `cd {S} && bash g/../x.sh` case cannot hold (the script runs in S, its relative write lands in scratch): T3 replaces it with a kernel-place script `echo y > ../../src/a.py` run as `cd {S} && bash g/../up.sh` - the plan's case was wrong, not the guard - cost if wrong: none.
- tests fast passed=204 failed=0 skipped=0 seconds=10.2
- tests fast passed=650 failed=0 skipped=0 seconds=4.2
- commit T1 1f7190952f aliases, rebinding and dynamic imports are read
- commit T3 0fb33cbac9 script runs after `..` are judged where the kernel runs them
- dispatched T2 at 02:32:29
- tests fast passed=269 failed=9 skipped=0 seconds=1.0
- tests fast passed=763 failed=1 skipped=0 seconds=29.7
- tests fast passed=763 failed=1 skipped=0 seconds=30.3
- tests fast passed=763 failed=1 skipped=0 seconds=30.1
- tests fast passed=763 failed=1 skipped=0 seconds=29.6
- tests fast passed=193 failed=1 skipped=0 seconds=0.9
- tests fast passed=764 failed=0 skipped=0 seconds=29.7
Ruling: T2's four updated pins in test_str_replace_on_a_name_bound_to_strings_is_no_move (Path receiver values now listed as rename sources) are the intended #1276 effect - cost if wrong: four pins.
- commit T2 af094dfc4e rename sources are unknown unless tempfile made them
- dispatched T4 at 02:36:39
- tests fast passed=7 failed=19 skipped=0 seconds=0.5
- tests fast passed=25 failed=1 skipped=0 seconds=0.6
- tests fast passed=21 failed=4 skipped=0 seconds=0.4
- tests fast passed=587 failed=14 skipped=0 seconds=2.2
- tests fast passed=600 failed=1 skipped=0 seconds=2.1
- tests fast passed=6137 failed=1 skipped=1 seconds=284.1
Ruling: T4 cmd0 of test_copies_that_keep_no_link_of_the_call_pass uses `ln -s a/x.txt {S}/f` (the plan's link to src/a.py is refused alone by the existing guard) - the plan's case was wrong - cost if wrong: none.
Ruling: T4's `_code_copy_alias` skips links the same code made (B389's `_py_moves` already moves them), a move from a tempfile-made source records nothing, shell mv joins `_copy_alias` - accepted from T4's report - cost if wrong: a same-code copy judged twice.
- tests fast passed=23 failed=3 skipped=0 seconds=0.5
- tests fast passed=6139 failed=0 skipped=1 seconds=275.7
- commit T4 35687a8a6b Python copies and moves of a link keep an alias; hooks docs
- tests fast passed=6156 failed=0 skipped=1 seconds=300.7
- commit T1 48470f916d aliases, rebinding and dynamic imports are read
- commit T2 a8cd42022e rename sources are unknown unless tempfile made them
- commit T3 74bd2c405d script runs after `..` are judged where the kernel runs them
Ruling: package review fixed 6 holes red-first (tempfile exemption on rebound names, quadratic rename binding scan, 14 KB alias chain cap, cat >> through .. text, cat/cp read through .., symlinked-project plain run); os.system('mv ...') inside Python giving no alias is a follow-up (same on base) - cost if wrong: one follow-up.
- tests full passed=16070 failed=0 skipped=12 seconds=344.5
- tests fast passed=205 failed=6 skipped=0 seconds=1.1
- tests fast passed=237 failed=0 skipped=0 seconds=1.6
- commit T4 9a915c2824 Python copies and moves of a link keep an alias; hooks docs
- Ruling: T4 also commits tests/scripts/test_guard_tools.py - brief F-T4-1 names test_a_rebound_tempfile_name_is_not_exempt_1276 in test_guard_tools.py for the regression cases
- commit T2 6ef2328a81 rename sources are unknown unless tempfile made them
- Ruling: T3 also commits tests/scripts/test_guard_script_dotdot_1277.py - FR2 fix F-T4-3 adds its idle-mode regression test to the #1277 test file
- tests fast passed=24 failed=0 skipped=0 seconds=0.7
- tests fast passed=23 failed=1 skipped=0 seconds=0.7
- tests fast passed=49 failed=1 skipped=0 seconds=0.6
- tests fast passed=24 failed=0 skipped=0 seconds=0.5
- tests fast passed=23 failed=1 skipped=0 seconds=0.5
- tests fast passed=50 failed=0 skipped=0 seconds=0.6
- commit T4 7de1f80f55 Python copies and moves of a link keep an alias; hooks docs
- tests full passed=16076 failed=0 skipped=12 seconds=321.1
- commit T3 54f0a7223c script runs after `..` are judged where the kernel runs them
Ruling: FR2's finding (a link made in the call before `..` skipped the lexical script, so in idle mode a protected write the base refused passed) is a regression of this batch: fixed after the last review with an idle-mode regression test instead of filed (the guard review-round rule files only gaps the batch did not cause) - cost if wrong: one small unreviewed change, covered by its red-first test and the stamped full run.
