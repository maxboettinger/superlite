# superlite build report

projection: fixed forecast saved at lint 2026-12-09T09:21:27 (plan edited since); partial forecast: 6 of 9 tasks (only those compared; wall-clock and agents not compared)

                         Projected    Actual  Delta
wall-clock (min)               n/a      78.2  n/a
agent cost (USD, +rework)      2.78      4.19  +1.41 (+51%)
task-minutes                  44.8      26.0  -18.8 (-42%)
agents                         n/a        28  n/a
cost split: agents $3.31, rework $1.66, coordinator $9.46 (137 turns, context median 214.6k, peak 284.0k; session $10.40), coordinator per task $1.05 (target $1.00), total $14.43
concurrency: peak 5 at once (projected 6); critical path actual T6; projected T4a (8.4 min)
model mix: opus 1 tasks $1.78, sonnet 8 tasks $3.19, coordinator opus $9.46
quality: tests 20010 passed, 0 failed (last full run; newer fast run: 2 passed, 0 failed); first-time pass 3/9 (33%); rework dispatches 14; open incidents 3

task  model      pred  actual  delta             cost
T4a   sonnet      8.4     3.2  -5.2 (-62%)     $0.239  first-time miss
T4b   sonnet      8.4     4.9  -3.5 (-42%)     $0.191
T6    sonnet      6.7     3.2  -3.5 (-52%)     $0.551  first-time miss
T2    sonnet      6.7     4.2  -2.5 (-37%)     $0.763  first-time miss
T5    sonnet      6.5     4.2  -2.3 (-36%)     $0.661  first-time miss
(+4 smaller misses; `sl report --json` lists all)

takeaway: partial forecast 6 of 9; cost 51% over; biggest miss T4a; biggest cost miss T2 (+$0.48)
