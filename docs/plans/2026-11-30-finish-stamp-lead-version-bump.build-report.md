# superlite build report

projection: fixed forecast saved at lint 2026-11-30T22:11:43 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)               3.5       6.9  +3.4 (+99%)
agent cost (USD, +rework)      0.12      0.55  +0.43 (+354%)
task-minutes                   6.4       2.1  -4.3 (-68%)
agents                           2         5  +3 (+150%)
cost split: agents $0.33, rework $0.22, coordinator n/a, total $0.55
concurrency: peak 2 at once (projected 2); critical path actual T1; projected T1 (3.5 min)
model mix: haiku 1 tasks $0.01, sonnet 1 tasks $0.54
quality: tests 15455 passed, 0 failed; first-time pass 1/2 (50%); rework dispatches 1; open incidents 1

task  model      pred  actual  delta             cost
T2    haiku       3.0     0.4  -2.5 (-86%)     $0.009
T1    sonnet      3.5     1.7  -1.8 (-52%)     $0.541  first-time miss

takeaway: ran 99% slower than projected; cost 354% over; biggest miss T2
