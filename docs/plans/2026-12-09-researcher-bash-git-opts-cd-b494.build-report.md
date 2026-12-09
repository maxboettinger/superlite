# superlite build report

projection: fixed forecast saved at lint 2026-12-09T10:44:21 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              37.0      83.7  +46.7 (+126%)
agent cost (USD, +rework)      0.49      0.85  +0.36 (+73%)
task-minutes                  37.0       2.3  -34.7 (-94%)
agents                           2        10  +8 (+400%)
cost split: agents $0.36, rework $0.49, coordinator n/a, total $0.85
concurrency: peak 2 at once (projected 1); critical path actual T1; projected T1 > T2 (37.0 min)
model mix: sonnet 2 tasks $0.85
quality: tests 20197 passed, 0 failed; first-time pass 0/2 (0%); rework dispatches 4; open incidents 0

task  model      pred  actual  delta             cost
T2    sonnet     18.4     0.6  -17.7 (-96%)    $0.199  first-time miss
T1    sonnet     18.6     1.7  -16.9 (-91%)    $0.651  first-time miss

takeaway: ran 126% slower than projected; cost 73% over; biggest miss T2; biggest cost miss T1 (+$0.37)
