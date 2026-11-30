# superlite build report

projection: fixed forecast saved at lint 2026-11-30T10:16:25 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              19.6       3.0  -16.6 (-84%)
agent cost (USD, +rework)      0.21      0.74  +0.53 (+256%)
task-minutes                  37.5       5.4  -32.0 (-86%)
agents                           4         8  +4 (+100%)
cost split: agents $0.74, rework $0.00, coordinator n/a, total $0.74
concurrency: peak 2 at once (projected 3); critical path actual T2; projected T2 > T4 (19.6 min)
model mix: haiku 2 tasks $0.02, sonnet 1 tasks $0.71
quality: tests 14560 passed, 0 failed; first-time pass 2/3 (66%); rework dispatches 0; open incidents 1

task  model      pred  actual  delta             cost
T2    sonnet     10.8     2.8  -8.0 (-74%)     $0.714  first-time miss
T1    haiku       9.0     1.3  -7.6 (-85%)     $0.011
T3    haiku       8.9     1.3  -7.6 (-85%)     $0.011

takeaway: ran 84% faster than projected; cost 256% over; biggest miss T2
