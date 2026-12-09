"""A harness's PreToolUse guard for a Hermes chat it runs (hermes-hub's harness models, HB7).

Claude Code and Codex CLI run it before every tool call, with the call as JSON on stdin:
    python3 guard.py GRANT_JSON
It refuses with exit code 2 (the reason on stderr) when the call writes outside the chat's folders or runs a command
nobody approved: pushing, publishing, sudo, system-wide installs, account or config changes. The grant names the
folders, the patterns (``ROUGH`` by default) and the words that start a refusal. One evidence line per call: the
tool and the decision, never its arguments. Standard library only: it runs in the harness's environment.

The same rules as agent-routing's guard for routed steps (its ``remit.ROUGH`` and ``harness_hook.problem``), kept here
so the hub needs no routing, plus ``hermes gateway restart`` and ``stop``: the gateway runs the chat's own turn.
"""
import json
import os
import re
import sys

WRITERS = ('Write', 'Edit', 'MultiEdit', 'NotebookEdit', 'apply_patch', 'write_file', 'edit', 'write')
SHELLS = ('Bash', 'shell', 'exec_command', 'local_shell', 'Shell', 'bash')
ROUGH = (
    (r'\bgit\s+(-[^\s]+\s+)*push\b', 'pushing'),
    (r'\bgh\s+(pr\s+(create|merge|edit|close|comment|review)|release\s|repo\s+(create|edit|delete|rename)|'
     r'issue\s+(create|comment|close|edit)|api\s+.*-X\s*(POST|PUT|PATCH|DELETE))', 'publishing on GitHub'),
    (r'\b(npm|pnpm|yarn|bun)\s+publish\b|\btwine\s+upload\b|\b(cargo|poetry|uv|flit|hatch)\s+publish\b|'
     r'\bdocker\s+push\b|\bgem\s+push\b|\bvsce\s+publish\b', 'publishing'),
    (r'(^|[;&|(]\s*|\s)sudo\b', 'sudo'),
    (r'\bbrew\s+(install|upgrade|uninstall|reinstall|tap|link)\b|\bport\s+install\b|\bsoftwareupdate\b|'
     r'\b(npm|pnpm|yarn)\s+(i|install|add)\s+(.*\s)?(-g|--global)\b|\byarn\s+global\b|\bpipx\s+install\b|'
     r'\buv\s+tool\s+install\b|\bpip3?\s+install\s+(.*\s)?(--user|--break-system-packages)\b|\bgem\s+install\b|'
     r'\bcurl\b[^|;&]*\|\s*(ba|z)?sh\b', 'system-wide installs'),
    (r'\bdefaults\s+write\b|\blaunchctl\b|\bcrontab\b|\bgit\s+config\s+--(global|system)\b|\bssh-keygen\b|'
     r'\bsecurity\s+(add|delete|set)-|\bnetworksetup\b|\bscutil\b|\bchsh\b|'
     r'\bhermes\s+(config\s+set|setup|auth|login|logout|plugins\s+(install|enable|disable|remove)|'
     r'gateway\s+(install|uninstall|restart|stop)|profile\s+(create|delete|use))', 'account or config changes'),
)


def grant(write_folders, evidence, *, label='hermes-hub', where='in a Hermes chat', patterns=ROUGH):
    """The grant this guard reads: real paths of the folders it may write in, and the refused commands."""
    return {'write_folders': [os.path.realpath(os.path.expanduser(str(f))) for f in write_folders if f],
            'refuse_commands': [list(p) for p in patterns], 'evidence': str(evidence), 'label': label,
            'where': where}


def inside(path, folders, cwd):
    full = os.path.realpath(os.path.join(cwd or '/', os.path.expanduser(path)))
    return any(full == f or full.startswith(f.rstrip('/') + '/') for f in folders)


def problem(rules, call):
    tool = call.get('tool_name') or ''
    args = call.get('tool_input') if isinstance(call.get('tool_input'), dict) else {}
    where = rules.get('where') or 'here'
    if tool in WRITERS:
        path = args.get('file_path') or args.get('path') or args.get('notebook_path')
        if isinstance(path, str) and not inside(path, rules['write_folders'], call.get('cwd')):
            return f"writing outside the chat's folders ({path}) is not allowed {where}"
    if tool in SHELLS:
        command = args.get('command')
        command = ' '.join(command) if isinstance(command, list) else str(command or '')
        for pattern, label in rules['refuse_commands']:
            if re.search(pattern, command, re.IGNORECASE):
                return f'{label} is not allowed {where}; the user does it themselves'
    return None


def main():
    with open(sys.argv[1]) as handle:
        rules = json.load(handle)
    try:
        call = json.load(sys.stdin)
    except ValueError:
        call = {}
    reason = problem(rules, call if isinstance(call, dict) else {})
    try:
        with open(rules['evidence'], 'a') as handle:
            handle.write(json.dumps({'kind': 'tool', 'tool': call.get('tool_name') if isinstance(call, dict) else None,
                                     'decision': 'deny' if reason else 'allow', 'reason': reason}) + '\n')
    except OSError:
        pass
    if reason:
        sys.stderr.write(f"{rules.get('label') or 'hermes-hub'} refused: {reason}\n")
        sys.exit(2)


if __name__ == '__main__':
    main()
