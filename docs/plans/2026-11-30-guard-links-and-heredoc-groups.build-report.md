# superlite build report

projection: fixed forecast saved at lint 2026-11-30T21:23:20 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              10.2      47.2  +37.0 (+363%)
agent cost (USD, +rework)      0.23      3.60  +3.37 (+1454%)
task-minutes                  19.6      10.3  -9.3 (-47%)
agents                           2        13  +11 (+550%)
cost split: agents $2.01, rework $1.59, coordinator n/a, total $3.60
concurrency: peak 2 at once (projected 2); critical path actual T2; projected T1 (10.2 min)
model mix: sonnet 4 tasks $3.60
quality: tests 15623 passed, 0 failed; first-time pass 2/4 (50%); rework dispatches 4; open incidents 1

task  model      pred  actual  delta             cost
T1    sonnet     10.2     1.8  -8.4 (-82%)     $0.260
T2    sonnet      9.4     5.2  -4.2 (-45%)     $1.606  first-time miss
T3    sonnet      n/a     0.8  n/a             $0.156
T4    sonnet      n/a     2.5  n/a             $1.582  first-time miss

takeaway: ran 363% slower than projected; cost 1454% over; biggest miss T1
