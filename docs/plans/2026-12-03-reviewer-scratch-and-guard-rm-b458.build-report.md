# superlite build report

projection: fixed forecast saved at lint 2026-12-03T03:12:28

                         Projected    Actual  Delta
wall-clock (min)               5.6       1.5  -4.0 (-73%)
agent cost (USD, +rework)      0.46      0.42  -0.04 (-9%)
task-minutes                  10.2       2.4  -7.8 (-76%)
agents                           2         6  +4 (+200%)
cost split: agents $0.42, rework $0.00, coordinator n/a, total $0.42
concurrency: peak 2 at once (projected 2); critical path actual T1; projected T1 (5.6 min)
model mix: sonnet 2 tasks $0.42
quality: tests 18159 passed, 0 failed; first-time pass 2/2 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      5.6     1.5  -4.0 (-73%)     $0.243
T2    sonnet      4.6     0.9  -3.7 (-81%)     $0.176

takeaway: ran 73% faster than projected; cost 9% under; biggest miss T1; biggest cost miss T1 (-$0.05)
