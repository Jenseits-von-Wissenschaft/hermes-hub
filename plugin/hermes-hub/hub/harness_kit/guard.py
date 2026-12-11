"""A harness's guard for a Hermes chat it runs (hermes-hub's harness models, HB7).

Every harness runs it before each tool call, with the call as JSON on stdin:
    python3 guard.py GRANT_JSON
Claude Code, Codex CLI, Kimi Code and DeepSeek Harness (through its Claude Code hook bridge) send their PreToolUse
shape and read exit code 2 (the reason on stderr) as a refusal; Antigravity sends its own shape and reads a JSON
answer (``agy_main``); OpenCode's run plugin sends the Claude Code shape.

What it checks, per category (``CATEGORIES``), each set by the user to ``ask``, ``allow`` or ``refuse`` (hermes-hub's
settings ``guard_<category>``, or ``hermes hub guard``):

- ``outside``: writing outside the chat's folders;
- ``push``, ``publish``, ``sudo``, ``install``, ``config``: the commands ``RULES`` names.

``ask`` goes to Hermes over the run's approval socket (the grant's ``approve``): the chat's own approval prompt, with
its once / this session / always / deny, its approval mode and its allowlist, as for Hermes's own tools. Every shell
command also goes there for Hermes's own command check (the one its terminal tool runs: its dangerous-command
patterns and deny rules), so the harness follows the user's Hermes rules. Without the socket an ``ask`` is refused:
nobody is there to answer.

A step of a routed workflow (agent-routing; the grant's ``step``) has nobody to ask: every category is refused, and
so are the tools the step was not given (subagents, the shell, the web) and a model request off the step's route.

One evidence line per call: the tool and the decision, with the model and effort where the harness names them, never
its arguments. Standard library only: it runs in the harness's environment.
"""
import json
import os
import re
import socket
import sys

CATEGORIES = {
    'outside': "writing outside the chat's folders",
    'push': 'pushing to a remote',
    'publish': 'publishing (pull requests, issues, releases, packages, images)',
    'sudo': 'sudo',
    'install': 'system-wide installs',
    'config': 'account or config changes',
}
MODES = ('ask', 'allow', 'refuse')
DEFAULT_MODE = 'ask'
WAIT_SECONDS = 900  # how long an approval may wait for the user (each harness's hook timeout is set above it)

WRITERS = ('Write', 'Edit', 'MultiEdit', 'NotebookEdit', 'apply_patch', 'write_file', 'edit', 'write', 'WriteFile',
           'StrReplaceFile', 'patch', 'multiedit')
SHELLS = ('Bash', 'shell', 'exec_command', 'local_shell', 'Shell', 'bash', 'unified_exec')
RULES = (
    (r'\bgit\s+(-[^\s]+\s+)*push\b', 'push', 'pushing'),
    (r'\bgh\s+(pr\s+(create|merge|edit|close|comment|review)|release\s|repo\s+(create|edit|delete|rename)|'
     r'issue\s+(create|comment|close|edit)|api\s+.*-X\s*(POST|PUT|PATCH|DELETE))', 'publish', 'publishing on GitHub'),
    (r'\b(npm|pnpm|yarn|bun)\s+publish\b|\btwine\s+upload\b|\b(cargo|poetry|uv|flit|hatch)\s+publish\b|'
     r'\bdocker\s+push\b|\bgem\s+push\b|\bvsce\s+publish\b', 'publish', 'publishing'),
    (r'(^|[;&|(]\s*|\s)sudo\b', 'sudo', 'sudo'),
    (r'\bbrew\s+(install|upgrade|uninstall|reinstall|tap|link)\b|\bport\s+install\b|\bsoftwareupdate\b|'
     r'\b(npm|pnpm|yarn)\s+(i|install|add)\s+(.*\s)?(-g|--global)\b|\byarn\s+global\b|\bpipx\s+install\b|'
     r'\buv\s+tool\s+install\b|\bpip3?\s+install\s+(.*\s)?(--user|--break-system-packages)\b|\bgem\s+install\b|'
     r'\bcurl\b[^|;&]*\|\s*(ba|z)?sh\b', 'install', 'a system-wide install'),
    (r'\bdefaults\s+write\b|\blaunchctl\b|\bcrontab\b|\bgit\s+config\s+--(global|system)\b|\bssh-keygen\b|'
     r'\bsecurity\s+(add|delete|set)-|\bnetworksetup\b|\bscutil\b|\bchsh\b|'
     r'\bhermes\s+(config\s+set|setup|auth|login|logout|plugins\s+(install|enable|disable|remove)|'
     r'gateway\s+(install|uninstall|restart|stop)|profile\s+(create|delete|use))', 'config',
     'an account or config change'),
)
# For agent-routing's copy of the kit, whose own guard keeps these patterns: (pattern, label).
ROUGH = tuple((pattern, label) for pattern, _, label in RULES)

# A harness's own tools by what they do, for a routed step's grant (agent-routing's names for the same powers).
SUBAGENTS = ('Agent', 'Task', 'spawn_agent', 'dispatch_subagent', 'spawn_subagent', 'subagent', 'subagent_fork',
             'workflow', 'task', 'invoke_subagent', 'run_workflow', 'define_subagent', 'manage_subagents',
             'send_message', 'manage_inbox')
WEB_SEARCH = ('WebSearch', 'web_search', 'search_web', 'websearch')
WEB_READ = ('WebFetch', 'web_extract', 'read_url_content', 'webfetch', 'web_fetch')
# Never in a routed step: Antigravity's own browser, scheduled runs, its marketplace and the user's knowledge there.
STEP_REFUSED = ('browser_subagent', 'open_browser_url', 'click_browser_pixel', 'execute_browser_javascript',
                'list_browser_pages', 'read_browser_page', 'schedule', 'search_marketplace', 'list_plugin_accounts',
                'delete_knowledge')
AGY_EFFORTS = ('minimal', 'low', 'medium', 'high', 'xhigh', 'max')

# Antigravity CLI (agy 1.5.x): its writers and shells.
AGY_WRITERS = ('write_file', 'edit_file', 'write_to_file', 'replace_file_content', 'multi_replace_file_content',
               'sed_file', 'notebook_edit')
AGY_SHELLS = ('run_command', 'send_command_input')
AGY_SERVER = 'hermes-hub-chat_hermes'  # Hermes's tools as Antigravity names them (runners/antigravity.py)
AGY_OWN = AGY_WRITERS + AGY_SHELLS + ('call_mcp_tool',)
PATCH_FILE = re.compile(r'^\*\*\* (?:Add|Update|Delete) File: (.+)$|^\*\*\* Move to: (.+)$', re.M)


def modes_of(settings):
    """{category: mode} from the user's settings ({'outside': 'allow', ...}); anything unknown is asked."""
    settings = settings if isinstance(settings, dict) else {}
    out = {}
    for category in CATEGORIES:
        mode = str(settings.get(category) or DEFAULT_MODE).strip().lower()
        out[category] = mode if mode in MODES else DEFAULT_MODE
    return out


def step_rules(tools, *, model, effort, shell_always=False):
    """A routed step's rules for this guard: the powers its granted Hermes tools give the harness's own tools, and its
    route. ``shell_always``: a harness that reads files through its shell (Codex CLI) keeps it."""
    tools = set(tools or ())
    return {'subagents': 'delegate_task' in tools, 'shell': shell_always or bool({'terminal', 'execute_code'} & tools),
            'web_search': 'web_search' in tools, 'web_read': 'web_extract' in tools, 'model': model, 'effort': effort}


def grant(write_folders, evidence, *, label='hermes-hub', where='in this Hermes chat', modes=None, approve=None,
          step=None):
    """The grant this guard reads: real paths of the chat's folders, the user's mode per category, and the run's
    approval socket ({'socket', 'token'}) when Hermes is there to ask. ``step``: a routed step's ``step_rules``;
    everything is refused there, whatever the user's modes say."""
    if step:
        modes, approve, where = {c: 'refuse' for c in CATEGORIES}, None, 'in a routed step'
    return {'step': step or None,
            'write_folders': [os.path.realpath(os.path.expanduser(str(f))) for f in write_folders if f],
            'rules': [list(rule) for rule in RULES], 'modes': modes_of(modes), 'evidence': str(evidence),
            'label': label, 'where': where, 'approve': approve}


def inside(path, folders, cwd):
    full = os.path.realpath(os.path.join(cwd or '/', os.path.expanduser(str(path))))
    return any(full == f or full.startswith(f.rstrip('/') + '/') for f in folders)


def _text(value):
    return ' '.join(str(v) for v in value) if isinstance(value, list) else str(value or '')


def patch_paths(args):
    """The files an apply_patch call writes (Codex sends the patch text)."""
    found = []
    for value in args.values() if isinstance(args, dict) else ():
        text = _text(value)
        if '*** Begin Patch' in text:
            found += [(a or b).strip() for a, b in PATCH_FILE.findall(text)]
    return found


def command_hits(rules, command):
    """[(category, label)] of the rules a command matches."""
    hits = []
    for pattern, category, label in rules.get('rules') or RULES:
        if re.search(pattern, command, re.IGNORECASE) and (category, label) not in hits:
            hits.append((category, label))
    return hits


def check(rules, tool, args, cwd):
    """What a call needs: {'kind': 'command'|'write'|None, 'command', 'paths', 'hits': [(category, label)]}."""
    args = args if isinstance(args, dict) else {}
    need = {'kind': None, 'command': None, 'paths': [], 'hits': []}
    paths = []
    if tool in WRITERS or tool in AGY_WRITERS:
        paths = [args.get(k) for k in ('file_path', 'path', 'notebook_path', 'filePath') if isinstance(args.get(k), str)]
        if tool in AGY_WRITERS:
            paths += [v for k, v in args.items() if isinstance(v, str) and ('path' in k.lower() or 'file' in k.lower())]
        paths += patch_paths(args)
    if tool in SHELLS or tool in AGY_SHELLS:
        command = _text(args.get('command') or args.get('cmd') or args.get('CommandLine') or args.get('Input')
                        or args.get('Command'))
        if command.strip():
            need.update(kind='command', command=command)
            need['hits'] += command_hits(rules, command)
            paths += patch_paths({'command': command})
    paths = list(dict.fromkeys(paths))
    if paths and need['kind'] is None:
        need['kind'] = 'write'
    need['paths'] = paths
    for path in paths:
        if not inside(path, rules['write_folders'], cwd):
            need['hits'].append(('outside', f"writing outside the chat's folders ({path})"))
    return need


def _ask(rules, tool, need):
    """Hermes's decision over the run's approval socket: (allowed, reason)."""
    approve = rules.get('approve') or {}
    request = {'token': approve.get('token'), 'tool': tool, 'kind': need['kind'], 'command': need['command'],
               'paths': need['paths'], 'hits': [list(hit) for hit in need['hits']]}
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(WAIT_SECONDS + 30)
            conn.connect(approve['socket'])
            conn.sendall((json.dumps(request) + '\n').encode())
            data = b''
            while not data.endswith(b'\n'):
                chunk = conn.recv(65536)
                if not chunk:
                    break
                data += chunk
        answer = json.loads(data or b'{}')
        return bool(answer.get('allow')), answer.get('reason')
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return False, f'Hermes could not be asked ({exc.__class__.__name__})'


def step_problem(step, tool):
    """Why a routed step may not use this tool of the harness's own, or None."""
    if tool in SUBAGENTS or tool.endswith(('spawn_agent', 'dispatch_subagent', 'spawn_subagent')):
        return None if step.get('subagents') else 'starting subagents is not allowed for this step'
    if tool in STEP_REFUSED or tool.startswith(('browser_', 'capture_browser')):
        return f'{tool} is not available in a routed step'
    if (tool in SHELLS or tool in AGY_SHELLS) and not step.get('shell'):
        return 'running commands is not allowed for this step (its tools have neither terminal nor execute_code)'
    if tool in WEB_SEARCH and not step.get('web_search'):
        return 'searching the web is not allowed for this step (its tools lack web_search)'
    if tool in WEB_READ and not step.get('web_read'):
        return 'reading web pages is not allowed for this step (its tools lack web_extract)'
    return None


def agy_step_problem(tool, args):
    """What else Antigravity needs in a routed step: it loads the user's own plugins and servers, and its run's guard
    is a plugin in the step's folder."""
    values = {k: v for k, v in args.items() if isinstance(v, str)} if isinstance(args, dict) else {}
    if tool == 'call_mcp_tool':
        servers = [v for k, v in values.items() if 'server' in k.lower()]
        if servers != [AGY_SERVER]:
            return "only this step's Hermes tools may be called over MCP"
    if tool in AGY_WRITERS and not any('path' in k.lower() or 'file' in k.lower() for k in values):
        return f'{tool} names no path that can be checked'
    if tool in AGY_WRITERS + AGY_SHELLS and any('.agents/plugins' in v or '.agents/hooks' in v
                                                for k, v in values.items() if 'content' not in k.lower()):
        return "the run's own plugin folder is off limits"
    return None


def decide(rules, tool, args, cwd):
    """(allowed, reason) for one call."""
    step = rules.get('step')
    if step:
        reason = step_problem(step, tool) or (agy_step_problem(tool, args) if tool in AGY_OWN else None)
        if reason:
            return False, reason
    need = check(rules, tool, args, cwd)
    if not need['kind']:
        return True, None
    modes = rules.get('modes') or modes_of(None)
    where = rules.get('where') or 'here'
    for category, label in need['hits']:
        if modes.get(category) == 'refuse':
            return False, f'{label} is refused {where}' + ('' if step else
                                                           f' (your hermes-hub setting guard_{category})')
    asking = [hit for hit in need['hits'] if modes.get(hit[0]) == 'ask']
    if not rules.get('approve'):
        if asking:
            return False, f'{asking[0][1]} needs your approval, and Hermes is not there to ask'
        return True, None
    if not asking and need['kind'] != 'command':
        return True, None
    return _ask(rules, tool, dict(need, hits=asking))


NOTE = 'note.txt'  # beside the run's evidence: a message for a routed step's agent, waiting for its next tool call


def take_note(rules):
    """The message waiting for this step's agent, once (parallel calls: one of them gets it), or None."""
    if not rules.get('step'):
        return None
    path = os.path.join(os.path.dirname(rules.get('evidence') or ''), NOTE)
    taken = f'{path}.{os.getpid()}'
    try:
        os.rename(path, taken)
        with open(taken) as handle:
            text = handle.read().strip()
        os.unlink(taken)
    except OSError:
        return None
    if not text:
        return None
    _write(rules, {'kind': 'note'})
    return (f'This call was held back once to give you a message; nothing is wrong with the call.\n\n{text}\n\n'
            'Take the message into account, then make the call again if it still fits.')


def _record(rules, tool, allowed, reason, **named):
    """``named``: the model and effort of this call, where the harness's hook input names them."""
    line = {'kind': 'tool', 'tool': tool, 'decision': 'allow' if allowed else 'deny', 'reason': reason}
    _write(rules, dict(line, **{k: v for k, v in named.items() if v}))


def _write(rules, line):
    try:
        with open(rules['evidence'], 'a') as handle:
            handle.write(json.dumps(line) + '\n')
    except (OSError, KeyError):
        pass


def agy_model(name):
    """Antigravity's model slug carries the effort: 'gemini-4-neon-high' -> ('gemini-4-neon', 'high')."""
    name = str(name or '')
    for effort in AGY_EFFORTS:
        if name.endswith('-' + effort):
            return name[:-len(effort) - 1], effort
    return name, None


def route_problem(step, model, effort):
    """Why a model request is off a routed step's route, or None."""
    if model and model != step.get('model'):
        return f"model call to {model} instead of {step.get('model')}"
    if effort and step.get('effort') and effort != step['effort']:
        return f"effort {effort!r} instead of {step['effort']!r}"
    return None


def agy_main(rules, call):
    """Antigravity's hooks: a JSON decision per tool call (any other exit blocks the call)."""
    model, effort = agy_model(call.get('modelName'))
    if 'toolCall' not in call:  # PreInvocation: a model request is about to go out
        _write(rules, {'kind': 'model_call', 'model': model, 'effort': effort})
        off = route_problem(rules['step'], model, effort) if rules.get('step') else None
        sys.stdout.write(json.dumps({'terminationBehavior': 'terminate',
                                     'errorMessage': f'the run was stopped: {off}'} if off else {}) + '\n')
        return
    tool_call = call['toolCall'] if isinstance(call['toolCall'], dict) else {}
    tool = str(tool_call.get('name') or '')
    allowed, reason = decide(rules, tool, tool_call.get('args'), call.get('cwd'))
    _record(rules, tool, allowed, reason, model=model, effort=effort)
    label = rules.get('label') or 'hermes-hub'
    note = take_note(rules) if allowed else None
    if note:
        sys.stdout.write(json.dumps({'decision': 'deny', 'reason': note}) + '\n')
        return
    sys.stdout.write(json.dumps({'decision': 'allow'} if allowed else
                                {'decision': 'deny', 'reason': f'{label} refused: {reason}'}) + '\n')


def main():
    with open(sys.argv[1]) as handle:
        rules = json.load(handle)
    try:
        call = json.load(sys.stdin)
    except ValueError:
        call = {}
    call = call if isinstance(call, dict) else {}
    if 'toolCall' in call or 'invocationNum' in call:
        return agy_main(rules, call)
    tool = str(call.get('tool_name') or '')
    allowed, reason = decide(rules, tool, call.get('tool_input'), call.get('cwd'))
    effort = call.get('effort')  # Claude Code sends {"level": "high"}; Codex names the model
    effort = effort.get('level') if isinstance(effort, dict) else effort
    _record(rules, tool, allowed, reason, model=call.get('model'), effort=effort)
    note = take_note(rules) if allowed and not call.get('agent_id') else None  # a subagent's call: the agent itself
    if not allowed or note:
        sys.stderr.write((note or f"{rules.get('label') or 'hermes-hub'} refused: {reason}") + '\n')
        sys.exit(2)


if __name__ == '__main__':
    main()
