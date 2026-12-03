# superlite build report

projection: fixed forecast saved at lint 2026-12-03T03:12:05 (plan edited since)

                         Projected    Actual  Delta
wall-clock (min)               4.6     123.1  +118.6 (+2600%)
agent cost (USD, +rework)      0.51      3.27  +2.76 (+546%)
task-minutes                   4.6       2.2  -2.4 (-53%)
agents                           1        21  +20 (+2000%)
cost split: agents $0.35, rework $2.92, coordinator $0.35 (19 turns, context median 36.9k, peak 43.1k; session $0.35), coordinator per task $0.35 (target $1.00), total $3.62
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (4.6 min)
model mix: sonnet 1 tasks $3.27, coordinator sonnet $0.35
quality: tests 18218 passed, 0 failed; first-time pass 0/1 (0%); rework dispatches 10; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      4.6     2.2  -2.4 (-53%)     $3.271  first-time miss

takeaway: ran 2600% slower than projected; cost 546% over; biggest miss T1; biggest cost miss T1 (+$2.76)
