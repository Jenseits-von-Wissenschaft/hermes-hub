# hermes-hub roadmap

The hub is step 4 onward of "The settled plan" in agent-routing's
[docs/ROADMAP.md](https://github.com/Jenseits-von-Wissenschaft/hermes-routing/blob/main/docs/ROADMAP.md) ("Next: the
Hermes hub"). Rounds 8–10 settled it with the user on Dec 2–4, 2026. Its stages and decisions continue here.

## Status (2026-12-06)

- **HB4 built (0.10.0, Dec 6).** The user answered round 13 the same day: hub sessions only, the conversation, the shared bank, and a save tool that may also write `MEMORY.md` and `USER.md`. Installed and checked live Dec 6 at the user's word (below).
- **HB3's last part installed Dec 5: steering (0.9.0 with routing 1.27.0), then 0.9.1.** 0.9.1 fixes a restart race:
  another process that loads every plugin wrote dead sockets into the specs; the servers now start only where
  Hermes's live gateway runner is. Checked live: a session's note and stop for an unknown workflow are refused by
  routing. A session's note reaches a routed
  step at once, marked as its agent's; a stop or restart is a proposal the user confirms with `/routing steer <id>`
  (the user's choice on Dec 5; "Steering from sessions" below). Qwen Code is set aside for now (the user, Dec 5).
- **Step 6 started: OpenCode (0.8.0), installed and set up Dec 5.** One plugin file, which OpenCode loads by itself,
  gives the priors and adds the `hermes` server; the server goes by the session id OpenCode sends with each call.
  Checked live in a scratch project, then in the user's real OpenCode on When I ask (below, "Step 6: OpenCode").
  Kimi Code is set aside (the user, Dec 4); Qwen Code follows its sign-in.
- **0.7.1 installed** (the tool table on the Hub page, with a dropdown per harness and Refresh list); the user saw the
  page and its settings.
- **Slice 4 built (0.7.0).** Off, When I ask or Always per harness, applied at once (the Hub page's segmented
  control, `hermes hub use`, or the dropdown in Agent settings); hooks with no mode; "stop using my Hermes hub" for one
  session. Installed Dec 4 at the user's word; all three harnesses set up again with the 0.7.0 hooks, each on When I
  ask. Codex needs one more trust in `/hooks`. See "Slice 4 design" below.
- **HB3 slice 3 (0.6.0 with routing 1.26.0).** `hermes_routing` shows routed work (status, updates) and proposes
  handoffs, all through routing's `routing_workflow`. A handoff starts only with the user's typed
  `/routing handoff <id>`, which runs as `/routing start` (the user's choice). Steering is not started (below).
- **HB3 slice 2 (0.4.0, installed Dec 4).** `hermes_tool` lists, describes and runs the Hermes tools switched on
  per harness (`hermes hub tools`, or Settings → Plugins), all off at first. Results are under "HB3 slice 2" below.
  Slices 3 (`hermes_routing`) and 4 (the desktop page) follow.
- **HB3 started (0.3.0, installed Dec 4).** Slice 1 is built: the `hermes` MCP server in each harness, served by the
  gateway, with `hermes_recall`, the session gate, the busy limit and the off switch. Results are under "HB3 slice 1"
  below.
- **On request (0.2.0, installed and set up Dec 4).** At the user's word, sessions get nothing from Hermes until a
  prompt says "use my Hermes hub". All three harnesses run in ask mode; `--mode always` brings back 0.1.0's
  behaviour. A live ask in each harness knew the user (below). Codex runs the new hooks once the user trusts them.
- **HB2 built (0.1.0).** It has the `hermes-priors` session hook, and `hermes hub setup/undo` for Codex CLI, Claude
  Code and Antigravity. The harness kit's master copy (0.3.0) lives here. Routing 1.25.1 pins it.
- **Checks.**
  - The offline tests pass.
  - Setup, a second setup and undo with the real `claude` and `agy` in scratch homes return every file byte for byte.
  - A live session in each harness knew the user (below).
- **Installed and set up (Dec 4, at the user's word).** The hub and routing 1.25.1 are installed in `~/.hermes`. Setup
  ran for all three harnesses on the user's real configs, with backups under `~/.hermes/backups/hermes-hub-*`.
  - The private repository is `Jenseits-von-Wissenschaft/hermes-hub`.
  - First real session starts: Claude Code got 8,062 characters with 6 memories recalled, and Antigravity 7,878 with 6.
    Antigravity answered from the priors.
- **The gate's last part is the user's.** It is a session the user opens in each harness. Codex runs the hook only
  after the user trusts it in `/hooks`.

## Stages

| Stage | Outcome | Gate |
| --- | --- | --- |
| **HB2. Priors in the user's own sessions** | `hermes-priors` and `hermes hub setup <harness>` with undo, for Codex CLI, Claude Code and Antigravity; no Hermes process involved | The user opens a session in each, and it knows them; undo restores the backups |
| **HB3. The hub server** (started Dec 4, design below) | The gateway serves `hermes` to the user's sessions: recall on demand, the chosen Hermes tools per harness (round 10, 68), and with routing installed its status, updates, handoff and steering of routed steps. A settings page ("Hub") and `hermes hub`: harnesses, tool switches, priors preview, recent calls, off switch | A probe that hub calls never hold the gateway; a live check in one harness |
| **Step 6. More harnesses** (started Dec 4) | OpenCode (a plugin: built and installed in 0.8.0); Qwen Code set aside for now (the user, Dec 5); Kimi Code set aside (the user, Dec 4) | One live session each |
| **HB4. Write-back** | After a week of use: a shared bank, banks per repository, or none. Its other part, a routed step's questions to the master, is routing's (1.28.0, built Dec 5) | The user's decision, about Dec 11 |

## HB4 design: write-back (round 13, asked 2026-12-06)

The user said "move to the next stage for Hub" on Dec 6, five days before the planned decision (about Dec 11).
Everything below was read without changing anything.

### Facts

- **Use so far.** 16 session starts got the priors, all on Dec 4–5 and nearly all of them setup checks; none since
  Dec 5, 05:07. All four harnesses are on When I ask. `sessions.json` already records each session that turned the
  hub on (harness, session id, folder).
- **Hindsight.** One bank, `hermes` (42 documents). Hermes keeps each chat as one document named by the session id,
  tagged `session:<id>` and `source:hermes-chat`, and updates it every 3 turns; Hindsight pulls facts out of it.
  Extraction runs on GPT 6.1 Terra through the ChatGPT subscription (`~/.hindsight/run.sh`): no charge per call, but
  it counts against the subscription. Routed steps are never retained (`retain_kanban: false`).
- **Session-end hooks are too short or missing.**
  - Claude Code 2.1.332: `SessionEnd` has 1.5 s in all, and a plugin's own timeout does not raise it. `Stop` (each
    turn) can run in the background (`async: true`).
  - Codex CLI 0.171.0: `SessionEnd` has 1–3 s and runs only on a normal close, an archive or 30 minutes idle. `Stop`
    can run in the background but is cancelled when the session ends. A changed hook needs trust again in `/hooks`.
  - Antigravity CLI 1.5.24: no session-end event. `Stop` (each turn) runs synchronously, 30 s at most.
  - OpenCode 2.0.32: no session-end event. A plugin gets turn-end events (`session.execution.succeeded` …) on a
    stream that drops events when it lags. Sessions live in a background service.
  - Behaviour on a kill or crash is unverified in all four.
- **Transcripts are readable where they lie.**
  - Claude Code: `~/.claude/projects/<folder>/<session>.jsonl`.
  - Codex CLI: `~/.codex/sessions/…/rollout-…jsonl`; most are compressed `.jsonl.zst`, which the gateway's Python
    3.14 reads (`compression.zstd`).
  - Antigravity: `~/.gemini/antigravity-cli/brain/<id>/.system_generated/logs/transcript.jsonl`.
  - OpenCode: `~/.local/share/opencode/opencode.db`, table `session_message`.
  Each separates the user's messages and the agent's text from tool calls, tool output and thinking.

### What follows for the design

- **A sweep in the gateway, not session-end hooks.** The hub already runs in the gateway. Every few minutes it reads
  the new part of each recorded session's transcript (a cursor per session) and updates that session's document. It
  needs no new hook and no new trust in Codex, and a session that is killed is still saved up to its last turn.
- **Safeguards in any option.** Lines that look like keys or tokens are dropped before anything is sent. Folders the
  user lists are skipped. Routed steps are never written back. The Hub page gets an off switch per harness and
  "forget this session", which deletes its document. Nothing is written for a harness on Off.

### Questions (round 13)

81. **Which sessions.** Recommended: only sessions where the hub was on (the user said "use my Hermes hub" there, or
    the harness is on Always), which matches "on request". Alternatives: every session in a harness that is not
    Off; only when the user says so in the session; none yet (wait for about Dec 11).
82. **What is kept.** Recommended: the user's messages and the agent's replies, without tool output or thinking, as
    one document per session, updated as it goes, so that Hindsight pulls the facts out as it does for Hermes's own
    chats. Alternative: a short summary per session written by a cheap model (one more model call per session).
83. **Where.** Recommended: the shared `hermes` bank, tagged `source:harness`, `harness:<name>` and `repo:<folder>`,
    so that Hermes's chats and the priors recall it, and a tag removes it. Alternatives: a bank per repository (kept
    apart; Hermes's chats see it only when asked); one separate `harness` bank.
84. **Saving from a session on request.** Recommended: a hub tool that keeps a note in Hindsight when the user asks
    in the session, while `MEMORY.md` and `USER.md` stay unwritable. Alternatives: also those two files; no tool.

### The user's answers (Dec 6)

81 hub sessions only (recommended); 82 the conversation (recommended); 83 the shared bank, tagged (recommended); 84
yes, and also the memory files: `hermes_save` may add an entry to `MEMORY.md` or `USER.md`, through Hermes's own
memory tool (its limits, scan and approval setting).

### Built (0.10.0)

- `writeback.py`: the parsers per harness, the sweep (every 5 minutes, first after 60 s), the cursor per session in
  `writeback.json`, `since` set by the first gateway with write-back, `forget`, `saved`. One Hindsight item per send,
  `async`, `update_mode: append`, document `harness-<harness>-<session>`; notes go to `…-notes`.
- `hermes_save` in the server, behind the same gate as the other tools; `/hub forget`, `hermes hub saved|forget`; the
  Hub page's "Saved to Hermes"; settings `writeback`, `writeback_harnesses`, `writeback_skip`.
- Checked offline: 100 tests. On the user's real transcripts, read only, counts only: the parsers found the user's
  and the agent's messages in each harness, and dropped background-task notices and shell echoes.

### Installed and checked live (Dec 6, Claude Code, Haiku, the user's real setup)

- Installed with routing 1.32.3 (backup `hermes-hub-20261206T231518Z`); the gateway came up at 18:20. The first
  sweep found the 3 sessions recorded before it and wrote none of them (`since`).
- `claude -p --model haiku` in a scratch folder: "use my Hermes hub", then `hermes_save` once to Hindsight. The call
  answered in 0.03 s; the note document `harness-claude-code-<session>-notes` carried the harness, `kind:note`,
  folder and session tags. $0.006.
- The 18:26 sweep appended the session's conversation (2 messages: the prompt and the reply, the tool call left out)
  to `harness-claude-code-<session>`, tagged `source:harness`; Hindsight extracted one memory from it.
- `hermes hub saved` listed it; `hermes hub forget` deleted the document (404 after) and marked it never to be
  written again; the note document was deleted by hand. Nothing of the check is left in Hindsight.

## Decisions carried over (rounds 8–10)

- **A plugin of its own** (round 8). The hub is a separate plugin and repository. It shares one body of harness code
  with routing (`harness_kit`), and neither plugin imports the other (round 9, 58–59).
- **First wave** (53, 64). Codex CLI, Claude Code and Antigravity come first; Kimi Code and OpenCode follow.
- **What the priors hold** (52). SOUL.md's style framed as a preference, not an identity; USER.md; MEMORY.md; and a
  Hindsight recall that runs no model.
- **Tools in the user's sessions** (54, 68), from HB3. Every tool can be switched on or off per harness on the
  settings page. Connected accounts and chat search start off. Three things are never unlocked:
  - sending as the user;
  - memory writes, until HB4;
  - approvals.
- **On request** (Dec 4, the user: "activate Hermes functions only when I say use my Hermes hub"). The hub stays
  out of a session until the user asks for it there; then it is on for the rest of that session. This holds for
  the priors from 0.2.0 and for HB3's tools.
- **Routing in the user's sessions** (61), from HB3. While routing is installed, the hub reaches it only through
  routing's own `routing_workflow` tool, by Hermes's dispatch. A handoff stays a proposal that the user approves in
  Hermes by typing. Without routing, the hub stands alone.

## HB2 results (2026-12-04)

### Facts per harness

- **Codex CLI 0.171.0** ([hooks docs](https://learn.chatgpt.com/docs/hooks.md))
  - **Where hooks live.** `$CODEX_HOME/hooks.json`, or `[hooks]` in `config.toml`. `SessionStart` matchers are
    `startup`, `resume`, `clear`, `compact` and `fork`.
  - **Output.** Plain stdout, or `hookSpecificOutput.additionalContext`. `additionalContextLimit` defaults to 2,500
    tokens, and the hub sets 4,000.
  - **Trust.** Hooks are on by default (`[features] hooks = false` turns them off). Codex runs a non-managed hook only
    after the user trusts it in `/hooks`, and asks again whenever the hook changes. `--dangerously-bypass-hook-trust`
    skips that for one invocation: routing uses it for its own hooks.
- **Claude Code 2.1.332** ([hooks](https://code.claude.com/docs/en/hooks.md),
  [plugins](https://code.claude.com/docs/en/plugins/cli-reference.md))
  - **Output.** `SessionStart` takes plain stdout or `additionalContext`, each capped at 10,000 characters. Above
    the cap, the output is saved to a file and only a preview is shown, so the hub keeps its block under 9,000.
  - **Plugins.** A plugin's `hooks/hooks.json` loads by itself. `claude plugin marketplace add <dir>` and
    `claude plugin install <name>@<marketplace> --scope user` write `extraKnownMarketplaces` and `enabledPlugins` in
    `settings.json`, plus `plugins/known_marketplaces.json` and `plugins/installed_plugins.json`.
  - **The plugin cache.** Claude Code **copies** the plugin to `plugins/cache/<marketplace>/<plugin>/<version>/` even
    from a local directory, so setup reinstalls when the hook changes.
  - **Uninstall leftovers.** Uninstall leaves `{"version": 2, "plugins": {}}` and marks the cache orphaned. Undo
    removes both when setup created them.
  - **Testing.** `CLAUDE_CONFIG_DIR` moves all of it, which makes a scratch test possible.
  - **Routed steps** run with `--setting-sources project,local`, so user plugins stay out of them.
- **Antigravity CLI 1.5.24** (docs built into the binary)
  - **Global plugins.** They live in `~/.gemini/config/plugins/<name>/`, which the Antigravity app shares.
    `agy plugin install <dir>` copies the plugin there and records it in `import_manifest.json`. Uninstall removes
    the folder and returns the manifest to `{"imports": null}`.
  - **Hooks.** `hooks.json` is keyed by hook name. `SessionStart` is a flat list of handlers. Commands run through
    `sh -c` in the plugin folder, with the agy process's environment, which a probe confirmed.
  - **Hook input.** `SessionStart` input includes `cwd`, `workspacePaths` and `lastUserInput`, the first prompt.
  - **Output.** `{"injectSteps": [{"systemMessage": {"systemMessage": "…"}}]}`. A probe on Dec 4 showed the model
    receives it: a workspace plugin's word came back in the answer.
  - **History leftovers.** `agy conversations clean` deletes the conversation but leaves its transcript logs in
    `~/.gemini/antigravity-cli/brain/<id>/`. Routing 1.25.1 removes them for its routed steps.
- **Hindsight.** Recall on the local server takes 2.3–2.7 s, so the session hook waits 4 s, not the 2 s first planned.
  macOS's `/usr/bin/python3` (3.9) has no PyYAML, so the kit now reads Hermes's config without it.

### Live checks

All three ran from the hermes-routing repository with the user's real priors (7,965–8,020 characters, 7–8 memories
recalled in 2.5–3.3 s), and each asked the same question. They used the configs setup writes, outside the user's own
config:

- Codex: a scratch `CODEX_HOME` holding the `hooks.json` that setup writes, with `auth.json` linked as routing does.
- Claude Code: the generated plugin, loaded with `--plugin-dir`.
- Antigravity: the generated plugin, as a workspace plugin in a scratch repository.

| Harness | Model | Time | Input (cached) | Output | Knew the user |
| --- | --- | --- | --- | --- | --- |
| Codex CLI | gpt-6.1-sol, low | 8.6 s | 17,257 (12,288) | 88 | Style, a repository rule, a recalled memory |
| Claude Code | Haiku | 8.6 s | 42,987 (21,425) | 530 ($0.005) | Style, a repository rule, a recalled memory |
| Antigravity | gemini-4-carbon, low | 11.9 s | 11,928 (0) | 121 | Style, a recalled memory |

An Antigravity run with `HERMES_ROUTED_STEP` set got no priors. The hook logged "skipped: a routed step".

## HB3 design (started 2026-12-04)

HB3 serves Hermes to the user's own sessions through an MCP server named `hermes`, as decided in rounds 8–10, and on
request as the user decided on Dec 4.

### What a session sees

- **One MCP server, `hermes`, in each harness.** Setup adds it next to the hooks. In Claude Code and Antigravity it
  goes in the hub's plugin (`.mcp.json`, `mcp_config.json`). In Codex CLI it is added with `codex mcp add`, Codex's
  own command, and undo uses `codex mcp remove`. Each is the kit's proxy (`harness_kit/proxy.py`), run by a launcher
  like `hermes-priors` and pointed at a spec file at a stable path:
  `~/.hermes/plugin-data/hermes-hub/serve/<harness>/hermes-tools.json`.
- **Few tools, so on request costs little.**
  - `hermes_recall` finds memories in Hindsight for a question.
  - `hermes_tool` describes or runs any Hermes tool the user switched on for that harness. Schemas come on demand,
    so a session lists two names, not thirty, and Claude Code asks for one approval, not one per tool.
  - `hermes_routing`, while agent-routing is installed: status, updates and a handoff proposal, through routing's
    own `routing_workflow` tool (decision 61).

  Claude Code defers MCP tool schemas by default, and Antigravity loads MCP tools on demand. Codex is unknown; its
  config has `enabled_tools`, `disabled_tools` and `omit_tools_from`.
- **On request.** A call from a session the user has not turned on is refused, with a message telling the agent
  to ask the user. When the user turns the hub on, the prompt hook's block names the tools.

### How the server knows the session

- **CLIs.** The prompt hook and the MCP server are both children of the same harness process. Probes on Dec 4 in
  Claude Code, Codex CLI and Antigravity CLI showed that the nearest ancestor named `claude`, `codex` or `agy` is the
  same for both. The hook records that process (pid and start time) when the user turns the hub on (`sessions.py`).
  The server reads each caller's pid from the socket (`LOCAL_PEERPID` on macOS), walks up to the same ancestor, and
  answers only calls from a process that is on. The proxy has no say in it.
- **The Antigravity app.** It runs many conversations in one process. There, the conversation id that Antigravity
  sends in each call's `_meta` names the session. The kit's proxy forwards `_meta` from 0.4.0.

### The server

- **One per harness**, each with its own token, in the gateway only, started and stopped with it. The kit's
  `Bridge` serves it.
- **Restarts.** A restart writes a new socket and token into the spec. A running proxy reads the spec again when a
  call fails (kit 0.4.0), so sessions outlive gateway restarts.
- **Never holds the gateway.** Calls run on worker threads, at most 4 at once; past that, a call is refused at once
  with "busy". The gateway's event loop never waits on a hub call.
- **Gate probe.** While hub calls run, slow ones included, a gateway health request and a chat turn answer as
  quickly as they do without them.
- **Off switch.** It stops the servers and leaves the spec files, so proxies answer "Hermes hub is off".

### Settings and records

- **Settings.** The plugin's own settings (`config_schema`, decided in slice 1, since Settings → Plugins renders them
  with no desktop code): `serving`, and the tools switched on per harness (`tools_<harness>`). Recall is always on.
  Every other tool starts off, connected accounts and chat search included (decision 54). Sending as the user,
  memory writes and approvals are never offered.
- **Recent calls.** `calls.jsonl` records the harness, tool, ok, seconds and size, never arguments or results.
- **Where they show.** `hermes hub` shows all of it. A "Hub" page in the desktop app, alongside routing's, shows
  the harnesses, tool switches, priors preview, recent calls and the off switch.

### Slices

1. The server in the gateway, with `hermes_recall`, the session gate and the busy limit; setup adds the MCP server;
   `hermes hub` shows serving and calls; the gate probe.
2. `hermes_tool` with per-harness switches, and the settings file.
3. `hermes_routing`, while routing is installed.
4. The desktop "Hub" page.

## HB3 slice 1 results (2026-12-04)

### From the audit

- **No gateway start hook for plugins.** Routing rides `on_kanban_dispatch_tick`. The hub starts from `register()`
  when `gateway.run` is loaded, which is Hermes's own test, and never in a Kanban worker (`HERMES_KANBAN_TASK`).
  It stops in `ctx.on_unload`. Nothing runs on gateway shutdown; the threads are daemons, and the next start
  removes the earlier gateway's socket folders.
- **Settings.** `config_schema` renders on Settings → Plugins with no desktop code, and `ctx.get_config` reads it.
  A custom page uses `desktop/plugin.js` with `registerSettingsPage`, as routing does.
- **For slice 2.** Hermes tools run in a bare thread lose the gateway's approval context, and "gateway sessions then
  auto-approve dangerous commands" (`tools/thread_context.py`). Before `hermes_tool` runs any Hermes tool, its
  threads need `propagate_context_to_thread` or a context that refuses approvals, and the tools that can ask for
  approval stay off the list.

### Gate probe

The probe timed the gateway's loop-tick socket, which its event loop serves itself, while a burst of 24 concurrent
`hermes_recall` calls ran from one session that was on.

| Run | Loop alone, median (max) | Loop during the burst, median (max) | Calls |
| --- | --- | --- | --- |
| 1, backlog 16 | 1.4 ms (11.8) | 0.7 ms (106.6) | 4 ok, 13 busy, 7 turned away at connect |
| 2, backlog 128 | 1.1 ms (25.0) | 0.9 ms (51.1) | 4 ok, 20 busy |
| 3, backlog 128 | 2.2 ms (9.9) | 0.8 ms (26.9) | 4 ok, 20 busy |

The loop never waited on a hub call. The limit of 4 held, and the calls past it were refused at once. After run 1
the backlog went up to 128 (kit 0.4.1), and harness-process lookups now run one at a time.

### Live check (Claude Code, Haiku, the user's real setup)

| Prompt | Result | Cost |
| --- | --- | --- |
| "use my Hermes hub", then call `hermes_recall` | The prompt hook turned the session on (8,123 characters, 6 memories). The call was answered in 2.4 s, and the model reported what it found | $0.006 |
| Call `hermes_recall`, without asking for the hub | Refused ("not turned on in this session"). The model reported it and did not retry | $0.005 |

## HB3 slice 2 results (2026-12-04)

### Decisions in the slice

- **One tool, schemas on demand.** `hermes_tool` with no arguments lists the tools switched on for the harness (name,
  toolset, one line); with `describe` it gives one tool's description and arguments; with arguments Hermes runs it
  through `handle_function_call`, hooks included. A session sees two tools, whatever is switched on.
- **Switches** are lists in the plugin's settings, one per harness. An entry names a tool, a toolset or
  `connections`. `hermes hub tools <harness> on|off …` writes them through `ctx.set_config` and refuses names the
  gateway cannot serve. They are read on each call.
- **The catalogue.** The gateway writes what it can serve to `serve/catalogue.json` 30 s after it starts (once MCP
  servers have connected) and whenever the list changes. Only tools the kit's rules allow are in it; the rules are
  checked again on each call, in case the list is stale.
- **Approvals.** A hub call runs on a bare thread: no session, platform or notifier. Hermes's gate then refuses any
  approval: in the gateway (`HERMES_EXEC_ASK` set) as "approval required" with nobody to ask, otherwise BLOCKED
  (fail-closed). The hub binds the interactive flag off and replaces Hermes's "asking the user" text with a plain
  refusal. A probe with Hermes's real gate in a thread refused in 0.32 s and at once. Only the user's global choices
  (approvals off, yolo) would let a flagged call through, as in Hermes itself.
- **Memory servers (kit 0.4.2).** The first catalogue listed `mcp__hindsight__create_mental_model`,
  `update_mental_model` and `refresh_mental_model`. A memory server's MCP tools whose name says they change memory
  are now never served, like `memory`. Routing still pins kit 0.3.0 and should take 0.4.2 when it next pins.

### What the user's gateway can serve

Connected accounts (read only), Hindsight's read tools, `obsidian_context`, `session_search`,
`slides_to_markdown_host`, `text_to_speech` and `vision_analyze`. Web, image generation, video and crawl4ai are not
available in the gateway now, so they are not listed.

### Live check (Claude Code, Haiku, the user's real setup)

Installed at 21:10 (gateway pid 50990). For the check, `hermes hub tools claude-code on
mcp__hindsight__list_mental_models`, switched off again afterwards.

| Prompt | Result | Cost |
| --- | --- | --- |
| "use my Hermes hub", then `hermes_tool` with no arguments, then with that name and `{}` | The hook turned the session on (8,268 characters, 6 memories). The list named the one tool; the run went through Hermes's dispatch in the gateway in 0.21 s and returned `{"items":[],"total":0}`. The call log named the tool, never the arguments | $0.006 |

The first install of 0.4.0 failed to load: an unquoted colon in `plugin.yaml`'s description, so the gateway skipped
the plugin (the priors hooks, which run the plugin's scripts directly, kept working). A test now parses the
manifest.

## HB3 slice 3 (started 2026-12-04)

### Built (0.5.0)

`hermes_routing` with `status` and `updates`, read only. The hub asks routing's `routing_workflow` for `status`
through Hermes's dispatch, with no session, and shapes the answer (`routing_view.py`): the running workflows, the
five that ended last, each step's role, route, Kanban status, times and summary, without routing's model catalogue.
`updates` keeps each session's last look in memory (a gateway restart starts afresh). Routing's `pre_tool_call` hook
applies goal rules only to a session or a Kanban task, so a hub call passes.

### Live check (Claude Code, Haiku, the user's real setup)

Installed at 21:55 (gateway pid 57061). "use my Hermes hub", then `hermes_routing` status and updates: status answered
in 0.52 s (no workflow running, the five that ended last, each step with its route and summary), updates in 0.47 s
("nothing changed"), $0.007. Haiku reported six ended workflows; a direct call returned five, as designed.

### What routing's authority means for the rest

- **Steering.** Routing's `note`, `pause` and the like need the conversation that owns the workflow (a
  `ControllerCall` on its session). A hub call has none, so steering from a session would need routing to accept a
  new kind of authority. Built on Dec 5 (0.9.0, routing 1.27.0): see "Steering from sessions" below.
- **Handoff.** Routing's notices are injected as user messages that start a master turn (`notices.py`), so a
  harness agent's text must not take that path. `/routing start <text>` records a grant that releases without
  another approval, so a typed `/routing handoff <id>` built on it would release a plan written from a harness
  agent's text.
- **The user's choice (Dec 4): "Start at once".** Offered: approve the plan (`/routing approve` after a preview),
  start at once, or paste it yourself (`/routing start <text>`, no routing change). Built in routing 1.26.0 and hub
  0.6.0: `handoff_propose` and `handoff_withdraw` accept only calls with no Hermes conversation and not from a
  worker; a proposal is shown once as `pre_llm_call` context, marked as a proposal the master must not plan or
  start, and listed by `/routing handoff`; `/routing handoff <id>` runs it as `/routing start`. Proposals expire
  after 7 days.

### Live check of the handoff (Claude Code, Haiku, the user's real setup)

Installed with routing 1.26.0 at 22:40 (one gateway restart; routing's ledger moved to schema 11, backed up first).
"use my Hermes hub", then `hermes_routing` `handoff` with a text marked as a check, then `withdraw` with the id it
returned: `h-8b235da3` was pending, then withdrawn, 0.01 s each, $0.006. Routing recorded the session's harness and
folder; the proposal was never shown in Hermes (withdrawn before any Hermes turn) and never started. `/routing
handoff <id>` was not typed: starting one is the user's.

## HB7: harness models as ordinary models of a Hermes chat (0.12.0, 2026-12-08)

### Why

The user, Dec 8, after a Routing orchestrator turn hung for an hour and a half: the harness models should not be
orchestrators that start a turn on Kanban; each "acts like a normal model that, though running in their harnesses,
could be interacted with in Hermes, gets Hermes priors, skills, plugins, and memory (Hindsight)".

What Kanban gave a chat turn: two worker processes per message, a poll every second, heartbeats and a day-long
ceiling to keep the card alive (which let a background watcher hold a reply back), a lane shared with routed steps,
and no survival of a gateway restart. Routed steps keep Kanban: they are background work.

### Alternatives weighed

1. **The harness inside the provider call (chosen).** A child of the chat's own turn, stopped by the user's stop,
   its session continued on the next message.
2. Hermes's ACP client (`agent/acp_client.py`, used for Copilot): a fresh agent session per request with the whole
   chat each time, and Hermes tool calls parsed from text. No kept session, no cache.
3. One long-lived harness process per chat: the user chose restart-per-message in routing 1.35.0, and the
   provider's cache makes a restart cheap.
4. A daemon that outlives the gateway: more machinery, while no Hermes turn survives a restart either.

### The user's answers (Dec 8)

- Place: the hub; routing's orchestrator retires (its "Routed step" chat and harness-step plumbing stay).
- Hermes tools: real Hermes tool calls (shown in the chat, Hermes's approvals and hooks), not a quiet side bridge.
- Starting: like any model, no per-chat question.
- The harness's own tools: the orchestrator turns' guard now; asking the user in the chat later.

### Built (slice 1: Claude Code)

- `plugin/hermes-hub-models`: the provider "Hermes hub" (`plugins/model-providers/hermes-hub-models`). A chat's call
  carries `metadata['hermes_hub']` from the hub's `llm_request` middleware. A call without it is a side job Hermes
  sends to the chat's model as for any model (a title, compression, a session-search summary): `Engine.side_job` runs
  the harness once with no tools (`--tools ""`), no session (`--no-session-persistence`), Hermes's prompt for the job as
  the system prompt, at low effort. `SUPPORTS_HERMES_TOOL_CALLS = False` keeps Hermes's background reviews from
  re-running a harness.
- `hub/models.py`: the engine. Hermes's system prompt goes to `--append-system-prompt` on every call; the user's
  message goes in as Hermes sent it (the `<memory-context>` recall included, images as image blocks). Hermes's tools
  for the chat, less `NATIVE` (shell, files, code, web, subagents), are the run's MCP server `hermes` (the kit's
  bridge and proxy). A call of one pauses the harness: the model call ends with that tool call, Hermes runs it, and
  the next model call's tool result goes back to the waiting harness (`Turn.answer`); calls made together come back
  together. Partial messages stream (`--include-partial-messages`). The user's stop (Hermes closes the stream) stops
  the run; its session is kept. A retried call re-attaches to the run; a new message stops an unfinished one.
- Sessions: `plugin-data/hermes-hub/models/sessions.json`, one per chat, continued with `--resume` in the same folder;
  a new one is told the chat so far, a continued one what another model said meanwhile. A chat's kept Routing
  orchestrator session of the same harness is taken over (routing 1.37.0 lets go of it and never deletes it).
- Folder: the chat's own (its project, or the terminal's folder; not the home folder), else one of its own under
  `plugin-data/hermes-hub/models/chats/`.
- harness_kit 0.6.0 `guard.py`: routing's rough rules plus `hermes gateway restart|stop`, and writes only in the
  chat's folders. Only `HOME`, `PATH` and the like reach the harness, never Hermes's keys.

### Checked (Dec 8, a throwaway Hermes home, Sonnet 5.5 in Claude Code)

`hermes chat -q` asked it to add a note with Hermes's memory tool: the transcript shows the user's message, an
assistant message with the `memory` tool call, its result, and "probe ok"; the note was in that home's MEMORY.md.
A second message with `--resume` continued the same Claude Code session (it named the fruit it had picked).
Hermes's title generator, run in that home, titled a chat "Plan three-day Dolomites hiking trip in late June" in
2.6 s through the side job, and left no Claude Code session behind.

### Installed and checked live (Dec 8, 20:21, the user's real Hermes)

Installed with routing 1.37.0 (backups under `~/.hermes/backups/hermes-hub-20261209T011538Z` and
`agent-routing-20261209T011540Z`, one gateway restart). The Claude Code routes (Fable 5.2, Opus 5.5, Sonnet 5.5) are
under "Hermes hub" and gone from "Routing orchestrator". A hidden terminal chat in a scratch folder, Sonnet 5.5 in
Claude Code: asked to call `skills_list`, the transcript shows the assistant's tool call, its result and "The
skills_list tool listed 114 skills."; the second message continued the same Claude Code session ("114"). Claude Code
got Hermes's 23,143-character system prompt and, with each message, Hindsight's `<memory-context>`. 31 Hermes tools
were served. Deleting the chat removed its record (`on_session_delete` from the CLI); the Claude Code session files of
the check were removed by hand; Hindsight kept nothing (it retains every third turn).

### Next

Done in HB8 (0.13.0), below.

## HB8: every harness, guards that ask, routing's orchestrator retired (0.13.0, 2026-12-08)

### The user's asks (Dec 8)

"Finish all of them": Codex CLI and the other harnesses, the guard asking in the chat instead of refusing, routing's
orchestrator code retired, and the harness session files removed on chat delete and after 30 days. The guards to be
configurable ("might want to turn one or two of them off ... like normal coding sessions in Claude Code") and "in
line with what I do in Hermes". Every model the CLIs provide in the list; then, for OpenCode's 440 models (354 via
OpenRouter), only the user's own picks, with a typed "Opus 5.5 in OpenCode" usable "like Hermes itself does with the
Hermes models", or else a path for the user to choose which models show.

### Design

- **One runner per harness** (`hub/runners/`): how to list and find its models, launch a turn or a side job, parse
  its stream into text, thinking, session and result events, and keep, adopt and forget a session. The engine in
  `hub/models.py` is the same for all: the bridge for Hermes tools, the approvals socket, the guard's grant, the
  first-message system prompt for harnesses that take no system prompt per turn (re-sent when it changes).
- **Guard categories** in the kit's `guard.py`, each ask, allow or refuse (plugin settings `guard_<category>`). A
  hit on `ask`, and every shell command, goes over a per-turn unix socket to the engine, which asks Hermes:
  `check_all_command_guards` for shell commands (Hermes's approval mode, yolo, allowlist, deny rules), then
  `request_tool_approval` per category (rule key `hermes-hub:<category>`, so "always" is remembered per category).
  Without Hermes there to ask, an `ask` hit is refused with that reason. DeepSeek Harness's guard needs its
  Claude Code hook bridge; without it the guard is not there (DeepSeek Harness's own workspace-write mode stays).
- **Menu**: each harness's own listing; OpenCode's from its favourites, recents, config model and
  `models_opencode`. Typed `<model> in <harness>` (or `<harness>/<model>`) resolves against the harness's whole
  catalogue; a refused one (ChatGPT or Claude via OpenRouter, the Alibaba plan, Kimi 256k) says why.
- **Cleanup**: `on_session_delete` (reason delete) and an hourly sweep (30 days without a turn) call each runner's
  `forget`, then remove the chat's harness homes.
- **Routing 1.38.0**: a turn on an old orchestrator model ends its record and says where the model moved; the menu
  keeps only Routed-step; kept sessions stay for the hub to adopt, and routing's sweep still removes them on delete
  or after 30 days unless a hub chat took them over.

### Checked

Unit tests with a fake for each harness (hub 126, routing 511). Probes of each CLI in scratch folders (Codex 0.171.0,
Antigravity 1.5.24, DeepSeek Harness 0.2.2-rc.5, OpenCode 2.0.32); their sessions were deleted after.

### Installed and checked live (Dec 8, 23:04–23:34, the user's real Hermes)

Installed with routing 1.38.0 (backups under `~/.hermes/backups/hermes-hub-20261209T035812Z` and
`agent-routing-20261209T035814Z`, then the fixes below reinstalled; the user's OpenCode plugin rewritten by
`hermes hub setup opencode`, with a copy in `hermes-hub-opencode-plugin-20261209T035839Z`). Hidden terminal chats in
scratch folders, one per harness, each asked to call `skills_list` and answer with the count: GPT 6.2 Sol in Codex
CLI, Gemini 4 Carbon in Antigravity, DeepSeek Flash in DeepSeek Harness, DeepSeek Flash in OpenCode and Haiku 5.5 in
Claude Code all answered "114". Codex's second message continued its thread, and Hermes's prompt reached it once (on
resume Codex repeats only its own skills note). Every chat got a title from the side job.

- **Found and fixed:** Antigravity loaded the user's own `hermes-hub` plugin in the chat's run, and its session
  server (refusing until "use my Hermes hub") took the name `hermes-hub_hermes`. The per-chat plugin is now
  `hermes-hub-chat`, and `bin/hermes-tools` lists nothing under `HERMES_ROUTED_STEP`; the recheck answered "114".
- **Claude Code's list** inside the gateway is Hermes's whole Anthropic list (17 ids); now one row per model, in
  family order, without dated ids.
- **Guard:** asked to run `echo hb8 > <a file outside the chat's folder>`, Claude Code's call went to Hermes's
  command check, which flagged it and refused it as single-query mode refuses its own terminal; nothing was written.
- **Cleanup:** deleting the seven chats removed both Antigravity conversations, the Claude Code project folders,
  DeepSeek Harness's cache entry, the Codex and DeepSeek homes and OpenCode's session; the hub's run logs of a
  deleted chat now go too. Hindsight kept nothing from the checks.

## HB9: routed steps in the hub, and the chat's own size (0.14.0 with agent-routing 1.40.0, 2026-12-10)

The user: "I think we can have the harnesses in Hub only -- and the Hub models will be providing access to harness model
for routing." And: "when I use a hub model as the master model or going through a conversation with a Hub model for an
extended conversation, Hermes reports back that the conversation is too long."

**The contract with routing**, both ways, so neither plugin imports the other:

| What | Written by | Holds |
| --- | --- | --- |
| `models.json` `steps` | the hub | per harness: true, or why it cannot run steps |
| `metadata['routed_step']` on a worker's model call | routing | the card, its tools, its folders (its own first), its effort |
| `models/steps/<card>.json`, `.jsonl` | the hub | the models that answered, the problem that ended a run, the latest tool; the replies |
| `stop_handler`, `note_handler`, `check_handler` on the provider profile | the hub | end a step's harness, give it a note, try a model for the map |

**Evidence of the model**, per harness: Claude Code's assistant events (each with the model that answered), the model and
effort Codex and Antigravity give the guard's hook, DeepSeek Harness's log of its calls. OpenCode names none, so it runs
no steps.

**The chat's size.** Hermes 1.0 reads `usage.initial_prompt_tokens` as the chat's context and keeps `prompt_tokens` for
totals (`agent/turn_usage.py`). The hub estimates it from what Hermes sends (characters over four, tools included), never
above what the harness reports.

**Reloads.** Hermes loads plugins again in a running gateway as new modules. The engine is therefore kept outside them
(`sys.modules['_hermes_hub_running']`), and a new one takes over the turns of the one before.

**Checked live** (a throwaway Hermes home, the user's real harness sign-ins): a Claude Code model as routing's master;
steps in Claude Code, Codex CLI and Antigravity with a write outside refused, notes to a running step, a stop, a restart
with a note. DeepSeek Harness was refused as it should be while its hook bridge (0.2.1-rc.2) did not load in 0.2.2-rc.5.
The user updated the bridge the same day; run through the hub's engine under a step's rules, its guard then blocked a
write outside the folder and a `git push`, and the record named the model.
**Not checked:** DeepSeek Harness on a real routing card since that update; a step of more than a few minutes; a chat long enough for
Hermes to compress it for real.

**0.14.1 (Dec 11), layout and old processes.** The user: "let the agents know that codeblocks, commands, etc. should be
written in the quoted commands/codeblocks". The cause was Hermes's `PLATFORM_HINTS['cli']`: a local chat keeps the app it
was started in (`SessionPolicy.platform`), so one started with `hermes` is told "Markdown does NOT render" in the desktop
too. `format_lines` puts the layout last in the hub's lines, by the `platform` Hermes names in the `llm_request`
middleware; messaging chats keep their own rules. Compared on the hint's exact text: Gemini in Antigravity wrote bare
commands before and fenced ones after; Claude Code, Codex CLI and DeepSeek Harness fenced theirs. And `write_catalog`
leaves `models.json` alone in a process whose `VERSION` is not the installed one: five terminal chats opened on 0.13.1 had
rewritten it without `steps` every hour.

## Steering from sessions (0.9.0 with routing 1.27.0, 2026-12-05)

### The choice

Routing's notes, stops and restarts were the user's typed `/routing` commands only (and the Agents panel), and an
agent reads a note as the user's own ("follow them"). Offered on Dec 5:

- every steer a proposal the user confirms;
- notes straight to the step, stops and restarts proposed;
- no steering from sessions.

The user chose the second.

### Built

- **`note`** → routing's `session_note`. Routing keeps it with source `session` and a fixed text prefix
  (`steering.SESSION_NOTE`, then which session: "a Claude Code session in ~/x, written by its agent, not typed by
  the user"). Every reader sees that mark:
  - at the start of an attempt, in a block of its own after the user's notes, which "come first";
  - while a Hermes or harness agent works;
  - in `hermes_notes`, the master's decision notice, `/routing agents` and the Agents panel ("Your Claude Code
    session …, written by its agent").

  The master is not woken by it: a harness agent's text never takes the notice path. A held, finished or ended
  step takes no note.
- **`stop` and `restart`** → routing's `steer_propose`.
  - Routing checks that the user could stop or restart the step now (the typed command's checks, factored out as
    `steering.stoppable`).
  - It records the proposal (`steers`, ledger schema 12) and shows it once as context on the user's next Hermes
    turn and in `/routing steer`.
  - `/routing steer <id>` runs it as `/routing stop` or `/routing restart` would. The audit and the master's stop
    notice name the proposal and say the user confirmed it, and a restart's note stays marked as the session
    agent's.
  - Proposals expire after 24 hours, since a stop is about the work as it is now.
- Only calls with no Hermes conversation and not from a worker reach these actions, as for handoffs.
- **Checks.** Routing: 438 tests (7 new: delivery to a Hermes worker with the mark, the start block, the decision
  notice, stop and restart through `/routing steer`, refusals, Codex). Hub: 88 tests.

## Slice 4 design: whether a harness uses the hub (settled 2026-12-04)

The user asked (Dec 4) for "some intuitive way to set whether one harness uses the Hermes hub", with UI/UX in mind.
This is the design for the Hub page and `hermes hub`; the user settled its two questions the same day.
Nothing is built yet.

### What is wrong today

- **Three separate controls do one job.** Setup with `--mode ask|always` sets when sessions get Hermes. Undo takes
  the hub out. The global `serving` switch stops the servers. None of them answers the plain question "does Claude
  Code use my hub?" in one place.
- **Changing your mind costs a setup.** The mode is written into the harness's hook commands, so going from ask
  to always rewrites the harness's config. Codex then asks for its hooks to be trusted again in `/hooks`.
- **Off means undo.** The only per-harness off is taking the hub out, with backups and restores. That is heavy for
  "not this week".

### The control: one choice per harness

Each harness gets one row on the Hub page with a three-way segmented control: **Off · When I ask · Always**.

| Choice | What a session gets | Words under the control |
| --- | --- | --- |
| Off | Nothing. The hooks print nothing, and `hermes` answers "The Hermes hub is off for Claude Code" | Sessions get nothing from Hermes |
| When I ask (default) | Today's ask mode: nothing until a prompt says "use my Hermes hub", then priors and tools for the rest of that session | Say "use my Hermes hub" in a session to bring Hermes in |
| Always | Priors at every new, cleared or compacted session, and the session counts as on from its start | Every new session starts with your priors and Hermes tools |

Why this shape:

- **One question, one control.** A segmented control shows all three choices and the current one at a glance,
  with no menu to open. It reads like the site access choice for browser extensions ("when you click", "on all
  sites"), which people already know.
- **The middle is the default.** "When I ask" keeps the user's Dec 4 decision as the starting point. The two ends are
  the deliberate moves.
- **The words follow the choice.** One sentence under the control says what a session will get, so nobody has to
  remember what "ask mode" meant.
- **Takes effect at once, and is undone the same way.** No "Save" button, no restart, no harness config change, no
  Codex re-trust (below). The row says "Applies to new prompts" for a moment after a change.

### What makes it instant

- **Hooks that read the choice when they run.** Setup installs both hooks once: the session-start hook (new,
  cleared and compacted sessions) and the prompt hook (Antigravity's `PreInvocation`). Their commands carry no mode.
  Each run reads the harness's choice and does nothing when it is Off, or when it is "When I ask" and the session is
  not on. After this one setup per harness (and one Codex `/hooks` trust), changing the choice never touches the
  harness again.
- **Where the choice lives.** A plugin setting per harness, `use_codex_cli`, `use_claude_code` and
  `use_antigravity` (off, ask or always), next to the tool switches. Settings → Plugins renders it, the Hub page
  writes it with `plugins.manage`, and `hermes hub use` writes it with `set_config`. The hooks run without Hermes and
  cannot read config.yaml, so the gateway copies the three choices into `plugin-data/hermes-hub/use.json` whenever
  config.yaml changes (a check of its modification time every few seconds), and the CLI writes both at once. The
  `hermes` server reads the setting itself, so tools follow a change at once; the priors follow within seconds.
  With no `use.json` (gateway never ran 0.7.0), a hook falls back to the mode kept in `setup.json`.
- **Cost of Off.** The prompt hook still starts once per prompt and exits after reading a small file, about the
  cost of a `python3` start. Taking the hub out removes even that.

### The row

```
Claude Code                                   [ Off | When I ask | Always ]
Set up · used 12 min ago · Hermes tools: 2 on ›
Say "use my Hermes hub" in a session to bring Hermes in.
```

- **Status line.** Set up or not, when a session last used the hub, and how many Hermes tools are on. Codex adds
  "Hooks need your trust: run /hooks in Codex" until its hook has run once.
- **Tools behind one link.** "Hermes tools: 2 on" opens the per-harness tool list from slice 2 (grouped by
  toolset, never-served tools not shown). Recall is listed as always on. Off greys the count but keeps the switches,
  so turning the harness back on brings back the same tools.
- **Not set up.** The row shows "Set up" instead of the control. Setup ends with the control on "When I ask".
- **Taking it out.** "Remove from Claude Code" sits in the row's menu, not next to the control. It is the existing
  undo with backups and asks first, saying it restores the harness's files.

### The page around the rows

- **The master switch at the top.** "Serve Hermes to your coding sessions", the existing `serving`. Off pauses every
  harness without changing their choices; each row then says "Paused: the hub is off".
- **Below the rows.** The priors preview (what a session would get now) and recent calls (harness, tool, ok,
  seconds, never arguments), as planned for slice 4.

### In a session and in the terminal

- **The same words everywhere.** `hermes hub use <harness> off|ask|always` sets it, and `hermes hub` lists each
  harness as "Off", "When you ask" or "Always". `setup --mode` stays for scripts and writes the same setting.
- **Out of one session.** "stop using my Hermes hub" in a prompt turns the hub off for the rest of that session,
  under either "When I ask" or "Always", so "Always" never traps a session.

### The user's answers (Dec 4)

1. **Three choices.** "offer always, make a 3-way switch": the control is Off · When I ask · Always, not an on/off
   switch.
2. **Off keeps the server listed.** "yes" to keeping `hermes` in the harness when it is Off, so switching back is
   instant and needs no harness config change.

### Built (0.7.0)

- `use.py`: the choice per harness. The plugin settings `use_<harness>` (str, choices `off`, `ask`, `always`; Hermes
  renders them as a dropdown) are the source; the gateway's `Mirror` copies them into `use.json` every 3 seconds when
  they differ, and `hermes hub use` writes both. A hook goes by `use.json`, then the `--mode` an older hook names,
  then `setup.json`, then ask. YAML reads a bare `off` as false, so false counts as off.
- Setup installs both hooks with no mode (`hooks: 2` in `setup.json`). A harness set up earlier keeps working under
  Off and When I ask until it is set up again; `hermes hub` and `hermes hub use` say so.
- The server refuses every call from a harness set to Off ("off-harness" in `calls.jsonl`), before the session gate.
- `sessions.json` marks a session the user stopped (`stopped`); it is not on for the server, and Always does not
  turn it back on after a compaction. Asking again turns it on.
- The Hub page (`desktop/plugin.js`), as designed above, reads `/hub json` (`page.py`) through `slash.exec` and
  writes `use_<harness>`, `tools_<harness>` and `serving` through `plugins.manage`. Rendered in jsdom with the
  desktop app's own React 19 against `/hub json` built from the user's real home (read only): the three rows, the
  warnings for hooks from 0.6.0 and for Codex, the recent calls; Always, a tool box and the master switch each wrote
  the one setting they should. The render caught duplicate keys (a toolset named like its only tool, and connections
  twice), fixed before commit. Not yet seen in the app itself.
- 79 tests (11 new in `tests/test_use.py`).

### Installed and checked live (Dec 4, 23:00)

- Installed (backup `hermes-hub-20261205T035543Z`), `hermes hub setup` run again for Codex CLI, Claude Code and
  Antigravity on the user's real configs (the first backups kept): each now has the prompt hook and the
  session-start hook with no mode, `hooks: 2`, When I ask. One gateway restart (pid 67095); the mirror found the
  settings and `use.json` agreeing and wrote nothing.
- **Off** (Claude Code, Haiku): `hermes hub use claude-code off`; five seconds later the gateway had kept the setting
  in `use.json`. "use my Hermes hub" brought no priors (no line in `priors.jsonl`), and `hermes_recall` was refused
  with the Off message (`off-harness`), $0.005. Set back to When I ask.
- **When I ask** with the new hooks: the priors came (8,231 characters, 6 memories recalled, 3.8 s), and
  `hermes_recall` answered in 2.3 s, $0.006.
- The desktop app had not yet copied the Hub page (`desktop-plugins/hermes-hub`) right after the install; it does
  so when it loads plugins again.

## Step 6: OpenCode (0.8.0, 2026-12-04)

### Facts (OpenCode 2.0.32, probed in a scratch project)

- **No command hooks; JS plugins.** OpenCode loads every `.js` file in `~/.config/opencode/plugins` (and a project's
  `.opencode/plugins`) by itself. A plain default export `{id, setup(ctx)}` works, with no package to install.
- **The `context` hook** (`ctx.session.hook("context", …)`) runs before every model call of a session, tool
  continuations too, with `sessionID`, `messages` (each user message has an `id`, `role` and `content` parts) and
  `system`. Text pushed onto `system` reaches the model (it repeated a word given only there) and stays out of the
  transcript. The `prompt` hook also sees the prompt, but `context` alone covers every way a prompt arrives.
- **MCP from a plugin.** `ctx.mcp.transform((servers) => servers.set(name, config))` adds a server
  (`{type: "local", command: [...]}`) that connects like one from `opencode.json`; tools reach the model through
  OpenCode's code mode (`tools.hermes.hermes_recall(...)`).
- **The session in each call.** Every `tools/call` carries `_meta["ai.opencode/sessionID"]`, the same id the hooks
  see, code mode included.
- **One background service** (`opencode serve --service`) runs every session; `--standalone` gives a run its own
  server. The plugin and the MCP servers live in the service, so no process stands for one session.
- **`opencode run` waits on an open stdin.** With nothing piped in, close it (`< /dev/null`).
- MCP servers connect a moment after the first model call in a folder the server has not served yet (a new
  standalone run, or the service's first session in a folder after it starts): that first call may find the tool
  unknown, and the model's retry works.

### Design (0.8.0)

- Setup writes the plugin `~/.config/opencode/plugins/hermes-hub.js`, generated with the hub's paths, and nothing
  else; undo deletes it. A file of that name that is not the hub's (no `// hermes-hub:` first line) stops setup.
- On a turn's first model call (a user message id it has not seen), the plugin runs `hermes-priors --event
  session` the first time it sees the session (resume when the session has earlier prompts) and `--event prompt`
  when the prompt says "my hermes". `hermes-priors` prints `{system, keep, clear}`: kept text goes with every model
  call of the session, other text with this turn's calls only; `clear` drops kept text ("stop using my Hermes hub").
- The server takes the session from the meta alone for OpenCode (`serve.META_ONLY`); `sessions.harness_process`
  returns None for it, so no process is recorded.
- Known limit: an OpenCode subagent has a session of its own, so under When I ask the hub is not on in it.

### Live check (scratch project and Hermes home, DeepSeek Flash)

- Turn 1, "Please use my Hermes hub …": the plugin loaded, `hermes` connected with 3 tools, the priors came (6,723
  characters; recall empty, since the scratch home has no Hindsight), and the model described the user's answer
  style from them. `hermes_recall` through code mode was answered for that session.
- Turn 2, the same session in a new OpenCode process: the plugin saw it as resumed and gave the priors again, then
  "Stop using my Hermes hub" turned it off (`stopped` in `sessions.json`).
- Turn 3: `hermes_recall` in that session was refused with the off-session message (`off-session` in `calls.jsonl`).

### Installed and checked live (Dec 5, the user's real OpenCode)

- Installed (backup `hermes-hub-20261205T051851Z`), gateway restarted (it serves `opencode` now),
  `hermes hub setup opencode --mode ask` (wrote only the plugin file), `opencode service restart`.
- A session through the real service, from a scratch folder (DeepSeek Flash): "use my Hermes hub" gave the priors
  (6,723 characters; their Hindsight recall timed out at 4 s) and turned the session on; the model described the
  user's style from them. `hermes_recall` returned 38 memories in 2.8 s, after one "unknown tool" while the folder's
  MCP servers connected.

## On request (0.2.0, 2026-12-04)

### Facts per harness

- **Codex CLI.** `UserPromptSubmit` gets `prompt` and `turn_id` with the common fields, takes no matcher, and adds
  plain stdout or `hookSpecificOutput.additionalContext` as developer context; `additionalContextLimit` applies.
- **Claude Code.** `UserPromptSubmit` gets `prompt`, takes no matcher, and adds plain stdout or `additionalContext`
  (10,000 characters at most). Exit 2 or `"decision": "block"` would block the prompt; other failures do not.
- **Antigravity.** It has no prompt hook. `PreInvocation` runs before every model call with `lastUserInput`, and
  `invocationNum` is 0 on the first call of each turn: a probe saw 0 and 1 in a turn with a tool call, then 0 again
  in the next turn. A hook that printed nothing did not block the turn, but the hub prints `{}` anyway.

### Live check

One prompt per harness, from a scratch repository, with the user's real setup for Claude Code and Antigravity and
the setup's `hooks.json` in a scratch `CODEX_HOME` for Codex (`--dangerously-bypass-hook-trust`). Each began
"use my Hermes hub" and asked what the agent knew about the user.

| Harness | Model | Answer | Cost |
| --- | --- | --- | --- |
| Claude Code | Haiku | Style, and a project from the memory files | $0.004 |
| Antigravity | gemini-4-carbon, low | The same | 11,495 input, 54 output |
| Codex CLI | gpt-6.1-sol, low | The same | 16,948 input |

Each hook gave 6,511 characters and recorded its session as on. The three recalls ran at once and each passed the
4-second limit, so the blocks held the files only; a single recall afterwards took 2.4 s.

