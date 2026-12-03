- start 3895918472fba4a631c1cc804ea4161fa0b5abe1
- unblocked: dispatched T1 at 03:48:04; waiting on fixes: none
- tests fast passed=12 failed=11 skipped=0 seconds=2.0
- tests fast passed=121 failed=0 skipped=0 seconds=4.3
- commit T1 8aee575aab pointer stays on the first live fleet
- tests fast passed=121 failed=0 skipped=0 seconds=4.2
- tests fast passed=23 failed=0 skipped=0 seconds=1.6
- commit T1 325d7c77d8 pointer stays on the first live fleet
- tests full passed=18184 failed=0 skipped=12 seconds=495.5
- final review round 1: APPROVED
Ruling: "first live fleet" is the fleet the pointer names while it is on and the session owns it, not the lowest folder number - new_home reuses a freed low number, so a later fleet can hold a lower one - low
Ruling: [scope] set_off hands the pointer to the session's next live fleet - else a plain fleet off in the first run leaves the session without a pointer while its second fleet is on - low
Ruling: [scope] backlog_run._repoint (B459) is removed, its scan moves into fleet_state._hand_over; the run end line says "; this session's fleet is <folder> now" - one place for the rule - low
Ruling: [scope] follow takes its fallback while the pointed fleet holds a live lead - else a session moving from its second fleet's run into a worktree (#580) loses that fleet - low
