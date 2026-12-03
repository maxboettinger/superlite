# superlite build report

projection: fixed forecast saved at lint 2026-12-03T03:15:47

                         Projected    Actual  Delta
wall-clock (min)               7.4       1.0  -6.3 (-86%)
agent cost (USD, +rework)      0.42      0.32  -0.10 (-23%)
task-minutes                   7.4       1.0  -6.3 (-86%)
agents                           1         5  +4 (+400%)
cost split: agents $0.32, rework $0.00, coordinator n/a, total $0.32
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (7.4 min)
model mix: sonnet 1 tasks $0.32
quality: tests 18154 passed, 0 failed; first-time pass 1/1 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      7.4     1.0  -6.3 (-86%)     $0.320

takeaway: ran 86% faster than projected; cost 23% under; biggest miss T1; biggest cost miss T1 (-$0.10)
