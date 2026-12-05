# hermes-hub

Hermes in your own coding sessions. With the hub set up, a Codex CLI, Claude Code, Antigravity or OpenCode session
gets your
**Hermes priors** as you choose for that harness: **Off**, **When I ask** (the default: say **"use my Hermes hub"** in
a prompt) or **Always** (every new session). The priors are the working style
from `SOUL.md`, your Hermes memory files (`USER.md`, `MEMORY.md`, as far as Hermes has them switched on) and a short
Hindsight recall for the repository you work in and your prompt. They are read only.

Once you have turned the hub on in a session, the session also has the hub's MCP server, `hermes`, with three tools:

- `hermes_recall`: a search of your Hermes memory for any question.
- `hermes_tool`: lists, describes and runs the Hermes tools you switched on for that harness, such as image
  generation, vision, speech, video, the MCP servers you added to Hermes, or your connected accounts, read only.
  None are on at first.
- `hermes_routing`: with [agent-routing](https://github.com/Jenseits-von-Wissenschaft/hermes-routing) installed,
  your routed work: the running workflows with each step's model, state and summary, and what changed since the
  session last looked. A session can also propose work for routing (a handoff). Only you start it, by typing
  `/routing handoff <id>` in a Hermes chat, which runs it as `/routing start` would.
  With agent-routing 1.27.0, a session can also steer a routed step. A note reaches the step's agent at once,
  marked as written by the session's agent, not by you. A stop or a restart with a note is only a proposal: it
  happens when you type `/routing steer <id>` in a Hermes chat, and expires after 24 hours.

The Hermes gateway serves all three, and refuses calls from sessions you have not turned on.

**The Hub page** in the desktop app (Settings → Hermes hub) shows each harness with one choice, **Off · When I ask ·
Always**, which applies at once, the master switch, a table of every Hermes tool the hub can serve with a dropdown per
harness (Refresh list asks the gateway again), what a session gets, and the recent calls. It reads the hub through `/hub json` in a chat, so it needs one open; `/hub` alone says the same
in a few lines. Setting a harness up and taking the hub out stay in the terminal (`hermes hub setup` / `undo`), since
both change the harness's own files.

## How it works

Each harness runs a hook: `bin/hermes-priors`, a standard-library script. Hermes does not need to be running.

### Off, When I ask, Always

Each harness has one choice, and it applies at once, with no setup and no restart:

| Choice | What a session gets |
| --- | --- |
| **Off** (`off`) | Nothing. The `hermes` server stays listed in the harness and answers that the hub is off there, so switching back is instant |
| **When I ask** (`ask`, the default) | Nothing, until a prompt asks for the hub: "use my Hermes hub" (also with, via, through, ask, consult, check or activate **my** Hermes hub). The priors, recalled for that prompt, then come with it, and the hub stays on for the rest of that session. Asked again later in the session, it adds a recall for the new prompt. After the context is cleared or compacted, that session gets the priors again |
| **Always** (`always`) | Every new, cleared and compacted session starts with the priors and counts as on |

```bash
hermes hub use                        # each harness's choice
hermes hub use claude-code always     # or off, or ask
```

The same choice is on the Hub page, and as a dropdown under Settings → Hermes hub → Agent settings ("Claude Code
uses the hub"). Under When I ask and Always,
**"stop using my Hermes hub"** (or "don't use", "turn off", "without my Hermes hub") turns the hub off for the rest of
that session, until you ask for it again.

Setup installs two hooks per harness, with no mode in their commands; each run reads the choice:

| Harness | Prompt hook | Session-start hook |
| --- | --- | --- |
| Codex CLI | `UserPromptSubmit` | `SessionStart` (`startup`, `clear`, `compact`) |
| Claude Code | `UserPromptSubmit` | `SessionStart` (`startup`, `clear`, `compact`) |
| Antigravity | `PreInvocation`, on the first model call of a turn | `SessionStart` |
| OpenCode | The hub's plugin, on the first model call of a turn whose prompt says "my hermes" | The same plugin, the first time it sees a session |

The prompt hook runs on every prompt, so a prompt without "my hermes" in it ends in the shell script before Python
starts. The hooks read the choice from `~/.hermes/plugin-data/hermes-hub/use.json`, which the gateway copies from
the settings every few seconds (`hermes hub use` writes both). The sessions the hub is on in are listed in
`sessions.json` beside it. A harness set up by hub 0.6.0 or earlier has one hook with its mode in the command: run
`hermes hub setup <harness>` once more for every choice to apply (`hermes hub` says so).

### Details

- **What the hook reads.** It reads your Hermes home and asks your local Hindsight server for memories about this
  repository. Recall runs no model, and is left out after 4 seconds.
- **What it prints.** It prints the block in the form the harness reads:
  - Codex CLI and Claude Code: `additionalContext`
  - Antigravity: a system message
  - OpenCode: text the hub's plugin adds to the session's system prompt. OpenCode keeps that text out of the
    transcript, so the plugin adds it to every model call of the session, and a session resumed after OpenCode's
    service restarted gets it again
- **When it gives nothing.** On resumed sessions, whose transcript already has the priors (not in OpenCode); under Off; and under
  When I ask, on any prompt that does not ask for the hub.
- **Routed steps.** It gives nothing to steps that agent-routing runs (`HERMES_ROUTED_STEP`), because those carry
  their own priors.
- **OpenCode's subagents.** OpenCode gives a subagent a session of its own, and names that session in each tool
  call. Under When I ask the hub is therefore not on in a subagent's session, and its `hermes` calls are refused;
  under Always it is on there too.
- **It never holds up a session.** Whatever goes wrong, the hook exits 0, at worst with nothing printed.
- **Log.** Each run that gives something leaves one line in `~/.hermes/plugin-data/hermes-hub/priors.jsonl`: the
  time, the harness, the size and the recall count. The text is never logged, and prompts that do not ask for the
  hub leave nothing.

The block holds about 8,000 characters, or 2,000 tokens. It goes to the model provider of the harness you use, as
anything in your prompt does. Secret-looking text is masked first.

## Install

```bash
python3 scripts/install.py            # the plan
python3 scripts/install.py --apply    # backs up, copies to ~/.hermes/plugins/hermes-hub, enables it
hermes hub                            # status, the priors' size, each harness
hermes hub priors                     # the block a session here would get
```

## Set up a harness

```bash
hermes hub setup codex --dry-run      # what it would change
hermes hub setup codex                # backs up, then writes the hooks (When I ask)
hermes hub setup codex --mode always  # starts with Always instead
hermes hub undo codex                 # back to before
```

| Harness | What setup writes | Before it works |
| --- | --- | --- |
| Codex CLI | Hook groups in `~/.codex/hooks.json` (`$CODEX_HOME`), and the MCP server `hermes` in a marked block of `config.toml` | Trust the hooks once in Codex: `/hooks`. Codex runs no new or changed hook before you trust it. A change of choice changes no hook, so it needs no new trust |
| Claude Code | The plugin `hermes-hub` (hooks and the MCP server `hermes`), from a local marketplace in the hub's data folder. It is installed with `claude plugin marketplace add` and `claude plugin install … --scope user`. `~/.claude/settings.json` gets only Claude Code's own records | Nothing: it works from the next session. This includes the Claude app's Code tab |
| Antigravity | The plugin `hermes-hub` (two hooks and the MCP server `hermes`), installed with `agy plugin install` into `~/.gemini/config/plugins` | Nothing: it works from the next conversation, in the CLI and in the Antigravity app, which shares that folder |
| OpenCode | One file, the plugin `~/.config/opencode/plugins/hermes-hub.js`, which OpenCode loads by itself. It adds the MCP server `hermes` through OpenCode's plugin API, so no OpenCode config file changes; undo deletes the file | `opencode service restart` once: OpenCode runs its sessions in a background service, which loads plugins when it starts (the restart ends the sessions running in it) |

**The tools.** The Hermes gateway serves `hermes_recall`, `hermes_tool` and `hermes_routing` to the `hermes` MCP
server, for the sessions you turned the hub on in. Turn serving off with the `serving` switch under Settings → Plugins →
hermes-hub, or with `hermes plugins config hermes-hub`. Each call leaves one line in
`~/.hermes/plugin-data/hermes-hub/serve/<harness>/calls.jsonl` (for `hermes_tool`, the tool it named, never the
arguments or the answer), and `hermes hub` shows the latest.

**Which Hermes tools a harness gets.** None at first. Switch them on per harness:

```bash
hermes hub tools
```

```bash
hermes hub tools claude-code on vision mcp-obsidian
```

```bash
hermes hub tools claude-code off mcp-obsidian
```

The first lists what the gateway can serve and what each harness has. A name is a tool (`vision_analyze`), a whole
toolset (`web`, `mcp-obsidian`) or `connections`, your connected accounts, read only. The same lists are under
Settings → Plugins → hermes-hub (`tools_codex_cli`, `tools_claude_code`, `tools_antigravity`, `tools_opencode`), and a change counts
from the next call. Never served, whatever the lists say: Hermes's shell, files and code tools, subagents, memory
writes, skills, scheduled jobs, the browser and desktop control, and anything that sends. Hermes runs each call with
its own hooks and rules, and grants no approval: a tool that asks for one is refused, since nobody is there to
answer.

**Backups.** Before its first change, setup copies every file that it, or the harness's own commands, may change to
`~/.hermes/backups/hermes-hub-<harness>-<time>/`.

**Undo.** Undo runs the harness's own uninstall, then goes through the files one by one:

- A file setup created is removed.
- A file that is unchanged apart from the hub's entry is restored from its backup, byte for byte.
- A file you changed since setup keeps your changes, minus the hub's entry.

Run undo for each harness before you remove the hub, since the hooks need its script.

## Development

```bash
scripts/check.sh                                                     # tests, plugin doctor, validate
~/.hermes/hermes-agent/venv/bin/python scripts/live/setup_check.py   # real claude/agy in scratch homes, no model call
```

`plugin/hermes-hub/hub/harness_kit` is the **master copy** of the harness code that the hub shares with
agent-routing. Routing carries a pinned copy. To change the kit:

1. Change it here and commit.
2. Run `scripts/sync-kit.py` in routing, which copies the kit and writes `harness_kit.pin.json`.

Routing's tests fail when its copy drifts from the pin. Neither plugin imports the other.
