# superlite build report

projection: fixed forecast saved at lint 2026-12-09T10:17:09 (plan edited since); partial forecast: 14 of 19 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a     121.2  n/a
agent cost (USD, +rework)      4.81      8.04  +3.23 (+67%)
task-minutes                 227.8      51.8  -176.1 (-77%)
agents                         n/a        83  n/a
cost split: agents $5.23, rework $5.39, coordinator $24.49 (290 turns, context median 260.9k, peak 361.0k, 1 compaction, largest 368.8k tokens; session $26.02), coordinator per task $1.29 (target $1.00), total $35.11
concurrency: peak 9 at once (projected 7); critical path actual B1 B2 B3; projected B1 > B2 > B5 > B8 (64.6 min)
model mix: haiku 1 tasks $0.01, sonnet 18 tasks $10.61, coordinator opus $24.49
quality: tests 20333 passed, 0 failed (last full run; newer fast run: 3 passed, 0 failed); first-time pass 7/19 (36%); rework dispatches 25; open incidents 3

task  model      pred  actual  delta             cost
D1    sonnet     17.5     0.4  -17.1 (-98%)    $0.264  first-time miss
B2    sonnet     16.6     1.0  -15.6 (-94%)    $0.228
F2    sonnet     16.9     1.3  -15.6 (-92%)    $0.818  first-time miss
B7    sonnet     15.6     0.6  -15.0 (-96%)    $0.119  first-time miss
F1    sonnet     15.6     0.7  -15.0 (-96%)    $0.134
(+14 smaller misses; `sl report --json` lists all)

takeaway: partial forecast 14 of 19; cost 67% over; biggest miss D1; biggest cost miss F3 (+$2.39)
