# superlite build report

projection: fixed forecast saved at lint 2026-12-03T00:38:22 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              11.8       3.0  -8.8 (-74%)
agent cost (USD, +rework)      0.62      0.50  -0.12 (-19%)
task-minutes                  11.8       2.9  -8.9 (-76%)
agents                           2         3  +1 (+50%)
cost split: agents $0.50, rework $0.00, coordinator n/a, total $0.50
concurrency: peak 1 at once (projected 1); critical path actual T1 T2; projected T1 > T2 (11.8 min)
model mix: sonnet 2 tasks $0.50
quality: tests 18109 passed, 0 failed; first-time pass 2/2 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      6.6     1.2  -5.4 (-82%)     $0.330
T2    sonnet      5.3     1.7  -3.6 (-68%)     $0.174

takeaway: ran 74% faster than projected; cost 19% under; biggest miss T1; biggest cost miss T1 (-$0.10)
