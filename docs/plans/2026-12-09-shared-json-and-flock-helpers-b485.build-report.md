# superlite build report

projection: fixed forecast saved at lint 2026-12-09T11:55:29 (plan edited since); partial forecast: 1 of 6 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      51.0  n/a
agent cost (USD, +rework)      0.35      0.39  +0.04 (+12%)
task-minutes                  17.3       1.4  -15.9 (-92%)
agents                         n/a        16  n/a
cost split: agents $1.72, rework $0.45, coordinator n/a, total $2.17
concurrency: peak 5 at once (projected 1); critical path actual T1 T6; projected T1 (17.3 min)
model mix: sonnet 6 tasks $2.17
quality: tests 19999 passed, 0 failed; first-time pass 1/6 (16%); rework dispatches 3; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet     17.3     1.4  -15.9 (-92%)    $0.387  first-time miss
T2    sonnet      n/a     1.9  n/a             $0.392  first-time miss
T3    sonnet      n/a     1.9  n/a             $0.275  first-time miss
T4    sonnet      n/a     1.9  n/a             $0.228
T5    sonnet      n/a     1.9  n/a             $0.275  first-time miss
(+1 smaller misses; `sl report --json` lists all)

takeaway: partial forecast 1 of 6; cost 12% over; biggest miss T1; biggest cost miss T1 (+$0.04)
