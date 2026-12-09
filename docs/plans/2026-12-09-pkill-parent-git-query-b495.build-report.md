# superlite build report

projection: fixed forecast saved at lint 2026-12-09T12:48:57 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              19.7       5.9  -13.8 (-70%)
agent cost (USD, +rework)      0.48      0.64  +0.15 (+32%)
task-minutes                  19.7       5.9  -13.8 (-70%)
agents                           1         3  +2 (+200%)
cost split: agents $0.64, rework $0.00, coordinator n/a, total $0.64
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (19.7 min)
model mix: sonnet 1 tasks $0.64
quality: tests 20285 passed, 0 failed; first-time pass 0/1 (0%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet     19.7     5.9  -13.8 (-70%)    $0.635  first-time miss

takeaway: ran 70% faster than projected; cost 32% over; biggest miss T1; biggest cost miss T1 (+$0.15)
