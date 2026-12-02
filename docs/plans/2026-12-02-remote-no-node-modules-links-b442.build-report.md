# superlite build report

projection: fixed forecast saved at lint 2026-12-02T19:35:21

                         Projected    Actual  Delta
wall-clock (min)               6.0       2.1  -3.9 (-65%)
agent cost (USD, +rework)      0.14      0.42  +0.29 (+212%)
task-minutes                   6.0       2.1  -3.9 (-65%)
agents                           1         3  +2 (+200%)
cost split: agents $0.42, rework $0.00, coordinator n/a, total $0.42
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (6.0 min)
model mix: sonnet 1 tasks $0.42
quality: tests 17703 passed, 0 failed; first-time pass 1/1 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      6.0     2.1  -3.9 (-65%)     $0.423

takeaway: ran 65% faster than projected; cost 212% over; biggest miss T1
