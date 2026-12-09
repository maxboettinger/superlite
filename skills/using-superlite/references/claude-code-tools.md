# Claude Code Tool Notes

`sl` runs as an executable (the Claude Code worktree guard refuses `bash <script>`). `Permission denied` or a shell without shebang support, such as PowerShell: prefix `bash`.

In a worktree session the guard also refuses `sl` inside a for loop and a long free-text argument: one call per command, and `sl feedback add --file -` for long text.

Claude Code is the reference harness: superlite's skills speak its vocabulary, so no mapping is needed.

| Skill says | Claude Code |
|---|---|
| Load a skill | `Skill` tool (`superlite:<name>`) |
| Dispatch an agent | `Agent` with `subagent_type` (`superlite:implementer`, `superlite:implementer-haiku`, `superlite:package-reviewer`, `superlite:final-reviewer`, `superlite:fixer-sonnet`, `superlite:fixer-sonnet-high`, `superlite:fixer-opus`, `Explore`, `general-purpose`), `model` and `effort`; fleet on (`sl fleet status`): the `superlite:*` types above and the helpers `superlite:researcher`, `superlite:checker` and `superlite:writer` run as fleet workers (the hook blocks their `Agent` call): a helper is `sl fleet spawn --role R --brief F --plan P` (R: `research`, `checker` or `writer`; P: the plan, or `.superlite` before one exists), the rest follow `../../subagent-driven-development/fleet.md`; fleet off: `superlite:researcher` is the research agent (read-only `gh`, `grep`, `find`, WebSearch, WebFetch, and a write of the file on an `Output: <abs path>` line in its Agent prompt); `Explore` stays `Agent`, always with `model: sonnet` (its built-in default is haiku); fleet on or off, the researcher's full command list is in `agents/researcher.md`; a read that needs another command, ssh, or a path the researcher cannot open stays in main |
| Research by Gemini 4 Neon | For an open research unknown, a second answer beside a sonnet researcher or Explore sweep: `agy --model gemini-4-neon-high --mode plan -p '<question>'` through Bash, in the project folder, in the foreground; single quotes keep the shell off the question, so write a `'` inside it as `'\''`; plan mode keeps it read-only |
| Continue an agent | `SendMessage` to that agent |
| Opinion pass: `sl opinion run` | Bash `run_in_background: true`, `timeout: 1800000`; each member is a read-only `codex exec` call (in a T3 thread see `t3-tools.md`) |
| Ask the user | `AskUserQuestion` (up to 4 questions per call) |
| Plan or todo list | the harness's plan/todo tools (one item per wave) |

Plugin agents exist here, so use `superlite:*` subagent types directly. `model` and `effort` on the call override the agent's frontmatter.
Agent types missing (plugin installed mid-session): `general-purpose` with the full text of `agents/<name>.md` (from this plugin's root, minus the frontmatter), on the tier from its frontmatter.

## Cheaper orchestration for subagent-driven development

The coordinator reads every dispatch result and report, and usually runs on the session's most capable model. Claude Code supports nested subagents (`CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH` adjusts the depth), so the whole loop can run one layer down.

When the user asks for it, or says the session model is too expensive for coordination, dispatch ONE orchestrator subagent on a mid-tier model with the plan path and the instruction to use `superlite:subagent-driven-development` end to end. It dispatches its own implementers, reviewers and fixers; the progress file lives on disk, so nothing is lost. Its final message must carry the `Ruling:` lines verbatim, and you relay them, not summarize them.

Do this only for a whole plan. Nesting a single task's dispatch buys nothing and adds a seat.

Optional harness help, not a superlite tool: after `sl worktree ensure`, `EnterWorktree` with `path` set to the printed folder moves the session there (it accepts a repository nested in the launch folder); the `lint --stable` warning names the folder.
