# Changelog

Installed in the author's Hermes: **0.2.0** (Dec 4), set up in ask mode for Codex CLI, Claude Code and Antigravity.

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
