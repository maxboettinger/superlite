# superlite build report

projection: fixed forecast saved at lint 2026-12-09T21:20:54 (plan edited since); partial forecast: 2 of 5 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a     109.1  n/a
agent cost (USD, +rework)      0.77      1.07  +0.30 (+39%)
task-minutes                  11.3       1.5  -9.8 (-86%)
agents                         n/a        19  n/a
cost split: agents $0.89, rework $0.75, coordinator n/a, total $1.64
concurrency: peak 4 at once (projected 1); critical path actual T1 T2; projected T1 > T2 (11.3 min)
model mix: sonnet 5 tasks $1.64
quality: tests 22037 passed, 1 failed; first-time pass 3/5 (60%); rework dispatches 5; open incidents 1

task  model      pred  actual  delta             cost
T2    sonnet      6.1     0.7  -5.3 (-88%)     $0.782  first-time miss
T1    sonnet      5.3     0.8  -4.4 (-84%)     $0.290  first-time miss
T3    sonnet      n/a     1.1  n/a             $0.263
T4    sonnet      n/a     1.4  n/a             $0.170
T5    sonnet      n/a     0.6  n/a             $0.132

takeaway: partial forecast 2 of 5; cost 39% over; biggest miss T2; biggest cost miss T2 (+$0.36)
