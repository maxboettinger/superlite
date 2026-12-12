# Coverage pass (brainstorming step 2, architectural size)

Before the question batch, check the request against every decision category below, so gaps surface before the plan instead of mid-build. It is on for architectural work in every mode; bounded and trivial work skip it. To turn it off, put `**Coverage:** off` in the spec or plan header (with a one-line reason), also when the user asks for that. A plan that migrates no stored data may use the compact form: `**Coverage:** compact` in the spec or plan header, and a table with only the rows that apply plus `Persistence and migration` as `n/a` (its basis says why no stored data migrates); a missing row reads as `n/a`. A migration of stored data writes every row: with that row missing or not `n/a`, lint checks the full table.

1. Read the spec, the code and the user's messages first. Add the project's own categories from `.superlite/coverage.md` (the same two-column table as below) when it exists.
2. Write the table into the design doc under `## Coverage` (`sl coverage` prints it with every row open): one row per category, `| Category | State | Basis |`. States:
   - `settled`: the spec, the code or the user answers it; the basis says where (spec section, `file:line`, the user's words).
   - `ruled`: you assume a default; the basis is the decision, and the doc gets a `Ruling: <decision> (because <reason>; cost if wrong: <cost>)` line.
   - `n/a`: the category does not apply; the basis says why, in a few words.
   - `spike`: a research unknown nobody can answer yet; the basis names the spike task (`S1`). Spikes are small tasks at the front of the plan, never questions.
   - `open`: a question for the user; the basis is the question.
3. Rank the open rows by what the answer saves (major and uncertain first, then rows whose answer shrinks the plan or makes a task mechanical) and ask them with `AskUserQuestion`: 4 per call, recommended option first, at most 2 calls (no question tool: at most 4 numbered questions per message and no question after them; rows past the fourth are asked after the reply); each answered row becomes `settled` (the answer) or `ruled`. Rows past the cap become `ruled`, the basis a `Ruling:` the user can veto; a major or uncertain row is never ruled away by the cap. Never ask what the spec or code already answers. AI orchestrator: only major or uncertain rows become questions; minor and medium ones are `ruled`.
4. Unattended (AI orchestrator with the user away or saying "decide yourself", or `AskUserQuestion` failing, as in a headless run): rule every minor or medium open row with its sensible default. A major or uncertain row stays `open`, its basis the question: hold the work that depends on it, and the closing report lists it as a question next to the rulings. A user who says they are present is attended: ask first, and rule only when the call fails.
5. Human orchestrator: the review plan carries the same three-column table under `## Coverage`, one row per category, the basis in plain words and no row open; plan lint checks it there, and the machine plan copies it unchanged.
6. `plan_tools lint` reports `COVERAGE:` for a missing, open or malformed row (compact: only a `Persistence and migration` row that is missing or not `n/a`, which then checks the full table) (plan-level: it never blocks stable tasks) and a `NOTE:` for a machine plan without the section; a review plan without one gets no line. `sl coverage check FILE` runs the same check on a review plan or spec.

## Categories

| Category | Asks about |
|---|---|
| Scope and success criteria | what is in, what is out (non-goals), how success is measured |
| Domain and data model | entities, fields, relations and invariants |
| Persistence and migration | storage, schema, and migration of existing data |
| Interfaces and contracts | calls to and from existing modules, APIs and formats that must not break |
| UI states | empty, loading, error, offline, permissions, accessibility, localisation |
| Concurrency and state ownership | who owns which state, parallel access, ordering |
| Error handling and recovery | failures, retries, partial writes, corrupt input, messages the user sees |
| Security and privacy | access control, secrets, personal data, untrusted input |
| Performance and limits | sizes, latency, quotas, timeouts |
| Observability | logs, metrics, how a failure gets noticed |
| Testing strategy | test levels, test data and fixtures |
| Compatibility | platforms and stack (a new project's platform is never assumed: settle or rule it by name), versions, backward compatibility |
| Rollout | release order, feature flags, rollback |
| Research unknowns | what nobody knows yet: a spike task, never a question |
