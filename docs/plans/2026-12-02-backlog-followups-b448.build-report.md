# superlite build report

projection: fixed forecast saved at lint 2026-12-02T19:41:06

                         Projected    Actual  Delta
wall-clock (min)              29.4      27.2  -2.2 (-7%)
agent cost (USD, +rework)      0.23      0.70  +0.47 (+210%)
task-minutes                  43.0       9.8  -33.2 (-77%)
agents                           3         6  +3 (+100%)
cost split: agents $0.56, rework $0.14, coordinator n/a, total $0.70
concurrency: peak 2 at once (projected 2); critical path actual T1 T2; projected T1 > T2 (29.4 min)
model mix: haiku 1 tasks $0.02, sonnet 2 tasks $0.68
quality: tests 17730 passed, 0 failed (last full run; newer fast run: 17 passed, 0 failed); first-time pass 1/3 (33%); rework dispatches 1; open incidents 0

task  model      pred  actual  delta             cost
T2    sonnet     14.8     0.9  -13.9 (-94%)    $0.351  first-time miss
T1    sonnet     14.5     2.5  -12.0 (-83%)    $0.326  first-time miss
T3    haiku      13.6     6.4  -7.2 (-53%)     $0.020

takeaway: ran 7% faster than projected; cost 210% over; biggest miss T2
