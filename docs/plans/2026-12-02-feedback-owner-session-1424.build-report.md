# superlite build report

projection: fixed forecast saved at lint 2026-12-02T19:36:48

                         Projected    Actual  Delta
wall-clock (min)               8.1       1.0  -7.1 (-88%)
agent cost (USD, +rework)      0.12      0.18  +0.06 (+50%)
task-minutes                   8.1       1.0  -7.1 (-88%)
agents                           1         4  +3 (+300%)
cost split: agents $0.18, rework $0.00, coordinator n/a, total $0.18
concurrency: peak 1 at once (projected 1); critical path actual T1; projected T1 (8.1 min)
model mix: sonnet 1 tasks $0.18
quality: tests 17687 passed, 1 failed (last full run; newer fast run: 20 passed, 0 failed); first-time pass 1/1 (100%); rework dispatches 0; open incidents 0

task  model      pred  actual  delta             cost
T1    sonnet      8.1     1.0  -7.1 (-88%)     $0.178

takeaway: ran 88% faster than projected; cost 50% over; biggest miss T1
