# superlite build report

projection: fixed forecast saved at lint 2026-12-08T17:36:18 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              12.5      63.8  +51.3 (+411%)
agent cost (USD, +rework)      1.48      2.34  +0.87 (+59%)
task-minutes                  17.4       3.9  -13.5 (-78%)
agents                           3        14  +11 (+367%)
cost split: agents $0.73, rework $1.61, coordinator n/a, total $2.34
concurrency: peak 3 at once (projected 2); critical path actual T3; projected T1 > T2 (12.5 min)
model mix: haiku 1 tasks $0.13, sonnet 2 tasks $2.21
quality: tests 19374 passed, 0 failed; first-time pass 0/3 (0%); rework dispatches 6; open incidents 3

task  model      pred  actual  delta             cost
T1    sonnet      6.9     2.0  -4.9 (-71%)     $1.503  first-time miss
T3    haiku       4.9     0.5  -4.4 (-90%)     $0.127  first-time miss
T2    sonnet      5.6     1.5  -4.2 (-74%)     $0.710  first-time miss

takeaway: ran 411% slower than projected; cost 59% over; biggest miss T1; biggest cost miss T1 (+$0.70)
