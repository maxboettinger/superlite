# superlite build report

projection: fixed forecast saved at lint 2026-12-10T12:35:47

                         Projected    Actual  Delta
wall-clock (min)               3.5      64.0  +60.5 (+1743%)
agent cost (USD, +rework)      0.35      1.50  +1.14 (+323%)
task-minutes                   5.8       7.4  +1.6 (+27%)
agents                           3        11  +8 (+267%)
cost split: agents $0.95, rework $0.55, coordinator n/a, total $1.50
concurrency: peak 3 at once (projected 2); critical path actual T1; projected T1 > T2 (3.5 min)
model mix: sonnet 3 tasks $1.50
quality: tests 22 passed, 0 failed (fast run; no full run); first-time pass 0/3 (0%); rework dispatches 2; open incidents 1

task  model      pred  actual  delta             cost
T2    sonnet      1.8     2.8  +1.0 (+57%)     $0.245  first-time miss
T3    sonnet      2.3     3.3  +0.9 (+40%)     $0.693  first-time miss
T1    sonnet      1.7     1.3  -0.4 (-23%)     $0.561  first-time miss

takeaway: ran 1743% slower than projected; cost 323% over; biggest miss T2; biggest cost miss T3 (+$0.54)
