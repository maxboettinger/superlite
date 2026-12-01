# superlite build report

projection: fixed forecast saved at lint 2026-12-01T02:53:23

                         Projected    Actual  Delta
wall-clock (min)               4.2      12.6  +8.4 (+198%)
agent cost (USD, +rework)      0.26      1.15  +0.89 (+338%)
task-minutes                   7.6       6.7  -0.9 (-12%)
agents                           2         6  +4 (+200%)
cost split: agents $0.86, rework $0.29, coordinator n/a, total $1.15
concurrency: peak 2 at once (projected 2); critical path actual T2; projected T2 (4.2 min)
model mix: sonnet 2 tasks $1.15
quality: tests 16002 passed, 0 failed; first-time pass 0/2 (0%); rework dispatches 1; open incidents 0

task  model      pred  actual  delta             cost
T2    sonnet      4.2     2.1  -2.1 (-50%)     $0.836  first-time miss
T1    sonnet      3.4     4.6  +1.2 (+35%)     $0.314  first-time miss

takeaway: ran 198% slower than projected; cost 338% over; biggest miss T2
