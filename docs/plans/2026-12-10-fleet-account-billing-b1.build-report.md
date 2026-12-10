# superlite build report

projection: fixed forecast saved at lint 2026-12-10T12:37:30 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)               5.0      48.0  +43.0 (+859%)
agent cost (USD, +rework)      0.17      1.11  +0.93 (+540%)
task-minutes                   6.6       2.9  -3.7 (-56%)
agents                           4        14  +10 (+250%)
cost split: agents $0.66, rework $0.44, coordinator n/a, total $1.11
concurrency: peak 3 at once (projected 2); critical path actual T2 T3; projected T2 > T3 > T4 (5.0 min)
model mix: haiku 1 tasks $0.28, sonnet 3 tasks $0.83
quality: tests 69 passed, 0 failed (fast run; no full run); first-time pass 1/4 (25%); rework dispatches 3; open incidents 0

task  model      pred  actual  delta             cost
T4    sonnet      1.5     0.5  -1.0 (-69%)     $0.136  first-time miss
T1    haiku       1.6     0.6  -1.0 (-61%)     $0.278  first-time miss
T2    sonnet      1.6     0.6  -1.0 (-61%)     $0.163
T3    sonnet      1.9     1.2  -0.7 (-37%)     $0.528  first-time miss

takeaway: ran 859% slower than projected; cost 540% over; biggest miss T4; biggest cost miss T3 (+$0.37)
