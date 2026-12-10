# superlite build report

projection: fixed forecast saved at lint 2026-12-09T17:54:50 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              13.5     107.5  +93.9 (+695%)
agent cost (USD, +rework)      0.69      2.30  +1.61 (+232%)
task-minutes                  26.1       2.6  -23.4 (-90%)
agents                           2        18  +16 (+800%)
cost split: agents $0.64, rework $1.66, coordinator n/a, total $2.30
concurrency: peak 2 at once (projected 2); critical path actual T2; projected T1 (13.5 min)
model mix: sonnet 2 tasks $2.30
quality: tests 21523 passed, 0 failed (last full run; newer fast run: 5 passed, 0 failed); first-time pass 0/2 (0%); rework dispatches 7; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet     13.5     1.4  -12.1 (-90%)    $1.322  first-time miss
T2    sonnet     12.5     1.2  -11.3 (-90%)    $0.978  first-time miss

takeaway: ran 695% slower than projected; cost 232% over; biggest miss T1; biggest cost miss T1 (+$0.88)
