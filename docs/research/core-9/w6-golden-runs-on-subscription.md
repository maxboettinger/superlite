# Golden runs and subscription accounts

Golden runs already run on subscription logins: every lead and worker is an interactive Claude Code session in a Herdr pane, started on an account folder that `claude-profile` lists, and no code path sets an API key or a provider override. "Paid" in the help text and in `docs/release.md` means subscription quota and time, and only the account switch at start is automatic: an account that runs out in the middle of a case is not swapped.

## 1. How a golden run starts its sessions

- `sl release` calls `_golden`, which calls `golden.run` (`release.py:172`). `sl golden run` reaches the same `run` (`golden.py:556`).
- Each case runs `_attempt`: `seal.seal`, then `seal.start` (`golden.py:307-308`). `start` runs `backlog_run.py start` in the clone with the environment of `_env()` (`golden_seal.py:166-168`, `golden_seal.py:114`).
- `backlog_run` starts the lead with `fleet_lead.spawn_lead` (`backlog_run.py:660`). The lead takes its account from `fleet.choose_account(..., lead=True)` (`fleet_lead.py:165`). That function reads `claude-profile usage` and `list` (`fleet.py:555`), drops accounts marked signed out (`fleet.py:562-563`), prefers accounts under `lead_weekly_max` (`fleet.py:577-586`) and calls `accounts.pick_account` (`fleet.py:587`). The chosen account's config folder comes from the listing (`fleet.py:608`).
- The lead environment is `lead_env`: fleet variables, `CLAUDE_CONFIG_DIR` only when the folder is not the default one, and the `PASS_THROUGH` keys (`fleet_lead.py:89-104`). The lead command line holds `--model`, `--effort`, `--permission-mode auto`, the gh seal settings and `--plugin-dir` (`fleet_lead.py:72-86`).
- Workers go through the same `choose_account` and get `worker_env` (`fleet.py:390-401`), which has the same shape.
- With `--machine M`, `golden_remote` runs the whole attempt on the host with "the host's own herdr, accounts and paths" (`golden_remote.py:5`). A remote worker clears `CLAUDE_CONFIG_DIR` and sets it only when the pick names a folder (`fleet_remote_worker.py:248-251`).
- Headless calls: `accounts.logged_in` runs `claude auth status --json` on a folder (`accounts.py:114-129`). I found no `claude -p` call in the golden scripts (Grep `claude -p` over `golden*`, no match).

## 2. API keys, provider overrides, other billing

No path uses them. Evidence:

- `PASS_THROUGH` holds only `CLAUDE_CODE_PLUGIN_CACHE_DIR` and `GH_CONFIG_DIR` (`fleet.py:99`). Lead and worker environments are built from scratch, not copied from the caller (`fleet_lead.py:90-103`, `fleet.py:391-397`).
- `golden_seal._env` copies the caller environment minus `DROP_ENV` and `SUPERLITE_FLEET_*` (`golden_seal.py:39`, `golden_seal.py:61`). It removes no `ANTHROPIC_*` key, but it feeds only the `backlog_run` and git subprocesses. The session itself gets the environment of `lead_env`.
- Grep for `API_KEY|ANTHROPIC_|OPENAI_|GEMINI_|apiKeyHelper` over the golden, fleet, accounts, backlog_run and release scripts found none.
- Unverified: Herdr may let a pane inherit the Herdr server environment. If an `ANTHROPIC_API_KEY` sat there, Claude Code could pick it up. I did not read the Herdr pane start code.

## 3. What "paid" means

- `release.py:272`: "it still runs the paid golden cases (minor 2, major 3 lead runs, a red one once more)".
- `release.py:273`: "skip the paid golden cases; only with --dry-run".
- `docs/release.md:17` and `docs/release.md:20`: "refuses with exit 2 before any golden batch is paid for".
- `docs/release.md:38`: "`--dry-run` runs the paid golden batches too".

With subscription logins this is subscription quota and wall time. The scoring also measures cost in `cost_usd` (`golden.py:44`, `golden.py:76`); that figure is an API price estimate from token counts (unverified, I did not read `batch_cost`), not a bill.

## 4. Logged out or out of quota during a batch

- At lead start: `_skip` rejects a signed out account, an unreadable reading, 5 hour or weekly usage at the limit, and a full weekly scoped model limit (`accounts.py:223-240`). `pick_account` takes the best account left (`accounts.py:243-261`). If none is left, `choose_account` prints `BLOCKED: no account with headroom` and exits 3 (`fleet.py:599-607`).
- A lead that shows the sign in screen raises `_SignedOut`, a subclass of `_Slow` (`fleet.py:418`), and `spawn_lead` starts it once more on another account (`fleet_lead.py:156-157`, `fleet_lead.py:211-213`). That is one switch.
- A failed start makes `backlog_run` print `BLOCKED: ... lead did not start` (`backlog_run.py:661-662`). `golden_seal.start` reports `ok` false (`golden_seal.py:169`), `_attempt` writes `started: False` (`golden.py:309-311`), and `_case` stops without a rerun (`golden.py:368`). `golden.py` prints `NOT RUN` (`golden.py:570`); `release.py` prints `NOT RUN` and exits 2 with "machine busy" (`release.py:183-185`, `release.py:194-196`). The case is not red.
- In the middle of a case: I found no handler for a session that hits its quota (Grep `hit your|usage limit|limit reached|resets at` over the scripts, no match). The lead then stalls until the wait ends. `wait` reports `timeout` or `parked` (`golden_seal.py:174-186`), and `score` marks the case red as "timeout" or "lead ended" (`golden.py:64-67`). A red case gets a second attempt (`golden.py:360-369`), which picks an account again; `release.py` then stops the release with exit 1 (`release.py:186-193`).

## 5. Proposal

The gap is the account that runs out mid case. The smallest change:

- `golden.py` `_attempt`: after `_await`, check the lead account with `accounts.with_fallback` and `_skip`. When it is now signed out or at a limit, return `started: False` with the reason `account <n> ran out: <why>` instead of scoring red. About 15 lines.
- `golden.py` `_case`: on that reason, run the attempt once more (the new start picks another account through `choose_account`), without counting it as the rerun. About 6 lines.
- `release.py` `_golden`: name the reason in the `NOT RUN` line instead of "machine busy" when no account is left. About 4 lines.
- Tests in `tests/` for the golden module: one case where a fake usage report turns the lead account to 100 percent during the wait and the row is `NOT RUN` with a second start, and one where every account is out and `release` exits 2 with the account reason. About 60 lines, no session started.

Cost of the change: one extra lead start per exhausted account, so up to one more lead session of quota.

Wording change, independent of the code change:

- `release.py:272`: "print what would be released and change nothing; it still runs the golden cases on the subscription accounts (minor 2, major 3 lead runs, a red one once more), which uses their quota and about an hour; add --no-golden to skip them".
- `release.py:273`: "skip the golden cases and their quota use; only with --dry-run".
- `docs/release.md:17` and `docs/release.md:20`: replace "before any golden batch is paid for" with "before any golden batch uses account quota".
- `docs/release.md:38`: "`--dry-run` runs the golden batches too, on the subscription accounts (`--no-golden` skips them)".

The "about an hour" figure is unverified; it rests on the default timeout of 5400 seconds (`golden.py:373`).
