# superlite build report

projection: fixed forecast saved at lint 2026-11-30T22:38:24

                         Projected    Actual  Delta
wall-clock (min)              16.8       1.8  -15.0 (-90%)
agent cost (USD, +rework)      0.27      0.34  +0.07 (+27%)
task-minutes                  16.8       1.6  -15.2 (-90%)
agents                           2         6  +4 (+200%)
cost split: agents $0.34, rework $0.00, coordinator n/a, total $0.34
concurrency: peak 1 at once (projected 1); critical path actual T1 T2; projected T1 > T2 (16.8 min)
model mix: sonnet 2 tasks $0.34
quality: tests 15715 passed, 0 failed; first-time pass 1/2 (50%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T2    sonnet      8.2     0.4  -7.8 (-95%)     $0.087  first-time miss
T1    sonnet      8.6     1.2  -7.4 (-86%)     $0.252

takeaway: ran 90% faster than projected; cost 27% over; biggest miss T2
