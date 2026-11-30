# superlite build report

projection: fixed forecast saved at lint 2026-11-30T17:10:10

                         Projected    Actual  Delta
wall-clock (min)              50.6      56.5  +5.9 (+12%)
agent cost (USD, +rework)      0.29      1.71  +1.42 (+485%)
task-minutes                  50.6      14.5  -36.0 (-71%)
agents                           3         8  +5 (+167%)
cost split: agents $0.93, rework $0.79, coordinator n/a, total $1.71
concurrency: peak 1 at once (projected 1); critical path actual T1 T2 T3; projected T1 > T2 > T3 (50.6 min)
model mix: sonnet 3 tasks $1.71
quality: tests 15274 passed, 0 failed; first-time pass 2/3 (66%); rework dispatches 2; open incidents 0

task  model      pred  actual  delta             cost
T2    sonnet     16.9     2.6  -14.2 (-84%)    $0.207
T3    sonnet     16.9     3.4  -13.5 (-80%)    $1.099  first-time miss
T1    sonnet     16.9     8.5  -8.3 (-49%)     $0.407

takeaway: ran 12% slower than projected; cost 485% over; biggest miss T2
