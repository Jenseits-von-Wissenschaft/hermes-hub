"""Harness models (HB7, hermes-hub 0.12.0): a coding harness as an ordinary model of a Hermes chat.

The user picks "Opus 5.5 in Claude Code" under the provider "Hermes hub" in Hermes's model menu, and that harness is
the chat's model, as any other model is (the user, Dec 8: "it acts like a normal model ... gets Hermes priors,
skills, plugins and memory", and no Kanban job). The provider plugin (``plugin/hermes-hub-models``) hands each of Hermes's
model calls to ``Engine.turn`` here, in the process that runs the chat (the gateway, or ``hermes chat``).

- **Inside the chat's own turn.** The harness CLI is a child of the model call: it starts at once, the user's stop in
  Hermes stops it (its session is kept), and nothing waits on a board, a worker or a poll.
- **Hermes's context, unchanged.** Hermes's system prompt for the chat (SOUL, memory, the skills index, context
  files, a memory provider's block) becomes the harness's appended system prompt on every call, and the user's message
  goes in as Hermes sends it, with the ``<memory-context>`` recall (Hindsight) and what plugins added. Hermes keeps
  the transcript, so its memory provider retains the turn as for any model.
- **Hermes tools as real tool calls.** The tools Hermes offers the chat, less those the harness has itself (shell,
  files, code, web, subagents: ``NATIVE``), are an MCP server ``hermes`` of the run (harness_kit's bridge and proxy).
  When the harness calls one, the call comes back to Hermes as this model's tool call: Hermes runs it with its own
  approvals and hooks and shows it in the chat; the harness waits, and the next model call carries the result back
  (``Turn.answer``). Routing's ``routing_workflow`` is one of them, so the harness is the chat's master as any model.
- **One session per chat**, kept in the harness's own store and continued on the next message (another model of the
  same harness too). A chat that had a Routing orchestrator session of the same harness continues that one
  (``routing_session``). A new session is told what the chat said before; a continued one what was said meanwhile.
- **The guard** (harness_kit ``guard.py``): writing outside the chat's folders, pushing, publishing, sudo,
  system-wide installs and account or config changes are refused, as for routing's orchestrator turns (the user's
  choice, Dec 8; asking in the chat instead is a later slice).
- **A turn ends with its reply.** After the harness's result its input closes; whatever it left running in the
  background is stopped ``EXIT_GRACE_SECONDS`` later (routing 1.36.1's lesson).

Only Claude Code for now (``HARNESSES``); routing's orchestrator keeps the other harnesses until they move here.
"""
import base64
import hashlib
import json
import logging
import os
import queue
import re
import secrets
import shutil
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

from .harness_kit import guard as guard_kit
from .harness_kit import places
from .harness_kit import server as kit

log = logging.getLogger(__name__)

PROVIDER = 'hermes-hub'
DATA = Path('plugin-data') / 'hermes-hub' / 'models'
CATALOG = Path('plugin-data') / 'hermes-hub' / 'models.json'  # the menu, and the harnesses served (routing reads it)
SESSIONS = 'sessions.json'
ROUTING_CATALOG = Path('plugin-data') / 'agent-routing' / 'orchestrator-models.json'
ROUTING_LEDGER = Path('plugin-data') / 'agent-routing' / 'ledger.db'
ROUTING_FOLDERS = Path('plugin-data') / 'agent-routing' / 'orchestrators'
HARNESSES = {'claude-code': 'Claude Code'}
DEFAULT_ROUTES = (('claude-code', 'claude-opus-5-5'), ('claude-code', 'claude-sonnet-5-5'))
CLAUDE_EFFORTS = ('low', 'medium', 'high', 'xhigh', 'max')
HERMES_EFFORTS = {'ultra': 'max', 'minimal': 'low', 'none': 'low'}  # Hermes's effort menu has levels Claude lacks
# Hermes tools the harness has itself: never served, the harness uses its own.
NATIVE = frozenset({'terminal', 'process', 'read_file', 'write_file', 'patch', 'search_files', 'execute_code',
                    'delegate_task', 'web_search', 'web_extract'})
# The only variables a harness inherits. Provider keys from Hermes's .env stay out: they would switch the harness off
# the user's own sign-in (routing's PASS_ENV).
PASS_ENV = ('HOME', 'USER', 'LOGNAME', 'PATH', 'SHELL', 'LANG', 'LC_ALL', 'LC_CTYPE', 'TMPDIR', 'TERM', 'TZ',
            'XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'XDG_CACHE_HOME', 'XDG_STATE_HOME', 'CLAUDE_CONFIG_DIR')
COMPACT_WINDOW = 200_000  # tokens of history the harness keeps before it summarises (routing 1.34.0)
CALL_SECONDS = 900  # how long a Hermes tool call may take (an approval, image generation); the proxy's own limit
EXIT_GRACE_SECONDS = 30
HEARTBEAT_SECONDS = 30
IDLE_SECONDS = 1800  # a turn nobody has read for this long (Hermes gave up between tool calls) is stopped
TOOL_BATCH_SECONDS = 0.3  # tool calls the harness makes together come back to Hermes together
EARLIER_CHARS = 40_000
KEEP_RUNS = 40
SIDE_SECONDS = 180  # a side job (title, compression) answers within this
SIDE_CHARS = 400_000
REVIEW_PROMPT = 'Review the conversation above and '  # Hermes's background reviews (agent/background_review.py)
REVIEW_REPLY = "Nothing to save from this chat's model: its work runs in a harness session, which keeps its own record."
WORDS = {'gpt': 'GPT', 'deepseek': 'DeepSeek', 'glm': 'GLM'}
CLAUDE_ALLOWED = ('Read', 'Glob', 'Grep', 'TodoWrite', 'Write', 'Edit', 'MultiEdit', 'NotebookEdit', 'Bash',
                  'WebSearch', 'WebFetch', 'Agent', 'Skill', 'mcp__hermes')
HERMES_PREFIX = 'mcp__hermes__'


# --- the menu ---------------------------------------------------------------------------------------------------

def model_name(model):
    """'claude-opus-5-5' -> 'Opus 5.5' (routing's orchestrator names them the same way)."""
    words = model.removeprefix('claude-').replace('-', ' ').split()
    if len(words) > 2 and words[-1].isdigit() and words[-2].isdigit():
        words = words[:-2] + [f'{words[-2]}.{words[-1]}']
    return ' '.join(WORDS.get(w, w.capitalize() if w.isalpha() else w[:1].upper() + w[1:]) for w in words) or model


def menu_id(label):
    """Hermes refuses a model id with a space: 'Opus 5.5 in Claude Code' -> 'Opus-5.5-in-Claude-Code'."""
    return '-'.join(label.split())


def routes(home):
    """The harness models the menu lists: the user's model map as agent-routing wrote it (its harness routes, with
    their efforts), for the harnesses served here; without routing, Opus and Sonnet in Claude Code."""
    rows = []
    try:
        data = json.loads((Path(home) / ROUTING_CATALOG).read_text())
    except (OSError, ValueError):
        data = {}
    for row in data.get('routes') or [] if isinstance(data, dict) else []:
        harness, _, model = str((row or {}).get('route') or '').partition('/')
        if harness in HARNESSES and model and row.get('id'):
            rows.append({'id': str(row['id']), 'label': str(row.get('label') or row['id']), 'harness': harness,
                         'model': model, 'efforts': [e for e in row.get('efforts') or [] if e],
                         'default_effort': row.get('default_effort')})
    if not rows:
        for harness, model in DEFAULT_ROUTES:
            label = f'{model_name(model)} in {HARNESSES[harness]}'
            rows.append({'id': menu_id(label), 'label': label, 'harness': harness, 'model': model,
                         'efforts': list(CLAUDE_EFFORTS), 'default_effort': 'high'})
    return rows


def write_catalog(home):
    """The menu for the provider plugin, and the harnesses served here (agent-routing leaves them out of its own)."""
    path = Path(home) / CATALOG
    data = {'harnesses': sorted(HARNESSES), 'routes': routes(home)}
    try:
        if path.is_file() and json.loads(path.read_text()) == data:
            return data
    except (OSError, ValueError):
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, indent=2))
    os.replace(tmp, path)
    return data


def _norm(text):
    return re.sub(r'[\s_-]+', '-', str(text or '').strip().lower())


def resolve(home, model, effort=None):
    """(row, effort) for the model Hermes names, or raises ValueError."""
    wanted = _norm(model)
    for row in routes(home):
        if _norm(row['id']) == wanted or _norm(row['label']) == wanted or _norm(row['model']) == wanted:
            effort = HERMES_EFFORTS.get(str(effort or '').lower(), str(effort or '').lower()) or None
            if effort and row['efforts'] and effort not in row['efforts']:
                effort = None
            return row, effort or row.get('default_effort')
    raise ValueError(f'{model} is not one of the Hermes hub models')


# --- sessions ---------------------------------------------------------------------------------------------------

class Store:
    """Each chat's harness session: {session_id: {harness, session, folder, folders, model, reply, at}}."""

    def __init__(self, home):
        self.path = Path(home) / DATA / SESSIONS
        self.lock = threading.Lock()

    def _read(self):
        try:
            data = json.loads(self.path.read_text())
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def get(self, session_id):
        with self.lock:
            return self._read().get(session_id)

    def put(self, session_id, record):
        with self.lock:
            data = self._read()
            data[session_id] = dict(record, at=round(time.time(), 3))
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix('.tmp')
            tmp.write_text(json.dumps(data, indent=2))
            os.replace(tmp, self.path)

    def update(self, session_id, **fields):
        with self.lock:
            data = self._read()
            if session_id in data:
                data[session_id].update(fields)
                tmp = self.path.with_suffix('.tmp')
                tmp.write_text(json.dumps(data, indent=2))
                os.replace(tmp, self.path)

    def drop(self, session_id):
        with self.lock:
            data = self._read()
            if data.pop(session_id, None) is not None:
                tmp = self.path.with_suffix('.tmp')
                tmp.write_text(json.dumps(data, indent=2))
                os.replace(tmp, self.path)

    def sessions(self):
        """Every harness session a chat here uses (routing keeps these when it sweeps its own)."""
        with self.lock:
            return sorted({str(r.get('session')) for r in self._read().values() if r.get('session')})


def claude_projects():
    root = os.environ.get('CLAUDE_CONFIG_DIR')
    return Path(root) / 'projects' if root else Path.home() / '.claude' / 'projects'


def claude_session_exists(session, folder):
    """Whether Claude Code has this session for this working folder (it keeps sessions per folder)."""
    if not re.fullmatch(r'[0-9A-Za-z-]{1,64}', str(session or '')):
        return False
    keys = {re.sub(r'[^A-Za-z0-9]', '-', str(p)) for p in (Path(folder).absolute(), Path(folder).resolve())}
    return any((claude_projects() / key / f'{session}.jsonl').is_file() for key in keys)


def routing_session(home, session_id, harness):
    """The chat's kept Routing orchestrator session of this harness, if any: {session, folder, folders, from}. The
    orchestrator worked in routing's own folder for it, so the session goes on there."""
    path = Path(home) / ROUTING_LEDGER
    if not path.is_file() or not session_id:
        return None
    rows = []
    for uri in (f'file:{path}?mode=ro', None):
        try:
            db = sqlite3.connect(uri, uri=True, timeout=2) if uri else sqlite3.connect(str(path), timeout=2)
            try:
                rows = db.execute('SELECT orch_id, route_json, harness_session, project FROM orchestrators WHERE '
                                  'session_id=? AND harness_session IS NOT NULL ORDER BY created_at DESC',
                                  (session_id,)).fetchall()
            finally:
                db.close()
            break
        except sqlite3.Error:
            continue
    for orch_id, route_json, session, project in rows:
        try:
            route = json.loads(route_json or '{}')
        except ValueError:
            continue
        folder = Path(home) / ROUTING_FOLDERS / str(orch_id)
        if route.get('provider') == harness and claude_session_exists(session, folder):
            return {'session': session, 'folder': str(folder), 'folders': [p for p in (str(folder), project) if p],
                    'from': f'routing orchestrator {orch_id}'}
    return None


# --- what Hermes sends ------------------------------------------------------------------------------------------

def text_of(content):
    if isinstance(content, str):
        return content
    parts = []
    for part in content or []:
        if isinstance(part, dict):
            if part.get('type') in ('text', 'input_text') or 'text' in part:
                parts.append(str(part.get('text') or ''))
            elif part.get('type') in ('image_url', 'input_image', 'image'):
                parts.append('[image]')
    return ''.join(parts)


def system_of(messages):
    return '\n\n'.join(text_of(m.get('content')) for m in messages
                       if isinstance(m, dict) and m.get('role') in ('system', 'developer')).strip()


def last_user(messages):
    for index in range(len(messages) - 1, -1, -1):
        if isinstance(messages[index], dict) and messages[index].get('role') == 'user':
            return index
    return None


def tool_results(messages):
    """The tool results at the end of the messages: {tool_call_id: text}."""
    found = {}
    for message in reversed(messages):
        if not isinstance(message, dict) or message.get('role') != 'tool':
            break
        if message.get('tool_call_id'):
            found[str(message['tool_call_id'])] = text_of(message.get('content'))
    return found


def is_review(messages):
    index = last_user(messages)
    return index is not None and text_of(messages[index].get('content')).lstrip().startswith(REVIEW_PROMPT)


def digest(text):
    return hashlib.sha256(' '.join(str(text or '').split()).encode()).hexdigest()[:20]


def transcript(messages, limit=EARLIER_CHARS):
    """The chat's words as lines (tool traffic left out), the newest kept when it is long."""
    lines = []
    for message in messages:
        if not isinstance(message, dict) or message.get('role') not in ('user', 'assistant'):
            continue
        said = text_of(message.get('content')).strip()
        if said:
            lines.append(f"{'The user' if message['role'] == 'user' else 'Assistant'}: {said}")
    text = '\n\n'.join(lines)
    return text if len(text) <= limit else '[…]\n' + text[-limit:]


def meanwhile(messages, reply_digest):
    """What the chat said since this harness's last reply (another model answered meanwhile), or ''."""
    index = last_user(messages)
    if index is None or not reply_digest:
        return ''
    for at in range(index - 1, -1, -1):
        message = messages[at]
        if isinstance(message, dict) and message.get('role') == 'assistant' \
                and digest(text_of(message.get('content'))) == reply_digest:
            return transcript(messages[at + 1:index])
    return ''


def user_blocks(content):
    """Claude Code's content blocks for the user's message: text, and images Hermes attached."""
    if isinstance(content, str):
        return [{'type': 'text', 'text': content}]
    blocks = []
    for part in content or []:
        if not isinstance(part, dict):
            continue
        kind = part.get('type')
        if kind in ('text', 'input_text') and part.get('text'):
            blocks.append({'type': 'text', 'text': str(part['text'])})
        elif kind in ('image_url', 'input_image'):
            url = part.get('image_url')
            url = url.get('url') if isinstance(url, dict) else url
            match = re.match(r'data:(image/[\w.+-]+);base64,(.+)', str(url or ''), re.S)
            if match:
                blocks.append({'type': 'image', 'source': {'type': 'base64', 'media_type': match.group(1),
                                                           'data': match.group(2)}})
            elif str(url or '').startswith('http'):
                blocks.append({'type': 'image', 'source': {'type': 'url', 'url': str(url)}})
    return blocks or [{'type': 'text', 'text': text_of(content)}]


def served_tools(tools):
    """The Hermes tools the harness gets: what Hermes offers the chat, less what the harness has itself."""
    found = {}
    for tool in tools or []:
        function = tool.get('function') if isinstance(tool, dict) else None
        name = str((function or {}).get('name') or '')
        if not name or name in NATIVE or len(HERMES_PREFIX) + len(name) > 64:
            continue
        found[name] = {'name': name, 'description': str(function.get('description') or ''),
                       'inputSchema': function.get('parameters') or {'type': 'object', 'properties': {}}}
    return found


# --- Claude Code ------------------------------------------------------------------------------------------------

def _detail(name, args):
    args = args if isinstance(args, dict) else {}
    for key in ('command', 'file_path', 'path', 'pattern', 'url', 'query', 'description', 'prompt'):
        if args.get(key):
            return ': ' + ' '.join(str(args[key]).split())[:140]
    return ''


class ClaudeStream:
    """Events from Claude Code's stream-json (with partial messages): ('text'|'thinking', piece), ('session', id),
    ('result', info). The main agent's words stream as they come; subagents' messages and every tool the harness runs
    itself are thinking; its calls of Hermes tools come back through the bridge instead."""

    def __init__(self):
        self.current, self.streamed, self.fresh, self.shown, self.thought = None, set(), False, False, False

    def _text(self, piece):
        out = []
        if self.fresh and self.shown:
            out.append(('text', '\n\n'))
        self.fresh, self.shown = False, True
        out.append(('text', piece))
        return out

    def feed(self, line):
        try:
            message = json.loads(line)
        except ValueError:
            return []
        if not isinstance(message, dict):
            return []
        kind = message.get('type')
        if kind == 'system' and message.get('subtype') == 'init' and message.get('session_id'):
            return [('session', str(message['session_id']))]
        sub = message.get('parent_tool_use_id')
        if kind == 'stream_event' and not sub:
            event = message.get('event') if isinstance(message.get('event'), dict) else {}
            if event.get('type') == 'message_start':
                self.current = (event.get('message') or {}).get('id')
                self.fresh = True
                return []
            if event.get('type') == 'content_block_start' and (event.get('content_block') or {}).get('type') == \
                    'thinking' and self.thought:
                return [('thinking', '\n\n')]
            if event.get('type') == 'content_block_delta':
                delta = event.get('delta') if isinstance(event.get('delta'), dict) else {}
                if delta.get('type') == 'text_delta' and delta.get('text'):
                    self.streamed.add(self.current)
                    return self._text(delta['text'])
                if delta.get('type') == 'thinking_delta' and delta.get('thinking'):
                    self.streamed.add(self.current)
                    self.thought = True
                    return [('thinking', delta['thinking'])]
            return []
        if kind == 'assistant' and isinstance(message.get('message'), dict):
            body = message['message']
            streamed = body.get('id') in self.streamed and not sub
            if not streamed and not sub:
                self.fresh = True
            out = []
            for block in body.get('content') or []:
                if not isinstance(block, dict):
                    continue
                if block.get('type') == 'text' and str(block.get('text') or '').strip():
                    if sub:
                        out.append(('thinking', f"↳ {' '.join(block['text'].split())[:600]}\n"))
                    elif not streamed:
                        out += self._text(block['text'])
                elif block.get('type') == 'thinking' and str(block.get('thinking') or '').strip() and not streamed:
                    out.append(('thinking', ('↳ ' if sub else '') + block['thinking'].strip() + '\n'))
                elif block.get('type') == 'tool_use':
                    name = str(block.get('name') or '')
                    if not name.startswith(HERMES_PREFIX):
                        out.append(('thinking', f"{'↳ ' if sub else ''}→ {name}{_detail(name, block.get('input'))}\n"))
            return out
        if kind == 'result':
            usage = message.get('usage') if isinstance(message.get('usage'), dict) else {}
            ok = message.get('subtype') == 'success' and not message.get('is_error')
            return [('result', {'ok': ok, 'text': str(message.get('result') or ''), 'usage': usage,
                                'cost': message.get('total_cost_usd'), 'session': message.get('session_id')})]
        return []


def claude_message(blocks):
    return json.dumps({'type': 'user', 'message': {'role': 'user', 'content': blocks}, 'parent_tool_use_id': None,
                       'session_id': ''}) + '\n'


# --- a turn -----------------------------------------------------------------------------------------------------

class StartError(Exception):
    pass


class Pending:
    def __init__(self, name, arguments):
        self.id = 'call_hub_' + secrets.token_hex(8)
        self.name, self.arguments = name, arguments if isinstance(arguments, dict) else {}
        self.done, self.result = threading.Event(), None


def descendants(pid):
    """Every process below ``pid``, deepest first (a harness starts its shells in sessions of their own)."""
    try:
        listing = subprocess.run(['ps', '-A', '-o', 'pid=,ppid='], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    children = {}
    for line in listing.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            children.setdefault(int(parts[1]), []).append(int(parts[0]))
    found, todo = [], [pid]
    while todo:
        for child in children.get(todo.pop(), ()):
            found.append(child)
            todo.append(child)
    return found[::-1]


def stop_process(process, grace=(5, 5)):
    """Interrupt the harness (its session is kept), then end it and whatever it left running."""
    left = descendants(process.pid)
    for sig, seconds in ((signal.SIGINT, grace[0]), (signal.SIGTERM, grace[1]), (signal.SIGKILL, 2)):
        if process.poll() is not None:
            break
        try:
            os.killpg(process.pid, sig)
        except OSError:
            break
        try:
            process.wait(seconds)
        except subprocess.TimeoutExpired:
            continue
    for pid in left:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass


class Turn:
    """One user message's run of the harness, across the model calls its Hermes tool calls take."""

    def __init__(self, session_id, key, label):
        self.session_id, self.key, self.label = session_id, key, label
        self.events, self.held = queue.Queue(), []
        self.pending, self.answered = {}, set()
        self.state = 'running'  # running | awaiting (Hermes runs its tool calls) | done | stopped
        self.process = self.bridge = None
        self.run_dir = None
        self.lock = threading.Lock()
        self.touched = time.time()
        self.segment = []  # the text since the last tool call: the reply Hermes stores last
        self.on_done = None

    def live(self):
        return self.state in ('running', 'awaiting')

    def hermes_call(self, name, arguments):
        """The harness called a Hermes tool (a bridge thread): it waits until Hermes has run it."""
        call = Pending(name, arguments)
        with self.lock:
            if not self.live():
                return json.dumps({'error': 'hermes: the chat turn this call belonged to has ended'})
            self.pending[call.id] = call
        self.events.put(('tool', call))
        if not call.done.wait(CALL_SECONDS):
            with self.lock:
                self.pending.pop(call.id, None)
            return json.dumps({'error': 'hermes: Hermes did not run this tool call in time'})
        return call.result

    def answer(self, results):
        """Give the harness Hermes's results; returns how many were its waiting calls."""
        matched = 0
        with self.lock:
            for call_id, text in results.items():
                call = self.pending.pop(call_id, None)
                if call is not None:
                    call.result = text if text.strip() else '(no output)'
                    call.done.set()
                    self.answered.add(call_id)
                    matched += 1
            if matched and self.state == 'awaiting':
                self.state = 'running'
        return matched

    def next_event(self, timeout):
        if self.held:
            return self.held.pop(0)
        return self.events.get(timeout=timeout)

    def stop(self, reason):
        with self.lock:
            if not self.live():
                return
            self.state = 'stopped'
            for call in self.pending.values():
                call.result = json.dumps({'error': f'hermes: {reason}'})
                call.done.set()
            self.pending.clear()
        process = self.process
        if process is not None:
            threading.Thread(target=stop_process, args=(process,), daemon=True).start()

    def finished(self, info):
        """The harness gave its result: the turn is over; its input closes so it exits, and what it left running in
        the background is stopped a little later."""
        with self.lock:
            if self.state != 'stopped':
                self.state = 'done'
        process = self.process
        if process is not None and process.stdin is not None:
            try:
                process.stdin.close()
            except OSError:
                pass

        def linger():
            time.sleep(EXIT_GRACE_SECONDS)
            if process is not None and process.poll() is None:
                stop_process(process)
        if process is not None:
            threading.Thread(target=linger, daemon=True).start()
        if callable(self.on_done):
            self.on_done(self, info)


# --- the engine -------------------------------------------------------------------------------------------------

class Engine:
    def __init__(self, home, *, binary=None, now=time.time):
        self.home = Path(home)
        self.store = Store(home)
        self.turns = {}
        self.lock = threading.Lock()
        self.binary = binary
        self.now = now
        threading.Thread(target=self._reap, name='hermes-hub-models', daemon=True).start()

    def _reap(self):
        while True:
            time.sleep(60)
            with self.lock:
                idle = [t for t in self.turns.values() if t.live() and time.time() - t.touched > IDLE_SECONDS]
            for turn in idle:
                turn.stop('nobody read this turn for half an hour')

    # pieces: ('text'|'thinking', str), ('tool_calls', [(id, name, arguments json)]), ('usage', dict), ('stop', None)
    def turn(self, *, model, messages, tools=None, effort=None, info=None):
        info = info or {}
        messages = [m for m in messages or [] if isinstance(m, dict)]
        session_id = str(info.get('session_id') or '')
        if not session_id:
            yield 'text', 'Hermes hub: Hermes named no chat for this model call, so nothing ran.'
            yield 'stop', None
            return
        if is_review(messages):
            yield 'text', REVIEW_REPLY
            yield 'stop', None
            return
        results = tool_results(messages)
        index = last_user(messages)
        key = digest(f"{index}:{text_of(messages[index].get('content')) if index is not None else ''}")
        with self.lock:
            current = self.turns.get(session_id)
            turn = None
            if current is not None and current.live():
                if results and (current.answer(results) or set(results) <= current.answered):
                    turn = current  # Hermes ran the harness's tool calls (or retried that call): it goes on
                elif not results and current.key == key:
                    turn = current  # Hermes retried this message's call: the same run
                else:
                    current.stop('the user sent a new message')
        if turn is None:
            try:
                turn = self._start(session_id, model, effort, messages, tools, info, key)
            except StartError as exc:
                yield 'text', f'Hermes hub: {exc}'
                yield 'stop', None
                return
            with self.lock:
                self.turns[session_id] = turn
        yield from self._drain(turn)

    def _drain(self, turn):
        turn.segment = []
        last, started, ended = time.time(), time.time(), False
        try:
            while True:
                turn.touched = time.time()
                try:
                    event = turn.next_event(1.0)
                except queue.Empty:
                    if not turn.live():
                        ended = True
                        yield 'text', f'Hermes hub: {turn.label} stopped before it replied.'
                        yield 'stop', None
                        return
                    if time.time() - last >= HEARTBEAT_SECONDS:
                        last = time.time()
                        yield 'thinking', f'· still working ({int(time.time() - started)} s)\n'
                    continue
                last = time.time()
                kind = event[0]
                if kind in ('text', 'thinking'):
                    if kind == 'text':
                        turn.segment.append(event[1])
                    yield event
                elif kind == 'tool':
                    calls, until = [event[1]], time.time() + TOOL_BATCH_SECONDS
                    while time.time() < until:
                        try:
                            more = turn.events.get(timeout=max(0.0, until - time.time()))
                        except queue.Empty:
                            break
                        if more[0] == 'tool':
                            calls.append(more[1])
                        else:
                            turn.held.append(more)
                            break
                    with turn.lock:
                        if turn.state == 'running':
                            turn.state = 'awaiting'
                    ended = True
                    yield 'tool_calls', [(c.id, c.name, json.dumps(c.arguments)) for c in calls]
                    yield 'stop', None
                    return
                elif kind == 'result':
                    info = event[1]
                    ended = True
                    turn.finished(info)
                    if not info['ok'] and not turn.segment:
                        yield 'text', f"Hermes hub: {turn.label} stopped with an error: {info['text'][:500]}"
                    yield 'usage', info.get('usage') or {}
                    yield 'stop', None
                    return
                elif kind == 'exit':
                    ended = True
                    with turn.lock:
                        was = turn.state
                        if turn.live():
                            turn.state = 'done'
                    if was != 'stopped':
                        yield 'text', (f'Hermes hub: {turn.label} ended (exit code {event[1]}) before it replied.'
                                       + _tail(turn.run_dir))
                    yield 'stop', None
                    return
        finally:
            if not ended:  # Hermes closed the stream: the user stopped this turn
                turn.stop('the user stopped this turn')

    def _start(self, session_id, model, effort, messages, tools, info, key):
        try:
            row, effort = resolve(self.home, model, effort)
        except ValueError as exc:
            raise StartError(str(exc)) from None
        binary = self.binary or shutil.which('claude') or shutil.which('claude', path=_path_with_local())
        if not binary:
            raise StartError('Claude Code (`claude`) is not installed or not on PATH, so nothing ran.')
        label = row['label']
        chat_folder = self._chat_folder(session_id, info.get('folder'))
        record = self.store.get(session_id)
        adopted = None
        if record is None or record.get('harness') != row['harness']:
            adopted = routing_session(self.home, session_id, row['harness'])
        if adopted:
            record = {'harness': row['harness'], 'session': adopted['session'], 'folder': adopted['folder'],
                      'folders': adopted['folders'] + [chat_folder], 'from': adopted['from']}
        resume = bool(record and record.get('harness') == row['harness'] and record.get('session')
                      and claude_session_exists(record['session'], record.get('folder') or chat_folder))
        if resume:
            folder = record['folder']
            folders = list(dict.fromkeys((record.get('folders') or [folder]) + [chat_folder]))
            harness_session = record['session']
        else:
            folder, folders = chat_folder, [chat_folder]
            harness_session = _uuid()
        index = last_user(messages)
        if index is None:
            raise StartError('there is no message from the user to answer.')
        earlier = '' if resume else transcript(messages[:index])
        since = meanwhile(messages, (record or {}).get('reply')) if resume and not adopted else ''
        blocks = user_blocks(messages[index].get('content'))
        if earlier or since:
            head = (f"Earlier in this chat, before you took it over (Hermes's record):\n\n{earlier}" if earlier
                    else f'Since your last reply the chat went on with another model:\n\n{since}')
            blocks = [{'type': 'text', 'text': head + "\n\nThe user's new message:\n\n"}] + blocks
        run_dir = self._run_dir(session_id)
        evidence = run_dir / 'evidence.jsonl'
        turn = Turn(session_id, key, label)
        turn.run_dir = run_dir
        served = served_tools(tools)
        bridge = kit.Bridge(f'hub-{session_id[-12:]}', [], run_dir, str(evidence), label='hermes', subject='chat',
                            scope='this Hermes chat', prefix='hk-m-', call_prefix='hub-model',
                            local={name: {'definition': definition,
                                          'run': (lambda args, name=name: turn.hermes_call(name, args))}
                                   for name, definition in served.items()})
        proxy = bridge.start()
        spec_path = run_dir / kit.SPEC_NAME
        spec = json.loads(spec_path.read_text())
        spec['instructions'] = (f"Hermes's tools for this chat ({', '.join(served) or 'none'}). Each call goes back "
                                'to Hermes, which runs it with its own rules and shows it in the chat.')
        spec_path.write_text(json.dumps(spec))
        turn.bridge = bridge
        rules = guard_kit.grant(folders, evidence, where='in this Hermes chat')
        (run_dir / 'guard.json').write_text(json.dumps(rules))
        settings = {'hooks': {'PreToolUse': [{'matcher': '*', 'hooks': [
            {'type': 'command', 'command': sys.executable, 'args': [str(Path(guard_kit.__file__)),
                                                                    str(run_dir / 'guard.json')],
             'timeout': 30, 'onFailure': 'block'}]}]},
            'permissions': {'allow': list(CLAUDE_ALLOWED)}}
        (run_dir / 'claude-settings.json').write_text(json.dumps(settings, indent=2))
        (run_dir / 'claude-mcp.json').write_text(json.dumps({'mcpServers': {'hermes': places.claude_server(proxy)}},
                                                            indent=2))
        system = '\n\n'.join(p for p in (system_of(messages), hub_lines(label, folder, folders)) if p)
        argv = [binary, '-p', '--input-format', 'stream-json', '--output-format', 'stream-json', '--verbose',
                '--include-partial-messages', '--model', row['model'], '--permission-mode', 'dontAsk',
                '--permission-prompts', 'none', '--allowedTools', ','.join(CLAUDE_ALLOWED),
                '--settings', str(run_dir / 'claude-settings.json'), '--setting-sources', 'project,local',
                '--strict-mcp-config', '--mcp-config', str(run_dir / 'claude-mcp.json'),
                '--append-system-prompt', system]
        if effort:
            argv += ['--effort', effort]
        argv += ['--resume', harness_session] if resume else ['--session-id', harness_session]
        env = {name: os.environ[name] for name in PASS_ENV if name in os.environ}
        env.update({'CLAUDE_CODE_DISABLE_AUTO_MEMORY': '1', 'CLAUDE_CODE_AUTO_COMPACT_WINDOW': str(COMPACT_WINDOW),
                    'MCP_TIMEOUT': '30000', 'MCP_TOOL_TIMEOUT': str(CALL_SECONDS * 1000)})
        if effort:
            env['CLAUDE_CODE_EFFORT_LEVEL'] = effort
        Path(folder).mkdir(parents=True, exist_ok=True)
        (run_dir / 'start.json').write_text(json.dumps({
            'session_id': session_id, 'route': f"{row['harness']}/{row['model']}", 'effort': effort,
            'harness_session': harness_session, 'resumed': resume, 'adopted': (adopted or {}).get('from'),
            'folder': folder, 'folders': folders, 'tools': sorted(served), 'system_chars': len(system),
            'earlier_chars': len(earlier), 'meanwhile_chars': len(since)}, indent=2))
        try:
            process = subprocess.Popen(argv, cwd=folder, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=open(run_dir / 'stderr.log', 'ab'), start_new_session=True)
        except OSError as exc:
            bridge.stop()
            raise StartError(f'{label} could not start: {exc}') from None
        turn.process = process
        self.store.put(session_id, {'harness': row['harness'], 'session': harness_session, 'folder': folder,
                                    'folders': folders, 'model': row['model'], 'reply': (record or {}).get('reply'),
                                    'from': (record or {}).get('from')})
        turn.on_done = self._done
        try:
            process.stdin.write(claude_message(blocks).encode())
            process.stdin.flush()
        except OSError:
            pass
        threading.Thread(target=self._read, args=(turn,), name='hermes-hub-model-run', daemon=True).start()
        return turn

    def side_job(self, *, model, messages, effort=None):
        """One of Hermes's side jobs, which Hermes sends to the chat's own model as for any model: a chat title,
        compression, a session-search summary, an image description. A one-off run of the harness with no tools,
        no Hermes context and no kept session, at low effort unless Hermes asks for more. (text, usage); StartError
        when nothing came back."""
        try:
            row, effort = resolve(self.home, model, effort or 'low')
        except ValueError as exc:
            raise StartError(str(exc)) from None
        binary = self.binary or shutil.which('claude') or shutil.which('claude', path=_path_with_local())
        if not binary:
            raise StartError('Claude Code (`claude`) is not installed or not on PATH.')
        rest = [m for m in messages or [] if m.get('role') != 'system']
        if len(rest) == 1 and rest[0].get('role') == 'user':
            blocks = user_blocks(rest[0].get('content'))
        else:
            blocks = [{'type': 'text', 'text': transcript(rest, limit=SIDE_CHARS)}]
        folder = self.home / DATA / 'side'
        folder.mkdir(parents=True, exist_ok=True)
        argv = [binary, '-p', '--input-format', 'stream-json', '--output-format', 'stream-json', '--verbose',
                '--model', row['model'], '--tools', '', '--no-session-persistence', '--disable-slash-commands',
                '--strict-mcp-config', '--setting-sources', 'project,local', '--permission-mode', 'dontAsk']
        system = system_of(messages)
        if system:
            argv += ['--system-prompt', system]
        if effort:
            argv += ['--effort', effort]
        env = {name: os.environ[name] for name in PASS_ENV if name in os.environ}
        env['CLAUDE_CODE_DISABLE_AUTO_MEMORY'] = '1'
        try:
            process = subprocess.Popen(argv, cwd=folder, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError as exc:
            raise StartError(f"{row['label']} could not start: {exc}") from None
        try:
            out, _ = process.communicate(claude_message(blocks).encode(), timeout=SIDE_SECONDS)
        except subprocess.TimeoutExpired:
            stop_process(process)
            raise StartError(f"{row['label']} did not answer within {SIDE_SECONDS} s.") from None
        parser, text, usage, ok = ClaudeStream(), [], {}, False
        for line in out.decode(errors='replace').splitlines():
            for kind, piece in parser.feed(line):
                if kind == 'text':
                    text.append(piece)
                elif kind == 'result':
                    usage, ok = piece.get('usage') or {}, piece.get('ok')
                    if ok and not text and piece.get('text'):
                        text.append(piece['text'])
        if not ok or not text:
            raise StartError(f"{row['label']} gave no answer.")
        return ''.join(text), usage

    def _done(self, turn, info):
        self.store.update(turn.session_id, reply=digest(''.join(turn.segment)))

    def _read(self, turn):
        parser = ClaudeStream()
        process = turn.process
        try:
            with open(turn.run_dir / 'stream.jsonl', 'ab', buffering=0) as raw:
                for line in iter(process.stdout.readline, b''):
                    raw.write(line)
                    for event in parser.feed(line.decode('utf-8', 'replace')):
                        if event[0] != 'session':
                            turn.events.put(event)
        except (OSError, ValueError):
            pass
        code = process.wait()
        turn.events.put(('exit', code))
        if turn.bridge is not None:
            turn.bridge.stop()

    def _chat_folder(self, session_id, folder):
        home = str(Path.home())
        if folder and str(folder) != home and Path(str(folder)).is_dir():
            return str(Path(str(folder)).resolve())
        path = self.home / DATA / 'chats' / re.sub(r'[^A-Za-z0-9-]', '-', session_id[-24:])
        path.mkdir(parents=True, exist_ok=True)
        return str(path.resolve())

    def _run_dir(self, session_id):
        root = self.home / DATA / 'runs'
        root.mkdir(parents=True, exist_ok=True)
        runs = sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime)
        for old in runs[:-KEEP_RUNS]:
            shutil.rmtree(old, ignore_errors=True)
        path = root / f"{time.strftime('%Y%m%dT%H%M%S')}-{session_id[-8:]}-{secrets.token_hex(2)}"
        path.mkdir(parents=True)
        return path

    def forget(self, session_ids):
        """Chats Hermes deleted: their harness sessions go from the record (the harness keeps its own files)."""
        for session_id in session_ids:
            with self.lock:
                turn = self.turns.pop(session_id, None)
            if turn is not None:
                turn.stop('the chat was deleted')
            self.store.drop(session_id)


def hub_lines(label, folder, folders):
    return '\n'.join((
        f"You are the model of the user's Hermes chat, running in {label.split(' in ', 1)[-1]}. The instructions "
        "above are Hermes's own for this chat: follow them as its model would.",
        "Hermes's tools are on your `hermes` MCP server (mcp__hermes__<name>). Where those instructions name a Hermes "
        'tool (memory, skill_view, session_search, todo, clarify…), call that one; each call goes back to Hermes, '
        'which runs it with its own rules and shows it in the chat. Use your own tools for files, the shell and the web.',
        f"Work in {folder}. Writing outside {', '.join(folders)}, pushing, publishing, sudo, system-wide installs and "
        'account or config changes are refused: the user does those themselves.',
        'Your final message is your reply in the chat. Anything you leave running in the background is stopped when '
        'you finish and will not wake you; to wait for something, say what you are waiting for and finish.',
    ))


def _tail(run_dir, lines=4):
    try:
        text = (Path(run_dir) / 'stderr.log').read_text(errors='replace').strip().splitlines()[-lines:]
    except (OSError, TypeError):
        return ''
    return ('\n\n' + '\n'.join(text)[-600:]) if text else ''


def _uuid():
    import uuid
    return str(uuid.uuid4())


def _path_with_local():
    return os.pathsep.join([os.environ.get('PATH', ''), str(Path.home() / '.local' / 'bin')])


# --- wiring: one engine per process, Hermes's request middleware ------------------------------------------------

_ENGINE = None
_ENGINE_LOCK = threading.Lock()
CTX = None


def hermes_home():
    try:
        from hermes_constants import get_hermes_home
        return Path(get_hermes_home())
    except Exception:
        return Path(os.environ.get('HERMES_HOME') or Path.home() / '.hermes')


def engine():
    global _ENGINE
    with _ENGINE_LOCK:
        if _ENGINE is None:
            _ENGINE = Engine(hermes_home())
        return _ENGINE


def attach():
    """Give the provider plugin this process's engine and menu. False when the provider is not installed."""
    try:
        from providers import get_provider_profile
        profile = get_provider_profile(PROVIDER)
    except Exception:
        return False
    if profile is None:
        return False
    home = hermes_home()
    try:
        profile.turn_handler = engine().turn
        profile.side_handler = engine().side_job
        profile.routes_source = lambda: routes(home)
    except Exception:
        return False
    return True


def llm_request(**payload):
    """Hermes's llm_request middleware: a model call on the hub's provider gets the chat it is for."""
    if payload.get('provider') != PROVIDER:
        return None
    try:
        attach()
        folder = None
        try:
            folder = CTX.session_cwd() if CTX is not None and hasattr(CTX, 'session_cwd') else None
        except Exception:
            folder = None
        request = payload.get('request') or {}
        metadata = dict(request.get('metadata') or {})
        metadata['hermes_hub'] = {'session_id': payload.get('session_id'), 'platform': payload.get('platform'),
                                  'folder': str(folder) if folder else None}
        return {'request': dict(request, metadata=metadata), 'source': 'hermes-hub',
                'reason': 'a harness model call names its chat'}
    except Exception as exc:
        log.debug('hermes-hub: model call not prepared: %s', exc)
        return None


def register(ctx):
    """Called from the plugin's register: the middleware, the menu file, and chats Hermes deletes."""
    global CTX
    CTX = ctx
    try:
        ctx.register_middleware('llm_request', llm_request)
    except Exception:
        log.debug('hermes-hub: no llm_request middleware in this Hermes', exc_info=True)
    try:
        ctx.register_hook('on_session_delete', on_session_delete)
    except Exception:
        log.debug('hermes-hub: no on_session_delete hook in this Hermes', exc_info=True)
    try:
        write_catalog(hermes_home())
    except Exception:
        log.debug('hermes-hub: harness models menu not written', exc_info=True)
    attach()


def on_session_delete(session_id=None, reason=None, deleted_ids=None, **_):
    """Hermes deleted chats (also when it prunes old ones, not when it archives): their harness sessions leave the
    record. Only in a process that has an engine: the record is a file, and the next turn there reads it."""
    if reason not in ('delete', 'prune'):
        return
    ids = [i for i in (deleted_ids or [session_id]) if isinstance(i, str) and i]
    try:
        engine().forget(ids)
    except Exception:
        log.debug('hermes-hub: deleted chats not forgotten', exc_info=True)
