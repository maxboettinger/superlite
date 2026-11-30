# superlite build report

projection: fixed forecast saved at lint 2026-11-30T14:54:41 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              13.9       2.0  -11.9 (-86%)
agent cost (USD, +rework)      0.29      0.55  +0.26 (+88%)
task-minutes                  20.1       2.0  -18.1 (-90%)
agents                           3         8  +5 (+167%)
cost split: agents $0.55, rework $0.00, coordinator n/a, total $0.55
concurrency: peak 2 at once (projected 2); critical path actual T2 T3; projected T2 > T3 (13.9 min)
model mix: sonnet 3 tasks $0.55
quality: tests 15012 passed, 0 failed; first-time pass 3/3 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T2    sonnet      7.1     0.6  -6.5 (-92%)     $0.176
T3    sonnet      6.8     0.9  -5.9 (-86%)     $0.189
T1    sonnet      6.3     0.5  -5.7 (-92%)     $0.183

takeaway: ran 86% faster than projected; cost 88% over; biggest miss T2
