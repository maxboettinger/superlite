# superlite build report

projection: fixed forecast saved at lint 2026-11-30T13:54:52

                         Projected    Actual  Delta
wall-clock (min)               4.5      28.1  +23.6 (+529%)
agent cost (USD, +rework)      0.25      1.53  +1.28 (+514%)
task-minutes                  11.3       2.5  -8.8 (-78%)
agents                           3        12  +9 (+300%)
cost split: agents $0.55, rework $0.97, coordinator n/a, total $1.53
concurrency: peak 3 at once (projected 3); critical path actual T2; projected T2 (4.5 min)
model mix: haiku 1 tasks $0.01, sonnet 2 tasks $1.52
quality: tests 14966 passed, 0 failed; first-time pass 2/3 (66%); rework dispatches 3; open incidents 2

task  model      pred  actual  delta             cost
T2    sonnet      4.5     1.1  -3.4 (-76%)     $1.240  first-time miss
T1    sonnet      4.0     0.9  -3.1 (-77%)     $0.277
T3    haiku       2.8     0.5  -2.3 (-81%)     $0.010

takeaway: ran 529% slower than projected; cost 514% over; biggest miss T2
