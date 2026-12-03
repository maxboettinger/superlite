# superlite build report

projection: fixed forecast saved at lint 2026-12-03T09:33:53

                         Projected    Actual  Delta
wall-clock (min)               7.6       0.9  -6.7 (-88%)
agent cost (USD, +rework)      0.55      0.29  -0.26 (-47%)
task-minutes                  14.3       1.5  -12.8 (-90%)
agents                           2         4  +2 (+100%)
cost split: agents $0.29, rework $0.00, coordinator n/a, total $0.29
concurrency: peak 2 at once (projected 2); critical path actual T1; projected T1 (7.6 min)
model mix: haiku 1 tasks $0.01, sonnet 1 tasks $0.28
quality: tests 18663 passed, 0 failed; first-time pass 1/2 (50%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      7.6     0.9  -6.7 (-88%)     $0.279  first-time miss
T2    haiku       6.7     0.6  -6.1 (-91%)     $0.013

takeaway: ran 88% faster than projected; cost 47% under; biggest miss T1; biggest cost miss T1 (-$0.23)
