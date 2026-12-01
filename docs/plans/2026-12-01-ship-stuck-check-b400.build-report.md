# superlite build report

projection: fixed forecast saved at lint 2026-12-01T15:30:31 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)               5.0       0.5  -4.5 (-90%)
agent cost (USD, +rework)      0.10      0.20  +0.10 (+98%)
task-minutes                   5.0       0.5  -4.5 (-90%)
agents                           1         3  +2 (+200%)
cost split: agents $0.20, rework $0.00, coordinator n/a, total $0.20
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (5.0 min)
model mix: sonnet 1 tasks $0.20
quality: tests 16419 passed, 0 failed; first-time pass 1/1 (100%); rework dispatches 0; open incidents 2

task  model      pred  actual  delta             cost
T1    sonnet      5.0     0.5  -4.5 (-90%)     $0.203

takeaway: ran 90% faster than projected; cost 98% over; biggest miss T1
