- start eaf3fbd06efb0af9f10da41e79b442aa7746686f
- unblocked: dispatched T1 T2 at 03:12:35; waiting on fixes: none
- tests fast passed=61 failed=6 skipped=0 seconds=7.5
- tests fast passed=76 failed=0 skipped=0 seconds=8.2
- tests fast passed=582 failed=0 skipped=0 seconds=33.7
- commit T1 ba89cb191e guard rm of a folder with links
- commit T2 6c15115b2f reviewer scratch rule
- tests fast passed=88 failed=0 skipped=0 seconds=8.1
- tests fast passed=79 failed=0 skipped=0 seconds=8.3
- tests fast passed=88 failed=0 skipped=0 seconds=8.4
- commit T1 8af54bf745 guard rm of a folder with links
- tests fast passed=4 failed=0 skipped=0 seconds=22.5
- tests full passed=18159 failed=0 skipped=12 seconds=461.9
Ruling: [scope] #1458's "report check names untracked files the reviewer created" is read as the reviewer's own pre-report check (git status --porcelain --untracked-files=all, leftovers on a `shared tree: left <path>` line, DONE_WITH_CONCERNS); no fleet-side snapshot of untracked paths at spawn, since the issue names only the reviewer rules (lead's ruling).
Ruling: coordinator guard: rm -r/rmdir of an untracked, unowned, not-ignored folder passes with symlinks or hard links below it (rm drops the name, never follows it); a link named .git, .superlite or a run file, a tracked or owned path below, a linked folder, a glob, over 2000 entries and a single hard-linked file still block; replaces B79's single-link clause (lead's ruling).
Ruling: agents/package-reviewer.md: a reviewer's scratch (copied manifest or lockfile, virtualenv, script, log) goes under .superlite/scratch/<NAME>/ in Root:, a start-tree command through sl worktree scratch, the reviewed checkpoint through mutate start; it removes its scratch before the report (lead's ruling).
Ruling: B458 edited files outside its list that no started batch holds: guard_judge.py (the rule lives in _tree_why; guard_tools.py unchanged), docs/hooks.md, docs/tools.md, tests/scripts/test_guard_rm_dir_421.py and test_guard_false_blocks_554.py (link-folder pins flipped to pass), new test_guard_rm_scratch_1458.py and test_reviewer_scratch_1458.py (lead's ruling).
Ruling: B458 tests: full suite 18159 passed, 0 failed, 12 skipped (the base skips the same 12); headless and evals layers green; the package review fixed two stale descriptions of the old rule (guard_judge.py docstring, docs/hooks.md); FR1 APPROVED (fast path), no findings (lead's ruling).
