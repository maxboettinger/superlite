# superlite build report

projection: fixed forecast saved at lint 2026-12-02T23:37:05 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              18.0      37.3  +19.3 (+108%)
agent cost (USD, +rework)      1.45      1.80  +0.35 (+24%)
task-minutes                  24.3       4.5  -19.7 (-81%)
agents                           4        17  +13 (+325%)
cost split: agents $0.93, rework $0.87, coordinator n/a, total $1.80
concurrency: peak 3 at once (projected 2); critical path actual T1; projected T1 > T2 > T4 (18.0 min)
model mix: sonnet 4 tasks $1.80
quality: tests 18088 passed, 0 failed; first-time pass 2/4 (50%); rework dispatches 5; open incidents 0

task  model      pred  actual  delta             cost
T4    sonnet      6.1     0.9  -5.2 (-85%)     $0.163
T3    sonnet      6.3     1.2  -5.1 (-80%)     $0.321
T2    sonnet      5.9     1.1  -4.8 (-82%)     $0.614  first-time miss
T1    sonnet      6.0     1.3  -4.7 (-79%)     $0.705  first-time miss

takeaway: ran 108% slower than projected; cost 24% over; biggest miss T4; biggest cost miss T1 (+$0.26)
