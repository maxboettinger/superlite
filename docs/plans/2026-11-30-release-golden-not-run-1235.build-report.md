# superlite build report

projection: fixed forecast saved at lint 2026-11-30T16:57:58

                         Projected    Actual  Delta
wall-clock (min)               6.3       0.6  -5.7 (-91%)
agent cost (USD, +rework)      0.09      0.18  +0.09 (+106%)
task-minutes                   6.3       0.6  -5.7 (-91%)
agents                           1         3  +2 (+200%)
cost split: agents $0.18, rework $0.00, coordinator n/a, total $0.18
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (6.3 min)
model mix: sonnet 1 tasks $0.18
quality: tests 15228 passed, 0 failed; first-time pass 1/1 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      6.3     0.6  -5.7 (-91%)     $0.184

takeaway: ran 91% faster than projected; cost 106% over; biggest miss T1
