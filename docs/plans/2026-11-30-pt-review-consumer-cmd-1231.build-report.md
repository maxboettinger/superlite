# superlite build report

projection: fixed forecast saved at lint 2026-11-30T17:40:21

                         Projected    Actual  Delta
wall-clock (min)              10.9       1.8  -9.1 (-84%)
agent cost (USD, +rework)      0.10      0.33  +0.23 (+227%)
task-minutes                  10.9       1.8  -9.1 (-84%)
agents                           1         3  +2 (+200%)
cost split: agents $0.33, rework $0.00, coordinator n/a, total $0.33
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (10.9 min)
model mix: sonnet 1 tasks $0.33
quality: tests 15250 passed, 0 failed; first-time pass 0/1 (0%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet     10.9     1.8  -9.1 (-84%)     $0.329  first-time miss

takeaway: ran 84% faster than projected; cost 227% over; biggest miss T1
