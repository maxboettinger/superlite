# superlite build report

projection: fixed forecast saved at lint 2026-12-10T00:09:56 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              10.7       3.6  -7.1 (-67%)
agent cost (USD, +rework)      0.91      0.84  -0.07 (-8%)
task-minutes                  49.6       6.4  -43.3 (-87%)
agents                           5        18  +13 (+260%)
cost split: agents $0.84, rework $0.00, coordinator n/a, total $0.84
concurrency: peak 4 at once (projected 5); critical path actual T1; projected T4 (10.7 min)
model mix: haiku 2 tasks $0.02, sonnet 3 tasks $0.81
quality: tests 21995 passed, 0 failed; first-time pass 5/5 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T4    sonnet     10.7     1.1  -9.6 (-90%)     $0.255
T3    sonnet     10.1     0.9  -9.2 (-91%)     $0.138
T5    haiku       9.3     0.5  -8.8 (-94%)     $0.010
T2    haiku       9.3     0.8  -8.5 (-91%)     $0.014
T1    sonnet     10.1     3.0  -7.1 (-70%)     $0.419

takeaway: ran 67% faster than projected; cost 8% under; biggest miss T4; biggest cost miss T1 (+$0.24)
