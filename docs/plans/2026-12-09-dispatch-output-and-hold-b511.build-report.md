# superlite build report

projection: fixed forecast saved at lint 2026-12-09T13:42:32

                         Projected    Actual  Delta
wall-clock (min)              34.9      46.5  +11.6 (+33%)
agent cost (USD, +rework)      0.99      1.72  +0.73 (+74%)
task-minutes                  51.8       3.6  -48.2 (-93%)
agents                           3         9  +6 (+200%)
cost split: agents $0.54, rework $1.18, coordinator n/a, total $1.72
concurrency: peak 3 at once (projected 2); critical path actual T2 T3; projected T2 > T3 (34.9 min)
model mix: haiku 1 tasks $0.45, sonnet 2 tasks $1.27
quality: tests 20715 passed, 0 failed; first-time pass 0/3 (0%); rework dispatches 3; open incidents 1

task  model      pred  actual  delta             cost
T2    sonnet     17.5     1.4  -16.2 (-92%)    $0.885  first-time miss
T3    sonnet     17.3     1.3  -16.1 (-93%)    $0.382  first-time miss
T1    haiku      16.9     1.0  -15.9 (-94%)    $0.448  first-time miss

takeaway: ran 33% slower than projected; cost 74% over; biggest miss T2; biggest cost miss T1 (+$0.41)
