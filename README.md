# hermes-hub

Hermes in your own coding sessions. Codex CLI, Claude Code, Antigravity and OpenCode get your Hermes working style,
memory and tools when you ask for them, and can see and steer the work your Hermes runs. Each harness has a reversible
setup. See **Efforts** below for the local provider compatibility change in 0.15.3.

Version 0.15.3 · Hermes 0.23.0 or later · macOS or Linux

## 1. What it achieves

### The problems

- **Every coding session starts as a stranger.** Hermes knows how you like to work, what you decided last week and
  what each repository is about. A Claude Code or Codex session knows none of it, so you explain it again, or it
  guesses.
- **Your Hermes tools stop at Hermes.** Image generation, vision, speech, the MCP servers you added to Hermes and
  your connected accounts are set up once, in Hermes. A coding session can't reach any of them without its own setup,
  keys and config.
- **Hermes's work is out of sight.** With [agent-routing](https://github.com/Jenseits-von-Wissenschaft/hermes-routing),
  Hermes runs multi-agent work in the background. From a coding session you can't see it, pass work to it, or correct
  a step that is going the wrong way.
- **Setting this up by hand is fragile.** Every harness has its own hooks, plugin format and MCP config. Wiring each
  one yourself means editing its files, and taking it out again means remembering what you changed.

### How the hub solves them

- **Your priors, when you ask.** Say **"use my Hermes hub"** in a session and it gets your working style
  (`SOUL.md`), your Hermes memory (`USER.md`, `MEMORY.md`) and a short recall of what Hermes remembers about this
  repository and your prompt. Read only, about 2,000 tokens, secret-looking text masked. Choose per harness: Off,
  When I ask (the default) or Always.
- **Hermes tools per harness.** The session gets the hub's `hermes` MCP server: a search of your Hermes memory,
  and the Hermes tools you switch on for that harness, run by Hermes with its own rules. None are on at first; shell,
  files, code, memory writes and anything that sends are never served.
- **Your routed work, from the session.** The session sees each routed workflow, its steps, their models and states,
  and what changed since it last looked. It can propose work for routing, send a note to a routed step, or propose
  stopping or restarting one. Only you start or stop anything, by typing a command in Hermes.
- **A coding harness as the model of a Hermes chat (0.12.0; every harness from 0.13.0).** Pick "Opus 5.5 in Claude
  Code", "GPT 6.2 Sol in Codex CLI", "Gemini 4 Neon in Antigravity", "DeepSeek Flash in DeepSeek Harness" or one of
  your OpenCode models under **Hermes hub** in Hermes's model menu and talk as with any model: the harness does the
  work in the chat's folder, with Hermes's system prompt, your Hindsight recall, and Hermes's own tools (memory,
  skills, session search, your plugins' tools) as real tool calls in the chat. Its session is kept and continued on
  your next message; your stop stops it. Before it pushes, publishes, uses sudo, installs system-wide, changes an
  account or config, or writes outside the chat's folder, Hermes asks you in the chat, as for its own tools; you
  set each of those to ask, allow or refuse.
- **Coding harnesses for routed work (0.14.0).** With agent-routing 1.40.0 or later, any of these models except
  OpenCode's can also run a step of a routed job: pick it for a tier in routing's settings or name it in your
  instruction. The step runs under routing's rules, not your chat settings.
- **One command per harness, and one to undo it.** `hermes hub setup <harness>` backs up and writes what that harness
  needs; `hermes hub undo <harness>` restores it, keeping any change you made since.

## 2. How to use it

### 2.1 Install

You need Hermes 0.23.0 or later. The priors work without the gateway; the `hermes` tools need it running (best as a
background service, `hermes gateway install`). For recall, Hermes's Hindsight memory server; for `hermes_routing`,
agent-routing 1.27.0 or later (1.40.0 for steps in coding harnesses).

```bash
git clone https://github.com/Jenseits-von-Wissenschaft/hermes-hub.git
cd hermes-hub
scripts/install.sh                    # checks, shows the plan, asks, installs, then offers each harness it finds
```

`scripts/install.sh` checks Python and your Hermes version, shows the plan and installs only when you say yes
(backed up in `~/.hermes/backups/`). It offers the gateway restart, which starts the hub's servers, then for each
coding harness it finds on this machine shows what `hermes hub setup` would change and asks before doing it
(`--mode always` starts them on Always, `--no-harnesses` sets up none). It ends with `hermes hub`.
`scripts/install.sh --rollback <backup folder>` undoes the install. The same steps by hand:
`python3 scripts/install.py` (the plan), `python3 scripts/install.py --apply`, `hermes gateway restart`.

To set up a harness later, or by hand:

```bash
hermes hub setup claude-code --dry-run   # what it would change
hermes hub setup claude-code             # backs up, then writes the hooks and the hermes server (When I ask)
hermes hub setup codex --mode always     # starts with Always instead
```

| Harness | What setup writes | Before it works |
| --- | --- | --- |
| Claude Code | The plugin `hermes-hub` (hooks and the `hermes` server) from a local marketplace, with `claude plugin install … --scope user` | Nothing: from the next session, also in the Claude app's Code tab |
| Codex CLI | Hook groups in `~/.codex/hooks.json` and a marked `hermes` block in `config.toml` | Trust the hooks once in Codex: `/hooks` |
| Antigravity | The plugin `hermes-hub`, with `agy plugin install` | Nothing: from the next conversation, CLI and app |
| OpenCode | One file, `~/.config/opencode/plugins/hermes-hub.js`; no config file changes | `opencode service restart` once |

To take it out: `hermes hub undo <harness>` for each harness, then remove the plugin.

### 2.2 Everyday use

**Bring Hermes into a session.** Under When I ask, write it in a prompt:

```
use my Hermes hub: what did we decide about the cache layer in this repo?
```

The priors come with that prompt and the hub stays on for the session. "with", "via", "ask", "consult", "check"
also work, as long as it says **my** Hermes hub. **"stop using my Hermes hub"** turns it off for the rest of the
session.

**Talk to a harness model in Hermes.** In the desktop, a terminal chat or a gateway chat, pick a model under
**Hermes hub** (for example `Opus-5.5-in-Claude-Code`), or `hermes chat --provider hermes-hub -m
GPT-6.2-Sol-in-Codex-CLI`. The harness works in the chat's project folder (else a folder of its own) and stops
whatever it leaves running 30 seconds after its reply. The menu lists every model Claude Code, Codex CLI,
Antigravity and DeepSeek Harness offer; for OpenCode, which lists hundreds, it lists the models you picked in
OpenCode itself (its favourites and recent ones, and your config's model) plus the setting `models_opencode`. Any
other model a harness has can be typed with hyphens: `Kimi-K3-in-OpenCode`, `deepseek/deepseek-flash-in-OpenCode`.
ChatGPT and Claude models are never run through OpenRouter.

**Efforts.** Each model takes the reasoning efforts its harness itself offers, read from the harness: Codex CLI's model
cache, Claude Code's `--help`, Antigravity's model list, DeepSeek Harness's config schema, OpenCode's variants.
For **GPT 6.3 Astra in Codex CLI**, choose **Ultra** or **Persistent** on the same model under **Hermes hub**.
In a chat, use `/reasoning ultra` or `/reasoning persistent`. Only models that list a level in the Codex catalog
offer it. The old `GPT-6.3-Astra-Persistent-in-Codex-CLI` ID still works for existing chats. On older Hermes
versions, a level Hermes cannot name gets a separate fixed-effort entry.

Hub uses Hermes's documented `ProviderProfile.supported_reasoning_efforts` and `setup_reasoning_efforts` hooks.
Each profile keeps its own in-memory copy of the levels. Listing or refreshing models updates that copy.

Hermes 1.1.1 skips the provider hooks in three places. [The local compatibility module](plugin/hermes-hub-models/effort_compat.py)
supplements the Desktop picker, Persistent selection and the chat transport for Hub's Codex CLI routes. It asks
Hermes first. A release number never disables these fallbacks. If a helper disappears or changes incompatibly,
the other two continue working. A missing effort or a request that sends Max again is a reason to run
`tests/test_efforts.py` against the updated environment.

The provider remains for local use. Hermes's plugin catalog rejects the three runtime overrides. Each can be
removed when the corresponding Hermes code reads the provider hook directly.

**What a harness model may do without asking.** Each of these is `ask` (the default), `allow` or `refuse`:
writing outside the chat's folder (`outside`), pushing (`push`), publishing (`publish`: pull requests, issues,
releases, packages), `sudo`, system-wide installs (`install`) and account or config changes (`config`). `ask` is
Hermes's own approval prompt in the chat, with once, this session, always or deny; a chat on `/yolo` or with
approvals off is not asked, as for Hermes's tools. Every shell command a harness model runs also passes Hermes's own
command check (your approval mode, allowlist and deny rules), as Hermes's terminal does. Set them in Settings →
Plugins → hermes-hub, or:

```bash
hermes hub guard                  # each category
hermes hub guard push allow       # or ask, or refuse
```

**Code blocks.** A chat on a harness model lays its replies out for Hermes: Markdown, with each command or script in its
own block. Hermes tells a chat you started in a terminal to write plain text, and keeps saying so when you open it in the
desktop app; the hub corrects that for its models. For models outside a harness, set Hermes's own line once (it counts
for new chats, and for a chat under way after Hermes compresses it):

```yaml
# ~/.hermes/config.yaml
platform_hints:
  cli:
    replace: >-
      You are in a Hermes chat that was started in a terminal and is also read in the Hermes desktop app, which renders
      full Markdown (the terminal strips it). Write Markdown. Put every command, script, code, config or log in its own
      fenced code block that names its language, with nothing else inside, and paths and identifiers in backticks; text
      between two dollar signs outside code is drawn as a formula. There is no attachment channel: deliver a file by
      stating its absolute path.
```

**Choose per harness.** Off, When I ask or Always, applied at once, with no setup and no restart:

```bash
hermes hub use                        # each harness's choice
hermes hub use claude-code always     # or off, or ask
```

**Give a harness Hermes tools.**

```bash
hermes hub tools                                  # what the gateway can serve, and what each harness has
hermes hub tools claude-code on vision mcp-obsidian
hermes hub tools claude-code off mcp-obsidian
```

A name is a tool (`vision_analyze`), a toolset (`web`, `mcp-obsidian`) or `connections` (your connected accounts,
read only). A change counts from the next call.

**Work with routing from the session.** Once the hub is on, ask the session in your own words:

| You ask the session | What happens |
| --- | --- |
| "What is Hermes working on?" / "What changed?" | It reads your routed workflows, or the changes since it last looked |
| "Hand this research to Hermes" | It proposes a workflow; Hermes tells you on your next turn there. `/routing handoff <id>` in Hermes starts it |
| "Tell the audit step to skip the 2023 data" | The note reaches that step's agent at once, marked as from the session's agent, not from you |
| "Stop the audit step" / "Restart it with …" | A proposal; `/routing steer <id>` in Hermes does it. It expires after 24 hours |

**See it all.** The desktop app's **Hub page** (Settings → Hermes hub) shows each harness with its Off · When I ask ·
Always choice, the master switch, a table of every Hermes tool with a dropdown per harness, what a session gets and
the recent calls. It reads the hub through a chat, so it needs one open. In a chat, `/hub` says the same in a few
lines. `hermes hub priors` prints the block a session in the current folder would get.

**Commands**

```
hermes hub                                 status: serving, each harness, its choice, the latest calls
hermes hub priors                          the block a session here would get
hermes hub setup <harness> [--dry-run] [--mode ask|always]
hermes hub undo <harness>
hermes hub use [<harness> off|ask|always]
hermes hub tools [<harness> on|off <names>]
hermes hub saved                           the sessions saved to Hermes's memory
hermes hub forget <session>                delete one, and save nothing more of it
/hub                                       in a Hermes chat: the same status (/hub json for the Hub page)
```

Harness names: `codex-cli` (or `codex`), `claude-code` (or `claude`), `antigravity` (or `agy`), `opencode`.

## 3. Technical specifications

### Parts

| Part | What it is |
| --- | --- |
| `bin/hermes-priors` | The hook each harness runs. Standard-library Python behind a shell guard: a prompt without "my hermes" ends in the shell. No Hermes process needed |
| `bin/hermes-tools` | The `hermes` MCP server each harness starts: a stdio proxy (`harness_kit/proxy.py`) to the hub's server for that harness |
| Servers in the gateway | One per harness, on a Unix socket in a private `/tmp/hub-*` folder, each with its own token; the spec (`hermes-tools.json`) names both, and running proxies reread it after a restart |
| CLI `hermes hub` | Status, priors, setup, undo, use, tools |
| Command `/hub` | Status for a chat and, as `/hub json`, for the desktop Hub page |
| Desktop plugin | The Hub page |
| Provider "Hermes hub" | `plugins/model-providers/hermes-hub-models`: harness models in Hermes's model menu; `hub/models.py` runs each chat's turn in the harness, one runner per harness in `hub/runners/` (HB7, HB8) |
| `harness_kit` | The harness code shared with agent-routing; the master copy is here, routing pins a copy |

### Hooks per harness

| Harness | Prompt hook | Session-start hook |
| --- | --- | --- |
| Codex CLI | `UserPromptSubmit` | `SessionStart` (`startup`, `clear`, `compact`) |
| Claude Code | `UserPromptSubmit` | `SessionStart` (`startup`, `clear`, `compact`) |
| Antigravity | `PreInvocation`, on the first model call of a turn | `SessionStart` |
| OpenCode | The hub's plugin, on the first model call of a turn whose prompt says "my hermes" | The same plugin, the first time it sees a session |

The hooks have no mode in their commands; each run reads the harness's choice from `use.json`, which the gateway
copies from the plugin settings every 3 seconds. Under Always, new, cleared and compacted sessions start with the
priors. Resumed sessions get nothing (their transcript has the priors already), except in OpenCode, which keeps the
block out of the transcript and adds it to every model call. Steps that agent-routing runs (`HERMES_ROUTED_STEP`)
get nothing, since they carry their own priors.

### The priors

- `SOUL.md`, `USER.md` and `MEMORY.md` from your Hermes home, as far as Hermes has them switched on, and a recall
  from your local Hindsight server for the repository and the prompt. Recall runs no model and is left out after 4
  seconds.
- About 8,000 characters (2,000 tokens), in the form each harness reads: `additionalContext` for Codex CLI and
  Claude Code, a system message for Antigravity, system-prompt text for OpenCode. It goes to that harness's model
  provider, as anything in your prompt does; secret-looking text is masked first.
- The hook always exits 0; at worst it prints nothing.

### The `hermes` server

| Tool | What it does |
| --- | --- |
| `hermes_recall` | Searches your Hermes memory (Hindsight) for any question |
| `hermes_tool` | Lists, describes and runs the Hermes tools switched on for this harness (settings `tools_<harness>`) |
| `hermes_routing` | `status`, `updates`, `handoff`, `note`, `stop`, `restart`, `withdraw`, all through agent-routing's own `routing_workflow`, which decides and records each |
| `hermes_save` | When you ask: one fact kept in Hindsight (default), `MEMORY.md` or `USER.md` (Hermes's memory tool, with its limits and scan) |

- **Gate.** A call is answered only for a session the hub is on in: the server maps the caller's process (the
  socket's peer pid) to the harness session that asked for the hub (`sessions.json`); OpenCode names the session in
  each call. Otherwise, and under Off, it says why and refuses.
- **Limits.** At most 4 calls run at once across all harnesses; another gets "busy" at once. Hermes runs each tool
  with its own hooks and rules, non-interactive, so a tool that needs an approval is refused.
- **Never served,** whatever the lists say: Hermes's shell, files and code tools, subagents, memory writes (other
  than `hermes_save`, when you ask), skills, scheduled jobs, the browser and desktop control, and anything that
  sends.

### Write-back (0.10.0)

- **What.** Each session the hub is on in becomes one document in your Hindsight bank: your messages and the agent's
  replies, no tool calls, tool output or thinking, secrets masked, each message clipped at 4,000 characters. Tagged
  `source:harness`, `harness:<name>`, `repo:<folder>`, `session:<key>`.
- **How.** Session-end hooks give 1–3 s (Claude Code, Codex CLI) or do not exist (Antigravity, OpenCode), so the
  gateway sweeps instead: every 5 minutes it reads each recorded session's transcript (Claude Code's
  `~/.claude/projects/…/<session>.jsonl`, Codex CLI's rollout, compressed or not, Antigravity's `transcript.jsonl`,
  OpenCode's `opencode.db`) and appends what is new since its cursor (`update_mode: append`).
- **Never.** Sessions recorded before write-back first ran, sessions turned off, harnesses on Off or not in
  `writeback_harnesses`, folders in `writeback_skip`, routing's own folders.
- **Forget.** The Hub page's Forget, `hermes hub forget <session>` or `/hub forget <session>` deletes the document and
  saves nothing more of that session.
- **The gateway only.** The servers start in the process that holds Hermes's live gateway runner and is the one
  `gateway.pid` names, never in a Kanban worker, the CLI or another process that loads plugins. Whatever goes wrong
  there is logged and never stops the gateway.
- **Off switch.** The `serving` setting (Settings → Plugins → hermes-hub, or `hermes plugins config hermes-hub`)
  refuses every call at once; the priors hook is not affected.

### Data

Under `~/.hermes/plugin-data/hermes-hub/`:

| File | What it holds |
| --- | --- |
| `use.json` | Each harness's choice, for the hooks |
| `sessions.json` | The sessions the hub is on in |
| `priors.jsonl` | One line per priors block given: time, harness, size, recall count; never the text |
| `serve/<harness>/calls.jsonl` | One line per call (the last 500): the tool, and for `hermes_tool` the Hermes tool it named; never arguments or answers |
| `serve/status.json` | Which gateway process serves, since when, and for which harnesses |
| `writeback.json` | Since when sessions are saved, and per session how many messages were sent, when, and the last problem; never the text |

### Setup and undo

- **Backups.** Before its first change, setup copies every file it, or the harness's own commands, may change to
  `~/.hermes/backups/hermes-hub-<harness>-<time>/`.
- **Undo** runs the harness's own uninstall, then goes file by file: a file setup created is removed; a file unchanged
  apart from the hub's entry is restored byte for byte; a file you changed since keeps your changes, minus the hub's
  entry.
- A harness set up by hub 0.6.0 or earlier has hooks with a mode in their command: run `hermes hub setup <harness>`
  once more for the choices to apply (`hermes hub` says so).

### Settings

`plugins.entries.hermes-hub` in `config.yaml`, or Settings → Plugins → hermes-hub: `serving`; `use_codex_cli`,
`use_claude_code`, `use_antigravity`, `use_opencode` (`off`, `ask`, `always`); `tools_codex_cli`,
`tools_claude_code`, `tools_antigravity`, `tools_opencode` (lists of tools, toolsets or `connections`);
`writeback` (on by default), `writeback_harnesses` (all four by default), `writeback_skip` (folders);
`guard_outside`, `guard_push`, `guard_publish`, `guard_sudo`, `guard_install`, `guard_config` (`ask`, `allow`,
`refuse`: what harness models may do without asking); `models_opencode` (more OpenCode models in the menu).

### Network

Every harness goes through the proxy your system uses (System Settings → Network, or what an app such as Clash Verge
sets there), as of 0.15.1. The gateway runs without proxy variables and most harnesses read only those, so without
this they connected directly: on a network where chatgpt.com resolves to another site, Codex CLI got that site's
certificate. Proxy variables in Hermes's own environment are passed as they are; `localhost`, `127.0.0.1` and `::1`
never go through the proxy.

### Status and what's next

Codex CLI, Claude Code, Antigravity and OpenCode are supported, hub sessions are kept in Hermes's memory
(0.10.0, HB4), and Claude Code, Codex CLI, Antigravity, DeepSeek Harness and OpenCode are models of Hermes chats
(0.12.0 and 0.13.0, HB7–HB8) and run agent-routing's steps in harnesses (0.14.0, HB9). Kimi Code is set aside. See [docs/ROADMAP.md](docs/ROADMAP.md) and [CHANGELOG.md](CHANGELOG.md).

### Development

```
plugin/hermes-hub/   the installable plugin: hub/ (servers, CLI, setup, harness_kit), bin/, desktop/plugin.js
tests/               offline tests (172)
scripts/             install.py, check.sh, live/ (real claude and agy in scratch homes, no model call)
```

```bash
scripts/check.sh                                                     # tests, plugin doctor, validate
~/.hermes/hermes-agent/venv/bin/python scripts/live/setup_check.py   # setup, a second setup and undo in scratch homes
```

`hub/harness_kit` is the harness code; agent-routing keeps a copy of two of its files (`redact.py`, `rules.py`). To change
those, change them here and commit, then run `scripts/sync-kit.py` in routing, which copies them and writes `harness_kit.pin.json`. Routing's tests
fail when its copy drifts. Neither plugin imports the other.
