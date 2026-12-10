# superlite build report

projection: fixed forecast saved at lint 2026-12-09T22:07:36 (plan edited since); partial forecast: 2 of 3 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      76.6  n/a
agent cost (USD, +rework)      0.73      2.65  +1.92 (+263%)
task-minutes                  16.5       6.3  -10.3 (-62%)
agents                         n/a        18  n/a
cost split: agents $1.05, rework $1.90, coordinator n/a, total $2.94
concurrency: peak 3 at once (projected 1); critical path actual T1; projected T1 > T2 (16.5 min)
model mix: sonnet 3 tasks $2.94
quality: tests 22035 passed, 0 failed (last full run; newer fast run: 45 passed, 0 failed); first-time pass 0/3 (0%); rework dispatches 9; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      8.3     2.5  -5.8 (-70%)     $2.051  first-time miss
T2    sonnet      8.3     3.8  -4.5 (-54%)     $0.598  first-time miss
T3    sonnet      n/a     0.9  n/a             $0.294  first-time miss

takeaway: partial forecast 2 of 3; cost 263% over; biggest miss T1; biggest cost miss T1 (+$1.70)
