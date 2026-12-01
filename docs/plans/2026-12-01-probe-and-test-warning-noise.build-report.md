# superlite build report

projection: fixed forecast saved at lint 2026-12-01T02:16:14

                         Projected    Actual  Delta
wall-clock (min)               3.2       7.7  +4.5 (+142%)
agent cost (USD, +rework)      0.16      0.46  +0.30 (+192%)
task-minutes                   6.3      14.7  +8.4 (+134%)
agents                           2         4  +2 (+100%)
cost split: agents $0.46, rework $0.00, coordinator n/a, total $0.46
concurrency: peak 2 at once (projected 2); critical path actual T1; projected T1 (3.2 min)
model mix: sonnet 2 tasks $0.46
quality: tests 15978 passed, 0 failed; first-time pass 1/2 (50%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      3.2     7.7  +4.5 (+142%)    $0.245
T2    sonnet      3.1     7.0  +3.9 (+125%)    $0.218  first-time miss

takeaway: ran 142% slower than projected; cost 192% over; biggest miss T1
