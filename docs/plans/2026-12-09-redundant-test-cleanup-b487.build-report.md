# superlite build report

projection: fixed forecast saved at lint 2026-12-09T09:24:04

                         Projected    Actual  Delta
wall-clock (min)              15.8      16.3  +0.5 (+3%)
agent cost (USD, +rework)      0.12      0.69  +0.57 (+466%)
task-minutes                  32.3       3.0  -29.3 (-91%)
agents                           4        10  +6 (+150%)
cost split: agents $0.44, rework $0.25, coordinator n/a, total $0.69
concurrency: peak 3 at once (projected 3); critical path actual T4; projected T1 > T3 (15.8 min)
model mix: haiku 1 tasks $0.02, sonnet 3 tasks $0.67
quality: tests 19927 passed, 0 failed; first-time pass 2/4 (50%); rework dispatches 3; open incidents 0

task  model      pred  actual  delta             cost
T4    sonnet      8.6     0.4  -8.2 (-96%)     $0.277  first-time miss
T3    sonnet      7.8     0.4  -7.5 (-96%)     $0.175  first-time miss
T2    haiku       7.9     1.0  -6.9 (-88%)     $0.020
T1    sonnet      8.0     1.3  -6.6 (-83%)     $0.219

takeaway: ran 3% slower than projected; cost 466% over; biggest miss T4; biggest cost miss T4 (+$0.24)
