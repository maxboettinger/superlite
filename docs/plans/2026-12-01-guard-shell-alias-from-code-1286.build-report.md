# superlite build report

projection: fixed forecast saved at lint 2026-12-01T03:57:34

                         Projected    Actual  Delta
wall-clock (min)               3.5      26.0  +22.5 (+639%)
agent cost (USD, +rework)      0.12      1.20  +1.08 (+887%)
task-minutes                   3.5       1.5  -2.0 (-57%)
agents                           1         5  +4 (+400%)
cost split: agents $0.50, rework $0.70, coordinator n/a, total $1.20
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (3.5 min)
model mix: sonnet 1 tasks $1.20
quality: tests 16178 passed, 0 failed (last full run; newer fast run: 593 passed, 0 failed); first-time pass 0/1 (0%); rework dispatches 2; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      3.5     1.5  -2.0 (-57%)     $1.202  first-time miss

takeaway: ran 639% slower than projected; cost 887% over; biggest miss T1
