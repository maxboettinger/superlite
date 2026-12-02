# Superlite: sl feedback list, triage --since/--json, privacy check before filing (#1388)

**Goal:** `sl feedback list` reads the entries of one project, session or date range; `sl feedback triage` takes `--since VERSION` (numeric compare) and `--json`; `sl feedback check` and the new filing command `sl feedback file` name private text in a draft, and `file` refuses it for a public repository.
**Architecture:** feedback.py keeps the inbox, list and triage, and registers `check` and `file`, which call the new module feedback_privacy.py (the privacy check, its name lists, and both commands) through a lazy import. An integration task runs both through the CLI and updates docs/tools.md and AGENTS.md.
**Tech stack:** Python 3.10+ stdlib scripts, pytest through `sl run_tests`.
**Spec:** issue #1388 (body); the Design section below.
**Detail:** contracts
**Target-min:** 11
**Wave0:** none
**Worktree:** none
**Coverage:** off
**Max chars:** 24000
**Ticket:** #1388
**Read first:** skills/subagent-driven-development/scripts/feedback.py (the module T1 imports and T2 extends)

Global constraints:
- Python 3.10 compatible, stdlib only. Every new or changed code line in `skills/**` keeps the trailing `# O(...)` complexity comment its neighbours carry. `uv run ty check <your files>` is clean.
- Every new argparse subcommand leaf has `p.add_argument("--plan", help="accepted and ignored (#336)")` (tests/scripts/test_plan_flag_every_tool_1312.py walks every leaf).
- This repository is public: no real hostnames, project names or home paths in code, tests, plan or commit messages. Fixtures use made-up names only: projects `zebra-app`, `proj-a`, hosts `build-box`, `far-box`, `near-box`, home `/Users/alice`, repository `acme/superlite`.
- Tests never reach the network: `gh` is a fake script on `PATH` written by the test; never run a real `gh issue create`.
- Existing tests stay green and unchanged. Pins: the feedback.py docstring keeps `feedback.py mark ID... [--host H]...`, `splits on whitespace` and `exit 2`; triage output adds none of `held back`, `run_tests`, `none (new)`, `#<digit>`; the docs/tools.md `feedback` row stays one line ending ` |` with no ` | ` inside its text and keeps its current phrases.
- Local runs: your task's tests through `sl run_tests --fast <files> --task Tn` only, never the full suite.
- Builds: the verdict is `sl run_tests` (the project's test command; a project with `.maxapp` runs `maxapp test`, which a build pool may place on another Mac, and a full run whose tree a green maxapp test stamp covers returns that result without a run); task trees build in <tree>/.build/DerivedData and any build of your own goes under .build/ of the worktree, never -derivedDataPath outside the worktree (your session scratchpad included; backlog cleanup removes scratchpad build folders when the worktree goes); a product, simulator or device build stays on this machine and runs only when an issue's acceptance asks for a running-app check; copy this sentence into every worker brief.
- Simulators: append the UDID of each simulator you or a worker creates (`xcrun simctl create` or `clone`; a checker's `Simulators:` line marks its created ones) as one line to /Users/max/github/superlite/.claude/worktrees/superlite-b432-feedback-list-triage/.superlite/simulators.txt; never list one you did not create; ship cleanup shuts down and deletes each listed one; copy this sentence into every worker brief.

LAYERS: unit

## Design

What the issue asks: (1) a read-only `sl feedback list [--project P] [--session ID] [--since DATE]` printing id, kind and first line; (2) `triage --since VERSION` (numeric: 1.6.10 is after 1.6.9) and `--json` (groups with kind, versions, ids); (3) a privacy check (home paths, hostnames, project names from the inbox's projects and hosts) that a filing command runs, refusing on a hit for a public repository, the hit named.

Ruling: `list` reads this machine's inbox plus the hosts of feedback-hosts, or each `--host H` given, like triage (changed after final review FR2; the plan first ruled no feedback-hosts default), prints every entry sorted by date then id, one line `<id>  <kind>  <YYYY-MM-DD>  <text>` (text re-scrubbed, cut at 100 characters as 99 plus `…`), a triaged one ending `  (triaged)`, under a header `feedback list: N entries`; `--since DATE` takes `YYYY-MM-DD` (a longer ISO time too) and keeps entries whose `date` string is at or after it.
Ruling: `triage --since V` keeps an entry whose version is at or after V, compared numerically part by part (a leading `v` ignored, missing parts count as 0, trailing text after the numbers ignored: `1.7.22-dev` is 1.7.22); an entry whose version has no number (`unknown`) stays in, so nothing is hidden; the filter runs before grouping; the header gains ` since V`.
Ruling: `triage --json` prints exactly one JSON object on stdout (stderr lines unchanged): `entries`, `since`, `issues_read`, `groups` (rank, count, kinds, versions sorted numerically, text, also, first, last, harness, projects, hosts, issue `{number, title}` or null, ids), `filed` (`{issue, ids}`), `held` (ids).
Ruling: [scope] superlite had no filing command (main filed with raw `gh`), so #1388 adds `sl feedback file TITLE --body-file F [--repo R] [--allow TEXT]...`: it runs the check and refuses (exit 2, nothing filed) on a hit when the repository is public or its visibility cannot be read, warns and files for a private one; plus `sl feedback check FILE...` for drafts before Max approves them. Triage's `next:` line and AGENTS.md name both.
Ruling: private text = absolute home paths (`/Users/x`, `/home/x`, `/root`, `C:\Users\x`), prefixed tokens (`ghp_`..., `github_pat_`, `glpat-`, `sk-`, `xox?-`, AKIA/ASIA keys, `eyJ` JWTs), e-mail addresses (feedback.SCRUB's patterns, without its `token: X` keyword pattern, which prose about tokens would hit), hostnames (inbox entries' `host`, feedback-hosts lines without `user@`, this machine's short name) and project names (inbox entries' `project`), from this machine's inbox and each feedback-hosts inbox over ssh, a full host name adding its short form; a host that cannot be read is named, never silently clean (changed after final review FR2; the plan first ruled this machine's inbox only). The target repository's owner and name and any name under 3 characters are skipped; names match case-insensitively between non-alphanumeric neighbours (`zebra_sync` hits `zebra`, `zebras` does not); `~/` paths alone are no hit.
Ruling: false hits: `--allow TEXT` (repeatable) and the file `feedback-allow` in the superlite home (one text per line, `#` comments) drop a hit whose text equals one case-insensitively.
Ruling: the check and both commands live in the new `feedback_privacy.py` (one purpose; feedback.py stays the inbox), imported lazily by feedback.py's dispatch so `--help` never loads it.

```mermaid
flowchart LR
  CLI["feedback.py main"] --> L["cmd_list"]
  CLI --> T["cmd_triage --since --json"]
  CLI -->|lazy import| C["feedback_privacy.cmd_check"]
  CLI -->|lazy import| F["feedback_privacy.cmd_file"]
  C --> H["private_hits"]
  F --> H
  H --> N["private_names: inbox projects, hosts"]
  F --> G["gh repo view, gh issue create"]
```

## File structure

- skills/subagent-driven-development/scripts/feedback_privacy.py (new, T1): the privacy check, its name lists, `check` and `file`.
- tests/scripts/test_feedback_privacy_1388.py (new, T1): its unit tests, a fake `gh` on PATH.
- skills/subagent-driven-development/scripts/feedback.py (T2): `list`, triage `--since`/`--json`, `check`/`file` parsers, docstring, `next:` line.
- tests/scripts/test_feedback_list_triage_1388.py (new, T2): CLI tests of list and triage.
- tests/scripts/test_feedback_cli_1388.py (new, T3): `check` and `file` through feedback.py; the docs text.
- docs/tools.md, AGENTS.md (T3): the feedback row and the triage step.

```mermaid
flowchart LR
  T1[privacy module]
  T2[list and triage]
  T3[cli integration and docs]
  %% taskgraph
  T1 --> T3
  T2 --> T3
```

```mermaid
%% schedule
gantt
  title Predicted schedule (mm:ss)
  dateFormat X
  axisFormat %M:%S
  section lane 1
  T1 privacy module :t1, 0, 935s
  T3 cli integration and docs :t3, 935, 885s
  section lane 2
  T2 list and triage :t2, 0, 935s
```

critical path: T1 → T3 (30.3 min) · peak width 2 · predicted build 30.3 min · predicted total ≈ 52.8 min (target ✗ 11.0)

## Package feedback (CLI)

App type CLI: protocol (commands and args), encoding, state, file. Specific risks: regex specials in a name (`re.escape`), a missing inbox or allow file, `-` as stdin, stdout of `--json` holding only the JSON, a version such as `1.7.22-dev`, `gh` missing (OSError).
**Probe entry:** none (CLI scripts; every case is a named test in its task)

### T1 privacy module · Complexity 4 (O-1) · Est. context 40k
**Owns:** skills/subagent-driven-development/scripts/feedback_privacy.py, tests/scripts/test_feedback_privacy_1388.py
**Components:** 2
**LOC owned:** 300
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Produces:** feedback_privacy.private_hits(text: str, names: Sequence[str] = (), hosts: Sequence[str] = (), allow: Sequence[str] = ()) -> list[tuple[int, str, str]] · feedback_privacy.private_names(repo: str | None) -> tuple[list[str], list[str]] · feedback_privacy.visibility(repo: str) -> str · feedback_privacy.cmd_check(a: argparse.Namespace) -> int · feedback_privacy.cmd_file(a: argparse.Namespace) -> int
  e.g. private_hits("see /Users/alice/src/zebra-app/x.py\nok", ["zebra-app"]) -> [(1, "home path", "/Users/alice"), (1, "project", "zebra-app")]
  e.g. private_hits("on build-box", ["build-box"], ["build-box"]) -> [(1, "host", "build-box")]
  e.g. private_names("acme/superlite") -> (["ab", "zebra-app"], ["build-box", "far-box", "near-box"]) for the T1 fixture inbox
**Review Focus:** protocol, encoding, file (cases below)
**Test code (named):**
- `private_hits` returns `(line, kind, text)` sorted by line then position; kinds in tie order `home path`, `secret`, `e-mail`, `host`, `project`; one span reported once (first kind); `text` as found in the input; names under 3 characters and allowed texts dropped.
- `test_home_path_and_project`: the first e.g. above.
- `test_other_home_forms`: `private_hits("C:\\Users\\bob\\x and /home/carol/y")` -> `[(1, "home path", "C:\\Users\\bob"), (1, "home path", "/home/carol")]`.
- `test_name_boundaries`: `private_hits("zebra_sync helper", ["zebra"])` -> `[(1, "project", "zebra")]`; `private_hits("zebras and zebra2", ["zebra"])` -> `[]`.
- `test_case_insensitive`: `private_hits("Zebra-App broke", ["zebra-app"])` -> `[(1, "project", "Zebra-App")]`.
- `test_regex_specials`: `private_hits("the .cfg+ dir", [".cfg+"])` -> `[(1, "project", ".cfg+")]`.
- `test_same_span_once`: the second e.g. above.
- `test_short_names_skipped`: `private_hits("wm and ab", ["wm"], ["ab"])` -> `[]`.
- `test_allow`: `private_hits("a small fix", ["small"], [], ["SMALL"])` -> `[]`.
- `test_secret_and_email`: `private_hits("key ghp_abcdefghij1234 mail a.b@example.org")` -> `[(1, "secret", "ghp_abcdefghij1234"), (1, "e-mail", "a.b@example.org")]`.
- `test_token_prose_and_tilde`: `private_hits("token estimates rose; see " + "~" + "/notes/a.txt")` -> `[]` (a tilde path alone is no hit).
- `test_line_numbers`: `private_hits("a\nb\n/root/x")` -> `[(3, "home path", "/root")]`.
- `test_private_names`: SUPERLITE_HOME inbox entries with projects `superlite`, `zebra-app`, `ab`, `acme` and host `build-box`; feedback-hosts `user@far-box  # spare`; `socket.gethostname` patched to `near-box.local` -> the third e.g. (owner and name of the repo dropped; sorted case-insensitively; no inbox file -> `([], [<this machine>])`).
- `cmd_check(a)` reads `a.files` (list of paths, `-` = stdin), `a.repo` (str or None: then feedback._repo(a)), `a.allow` (list or None) plus feedback-allow; prints one `<path>:<line>: <kind> "<text>"` line per hit on stdout, then `feedback check: N private hits; remove them or pass --allow TEXT` and returns 2; clean: `feedback check: clean (N files)` and 0; an unreadable file: stderr `feedback check: cannot read <path> (<error>)`, returns 2.
- `test_check_names_hits`: draft `x /Users/alice\nzebra-app helper`, inbox project `zebra-app`, repo `acme/superlite` -> 2, stdout holds `draft.md:1: home path "/Users/alice"` and `draft.md:2: project "zebra-app"` (the path as given).
- `test_check_clean` -> 0, `feedback check: clean (1 files)`. `test_check_allow_file`: feedback-allow holding `zebra-app` drops that hit.
- `visibility(repo)` runs `gh repo view <repo> --json visibility --jq .visibility` (timeout 30): its upper-cased stripped stdout on exit 0, else `""` (OSError and timeout too).
- `cmd_file(a)` reads `a.title`, `a.body_file` (`-` = stdin), `a.repo`, `a.allow`. No repo: stderr `feedback file: no GitHub repository (pass --repo)`, 2. Hits are named `title: <kind> "<text>"` or `line N: <kind> "<text>"`. Visibility `""`: stderr `feedback file: visibility of <repo> unknown, treated as public`. Hits and not PRIVATE or INTERNAL: stderr `feedback file: refused, N private hits for public <repo>:`, the hit lines, `nothing filed; remove them, or pass --allow TEXT for a false hit`, returns 2. Hits and PRIVATE or INTERNAL: each hit as a `feedback file: warning: ...` stderr line, then files. Filing: `gh issue create --repo <repo> --title <title> --body-file -` with the body on stdin (timeout 60); exit 0: prints gh's stdout stripped (the URL), returns 0; else stderr `feedback file: gh issue create failed for <repo> (<last stderr line or exit N>)`, returns 1.
- Fake gh (test helper): a script on PATH logging argv and stdin; `repo view` answers `$FAKE_GH_VIS` (`fail` = exit 1); `issue create` prints `https://github.com/acme/superlite/issues/9`, or exits 1 with stderr `HTTP 403` when `$FAKE_GH_CREATE=fail`.
- `test_file_public_refused`: PUBLIC, body hit `zebra-app` on line 2 -> 2, stderr `line 2: project "zebra-app"` and `nothing filed`; no `issue create` in the log.
- `test_file_title_hit`: title `zebra-app breaks` -> 2, stderr `title: project "zebra-app"`.
- `test_file_public_clean`: -> 0, stdout the URL, log argv `issue create --repo acme/superlite --title T --body-file -`, logged stdin equals the body.
- `test_file_private_warns`: PRIVATE with a hit -> 0, stderr `warning`, filed.
- `test_file_visibility_unknown`: `fail` with a hit -> 2, stderr `treated as public`.
- `test_file_create_fails`: -> 1, stderr `gh issue create failed for acme/superlite (HTTP 403)`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** import feedback for `home`, `local_entries`, `hosts`, `_repo`; define the regexes here (copies of feedback.SCRUB entries 1-5 and 7), not by index into SCRUB.

### T2 list and triage · Complexity 4 (O-1) · Est. context 45k
**Owns:** skills/subagent-driven-development/scripts/feedback.py, tests/scripts/test_feedback_list_triage_1388.py
**Components:** 2
**LOC owned:** 300
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Consumes:** feedback_privacy.cmd_check(a: argparse.Namespace) -> int (T1) · feedback_privacy.cmd_file(a: argparse.Namespace) -> int (T1)
**Produces:** feedback.cmd_list(a: argparse.Namespace) -> int · feedback.version_key(v: str) -> tuple
  e.g. version_key("1.6.10") -> (1, 6, 10); version_key("v1.7.22-dev") -> (1, 7, 22); version_key("unknown") -> ()
**Review Focus:** protocol, encoding, state (cases below)
**Test code (named):** CLI through `subprocess` as tests/scripts/test_feedback.py does, SUPERLITE_HOME in tmp. Fixture inbox: `a1` 2026-11-01T10:00:00Z bug "alpha list breaks on empty inbox" project proj-a session s1 version 1.5.9; `a2` 2026-11-20T10:00:00Z slow "beta triage is slow with many hosts" proj-b s2 1.6.0; `a3` 2026-12-01T10:00:00Z idea "gamma add a json output for triage" proj-a s2 1.6.10; `a4` 2026-12-01T11:00:00Z bug "delta unknown version entry text" proj-c s3 unknown. Triage runs pass `--issues` with a JSON file (no gh).
- `test_list_project`: `list --project proj-a` -> 0; first line `feedback list: 2 entries`, then `a1  bug  2026-11-01  alpha list breaks on empty inbox`, then `a3  idea  2026-12-01  gamma add a json output for triage`.
- `test_list_session`: `--session s2` -> a2, a3. `test_list_since`: `--since 2026-11-15` -> a2, a3, a4. `test_list_combined`: `--project proj-a --session s2` -> a3 only.
- `test_list_triaged_marked`: feedback-triaged.json `{"ids": ["a1"]}` -> a1's line ends `  (triaged)`.
- `test_list_cuts_long_text`: a 150-character text -> its first 99 characters plus `…`.
- `test_list_bad_since`: `--since yesterday` -> 2, stderr `--since takes a date YYYY-MM-DD`. `test_list_empty`: no inbox -> 0, `feedback list: 0 entries`.
- `test_version_key`: the e.g. lines above.
- `test_triage_since`: `--since 1.6.0` -> header `feedback triage: 3 untriaged entries since 1.6.0, 3 groups`; beta, gamma and delta listed, alpha not.
- `test_triage_since_numeric`: `--since 1.6.9` -> gamma (1.6.10) and delta listed, beta not. `test_triage_since_short`: `--since 1.6` equals `--since 1.6.0`.
- `test_triage_since_bad`: `--since abc` -> 2, stderr `--since takes a version such as 1.6.8`.
- `test_triage_json`: issues `[{"number": 41, "title": "gamma json output triage", "body": "", "comments": []}]` -> stdout is one JSON object: `entries` 4, `since` null, `issues_read` true, 4 groups with exactly the keys rank, count, kinds, versions, text, also, first, last, harness, projects, hosts, issue, ids; the a3 group: kinds `["idea"]`, versions `["1.6.10"]`, issue `{"number": 41, "title": "gamma json output triage"}`; the a1 group: issue null.
- `test_triage_json_versions_filed_held`: two entries of one text with versions 1.6.10 and 1.6.9 -> versions `["1.6.9", "1.6.10"]`; an entry whose id an issue body names -> `filed` `[{"issue": N, "ids": [id]}]`; one auto entry -> `held` `[id]`.
- `test_triage_json_empty`: empty inbox -> stdout exactly the JSON `{"entries": 0, "since": null, "issues_read": false, "groups": [], "filed": [], "held": []}`.
- `test_triage_next_names_file`: plain triage's last line holds `sl feedback file`.
- `test_check_file_help`: `check --help` and `file --help` -> 0, each shows `--allow`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 implement, 4 run: PASS
**Notes:** parsers: `list` (`--project`, `--session`, `--since`, `--host` append, `--plan`); triage gains `--since`, `--json`; `check` (`files` nargs `+`, `--repo`, `--allow` append, `--plan`); `file` (`title`, `--body-file` required, `--repo`, `--allow` append, `--plan`). Dispatch `check` and `file` as `lambda a: __import__("feedback_privacy").cmd_check(a)` or a small function that imports inside, so `--help` never imports it. Docstring: add list, check, file and the triage flags; keep the pinned mark lines. The new `next:` line: `next: draft one issue per new group (a comment on a matched one), check drafts with \`sl feedback check <draft>\`, ask Max to approve the batch, file each with \`sl feedback file TITLE --body-file <draft>\` (it refuses private text for a public repo), then \`sl feedback mark <ids>\` for every group filed, merged or dropped`. With `--json` the early empty return prints the empty JSON.

### T3 cli integration and docs · Complexity 2 (O-1) · Est. context 32k
**Owns:** tests/scripts/test_feedback_cli_1388.py, docs/tools.md, AGENTS.md
**Components:** 2
**LOC owned:** 120
**Tests:** fast
**Model:** sonnet
**Kind:** design
**Consumes:** feedback.cmd_list(a: argparse.Namespace) -> int (T2) · feedback_privacy.cmd_check(a: argparse.Namespace) -> int (T1) · feedback_privacy.cmd_file(a: argparse.Namespace) -> int (T1)
**Review Focus:** protocol, file
**Test code (named):** through `feedback.py` as a subprocess, SUPERLITE_HOME in tmp, inbox project `zebra-app`, fake gh as in T1.
- `test_cli_check_refuses_draft`: `check draft.md --repo acme/superlite`, draft `see /Users/alice/x\nzebra-app helper` -> exit 2, stdout names `home path "/Users/alice"` and `project "zebra-app"`.
- `test_cli_file_public_refused`: `file "T" --body-file draft.md --repo acme/superlite`, PUBLIC -> exit 2, nothing filed (no `issue create` in the log).
- `test_cli_file_clean_files`: clean draft -> exit 0, stdout `https://github.com/acme/superlite/issues/9`.
- `test_docs_name_new_commands`: docs/tools.md's `feedback` row holds `list [--project P] [--session ID] [--since DATE]`, `--since VERSION`, `--json`, `check FILE...`, `file TITLE --body-file F`, `--allow TEXT`, `feedback-allow`; AGENTS.md's triage line holds `sl feedback check` and `sl feedback file`.
**Steps:** 1 failing tests, 2 run: FAIL, 3 write the docs, 4 run: PASS
**Notes:** tools.md row 64: append the new forms with one clause each (list: read-only, this machine plus `--host`, id, kind, date, text cut at 100 characters, `(triaged)` mark; triage `--since VERSION` numeric, unknown versions kept, `--json` groups with kinds, versions and ids; check: exit 2 naming each hit, what counts as private, the repo's own name skipped, `--allow TEXT` and `feedback-allow`; file: runs check, refuses exit 2 with nothing filed for a public repo or unknown visibility, warns for a private one, files with `gh issue create`). AGENTS.md "Feedback loop" triage bullet: check drafts with `sl feedback check <draft>`, file with `sl feedback file TITLE --body-file <draft>`, which refuses private text; keep the rest of the bullet.

## Review Focus

Package feedback (CLI): protocol (each new flag and its error exit), encoding (unicode text, `…` cut, JSON output), state (triaged ids, the allow file), file (`-` stdin, unreadable draft). Cases are the named tests in T1, T2 and T3.

## Self-review

Coverage: list (T2), triage --since and --json (T2), privacy check and filing command (T1), CLI and docs (T3). No placeholders. Consumes match Produces. T1 and T2 share no file and run at once; T3 runs both.
