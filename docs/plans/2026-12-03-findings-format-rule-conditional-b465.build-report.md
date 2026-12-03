# superlite build report

projection: fixed forecast saved at lint 2026-12-03T04:49:56

                         Projected    Actual  Delta
wall-clock (min)              10.8       0.9  -10.0 (-92%)
agent cost (USD, +rework)      0.25      0.20  -0.05 (-18%)
task-minutes                  10.8       0.9  -10.0 (-92%)
agents                           1         3  +2 (+200%)
cost split: agents $0.20, rework $0.00, coordinator n/a, total $0.20
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (10.8 min)
model mix: sonnet 1 tasks $0.20
quality: tests 18233 passed, 0 failed; first-time pass 1/1 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet     10.8     0.9  -10.0 (-92%)    $0.203

takeaway: ran 92% faster than projected; cost 18% under; biggest miss T1; biggest cost miss T1 (-$0.05)
