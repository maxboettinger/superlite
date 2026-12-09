# superlite build report

projection: fixed forecast saved at lint 2026-12-09T13:42:32

                         Projected    Actual  Delta
wall-clock (min)              34.9      28.4  -6.5 (-19%)
agent cost (USD, +rework)      0.99      1.57  +0.58 (+59%)
task-minutes                  51.8       3.6  -48.2 (-93%)
agents                           3         8  +5 (+167%)
cost split: agents $0.54, rework $1.03, coordinator n/a, total $1.57
concurrency: peak 3 at once (projected 2); critical path actual T2; projected T2 > T3 (34.9 min)
model mix: haiku 1 tasks $0.45, sonnet 2 tasks $1.12
quality: tests 20462 passed, 0 failed; first-time pass 1/3 (33%); rework dispatches 2; open incidents 1

task  model      pred  actual  delta             cost
T2    sonnet     17.5     1.4  -16.2 (-92%)    $0.885  first-time miss
T3    sonnet     17.3     1.3  -16.1 (-93%)    $0.236
T1    haiku      16.9     1.0  -15.9 (-94%)    $0.448  first-time miss

takeaway: ran 19% faster than projected; cost 59% over; biggest miss T2; biggest cost miss T1 (+$0.41)
