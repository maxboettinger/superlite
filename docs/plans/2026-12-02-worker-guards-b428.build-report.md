# superlite build report

projection: fixed forecast saved at lint 2026-12-02T15:11:57 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)               6.9      43.0  +36.1 (+521%)
agent cost (USD, +rework)      0.34      0.76  +0.43 (+127%)
task-minutes                  19.7       3.7  -16.0 (-81%)
agents                           3         5  +2 (+67%)
cost split: agents $0.65, rework $0.11, coordinator n/a, total $0.76
concurrency: peak 3 at once (projected 3); critical path actual T3; projected T1 (6.9 min)
model mix: sonnet 3 tasks $0.76
quality: tests 17011 passed, 0 failed (last full run; newer fast run: 273 passed, 0 failed); first-time pass 2/3 (66%); rework dispatches 1; open incidents 0

task  model      pred  actual  delta             cost
T3    sonnet      6.5     0.9  -5.5 (-86%)     $0.279  first-time miss
T2    sonnet      6.3     0.9  -5.4 (-85%)     $0.164
T1    sonnet      6.9     1.9  -5.0 (-73%)     $0.322

takeaway: ran 521% slower than projected; cost 127% over; biggest miss T3
