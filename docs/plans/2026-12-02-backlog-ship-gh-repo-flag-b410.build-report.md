# superlite build report

projection: fixed forecast saved at lint 2026-12-02T00:50:10 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)               4.6       8.1  +3.5 (+78%)
agent cost (USD, +rework)      0.00      0.20  +0.20 (+6344%)
task-minutes                   4.6       0.4  -4.2 (-92%)
agents                           1         4  +3 (+300%)
cost split: agents $0.10, rework $0.09, coordinator n/a, total $0.20
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (4.6 min)
model mix: sonnet 1 tasks $0.20
quality: tests 16741 passed, 0 failed; first-time pass 0/1 (0%); rework dispatches 1; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      4.6     0.4  -4.2 (-92%)     $0.199  first-time miss

takeaway: ran 78% slower than projected; cost 6344% over; biggest miss T1
