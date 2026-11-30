# superlite build report

projection: fixed forecast saved at lint 2026-11-30T22:12:03 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)               4.8       1.0  -3.8 (-80%)
agent cost (USD, +rework)      0.09      0.27  +0.18 (+202%)
task-minutes                   4.8       1.0  -3.8 (-80%)
agents                           1         3  +2 (+200%)
cost split: agents $0.27, rework $0.00, coordinator n/a, total $0.27
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (4.8 min)
model mix: sonnet 1 tasks $0.27
quality: tests 15448 passed, 0 failed; first-time pass 0/1 (0%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      4.8     1.0  -3.8 (-80%)     $0.265  first-time miss

takeaway: ran 80% faster than projected; cost 202% over; biggest miss T1
