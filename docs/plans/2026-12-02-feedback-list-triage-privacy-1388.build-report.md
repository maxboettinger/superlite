# superlite build report

projection: fixed forecast saved at lint 2026-12-02T15:18:36 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              27.3      69.2  +41.9 (+153%)
agent cost (USD, +rework)      0.57      1.64  +1.07 (+188%)
task-minutes                  41.4       3.4  -38.0 (-92%)
agents                           3        11  +8 (+267%)
cost split: agents $0.71, rework $0.93, coordinator n/a, total $1.64
concurrency: peak 2 at once (projected 2); critical path actual T1; projected T1 > T3 (27.3 min)
model mix: sonnet 3 tasks $1.64
quality: tests 16878 passed, 1 failed (last full run; newer fast run: 31 passed, 0 failed); first-time pass 1/3 (33%); rework dispatches 4; open incidents 0

task  model      pred  actual  delta             cost
T2    sonnet     14.1     1.3  -12.8 (-91%)    $0.277
T3    sonnet     13.3     0.6  -12.7 (-96%)    $0.312  first-time miss
T1    sonnet     14.1     1.5  -12.6 (-89%)    $1.054  first-time miss

takeaway: ran 153% slower than projected; cost 188% over; biggest miss T2
