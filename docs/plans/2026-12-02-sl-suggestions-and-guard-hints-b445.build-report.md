# superlite build report

projection: fixed forecast saved at lint 2026-12-02T19:39:58

                         Projected    Actual  Delta
wall-clock (min)              13.4      24.7  +11.3 (+85%)
agent cost (USD, +rework)      0.21      0.60  +0.39 (+186%)
task-minutes                  25.8       6.1  -19.7 (-76%)
agents                           2         6  +4 (+200%)
cost split: agents $0.43, rework $0.17, coordinator n/a, total $0.60
concurrency: peak 2 at once (projected 2); critical path actual T2; projected T2 (13.4 min)
model mix: sonnet 2 tasks $0.60
quality: tests 17694 passed, 0 failed (last full run; newer fast run: 19 passed, 0 failed); first-time pass 0/2 (0%); rework dispatches 1; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet     12.4     0.7  -11.7 (-94%)    $0.206  first-time miss
T2    sonnet     13.4     5.4  -8.0 (-60%)     $0.397  first-time miss

takeaway: ran 85% slower than projected; cost 186% over; biggest miss T1
