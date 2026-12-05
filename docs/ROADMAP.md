# hermes-hub roadmap

The hub is step 4 onward of "The settled plan" in agent-routing's
[docs/ROADMAP.md](https://github.com/Jenseits-von-Wissenschaft/hermes-routing/blob/main/docs/ROADMAP.md) ("Next: the
Hermes hub"). Rounds 8–10 settled it with the user on Dec 2–4, 2026. Its stages and decisions continue here.

## Status (2026-12-04)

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
| **HB3. The hub server** | The gateway serves `hermes` to the user's sessions: recall on demand, the chosen Hermes tools per harness (round 10, 68), and with routing installed its status, updates, handoff and steering of routed steps. A settings page ("Hub") and `hermes hub`: harnesses, tool switches, priors preview, recent calls, off switch | A probe that hub calls never hold the gateway; a live check in one harness |
| **Step 6. More harnesses** | Kimi Code (`[[hooks]]` and `mcp.json`) and OpenCode (a plugin and `mcp`), then Qwen Code after its sign-in | One live session each |
| **HB4. Write-back** | After a week of use: a shared bank, banks per repository, or none | The user's decision |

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

