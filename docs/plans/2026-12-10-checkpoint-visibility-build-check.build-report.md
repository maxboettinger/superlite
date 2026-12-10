# superlite build report

projection: fixed forecast saved at lint 2026-12-10T12:37:22 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)               2.2     101.0  +98.8 (+4499%)
agent cost (USD, +rework)      0.20      3.05  +2.85 (+1424%)
task-minutes                   5.4       4.7  -0.8 (-14%)
agents                           3        18  +15 (+500%)
cost split: agents $0.88, rework $2.17, coordinator n/a, total $3.05
concurrency: peak 3 at once (projected 3); critical path actual T1; projected T2 (2.2 min)
model mix: haiku 1 tasks $0.45, sonnet 2 tasks $2.61
quality: tests 10 passed, 0 failed (fast run; no full run); first-time pass 0/3 (0%); rework dispatches 7; open incidents 1

task  model      pred  actual  delta             cost
T1    haiku       1.6     0.9  -0.7 (-43%)     $0.447  first-time miss
T2    sonnet      2.2     1.6  -0.6 (-29%)     $1.938  first-time miss
T3    sonnet      1.7     2.2  +0.6 (+33%)     $0.669  first-time miss

takeaway: ran 4499% slower than projected; cost 1424% over; biggest miss T1; biggest cost miss T2 (+$1.82)
