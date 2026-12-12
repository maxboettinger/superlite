# Config

In `skills/subagent-driven-development/config/`:

- `models.json`: prices (USD per million tokens) and output speed per model. Edit it when they change.
- `predictor.json`: the time and context coefficients and the size band `predict` uses. Refit with `sl predict --refit`; `--holdout-runs N` writes only when a fit on the other runs has a lower MAE on the last N runs than the current coefficients.
- `routing.json`: task features to tier (`haiku` or `sonnet`), tier agents and limits, and the stats gate. With `baseline: default_tier` the gate holds a cheap tier's band when its first-time pass rate is below the default tier's rate on the same band (that band needs `min_n` samples), else below the fixed `min_first_time_pass`. A critical-path task never gets haiku.
- `run-configs.json`: named run configs for the lead and the workers (see Run config below).

## Permissions (Claude Code)

- `Bash(*/skills/subagent-driven-development/scripts/sl commit_task *)` in `permissions.allow` of the user settings (`~/.claude/settings.json`): lets fixer agents run `sl commit_task` in auto mode, whose classifier otherwise denies the call from a subagent. Allow rules are checked before the classifier and apply to subagents; a plugin cannot ship permission rules, so `/superlite:setup` offers it. Without it a fixer reports `commit: denied` and the coordinator commits.
- Remote shell writes (`ssh <host> git worktree add`, `systemctl restart` there) are denied by auto mode's classifier as remote shell writes until the user grants the exact command. Ask once for one self-cleaning script run as `ssh <host> bash -s < script` (it does the step and removes what it made), so one grant covers the step; a lead or worker writes such a step as `Left undone:` instead.

## Run config

A run config is a named set of launch choices for a backlog lead and its fleet workers. `config/run-configs.json` is the built-in file; `$SUPERLITE_HOME/run-configs.json` is the machine layer; `.superlite/run-configs.json` in the project is the project layer. A file is `{"default": NAME or null, "configs": {NAME: partial config}}`; keys starting `_` are ignored. NAME resolves as the built-in `default` config, then each layer's `configs[NAME]` section by section (built-in, machine, project), then `--model`. The default NAME is the project file's `default`, else the machine's, else `default`.

Fields and built-in defaults:

- `lead.model`: `opus`. `lead.effort`: `xhigh` (`low|medium|high|xhigh|max`). `lead.autocompact`: `null`, which uses main's window. `lead.build_model`: `null` (one lead plans and builds); set, the planning lead stops after the plan and a build lead on that model runs it. `lead.build_effort`: `null` (the lead's effort), or an effort for the build lead. `lead.idle_minutes`: absent (10); minutes a running lead may stay silent (no stop event, no command running, no session-file write) before `backlog wait` re-prompts it once and then parks the batch; `0` turns the check off.
- `lead.deny`: tools the lead does not get: `AskUserQuestion Artifact ArtifactComments ArtifactData ListAgents ReadNotifications ReportFindings ScheduleWakeup Workflow`. `lead.mcp`: `project`, the MCP servers kept. `lead.text`: `default`, the lead brief text variant id.
- `lead.package_reviews`: absent (`all`): a task with a review reason (seam, Complexity >= 5, Review Focus risk, no red run) gets a `package-reviewer` on commit, every other task one per package. `selective`: only the tasks with a review reason get one, an open incident on the task or its files counts as a reason too, a one-task plan gets none for that alone, `commit_task --dispatch` prints the `review:` lines with fleet off as well, and the lead brief says so; the final review, its Sol opinion pass and checkers run in both. The built-in `pkg-selective` config sets it, the arm of the selective package review experiment.
- `cache_ttl.lead` and `cache_ttl.workers`: `1h` (or `5m`).
- `workers`: a model per role; `null` keeps the agent file's model.

The config id is `NAME-` plus 8 hex of the sha256 over the canonical JSON of lead, cache_ttl and workers. A run's active config is the snapshot `<state dir>/run-config.json`. `sl run_config show|list` prints a resolved config or the known names.

`sl backlog start --config NAME` resolves once and starts the lead with `--model`, `--effort`, `--autocompact`, `--strict-mcp-config` (with `--mcp-config` for the kept servers), `--no-chrome` and the deny list; the lead keeps the Skill tool. `CLAUDE_CODE_PROMPT_CACHE_TTL` is set from `cache_ttl.lead`. `sl fleet on --config NAME` writes the snapshot for a run outside the backlog; `fleet spawn` then sets `CLAUDE_CODE_PROMPT_CACHE_TTL` from `cache_ttl.workers` and pins `--model` for a role the config names.

## Lead cap

`sl backlog start` and `sl backlog run` without `--cap` take the number of leads from the machine instead of a fixed 2, and print one line first: `cap: N (<deciding limit>; <other parts>)`. `--cap N` overrides it and prints no line. Only main computes it (a fleet worker neither prints nor runs the room command); `run` computes it once at its start. While a batch is planned, `sl backlog status` ends with the same line.

The room command is an argv list in `~/.superlite/machine.json` under `room`, run with a 20 s timeout. It prints one JSON object: `room` (integer >= 0, the free capacity), `unit` (text, for example `cores`) and optionally `reason` (text, why the room is small). Keys of `machine.json` and their defaults:

- `room`: no default; the argv list of the room command.
- `lead_units`: 2; units of room one lead takes. Measured on a machine with 18 cores and 64 GB: 9 live leads with 24 to 26 agents used about 0.6 cores and 1.8 GB each with their workers, so 2 per lead leaves room for a lead's fast test runs (full suites queue on the full-suite lock).
- `leads_per_repo`: 6; leads for this repository.
- `leads_per_machine`: 12; live leads on the machine (herdr agents named `sl-*-lead`); herdr unreachable drops this limit.
- `lead_weekly_max`: none; percent (0 to 100); an account at or above it in the weekly usage counts as not usable; a lead and every worker a lead starts skip an account at or above it while another is usable.

The cap is the smallest of these limits, each a total lead count: running leads plus `room // lead_units`; `leads_per_repo`; running leads plus what `leads_per_machine` leaves; and, when no account is usable, the running leads. The line names the limit that decided first, then the room and the accounts. When the room, the machine or the accounts decide and leads run, the line opens with `= <n> running (+ <m> needs_decision) + <k>`: the running leads plus the new ones the limit allows. A key that is not valid falls back to its default and the line says `machine.json <key> invalid, default <v>`. Examples:

- `cap: 6 (6 per repository; room 30 cores, 2 per lead; accounts ok)`
- `cap: 2 (= 2 running + 0; room 0 cores: two full suites run; accounts ok)`
- `cap: 1 (= 1 running + 0; no account usable: a1: weekly_all 95% >= lead_weekly_max 90%; room 12 cores, 2 per lead)`

Without a usable room command the cap falls back to `fixed cap 2: <why>` (for example `machine.json names no room command`, `room command exited 3`). Usage data missing reads `accounts unknown (no usage data)` and sets no limit. Planned batches that another planned batch holds by a shared file count in `<n> held by overlap`.

## Environment

- `CLAUDE_CODE_FORK_SUBAGENT=0` (settings `env`): turns off Claude Code's per-agent status summaries, which ask each background agent's model every 30 s for a status line, sending the agent's transcript, or a few hundred characters of notes when the server serves the short mode, and are invisible to `metrics.jsonl`. `/superlite:setup` offers it; `budget:` prints `SUMMARIES ON` without it. See the README's Configuration section.
- `autoCompactWindow` (user settings, e.g. `400000`; `/superlite:setup` offers it): the context size at which Claude Code compacts by itself. Models with a 1M window otherwise compact only near their limit (about 967k tokens). `/autocompact 400k` saves the same for the current model, `claude --autocompact 400k` sets it for one launch. Around each compaction superlite's hooks supply the summary instructions and the continuation text ([hooks](hooks.md)).
- `SUPERLITE_NO_AUTOCOMPACT=1`: turns off superlite's part in compaction: the summary instructions (`pre-compact`), the continuation text after a compaction (`session-start`) and the hint to set a window (`compact-nudge`). Claude Code's own compaction is not affected.
- `CLAUDE_CODE_SUBAGENT_PROMPT_CACHE_TTL=1h`: the implementer's cache TTL, also set by its frontmatter.
- `SUPERLITE_HERDR_BIN`: the `herdr` binary for fleet mode; default `herdr` on PATH.
- `SUPERLITE_CLAUDE_PROFILE_BIN`: the `claude-profile` binary used to read account usage; default `claude-profile` on PATH. Missing means the first allowed account is used; account names then cannot be resolved to a config dir, so pass config dir paths instead.
- `SUPERLITE_LEAD_CAP_LIVE=0`: the lead cap reads no accounts and no herdr agents (the script tests set it).
- `SUPERLITE_FLEET_ACCOUNTS`: comma list of accounts `fleet on` allows when `--accounts` is absent (e.g. `claude1,claude3`; an entry may also be a config dir path such as `~/.claude-account1`, which works without `claude-profile`); else every account `claude-profile list --json` returns, else `current`.
- `SUPERLITE_FLEET_WORKER`: set by `fleet spawn` on a worker pane to its id (`W1`); the hooks treat the session as a fleet worker. Do not set it by hand.
- `SUPERLITE_FLEET_AGENT`: set by `fleet spawn` on a worker pane to its agent type (e.g. `superlite:implementer`); recorded in the worker's stop record.

## Feedback targets

`sl feedback add --target T` files the entry on GitHub at once, as a new issue or a comment on a matching one, and also writes it to the inbox. `~/.superlite/feedback-targets.json` names the targets. Without the file, or without `--target`, the default target is superlite's own repository.

```json
{"targets": {"maxapp": {"repo": "max/maxapp", "commands": ["maxapp"], "paths": ["~/github/maxapp/*"]}}}
```

`repo` is `OWNER/NAME`. `commands` and `paths` are optional lists that let an entry find its target from the command or path it names. Filing runs the same privacy check as `sl feedback file`. A refused or failed filing keeps the entry in the inbox, and held entries still go through triage.

- `SUPERLITE_FEEDBACK_FILING=off`: `add` only writes the inbox and never calls GitHub (the test suite sets it).
- Immediate filing looks for a duplicate among this machine's inbox names and the names in `feedback-hosts`. It does not read the remote inboxes.
- The Stop reminder (`hooks/feedback-reminder`) blocks a stop of an interactive session when its transcript holds a tool error, a refusal or a retry of a failed call that no `sl feedback add` entry of the session logged after it (#1951). A retry is the same call again right after the failed one; a fix in between (a failed test, an edit, the test again) is none. A Bash command's own non-zero exit counts only when it is retried; a declined call (`The user doesn't want to ...`, also an Esc stop) and an interrupted call never count. Each event reminds once: `~/.superlite/telemetry/sessions/<session>.fbremind` keeps the byte offset the transcript was read to, so each stop reads only the lines added since the last one; a transcript replaced or rewritten under the same path (another device, inode or first line) is read from its start. One session in 10 (picked by a hash of its id) also gets the general question once, with no event. The extra turn comes after the turn's closing report or question, so the agent's last output is no longer that report or question. Fleet workers, leads, T3 child threads and `claude -p` runs never get it.

## Ship tool

`"ship_tool": "<command>"` in `~/.superlite/machine.json`, or the environment variable `SUPERLITE_SHIP_TOOL` (it wins; an empty value means unset), names the command superlite uses to ship and to run tests. It is a bare command name (no path, no space). In Max's setup it is `maxapp`.

Unset means:

- test: the project's own test command runs (`.superlite/test-cmd.json` or the detected one), never a ship tool.
- ship: `backlog ship ... merge` is refused with `no ship tool configured for ship: set "ship_tool" in ...`.
- slot: the ship slot is skipped.

A lead gets the allow rule `Bash(<tool> ship *)` only when a tool is set.

## Test command check

`.superlite/test-cmd.json` may set `"check": "<command>"` (typecheck, lint): `sl run_tests --full` runs it after the tests and a non-zero exit makes the run red (#1299). `sl testcmd --propose` fills it from package.json scripts `typecheck`, `lint` or `ci`.

A file holding only `check` (and the side keys `pythonpath`, `related`), no `test`, keeps the built-in pytest runner or the detected command and still runs the check.

## Test command platform

`.superlite/test-cmd.json` may set `"platform": "darwin"` (or a list such as `["darwin", "linux"]`; names as `uname -s` prints them, any case; `macos` means `darwin`) when the test command runs only there. Placement reads the key from the first file that sets it: the run folder's `test-cmd.json`, the project's, then, in a linked worktree, the main checkout's. Fleet placement then puts an implementer, fixer or package reviewer only on a remote machine whose `uname -s` is listed; a malformed value keeps them on this machine. An explicit `--machine` is not checked.
