"""hermes-priors: the Hermes priors for one of the user's own harness sessions, as its session-start hook prints them.

    hermes-priors --harness codex-cli|claude-code|antigravity [--home DIR] [--seconds 4] [--limit 9000]
    hermes-priors --text [--cwd DIR] [--prompt TEXT]        # the block itself, for a preview

The harness passes the hook's JSON on stdin: ``cwd`` (each of them), ``source`` (Codex CLI and Claude Code:
startup, resume, clear, compact) and, from Antigravity, ``lastUserInput``, the session's first prompt. The priors
recall Hindsight for the repository the session works in (and that prompt), then print the JSON that harness reads
(``harness_kit.places.session_context``).

It never holds up or fails a session: a slow recall leaves the files alone (``--seconds``), anything else that goes
wrong prints nothing, and it always exits 0. It gives nothing to a resumed session (its transcript has the priors)
nor to a routed step that agent-routing runs (``HERMES_ROUTED_STEP``: the step's prompt has them). Each run leaves
one line in ``<home>/plugin-data/hermes-hub/priors.jsonl`` (when, harness, size, recall), never the text.
Standard library only: it runs on whatever python3 ``bin/hermes-priors`` finds, without Hermes.
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

try:
    from .harness_kit import context, places, priors
except ImportError:  # run as a script (bin/hermes-priors, isolated mode): the kit sits beside this file
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from harness_kit import context, places, priors

LOG_NAME = 'priors.jsonl'
LOG_BYTES = 200_000
LOG_KEEP = 500
SKIP_SOURCES = ('resume',)
DATA = Path('plugin-data') / 'hermes-hub'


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


def session(harness, payload, *, home, seconds=priors.SESSION_SECONDS, limit=None, environ=None, recaller=None):
    """(what the hook prints, or None; the log line)."""
    environ = os.environ if environ is None else environ
    started = time.time()
    line = {'at': round(started, 3), 'harness': harness}
    if payload.get('source'):
        line['source'] = str(payload['source'])[:20]
    if environ.get(places.ROUTED_STEP_ENV):
        line['skipped'] = 'a routed step: its priors are in its prompt'
        return None, line
    if payload.get('source') in SKIP_SOURCES:
        line['skipped'] = 'a resumed session: its transcript has the priors'
        return None, line
    paths = payload.get('workspacePaths') if isinstance(payload.get('workspacePaths'), list) else []
    cwd = payload.get('cwd') or (paths[0] if paths else None) or os.getcwd()
    prompt = payload.get('lastUserInput') if harness == 'antigravity' else ''
    focus = priors.focus_for(cwd, prompt)
    recalled = {}

    def recall(query, **options):
        found, problem = (recaller or priors.recall)(query, **options)
        recalled.update(count=len(found), problem=problem)
        return found, problem
    limit = limit or places.SESSION_CHARS.get(harness, 10000) - 1000
    block = priors.build(home, focus=focus, scope='this session', seconds=seconds, recaller=recall, limit=limit)
    line.update(chars=len(block), focus=bool(focus), recalled=recalled.get('count', 0),
                seconds=round(time.time() - started, 2))
    if recalled.get('problem'):
        line['recall_problem'] = recalled['problem']
    if not block:
        line['skipped'] = 'no priors to give: no SOUL.md, memory files or recall'
        return None, line
    return places.session_context(harness, block), line


def main(argv=None, stdin=None, stdout=None):
    stdout = stdout or sys.stdout
    parser = argparse.ArgumentParser(prog='hermes-priors', description='The Hermes priors for a harness session.')
    parser.add_argument('--harness', choices=places.SESSION_HARNESSES)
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
        output, line = session(args.harness, payload_of(stdin or sys.stdin), home=home, seconds=args.seconds,
                               limit=args.limit)
    except Exception as exc:  # never fail the session
        output, line = None, {'at': round(time.time(), 3), 'harness': args.harness,
                              'error': f'{type(exc).__name__}: {exc}'[:300]}
    if not args.no_log:
        log(home, line)
    if output is not None:
        stdout.write(json.dumps(output))
        stdout.flush()
    return 0


if __name__ == '__main__':
    sys.exit(main())
