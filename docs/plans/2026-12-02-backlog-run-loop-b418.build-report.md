# superlite build report

projection: fixed forecast saved at lint 2026-12-02T15:14:06 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              32.6      23.2  -9.4 (-29%)
agent cost (USD, +rework)      0.46      1.70  +1.25 (+273%)
task-minutes                  40.2       5.0  -35.2 (-88%)
agents                           5        10  +5 (+100%)
cost split: agents $1.31, rework $0.39, coordinator n/a, total $1.70
concurrency: peak 2 at once (projected 2); critical path actual T1 T3 T4 T5; projected T1 > T3 > T4 > T5 (32.6 min)
model mix: haiku 1 tasks $0.01, sonnet 4 tasks $1.69
quality: tests 16896 passed, 0 failed; first-time pass 3/5 (60%); rework dispatches 2; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      8.2     0.6  -7.6 (-92%)     $0.216
T2    haiku       7.6     0.4  -7.2 (-94%)     $0.009
T5    sonnet      7.7     0.5  -7.1 (-93%)     $0.453  first-time miss
T3    sonnet      8.6     1.7  -6.9 (-80%)     $0.543  first-time miss
T4    sonnet      8.1     1.8  -6.4 (-78%)     $0.482

takeaway: ran 29% faster than projected; cost 273% over; biggest miss T1
