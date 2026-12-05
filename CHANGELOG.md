# Changelog

Installed in the author's Hermes: **0.1.0** (Dec 4), set up for Codex CLI, Claude Code and Antigravity.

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
