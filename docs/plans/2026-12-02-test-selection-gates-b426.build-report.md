# superlite build report

projection: fixed forecast saved at lint 2026-12-02T15:19:28 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              18.0      48.8  +30.8 (+171%)
agent cost (USD, +rework)      0.25      2.02  +1.77 (+714%)
task-minutes                  35.7       8.4  -27.3 (-76%)
agents                           2        16  +14 (+700%)
cost split: agents $1.48, rework $0.54, coordinator n/a, total $2.02
concurrency: peak 4 at once (projected 2); critical path actual T1 T2; projected T3 (18.0 min)
model mix: sonnet 5 tasks $2.02
quality: tests 16871 passed, 0 failed (last full run; newer fast run: 18 passed, 0 failed); first-time pass 2/5 (40%); rework dispatches 3; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet     17.7     0.8  -16.9 (-95%)    $0.259  first-time miss
T3    sonnet     18.0     1.8  -16.1 (-90%)    $0.587  first-time miss
T2    sonnet      n/a     2.0  n/a             $0.559  first-time miss
T4    sonnet      n/a     1.8  n/a             $0.289
T5    sonnet      n/a     1.9  n/a             $0.323

takeaway: ran 171% slower than projected; cost 714% over; biggest miss T1
