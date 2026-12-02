# superlite build report

projection: fixed forecast saved at lint 2026-12-03T00:35:38

                         Projected    Actual  Delta
wall-clock (min)               4.4       0.7  -3.7 (-85%)
agent cost (USD, +rework)      0.44      0.16  -0.28 (-63%)
task-minutes                   4.4       0.7  -3.7 (-85%)
agents                           1         3  +2 (+200%)
cost split: agents $0.16, rework $0.00, coordinator n/a, total $0.16
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (4.4 min)
model mix: sonnet 1 tasks $0.16
quality: tests 18116 passed, 0 failed; first-time pass 1/1 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      4.4     0.7  -3.7 (-85%)     $0.162

takeaway: ran 85% faster than projected; cost 63% under; biggest miss T1; biggest cost miss T1 (-$0.28)
