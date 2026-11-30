# superlite build report

projection: fixed forecast saved at lint 2026-11-30T12:12:23

                         Projected    Actual  Delta
wall-clock (min)               8.4      31.4  +23.0 (+274%)
agent cost (USD, +rework)      0.40      1.69  +1.29 (+320%)
task-minutes                  11.3      10.9  -0.4 (-4%)
agents                           3        10  +7 (+233%)
cost split: agents $1.45, rework $0.25, coordinator n/a, total $1.69
concurrency: peak 2 at once (projected 2); critical path actual T1 T2; projected T1 > T2 (8.4 min)
model mix: haiku 1 tasks $0.10, sonnet 2 tasks $1.59
quality: tests 14845 passed, 0 failed; first-time pass 0/3 (0%); rework dispatches 2; open incidents 0

task  model      pred  actual  delta             cost
T2    sonnet      3.9     7.4  +3.5 (+89%)     $1.052  first-time miss
T3    haiku       2.9     0.7  -2.2 (-75%)     $0.105  first-time miss
T1    sonnet      4.5     2.7  -1.7 (-39%)     $0.537  first-time miss

takeaway: ran 274% slower than projected; cost 320% over; biggest miss T2
