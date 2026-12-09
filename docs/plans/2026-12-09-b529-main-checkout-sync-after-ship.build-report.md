# superlite build report

projection: fixed forecast saved at lint 2026-12-09T16:56:26

                         Projected    Actual  Delta
wall-clock (min)              26.1      46.8  +20.7 (+80%)
agent cost (USD, +rework)      0.60      4.64  +4.04 (+672%)
task-minutes                  38.6       3.7  -34.9 (-90%)
agents                           3        16  +13 (+433%)
cost split: agents $0.58, rework $4.06, coordinator n/a, total $4.64
concurrency: peak 3 at once (projected 2); critical path actual T2; projected T1 > T3 (26.1 min)
model mix: sonnet 3 tasks $4.64
quality: tests 21389 passed, 2 failed; first-time pass 0/3 (0%); rework dispatches 10; open incidents 2

task  model      pred  actual  delta             cost
T3    sonnet     12.3     0.4  -11.9 (-97%)    $2.975  first-time miss
T2    sonnet     12.5     0.8  -11.7 (-94%)    $0.982  first-time miss
T1    sonnet     13.7     2.4  -11.3 (-82%)    $0.684  first-time miss

takeaway: ran 80% slower than projected; cost 672% over; biggest miss T3; biggest cost miss T3 (+$2.94)
