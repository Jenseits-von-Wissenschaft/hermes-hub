"""Harness models (HB7): a coding harness as an ordinary model of a Hermes chat.

The user picks "Opus 5.5 in Claude Code" (or "GPT 6.2 Sol in Codex CLI", "Gemini … in Antigravity", "DeepSeek Flash
in DeepSeek Harness", "… in OpenCode") under the provider "Hermes hub" in Hermes's model menu, and that harness is the
chat's model, as any other model is (the user, Dec 8: "it acts like a normal model ... gets Hermes priors, skills,
plugins and memory", and no Kanban job). The provider plugin (``plugin/hermes-hub-models``) hands each of Hermes's
model calls to ``Engine.turn`` here, in the process that runs the chat (the gateway, or ``hermes chat``). What is
particular to a harness is its runner (``hub/runners``).

- **Inside the chat's own turn.** The harness CLI is a child of the model call: it starts at once, the user's stop in
  Hermes stops it (its session is kept), and nothing waits on a board, a worker or a poll.
- **Hermes's context, unchanged.** Hermes's system prompt for the chat (SOUL, memory, the skills index, context
  files, a memory provider's block) goes to the harness: as its appended system prompt on every call where the
  harness takes one (Claude Code), else at the start of its session and again when it changes. The user's message
  goes in as Hermes sends it, with the ``<memory-context>`` recall (Hindsight) and what plugins added. Hermes keeps
  the transcript, so its memory provider retains the turn as for any model.
- **Hermes tools as real tool calls.** The tools Hermes offers the chat, less those the harness has itself (shell,
  files, code, web, subagents: ``runners.NATIVE``), are an MCP server ``hermes`` of the run (harness_kit's bridge and
  proxy). When the harness calls one, the call comes back to Hermes as this model's tool call: Hermes runs it with
  its own approvals and hooks and shows it in the chat; the harness waits, and the next model call carries the
  result back (``Turn.answer``).
- **One session per chat and harness**, kept in the harness's own store and continued on the next message (another
  model of the same harness too). A chat that switches harness keeps the other one's session for when it comes back,
  told what was said meanwhile. A chat that had a Routing orchestrator session goes on with it (``adopt``).
- **The guard** (harness_kit ``guard.py``) before every tool call the harness runs, as the user set it per category
  (``guard_<category>``: ask, allow or refuse; ask by default): writing outside the chat's folders, pushing,
  publishing, sudo, system-wide installs, account or config changes. An ask is Hermes's own approval prompt in the
  chat (``hermes_gate``), and every shell command also passes Hermes's own command check, so the harness keeps the
  user's Hermes approval rules (approval mode, allowlist, deny rules, /yolo).
- **A turn ends with its reply.** Whatever the harness left running in the background is stopped
  ``EXIT_GRACE_SECONDS`` later (routing 1.36.1's lesson).
- **Clean-up.** A chat Hermes deletes, or one without a turn for ``KEEP_DAYS``, takes its harness sessions with it.
"""
import contextvars
import hashlib
import json
import logging
import os
import queue
import re
import secrets
import shlex
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from . import runners as harness_runners
from .harness_kit import guard as guard_kit
from .harness_kit import places
from .harness_kit import server as kit
from .runners import LADDER, NATIVE, Run, pretty

log = logging.getLogger(__name__)

PROVIDER = 'hermes-hub'
DATA = Path('plugin-data') / 'hermes-hub' / 'models'
CATALOG = Path('plugin-data') / 'hermes-hub' / 'models.json'  # the menu, and the harnesses served (routing reads it)
SESSIONS = 'sessions.json'
ROUTING_LEDGER = Path('plugin-data') / 'agent-routing' / 'ledger.db'
ROUTING_FOLDERS = Path('plugin-data') / 'agent-routing' / 'orchestrators'
DEFAULT_ROUTES = (('claude-code', 'claude-opus-5-5'), ('claude-code', 'claude-sonnet-5-5'))
HERMES_EFFORTS = {'ultra': 'max', 'minimal': 'low', 'none': 'low'}  # Hermes's levels a harness may lack
CALL_SECONDS = 900  # how long a Hermes tool call may take (an approval, image generation); the proxy's own limit
EXIT_GRACE_SECONDS = 30
HEARTBEAT_SECONDS = 30
IDLE_SECONDS = 1800  # a turn nobody has read for this long (Hermes gave up between tool calls) is stopped
TOOL_BATCH_SECONDS = 0.3  # tool calls the harness makes together come back to Hermes together
EARLIER_CHARS = 40_000
KEEP_RUNS = 40
KEEP_DAYS = 30  # a chat without a turn for this long loses its harness sessions (routing's 30 days, 1.35.0)
CATALOG_SECONDS = 3600  # the menu is listed again this often (some harnesses ask their servers)
SIDE_SECONDS = 180  # a side job (title, compression) answers within this
SIDE_CHARS = 400_000
REVIEW_PROMPT = 'Review the conversation above and '  # Hermes's background reviews (agent/background_review.py)
REVIEW_REPLY = "Nothing to save from this chat's model: its work runs in a harness session, which keeps its own record."
HERMES_PREFIX = 'mcp__hermes__'


# --- the menu ---------------------------------------------------------------------------------------------------

def model_name(model):
    return pretty(model)


def menu_id(label):
    """Hermes refuses a model id with a space: 'Opus 5.5 in Claude Code' -> 'Opus-5.5-in-Claude-Code'."""
    return '-'.join(str(label).split())


def row_of(runner, item):
    label = f"{item.get('label') or pretty(item['model'])} in {runner.title}"
    efforts = [e for e in item.get('efforts') or [] if e]
    return {'id': menu_id(label), 'label': label, 'harness': runner.harness, 'model': item['model'],
            'efforts': efforts, 'default_effort': item.get('default_effort') or runner.default_effort(efforts)}


def default_routes():
    runner = harness_runners.runner('claude-code')
    return [row_of(runner, {'model': model, 'efforts': ['low', 'medium', 'high', 'xhigh', 'max']})
            for _, model in DEFAULT_ROUTES]


def list_routes(setting=None):
    """Every model each installed harness offers (what its CLI lists; OpenCode's own choices, see its runner)."""
    rows, seen = [], set()
    for runner in harness_runners.runners():
        try:
            if not runner.ready():
                continue
            listed = runner.models(setting) if runner.takes_settings else runner.models()
        except Exception:
            log.debug('hermes-hub: %s listed no models', runner.title, exc_info=True)
            continue
        for item in listed or []:
            row = row_of(runner, item)
            if row['id'] not in seen:
                seen.add(row['id'])
                rows.append(row)
    return rows


def routes(home):
    """The menu as last listed (``write_catalog``); Opus and Sonnet in Claude Code before the first listing."""
    try:
        data = json.loads((Path(home) / CATALOG).read_text())
        rows = [row for row in data.get('routes') or [] if isinstance(row, dict) and row.get('id')
                and row.get('harness') in harness_runners.MODULES]
        if rows:
            return rows
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return default_routes()


def write_catalog(home, setting=None):
    """List the menu (the provider reads it), and the harnesses served here (agent-routing leaves them out)."""
    path = Path(home) / CATALOG
    rows = list_routes(setting) or default_routes()
    data = {'schema': 2, 'harnesses': sorted(harness_runners.MODULES), 'routes': rows}
    try:
        if path.is_file() and json.loads(path.read_text()) == data:
            return data
    except (OSError, ValueError):
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f'.{os.getpid()}.tmp')
    tmp.write_text(json.dumps(data, indent=2))
    os.replace(tmp, path)
    return data


def _norm(text):
    return re.sub(r'[\s_-]+', '-', str(text or '').strip().lower())


def pick_effort(effort, row):
    effort = str(effort or '').strip().lower() or None
    efforts = row.get('efforts') or []
    if not efforts:
        return None
    if effort in efforts:
        return effort
    if HERMES_EFFORTS.get(effort) in efforts:
        return HERMES_EFFORTS[effort]
    return row.get('default_effort') if row.get('default_effort') in efforts else efforts[-1]


def typed(model):
    """A model the user typed that the menu does not list: '<model> in <harness>' (or '<harness>/<model>')."""
    text = str(model or '').strip()
    found = re.match(r'^(.+?)[\s-]+in[\s-]+(.+)$', text, re.I)
    pairs = [(found.group(1), found.group(2))] if found else []
    if '/' in text:
        head, _, rest = text.partition('/')
        pairs.append((rest, head))
    for name, harness in pairs:
        for runner in harness_runners.runners():
            if _norm(harness) in (_norm(runner.title), _norm(runner.harness)):
                item = runner.find(name.strip())
                if item:
                    return row_of(runner, item)
                why = runner.refusal(name.strip())
                if why:
                    raise ValueError(why)
    return None


def resolve(home, model, effort=None):
    """(row, effort) for the model Hermes names, or raises ValueError."""
    wanted = _norm(model)
    rows = routes(home)
    found = next((row for row in rows if wanted in (_norm(row['id']), _norm(row['label']))), None)
    found = found or next((row for row in rows if _norm(row['model']) == wanted), None) or typed(model)
    if not found:
        raise ValueError(f'{model} is not one of the Hermes hub models (type "<model> in <harness>" for one the '
                         'menu does not list)')
    return found, pick_effort(effort, found)


# --- sessions ---------------------------------------------------------------------------------------------------

class Store:
    """Each chat's harness sessions: {session_id: {harness, session, folder, folders, model, reply, system, from, at,
    past: {harness: {the same, for a harness the chat used before}}}}."""

    def __init__(self, home):
        self.path = Path(home) / DATA / SESSIONS
        self.lock = threading.RLock()

    def _read(self):
        try:
            data = json.loads(self.path.read_text())
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write(self, data):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(f'.{os.getpid()}.tmp')
        tmp.write_text(json.dumps(data, indent=2))
        os.replace(tmp, self.path)

    def get(self, session_id):
        with self.lock:
            return self._read().get(session_id)

    def put(self, session_id, record):
        with self.lock:
            data = self._read()
            data[session_id] = dict(record, at=round(time.time(), 3))
            self._write(data)

    def update(self, session_id, **fields):
        with self.lock:
            data = self._read()
            if session_id in data:
                data[session_id].update(fields)
                self._write(data)

    def drop(self, session_id):
        with self.lock:
            data = self._read()
            record = data.pop(session_id, None)
            if record is not None:
                self._write(data)
            return record

    def all(self):
        with self.lock:
            return self._read()

    def sessions(self):
        """Every harness session a chat here uses, past ones too (routing keeps these when it sweeps its own)."""
        found = set()
        for record in self.all().values():
            for each in [record] + list((record.get('past') or {}).values()):
                if isinstance(each, dict) and each.get('session'):
                    found.add(str(each['session']))
        return sorted(found)


def records_of(record):
    """The current harness session of a chat's record, and the ones it used before."""
    if not isinstance(record, dict):
        return []
    current = {k: v for k, v in record.items() if k != 'past'}
    return [current] + [dict(r, harness=h) for h, r in (record.get('past') or {}).items() if isinstance(r, dict)]


def claude_projects():
    from .runners import claude
    return claude.projects()


def routing_rows(home, session_id):
    """The chat's Routing orchestrator sessions, newest first: [(orch_id, provider, session, last_run, project)]."""
    path = Path(home) / ROUTING_LEDGER
    if not path.is_file() or not session_id:
        return []
    try:
        db = sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=2)
        try:
            columns = {row[1] for row in db.execute('PRAGMA table_info(orchestrators)')}
            last_run = 'last_run' if 'last_run' in columns else 'NULL'
            rows = db.execute(f'SELECT orch_id, route_json, harness_session, {last_run}, project FROM orchestrators '
                              'WHERE session_id=? AND harness_session IS NOT NULL ORDER BY created_at DESC',
                              (session_id,)).fetchall()
        finally:
            db.close()
    except sqlite3.Error:
        return []
    out = []
    for orch_id, route_json, session, last, project in rows:
        try:
            provider = json.loads(route_json or '{}').get('provider')
        except (ValueError, AttributeError):
            continue
        out.append((str(orch_id), provider, str(session), last, project))
    return out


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
    """Claude content blocks for the user's message: text, and images Hermes attached."""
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


def blocks_text(blocks):
    return ''.join(b['text'] if b.get('type') == 'text' else '[image]' for b in blocks)


def served_tools(tools, native=NATIVE):
    """The Hermes tools the harness gets: what Hermes offers the chat, less what the harness has itself."""
    found = {}
    for tool in tools or []:
        function = tool.get('function') if isinstance(tool, dict) else None
        name = str((function or {}).get('name') or '')
        if not name or name in native or len(HERMES_PREFIX) + len(name) > 64:
            continue
        found[name] = {'name': name, 'description': str(function.get('description') or ''),
                       'inputSchema': function.get('parameters') or {'type': 'object', 'properties': {}}}
    return found


# --- approvals --------------------------------------------------------------------------------------------------

def hermes_gate(title, ask):
    """Hermes's own decision on a harness's call (runs in the chat's context): its command check for a shell
    command (approval mode, allowlist, deny rules, dangerous patterns, /yolo), then its approval prompt for each
    category the user set to ask. (allowed, reason)."""
    from tools import approval as gate
    consented = False
    if ask.kind == 'command' and ask.command:
        result = gate.check_all_command_guards(ask.command, 'local')
        if not result.get('approved'):
            return False, result.get('message') or 'Hermes refused this command'
        consented = bool(result.get('user_consent'))
    for category, label in ask.hits:
        if consented:  # the user just approved this very command in Hermes's prompt
            break
        target = ask.command or ', '.join(ask.paths)
        key = f'hermes-hub:{category}'
        if category == 'outside' and ask.paths:
            key += ':' + os.path.dirname(os.path.realpath(os.path.expanduser(ask.paths[0])))
        result = gate.request_tool_approval(title, f'{label}: {" ".join(str(target).split())[:300]}', rule_key=key)
        if not result.get('approved'):
            return False, result.get('message') or 'the user did not approve it'
    return True, None


class Ask:
    """A harness's call the guard asks Hermes about."""

    def __init__(self, request):
        self.tool = str(request.get('tool') or '')
        self.kind = request.get('kind')
        self.command = request.get('command')
        self.paths = [str(p) for p in request.get('paths') or []]
        self.hits = [(str(c), str(label)) for c, label in request.get('hits') or []]
        self.done, self.answer = threading.Event(), (False, 'nobody answered')

    def settle(self, allowed, reason=None):
        if not self.done.is_set():
            self.answer = (bool(allowed), reason)
            self.done.set()

    def summary(self):
        if self.hits:
            return '; '.join(label for _, label in self.hits)
        return f"runs `{' '.join(str(self.command or '').split())[:160]}`"


class Approvals:
    """The run's approval socket: the guard asks here, the chat's turn asks Hermes (``Engine._approve``)."""

    def __init__(self, turn):
        self.turn, self.token = turn, secrets.token_hex(16)
        self.folder = tempfile.mkdtemp(prefix='hh-a-')
        self.path = os.path.join(self.folder, 's')
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(self.path)
        os.chmod(self.path, 0o600)
        self.server.listen(8)
        self.open, self.asks = True, []
        threading.Thread(target=self._accept, name='hermes-hub-approvals', daemon=True).start()

    def grant(self):
        return {'socket': self.path, 'token': self.token}

    def _accept(self):
        while self.open:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn):
        try:
            with conn:
                data = b''
                while not data.endswith(b'\n') and len(data) < 1_000_000:
                    chunk = conn.recv(65536)
                    if not chunk:
                        break
                    data += chunk
                try:
                    request = json.loads(data or b'{}')
                except ValueError:
                    request = {}
                if not secrets.compare_digest(str(request.get('token') or ''), self.token):
                    allowed, reason = False, 'not this run'
                elif not self.open or not self.turn.live():
                    allowed, reason = False, 'the chat turn has ended'
                else:
                    ask = Ask(request)
                    self.asks.append(ask)
                    self.turn.events.put(('approval', ask))
                    ask.done.wait(guard_kit.WAIT_SECONDS + 20)
                    allowed, reason = ask.answer
                conn.sendall((json.dumps({'allow': allowed, 'reason': reason}) + '\n').encode())
        except OSError:
            pass

    def stop(self, reason='the chat turn has ended'):
        self.open = False
        for ask in self.asks:
            ask.settle(False, reason)
        try:
            self.server.close()
        except OSError:
            pass
        shutil.rmtree(self.folder, ignore_errors=True)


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
        self.process = self.bridge = self.approvals = self.run = self.runner = None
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
        if self.approvals is not None:
            self.approvals.stop(reason)
        process = self.process
        if process is not None:
            threading.Thread(target=stop_process, args=(process,), daemon=True).start()

    def finished(self, info):
        """The harness gave its result: the turn is over; its input closes so it exits, and what it left running in
        the background is stopped a little later."""
        with self.lock:
            if self.state != 'stopped':
                self.state = 'done'
        if self.approvals is not None:
            self.approvals.stop()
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

def _setting_from_ctx(key):
    return CTX.get_config(key, None) if CTX is not None else None


class Engine:
    def __init__(self, home, *, binary=None, binaries=None, setting=None, gate=None, now=time.time):
        self.home = Path(home)
        self.store = Store(home)
        self.turns = {}
        self.lock = threading.Lock()
        self.binaries = dict(binaries or {})
        if binary:
            self.binaries.setdefault('claude-code', binary)
        self.setting = setting or _setting_from_ctx
        self.gate = gate or hermes_gate
        self.now = now
        self.swept = 0.0
        threading.Thread(target=self._reap, name='hermes-hub-models', daemon=True).start()

    def _reap(self):
        while True:
            time.sleep(60)
            with self.lock:
                idle = [t for t in self.turns.values() if t.live() and time.time() - t.touched > IDLE_SECONDS]
            for turn in idle:
                turn.stop('nobody read this turn for half an hour')
            if time.time() - self.swept > CATALOG_SECONDS:
                self.swept = time.time()
                try:
                    self.sweep()
                    write_catalog(self.home, self._setting)
                except Exception:
                    log.debug('hermes-hub: hourly sweep failed', exc_info=True)

    def _setting(self, key):
        try:
            return self.setting(key)
        except Exception:
            return None

    def modes(self):
        return guard_kit.modes_of({c: self._setting(f'guard_{c}') for c in guard_kit.CATEGORIES})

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
                elif kind == 'approval':
                    yield from self._approve(turn, event[1])
                    last = time.time()
                elif kind == 'tool':
                    calls, until = [event[1]], time.time() + TOOL_BATCH_SECONDS
                    while time.time() < until:
                        try:
                            more = turn.events.get(timeout=max(0.0, until - time.time()))
                        except queue.Empty:
                            break
                        if more[0] == 'tool':
                            calls.append(more[1])
                        elif more[0] in ('text', 'thinking'):  # the harness's words from before the call
                            if more[0] == 'text':
                                turn.segment.append(more[1])
                            yield more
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
                    elif info['ok'] and not turn.segment and info.get('text'):
                        turn.segment.append(info['text'])
                        yield 'text', info['text']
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

    def _approve(self, turn, ask):
        """Ask Hermes about a harness's call, in the chat's own context (its approval prompt, its rules), while the
        chat shows that the harness waits."""
        context = contextvars.copy_context()
        box = {}
        title = turn.runner.title if turn.runner else 'the harness'

        def run():
            try:
                box['answer'] = context.run(self.gate, title, ask)
            except Exception as exc:
                box['answer'] = (False, f'Hermes could not ask you ({exc.__class__.__name__}: {exc})')
        worker = threading.Thread(target=run, name='hermes-hub-approval', daemon=True)
        worker.start()
        started = last = time.time()
        while worker.is_alive() and turn.live() and not ask.done.is_set():
            worker.join(1.0)
            turn.touched = time.time()
            if worker.is_alive() and time.time() - last >= HEARTBEAT_SECONDS:
                last = time.time()
                yield 'thinking', f'· {title} waits for your approval ({int(time.time() - started)} s)\n'
        allowed, reason = box.get('answer', (False, 'the chat turn ended'))
        ask.settle(allowed, reason)
        if not allowed and ask.hits:
            yield 'thinking', f'· not approved: {ask.summary()}\n'

    def _chat_home(self, session_id, harness):
        return self.home / DATA / 'homes' / re.sub(r'[^A-Za-z0-9-]', '-', session_id[-40:]) / harness

    def _adopt(self, session_id, runner, chat_home):
        """The chat's kept Routing orchestrator session of this harness, if the harness still has it."""
        for orch_id, provider, session, last_run, project in routing_rows(self.home, session_id):
            if provider != runner.harness:
                continue
            folder = self.home / ROUTING_FOLDERS / orch_id
            try:
                ok = runner.adopt(session, str(folder), last_run, chat_home)
            except Exception:
                log.debug('hermes-hub: routing session %s not taken over', orch_id, exc_info=True)
                ok = False
            if ok:
                folder = str(folder) if folder.is_dir() else None
                return {'session': session, 'folder': folder, 'folders': [p for p in (folder, project) if p],
                        'from': f'routing orchestrator {orch_id}'}
        return None

    def _start(self, session_id, model, effort, messages, tools, info, key):
        try:
            row, effort = resolve(self.home, model, effort)
        except ValueError as exc:
            raise StartError(str(exc)) from None
        runner = harness_runners.runner(row['harness'])
        binary = self.binaries.get(row['harness']) or runner.locate()
        if not binary:
            raise StartError(f'{runner.title} (`{runner.binary}`) is not installed or not on PATH, so nothing ran.')
        label = row['label']
        chat_folder = self._chat_folder(session_id, info.get('folder'))
        chat_home = self._chat_home(session_id, row['harness'])
        stored = self.store.get(session_id) or {}
        past = dict(stored.get('past') or {})
        record = None
        if stored.get('harness') == row['harness']:
            record = {k: v for k, v in stored.items() if k != 'past'}
        elif row['harness'] in past:
            record = dict(past.pop(row['harness']), harness=row['harness'])
        if stored.get('harness') and stored.get('harness') != row['harness']:
            past[stored['harness']] = {k: v for k, v in stored.items() if k not in ('past', 'harness')}
        adopted = None
        if record is None:
            adopted = self._adopt(session_id, runner, chat_home)
            if adopted:
                record = dict(adopted, harness=row['harness'],
                              folder=adopted['folder'] or chat_folder,
                              folders=list(dict.fromkeys(adopted['folders'] + [chat_folder])))
        probe = dict(record or {}, chat_home=str(chat_home), folder=(record or {}).get('folder') or chat_folder)
        resume = bool(record and record.get('session') and runner.has_session(probe))
        if resume:
            folder = record.get('folder') or chat_folder
            folders = list(dict.fromkeys((record.get('folders') or [folder]) + [chat_folder]))
            harness_session = record['session']
        else:
            folder, folders = chat_folder, [chat_folder]
            harness_session = runner.new_session()
            record = adopted = None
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
        modes = self.modes()
        system = '\n\n'.join(p for p in (system_of(messages), hub_lines(runner, label, folder, folders, modes)) if p)
        system_digest = digest(system)
        if not runner.system_each_turn and (not resume or (record or {}).get('system') != system_digest):
            intro = ("Hermes's instructions for this chat (its system prompt, with the hub's lines at the end). "
                     'Follow them as its model would, for this message and the rest of the chat:'
                     if not resume else "Hermes's instructions for this chat changed. From now on follow these:")
            blocks = [{'type': 'text', 'text': f'{intro}\n\n<hermes-instructions>\n{system}\n</hermes-instructions>'
                                               "\n\nThe user's message:\n\n"}] + blocks
        if not runner.images:
            blocks = [{'type': 'text', 'text': blocks_text(blocks)}]
        run_dir = self._run_dir(session_id)
        evidence = run_dir / 'evidence.jsonl'
        turn = Turn(session_id, key, label)
        turn.run_dir, turn.runner = run_dir, runner
        served = served_tools(tools, runner.native)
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
        approvals = Approvals(turn)
        turn.approvals = approvals
        rules = guard_kit.grant(folders, evidence, where='in this Hermes chat', modes=modes, approve=approvals.grant())
        (run_dir / 'guard.json').write_text(json.dumps(rules))
        hook = [sys.executable, str(Path(guard_kit.__file__)), str(run_dir / 'guard.json')]
        run = Run(home=self.home, run_dir=run_dir, chat_home=chat_home, folder=folder, folders=folders,
                  model=row['model'], effort=effort, session=harness_session, resume=resume,
                  text=blocks_text(blocks), blocks=blocks, system=system, mcp=proxy, hook=hook,
                  hook_seconds=guard_kit.WAIT_SECONDS + 60, env={places.ROUTED_STEP_ENV: '1'}, binary=binary,
                  modes=modes)
        Path(folder).mkdir(parents=True, exist_ok=True)
        try:
            launch = runner.launch(run)
        except (OSError, ValueError) as exc:
            bridge.stop()
            approvals.stop()
            raise StartError(f'{label} could not start: {exc}') from None
        turn.run = run
        (run_dir / 'start.json').write_text(json.dumps({
            'session_id': session_id, 'route': f"{row['harness']}/{row['model']}", 'effort': effort,
            'harness_session': harness_session, 'resumed': resume, 'adopted': (adopted or {}).get('from'),
            'folder': folder, 'folders': folders, 'tools': sorted(served), 'system_chars': len(system),
            'earlier_chars': len(earlier), 'meanwhile_chars': len(since), 'guard': modes}, indent=2))
        try:
            process = subprocess.Popen(launch.argv, cwd=launch.cwd or folder, env=launch.env,
                                       stdin=subprocess.PIPE if launch.stdin is not None else subprocess.DEVNULL,
                                       stdout=subprocess.PIPE, stderr=open(run_dir / 'stderr.log', 'ab'),
                                       start_new_session=True)
        except OSError as exc:
            bridge.stop()
            approvals.stop()
            runner.after(run)
            raise StartError(f'{label} could not start: {exc}') from None
        turn.process = process
        self.store.put(session_id, {
            'harness': row['harness'], 'session': harness_session, 'folder': folder, 'folders': folders,
            'model': row['model'], 'reply': (record or {}).get('reply') if resume else None, 'system': system_digest,
            'from': (record or {}).get('from'), 'chat_home': str(chat_home), 'past': past})
        turn.on_done = self._done
        if launch.stdin is not None:
            try:
                process.stdin.write(launch.stdin.encode() if isinstance(launch.stdin, str) else launch.stdin)
                process.stdin.flush()
                if not launch.keep_stdin:
                    process.stdin.close()
            except OSError:
                pass
        threading.Thread(target=self._read, args=(turn,), name='hermes-hub-model-run', daemon=True).start()
        return turn

    def side_job(self, *, model, messages, effort=None):
        """One of Hermes's side jobs, which Hermes sends to the chat's own model as for any model: a chat title,
        compression, a session-search summary, an image description. A one-off run of the harness with no Hermes
        tools, no Hermes context and no kept session, at low effort unless Hermes asks for more. (text, usage);
        StartError when nothing came back."""
        try:
            row, effort = resolve(self.home, model, effort or 'low')
        except ValueError as exc:
            raise StartError(str(exc)) from None
        runner = harness_runners.runner(row['harness'])
        binary = self.binaries.get(row['harness']) or runner.locate()
        if not binary:
            raise StartError(f'{runner.title} (`{runner.binary}`) is not installed or not on PATH.')
        rest = [m for m in messages or [] if m.get('role') not in ('system', 'developer')]
        if len(rest) == 1 and rest[0].get('role') == 'user':
            blocks = user_blocks(rest[0].get('content'))
        else:
            blocks = [{'type': 'text', 'text': transcript(rest, limit=SIDE_CHARS)}]
        if not runner.images:
            blocks = [{'type': 'text', 'text': blocks_text(blocks)}]
        folder = self.home / DATA / 'side'
        folder.mkdir(parents=True, exist_ok=True)
        run_dir = Path(tempfile.mkdtemp(prefix='side-', dir=folder))
        run = Run(home=self.home, run_dir=run_dir, chat_home=self.home / DATA / 'homes' / 'side' / runner.harness,
                  folder=str(folder), folders=[str(folder)], model=row['model'], effort=effort, text=blocks_text(blocks),
                  blocks=blocks, system=system_of(messages), env={places.ROUTED_STEP_ENV: '1'}, binary=binary,
                  side=True)
        try:
            launch = runner.launch(run)
            process = subprocess.Popen(launch.argv, cwd=launch.cwd or str(folder), env=launch.env,
                                       stdin=subprocess.PIPE if launch.stdin is not None else subprocess.DEVNULL,
                                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
        except (OSError, ValueError) as exc:
            shutil.rmtree(run_dir, ignore_errors=True)
            raise StartError(f"{row['label']} could not start: {exc}") from None
        stdin = launch.stdin.encode() if isinstance(launch.stdin, str) else launch.stdin
        parser, text, usage, ok = runner.parser(run), [], {}, None
        try:
            try:
                out, _ = process.communicate(stdin, timeout=SIDE_SECONDS)
            except subprocess.TimeoutExpired:
                stop_process(process)
                raise StartError(f"{row['label']} did not answer within {SIDE_SECONDS} s.") from None
            for line in out.decode(errors='replace').splitlines():
                for kind, piece in parser.feed(line):
                    if kind == 'session':
                        run.session = piece
                    elif kind == 'text':
                        text.append(piece)
                    elif kind == 'result':
                        usage, ok = piece.get('usage') or {}, piece.get('ok')
                        if ok and not text and piece.get('text'):
                            text.append(piece['text'])
            if ok is None and runner.result_on_exit:
                info = parser.end(process.returncode) if hasattr(parser, 'end') else None
                ok = bool(info and info.get('ok'))
                usage = (info or {}).get('usage') or usage
                if ok and not text and (info or {}).get('text'):
                    text.append(info['text'])
        finally:
            try:
                runner.after(run)
            except Exception:
                log.debug('hermes-hub: clean-up after a side job failed', exc_info=True)
            shutil.rmtree(run_dir, ignore_errors=True)
        if not ok or not ''.join(text).strip():
            raise StartError(f"{row['label']} gave no answer.")
        return ''.join(text).strip(), usage

    def _done(self, turn, info):
        self.store.update(turn.session_id, reply=digest(''.join(turn.segment)), at=round(time.time(), 3))

    def _read(self, turn):
        parser = turn.runner.parser(turn.run)
        process = turn.process
        result = False
        try:
            with open(turn.run_dir / 'stream.jsonl', 'ab', buffering=0) as raw:
                for line in iter(process.stdout.readline, b''):
                    raw.write(line)
                    for event in parser.feed(line.decode('utf-8', 'replace')):
                        if event[0] == 'session':
                            self._session_seen(turn, event[1])
                        else:
                            result = result or event[0] == 'result'
                            turn.events.put(event)
        except (OSError, ValueError):
            pass
        code = process.wait()
        if not result and turn.runner.result_on_exit and turn.live():
            end = getattr(parser, 'end', None)
            info = end(code) if callable(end) else None
            if info is not None:
                turn.events.put(('result', info))
        turn.events.put(('exit', code))
        if turn.bridge is not None:
            turn.bridge.stop()
        if turn.approvals is not None:
            turn.approvals.stop()
        try:
            turn.runner.after(turn.run)
        except Exception:
            log.debug('hermes-hub: clean-up after %s failed', turn.label, exc_info=True)

    def _session_seen(self, turn, session):
        if not harness_runners.sane(session):
            return
        turn.run.session = session
        with self.store.lock:
            record = self.store.get(turn.session_id)
            if record and record.get('harness') == turn.runner.harness and record.get('session') != session:
                self.store.update(turn.session_id, session=session)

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

    def _remove(self, session_id, record):
        """A chat's harness sessions leave the harnesses' stores, with the hub's folders for it."""
        for each in records_of(record):
            runner = harness_runners.runner(each.get('harness'))
            if runner is None:
                continue
            try:
                runner.forget(dict(each, chat_home=str(self._chat_home(session_id, runner.harness))))
            except Exception:
                log.debug('hermes-hub: %s session not removed', runner.title, exc_info=True)
        homes = self.home / DATA / 'homes' / re.sub(r'[^A-Za-z0-9-]', '-', session_id[-40:])
        shutil.rmtree(homes, ignore_errors=True)
        chats = (self.home / DATA / 'chats').resolve()
        for each in records_of(record):
            for folder in [each.get('folder')] + list(each.get('folders') or []):
                if not folder:
                    continue
                path = Path(folder)
                if path.parent.resolve() == chats:
                    for name in ('.fake-claude.jsonl',):
                        (path / name).unlink(missing_ok=True)
                    try:
                        path.rmdir()  # only when the chat left nothing there
                    except OSError:
                        pass

    def forget(self, session_ids):
        """Chats Hermes deleted: their harness sessions go, from the record and from the harnesses' stores."""
        for session_id in session_ids:
            with self.lock:
                turn = self.turns.pop(session_id, None)
            if turn is not None:
                turn.stop('the chat was deleted')
            record = self.store.drop(session_id)
            if record:
                self._remove(session_id, record)
            self._drop_runs(session_id)

    def _drop_runs(self, session_id):
        """The hub's logs of the chat's turns (its stream, Hermes's prompt) go with it."""
        root = self.home / DATA / 'runs'
        for path in root.glob(f'*-{session_id[-8:]}-*') if root.is_dir() else []:
            try:
                owner = json.loads((path / 'start.json').read_text()).get('session_id')
            except (OSError, ValueError):
                owner = session_id  # a run that failed before it started: its name is all there is
            if owner == session_id:
                shutil.rmtree(path, ignore_errors=True)

    def sweep(self, days=KEEP_DAYS):
        """Chats without a turn for ``days`` lose their harness sessions (as when they are deleted)."""
        limit = time.time() - days * 86400
        old = [sid for sid, record in self.store.all().items()
               if isinstance(record, dict) and float(record.get('at') or 0) < limit]
        with self.lock:
            old = [sid for sid in old if not (self.turns.get(sid) and self.turns[sid].live())]
        self.forget(old)
        return old


def hub_lines(runner, label, folder, folders, modes=None):
    modes = modes or guard_kit.modes_of(None)
    names = guard_kit.CATEGORIES
    refused = [names[c] for c, m in modes.items() if m == 'refuse']
    asked = [names[c] for c, m in modes.items() if m == 'ask']
    lines = [
        f"You are the model of the user's Hermes chat, running in {runner.title}. The instructions "
        "above are Hermes's own for this chat: follow them as its model would.",
        f"{runner.tool_hint} Where those instructions name a Hermes tool (memory, skill_view, session_search, todo, "
        'clarify…), call that one; each call goes back to Hermes, which runs it with its own rules and shows it in '
        'the chat. Use your own tools for files, the shell and the web.',
        f"Work in {folder}; the chat's folders are {', '.join(folders)}.",
    ]
    if asked:
        lines.append(f"These need the user's approval, which Hermes asks for in the chat while your call waits: "
                     f"{'; '.join(asked)}. Shell commands also pass Hermes's own command check. When one is not "
                     'approved, do not try it another way: say what is left for the user.')
    if refused:
        lines.append(f"These are refused here, and the user does them themselves: {'; '.join(refused)}.")
    lines.append('Your final message is your reply in the chat. Anything you leave running in the background is '
                 'stopped when you finish and will not wake you; to wait for something, say what you are waiting '
                 'for and finish.')
    return '\n'.join(lines)


def _tail(run_dir, lines=4):
    try:
        text = (Path(run_dir) / 'stderr.log').read_text(errors='replace').strip().splitlines()[-lines:]
    except (OSError, TypeError):
        return ''
    return ('\n\n' + '\n'.join(text)[-600:]) if text else ''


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


def _list_in_background(home):
    def run():
        try:
            write_catalog(home, _setting_from_ctx)
        except Exception:
            log.debug('hermes-hub: harness models menu not written', exc_info=True)
    threading.Thread(target=run, name='hermes-hub-menu', daemon=True).start()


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
    _list_in_background(hermes_home())
    attach()


def on_session_delete(session_id=None, reason=None, deleted_ids=None, **_):
    """Hermes deleted chats (also when it prunes old ones, not when it archives): their harness sessions go."""
    if reason not in ('delete', 'prune'):
        return
    ids = [i for i in (deleted_ids or [session_id]) if isinstance(i, str) and i]
    try:
        engine().forget(ids)
    except Exception:
        log.debug('hermes-hub: deleted chats not forgotten', exc_info=True)


def command_line(parts):
    return ' '.join(shlex.quote(str(p)) for p in parts)
