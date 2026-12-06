"""What the desktop Hub page shows, as ``/hub json`` answers it (HB3 slice 4).

The page (``desktop/plugin.js``) reads this through the app's ``slash.exec`` RPC, as routing's page reads
``/routing json``, and writes every change through ``plugins.manage`` (the plugin's own settings: ``serving``,
``use_<harness>`` and ``tools_<harness>``). Nothing here changes anything. ``/hub`` alone gives the same in a few
lines of text. Never the priors' text, a call's arguments or its answer.
"""
import json
import time

from . import VERSION, harnesses, priors_cli, runtime, serve, sessions, switches, use, writeback
from .harness_kit import priors

RECENT_CALLS = 8


def _calls(home, harness, limit=200):
    try:
        lines = (serve.serve_dir(home, harness) / serve.CALLS).read_text().splitlines()[-limit:]
    except OSError:
        return []
    found = []
    for line in lines:
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            found.append(item)
    return found


def _call_row(harness, item):
    row = {'harness': harness, 'tool': str(item.get('tool') or '')[:80], 'at': item.get('at'),
           'ok': bool(item.get('ok')), 'seconds': item.get('seconds')}
    if item.get('refused'):
        row['refused'] = str(item['refused'])[:40]
    if item.get('inner'):
        row['inner'] = str(item['inner'])[:120]
    if item.get('action'):
        row['action'] = str(item['action'])[:40]
    return row


def _setting(ctx, key, default):
    try:
        return ctx.get_config(key, default)
    except Exception:
        return default


def data(places, ctx):
    """Everything the page shows, as one JSON-ready dict."""
    home = places.home
    runs = priors_cli.recent(home, 300)
    on = [entry for entry in sessions.load(home).values() if not entry.get('stopped')]
    rows, calls = [], []
    for item in harnesses.status(places):
        harness = item['harness']
        mine = _calls(home, harness)
        calls += [_call_row(harness, call) for call in mine[-RECENT_CALLS:]]
        used = [run.get('at') for run in runs if run.get('harness') == harness and not run.get('skipped')]
        used += [call.get('at') for call in mine if call.get('ok')]
        used = [float(at) for at in used if isinstance(at, (int, float))]
        row = {'harness': harness, 'label': item['label'], 'installed': item['installed'], 'set_up': item['set_up'],
               'choice': item['choice'] or use.choice(home, harness), 'hooks_current': item['hooks_current'],
               'entry_present': item['entry_present'] is True, 'last_used': max(used) if used else None,
               'sessions_on': sum(1 for entry in on if entry.get('harness') == harness),
               'tools': switches.clean(_setting(ctx, switches.key(harness), []))}
        if harness == 'codex-cli' and item['set_up']:
            since = float(item.get('at') or 0)
            row['needs_trust'] = not any(run.get('harness') == harness and float(run.get('at') or 0) >= since
                                         for run in runs)
        rows.append(row)
    found = switches.read_catalogue(home)
    summary = priors.summary(home)
    return {'version': VERSION, 'at': round(time.time(), 3), 'serving': _setting(ctx, 'serving', True) is not False,
            'choices': [{'value': value, 'label': use.LABELS[value], 'meaning': use.MEANING[value]}
                        for value in use.CHOICES],
            'harnesses': rows,
            'catalogue': found['tools'] if found else None, 'catalogue_at': found.get('at') if found else None,
            'calls': sorted(calls, key=lambda row: float(row.get('at') or 0))[-RECENT_CALLS:],
            'priors': {'style_chars': summary['style_chars'], 'memory_chars': summary['memory_chars'],
                       'memory_files': summary['memory_files'], 'recall': summary['recall']},
            'writeback': _writeback(home, ctx)}


def _writeback(home, ctx):
    """HB4: whether sessions are saved, for which harnesses, and the sessions saved so far (never their text)."""
    found = writeback.Settings(lambda key: _setting(ctx, key, None))
    return {'on': found.on(), 'harnesses': found.harnesses(), 'skip': found.skip(), 'saved': writeback.saved(home)}


def text(places, ctx):
    """``/hub`` in a chat: each harness's choice, and where to change it."""
    found = data(places, ctx)
    lines = [f"Hermes hub {found['version']}: " + ('serving your sessions' if found['serving'] else
                                                   'switched off (Settings → Plugins → Hermes hub)')]
    for row in found['harnesses']:
        if not row['set_up']:
            lines.append(f"- {row['label']}: not set up (hermes hub setup {row['harness']})")
            continue
        line = f"- {row['label']}: {use.LABELS[row['choice']]}, {use.MEANING[row['choice']]}"
        if row['tools']:
            line += f"; Hermes tools on: {', '.join(row['tools'])}"
        lines.append(line)
    lines.append('Change it on Settings → Hermes hub, or with hermes hub use <harness> off|ask|always.')
    saving = found['writeback']
    lines.append('Saving hub sessions to Hermes: ' + (f"on, {len(saving['saved'])} saved so far ("
                                                     "/hub forget <session> deletes one)" if saving['on'] else 'off'))
    return '\n'.join(lines)


def command(places_for, ctx):
    """The ``/hub`` slash command's handler: ``/hub``, ``/hub json``, ``/hub json refresh`` (the gateway lists the
    tools it can serve afresh first: the page's Refresh list), or ``/hub forget <session>`` (HB4: delete what was
    saved of one session, and save nothing more of it)."""
    def run(raw=''):
        places = places_for()
        given = str(raw or '').strip().split()
        if [w.lower() for w in given[:1]] == ['forget']:
            if len(given) != 2 or given[1] not in writeback.load_state(places.home)['sessions']:
                return 'Usage: /hub forget <session>, a session from /hub json (writeback.saved).'
            problem = writeback.forget(places.home, given[1])
            return f'Not forgotten: {problem}.' if problem else f'Forgot {given[1]}: its saved conversation is deleted.'
        words = [w.lower() for w in given]
        if words[:1] == ['json']:
            refreshed = None
            if words[1:2] == ['refresh']:
                try:
                    refreshed = runtime.refresh_catalogue()
                except Exception:
                    refreshed = False
            found = data(places, ctx)
            if refreshed is not None:
                found['refreshed'] = refreshed
            return json.dumps(found, default=str)
        return text(places, ctx)
    return run


def register(ctx):
    from .harness_kit import context
    ctx.register_command(name='hub', handler=command(lambda: harnesses.Places(context.hermes_home()), ctx),
                         description='Hermes hub: which coding harnesses use it, and their Hermes tools',
                         args_hint='[json [refresh] | forget <session>]')
