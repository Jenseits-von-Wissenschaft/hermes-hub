"""harness_kit: Hermes's context in coding harnesses, shared by hermes-hub and agent-routing.

The master copy lives in hermes-hub (``plugin/hermes-hub/hub/harness_kit``). agent-routing carries a pinned copy
(``routing/harness_kit``) that its ``scripts/sync-kit.py`` updates; its tests fail when that copy drifts from the pin.

- ``rules``: which Hermes tools may be served to a harness, and the read-only rule for connected accounts.
- ``server``: the socket server that runs those tools through Hermes's own dispatch, one token per client, and
  answers the carrying plugin's own read-only context tools.
- ``proxy``: the MCP server a harness starts over stdio; it forwards each call to that socket (standard library
  only, since it runs in the harness's environment, not in Hermes).
- ``context``: the user's Hermes memory as a prompt section, and the user's skills linked where a harness loads them.
- ``priors``: the Hermes priors (working style, memory files, a Hindsight recall for the work) and Hindsight recall.
- ``places``: the MCP server entry each harness reads, and what its session and prompt hooks print, in its own shape.
- ``redact``: secret-looking text masked before it leaves Hermes.
- ``guard``: the PreToolUse guard for a harness that runs a Hermes chat (hermes-hub's harness models): no
  writes outside the chat's folders, no pushing, publishing, sudo, system-wide installs or config changes.

Rules for this package: standard library and Hermes's own modules only, and never an import of the plugin that
carries it (each carrying plugin's tests check both), so the same files can move between plugins unchanged.
"""
# 0.8.0: the guard's rules for a routed step, and a message given with a tool call; 0.7.0: the guard's categories (ask, allow or refuse each), its asking Hermes over the run's approval socket, Antigravity's and OpenCode's call shapes; 0.6.0: guard (hermes-hub's harness models); 0.5.0: OpenCode (its MCP entry and what the hub's OpenCode plugin reads); 0.4.2: memory servers' tools that change memory are never served; 0.4.1: a backlog of 128;
# 0.4.0: the proxy outlives a server restart and forwards _meta
VERSION = '0.8.0'
