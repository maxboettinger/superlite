# superlite build report

projection: fixed forecast saved at lint 2026-12-03T01:33:35 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              29.4     158.1  +128.6 (+437%)
agent cost (USD, +rework)     18.40     27.69  +9.29 (+50%)
task-minutes                 151.6     263.6  +112.0 (+74%)
agents                          22        58  +36 (+164%)
cost split: agents $25.86, rework $1.83, coordinator $3.50 (40 turns, context median 328.9k, peak 354.3k; session $17.19), coordinator per task $0.16 (target $1.00), total $31.18
concurrency: peak 19 at once (projected 10); critical path actual T1 T4; projected T1 > T3 > T21 > T22 (23.1 min)
model mix: haiku 1 tasks $0.01, sonnet 21 tasks $27.68, coordinator opus $3.50
quality: tests 18203 passed, 0 failed (last full run; newer fast run: 2 passed, 0 failed); first-time pass 5/22 (22%); rework dispatches 12; open incidents 17

task  model      pred  actual  delta             cost
T14   sonnet      7.3    30.2  +22.9 (+314%)   $2.015
T13   sonnet      7.2    25.6  +18.4 (+256%)   $1.609  first-time miss
T17   sonnet      7.2    25.2  +18.0 (+250%)   $1.503  first-time miss
T10   sonnet      7.2    24.0  +16.8 (+234%)   $1.677  first-time miss
T12   sonnet      7.1    23.4  +16.3 (+229%)   $0.815  first-time miss
(+17 smaller misses; `sl report --json` lists all)

takeaway: ran 437% slower than projected; cost 50% over; biggest miss T14; biggest cost miss T19 (+$1.55)
