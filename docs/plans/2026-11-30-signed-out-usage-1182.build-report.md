# superlite build report

projection: fixed forecast saved at lint 2026-11-30T10:13:17 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              12.6       9.8  -2.8 (-22%)
agent cost (USD, +rework)      0.17      0.41  +0.24 (+146%)
task-minutes                  12.6       0.9  -11.7 (-93%)
agents                           2         6  +4 (+200%)
cost split: agents $0.23, rework $0.17, coordinator n/a, total $0.41
concurrency: peak 1 at once (projected 1); critical path actual T1 T2; projected T1 > T2 (12.6 min)
model mix: sonnet 2 tasks $0.41
quality: tests 14538 passed, 0 failed; first-time pass 1/2 (50%); rework dispatches 1; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      6.8     0.7  -6.0 (-89%)     $0.192
T2    sonnet      5.8     0.2  -5.6 (-97%)     $0.213  first-time miss

takeaway: ran 22% faster than projected; cost 146% over; biggest miss T1
