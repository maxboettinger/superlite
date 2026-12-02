# superlite build report

projection: fixed forecast saved at lint 2026-12-02T18:42:06

                         Projected    Actual  Delta
wall-clock (min)              15.7      17.2  +1.4 (+9%)
agent cost (USD, +rework)      0.50      1.27  +0.78 (+157%)
task-minutes                  29.6       5.8  -23.9 (-80%)
agents                           4        11  +7 (+175%)
cost split: agents $1.07, rework $0.21, coordinator n/a, total $1.27
concurrency: peak 3 at once (projected 3); critical path actual T2; projected T3 > T4 (15.7 min)
model mix: sonnet 4 tasks $1.27
quality: tests 17568 passed, 0 failed; first-time pass 2/4 (50%); rework dispatches 2; open incidents 0

task  model      pred  actual  delta             cost
T4    sonnet      7.3     0.7  -6.7 (-91%)     $0.183
T2    sonnet      7.5     1.2  -6.4 (-85%)     $0.334  first-time miss
T3    sonnet      8.4     2.8  -5.6 (-67%)     $0.424
T1    sonnet      6.4     1.2  -5.2 (-82%)     $0.332  first-time miss

takeaway: ran 9% slower than projected; cost 157% over; biggest miss T4
