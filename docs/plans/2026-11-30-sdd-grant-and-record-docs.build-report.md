# superlite build report

projection: fixed forecast saved at lint 2026-11-30T13:00:18 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)               3.0       3.7  +0.7 (+24%)
agent cost (USD, +rework)      0.06      0.58  +0.51 (+812%)
task-minutes                   3.0       3.7  +0.7 (+24%)
agents                           1         3  +2 (+200%)
cost split: agents $0.58, rework $0.00, coordinator n/a, total $0.58
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (3.0 min)
model mix: sonnet 1 tasks $0.58
quality: tests 14850 passed, 0 failed; first-time pass 0/1 (0%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      3.0     3.7  +0.7 (+24%)     $0.578  first-time miss

takeaway: ran 24% slower than projected; cost 812% over; biggest miss T1
