# superlite build report

projection: fixed forecast saved at lint 2026-12-02T18:06:00 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)               9.1      14.8  +5.7 (+63%)
agent cost (USD, +rework)      0.16      0.41  +0.25 (+152%)
task-minutes                   9.1       1.8  -7.2 (-80%)
agents                           1         5  +4 (+400%)
cost split: agents $0.28, rework $0.13, coordinator n/a, total $0.41
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (9.1 min)
model mix: sonnet 1 tasks $0.41
quality: tests 17389 passed, 0 failed; first-time pass 0/1 (0%); rework dispatches 1; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      9.1     1.8  -7.2 (-80%)     $0.412  first-time miss

takeaway: ran 63% slower than projected; cost 152% over; biggest miss T1
