# superlite build report

projection: fixed forecast saved at lint 2026-11-30T17:00:08

                         Projected    Actual  Delta
wall-clock (min)              28.9       1.9  -27.0 (-93%)
agent cost (USD, +rework)      0.21      0.48  +0.27 (+125%)
task-minutes                  28.9       1.8  -27.2 (-94%)
agents                           2         4  +2 (+100%)
cost split: agents $0.48, rework $0.00, coordinator n/a, total $0.48
concurrency: peak 1 at once (projected 1); critical path actual T1 T2; projected T1 > T2 (28.9 min)
model mix: sonnet 2 tasks $0.48
quality: tests 15232 passed, 0 failed; first-time pass 2/2 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T2    sonnet     14.3     0.7  -13.6 (-95%)    $0.185
T1    sonnet     14.6     1.0  -13.6 (-93%)    $0.293

takeaway: ran 93% faster than projected; cost 125% over; biggest miss T2
