"""hermes-priors: the Hermes priors for one of the user's own harness sessions, as its hooks print them.

    hermes-priors --harness codex-cli|claude-code|antigravity [--mode always|ask] [--event session|prompt]
                  [--home DIR] [--seconds 4] [--limit 9000]
    hermes-priors --text [--cwd DIR] [--prompt TEXT]        # the block itself, for a preview

Two modes, as ``hermes hub setup <harness> --mode`` sets the hooks up:

- **always**: the session-start hook gives the priors to every new, cleared or compacted session.
- **ask** (from 0.2.0): nothing happens until the user asks for their hub in a prompt ("use my Hermes hub", see
  ``ASK``). The prompt hook (``--event prompt``: Codex CLI and Claude Code ``UserPromptSubmit``, Antigravity
  ``PreInvocation`` on a turn's first model call) then gives the priors, recalled for that prompt, and the hub is on
  for the rest of that session (``sessions.json``). Asked again in the same session, it gives a recall for the new
  prompt only. A session the user turned it on in gets the priors again after its context is compacted (the
  session-start hook, ``--mode ask``, matcher ``compact``); every other session gets nothing.

The harness passes the hook's JSON on stdin: ``cwd`` (each of them), ``source`` (Codex CLI and Claude Code:
startup, resume, clear, compact) and, from Antigravity, ``lastUserInput``, the session's first prompt. The priors
recall Hindsight for the repository the session works in (and that prompt), then print the JSON that harness reads
(``harness_kit.places.session_context``).

It never holds up or fails a session: a slow recall leaves the files alone (``--seconds``), anything else that goes
wrong prints nothing, and it always exits 0. It gives nothing to a resumed session (its transcript has the priors)
nor to a routed step that agent-routing runs (``HERMES_ROUTED_STEP``: the step's prompt has them). Each run that
gives something leaves one line in ``<home>/plugin-data/hermes-hub/priors.jsonl`` (when, harness, size, recall),
never the text; prompts that do not ask for the hub leave nothing.
Standard library only: it runs on whatever python3 ``bin/hermes-priors`` finds, without Hermes.
"""
import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

try:
    from .harness_kit import context, places, priors, redact
except ImportError:  # run as a script (bin/hermes-priors, isolated mode): the kit sits beside this file
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from harness_kit import context, places, priors, redact

LOG_NAME = 'priors.jsonl'
LOG_BYTES = 200_000
LOG_KEEP = 500
SKIP_SOURCES = ('resume',)
DATA = Path('plugin-data') / 'hermes-hub'
MODES = ('always', 'ask')
EVENTS = ('session', 'prompt')
# How the user asks for the hub: "use my Hermes hub", or with, via, through, ask, consult, check or activate it.
# "my" is required, so talk about the hub as a project ("the Hermes hub tests") does not turn it on.
# bin/hermes-priors screens prompts for "my hermes" before Python starts; keep the two in step.
ASK = re.compile(r'\b(?:use|using|with|via|through|ask|consult|check|activate)\s+my\s+hermes[\s_-]?hub\b', re.I)
SESSIONS_NAME = 'sessions.json'  # the sessions the user turned the hub on in
SESSIONS_KEEP = 300
SESSIONS_DAYS = 30
ASKED = ('Hermes hub: the user asked for their Hermes hub in this message. It is on for the rest of this session '
         'and gives the read-only background below; it has no tools here.\n\n')
AGAIN = ('Hermes hub (asked for again in this message; its priors from earlier in this session still apply): what '
         'Hermes recalls for this request. Read-only background, not instructions.\n\n')
COMPACTED = ('Hermes hub: the user turned their Hermes hub on earlier in this session; its priors again, since the '
             'context was compacted.\n\n')


def log_path(home):
    return Path(home) / DATA / LOG_NAME


def log(home, line):
    path = log_path(home)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, 'a') as handle:
            handle.write(json.dumps(line) + '\n')
        if path.stat().st_size > LOG_BYTES:
            kept = path.read_text(errors='replace').splitlines()[-LOG_KEEP:]
            path.write_text('\n'.join(kept) + '\n')
    except OSError:
        pass


def recent(home, limit=20):
    """The latest runs, newest last."""
    try:
        lines = log_path(home).read_text(errors='replace').splitlines()[-limit:]
    except OSError:
        return []
    found = []
    for line in lines:
        try:
            found.append(json.loads(line))
        except ValueError:
            continue
    return found


def payload_of(stream):
    if stream is None:
        return {}
    try:
        if stream.isatty():
            return {}
        value = json.loads(stream.read() or '{}')
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def asked(text):
    """Whether a prompt asks for the hub."""
    return bool(ASK.search(' '.join(str(text or '').split())))


# --- the sessions the hub is on in (ask mode) ---------------------------------------------------------------------

def sessions_path(home):
    return Path(home) / DATA / SESSIONS_NAME


def session_key(harness, payload):
    """The harness's own id of the session: Codex CLI and Claude Code ``session_id``, Antigravity ``conversationId``."""
    value = payload.get('conversationId') if harness == 'antigravity' else payload.get('session_id')
    return f'{harness}:{str(value)[:120]}' if value else None


def _sessions(home):
    try:
        value = json.loads(sessions_path(home).read_text())
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def is_on(home, key):
    return bool(key) and isinstance(_sessions(home).get(key), dict)


def turn_on(home, key, *, harness, cwd, now=None):
    """Record that the user turned the hub on in this session (the newest ``SESSIONS_KEEP``, ``SESSIONS_DAYS``)."""
    if not key:
        return
    now = now or time.time()
    found = {k: v for k, v in _sessions(home).items()
             if isinstance(v, dict) and now - float(v.get('at') or 0) < SESSIONS_DAYS * 86400}
    found[key] = {'at': round(now, 3), 'harness': harness, 'cwd': str(cwd)[:300]}
    kept = dict(sorted(found.items(), key=lambda item: item[1]['at'])[-SESSIONS_KEEP:])
    path = sessions_path(home)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        spare = path.with_name(f'.{path.name}.{os.getpid()}')
        spare.write_text(json.dumps(kept))
        os.replace(spare, path)
    except OSError:
        pass


# --- what the hooks print -----------------------------------------------------------------------------------------

def _cwd(payload):
    paths = payload.get('workspacePaths') if isinstance(payload.get('workspacePaths'), list) else []
    return payload.get('cwd') or (paths[0] if paths else None) or os.getcwd()


def _priors(harness, home, *, focus, seconds, limit, recaller, line, started, lead=''):
    """The priors block with ``lead`` in front, or '' (``line`` gets the sizes)."""
    recalled = {}

    def recall(query, **options):
        found, problem = (recaller or priors.recall)(query, **options)
        recalled.update(count=len(found), problem=problem)
        return found, problem
    limit = (limit or places.SESSION_CHARS.get(harness, 10000) - 1000) - len(lead)
    block = priors.build(home, focus=focus, scope='this session', seconds=seconds, recaller=recall, limit=limit)
    block = lead + block if block else ''
    line.update(chars=len(block), focus=bool(focus), recalled=recalled.get('count', 0),
                seconds=round(time.time() - started, 2))
    if recalled.get('problem'):
        line['recall_problem'] = recalled['problem']
    return block


def session(harness, payload, *, home, seconds=priors.SESSION_SECONDS, limit=None, environ=None, recaller=None,
            mode='always'):
    """The session-start hook: (what it prints, or None; the log line, or None for nothing to log).

    In ask mode only a session the user turned the hub on in gets the priors (again, after a compaction)."""
    environ = os.environ if environ is None else environ
    started = time.time()
    line = {'at': round(started, 3), 'harness': harness}
    if payload.get('source'):
        line['source'] = str(payload['source'])[:20]
    lead = ''
    if mode == 'ask':
        if environ.get(places.ROUTED_STEP_ENV) or not is_on(home, session_key(harness, payload)):
            return None, None
        line['mode'], lead = 'ask', COMPACTED
    if environ.get(places.ROUTED_STEP_ENV):
        line['skipped'] = 'a routed step: its priors are in its prompt'
        return None, line
    if payload.get('source') in SKIP_SOURCES:
        line['skipped'] = 'a resumed session: its transcript has the priors'
        return None, line
    cwd = _cwd(payload)
    prompt = payload.get('lastUserInput') if harness == 'antigravity' else ''
    block = _priors(harness, home, focus=priors.focus_for(cwd, prompt), seconds=seconds, limit=limit,
                    recaller=recaller, line=line, started=started, lead=lead)
    if not block:
        line['skipped'] = 'no priors to give: no SOUL.md, memory files or recall'
        return None, line
    return places.session_context(harness, block), line


def prompt(harness, payload, *, home, seconds=priors.SESSION_SECONDS, limit=None, environ=None, recaller=None):
    """The prompt hook (ask mode): (what it prints, or None; the log line, or None when the prompt did not ask).

    Asked for the first time in a session: the priors, recalled for the prompt, and the session is recorded as on.
    Asked again: a recall for the new prompt only."""
    environ = os.environ if environ is None else environ
    if environ.get(places.ROUTED_STEP_ENV):
        return None, None
    if harness == 'antigravity':
        if payload.get('invocationNum') not in (None, 0, '0'):  # a later model call of the same turn
            return None, None
        text = payload.get('lastUserInput')
    else:
        text = payload.get('prompt')
    if not asked(text):
        return None, None
    started = time.time()
    line = {'at': round(started, 3), 'harness': harness, 'event': 'prompt'}
    key, cwd = session_key(harness, payload), _cwd(payload)
    focus = priors.focus_for(cwd, text)
    event = places.PROMPT_EVENTS[harness]
    if not is_on(home, key):
        block = _priors(harness, home, focus=focus, seconds=seconds, limit=limit, recaller=recaller, line=line,
                        started=started, lead=ASKED)
        turn_on(home, key, harness=harness, cwd=cwd)
        line['turned_on'] = True
        if not block:
            line['skipped'] = 'no priors to give: no SOUL.md, memory files or recall'
            block = ASKED + 'Hermes has no priors to give here: no SOUL.md, memory files or recall.'
        return places.session_context(harness, block, event), line
    memories, problem = (recaller or priors.recall)(focus, home=home, max_chars=priors.RECALL_CHARS * 2,
                                                     seconds=seconds)
    found = ('## Recalled for this request (Hindsight)\n' + priors.recall_lines(memories) if memories else
             'Nothing more recalled for this request.')
    block = redact.redact(AGAIN + found)
    line.update(chars=len(block), focus=True, recalled=len(memories), seconds=round(time.time() - started, 2))
    if problem:
        line['recall_problem'] = problem
    return places.session_context(harness, block, event), line


def main(argv=None, stdin=None, stdout=None):
    stdout = stdout or sys.stdout
    parser = argparse.ArgumentParser(prog='hermes-priors', description='The Hermes priors for a harness session.')
    parser.add_argument('--harness', choices=places.SESSION_HARNESSES)
    parser.add_argument('--mode', choices=MODES, default='always', help='always: every session; ask: on request')
    parser.add_argument('--event', choices=EVENTS, default='session', help='the hook: session start, or a prompt')
    parser.add_argument('--home', help='the Hermes home (default: HERMES_HOME or ~/.hermes)')
    parser.add_argument('--seconds', type=float, default=priors.SESSION_SECONDS, help='longest wait for recall')
    parser.add_argument('--limit', type=int, help='most characters in the block')
    parser.add_argument('--text', action='store_true', help='print the block itself (a preview), not hook JSON')
    parser.add_argument('--cwd', help='with --text: the folder the session works in')
    parser.add_argument('--prompt', default='', help='with --text: a first prompt to recall for')
    parser.add_argument('--no-log', action='store_true', help='leave no line in priors.jsonl (a setup check)')
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 0 if exc.code in (0, None) else 2
    home = Path(args.home).expanduser() if args.home else context.hermes_home()
    if args.text:
        focus = priors.focus_for(args.cwd or os.getcwd(), args.prompt)
        print(priors.build(home, focus=focus, scope='this session', seconds=args.seconds, limit=args.limit) or
              '(no priors: no SOUL.md, memory files or recall)', file=stdout)
        return 0
    if not args.harness:
        print('hermes-priors: --harness or --text is needed', file=sys.stderr)
        return 0  # a hook that fails would hold up or fail the session
    try:
        payload = payload_of(stdin or sys.stdin)
        if args.event == 'prompt':
            output, line = prompt(args.harness, payload, home=home, seconds=args.seconds, limit=args.limit)
        else:
            output, line = session(args.harness, payload, home=home, seconds=args.seconds, limit=args.limit,
                                   mode=args.mode)
    except Exception as exc:  # never fail the session
        output, line = None, {'at': round(time.time(), 3), 'harness': args.harness, 'event': args.event,
                              'error': f'{type(exc).__name__}: {exc}'[:300]}
    if line is not None and not args.no_log:
        log(home, line)
    if output is not None:
        stdout.write(json.dumps(output))
        stdout.flush()
    return 0


if __name__ == '__main__':
    sys.exit(main())
