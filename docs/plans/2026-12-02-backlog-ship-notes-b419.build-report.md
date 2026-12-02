# superlite build report

projection: fixed forecast saved at lint 2026-12-02T17:41:02 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              17.9      26.7  +8.8 (+49%)
agent cost (USD, +rework)      0.69      2.03  +1.34 (+193%)
task-minutes                  51.0       5.3  -45.6 (-90%)
agents                           6        15  +9 (+150%)
cost split: agents $1.35, rework $0.69, coordinator n/a, total $2.03
concurrency: peak 5 at once (projected 4); critical path actual T3; projected T2 > T5 (17.9 min)
model mix: sonnet 6 tasks $2.03
quality: tests 17367 passed, 0 failed (last full run; newer fast run: 4 passed, 0 failed); first-time pass 2/6 (33%); rework dispatches 4; open incidents 1

task  model      pred  actual  delta             cost
T2    sonnet      9.0     0.9  -8.1 (-90%)     $0.555  first-time miss
T5    sonnet      8.9     0.9  -8.0 (-90%)     $0.246  first-time miss
T1    sonnet      8.9     0.8  -8.0 (-91%)     $0.378  first-time miss
T4    sonnet      8.2     0.7  -7.5 (-91%)     $0.156
T3    sonnet      8.2     0.8  -7.3 (-90%)     $0.502  first-time miss
(+1 smaller misses; `sl report --json` lists all)

takeaway: ran 49% slower than projected; cost 193% over; biggest miss T2
