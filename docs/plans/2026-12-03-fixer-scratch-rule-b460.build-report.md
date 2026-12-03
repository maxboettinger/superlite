# superlite build report

projection: fixed forecast saved at lint 2026-12-03T03:46:08

                         Projected    Actual  Delta
wall-clock (min)               4.7       0.5  -4.2 (-89%)
agent cost (USD, +rework)      0.04      0.14  +0.10 (+234%)
task-minutes                   4.7       0.5  -4.2 (-89%)
agents                           1         4  +3 (+300%)
cost split: agents $0.14, rework $0.00, coordinator $0.14 (9 turns, context median 19.5k, peak 24.2k; session $0.14), coordinator per task $0.14 (target $1.00), total $0.28
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (4.7 min)
model mix: sonnet 1 tasks $0.14, coordinator sonnet $0.14
quality: tests 18171 passed, 0 failed; first-time pass 1/1 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      4.7     0.5  -4.2 (-89%)     $0.139

takeaway: ran 89% faster than projected; cost 234% over; biggest miss T1; biggest cost miss T1 (+$0.10)
