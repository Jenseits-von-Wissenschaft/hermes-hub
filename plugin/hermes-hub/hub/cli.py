"""The ``hermes hub`` command: status, a preview of the priors, and setup or undo per harness.

    hermes hub [status]
    hermes hub priors [--cwd DIR] [--prompt TEXT]
    hermes hub setup <harness> [--mode ask|always] [--dry-run] [--undo]
    hermes hub undo <harness>

Modes: ask (the default) gives the priors only once you ask for your hub in a prompt ("use my Hermes hub"), for
the rest of that session; always gives them to every new session.

Harnesses: codex-cli (codex), claude-code (claude), antigravity (agy). The hub's settings page comes with HB3.
"""
import json
import os
import subprocess
import time
from pathlib import Path

from . import VERSION, harnesses, priors_cli, runtime, serve, sessions
from .harness_kit import context, priors


def _ago(at):
    if not at:
        return ''
    seconds = max(0, time.time() - float(at))
    for unit, size in (('d', 86400), ('h', 3600), ('min', 60)):
        if seconds >= size:
            return f'{int(seconds // size)} {unit} ago'
    return 'just now'


def hook_check(places):
    """Whether the hook command runs here and prints what a harness reads (no recall, no log line)."""
    command = [str(places.plugin_dir / 'bin' / 'hermes-priors'), '--harness', 'codex-cli', '--no-log']
    if places.home.resolve() != (places.user / '.hermes').resolve():
        command += ['--home', str(places.home)]
    try:
        done = subprocess.run(command, input=json.dumps({'cwd': '/', 'source': 'startup'}), capture_output=True,
                              text=True, timeout=30, env={k: v for k, v in places.environ.items()
                                                          if k != 'HERMES_ROUTED_STEP'})
        if not done.stdout.strip():
            return 'runs, but prints nothing: no SOUL.md or memory files to give'
        text = json.loads(done.stdout)['hookSpecificOutput']['additionalContext']
        return f'ok ({len(text):,} characters without recall)'
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
        return f'failed: {type(exc).__name__}: {exc}'


def serving_text(places):
    """Whether the gateway serves the hub's tools now, and how many sessions are on."""
    found = runtime.read_status(places.home)
    on = len(sessions.load(places.home))
    if found and runtime._alive(found.get('pid')):
        return (f"Tools for your sessions (hermes_recall): served by the gateway (pid {found['pid']}, since "
                f"{_ago(found.get('at'))}); {on} session{'s' * (on != 1)} turned on. Off switch: Settings → Plugins → "
                'hermes-hub, or hermes plugins config hermes-hub')
    return ('Tools for your sessions: not served now. The gateway serves them once it has loaded hub 0.3.0: restart '
            'it when Hermes is idle (hermes gateway restart).')


def calls_text(places, harness):
    try:
        lines = (serve.serve_dir(places.home, harness) / serve.CALLS).read_text().splitlines()[-200:]
    except OSError:
        return None
    calls = []
    for line in lines:
        try:
            calls.append(json.loads(line))
        except ValueError:
            continue
    if not calls:
        return None
    last = calls[-1]
    what = (f"refused ({last['refused']})" if last.get('refused') else
            f"{'ok' if last.get('ok') else 'failed'} in {last.get('seconds', 0)} s")
    return f"  last tool call {_ago(last.get('at'))}: {last.get('tool')} {what}; {len(calls)} recent"


def status_text(places):
    found = priors.summary(places.home)
    lines = [f'Hermes hub {VERSION}: your Hermes priors in your own coding sessions.', '',
             f"Priors here: working style {found['style_chars']:,} characters (SOUL.md), memory files "
             f"{found['memory_chars']:,} ({', '.join(found['memory_files']) or 'none'}), Hindsight recall "
             + ('on' if found['recall'] else 'off (not the memory provider, or not local)'),
             f'Hook: {hook_check(places)}', serving_text(places), '']
    runs = priors_cli.recent(places.home, 300)
    for item in harnesses.status(places):
        if item['set_up']:
            state = f"set up {_ago(item['at'])}, " + ('on request ("use my Hermes hub")' if item['mode'] == 'ask'
                                                       else 'at every session start')
            if item['entry_present'] is not True:
                state += ", but the hub's entry is missing from its config: run setup again"
        else:
            state = 'not set up'
        if not item['installed']:
            state += ' (not installed here)'
        lines.append(f"- {item['label']} ({item['harness']}): {state}")
        mine = [run for run in runs if run.get('harness') == item['harness']]
        if mine:
            last = mine[-1]
            what = (f"skipped: {last['skipped']}" if last.get('skipped') else
                    f"error: {last['error']}" if last.get('error') else
                    f"{last.get('chars', 0):,} characters, {last.get('recalled', 0)} memories recalled "
                    f"in {last.get('seconds', 0)} s" + (f" ({last['recall_problem']})" if last.get('recall_problem')
                                                         else ''))
            kind = ('last asked' + (' (turned on)' if last.get('turned_on') else ' (again)')
                    if last.get('event') == 'prompt' else 'last session start')
            lines.append(f"  {kind} {_ago(last.get('at'))}: {what}")
        called = calls_text(places, item['harness'])
        if called:
            lines.append(called)
    lines += ['', 'Set one up: hermes hub setup <harness> [--mode ask|always] (--dry-run shows the plan first); take '
                  'it out again: hermes hub undo <harness>. Preview: hermes hub priors.']
    return '\n'.join(lines)


def priors_text(places, cwd=None, prompt=''):
    focus = priors.focus_for(cwd or os.getcwd(), prompt)
    started = time.time()
    block = priors.build(places.home, focus=focus, scope='this session', seconds=priors.SESSION_SECONDS)
    seconds = round(time.time() - started, 1)
    if not block:
        return 'No priors: no SOUL.md, memory files or recall to give.'
    return (f"{block}\n\n---\n{len(block):,} characters (about {len(block) // 4:,} tokens), built in {seconds} s; "
            f"recall for: {focus or 'nothing (no repository or folder named)'}")


def report_text(report, *, undo=False):
    lines = [f"{harnesses.LABELS[report['harness']]}: " + ('taken out' if undo else f"set up, mode {report['mode']}"),
             *[f'- {line}' for line in report['done']], f"Backup: {report['backup']}"]
    if report.get('next'):
        lines += ['', 'Next, yourself:', *[f'- {line}' for line in report['next']]]
    return '\n'.join(lines)


def run(args, places=None):
    places = places or harnesses.Places(context.hermes_home())
    action = getattr(args, 'action', None) or 'status'
    try:
        if action == 'status':
            print(status_text(places))
        elif action == 'priors':
            print(priors_text(places, getattr(args, 'cwd', None), getattr(args, 'prompt', '') or ''))
        elif action in ('setup', 'undo'):
            if not getattr(args, 'harness', None):
                print(f'usage: hermes hub {action} <harness>: {", ".join(harnesses.HARNESSES)}')
                return 2
            undoing = action == 'undo' or getattr(args, 'undo', False)
            mode = getattr(args, 'mode', None)
            if getattr(args, 'dry_run', False) and not undoing:
                print('Setup would:\n' + '\n'.join(f'- {line}' for line in harnesses.plan(places, args.harness, mode)))
                print('\nDry run only: nothing changed.')
            elif undoing:
                print(report_text(harnesses.undo(places, args.harness), undo=True))
            else:
                print(report_text(harnesses.setup(places, args.harness, mode)))
        else:
            print(f'hermes hub: unknown action {action}')
            return 2
    except harnesses.SetupError as exc:
        print(f'hermes-hub: {exc}')
        return 1
    return 0


def setup_parser(parser):
    parser.add_argument('action', nargs='?', choices=('status', 'priors', 'setup', 'undo'), default='status')
    parser.add_argument('harness', nargs='?', help='setup/undo: codex-cli, claude-code or antigravity')
    parser.add_argument('--mode', choices=harnesses.MODES, help='setup: ask (default: priors once you ask for your '
                        'hub in a prompt) or always (every session start)')
    parser.add_argument('--undo', action='store_true', help='setup: take the hub out again')
    parser.add_argument('--dry-run', action='store_true', help='setup: show the plan, change nothing')
    parser.add_argument('--cwd', help='priors: the folder a session works in (default: here)')
    parser.add_argument('--prompt', default='', help='priors: a first prompt to recall for')


def register_cli(ctx):
    ctx.register_cli_command(name='hub', help='Hermes priors in your own coding sessions: status, preview, setup, undo',
                             setup_fn=setup_parser, handler_fn=run)
