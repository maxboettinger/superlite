- start e9cf3cd6da62e1db1e982e0a60b287ee85c48b1b
Ruling: fleet_io.py is edited although B422's open run also owns it - B422 changes only send_brief, T1 adds bg_released and changes the wait loop; no started batch's held-file list names fleet_io.py - cost if wrong: a rebase conflict at the second merge
- unblocked: dispatched T1 at 18:36:42; waiting on fixes: none
- commit T1 537c511750 shared bg release rule
- tests fast passed=94 failed=0 skipped=0 seconds=2.3
Ruling: [scope] #1409's fleet status and fleet report part is not built: fleet._held_bg is in fleet.py, held by started batch B422; follow-up in notes.md - the brief rules a held file a follow-up - cost if wrong: fleet status and fleet report keep a released worker busy until the follow-up ships
- tests full passed=17538 failed=0 skipped=12 seconds=380.9
