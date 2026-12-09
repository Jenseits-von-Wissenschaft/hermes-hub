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

One evidence line per call: the tool and the decision, never its arguments. Standard library only: it runs in the
harness's environment.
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

# Antigravity CLI (agy 1.5.x): its writers and shells.
AGY_WRITERS = ('write_file', 'edit_file', 'write_to_file', 'replace_file_content', 'multi_replace_file_content',
               'sed_file', 'notebook_edit')
AGY_SHELLS = ('run_command', 'send_command_input')
PATCH_FILE = re.compile(r'^\*\*\* (?:Add|Update|Delete) File: (.+)$|^\*\*\* Move to: (.+)$', re.M)


def modes_of(settings):
    """{category: mode} from the user's settings ({'outside': 'allow', ...}); anything unknown is asked."""
    settings = settings if isinstance(settings, dict) else {}
    out = {}
    for category in CATEGORIES:
        mode = str(settings.get(category) or DEFAULT_MODE).strip().lower()
        out[category] = mode if mode in MODES else DEFAULT_MODE
    return out


def grant(write_folders, evidence, *, label='hermes-hub', where='in this Hermes chat', modes=None, approve=None):
    """The grant this guard reads: real paths of the chat's folders, the user's mode per category, and the run's
    approval socket ({'socket', 'token'}) when Hermes is there to ask."""
    return {'write_folders': [os.path.realpath(os.path.expanduser(str(f))) for f in write_folders if f],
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


def decide(rules, tool, args, cwd):
    """(allowed, reason) for one call."""
    need = check(rules, tool, args, cwd)
    if not need['kind']:
        return True, None
    modes = rules.get('modes') or modes_of(None)
    where = rules.get('where') or 'here'
    for category, label in need['hits']:
        if modes.get(category) == 'refuse':
            return False, f'{label} is refused {where} (your hermes-hub setting guard_{category})'
    asking = [hit for hit in need['hits'] if modes.get(hit[0]) == 'ask']
    if not rules.get('approve'):
        if asking:
            return False, f'{asking[0][1]} needs your approval, and Hermes is not there to ask'
        return True, None
    if not asking and need['kind'] != 'command':
        return True, None
    return _ask(rules, tool, dict(need, hits=asking))


def _record(rules, tool, allowed, reason):
    try:
        with open(rules['evidence'], 'a') as handle:
            handle.write(json.dumps({'kind': 'tool', 'tool': tool, 'decision': 'allow' if allowed else 'deny',
                                     'reason': reason}) + '\n')
    except (OSError, KeyError):
        pass


def agy_main(rules, call):
    """Antigravity's hooks: a JSON decision per tool call (any other exit blocks the call)."""
    if 'toolCall' not in call:  # PreInvocation (a model request): nothing to decide
        sys.stdout.write('{}\n')
        return
    tool_call = call['toolCall'] if isinstance(call['toolCall'], dict) else {}
    tool = str(tool_call.get('name') or '')
    allowed, reason = decide(rules, tool, tool_call.get('args'), call.get('cwd'))
    _record(rules, tool, allowed, reason)
    label = rules.get('label') or 'hermes-hub'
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
    _record(rules, tool, allowed, reason)
    if not allowed:
        sys.stderr.write(f"{rules.get('label') or 'hermes-hub'} refused: {reason}\n")
        sys.exit(2)


if __name__ == '__main__':
    main()
