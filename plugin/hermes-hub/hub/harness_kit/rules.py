"""Which Hermes tools may be served to a harness, and which connected-account actions only read.

A harness has its own shell, files, web and subagents, but not the tools the user added to Hermes: vision, image
generation, speech, video, crawl4ai, the Obsidian bridge, slides-to-markdown, session search and MCP servers such as
Hindsight, nor connected accounts. ``bridgeable`` says which of those may be served; ``connector_read`` says which
connected-account actions read and nothing else.

- **Connected accounts, read only** (grant ``connections``): two served tools, ``connections_search`` and
  ``connections_read``, list and run only actions whose name says they read (get, list, search, fetch…) and nothing
  that writes, sends or deletes.
- **Never served:** the browser and desktop control (harnesses use their own where they have one), Hermes's file,
  shell and code tools, subagents, memory writes (``memory``, and a memory server's MCP tools that change memory:
  ``memory_write``), skills, scheduled jobs, Kanban and routing's own tools, and every tool that sends
  (``SEND_TOOLS``) or writes Hermes's long-term state (``STATE_WRITE_TOOLS``).
"""
import re

# Messaging tools: every call sends something.
SEND_TOOLS = {'react_to_message', 'start_chat', 'send_message', 'yb_send_dm', 'yb_send_sticker',
              'feishu_drive_add_comment', 'feishu_drive_reply_comment'}
# Hermes's own long-term state: memory, skills, scheduled jobs, configuration, profiles, plugins and sign-ins.
# Agents in harnesses read and use all of it like a normal session, but write none of it.
STATE_WRITE_TOOLS = {'memory': 'saving to long-term memory', 'skill_manage': 'creating or changing skills',
                     'cronjob_manage': 'scheduling jobs', 'cronjob': 'scheduling jobs',
                     'manage_catalog': 'installing or changing plugins', 'manage_connections': 'changing account connections',
                     'browser_vault_save_login': 'storing credentials'}

# Words in a connected-account action's name (``GMAIL_SEND_EMAIL``, ``mcp__slack__post_message``) that make it
# reach other people or delete; a read word earlier in the name (``LINKEDIN_GET_POST``) makes it a read.
SEND_WORDS = frozenset({'send', 'reply', 'forward', 'post', 'publish', 'tweet', 'retweet', 'share', 'invite',
                        'comment', 'react', 'rsvp', 'accept', 'decline', 'delete', 'trash'})
READ_WORDS = frozenset({'get', 'list', 'fetch', 'search', 'read', 'find', 'query', 'describe', 'view', 'count'})

# Connected-account actions for a client granted `connections` (read only): the action's own name must say it reads
# and nothing in it may say it writes, sends or deletes. ``GMAIL_FETCH_EMAILS`` reads; ``GMAIL_CREATE_EMAIL_DRAFT``
# does not.
CONNECTOR_PREFIX = 'connectors__'
WRITE_WORDS = SEND_WORDS | frozenset({
    'create', 'update', 'add', 'insert', 'modify', 'move', 'patch', 'put', 'remove', 'set', 'upload', 'write',
    'archive', 'mark', 'label', 'edit', 'rename', 'copy', 'star', 'unstar', 'apply', 'assign', 'close', 'open',
    'start', 'stop', 'run', 'execute', 'trigger', 'approve', 'merge', 'cancel', 'enable', 'disable', 'subscribe',
    'unsubscribe', 'import', 'sync', 'draft', 'schedule', 'book', 'pay', 'transfer', 'order', 'purchase', 'buy',
    'like', 'follow', 'unfollow', 'block', 'mute', 'pin', 'unpin', 'restore', 'empty', 'clear', 'reset', 'revoke',
    'grant', 'connect', 'disconnect', 'install', 'uninstall', 'save', 'submit', 'reorder', 'resolve', 'reopen'})
READ_ACTION_WORDS = READ_WORDS | frozenset({'retrieve', 'lookup', 'check', 'download', 'export', 'browse', 'show',
                                            'inspect', 'preview', 'summarize', 'summary', 'info', 'details'})


def _words(name):
    return set(re.split(r'[^a-z]+', re.sub(r'([a-z])([A-Z])', r'\1_\2', name).lower())) - {''}


def connector_read(name):
    """Whether a connected-account action (``connectors__<connector>__<action>``) only reads."""
    if not isinstance(name, str) or not name.startswith(CONNECTOR_PREFIX):
        return False
    words = _words(name.rsplit('__', 1)[-1])
    return bool(words & READ_ACTION_WORDS) and not words & WRITE_WORDS


# Memory servers (MCP): their tools that change what Hermes remembers are memory writes, never served, like
# ``memory``. ``mcp__hindsight__create_mental_model`` changes memory; ``mcp__hindsight__list_memories`` reads.
MEMORY_SERVERS = frozenset({'mcp-hindsight', 'mcp-mem0', 'mcp-honcho', 'mcp-memory', 'mcp-supermemory'})
MEMORY_WRITE_WORDS = WRITE_WORDS | frozenset({'refresh', 'retain', 'forget', 'store', 'remember', 'learn', 'reflect',
                                              'consolidate', 'ingest', 'prune'})


def memory_write(tool, toolset):
    """Whether an MCP tool of a memory server changes memory (its own name says so)."""
    return toolset in MEMORY_SERVERS and bool(_words(str(tool).rsplit('__', 1)[-1]) & MEMORY_WRITE_WORDS)


# Toolsets whose tools may be served to a harness (Hermes's own names; MCP servers are mcp-<name>).
TOOLSETS = frozenset({'vision', 'image_gen', 'tts', 'video', 'web', 'session_search', 'crawl4ai',
                      'plugin_obsidian_context_bridge', 'slides_to_markdown_host'})
NEVER = frozenset({'browser_exec', 'computer_use', 'terminal', 'execute_code', 'read_file', 'write_file', 'patch',
                   'search_files', 'delegate_task', 'clarify', 'todo', 'memory', 'skill_manage', 'skill_view',
                   'skills_list', 'cronjob', 'cronjob_manage', 'manage_connections', 'manage_catalog',
                   'tool_search', 'tool_describe', 'tool_call', 'routing_workflow', 'routing_master'})
CONNECTIONS = 'connections'  # the grant word for read-only connected-account actions
CONNECTION_TOOLS = (
    {'name': 'connections_search',
     'description': ("Search the user's connected accounts (Gmail, Calendar, Notion and others connected in Hermes) "
                     'for actions that read. Read only: actions that send, change or delete are not offered.'),
     'inputSchema': {'type': 'object', 'required': ['queries'], 'properties': {
         'queries': {'type': 'array', 'items': {'type': 'string'},
                     'description': "One query per need: app + action + object, e.g. ['gmail search emails']"}}}},
    {'name': 'connections_read',
     'description': ('Run one read action from connections_search with its arguments. Only actions that read are '
                     'allowed.'),
     'inputSchema': {'type': 'object', 'required': ['name', 'arguments'], 'properties': {
         'name': {'type': 'string', 'description': 'The exact action name connections_search returned'},
         'arguments': {'type': 'object', 'description': "Arguments matching the action's schema"}}}},
)


def toolset_of(tool):
    """The Hermes toolset a tool is registered under, or None (outside Hermes, or an unknown tool)."""
    try:
        from tools.registry import registry
        return registry.get_toolset_for_tool(tool)
    except Exception:
        return None


def bridgeable(tool):
    """Whether a harness granted this tool can use it through the server."""
    if tool == CONNECTIONS:
        return True
    if tool in NEVER or tool in STATE_WRITE_TOOLS or tool in SEND_TOOLS:
        return False
    toolset = toolset_of(tool) or ''
    if memory_write(tool, toolset):
        return False
    return toolset in TOOLSETS or toolset.startswith('mcp-')


def bridged(tools, provided):
    """The granted tools a harness gets through the server: bridgeable, and not provided by the harness."""
    return [t for t in tools if t not in provided and bridgeable(t)]
