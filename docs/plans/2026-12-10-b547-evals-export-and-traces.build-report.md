# superlite build report

projection: fixed forecast saved at lint 2026-12-10T00:19:29 (plan edited since); partial forecast: 3 of 5 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      26.9  n/a
agent cost (USD, +rework)      1.07      0.96  -0.11 (-11%)
task-minutes                  30.2       3.3  -26.9 (-89%)
agents                         n/a        17  n/a
cost split: agents $0.75, rework $0.54, coordinator n/a, total $1.29
concurrency: peak 4 at once (projected 2); critical path actual T1; projected T1 > T3 (20.8 min)
model mix: haiku 1 tasks $0.01, sonnet 4 tasks $1.28
quality: tests 22002 passed, 0 failed (last full run; newer fast run: 31 passed, 0 failed); first-time pass 3/5 (60%); rework dispatches 3; open incidents 1

task  model      pred  actual  delta             cost
T1    sonnet     10.1     0.8  -9.2 (-92%)     $0.525  first-time miss
T3    sonnet     10.7     1.5  -9.2 (-86%)     $0.421  first-time miss
T2    haiku       9.4     1.0  -8.4 (-90%)     $0.012
T4    sonnet      n/a     0.8  n/a             $0.150
T5    sonnet      n/a     0.8  n/a             $0.183

takeaway: partial forecast 3 of 5; cost 11% under; biggest miss T1; biggest cost miss T3 (-$0.10)
