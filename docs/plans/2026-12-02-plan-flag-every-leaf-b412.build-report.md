# superlite build report

projection: fixed forecast saved at lint 2026-12-02T02:26:02 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)              16.1      10.8  -5.3 (-33%)
agent cost (USD, +rework)      0.02      0.71  +0.69 (+3661%)
task-minutes                  39.4       5.0  -34.4 (-87%)
agents                           5         7  +2 (+40%)
cost split: agents $0.62, rework $0.09, coordinator n/a, total $0.71
concurrency: peak 3 at once (projected 4); critical path actual T1 T3; projected T1 > T5 (16.1 min)
model mix: sonnet 5 tasks $0.71
quality: tests 16804 passed, 0 failed; first-time pass 4/5 (80%); rework dispatches 1; open incidents 0

task  model      pred  actual  delta             cost
T3    sonnet      8.2     0.7  -7.5 (-91%)     $0.230  first-time miss
T1    sonnet      7.9     0.6  -7.3 (-92%)     $0.159
T4    sonnet      7.6     0.9  -6.6 (-88%)     $0.070
T2    sonnet      7.5     0.9  -6.6 (-88%)     $0.070
T5    sonnet      8.2     1.8  -6.4 (-78%)     $0.184

takeaway: ran 33% faster than projected; cost 3661% over; biggest miss T3
