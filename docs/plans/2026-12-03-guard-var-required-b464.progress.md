- start 70e0241715a7eba58103770474c42ad7ebffee77
- unblocked: dispatched T1 (inline) at 04:49:57; waiting on fixes: none
- tests fast passed=28 failed=91 skipped=0 seconds=1.7
- tests fast passed=115 failed=4 skipped=0 seconds=1.5
- tests fast passed=119 failed=0 skipped=0 seconds=1.8
- tests fast passed=3361 failed=0 skipped=0 seconds=218.7
- commit T1 47182c190f guard var required and rewrite hint
- tests full passed=18346 failed=0 skipped=12 seconds=758.3
- final review round 1: APPROVED
Ruling: built inline (one task, three files), closed by a fresh fleet final reviewer - smaller than a fleet build - cost if wrong: none
Ruling: a known empty value (also one possible value) leaves `${VAR:?}` unresolved - the shell stops at that word; unchanged verdict - cost if wrong: a false block
Ruling: only a plain `:?` message (no quote, backslash, backtick, $, { or }) expands; `${VAR?}`, `:-`, `:+`, `:=` stay unresolved - not in the issue - cost if wrong: a false block
