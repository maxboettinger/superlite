# superlite build report

projection: fixed forecast saved at lint 2026-12-03T01:08:44

                         Projected    Actual  Delta
wall-clock (min)               8.7       4.8  -3.9 (-45%)
agent cost (USD, +rework)      0.56      0.88  +0.32 (+56%)
task-minutes                   8.7       2.8  -5.9 (-68%)
agents                           2         6  +4 (+200%)
cost split: agents $0.66, rework $0.23, coordinator n/a, total $0.88
concurrency: peak 2 at once (projected 1); critical path actual T1; projected T1 > T2 (8.7 min)
model mix: sonnet 2 tasks $0.88
quality: tests 18146 passed, 0 failed; first-time pass 1/2 (50%); rework dispatches 1; open incidents 2

task  model      pred  actual  delta             cost
T1    sonnet      5.0     1.3  -3.7 (-75%)     $0.617  first-time miss
T2    sonnet      3.8     1.5  -2.3 (-60%)     $0.264

takeaway: ran 45% faster than projected; cost 56% over; biggest miss T1; biggest cost miss T1 (+$0.22)
