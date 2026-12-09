# superlite build report

projection: fixed forecast saved at lint 2026-12-09T19:17:14 (plan edited since); partial forecast: 3 of 7 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      62.0  n/a
agent cost (USD, +rework)      0.88      0.97  +0.09 (+10%)
task-minutes                  25.4       3.0  -22.4 (-88%)
agents                         n/a        23  n/a
cost split: agents $1.61, rework $1.40, coordinator n/a, total $3.01
concurrency: peak 5 at once (projected 3); critical path actual L1 L2; projected A1 (9.0 min)
model mix: haiku 1 tasks $0.01, sonnet 6 tasks $2.99
quality: tests 21585 passed, 0 failed; first-time pass 2/7 (28%); rework dispatches 10; open incidents 1

task  model      pred  actual  delta             cost
A1    sonnet      9.0     1.1  -7.9 (-88%)     $0.385  first-time miss
L1    sonnet      8.4     1.0  -7.4 (-88%)     $0.570  first-time miss
P1    haiku       8.0     0.9  -7.1 (-89%)     $0.015
D1    sonnet      n/a     5.8  n/a             $0.355  first-time miss
L2    sonnet      n/a     0.7  n/a             $0.317  first-time miss
(+2 smaller misses; `sl report --json` lists all)

takeaway: partial forecast 3 of 7; cost 10% over; biggest miss A1; biggest cost miss L1 (+$0.14)
