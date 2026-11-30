# superlite build report

projection: fixed forecast saved at lint 2026-12-01T00:08:46

                         Projected    Actual  Delta
wall-clock (min)               6.0       0.5  -5.5 (-91%)
agent cost (USD, +rework)      0.00      0.16  +0.16 (+3408%)
task-minutes                   6.0       0.5  -5.5 (-91%)
agents                           1         3  +2 (+200%)
cost split: agents $0.16, rework $0.00, coordinator n/a, total $0.16
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (6.0 min)
model mix: sonnet 1 tasks $0.16
quality: tests 15781 passed, 0 failed; first-time pass 1/1 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      6.0     0.5  -5.5 (-91%)     $0.160

takeaway: ran 91% faster than projected; cost 3408% over; biggest miss T1
