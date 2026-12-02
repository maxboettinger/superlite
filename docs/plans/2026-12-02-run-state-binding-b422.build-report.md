# superlite build report

projection: fixed forecast saved at lint 2026-12-02T18:34:56

                         Projected    Actual  Delta
wall-clock (min)               9.1      30.2  +21.2 (+234%)
agent cost (USD, +rework)      0.66      1.48  +0.82 (+125%)
task-minutes                  23.8       7.9  -15.9 (-67%)
agents                           6        17  +11 (+183%)
cost split: agents $1.24, rework $0.24, coordinator n/a, total $1.48
concurrency: peak 3 at once (projected 5); critical path actual T6; projected T6 > T4 (9.1 min)
model mix: sonnet 6 tasks $1.48
quality: tests 17515 passed, 0 failed (last full run; newer fast run: 22 passed, 0 failed); first-time pass 4/6 (66%); rework dispatches 2; open incidents 0

task  model      pred  actual  delta             cost
T2    sonnet      4.4     0.7  -3.7 (-85%)     $0.157
T4    sonnet      4.6     1.1  -3.4 (-75%)     $0.308
T3    sonnet      3.5     0.7  -2.9 (-81%)     $0.178
T1    sonnet      3.5     0.7  -2.8 (-81%)     $0.178
T5    sonnet      3.4     0.7  -2.7 (-80%)     $0.283  first-time miss
(+1 smaller misses; `sl report --json` lists all)

takeaway: ran 234% slower than projected; cost 125% over; biggest miss T2
