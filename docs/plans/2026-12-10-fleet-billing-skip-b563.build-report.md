# superlite build report

projection: fixed forecast saved at lint 2026-12-10T11:54:52

                         Projected    Actual  Delta
wall-clock (min)               3.8       2.0  -1.8 (-48%)
agent cost (USD, +rework)      0.39      0.40  +0.01 (+4%)
task-minutes                   3.8       2.0  -1.8 (-48%)
agents                           1         3  +2 (+200%)
cost split: agents $0.40, rework $0.00, coordinator n/a, total $0.40
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (3.8 min)
model mix: sonnet 1 tasks $0.40
quality: tests 23039 passed, 0 failed; first-time pass 1/1 (100%); rework dispatches 0; open incidents 1

task  model      pred  actual  delta             cost
T1    sonnet      3.8     2.0  -1.8 (-48%)     $0.399

takeaway: ran 48% faster than projected; cost 4% over; biggest miss T1; biggest cost miss T1 (+$0.01)
