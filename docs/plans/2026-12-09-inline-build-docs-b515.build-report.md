# superlite build report

projection: fixed forecast saved at lint 2026-12-09T14:50:01 (plan edited since); partial forecast: 4 of 7 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      56.4  n/a
agent cost (USD, +rework)      0.43      0.40  -0.02 (-5%)
task-minutes                  43.5       6.3  -37.2 (-86%)
agents                         n/a        16  n/a
cost split: agents $0.42, rework $0.10, coordinator n/a, total $0.52
concurrency: peak 4 at once (projected 4); critical path actual T2; projected T1 (10.9 min)
model mix: haiku 4 tasks $0.13, sonnet 3 tasks $0.38
quality: tests 20543 passed, 0 failed; first-time pass 5/7 (71%); rework dispatches 1; open incidents 1

task  model      pred  actual  delta             cost
T3    sonnet     10.9     1.0  -9.9 (-91%)     $0.114
T1    sonnet     10.9     1.5  -9.4 (-86%)     $0.169
T2    haiku      10.9     1.9  -9.0 (-83%)     $0.108  first-time miss
T4    haiku      10.8     1.9  -9.0 (-83%)     $0.012  first-time miss
T5    sonnet      n/a     1.8  n/a             $0.097
(+2 smaller misses; `sl report --json` lists all)

takeaway: partial forecast 4 of 7; cost 5% under; biggest miss T3; biggest cost miss T2 (+$0.08)
