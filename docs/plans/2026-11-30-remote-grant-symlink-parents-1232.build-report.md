# superlite build report

projection: fixed forecast saved at lint 2026-11-30T16:59:56

                         Projected    Actual  Delta
wall-clock (min)              13.3       2.7  -10.6 (-79%)
agent cost (USD, +rework)      0.14      0.35  +0.21 (+158%)
task-minutes                  13.3       2.7  -10.6 (-79%)
agents                           1         3  +2 (+200%)
cost split: agents $0.35, rework $0.00, coordinator n/a, total $0.35
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (13.3 min)
model mix: sonnet 1 tasks $0.35
quality: tests 15233 passed, 0 failed; first-time pass 1/1 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet     13.3     2.7  -10.6 (-79%)    $0.350

takeaway: ran 79% faster than projected; cost 158% over; biggest miss T1
