"""HB4: write-back. The user's hub sessions are kept in their Hermes memory (Hindsight), as Hermes keeps its own chats.

The user's answers on Dec 6 (docs/ROADMAP.md, round 13): only sessions where the hub was on (``sessions.json``: the
user said "use my Hermes hub" there, or the harness is on Always); the conversation itself, the user's messages and
the agent's replies without tool output or thinking, as one document per session that Hindsight pulls facts from;
in the shared bank, tagged ``source:harness``, ``harness:<name>``, ``repo:<folder>`` and ``session:<key>``.

Session-end hooks give 1–3 s (Claude Code, Codex CLI) or do not exist (Antigravity, OpenCode), so a ``Sweeper`` in
the gateway reads each recorded session's transcript where the harness keeps it, every ``SWEEP_SECONDS``, and sends
what is new since its cursor, appended to the session's document (``update_mode: append``). A killed session is kept
up to its last turn. Never written:

- a session recorded before write-back first ran (``since``: earlier ones were setup checks), or turned off in it
  ("stop using my Hermes hub"), or in a harness on Off or left out of ``writeback_harnesses``;
- a session in a folder of ``writeback_skip`` or under routing's own data (routed steps are routing's records);
- secret-looking text (``harness_kit.redact``), tool calls, tool output and thinking.

``forget`` deletes a session's document and never writes it again. Whatever goes wrong is recorded per session and
never stops the gateway.
"""
import json
import logging
import os
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from . import NAME, harnesses, sessions
from .harness_kit import priors
from .harness_kit.redact import redact

log = logging.getLogger(__name__)
DATA = Path('plugin-data') / NAME
STATE = 'writeback.json'
SWEEP_SECONDS = 300
FIRST_SWEEP = 60  # after the gateway starts
MESSAGE_CHARS = 4000  # one message, clipped
SEND_CHARS = 40000  # one session in one sweep; the rest goes in the next
SEND_SECONDS = 15
ALL = tuple(harnesses.HARNESSES)
SKIP_UNDER = ('plugin-data/agent-routing',)
# Text a harness puts in the user's turn that the user did not type.
INJECTED = ('<environment_context', '<user_instructions', '<INSTRUCTIONS', '# AGENTS.md', '<command-', '<local-command',
            '<system-reminder', '<user-prompt-submit-hook', 'Caveat: The messages below', '<task-notification',
            '<bash-input', '<bash-stdout', '<bash-stderr', '<turn_aborted')


def state_path(home):
    return Path(home) / DATA / STATE


def load_state(home):
    try:
        value = json.loads(state_path(home).read_text())
    except (OSError, ValueError):
        value = {}
    if not isinstance(value, dict):
        value = {}
    value.setdefault('sessions', {})
    return value


def save_state(home, state):
    target = state_path(home)
    target.parent.mkdir(parents=True, exist_ok=True)
    spare = target.with_name(f'.{target.name}.{os.getpid()}')
    spare.write_text(json.dumps(state, indent=1))
    os.replace(spare, target)


def document_id(session):
    return 'harness-' + session.replace(':', '-')


# --- reading a transcript where the harness keeps it ---------------------------------------------------------------

def _message(role, text, at=None):
    text = str(text or '').strip()
    if not text or role == 'user' and text.startswith(INJECTED):
        return None
    return {'role': role, 'text': text, 'at': at}


def _jsonl(path):
    path = Path(path)
    if path.name.endswith('.zst'):
        import compression.zstd as zstd  # Python 3.14, the gateway's
        data = zstd.decompress(path.read_bytes()).decode('utf-8', 'replace')
    else:
        data = path.read_text(errors='replace')
    for line in data.splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            yield item


def _texts(blocks, kinds):
    return '\n'.join(str(b.get('text') or '') for b in blocks if isinstance(b, dict) and b.get('type') in kinds)


def claude_code(path):
    """Claude Code's ``<session>.jsonl``: typed prompts and the agent's text blocks; no sidechains, tools, thinking."""
    found = []
    for item in _jsonl(path):
        if item.get('isSidechain') or item.get('isMeta') or item.get('type') not in ('user', 'assistant'):
            continue
        content = (item.get('message') or {}).get('content')
        if item['type'] == 'user':
            if isinstance(content, list):
                if any(isinstance(b, dict) and b.get('type') == 'tool_result' for b in content):
                    continue
                content = _texts(content, ('text',))
            found.append(_message('user', content, item.get('timestamp')))
        elif isinstance(content, list):
            found.append(_message('agent', _texts(content, ('text',)), item.get('timestamp')))
    return [m for m in found if m]


def codex_cli(path):
    """Codex CLI's rollout: ``response_item`` messages of the user and the assistant; not developer, tools, reasoning."""
    found = []
    for item in _jsonl(path):
        payload = item.get('payload') or {}
        if item.get('type') != 'response_item' or payload.get('type') != 'message':
            continue
        role = {'user': 'user', 'assistant': 'agent'}.get(payload.get('role'))
        if role:
            kinds = ('input_text',) if role == 'user' else ('output_text',)
            found.append(_message(role, _texts(payload.get('content') or [], kinds), item.get('timestamp')))
    return [m for m in found if m]


def antigravity(path):
    """Antigravity's ``transcript.jsonl``: USER_INPUT and PLANNER_RESPONSE steps (not their thinking)."""
    roles = {'USER_INPUT': 'user', 'PLANNER_RESPONSE': 'agent'}
    found = [_message(roles[item['type']], item.get('content') if isinstance(item.get('content'), str) else '',
                      item.get('created_at'))
             for item in _jsonl(path) if item.get('type') in roles]
    return [m for m in found if m]


def opencode(db_path, session_id):
    """OpenCode's ``opencode.db``: the session's user texts and assistant text parts, in order."""
    found = []
    con = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True, timeout=5)
    try:
        rows = con.execute('select type, data, time_created from session_message where session_id = ? order by seq',
                           (session_id,)).fetchall()
    finally:
        con.close()
    for kind, data, created in rows:
        try:
            data = json.loads(data or '{}')
        except ValueError:
            continue
        at = created / 1000 if isinstance(created, (int, float)) and created > 1e11 else created
        if kind == 'user':
            found.append(_message('user', data.get('text'), at))
        elif kind == 'assistant' and isinstance(data.get('content'), list):
            found.append(_message('agent', _texts(data['content'], ('text',)), at))
    return [m for m in found if m]


def transcript(harness, session_id, user_home=None):
    """(the session's messages, or None when its transcript is not found)."""
    root = Path(user_home or Path.home())
    if harness == 'claude-code':
        found = sorted((root / '.claude' / 'projects').glob(f'*/{session_id}.jsonl'), key=lambda p: p.stat().st_mtime)
        return claude_code(found[-1]) if found else None
    if harness == 'codex-cli':
        found = sorted((root / '.codex' / 'sessions').glob(f'**/rollout-*{session_id}.jsonl*'),
                       key=lambda p: p.stat().st_mtime)
        return codex_cli(found[-1]) if found else None
    if harness == 'antigravity':
        path = root / '.gemini' / 'antigravity-cli' / 'brain' / session_id / '.system_generated' / 'logs' / 'transcript.jsonl'
        return antigravity(path) if path.exists() else None
    if harness == 'opencode':
        path = root / '.local' / 'share' / 'opencode' / 'opencode.db'
        return opencode(path, session_id) if path.exists() else None
    return None


# --- sending ---------------------------------------------------------------------------------------------------------

def _when(at):
    """Local time of a message: a Unix time, or an ISO time (UTC 'Z' included); '' when unknown."""
    if isinstance(at, str) and at:
        try:
            at = datetime.fromisoformat(at.replace('Z', '+00:00')).timestamp()
        except ValueError:
            return at.replace('T', ' ')[:16]
    if isinstance(at, (int, float)):
        return time.strftime('%Y-%m-%d %H:%M', time.localtime(at))
    return ''


def lines(messages, label):
    """The messages as the document's text: one paragraph per message, secrets masked, each clipped."""
    out = []
    for m in messages:
        text = redact(m['text'])
        if len(text) > MESSAGE_CHARS:
            text = text[:MESSAGE_CHARS] + ' …[clipped]'
        who = 'User' if m['role'] == 'user' else f'{label} agent'
        stamp = _when(m.get('at'))
        out.append(f"{who}{f' ({stamp})' if stamp else ''}: {text}")
    return '\n\n'.join(out)


def batch(messages, budget=SEND_CHARS):
    """How many of ``messages`` fit in one send (at least one)."""
    used = 0
    for n, m in enumerate(messages):
        used += min(len(m['text']), MESSAGE_CHARS) + 40
        if used > budget and n:
            return n
    return len(messages)


def retain(server, item, *, opener=None, seconds=SEND_SECONDS):
    """One item into the bank, processed in Hindsight's background; returns None, or what went wrong."""
    url, bank = server
    body = json.dumps({'items': [item], 'async': True}).encode()
    request = urllib.request.Request(f'{url}/v1/default/banks/{quote(bank, safe="")}/memories', data=body,
                                     headers={'content-type': 'application/json'}, method='POST')
    try:
        with (opener or urllib.request.urlopen)(request, timeout=seconds) as response:
            response.read()
    except urllib.error.HTTPError as exc:
        return f'Hindsight answered {exc.code}'
    except (OSError, ValueError) as exc:
        return f'Hindsight did not answer ({type(exc).__name__})'
    return None


def delete_document(server, doc, *, opener=None, seconds=SEND_SECONDS):
    url, bank = server
    request = urllib.request.Request(f'{url}/v1/default/banks/{quote(bank, safe="")}/documents/{quote(doc, safe="")}',
                                     method='DELETE')
    try:
        with (opener or urllib.request.urlopen)(request, timeout=seconds) as response:
            response.read()
    except urllib.error.HTTPError as exc:
        return None if exc.code == 404 else f'Hindsight answered {exc.code}'
    except (OSError, ValueError) as exc:
        return f'Hindsight did not answer ({type(exc).__name__})'
    return None


def tags(harness, session, cwd, *extra):
    folder = Path(str(cwd or '')).name or 'unknown'
    return ['source:harness', f'harness:{harness}', f'repo:{folder}', f'session:{session}', *extra]


def item_for(harness, session, cwd, messages):
    label = harnesses.LABELS.get(harness, harness)
    return {'content': lines(messages, label), 'document_id': document_id(session),
            'context': (f'conversation between the user and their {label} coding agent in the project folder {cwd}; '
                        'each paragraph says who spoke'),
            'tags': tags(harness, session, cwd), 'update_mode': 'append',
            'metadata': {'harness': harness, 'session': session, 'cwd': str(cwd or '')[:300]},
            'timestamp': _iso(messages[-1].get('at'))}


def _iso(at):
    if isinstance(at, (int, float)):
        return time.strftime('%Y-%m-%dT%H:%M:%S%z', time.localtime(at))
    return str(at) if at else None


# --- the sweep -------------------------------------------------------------------------------------------------------

class Settings:
    """What the plugin's settings say, read on each sweep (Settings → Plugins → hermes-hub, or the Hub page)."""

    def __init__(self, setting=None, choice=None):
        self.setting = setting or (lambda key: None)
        self.choice = choice or (lambda harness: 'ask')

    def on(self):
        return self.setting('writeback') is not False

    def harnesses(self):
        value = self.setting('writeback_harnesses')
        return list(ALL) if value is None else [h for h in value if h in ALL] if isinstance(value, list) else list(ALL)

    def skip(self):
        value = self.setting('writeback_skip')
        return [str(v).rstrip('/') for v in value if str(v).strip()] if isinstance(value, list) else []


def why_not(entry, settings, since):
    """Why a recorded session is not written now, or None when it is."""
    harness, cwd = entry.get('harness'), str(entry.get('cwd') or '')
    if entry.get('stopped'):
        return 'turned off in the session'
    if float(entry.get('at') or 0) < since:
        return 'recorded before write-back started'
    if harness not in settings.harnesses():
        return 'its harness is not in writeback_harnesses'
    if settings.choice(harness) == 'off':
        return 'its harness is set to Off'
    if any(part in cwd for part in SKIP_UNDER):
        return "routing's own folder"
    if any(cwd == folder or cwd.startswith(folder + '/') for folder in settings.skip()):
        return 'its folder is in writeback_skip'
    return None


def sweep(home, settings, *, server=None, read=transcript, send=retain, now=None):
    """One pass: every recorded session that may be written gets what is new in it. Returns the state."""
    home = Path(home)
    state = load_state(home)
    now = now or time.time()
    state.setdefault('since', round(now, 3))
    if not settings.on():
        save_state(home, state)
        return state
    server = server or priors.hindsight(home)
    for session, entry in sessions.load(home).items():
        mine = state['sessions'].setdefault(session, {'sent': 0})
        if mine.get('forgotten') or why_not(entry, settings, state['since']):
            continue
        harness = entry['harness']
        try:
            messages = read(harness, session.split(':', 1)[1])
        except Exception as exc:  # an unreadable transcript is this session's problem only
            mine['problem'] = f'its transcript could not be read ({type(exc).__name__})'
            continue
        if messages is None:
            mine['problem'] = 'its transcript was not found'
            continue
        new = messages[mine['sent']:]
        if not new:
            mine.pop('problem', None)
            continue
        if server is None:
            mine['problem'] = 'Hindsight is not the memory provider here, or its server is not local'
            continue
        take = new[:batch(new)]
        problem = send(server, item_for(harness, session, entry.get('cwd'), take))
        if problem:
            mine['problem'] = problem
            continue
        mine.update(sent=mine['sent'] + len(take), at=round(now, 3), harness=harness, cwd=str(entry.get('cwd') or ''))
        mine.pop('problem', None)
    save_state(home, state)
    return state


def forget(home, session, *, server=None, delete=delete_document):
    """Delete a session's document and never write it again; returns None, or what went wrong."""
    home = Path(home)
    server = server or priors.hindsight(home)
    if server is None:
        return 'Hindsight is not the memory provider here, or its server is not local'
    problem = delete(server, document_id(session))
    if problem:
        return problem
    state = load_state(home)
    state['sessions'].setdefault(session, {'sent': 0}).update(forgotten=True, sent=0, at=round(time.time(), 3))
    save_state(home, state)
    return None


def saved(home, limit=12):
    """The sessions written so far, newest first: [{'session', 'harness', 'cwd', 'messages', 'at', 'problem'?}]."""
    rows = [{'session': key, 'harness': value.get('harness'), 'cwd': value.get('cwd'), 'messages': value.get('sent', 0),
             'at': value.get('at'), **({'problem': value['problem']} if value.get('problem') else {})}
            for key, value in load_state(home)['sessions'].items() if value.get('sent') and not value.get('forgotten')]
    return sorted(rows, key=lambda row: float(row.get('at') or 0), reverse=True)[:limit]


class Sweeper:
    """The sweep every ``SWEEP_SECONDS`` in the gateway."""

    def __init__(self, home, settings, seconds=SWEEP_SECONDS, first=FIRST_SWEEP):
        self.home, self.settings, self.seconds, self.first = Path(home), settings, seconds, first
        self.stopped = threading.Event()
        state = load_state(self.home)
        if 'since' not in state:  # the first gateway with write-back: sessions recorded before it are never written
            state['since'] = round(time.time(), 3)
            save_state(self.home, state)

    def _run(self):
        self.stopped.wait(self.first)
        while not self.stopped.is_set():
            try:
                sweep(self.home, self.settings)
            except Exception:
                log.exception('hermes-hub: the write-back sweep failed')
            self.stopped.wait(self.seconds)

    def start(self):
        threading.Thread(target=self._run, name='hermes-hub-writeback', daemon=True).start()
        return self

    def stop(self):
        self.stopped.set()
