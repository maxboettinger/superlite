# superlite build report

projection: fixed forecast saved at lint 2026-12-09T09:30:10 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              20.3      15.1  -5.3 (-26%)
agent cost (USD, +rework)      1.14      0.86  -0.28 (-25%)
task-minutes                  30.2      26.0  -4.2 (-14%)
agents                           3         5  +2 (+67%)
cost split: agents $0.86, rework $0.00, coordinator n/a, total $0.86
concurrency: peak 2 at once (projected 2); critical path actual T2 T3; projected T1 > T3 (20.3 min)
model mix: sonnet 3 tasks $0.86
quality: tests 19977 passed, 0 failed (last full run; newer fast run: 4 passed, 0 failed); first-time pass 3/3 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T3    sonnet      9.6     0.3  -9.3 (-97%)     $0.069
T2    sonnet      9.9    14.4  +4.5 (+45%)     $0.425
T1    sonnet     10.7    11.2  +0.6 (+5%)      $0.366

takeaway: ran 26% faster than projected; cost 25% under; biggest miss T3; biggest cost miss T3 (-$0.19)
