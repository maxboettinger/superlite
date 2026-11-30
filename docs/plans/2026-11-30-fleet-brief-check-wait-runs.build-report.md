# superlite build report

projection: fixed forecast saved at lint 2026-11-30T20:33:01 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)               7.4      15.4  +8.0 (+109%)
agent cost (USD, +rework)      0.31      1.22  +0.91 (+291%)
task-minutes                  11.7       5.7  -6.0 (-51%)
agents                           3        10  +7 (+233%)
cost split: agents $1.01, rework $0.21, coordinator n/a, total $1.22
concurrency: peak 2 at once (projected 2); critical path actual T2 T3; projected T2 > T3 (7.4 min)
model mix: sonnet 3 tasks $1.22
quality: tests 15374 passed, 0 failed; first-time pass 2/3 (66%); rework dispatches 1; open incidents 3

task  model      pred  actual  delta             cost
T1    sonnet      4.3     1.5  -2.8 (-65%)     $0.335
T3    sonnet      2.9     0.4  -2.5 (-86%)     $0.308  first-time miss
T2    sonnet      4.4     3.8  -0.7 (-16%)     $0.579

takeaway: ran 109% slower than projected; cost 291% over; biggest miss T1
