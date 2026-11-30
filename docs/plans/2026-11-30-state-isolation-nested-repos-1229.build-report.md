# superlite build report

projection: fixed forecast saved at lint 2026-11-30T19:04:11 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              16.9      15.0  -1.9 (-11%)
agent cost (USD, +rework)      0.28      1.40  +1.12 (+398%)
task-minutes                  24.3       6.4  -17.9 (-74%)
agents                           3        11  +8 (+267%)
cost split: agents $0.96, rework $0.44, coordinator n/a, total $1.40
concurrency: peak 3 at once (projected 2); critical path actual T1; projected T1 > T2 (16.9 min)
model mix: haiku 1 tasks $0.01, sonnet 2 tasks $1.38
quality: tests 15338 passed, 0 failed; first-time pass 1/3 (33%); rework dispatches 2; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      8.0     1.0  -7.0 (-87%)     $0.397  first-time miss
T2    sonnet      8.9     3.3  -5.6 (-63%)     $0.986  first-time miss
T3    haiku       7.3     2.0  -5.3 (-73%)     $0.014

takeaway: ran 11% faster than projected; cost 398% over; biggest miss T1
