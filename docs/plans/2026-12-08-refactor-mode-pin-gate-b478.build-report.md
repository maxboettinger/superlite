# superlite build report

projection: fixed forecast saved at lint 2026-12-08T17:39:50 (plan edited since); partial forecast: 6 of 8 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      53.4  n/a
agent cost (USD, +rework)      2.17      2.78  +0.61 (+28%)
task-minutes                  60.7      15.1  -45.6 (-75%)
agents                         n/a        15  n/a
cost split: agents $2.84, rework $0.41, coordinator n/a, total $3.25
concurrency: peak 3 at once (projected 4); critical path actual T1; projected T1 > T2 (20.9 min)
model mix: sonnet 8 tasks $3.25
quality: tests 19368 passed, 0 failed (last full run; newer fast run: 4 passed, 0 failed); first-time pass 6/8 (75%); rework dispatches 2; open incidents 2

task  model      pred  actual  delta             cost
T4    sonnet     10.5     0.7  -9.8 (-94%)     $0.150
T3    sonnet     10.3     0.8  -9.5 (-92%)     $0.209
T1    sonnet      9.9     1.3  -8.6 (-87%)     $0.594  first-time miss
T2    sonnet     11.1     3.6  -7.5 (-68%)     $0.850  first-time miss
T5    sonnet      9.5     4.4  -5.1 (-54%)     $0.486
(+3 smaller misses; `sl report --json` lists all)

takeaway: partial forecast 6 of 8; cost 28% over; biggest miss T4; biggest cost miss T6 (+$0.29)
