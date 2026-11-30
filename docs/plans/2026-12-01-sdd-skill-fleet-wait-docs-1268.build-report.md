# superlite build report

projection: fixed forecast saved at lint 2026-12-01T00:08:44

                         Projected    Actual  Delta
wall-clock (min)               4.5       4.9  +0.4 (+9%)
agent cost (USD, +rework)      0.06      0.23  +0.17 (+275%)
task-minutes                   4.5       4.9  +0.4 (+9%)
agents                           1         3  +2 (+200%)
cost split: agents $0.23, rework $0.00, coordinator n/a, total $0.23
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (4.5 min)
model mix: sonnet 1 tasks $0.23
quality: tests 15775 passed, 0 failed; first-time pass 0/1 (0%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      4.5     4.9  +0.4 (+9%)      $0.229  first-time miss

takeaway: ran 9% slower than projected; cost 275% over; biggest miss T1
