# superlite build report

projection: fixed forecast saved at lint 2026-11-30T16:33:56 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)               4.0       2.4  -1.7 (-41%)
agent cost (USD, +rework)      0.12      0.35  +0.23 (+195%)
task-minutes                   4.0       2.4  -1.7 (-41%)
agents                           1         4  +3 (+300%)
cost split: agents $0.35, rework $0.00, coordinator n/a, total $0.35
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (4.0 min)
model mix: sonnet 1 tasks $0.35
quality: tests 15222 passed, 0 failed; first-time pass 1/1 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      4.0     2.4  -1.7 (-41%)     $0.350

takeaway: ran 41% faster than projected; cost 195% over; biggest miss T1
