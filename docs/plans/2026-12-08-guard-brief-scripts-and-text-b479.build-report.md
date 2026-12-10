# superlite build report

projection: fixed forecast saved at lint 2026-12-08T17:38:05 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              15.4      11.8  -3.6 (-24%)
agent cost (USD, +rework)      1.89      2.89  +1.00 (+53%)
task-minutes                  22.2       7.3  -14.8 (-67%)
agents                           3        20  +17 (+567%)
cost split: agents $1.94, rework $0.94, coordinator n/a, total $2.89
concurrency: peak 3 at once (projected 2); critical path actual T1; projected T2 > T3 (15.4 min)
model mix: opus 1 tasks $1.07, sonnet 2 tasks $1.81
quality: tests 19393 passed, 0 failed; first-time pass 0/3 (0%); rework dispatches 2; open incidents 1

task  model      pred  actual  delta             cost
T1    sonnet      6.8     0.8  -5.9 (-88%)     $0.841  first-time miss
T2    sonnet      8.4     3.6  -4.9 (-58%)     $0.973  first-time miss
T3    opus        7.0     2.9  -4.0 (-58%)     $1.073  first-time miss

takeaway: ran 24% faster than projected; cost 53% over; biggest miss T1; biggest cost miss T1 (+$0.50)
