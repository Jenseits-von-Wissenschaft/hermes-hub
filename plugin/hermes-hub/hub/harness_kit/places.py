"""The MCP server entry for Hermes's tools in each harness's own shape (harness_kit).

``command`` is the proxy's command line (``server.Bridge.start``). Each function returns what that harness reads
for one stdio MCP server, with the call timeout matched to the proxy's (image generation and crawls take minutes):

| Harness | Where it reads the entry |
| --- | --- |
| Claude Code | ``mcpServers.<name>`` of an MCP config file (``--mcp-config``, a plugin's ``.mcp.json``) |
| Codex CLI | ``mcp_servers.<name>`` in ``config.toml``, or the same keys as ``-c key=value`` flags |
| Kimi Code | ``mcpServers.<name>`` of ``mcp.json`` in its home |
| DeepSeek Harness | the ``config`` of a ``@deepseek-ai/dsh-mcp-client`` row |
| Antigravity CLI | ``mcpServers.<name>`` of a plugin's ``mcp_config.json`` |
| OpenCode | ``mcp.servers.<name>`` of ``opencode.json``, or what a plugin sets through ``ctx.mcp.transform`` |

``session_context`` is what a harness's hook prints to add text to a session's context (the hub's
``hermes-priors``): at session start, or on the user's prompt (``PROMPT_EVENTS``). OpenCode has no command hooks:
the hub's OpenCode plugin runs ``hermes-priors`` itself and reads what it prints. A harness that routing runs
for a routed step has ``ROUTED_STEP_ENV`` in its environment: the step's priors are in its prompt already, so the
hub's hook gives none.
"""
SERVER = 'hermes'  # the server's name in every harness: its tools read mcp__hermes__<tool>
CALL_SECONDS = 900  # as proxy.CALL_SECONDS
STARTUP_SECONDS = 30
ROUTED_STEP_ENV = 'HERMES_ROUTED_STEP'  # set by agent-routing for the harnesses it runs, to the step's card id
# What each harness's SessionStart hook prints on stdout to add context, and the most text it takes there.
SESSION_HARNESSES = ('codex-cli', 'claude-code', 'antigravity', 'opencode')
SESSION_CHARS = {'claude-code': 10000, 'codex-cli': 10000, 'antigravity': 10000,  # Claude Code cuts at 10,000
                 'opencode': 10000}
# The hook each harness runs on the user's prompt, with the prompt in its input: Codex CLI and Claude Code once per
# prompt (``prompt``); Antigravity before every model call of a turn (``lastUserInput``; ``invocationNum`` is 0 on
# the turn's first call, probed with agy 1.5.24 on 2026-12-04); OpenCode's plugin on a turn's first model call
# (its ``context`` hook, which runs before every model call; probed with OpenCode 2.0.32 on 2026-12-04).
PROMPT_EVENTS = {'codex-cli': 'UserPromptSubmit', 'claude-code': 'UserPromptSubmit', 'antigravity': 'PreInvocation',
                 'opencode': 'context'}


def claude_server(command):
    return {'type': 'stdio', 'command': command[0], 'args': list(command[1:])}


def codex_server(command):
    """The keys under ``mcp_servers.<name>``; tools approved in advance (the serving process checks every call)."""
    return {'command': command[0], 'args': list(command[1:]), 'default_tools_approval_mode': 'approve',
            'tool_timeout_sec': CALL_SECONDS, 'startup_timeout_sec': STARTUP_SECONDS, 'required': True}


def kimi_server(command):
    return {'command': command[0], 'args': list(command[1:]), 'toolTimeoutMs': CALL_SECONDS * 1000,
            'startupTimeoutMs': STARTUP_SECONDS * 1000}


def dsh_server(name, command):
    return {'serverName': name, 'transport': 'stdio', 'command': command[0], 'args': list(command[1:]),
            'toolCallTimeoutMs': CALL_SECONDS * 1000, 'startupTimeoutMs': STARTUP_SECONDS * 1000}


def antigravity_server(command):
    return {'command': command[0], 'args': list(command[1:])}


def opencode_server(command):
    """An entry of ``mcp.servers`` (OpenCode 2): a local stdio server."""
    return {'type': 'local', 'command': list(command)}


def session_context(harness, text, event='SessionStart', *, keep=True, clear=False):
    """The JSON a harness's hook prints to add ``text`` to the session's context: ``SessionStart``, or the prompt
    hook of ``PROMPT_EVENTS``.

    - Codex CLI and Claude Code: ``hookSpecificOutput.additionalContext`` (Claude Code saves output over 10,000
      characters to a file and shows a preview; Codex over the hook's ``additionalContextLimit`` tokens).
    - Antigravity CLI: ``injectSteps`` with a system message, which stays in the conversation (agy 1.5.24, probed
      on 2026-12-04).
    - OpenCode: ``{'system', 'keep', 'clear'}`` for the hub's plugin, which adds ``system`` to the system prompt of
      the session's model calls. OpenCode keeps that text out of the transcript, so the plugin gives it again on
      every call: ``keep`` text from now on in the session (it replaces earlier kept text), other text for this
      turn only; ``clear`` drops the kept text first."""
    if harness == 'opencode':
        return {'system': text, 'keep': bool(keep), 'clear': bool(clear)}
    if harness == 'antigravity':
        return {'injectSteps': [{'systemMessage': {'systemMessage': text}}]}
    if harness in ('codex-cli', 'claude-code'):
        return {'hookSpecificOutput': {'hookEventName': event, 'additionalContext': text}}
    raise ValueError(f'no session hook for {harness}')
