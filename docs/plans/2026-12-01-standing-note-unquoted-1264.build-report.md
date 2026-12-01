# superlite build report

projection: fixed forecast saved at lint 2026-12-01T01:04:10

                         Projected    Actual  Delta
wall-clock (min)               3.4       0.5  -2.8 (-84%)
agent cost (USD, +rework)      0.11      0.16  +0.05 (+46%)
task-minutes                   3.4       0.5  -2.8 (-84%)
agents                           1         3  +2 (+200%)
cost split: agents $0.16, rework $0.00, coordinator n/a, total $0.16
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (3.4 min)
model mix: sonnet 1 tasks $0.16
quality: tests 15808 passed, 0 failed; first-time pass 1/1 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      3.4     0.5  -2.8 (-84%)     $0.158

takeaway: ran 84% faster than projected; cost 46% over; biggest miss T1
