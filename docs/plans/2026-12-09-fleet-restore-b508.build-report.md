# superlite build report

projection: fixed forecast saved at lint 2026-12-09T13:04:27 (plan edited since); partial forecast: 4 of 11 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      53.2  n/a
agent cost (USD, +rework)      1.28      1.71  +0.42 (+33%)
task-minutes                  56.9       3.4  -53.5 (-94%)
agents                         n/a        23  n/a
cost split: agents $1.99, rework $1.14, coordinator n/a, total $3.13
concurrency: peak 6 at once (projected 4); critical path actual T6 T7; projected T2 (14.3 min)
model mix: sonnet 11 tasks $3.13
quality: tests 20290 passed, 0 failed; first-time pass 7/11 (63%); rework dispatches 8; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet     14.3     0.6  -13.7 (-96%)    $0.150
T6    sonnet     14.1     0.6  -13.5 (-96%)    $0.275  first-time miss
T4    sonnet     14.2     0.9  -13.3 (-94%)    $0.449  first-time miss
T2    sonnet     14.3     1.3  -13.0 (-91%)    $0.832  first-time miss
T10   sonnet      n/a     0.8  n/a             $0.125
(+6 smaller misses; `sl report --json` lists all)

takeaway: partial forecast 4 of 11; cost 33% over; biggest miss T1; biggest cost miss T2 (+$0.46)
