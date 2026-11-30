# superlite build report

projection: fixed forecast saved at lint 2026-11-30T21:18:19

                         Projected    Actual  Delta
wall-clock (min)              17.3      21.3  +4.1 (+24%)
agent cost (USD, +rework)      0.36      1.35  +1.00 (+278%)
task-minutes                  25.8       8.6  -17.1 (-66%)
agents                           3        10  +7 (+233%)
cost split: agents $1.19, rework $0.16, coordinator n/a, total $1.35
concurrency: peak 2 at once (projected 2); critical path actual T1 T3; projected T1 > T2 (17.3 min)
model mix: sonnet 3 tasks $1.35
quality: tests 15426 passed, 0 failed (last full run; newer fast run: 43 passed, 0 failed); first-time pass 2/3 (66%); rework dispatches 1; open incidents 1

task  model      pred  actual  delta             cost
T1    sonnet      8.7     1.1  -7.5 (-87%)     $0.363
T2    sonnet      8.6     1.5  -7.1 (-83%)     $0.429
T3    sonnet      8.5     6.0  -2.5 (-29%)     $0.562  first-time miss

takeaway: ran 24% slower than projected; cost 278% over; biggest miss T1
