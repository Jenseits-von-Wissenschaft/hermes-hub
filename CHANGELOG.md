# Changelog

Local installation **0.15.3** (Dec 27, backup `hermes-hub-20261227T025755Z`, gateway restarted).
The live gateway lists one GPT 6.3 Astra in Codex CLI entry with Ultra and Persistent. The provider's three
runtime overrides work locally but fail Hermes 1.1.1's catalog admission check.

## 0.15.3 (2026-12-27) — Independent effort checks across Hermes updates

- Use the provider's cached effort list for both documented hooks. Refresh it on discovery and catalog changes.
- Isolate three local compatibility fallbacks. Hermes's own declared levels and positive Persistent answers
  take precedence. Missing helpers and release numbers cannot disable the other checks.
- Verify partial upgrades, keyword changes, profile lookup failures and catalog refreshes in the offline suite.

## 0.15.2 (2026-12-26) — Ultra and Persistent on one Codex CLI model

- The Hub provider now reports the levels each Codex CLI model offers to the Hermes picker and accepts
  Persistent on eligible models. A chat keeps the chosen effort through the Hermes transport and Codex resume.
- GPT 6.3 Astra has one menu entry on Hermes 1.1.1. The older Persistent ID still selects that effort in saved chats.
- Regression tests exercise the Desktop capability payload, selection checks, request construction, and the
  command arguments of a recording Codex stand-in.

## 0.15.1 (2026-12-21): harnesses use your proxy; a harness that cannot start says why

You reported (Dec 21) that a chat on Fable 5.2 in Claude Code ended with "stopped with an error:" and nothing after it.

- **Why it was empty:** Claude Code could not load your organisation's settings from Anthropic, and it refuses to
  start without them. It gave its reason in a field the hub did not read, so the hub printed an empty reason.
- **Now** the chat shows Claude Code's own words. For this failure it adds what helped on Dec 21: if your network is
  fine, run `claude` once in a terminal; once it starts there, the next message in Hermes works. When a harness gives
  no reason at all, the chat shows the last lines it printed instead.
- Why the copy Hermes started could not load the settings on its own is not known: a minute later both could reach
  Anthropic. The `claude` run in a terminal renewed the sign-in and loaded the settings, and Hermes's runs have worked
  since.

You reported (Dec 21) that GPT 6.3 Astra in Codex CLI stopped with "Reconnecting... 2/5 … certificate not valid for
name chatgpt.com; certificate is only valid for *.facebook.com".

- **Why:** on your network chatgpt.com resolves to a Facebook address, so a direct connection reaches the wrong site.
  Your apps go through your proxy (Clash Verge, port 7897). The gateway runs without proxy variables, and Codex CLI and
  Claude Code read only those, so they connected directly. Hermes's own requests read the system's proxy settings and
  were not affected.
- **Now** every harness the hub starts gets the proxy your system uses (System Settings → Network, which Clash Verge
  sets). Proxy variables Hermes already has are passed as they are; local addresses never go through the proxy.
  Checked with Codex CLI: without the proxy it failed on the certificate and retried; with it, it answered at once.
- **A notice is not an end.** Codex CLI's "Reconnecting... n/5" ended the turn, although Codex CLI then switched from a
  WebSocket to HTTPS and answered. The notices now show among its working lines, and the turn ends only when Codex CLI
  is done or gives up.

## 0.15.0 (2026-12-14): every effort a harness offers, even one Hermes has no name for

You asked (Dec 14) that the hub read the models' real reasoning efforts: ChatGPT now has `persistent`, above max and
ultra.

- **Why it was missing:** Codex CLI already listed `persistent` for GPT-6.3 Astra, but the hub kept only the levels on a
  list of its own, which ended at `ultra`. Claude Code's levels came partly from Hermes's table, DeepSeek Harness's from
  a list in the hub.
- **Now** each harness's own list counts, every level on it: Codex CLI's model cache, Claude Code's `--help` (Hermes's
  table only takes away a level a model lacks, Opus 4.6's `xhigh`), Antigravity's model names (a new suffix counts
  beside known ones), DeepSeek Harness's config schema, OpenCode's variants.
- **A level Hermes cannot send gets its own menu entry.** Hermes, its desktop control and Kanban know only none,
  minimal, low … max and ultra. So `GPT 6.3 Astra (Persistent) in Codex CLI` (id
  `GPT-6.3-Astra-Persistent-in-Codex-CLI`) always runs at `persistent`, in a chat or as a routed step, and a routed
  step's run is checked against that level. The entry goes by itself once Hermes learns the name.

## 0.14.1 (2026-12-11): replies are laid out for Hermes, not for a terminal

You reported (Dec 11) that commands came without code blocks, so that `$HOME … $HOME` was drawn as a formula.

- **Why:** Hermes tells the model which app the chat is in when the chat starts, and keeps that. A chat started with
  `hermes` in a terminal is told "Markdown does NOT render, write plain text" for good, also when you read it in the
  desktop app; 21 of your last 37 chats were started so. The model did as it was told.
- **Now** every hub chat is told, as the last word, that its reply is read in Hermes and not in the harness's terminal:
  Markdown, each command, script or log in its own fenced block with its language, paths and identifiers in backticks.
  WhatsApp, Telegram and other messaging chats keep the rules Hermes gives them. Routed steps get a short form for their
  summaries and reports. Checked with Gemini in Antigravity (before and after), Claude Code, Codex CLI and DeepSeek
  Harness. A chat under way gets it with its next message.
- Models that do not run in a harness read only Hermes's own line. Hermes's setting `platform_hints.cli` changes it
  (README, "Code blocks").
- **An old terminal chat no longer breaks routed steps.** A `hermes` left open over an update kept rewriting the hub's
  model list as its old version knew it, every hour, so routing read "this Hermes hub cannot run routed steps yet". From
  this version on, a process older than the installed hub leaves the list alone.

## 0.14.0 (2026-12-10): long chats are no longer "too long"; routed steps run here

**Long chats.** You reported (Dec 10) that a longer chat on a hub model ends with Hermes saying the conversation is too
long. The sizes Hermes was told were wrong: 1.4 million tokens for one chat and 2.2 million for another, whose text was
about 53,000. It tried to compress them, saw no change, and started a new chat in their place. The first (Dec 9, Claude Code)
was the fault 0.13.1 fixed. The second (Dec 10, Antigravity) was another:

- **Antigravity reports a running total** for its whole session, which the hub took for one turn. It now takes the
  difference since the last turn.
- **Hermes now gets the chat's own size** for every harness, beside the token totals: what Hermes itself holds and sends,
  its instructions and tools included. A harness keeps its own context and compacts it itself, so its figures say
  nothing about the chat. No harness's count can end a chat this way any more. Hermes's context meter shows the same.

**Routed steps** (with agent-routing 1.40.0). Routing has no harness code of its own any more: a step on a hub model runs
its harness here, held to what routing granted.

- The step's tools decide the harness's own (shell, web, subagents). Writing outside the step's folders, pushing,
  publishing, `sudo`, system-wide installs and account changes are refused whatever your guard settings say, since nobody
  is there to ask.
- The hub records which model answered, and ends a run that leaves the step's model or effort, or whose guard is not
  running. Routing reads that record before a step counts.
- Claude Code, Codex CLI and Antigravity can run steps. DeepSeek Harness can once its hook bridge matches its version (it
  loads only its own, so a bridge from before an update is silently off, in your chats too; `hermes routing doctor`
  names the command). OpenCode cannot: it does not say which model answered.
- Notes reach a running step with its next tool call; a stop ends it. A step's harness session is kept for three days.

**Also**

- **A harness never outlives its Hermes process.** A small process beside each run ends it when Hermes is killed or
  restarted in the middle.
- **A plugin reload no longer splits a turn.** When Hermes loaded its plugins again during a turn (a plugin switched or
  updated, or just after a start), the next tool result started the harness a second time and left the first one waiting
  for up to half an hour. The turn now goes on.

## 0.13.1 (2026-12-09): no more "no reply came back", and no compaction on every turn

In your Superagent chat (Dec 9, 00:17), Claude Code resumed a session whose earlier background command it had
stopped. It first reported that with an empty result of its own (no model call), and the hub took it for the reply:
the chat said "Hermes hub: no reply came back" and the turn closed while Claude Code went on, so its Hermes tool call
and shell commands then failed ("the chat turn ... has ended", "Hermes could not be asked"). The hub stops what a
turn leaves running 30 seconds after its reply, so the next turn of such a chat met this each time.

- A Claude Code result with no model call, no text and no error is not taken for the reply; the turn waits for the
  message's own.
- **The usage Hermes sees is the harness's context, not the turn's sum.** The hub reported Claude Code's turn usage,
  which counts every model call of the turn; Hermes takes the prompt size as the chat's, so at 00:14 it saw "114
  messages, ~4,344,670 tokens" and compacted the chat on every turn. Each compaction made your working-notes engine
  archive a window (its archive is 3 GB) and put recent messages back into the chat, and one long archive write
  locked out a read: "This turn did not complete" at 00:15. Now the prompt size is the last top-level call's
  (Claude Code), the last call in Codex's own record of the thread (Codex), or the turn's input over its model calls
  (Antigravity, which reports no single call; never more than the last). DeepSeek Harness and OpenCode already
  reported their last step. The output is still the whole turn's.

## 0.13.0 (2026-12-08): every harness as a chat model, guards that ask you, cleanup (HB8)

You asked to finish the list: the other harnesses, asking in the chat instead of refusing, retiring routing's
orchestrator, and removing a harness's session files when its chat goes. You also asked that the guards be yours to
set, in line with what you do in Hermes; that each harness list what its CLI offers; and that OpenCode list your own
picks, with any other model it has reachable by typing it.

- **Codex CLI, Antigravity, DeepSeek Harness and OpenCode under "Hermes hub"**, beside Claude Code. Each runs inside
  the chat's turn as Claude Code does, with Hermes's system prompt, your recall, Hermes's tools as real tool calls
  (through the harness's MCP), its session kept per chat and continued, your stop stopping it, and Hermes's side jobs
  (titles, compression) answered by a one-off run. Codex gets Hermes's prompt as its developer instructions and keeps
  each chat in a Codex home of its own (your sign-in linked in, your Codex config not read); Antigravity gets a
  plugin in the chat's folder for the turn, removed after it; DeepSeek Harness gets an overlay for the turn; OpenCode
  runs standalone with the hub's plugin and MCP server passed in for the turn. Kimi Code is set aside.
- **Each harness lists what its CLI offers**: Claude Code its models, Codex its visible models, Antigravity
  `agy models`, DeepSeek Harness DeepSeek Flash. **OpenCode lists your picks**: its favourites and recent models,
  your OpenCode config's model, and the new setting `models_opencode`. Any other model a harness has can be typed:
  `/model Kimi-K3-in-OpenCode` (hyphens, as Hermes refuses spaces). ChatGPT and Claude models never run through
  OpenRouter, the Alibaba plan stays off, and Kimi's 256k variant is never picked; asking for one says why.
- **Guards you set, asked in the chat.** Six categories: writing outside the chat's folder, pushing, publishing,
  sudo, system-wide installs, account or config changes. Each is `ask` (the default), `allow` or `refuse`, in
  Settings → Plugins → hermes-hub or with `hermes hub guard <category> ask|allow|refuse`. `ask` is Hermes's own
  approval prompt in the chat (once, this session, always, deny), as for its own tools; `/yolo` and approvals off
  skip it as they do there. Every shell command a harness model runs also passes Hermes's command check (approval
  mode, allowlist, deny rules). The harness waits for your answer up to 15 minutes; the chat shows it is waiting.
- **Cleanup.** Deleting a chat removes its harness sessions (Claude Code's files, Codex's home, Antigravity's
  conversation, DeepSeek Harness's sessions, OpenCode's session) and the hub's logs of its turns; a chat with no
  turn for 30 days has them removed too, and starts anew with a recap if you come back. Archived chats keep theirs.
- **A chat that had a Routing orchestrator session continues it here**, for every harness: agent-routing 1.38.0
  retires its orchestrator, and the chat's next message under the hub model carries the kept session on.
- **Your own hub setup stays out of hub chats.** Your session-side `hermes` server lists no tools in runs Hermes
  started itself (Antigravity loads your plugins there too), and the hub's per-chat Antigravity plugin is named
  `hermes-hub-chat` so the two never share a server name. Your OpenCode plugin skips those runs once rewritten.
- Claude Code's list follows Hermes's Anthropic list: Fable, Opus, Sonnet, Haiku, each newest first, one row per
  model (Opus 4.5, not its dated id).
- Kit 0.7.0 (the guard's categories and its asking over the turn's approval socket); agent-routing pins it.

## 0.12.0 (2026-12-08): coding harnesses as ordinary models of a Hermes chat (HB7)

You asked for the harness models to act like normal models in Hermes, with your Hermes priors, skills, plugins and
memory, and not as Kanban jobs. Your choices (Dec 8): they live in the hub and routing's orchestrator retires; Hermes
tools run as real tool calls; picking one just starts it, like any model; and the guard routing's orchestrator turns
had stays for the harness's own tools, with asking you in the chat to come later.

- **A new provider, "Hermes hub", in Hermes's model menu**, with the Claude Code routes of your model map (Opus 5.5,
  Sonnet 5.5, Fable 5.2 in Claude Code; without agent-routing, Opus and Sonnet). Pick one and talk: no
  `/routing orchestrate`, no question first. It works in the desktop, in terminal chats and over the gateway.
- **No Kanban, no worker.** Claude Code runs inside the chat's own turn: it starts at once, its words stream as they
  come, and your stop in Hermes stops it. Its session is kept per chat and continued on your next message.
- **Your Hermes context, as Hermes gives it to any model:** Hermes's system prompt for the chat (working style,
  memory files, skills index, context files) and your message with Hindsight's recall for it. Hermes keeps the
  transcript, so Hindsight retains the chat as for any model.
- **Hermes tools are real tool calls.** Memory, skills, session search, Hindsight, your plugins' tools, routing's
  `routing_workflow` (so the chat's harness model is routing's master as any model is): when Claude Code calls one,
  Hermes runs it with its own approvals and hooks and shows it in the chat, and Claude Code carries on with the
  result. Its own tools (shell, files, web, subagents) show as thinking.
- **Hermes's side jobs work as for any model:** chat titles, compression and session-search summaries go to the
  chat's model; the hub answers them with a quick one-off run of the harness (no tools, no session kept). A title
  takes about 3 seconds.
- **A chat that had a Routing orchestrator session in Claude Code continues that session here**, in the folder it
  worked in.
- **The guard:** writing outside the chat's folders, pushing, publishing, sudo, system-wide installs and account or
  config changes are refused (harness_kit 0.6.0, `guard.py`). Whatever Claude Code leaves running in the background
  after its reply is stopped 30 seconds later.
- `scripts/install.py` installs the provider into `plugins/model-providers/hermes-hub-models` (backed up and rolled
  back with the rest).
- Codex CLI, Antigravity, DeepSeek Harness, Kimi Code and OpenCode follow; until then they stay under "Routing
  orchestrator".

## 0.11.0 (2026-12-07): turning the hub on no longer waits for the recall

- **"use my Hermes hub" answers at once.** Turning the hub on gave the memory files only after a Hindsight recall of
  up to 4 seconds, and about half the time the recall ran out of those 4 seconds and gave nothing. Now the files
  come at once and the recall runs in the background, with more time; what it finds comes with your next message in
  that session (Claude Code, Codex CLI, Antigravity). A context that is cleared or compacted gets the same. OpenCode
  and the setup check wait for the recall as before. Asking again in a session still recalls for that message.
- **One-command install for anyone:** `scripts/install.sh` checks Python, Hermes and its version, shows the plan,
  asks, installs with backups, offers the gateway restart, then offers to set up each coding harness it finds, one
  question each (`--mode always`, `--no-harnesses`). `--rollback DIR` undoes an install.

## 0.10.0 (2026-12-06): your hub sessions are kept in your Hermes memory (HB4)

Your answers to round 13 (Dec 6): only sessions where the hub was on; the conversation itself; the shared bank,
tagged; and a tool that saves on request, to Hindsight or to Hermes's memory files.

- **Hub sessions are saved to Hindsight.** A session where you said "use my Hermes hub" (or whose harness is on
  Always) is kept in your Hermes memory as one document: your messages and the agent's replies, without tool calls,
  tool output or thinking, with secret-looking text masked. The gateway reads each session where its harness keeps
  it, every 5 minutes, and appends what is new, so a session that is killed is still kept up to its last turn.
  Hindsight pulls the facts out, as it does for Hermes's own chats, and Hermes's chats and the session priors can
  recall them. Each document is tagged `source:harness`, `harness:<name>`, `repo:<folder>` and `session:<key>`.
- **Never saved:** sessions from before 0.10.0 first ran, a session you turned off ("stop using my Hermes hub"), a
  harness on Off or left out of `writeback_harnesses`, folders in `writeback_skip`, and routed steps.
- **`hermes_save`.** When you ask a session to save something to Hermes, it keeps one fact: a note in Hindsight (the
  default), an entry in `MEMORY.md`, or one about you in `USER.md`. Hermes's own memory tool writes the files, with
  its limits, its safety scan and its approval setting.
- **See and forget.** The Hub page has a "Saved to Hermes" section: a switch, and each saved session with Forget,
  which deletes its document and saves nothing more of it. Also `hermes hub saved`, `hermes hub forget <session>`
  and `/hub forget <session>`. New settings: `writeback`, `writeback_harnesses`, `writeback_skip`.

## 0.9.1 (2026-12-05): the servers start in the gateway process only

- **Fixed: after a gateway restart, sessions could get "Hermes did not answer (Connection refused)".** Another
  process that loads every plugin (it imports `gateway.run` too) passed the hub's "is this the gateway?" check
  20 s after the restart. It wrote its own sockets into the harnesses' specs and exited, so every call went to a
  dead socket. Now the hub starts its servers only once this process holds Hermes's live gateway runner and
  Hermes's own `gateway.pid` names no other live process. It checks every half second for up to 5 minutes after
  loading, once per process. Another process starts nothing and writes nothing.

## 0.9.0 (2026-12-05): steer routed steps from a session (needs agent-routing 1.27.0)

- **`hermes_routing` `note`** (workflow_id, step_id, text): sent to routing's `session_note`, which gives it to the
  step's agent at once (with its next tool result, or when it starts), marked as written by this session's agent,
  not typed by you. You chose this on Dec 5.
- **`stop` and `restart`** (with `text`: the note the new agent starts with, or for a stop why): proposals through
  routing's `steer_propose`. The session is told to tell you the command; nothing happens until you type
  `/routing steer <id>` in Hermes. `withdraw` takes `steer_id` as well as `handoff_id`.
- **Status** lists pending stops and restarts (`pending_steers`), as it lists pending handoffs.
- The prompt-hook block names the new actions. With an older agent-routing, the tool says these need 1.27.0.

## 0.8.0 (2026-12-04): OpenCode (step 6)

- **OpenCode is the fourth harness** (`hermes hub setup opencode`). OpenCode has no command hooks, so setup writes
  one file, the hub's plugin `~/.config/opencode/plugins/hermes-hub.js`, which OpenCode loads by itself. The plugin
  adds the `hermes` MCP server through OpenCode's plugin API (`ctx.mcp.transform`), so no OpenCode config file
  changes, and undo deletes the file. Setup refuses to replace a file of that name that is not the hub's.
- **How it gives the priors.** On the first model call of each turn (OpenCode's `context` hook), the plugin runs
  `hermes-priors`: the first time it sees a session (`source` resume when the session has earlier prompts), and when
  the prompt mentions "my hermes". It adds what that prints to the session's system prompt. OpenCode keeps that text
  out of the transcript, so the plugin adds the kept text to every model call of the session, and a turn's own text
  (a recall when asked again, the "turned off" note) to that turn only. `hermes-priors` prints
  `{system, keep, clear}` for OpenCode; a session resumed after OpenCode's service restarted gets the priors again,
  with a lead that says the hub is on since the user asked.
- **Which session calls.** OpenCode runs every session in one background service, so no process names a session.
  OpenCode sends the session id with every MCP call (`ai.opencode/sessionID`, code mode too), and the server goes by
  that alone for OpenCode (`serve.META_SESSION`, `META_ONLY`); the hub records no process for OpenCode sessions.
- **Settings.** `use_opencode` and `tools_opencode`, on the Hub page like the others.
- **Kit 0.5.0.** `places` knows OpenCode: its MCP entry (`opencode_server`), and what `session_context` returns
  for it.
- **Live check** (OpenCode 2.0.32, DeepSeek Flash, a scratch project and a scratch Hermes home, the hub's server run
  from the working tree): "use my Hermes hub" gave the priors (6,723 characters) and the model described the user's
  answer style from them; `hermes_recall` through OpenCode's code mode was answered for that session; in the same
  session, resumed by a new OpenCode process, "stop using my Hermes hub" turned it off, and the next `hermes_recall`
  was refused as off-session. `opencode run` needs its stdin closed (`< /dev/null`) when nothing is piped in, or it
  waits.
- **Installed and set up (Dec 5, at the user's word):** backup `hermes-hub-20261205T051851Z`, gateway restarted,
  `hermes hub setup opencode --mode ask` (one file written), `opencode service restart`. A live session through the
  real service (DeepSeek Flash): "use my Hermes hub" gave the priors (6,723 characters; their recall timed out at 4 s)
  and the model described the user's style from them; `hermes_recall` returned 38 memories in 2.8 s.

## 0.7.1 (2026-12-04): the tools you can switch on, as a table

- **The Hub page lists every Hermes tool the hub can serve**, as the user asked: one row per toolset or tool with its
  one line of description, and a dropdown (Off, On) per harness. A toolset's row switches all its tools, whose rows
  then say "On (toolset)"; connected accounts are one row (read only). It replaces the per-harness checkboxes, so
  tools are picked in one place; each harness's row links to it ("Hermes tools: N on").
- **Refresh list** asks the gateway to list its tools afresh (`/hub json refresh`), and the table says when it last
  listed them. Outside the gateway it says it shows the last list.

## 0.7.0 (2026-12-04): Off, When I ask or Always per harness, and the Hub page (HB3, slice 4)

- **One choice per harness** (the user's design, Dec 4): `off`, `ask` (the default) or `always`, set with
  `hermes hub use <harness> off|ask|always` or under Settings → Plugins → hermes-hub (a dropdown per harness:
  `use_codex_cli`, `use_claude_code`, `use_antigravity`). It applies at once: no setup, no restart, and no new Codex
  trust.
- **Off** gives nothing from either hook, and the harness's `hermes` server answers that the hub is off there. The
  server stays listed in the harness, so switching back is instant (the user's choice).
- **Always** gives the priors to every new, cleared and compacted session, with a block that names the `hermes`
  tools, and the session counts as on from its start.
- **"stop using my Hermes hub"** (or "don't use", "turn off", "without my Hermes hub") turns the hub off for the
  rest of a session, under ask and always, until the user asks for it again.
- **Hooks with no mode.** Setup now installs both hooks (prompt, and session start on startup, clear and compact)
  and records `hooks: 2` in `setup.json`; each run reads the choice from `plugin-data/hermes-hub/use.json`. The
  gateway copies the settings there every 3 seconds; `hermes hub use` writes both. A harness set up by 0.6.0 or
  earlier needs `hermes hub setup <harness>` once more for every choice to apply, and `hermes hub` says so; until
  then its old hooks still follow Off and When I ask.
- `setup --mode` sets the choice (and the setting); `hermes hub` shows each harness's choice. The setup check runs
  the hook with `--check`, whatever the choice.
- **The Hub page** in the desktop app (Settings → Hermes hub, `desktop/plugin.js`): each harness with the
  segmented control Off · When I ask · Always, which writes `use_<harness>` at once; "Hermes tools: N on" opens the
  harness's tool switches (toolsets, single tools, connected accounts); the master switch (`serving`) pauses every
  harness without changing their choices; what a session gets (sizes, never the text); the last 8 calls. Warnings
  name the terminal command when a harness's hooks predate 0.7.0, when no Codex hook has run since setup, or when
  the hub's entry is missing. Setup and undo stay in the terminal, and the page says which command.
- **`/hub` and `/hub json`**, a slash command: the page reads `/hub json` through the app's `slash.exec`, as
  routing's page reads `/routing json`; `/hub` gives each harness's choice in a few lines.
- The installer backs up and refreshes the desktop app's copy of the page, and its rollback now replaces folders.

## 0.6.0 (2026-12-04): hand work to routing from a session (HB3, slice 3)

- **`hermes_routing` `handoff`** proposes work for routing (agent-routing 1.26.0): the instruction, with the
  session's harness and folder. Routing only records it. You see it once on your next Hermes turn and in
  `/routing handoff`, and you start it by typing `/routing handoff <id>` in a Hermes chat, which runs it as
  `/routing start` would, with no second approval (your choice, Dec 4). The session is told the command to give you.
- **`withdraw`** takes back a proposal that has not started. `status` lists pending handoffs.
- With an older routing, `handoff` says that it needs 1.26.0.

## 0.5.0 (2026-12-04): your routed work in your sessions (HB3, slice 3, first part)

- **`hermes_routing`**, the third tool of the `hermes` MCP server, while agent-routing is installed in Hermes:
  - `status` (the default): the workflows still running and the five that ended last. Each step shows its role,
    route (provider, model, effort), Kanban status, times and a short summary. With `workflow_id`, one workflow in
    full.
  - `updates`: what changed since this session last looked: new workflows, a workflow's state, a step's status, with
    the summary of each step that finished.
- **Only through routing's own tool.** The hub asks `routing_workflow` for `status` through Hermes's dispatch, and
  nothing else (decision 61); it never imports routing. Without routing the tool says so, and the rest of the hub
  works as before.
- **Not yet:** steering routed steps (it needs routing's authority). The handoff came in 0.6.0.

## 0.4.0 (2026-12-04): the Hermes tools you switch on, per harness (HB3, slice 2)

- **`hermes_tool`**, the second tool of the `hermes` MCP server. With no arguments it lists the Hermes tools
  switched on for the harness; with a name and `describe` it gives that tool's description and arguments; with a
  name and arguments Hermes runs it. Schemas come on demand, so a session lists two tools, not thirty.
- **Switches per harness**, all empty at first: `hermes hub tools <harness> on|off <name> ...`, or Settings →
  Plugins → hermes-hub. A name is a tool, a toolset or `connections` (connected accounts, read only). They are read
  on each call, so no restart is needed.
- **Only what the kit's rules allow.** The gateway lists the tools it can serve in `serve/catalogue.json`, and
  `hermes hub tools` shows them. Shell, files, code, subagents, memory writes, skills, scheduled jobs, the browser,
  desktop control and anything that sends are never served, even if switched on.
- **No approvals.** Hermes runs each call through its own dispatch and hooks. A call that asks for approval gets
  Hermes's own refusal (nobody can answer in a hub thread), and the hub says so plainly. A probe with Hermes's
  approval code refused in 0.3 s with the gateway's ask flag, and at once without it.
- **Records.** A `hermes_tool` call's line names the action and the tool, never its arguments or answer.
- **The activation text** now names both tools.
- **`harness_kit` 0.4.2.** A memory server's MCP tools whose name says they change memory (Hindsight's
  `create/update/refresh_mental_model`) are never served, like `memory`.

## 0.3.0 (2026-12-04): the hub's tools, for the sessions you turned on (HB3, slice 1)

- **The `hermes` MCP server in each harness.** Setup adds it next to the hooks:
  - Claude Code and Antigravity: the hub's plugin carries it.
  - Codex CLI: a marked block in `config.toml`, which undo takes out.

  It is `bin/hermes-tools`, the kit's proxy, reading its spec from a stable path under
  `plugin-data/hermes-hub/serve/<harness>/`.
- **The server in the gateway** (`hub/serve.py`, `hub/runtime.py`). It starts when the plugin loads in the gateway
  (never in the CLI or a Kanban worker) and stops on unload. Each harness has one server and its own token.
- **The first tool, `hermes_recall`:** a Hindsight search for a question. It is read only and runs no model.
- **On request.** A call is answered only for a session the user turned on:
  - The server reads the caller's pid from the socket, finds the harness process it runs under, and looks that up
    among the sessions that are on. The prompt hook now records that process.
  - Antigravity's conversation id counts too.
  - Always mode turns every new session on.
- **Never holds the gateway.** Calls run on their own threads, at most 4 at once. A call past that is refused at
  once, and nothing runs on the gateway's event loop.
- **Off switch.** `serving`, in Settings → Plugins or `hermes plugins config hermes-hub`. It is read on each call.
- **Records.** Each call leaves one line: tool, ok, seconds and size, never arguments or results. `hermes hub` shows
  whether the gateway serves the tools, and each harness's last call.
- **Setup fixes.**
  - A file that a newer hub changes gets its own backup before the change.
  - Backups never share a folder.
- **`harness_kit` 0.4.0.** The proxy outlives a server restart: it reads the spec again and retries once. It
  forwards `_meta`, and a missing spec gives it no tools rather than a failed server.

## 0.2.0 (2026-12-04): Hermes only when you ask for it

- **Ask mode, the new default** (`hermes hub setup <harness> --mode ask|always`). Nothing reaches a session until a
  prompt asks for the hub: "use my Hermes hub", or with, via, through, ask, consult, check or activate it. "My" is
  required, so talk about the hub as a project does not count.
  - The first ask in a session gives the priors, recalled for that prompt, and turns the hub on for the rest of the
    session (`sessions.json`, the newest 300 for 30 days).
  - A later ask in the same session gives a recall for the new prompt only.
  - A session the hub is on in gets the priors again after its context is compacted (Codex CLI and Claude Code).
- **The hooks.**
  - Codex CLI and Claude Code: `UserPromptSubmit`, plus `SessionStart` with the matcher `compact`.
  - Antigravity: `PreInvocation`, acting on the first model call of a turn (`invocationNum` 0).
  - **Always mode** keeps 0.1.0's session-start hook.
  - Setup run again keeps the recorded mode.
- **Cheap on every prompt.** `bin/hermes-priors` drops prompts that do not mention "my hermes" before Python starts.
  Antigravity always gets a JSON object back, and its hook command prints `{}` should the script be gone.
- **`hermes hub`** shows each harness's mode and its last ask.
- **`harness_kit` 0.3.1:** `places.session_context` takes the hook event, and `places.PROMPT_EVENTS` names each
  harness's prompt hook. Routing still pins 0.3.0, which it can keep until it next syncs.

## 0.1.0 (2026-12-04): Hermes priors in your own coding sessions (HB2)

- **`hermes-priors`**, the session-start hook. It gives a new Codex CLI, Claude Code or Antigravity session the
  Hermes priors, read only:
  - SOUL.md's working style, as a preference;
  - USER.md and MEMORY.md, as Hermes has them switched on;
  - a Hindsight recall for the repository, and for Antigravity the first prompt. Recall runs no model, and is left
    out after 4 s.

  It needs no running Hermes and uses only the standard library, on any python3 from 3.9. It never holds up or fails
  a session. It skips resumed sessions and agent-routing's routed steps (`HERMES_ROUTED_STEP`). It logs sizes, never
  text.
- **`hermes hub setup <harness>`, `--dry-run`, and `hermes hub undo <harness>`**, with backups.
  - **Codex CLI:** a `SessionStart` group in `hooks.json`. The user trusts it once with `/hooks`.
  - **Claude Code:** the `hermes-hub` plugin from a local marketplace, through `claude plugin`.
  - **Antigravity:** the `hermes-hub` plugin through `agy plugin install`.
  - **Undo** returns the files to their backups byte for byte, keeping changes made since.
- **`hermes hub` and `hermes hub priors`:**
  - status per harness, and the last session start;
  - a check that the hook runs;
  - a preview of the block, with its size.
- **`harness_kit` 0.3.0**, now the master copy shared with agent-routing:
  - a reader for Hermes's config that works without PyYAML;
  - session focus and a size limit for the priors;
  - each harness's session-start output shape;
  - the routed-step marker;
  - `redact`, moved in from routing.
