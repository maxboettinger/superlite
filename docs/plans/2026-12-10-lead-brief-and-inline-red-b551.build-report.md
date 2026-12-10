# superlite build report

projection: fixed forecast saved at lint 2026-12-10T09:52:00 (plan edited since); partial forecast: 3 of 4 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      44.3  n/a
agent cost (USD, +rework)      1.02      1.70  +0.69 (+68%)
task-minutes                  24.5       3.5  -21.0 (-86%)
agents                         n/a        16  n/a
cost split: agents $0.50, rework $1.46, coordinator n/a, total $1.96
concurrency: peak 3 at once (projected 2); critical path actual T2 T3; projected T2 > T3 (16.5 min)
model mix: sonnet 3 tasks $1.70, unknown 1 tasks $0.26
quality: tests 22965 passed, 0 failed; first-time pass 0/3 (0%); rework dispatches 8; open incidents 0

task  model      pred  actual  delta             cost
T2    sonnet      8.3     0.9  -7.4 (-89%)     $0.688  first-time miss
T1    sonnet      8.1     0.9  -7.2 (-89%)     $0.479  first-time miss
T3    sonnet      8.2     1.7  -6.4 (-79%)     $0.537  first-time miss
T1b   ?           n/a     0.0  n/a             $0.255

takeaway: partial forecast 3 of 4; cost 68% over; biggest miss T2; biggest cost miss T2 (+$0.30)
