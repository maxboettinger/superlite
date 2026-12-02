# superlite build report

projection: fixed forecast saved at lint 2026-12-02T18:49:50

                         Projected    Actual  Delta
wall-clock (min)              14.9      21.1  +6.2 (+42%)
agent cost (USD, +rework)      0.25      0.76  +0.50 (+198%)
task-minutes                  14.9       4.2  -10.6 (-72%)
agents                           2         5  +3 (+150%)
cost split: agents $0.66, rework $0.10, coordinator n/a, total $0.76
concurrency: peak 1 at once (projected 1); critical path actual T1 T2; projected T1 > T2 (14.9 min)
model mix: sonnet 2 tasks $0.76
quality: tests 17577 passed, 0 failed; first-time pass 0/2 (0%); rework dispatches 1; open incidents 0

task  model      pred  actual  delta             cost
T2    sonnet      7.4     1.7  -5.7 (-78%)     $0.385  first-time miss
T1    sonnet      7.5     2.6  -4.9 (-66%)     $0.374  first-time miss

takeaway: ran 42% slower than projected; cost 198% over; biggest miss T2
