# superlite build report

projection: fixed forecast saved at lint 2026-12-10T12:32:47

                         Projected    Actual  Delta
wall-clock (min)               3.5     115.7  +112.2 (+3229%)
agent cost (USD, +rework)      0.29      1.44  +1.15 (+399%)
task-minutes                   5.1       2.8  -2.3 (-45%)
agents                           3        16  +13 (+433%)
cost split: agents $0.54, rework $0.90, coordinator n/a, total $1.44
concurrency: peak 3 at once (projected 2); critical path actual T1; projected T2 > T3 (3.5 min)
model mix: sonnet 3 tasks $1.44
quality: tests 23039 passed, 5 failed (last full run; newer fast run: 6 passed, 0 failed); first-time pass 0/3 (0%); rework dispatches 5; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      1.7     0.7  -1.0 (-59%)     $0.364  first-time miss
T2    sonnet      1.7     1.0  -0.8 (-44%)     $0.602  first-time miss
T3    sonnet      1.7     1.2  -0.5 (-32%)     $0.473  first-time miss

takeaway: ran 3229% slower than projected; cost 399% over; biggest miss T1; biggest cost miss T2 (+$0.50)
