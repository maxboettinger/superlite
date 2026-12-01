# superlite build report

projection: fixed forecast saved at lint 2026-12-01T01:13:21 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              11.2      24.3  +13.1 (+117%)
agent cost (USD, +rework)      0.23      1.41  +1.18 (+517%)
task-minutes                  11.2       7.9  -3.4 (-30%)
agents                           2         7  +5 (+250%)
cost split: agents $1.25, rework $0.16, coordinator n/a, total $1.41
concurrency: peak 1 at once (projected 1); critical path actual T1 T2; projected T1 > T2 (11.2 min)
model mix: sonnet 2 tasks $1.41
quality: tests 15879 passed, 0 failed; first-time pass 0/2 (0%); rework dispatches 1; open incidents 1

task  model      pred  actual  delta             cost
T1    sonnet      5.5     2.0  -3.5 (-63%)     $0.473  first-time miss
T2    sonnet      5.7     5.8  +0.1 (+2%)      $0.935  first-time miss

takeaway: ran 117% slower than projected; cost 517% over; biggest miss T1
