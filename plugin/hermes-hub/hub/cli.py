"""The ``hermes hub`` command: status, a preview of the priors, and setup or undo per harness.

    hermes hub [status]
    hermes hub priors [--cwd DIR] [--prompt TEXT]
    hermes hub setup <harness> [--mode ask|always] [--dry-run] [--undo]
    hermes hub undo <harness>
    hermes hub use [<harness> off|ask|always]
    hermes hub tools [<harness> on|off <tool|toolset|connections> ...]

Each harness's choice (0.7.0): off (sessions get nothing), ask (the default: the priors and tools once you say "use
my Hermes hub" in a session, for the rest of it) or always (every new session starts with them). It applies at once,
with no setup and no restart; "stop using my Hermes hub" turns the hub off for the rest of one session. The same
choice is on Settings → Plugins → hermes-hub.

Harnesses: codex-cli (codex), claude-code (claude), antigravity (agy), opencode. Tools: each session the hub is on in gets
``hermes_recall``, and through ``hermes_tool`` the Hermes tools switched on for its harness (none at first). The same
switches are on Settings → Plugins → hermes-hub.
"""
import json
import os
import subprocess
import time
from pathlib import Path

from . import VERSION, harnesses, priors_cli, runtime, serve, sessions, switches, use, writeback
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
    command = [str(places.plugin_dir / 'bin' / 'hermes-priors'), '--harness', 'codex-cli', '--check']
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
    on = sum(1 for entry in sessions.load(places.home).values() if not entry.get('stopped'))
    if found and runtime._alive(found.get('pid')):
        return (f"Tools for your sessions (hermes_recall, hermes_tool, hermes_routing): served by the gateway (pid {found['pid']}, since "
                f"{_ago(found.get('at'))}); {on} session{'s' * (on != 1)} turned on. Off switch: Settings → Plugins → "
                'hermes-hub, or hermes plugins config hermes-hub')
    return (f'Tools for your sessions: not served now. The gateway serves them once it has loaded hub {VERSION}: '
            'restart it when Hermes is idle (hermes gateway restart).')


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
    tool = last.get('tool')
    if tool == 'hermes_tool':
        tool += f" ({last.get('action')}{' ' + last['inner'] if last.get('inner') else ''})"
    return f"  last tool call {_ago(last.get('at'))}: {tool} {what}; {len(calls)} recent"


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
            state = f"set up {_ago(item['at'])}, {use.LABELS[item['choice']]}: {use.MEANING[item['choice']]}"
            if not item['hooks_current']:
                state += (f"; its hooks are from hub 0.6.0 or earlier: hermes hub setup {item['harness']} once more "
                          "so every choice applies")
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
    lines += ['', 'Choose: hermes hub use <harness> off|ask|always (at once). Set one up: hermes hub setup <harness> '
                  '(--dry-run shows the plan first); take it out again: hermes hub undo <harness>. Preview: hermes '
                  'hub priors.']
    return '\n'.join(lines)


def _switched(ctx, harness):
    try:
        return switches.clean(ctx.get_config(switches.key(harness), []))
    except Exception:
        return []


def tools_text(places, ctx):
    """The tools switched on per harness, and what the gateway can serve."""
    found = switches.read_catalogue(places.home)
    rows = found['tools'] if found else []
    lines = ['Hermes tools for your sessions, through hermes_tool once you turn the hub on in a session '
             '(hermes_recall is always there):', '']
    for harness in harnesses.HARNESSES:
        on = _switched(ctx, harness)
        lines.append(f"- {harnesses.LABELS[harness]} ({harness}): {', '.join(on) if on else 'none switched on'}")
    lines.append('')
    if not found:
        lines.append(f'The gateway has not listed the tools it can serve yet: it does once it runs hub {VERSION} '
                     '(restart it when Hermes is idle: hermes gateway restart).')
    else:
        lines.append(f"The gateway can serve these ({_ago(found.get('at'))}); switch on a tool, a whole toolset or "
                     'connections (connected accounts, read only):')
        toolset = None
        for row in rows:
            if row['toolset'] != toolset:
                toolset = row['toolset']
                lines.append(f"  {toolset or '(no toolset)'}")
            lines.append(f"    {row['name']}: {row['summary']}")
    lines += ['', 'Never served: shell, files, code, subagents, memory writes (other than hermes_save, when you ask), '
                  'skills, scheduled jobs, sending and approvals.', 'Switch: hermes hub tools <harness> on|off <name> ... (also Settings → Plugins → '
                  'hermes-hub). Takes effect on the next call; no restart.']
    return '\n'.join(lines)


def saved_text(places):
    """HB4: the hub sessions saved to Hermes's memory so far, newest first (never their text)."""
    rows = writeback.saved(places.home, limit=50)
    if not rows:
        return ('No hub session is saved yet. Sessions where you turn the hub on ("use my Hermes hub") are saved to '
                'Hindsight every few minutes while they run.')
    lines = ['Saved to Hermes (Hindsight), newest first:']
    for row in rows:
        problem = f"; last try: {row['problem']}" if row.get('problem') else ''
        lines.append(f"- {row['session']} ({harnesses.LABELS.get(row['harness'], row['harness'])}, {row['cwd']}): "
                     f"{row['messages']} messages, {_ago(row['at'])}{problem}")
    lines.append('hermes hub forget <session> deletes one and saves nothing more of it.')
    return '\n'.join(lines)


def switch_tools(places, ctx, harness, verb, names):
    """Switch tools on or off for a harness: (exit code, text)."""
    if harness not in harnesses.HARNESSES:
        return 2, f'hermes hub tools: the harness is one of {", ".join(harnesses.HARNESSES)}'
    if verb not in ('on', 'off') or not names:
        return 2, 'usage: hermes hub tools <harness> on|off <tool|toolset|connections> ...'
    names = switches.clean(','.join(names))
    from .harness_kit import rules
    never = [name for name in names if name in rules.NEVER or name in rules.SEND_TOOLS
             or name in rules.STATE_WRITE_TOOLS]
    if verb == 'on' and never:
        return 1, f"hermes hub tools: never served to harnesses: {', '.join(never)}"
    found = switches.read_catalogue(places.home)
    unknown = [name for name in names if found and not switches.known(name, found['tools'])]
    if verb == 'on' and unknown:
        return 1, (f"hermes hub tools: the gateway cannot serve {', '.join(unknown)}; hermes hub tools lists what it "
                   'can')
    on = _switched(ctx, harness)
    on = [name for name in on if name not in names] if verb == 'off' else on + [n for n in names if n not in on]
    ctx.set_config(switches.key(harness), on)
    text = f"{harnesses.LABELS[harness]}: {', '.join(on) if on else 'no Hermes tools'} (from the next call)"
    if verb == 'on' and not found:
        text += ('\nNot checked: the gateway has not listed the tools it can serve yet. Names it cannot serve turn '
                 'nothing on.')
    return 0, text


def use_text(places):
    """Each harness's choice."""
    state = {item['harness']: item for item in harnesses.status(places)}
    lines = ['Whether each harness uses your Hermes hub (hermes hub use <harness> off|ask|always):', '']
    for harness in harnesses.HARNESSES:
        item = state[harness]
        if not item['set_up']:
            lines.append(f"- {harnesses.LABELS[harness]} ({harness}): not set up (hermes hub setup {harness})")
            continue
        choice = item['choice']
        line = f"- {harnesses.LABELS[harness]} ({harness}): {use.LABELS[choice]}, {use.MEANING[choice]}"
        if not item['hooks_current']:
            line += f"; set up again for every choice to apply (hermes hub setup {harness})"
        lines.append(line)
    return '\n'.join(lines)


def set_use(places, ctx, harness, choice):
    """Set a harness's choice: (exit code, text). The plugin setting and ``use.json`` both, so the hooks follow
    at once."""
    try:
        harness = harnesses.canonical(harness)
    except harnesses.SetupError:
        return 2, f'hermes hub use: the harness is one of {", ".join(harnesses.HARNESSES)}'
    choice = use.clean(choice)
    if not choice:
        return 2, 'usage: hermes hub use <harness> off|ask|always'
    ctx.set_config(use.key(harness), choice)
    use.set_one(places.home, harness, choice)
    text = f"{harnesses.LABELS[harness]}: {use.LABELS[choice]}, {use.MEANING[choice]}. Applies to new prompts and sessions."
    record = harnesses.load_state(places.home).get(harness)
    if record is None:
        text += f'\nNot set up yet: hermes hub setup {harness}.'
    elif record.get('hooks') != harnesses.HOOKS:
        text += (f'\nIts hooks are from hub 0.6.0 or earlier: hermes hub setup {harness} once more, so this applies '
                 'fully.')
    return 0, text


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
    lines = [f"{harnesses.LABELS[report['harness']]}: " + ('taken out' if undo else
                                                          f"set up, {use.LABELS[report['mode']]}"),
             *[f'- {line}' for line in report['done']], f"Backup: {report['backup']}"]
    if report.get('next'):
        lines += ['', 'Next, yourself:', *[f'- {line}' for line in report['next']]]
    return '\n'.join(lines)


def guard_text(ctx):
    """Each guard category of the harness models, as the user set it."""
    from .harness_kit import guard
    modes = guard.modes_of({c: ctx.get_config(f'guard_{c}', None) for c in guard.CATEGORIES})
    lines = ['What harness models (Hermes hub models in a Hermes chat) may do without asking '
             '(hermes hub guard <category> ask|allow|refuse):', '']
    for category, label in guard.CATEGORIES.items():
        lines.append(f'- {category}: {modes[category]} ({label})')
    lines += ['', 'ask: Hermes asks you in the chat (once, this session, always or deny), as for its own tools; '
              'allow: it goes ahead; refuse: you do it yourself. Every shell command a harness model runs also '
              "passes Hermes's own command check (your approval mode, allowlist and deny rules)."]
    return '\n'.join(lines)


def set_guard(ctx, category, mode):
    from .harness_kit import guard
    category, mode = str(category or '').strip().lower(), str(mode or '').strip().lower()
    if category not in guard.CATEGORIES or mode not in guard.MODES:
        return 2, (f'usage: hermes hub guard <category> ask|allow|refuse; the categories are '
                   f'{", ".join(guard.CATEGORIES)}')
    ctx.set_config(f'guard_{category}', mode)
    return 0, f'Harness models, {guard.CATEGORIES[category]}: {mode} (from the next message in a chat).'


def run(args, places=None, ctx=None):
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
                report = harnesses.setup(places, args.harness, mode)
                if mode and ctx is not None:  # the setting too, or the gateway would copy the old one back
                    ctx.set_config(use.key(report['harness']), report['mode'])
                print(report_text(report))
        elif action == 'saved':
            print(saved_text(places))
        elif action == 'forget':
            session = getattr(args, 'harness', None)
            if not session or session not in writeback.load_state(places.home)['sessions']:
                print('usage: hermes hub forget <session>, a session from hermes hub saved')
                return 2
            problem = writeback.forget(places.home, session)
            print(f'Not forgotten: {problem}.' if problem else f'Forgot {session}: its saved conversation is deleted, '
                  'and nothing more of it is saved.')
            return 1 if problem else 0
        elif action == 'use':
            harness = getattr(args, 'harness', None)
            if not harness:
                print(use_text(places))
                return 0
            if ctx is None:
                print('hermes hub use: run it as hermes hub use')
                return 2
            rest = list(getattr(args, 'rest', None) or [])
            code, text = set_use(places, ctx, harness, rest[0] if rest else '')
            print(text)
            return code
        elif action == 'tools':
            if ctx is None:
                print('hermes hub tools: run it as hermes hub tools')
                return 2
            harness = getattr(args, 'harness', None)
            if not harness:
                print(tools_text(places, ctx))
                return 0
            rest = list(getattr(args, 'rest', None) or [])
            code, text = switch_tools(places, ctx, harness, rest[0] if rest else '', rest[1:])
            print(text)
            return code
        elif action == 'guard':
            if ctx is None:
                print('hermes hub guard: run it as hermes hub guard')
                return 2
            category = getattr(args, 'harness', None)
            if not category:
                print(guard_text(ctx))
                return 0
            rest = list(getattr(args, 'rest', None) or [])
            code, text = set_guard(ctx, category, rest[0] if rest else '')
            print(text)
            return code
        else:
            print(f'hermes hub: unknown action {action}')
            return 2
    except harnesses.SetupError as exc:
        print(f'hermes-hub: {exc}')
        return 1
    return 0


def setup_parser(parser):
    parser.add_argument('action', nargs='?', choices=('status', 'priors', 'setup', 'undo', 'use', 'tools', 'saved',
                                                      'forget', 'guard'), default='status')
    parser.add_argument('harness', nargs='?', help='setup/undo/use/tools: codex-cli, claude-code, antigravity or '
                        'opencode; forget: the session, as hermes hub saved lists it; guard: outside, push, publish, sudo, '
                        'install or config')
    parser.add_argument('rest', nargs='*', help='use: off|ask|always; tools: on|off, then tool, toolset or '
                        'connections names; guard: ask|allow|refuse')
    parser.add_argument('--mode', choices=harnesses.MODES, help='setup: the choice to start with, ask (the default: '
                        'once you ask for your hub in a prompt) or always (every session start)')
    parser.add_argument('--undo', action='store_true', help='setup: take the hub out again')
    parser.add_argument('--dry-run', action='store_true', help='setup: show the plan, change nothing')
    parser.add_argument('--cwd', help='priors: the folder a session works in (default: here)')
    parser.add_argument('--prompt', default='', help='priors: a first prompt to recall for')


def register_cli(ctx):
    ctx.register_cli_command(name='hub', help='Hermes in your own coding sessions: status, priors preview, setup, undo, '
                             'use, tools, saved, forget, guard', setup_fn=setup_parser, handler_fn=lambda args: run(args, ctx=ctx))
