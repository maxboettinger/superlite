# superlite build report

projection: fixed forecast saved at lint 2026-12-08T21:20:32 (plan edited since); partial forecast: 2 of 12 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      54.9  n/a
agent cost (USD, +rework)      0.10      0.50  +0.40 (+421%)
task-minutes                  13.0       2.0  -11.1 (-85%)
agents                         n/a        33  n/a
cost split: agents $2.36, rework $1.69, coordinator n/a, total $4.05
concurrency: peak 7 at once (projected 2); critical path actual T1 T3; projected T1 (6.6 min)
model mix: haiku 3 tasks $0.03, sonnet 9 tasks $4.02
quality: tests 19784 passed, 0 failed; first-time pass 6/12 (50%); rework dispatches 8; open incidents 13

task  model      pred  actual  delta             cost
T2    haiku       6.4     0.8  -5.6 (-88%)     $0.014
T1    sonnet      6.6     1.2  -5.4 (-82%)     $0.483  first-time miss
T10   haiku       n/a     0.4  n/a             $0.008
T11   sonnet      n/a     0.9  n/a             $0.189
T12   haiku       n/a     0.3  n/a             $0.006
(+7 smaller misses; `sl report --json` lists all)

takeaway: partial forecast 2 of 12; cost 421% over; biggest miss T2; biggest cost miss T1 (+$0.42)
