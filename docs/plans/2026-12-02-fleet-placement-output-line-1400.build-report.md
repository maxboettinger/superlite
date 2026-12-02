# superlite build report

projection: fixed forecast saved at lint 2026-12-02T17:10:53

                         Projected    Actual  Delta
wall-clock (min)               9.2       1.3  -7.9 (-86%)
agent cost (USD, +rework)      0.07      0.20  +0.13 (+188%)
task-minutes                   9.2       1.3  -7.9 (-86%)
agents                           1         4  +3 (+300%)
cost split: agents $0.20, rework $0.00, coordinator n/a, total $0.20
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (9.2 min)
model mix: sonnet 1 tasks $0.20
quality: tests 17200 passed, 0 failed; first-time pass 1/1 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      9.2     1.3  -7.9 (-86%)     $0.199

takeaway: ran 86% faster than projected; cost 188% over; biggest miss T1
