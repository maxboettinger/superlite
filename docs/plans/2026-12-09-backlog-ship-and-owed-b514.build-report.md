# superlite build report

projection: fixed forecast saved at lint 2026-12-09T14:14:11

                         Projected    Actual  Delta
wall-clock (min)              32.3       6.1  -26.2 (-81%)
agent cost (USD, +rework)      0.52      0.90  +0.38 (+74%)
task-minutes                  47.7       3.0  -44.7 (-94%)
agents                           3         9  +6 (+200%)
cost split: agents $0.58, rework $0.32, coordinator n/a, total $0.90
concurrency: peak 2 at once (projected 2); critical path actual T2 T3; projected T2 > T3 (32.3 min)
model mix: sonnet 3 tasks $0.90
quality: tests 20536 passed, 0 failed; first-time pass 1/3 (33%); rework dispatches 2; open incidents 1

task  model      pred  actual  delta             cost
T2    sonnet     16.9     1.1  -15.8 (-93%)    $0.372  first-time miss
T3    sonnet     15.4     0.9  -14.5 (-94%)    $0.355  first-time miss
T1    sonnet     15.4     1.0  -14.4 (-93%)    $0.175

takeaway: ran 81% faster than projected; cost 74% over; biggest miss T2; biggest cost miss T3 (+$0.33)
