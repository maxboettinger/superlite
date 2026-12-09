# superlite build report

projection: fixed forecast saved at lint 2026-12-09T09:17:59

                         Projected    Actual  Delta
wall-clock (min)               3.8      49.6  +45.8 (+1208%)
agent cost (USD, +rework)      0.39      0.84  +0.45 (+115%)
task-minutes                   7.2       1.3  -5.9 (-82%)
agents                           2        12  +10 (+500%)
cost split: agents $0.24, rework $0.61, coordinator n/a, total $0.84
concurrency: peak 2 at once (projected 2); critical path actual T1; projected T1 (3.8 min)
model mix: haiku 1 tasks $0.15, sonnet 1 tasks $0.69
quality: tests 19973 passed, 0 failed; first-time pass 0/2 (0%); rework dispatches 7; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      3.8     0.8  -3.0 (-80%)     $0.691  first-time miss
T2    haiku       3.4     0.6  -2.9 (-84%)     $0.153  first-time miss

takeaway: ran 1208% slower than projected; cost 115% over; biggest miss T1; biggest cost miss T1 (+$0.33)
