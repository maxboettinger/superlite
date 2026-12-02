# superlite build report

projection: fixed forecast saved at lint 2026-12-02T17:18:32 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              20.7      47.0  +26.3 (+127%)
agent cost (USD, +rework)      0.49      2.51  +2.01 (+406%)
task-minutes                  52.3      18.6  -33.7 (-64%)
agents                           5        15  +10 (+200%)
cost split: agents $1.76, rework $0.75, coordinator n/a, total $2.51
concurrency: peak 5 at once (projected 4); critical path actual T2; projected T1 > T5 (20.7 min)
model mix: sonnet 5 tasks $2.51
quality: tests 17257 passed, 0 failed; first-time pass 0/5 (0%); rework dispatches 5; open incidents 0

task  model      pred  actual  delta             cost
T5    sonnet      9.2     0.5  -8.7 (-94%)     $0.237  first-time miss
T3    sonnet     10.5     2.6  -7.9 (-75%)     $0.466  first-time miss
T4    sonnet     10.0     2.6  -7.4 (-74%)     $0.432  first-time miss
T1    sonnet     11.5     4.8  -6.8 (-59%)     $0.698  first-time miss
T2    sonnet     11.2     8.1  -3.1 (-27%)     $0.673  first-time miss

takeaway: ran 127% slower than projected; cost 406% over; biggest miss T5
