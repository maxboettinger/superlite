# superlite build report

projection: fixed forecast saved at lint 2026-12-01T16:00:48 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)               7.5       0.5  -7.0 (-94%)
agent cost (USD, +rework)      0.00      0.09  +0.09 (+3206%)
task-minutes                   7.5       0.5  -7.0 (-94%)
agents                           1         3  +2 (+200%)
cost split: agents $0.09, rework $0.00, coordinator n/a, total $0.09
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (7.5 min)
model mix: sonnet 1 tasks $0.09
quality: tests 16443 passed, 0 failed; first-time pass 1/1 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      7.5     0.5  -7.0 (-94%)     $0.093

takeaway: ran 94% faster than projected; cost 3206% over; biggest miss T1
