# superlite build report

projection: fixed forecast saved at lint 2026-12-01T16:01:39

                         Projected    Actual  Delta
wall-clock (min)               9.5       4.9  -4.6 (-48%)
agent cost (USD, +rework)      0.10      0.26  +0.16 (+154%)
task-minutes                   9.5       4.9  -4.6 (-48%)
agents                           1         3  +2 (+200%)
cost split: agents $0.26, rework $0.00, coordinator n/a, total $0.26
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (9.5 min)
model mix: sonnet 1 tasks $0.26
quality: tests 16452 passed, 0 failed; first-time pass 1/1 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      9.5     4.9  -4.6 (-48%)     $0.262

takeaway: ran 48% faster than projected; cost 154% over; biggest miss T1
