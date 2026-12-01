# superlite build report

projection: fixed forecast saved at lint 2026-12-01T13:48:52 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              11.7      45.1  +33.4 (+286%)
agent cost (USD, +rework)      0.55      3.22  +2.67 (+490%)
task-minutes                  22.9       8.4  -14.5 (-63%)
agents                           6        19  +13 (+217%)
cost split: agents $1.59, rework $1.62, coordinator n/a, total $3.22
concurrency: peak 5 at once (projected 3); critical path actual T2 T6; projected T1 > T4 > T6 (11.7 min)
model mix: sonnet 6 tasks $3.22
quality: tests 16330 passed, 0 failed (last full run; newer fast run: 1 passed, 0 failed); first-time pass 2/6 (33%); rework dispatches 4; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      4.2     1.0  -3.1 (-76%)     $0.621  first-time miss
T6    sonnet      3.1     0.3  -2.7 (-89%)     $0.198  first-time miss
T4    sonnet      4.4     1.8  -2.6 (-59%)     $0.375
T3    sonnet      4.4     2.0  -2.4 (-54%)     $1.209  first-time miss
T2    sonnet      3.3     1.3  -2.0 (-60%)     $0.472  first-time miss
(+1 smaller misses; `sl report --json` lists all)

takeaway: ran 286% slower than projected; cost 490% over; biggest miss T1
