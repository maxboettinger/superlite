# superlite build report

projection: fixed forecast saved at lint 2026-12-09T10:51:13 (plan edited since); partial forecast: 2 of 4 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      31.2  n/a
agent cost (USD, +rework)      0.38      0.90  +0.52 (+134%)
task-minutes                  34.2       3.3  -30.9 (-90%)
agents                         n/a         9  n/a
cost split: agents $0.54, rework $0.51, coordinator n/a, total $1.04
concurrency: peak 3 at once (projected 2); critical path actual T1; projected T1 (17.3 min)
model mix: haiku 2 tasks $0.17, sonnet 2 tasks $0.87
quality: tests 19965 passed, 0 failed (last full run; newer fast run: 33 passed, 0 failed); first-time pass 2/4 (50%); rework dispatches 4; open incidents 0

task  model      pred  actual  delta             cost
T2    haiku      16.9     1.2  -15.7 (-93%)    $0.163  first-time miss
T1    sonnet     17.3     2.1  -15.2 (-88%)    $0.737  first-time miss
T3    sonnet      n/a     1.4  n/a             $0.136
T4    haiku       n/a     0.4  n/a             $0.007

takeaway: partial forecast 2 of 4; cost 134% over; biggest miss T2; biggest cost miss T1 (+$0.39)
