# superlite build report

projection: fixed forecast saved at lint 2026-12-09T10:44:21 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              37.0      20.4  -16.6 (-45%)
agent cost (USD, +rework)      0.49      0.58  +0.09 (+18%)
task-minutes                  37.0       2.3  -34.7 (-94%)
agents                           2         6  +4 (+200%)
cost split: agents $0.36, rework $0.22, coordinator n/a, total $0.58
concurrency: peak 2 at once (projected 1); critical path actual T1; projected T1 > T2 (37.0 min)
model mix: sonnet 2 tasks $0.58
quality: tests 19980 passed, 0 failed; first-time pass 1/2 (50%); rework dispatches 2; open incidents 0

task  model      pred  actual  delta             cost
T2    sonnet     18.4     0.6  -17.7 (-96%)    $0.082
T1    sonnet     18.6     1.7  -16.9 (-91%)    $0.497  first-time miss

takeaway: ran 45% faster than projected; cost 18% over; biggest miss T2; biggest cost miss T1 (+$0.22)
