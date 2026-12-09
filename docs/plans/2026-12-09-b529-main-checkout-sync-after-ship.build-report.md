# superlite build report

projection: fixed forecast saved at lint 2026-12-09T16:56:26

                         Projected    Actual  Delta
wall-clock (min)              26.1     117.2  +91.1 (+350%)
agent cost (USD, +rework)      0.60      4.76  +4.16 (+693%)
task-minutes                  38.6       3.7  -34.9 (-90%)
agents                           3        18  +15 (+500%)
cost split: agents $0.58, rework $4.18, coordinator n/a, total $4.76
concurrency: peak 3 at once (projected 2); critical path actual T1; projected T1 > T3 (26.1 min)
model mix: sonnet 3 tasks $4.76
quality: tests 21595 passed, 1 failed; first-time pass 0/3 (0%); rework dispatches 11; open incidents 1

task  model      pred  actual  delta             cost
T3    sonnet     12.3     0.4  -11.9 (-97%)    $2.975  first-time miss
T2    sonnet     12.5     0.8  -11.7 (-94%)    $0.982  first-time miss
T1    sonnet     13.7     2.4  -11.3 (-82%)    $0.808  first-time miss

takeaway: ran 350% slower than projected; cost 693% over; biggest miss T3; biggest cost miss T3 (+$2.94)
