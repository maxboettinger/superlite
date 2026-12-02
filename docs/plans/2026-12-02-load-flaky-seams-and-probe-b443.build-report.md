# superlite build report

projection: fixed forecast saved at lint 2026-12-02T19:39:20 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              22.1      35.0  +12.9 (+58%)
agent cost (USD, +rework)      0.24      1.16  +0.91 (+378%)
task-minutes                  33.5       6.8  -26.8 (-80%)
agents                           3         9  +6 (+200%)
cost split: agents $0.61, rework $0.55, coordinator n/a, total $1.16
concurrency: peak 3 at once (projected 2); critical path actual T1; projected T2 > T3 (22.1 min)
model mix: sonnet 3 tasks $1.16
quality: tests 17679 passed, 0 failed (last full run; newer fast run: 11 passed, 0 failed); first-time pass 1/3 (33%); rework dispatches 2; open incidents 5

task  model      pred  actual  delta             cost
T3    sonnet     10.5     0.3  -10.2 (-97%)    $0.129
T1    sonnet     11.4     1.9  -9.5 (-84%)     $0.580  first-time miss
T2    sonnet     11.6     4.6  -7.0 (-60%)     $0.448  first-time miss

takeaway: ran 58% slower than projected; cost 378% over; biggest miss T3
