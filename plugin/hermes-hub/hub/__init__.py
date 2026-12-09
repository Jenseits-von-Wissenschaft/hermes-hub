"""hermes-hub: Hermes's context in the user's own coding harness sessions (docs/ROADMAP.md).

- ``priors_cli``: ``hermes-priors``, run by each harness's session-start hook: the Hermes priors for a new session,
  without a running Hermes.
- ``harnesses``: ``hermes hub setup <harness>`` and ``--undo``: the hook (and, for Claude Code and Antigravity, the
  plugin carrying it) written into each harness's own config, with backups.
- ``cli``: the ``hermes hub`` command.
- ``models``: harness models as ordinary models of a Hermes chat (HB7; the provider is plugin/hermes-hub-models).
- ``harness_kit``: the master copy of the harness code shared with agent-routing.
"""
VERSION = '0.13.1'
NAME = 'hermes-hub'
