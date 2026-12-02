# superlite build report

projection: fixed forecast saved at lint 2026-12-02T15:14:17 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              21.1       3.0  -18.0 (-86%)
agent cost (USD, +rework)      0.53      1.12  +0.59 (+110%)
task-minutes                  40.9       4.6  -36.2 (-89%)
agents                           4         9  +5 (+125%)
cost split: agents $1.12, rework $0.00, coordinator n/a, total $1.12
concurrency: peak 2 at once (projected 2); critical path actual T1 T3; projected T1 > T3 (21.1 min)
model mix: sonnet 4 tasks $1.12
quality: tests 16901 passed, 0 failed; first-time pass 2/4 (50%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet     10.5     0.9  -9.6 (-92%)     $0.189
T4    sonnet     10.6     1.3  -9.3 (-88%)     $0.369  first-time miss
T2    sonnet      9.2     0.5  -8.7 (-95%)     $0.134
T3    sonnet     10.6     2.0  -8.6 (-82%)     $0.429  first-time miss

takeaway: ran 86% faster than projected; cost 110% over; biggest miss T1
