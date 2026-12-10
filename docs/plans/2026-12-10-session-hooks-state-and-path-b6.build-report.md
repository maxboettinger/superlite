# superlite build report

projection: fixed forecast saved at lint 2026-12-10T12:34:21 (plan edited since); partial forecast: 2 of 3 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a     143.5  n/a
agent cost (USD, +rework)      0.33      2.54  +2.21 (+680%)
task-minutes                   3.6      13.2  +9.7 (+270%)
agents                         n/a        13  n/a
cost split: agents $1.87, rework $2.43, coordinator n/a, total $4.30
concurrency: peak 3 at once (projected 2); critical path actual T2 T3; projected T3 (1.9 min)
model mix: opus 1 tasks $2.17, sonnet 2 tasks $2.13
quality: tests 23069 passed, 1 failed (last full run; newer fast run: 25 passed, 0 failed); first-time pass 0/3 (0%); rework dispatches 5; open incidents 0

task  model      pred  actual  delta             cost
T3    opus        1.9    12.1  +10.2 (+538%)   $2.170  first-time miss
T1    sonnet      1.7     1.1  -0.5 (-32%)     $0.367  first-time miss
T2    sonnet      n/a     0.8  n/a             $1.764  first-time miss

takeaway: partial forecast 2 of 3; cost 680% over; biggest miss T3; biggest cost miss T3 (+$1.93)
