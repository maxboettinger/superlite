# superlite build report

projection: fixed forecast saved at lint 2026-12-09T16:53:10 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              25.9      62.2  +36.3 (+140%)
agent cost (USD, +rework)      1.24      2.27  +1.03 (+83%)
task-minutes                  38.6       6.4  -32.2 (-84%)
agents                           3        18  +15 (+500%)
cost split: agents $0.98, rework $1.29, coordinator n/a, total $2.27
concurrency: peak 2 at once (projected 2); critical path actual T1 T3; projected T1 > T3 (25.9 min)
model mix: sonnet 3 tasks $2.27
quality: tests 21402 passed, 0 failed; first-time pass 1/3 (33%); rework dispatches 9; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet     12.9     1.1  -11.8 (-92%)    $0.384  first-time miss
T2    sonnet     12.8     1.9  -10.9 (-85%)    $0.285
T3    sonnet     13.0     3.4  -9.5 (-74%)     $1.604  first-time miss

takeaway: ran 140% slower than projected; cost 83% over; biggest miss T1; biggest cost miss T3 (+$1.12)
