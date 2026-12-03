# superlite build report

projection: fixed forecast saved at lint 2026-12-03T05:23:04

                         Projected    Actual  Delta
wall-clock (min)              10.6       0.5  -10.1 (-95%)
agent cost (USD, +rework)      0.04      0.14  +0.10 (+254%)
task-minutes                  10.6       0.5  -10.1 (-95%)
agents                           1         3  +2 (+200%)
cost split: agents $0.14, rework $0.00, coordinator n/a, total $0.14
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (10.6 min)
model mix: sonnet 1 tasks $0.14
quality: tests 18237 passed, 0 failed; first-time pass 1/1 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet     10.6     0.5  -10.1 (-95%)    $0.144

takeaway: ran 95% faster than projected; cost 254% over; biggest miss T1; biggest cost miss T1 (+$0.10)
