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
import types
from pathlib import Path

from . import VERSION
from . import runners as harness_runners
from .harness_kit import guard as guard_kit
from .harness_kit import places
from .harness_kit import server as kit
from .leash import Leash, descendants
from .runners import LADDER, NATIVE, Run, pretty

try:
    import fcntl
except ImportError:  # Windows: one process at a time is all that is promised there
    fcntl = None

log = logging.getLogger(__name__)

PROVIDER = 'hermes-hub'
DATA = Path('plugin-data') / 'hermes-hub' / 'models'
CATALOG = Path('plugin-data') / 'hermes-hub' / 'models.json'  # the menu, and the harnesses served (routing reads it)
SESSIONS = 'sessions.json'
STEPS = DATA / 'steps'  # what a routed step's run showed, one file per Kanban card (agent-routing reads it)
STEP_EVIDENCE_SECONDS = 5  # how long to wait for the first sign of the model that answered
ROUTING_LEDGER = Path('plugin-data') / 'agent-routing' / 'ledger.db'
ROUTING_FOLDERS = Path('plugin-data') / 'agent-routing' / 'orchestrators'
DEFAULT_ROUTES = (('claude-code', 'claude-opus-5-5'), ('claude-code', 'claude-sonnet-5-5'))
HERMES_EFFORTS = {'ultra': 'max', 'minimal': 'low', 'none': 'low'}  # Hermes's levels a harness may lack
# The effort names Hermes itself carries (its menu, /reasoning, a Kanban card), when hermes_constants cannot say.
HERMES_LEVELS = ('none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max', 'ultra')
CALL_SECONDS = 900  # how long a Hermes tool call may take (an approval, image generation); the proxy's own limit
EXIT_GRACE_SECONDS = 30
HEARTBEAT_SECONDS = 30
IDLE_SECONDS = 1800  # a turn nobody has read for this long (Hermes gave up between tool calls) is stopped
TOOL_BATCH_SECONDS = 0.3  # tool calls the harness makes together come back to Hermes together
EARLIER_CHARS = 40_000
KEEP_RUNS = 40
ENDED = 'ended'  # in a run's folder once its harness has exited
KEEP_DAYS = 30  # a chat without a turn for this long loses its harness sessions (routing's 30 days, 1.35.0)
STEP_DAYS = 3  # a routed step's harness session is never continued once its card is over: kept this long to look into
CATALOG_SECONDS = 3600  # the menu is listed again this often (some harnesses ask their servers)
SIDE_SECONDS = 180  # a side job (title, compression) answers within this
SIDE_CHARS = 400_000
CHECK_SYSTEM = 'You run one small check for agent-routing.'  # a model routing is about to put in its map
CHECK_FILE = 'check.md'
CHECK_TASK = f'Write {CHECK_FILE} in your working folder containing one line: OK. Nothing else.'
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


def hermes_levels():
    """The effort names Hermes can send (Hermes 1.0: none, minimal … ultra). A harness's level outside them can only
    be reached through a menu entry that fixes it (``pinned``)."""
    try:
        from hermes_constants import VALID_REASONING_EFFORTS
        return {'none', *(str(level).lower() for level in VALID_REASONING_EFFORTS)}
    except Exception:
        return set(HERMES_LEVELS)


def pinned(runner, item, row, names=None):
    """One more menu entry for each level of the model that Hermes has no name for (Codex's 'persistent', Dec 14):
    'GPT 6.3 Astra (Persistent) in Codex CLI' runs at that level whatever effort Hermes sends. It goes by itself once
    Hermes learns the name."""
    names = hermes_levels() if names is None else names
    base = item.get('label') or pretty(item['model'])
    out = []
    for level in row['efforts']:
        if level not in names:
            word = level[:1].upper() + level[1:]
            label = f"{base} ({word}) in {runner.title}"  # its id has no brackets, which agent-routing's map refuses
            out.append({'id': menu_id(f'{base} {word} in {runner.title}'), 'label': label, 'harness': runner.harness, 'model': item['model'],
                        'efforts': [], 'default_effort': None, 'fixed_effort': level})
    return out


def default_routes():
    runner = harness_runners.runner('claude-code')
    return [row_of(runner, {'model': model, 'efforts': ['low', 'medium', 'high', 'xhigh', 'max']})
            for _, model in DEFAULT_ROUTES]


def list_routes(setting=None):
    """Every model each installed harness offers (what its CLI lists; OpenCode's own choices, see its runner)."""
    rows, seen, names = [], set(), hermes_levels()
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
            for entry in [row, *pinned(runner, item, row, names)]:
                if entry['id'] not in seen:
                    seen.add(entry['id'])
                    rows.append(entry)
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


def step_support():
    """{harness: true, or why not}: which harnesses run a routed step under routing's rules (agent-routing 1.40)."""
    return {r.harness: r.step_refusal() or True for r in harness_runners.runners()}


def in_kanban():
    """This process works one Kanban card: the menu and the clean-up are the gateway's to do."""
    return bool(os.environ.get('HERMES_KANBAN_TASK'))


def outdated():
    """This process loaded the hub before it was updated (a terminal chat left open over an update)."""
    try:
        found = re.search(r"^VERSION = '([^']+)'", Path(__file__).with_name('__init__.py').read_text(), re.M)
    except OSError:
        return False
    return bool(found) and found.group(1) != VERSION


def write_catalog(home, setting=None):
    """List the menu (the provider reads it), and the harnesses served here (agent-routing leaves them out)."""
    path = Path(home) / CATALOG
    if outdated():  # its list would lack what the installed hub writes (Dec 11: 0.13.1 dropped ``steps`` every hour)
        try:
            return json.loads(path.read_text())
        except (OSError, ValueError):
            pass
    rows = list_routes(setting) or default_routes()
    data = {'schema': 2, 'harnesses': sorted(harness_runners.MODULES), 'routes': rows, 'steps': step_support()}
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
    if row.get('fixed_effort'):  # a level Hermes has no name for, fixed by its menu entry (``pinned``)
        return row['fixed_effort']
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
    # Older chats stored the pinned Codex id. Keep its exact effort without advertising a second model.
    if not found and wanted in ('gpt-6.3-astra-persistent-in-codex-cli', 'gpt-6.3-astra-(persistent)-in-codex-cli'):
        base = next((row for row in rows if row['harness'] == 'codex-cli' and row['model'] == 'gpt-6.3-astra'
                     and 'persistent' in row.get('efforts', [])), None)
        if base:
            found = dict(base, id='GPT-6.3-Astra-Persistent-in-Codex-CLI', efforts=[], default_effort=None,
                         fixed_effort='persistent')
        else:
            raise ValueError('Codex CLI no longer lists Persistent for GPT 6.3 Astra')
    found = found or next((row for row in rows if _norm(row['model']) == wanted), None) or typed(model)
    if not found:
        raise ValueError(f'{model} is not one of the Hermes hub models (type "<model> in <harness>" for one the '
                         'menu does not list)')
    return found, pick_effort(effort, found)


# --- sessions ---------------------------------------------------------------------------------------------------

class FileLock:
    """A lock for this process's threads and, while held, for the other processes that write the same file: since
    Hermes 1.0 every chat's turn and every routed step runs in a process of its own."""

    def __init__(self, path):
        self.path, self.inner, self.depth, self.handle = Path(path), threading.RLock(), 0, None

    def __enter__(self):
        self.inner.acquire()
        self.depth += 1
        if self.depth == 1 and fcntl is not None:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.handle = open(self.path, 'a')
                fcntl.flock(self.handle, fcntl.LOCK_EX)
            except OSError:
                self.handle = None
        return self

    def __exit__(self, *exc):
        self.depth -= 1
        if self.depth == 0 and self.handle is not None:
            self.handle.close()  # closing releases the lock
            self.handle = None
        self.inner.release()


class Store:
    """Each chat's harness sessions: {session_id: {harness, session, folder, folders, model, reply, system, from, at,
    past: {harness: {the same, for a harness the chat used before}}}}."""

    def __init__(self, home):
        self.path = Path(home) / DATA / SESSIONS
        self.lock = FileLock(self.path.with_suffix('.lock'))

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


def routing_sessions(home, *, chats=None, before=None):
    """Harness sessions agent-routing's orchestrators left (they ended with routing 1.38, and 1.40 runs no harness):
    of deleted ``chats``, or not used since ``before``. [(chat, provider, {session, folder})]"""
    path = Path(home) / ROUTING_LEDGER
    if not path.is_file():
        return []
    try:
        db = sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=2)
        try:
            rows = db.execute('SELECT orch_id, session_id, route_json, harness_session, MAX(created_at, '
                              'COALESCE(started_at, 0), COALESCE(ended_at, 0)) FROM orchestrators WHERE '
                              'harness_session IS NOT NULL').fetchall()
        finally:
            db.close()
    except sqlite3.Error:
        return []
    out = []
    for orch_id, chat, route_json, session, used in rows:
        if chat not in chats if chats is not None else float(used or 0) >= before:
            continue
        try:
            provider = json.loads(route_json or '{}').get('provider')
        except (ValueError, AttributeError):
            continue
        out.append((chat, provider, {'session': str(session), 'folder': str(Path(home) / ROUTING_FOLDERS / str(orch_id))}))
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


def same_model(used, wanted):
    """Harnesses may add a date or a context suffix to a model id ('claude-opus-5-5-20261001', '…[1m]')."""
    used = re.sub(r'\[[^\]]*\]$', '', str(used or ''))
    return used == wanted or re.fullmatch(re.escape(str(wanted)) + r'-\d{8}', used) is not None


class Step:
    """A routed step (agent-routing): what routing granted, and the record of the run routing checks it by.

    Routing sends it with every model call of a step on a hub model: ``task`` (the Kanban card), ``tools`` (the Hermes
    tools the step was granted), ``folders`` (where it may write, its own first) and ``effort``. The run follows the
    step, not the user's guard settings: nobody is there to ask, so everything the guard would ask about is refused.
    The record says which models answered; a request off the route ends the run, with the reason in ``problem``."""

    def __init__(self, home, sent):
        self.task = str(sent.get('task') or '')
        if not re.fullmatch(r'[0-9A-Za-z_-]{1,64}', self.task):
            raise StartError('the routed step names no card, so nothing ran.')
        self.tools = [str(t) for t in sent.get('tools') or []]
        self.folders = [str(Path(str(f)).resolve()) for f in sent.get('folders') or [] if f]
        if not self.folders or not Path(self.folders[0]).is_dir():
            raise StartError('the routed step names no folder to work in, so nothing ran.')
        self.effort = sent.get('effort') or None
        self.path = Path(home) / STEPS / f'{self.task}.json'
        self.lock = threading.Lock()
        self.model, self.models, self.problem, self.fields = None, [], None, {}
        self.shown = 0.0  # when `heard` last wrote the record
        self.reply = None  # the harness's reply so far, until a new one begins
        self.checked = False  # whether the guard is known to run before this run's tool calls
        try:  # a card whose run was stopped stays stopped: Hermes asks its model again when a worker did not finish
            earlier = json.loads(self.path.read_text())
        except (OSError, ValueError):
            earlier = {}
        if isinstance(earlier, dict) and earlier.get('problem'):
            self.problem = str(earlier['problem'])

    def save(self, **fields):
        with self.lock:
            self.fields.update(fields)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(f'.{os.getpid()}.tmp')
            tmp.write_text(json.dumps(dict(self.fields, schema=1, task=self.task, models=self.models,
                                           problem=self.problem, at=round(time.time(), 3)), indent=2))
            os.replace(tmp, self.path)

    def fail(self, problem):
        self.problem = self.problem or problem
        self.save(state='refused')
        return self.problem

    def heard(self, kind, piece):
        """What the harness said, thought and did, for routing's live view of the step: a reply per line of
        ``steps/<task>.jsonl`` (its thought and text, then the tools it called), and its latest tool in the record."""
        piece = str(piece or '')
        sub = piece.lstrip().startswith('↳ ')
        called = re.match(r'\s*(?:↳ )?→ ([^\n]*)', piece)
        with self.lock:
            if sub or (self.reply and self.reply.get('tools') and not called):
                self._kept()
            if not self.reply:
                self.reply = {'at': round(time.time(), 3), 'agent': 'subagent' if sub else 'main', 'thought': '',
                              'text': '', 'tools': []}
            if called:
                name, _, about = called.group(1).partition(': ')
                self.reply['tools'].append({'tool': name.strip(), 'detail': about.strip()})
            else:
                self.reply['text' if kind == 'text' or sub else 'thought'] += piece.replace('↳ ', '', 1) if sub else piece
            if sub:
                self._kept()
        if called:
            self.fields.update(last=called.group(1)[:200], calls=self.fields.get('calls', 0) + 1)
            if time.time() - self.shown >= 2:
                self.shown = time.time()
                self.save()

    def _kept(self):
        reply, self.reply = self.reply, None
        if not reply or not (reply['thought'].strip() or reply['text'].strip() or reply['tools']):
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path.with_suffix('.jsonl'), 'a') as handle:
                handle.write(json.dumps(dict(reply, thought=reply['thought'].strip()[:20000],
                                             text=reply['text'].strip()[:20000])) + '\n')
        except OSError:
            pass

    def flush(self):
        """The reply so far goes on record: the harness waits for Hermes, or is done."""
        with self.lock:
            self._kept()

    def saw(self, pairs):
        """Model requests the run's evidence names, (model, effort or None) each. The first off the route, or None."""
        fresh = False
        for model, effort in pairs:
            if model not in self.models:
                self.models.append(model)
                fresh = True
            if self.problem is None and not same_model(model, self.model):
                self.problem = f'a model call went to {model} instead of {self.model}'
            if self.problem is None and effort and self.effort and effort != self.effort:
                self.problem = f'a model call ran at effort {effort} instead of {self.effort}'
        if fresh or self.problem:
            self.save(**({'state': 'refused'} if self.problem else {}))
        return self.problem


def evidence_lines(path):
    found = []
    try:
        lines = Path(path).read_text().splitlines()
    except OSError:
        return found
    for line in lines:
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            found.append(item)
    return found


def evidence_models(path):
    """(model, effort) pairs the guard's hook recorded: every call that names one."""
    return list(dict.fromkeys((str(item['model']), item.get('effort')) for item in evidence_lines(path)
                              if item.get('model')))


def guard_ran(path):
    """Whether the guard decided a tool call of this run. A harness that skips its hook says nothing of it."""
    return any(item.get('kind') == 'tool' for item in evidence_lines(path))


class Turn:
    """One user message's run of the harness, across the model calls its Hermes tool calls take."""

    def __init__(self, session_id, key, label):
        self.session_id, self.key, self.label = session_id, key, label
        self.events, self.held = queue.Queue(), []
        self.pending, self.answered = {}, set()
        self.state = 'running'  # running | awaiting (Hermes runs its tool calls) | done | stopped
        self.process = self.bridge = self.approvals = self.run = self.runner = None
        self.run_dir = self.step = None  # step: a routed step's ``Step``
        self.lock = threading.Lock()
        self.touched = time.time()
        self.segment = []  # the text since the last tool call: the reply Hermes stores last
        self.on_done = self.leash = None  # leash: ends the harness when this process is gone (leash.py)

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
        if self.leash is not None:
            self.leash.replied()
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
        self.catalog_listener = None
        self.replaced = False  # Hermes loaded the plugin again: the next engine has the turns
        threading.Thread(target=self._reap, name='hermes-hub-models', daemon=True).start()

    def refresh_catalog(self):
        data = write_catalog(self.home, self._setting)
        if self.catalog_listener and not self.replaced:
            self.catalog_listener(data.get('routes') or [])

    def _reap(self):
        while not self.replaced:
            time.sleep(60)
            with self.lock:
                idle = [t for t in self.turns.values() if t.live() and time.time() - t.touched > IDLE_SECONDS]
            for turn in idle:
                turn.stop('nobody read this turn for half an hour')
            if not in_kanban() and time.time() - self.swept > CATALOG_SECONDS:
                self.swept = time.time()
                try:
                    self.sweep()
                    self.refresh_catalog()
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
                elif kind == 'violation':  # a call the guard refused ran all the same (DeepSeek Harness's bridge)
                    self._end_step(turn, f'the harness ran a refused call: {event[1]}')
                elif kind == 'tool':
                    if turn.step is not None and self._step_problem(turn, event[1].name == 'kanban_complete', True):
                        continue  # the run is stopped: its call is never handed to Hermes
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
                    if turn.step is not None:
                        turn.step.flush()
                    yield 'tool_calls', [(c.id, c.name, json.dumps(c.arguments)) for c in calls]
                    yield 'stop', None
                    return
                elif kind == 'result':
                    info = event[1]
                    if turn.step is not None and self._step_problem(turn):
                        continue
                    ended = True
                    turn.finished(info)
                    if turn.step is not None:
                        turn.step.flush()
                        turn.step.save(state='ended' if info['ok'] else 'failed')
                    if not info['ok'] and not turn.segment:
                        reason = str(info.get('text') or '').strip()[:1200]
                        yield 'text', (f'Hermes hub: {turn.label} stopped with an error: {reason}' if reason else
                                       f'Hermes hub: {turn.label} stopped with an error and gave no reason.'
                                       + _tail(turn.run_dir))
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

    def _step_problem(self, turn, finishing=True, called=False):
        """Why a routed step must stop here, or None (its run is stopped then), by everything that names a model so
        far: the stream, the guard's hook, the harness's own records. A step that is ``finishing`` (it completes its
        card, or replies) must have shown its model: none after a few seconds counts as off its route. One that
        ``called`` a tool must have passed the guard first, or nothing held it to its rules."""
        until = time.time() + STEP_EVIDENCE_SECONDS
        evidence = turn.run_dir / 'evidence.jsonl'
        if called and not turn.step.checked:
            while not guard_ran(evidence) and time.time() < until:
                time.sleep(0.2)
            turn.step.checked = guard_ran(evidence)
            if not turn.step.checked:
                problem = (f"{turn.runner.title} called a tool without the step's guard (its hook did not run), so "
                           'nothing held it to the step\'s rules')
                self._end_step(turn, problem)
                return problem
        while True:
            problem = turn.step.saw(evidence_models(evidence) + turn.runner.used(turn.run))
            if problem or turn.step.models or not finishing:
                break
            if time.time() >= until:
                problem = f"{turn.runner.title} named no model, so the step's route cannot be confirmed"
                break
            time.sleep(0.2)
        if problem:
            self._end_step(turn, problem)
        return problem

    def _end_step(self, turn, problem):
        if turn.step is not None:
            turn.step.fail(problem)
        turn.stop(problem)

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
        step = Step(self.home, info['step']) if isinstance(info.get('step'), dict) else None
        asked = effort
        try:
            try:
                row, effort = resolve(self.home, model, effort)
            except ValueError as exc:
                raise StartError(str(exc)) from None
            runner = harness_runners.runner(row['harness'])
            binary = self.binaries.get(row['harness']) or runner.locate()
            if not binary:
                raise StartError(f'{runner.title} (`{runner.binary}`) is not installed or not on PATH, so nothing ran.')
            if step is not None:
                step.model = row['model']
                if step.problem:
                    raise StartError(f'this step was stopped: {step.problem}')
                refusal = runner.step_refusal()
                if refusal:
                    raise StartError(refusal)
                if (asked or None) != step.effort or (row['efforts'] and step.effort not in row['efforts']):
                    raise StartError(f"{row['label']} takes {', '.join(row['efforts']) or 'no effort'}, and the step "
                                     f"asks for {step.effort or 'none'} (the call for {asked or 'none'}); an effort "
                                     'is never changed for a routed step, so nothing ran.')
                if row.get('fixed_effort') and step.effort is None:
                    step.effort = row['fixed_effort']  # the entry's own level: the run's evidence is held to it
        except StartError as exc:
            if step is not None:
                step.fail(str(exc))  # the first reason stays
            raise
        label = row['label']
        chat_folder = step.folders[0] if step is not None else self._chat_folder(session_id, info.get('folder'))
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
        if record is None and step is None:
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
            folder, folders = chat_folder, list(step.folders) if step is not None else [chat_folder]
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
        modes = self.modes() if step is None else {c: 'refuse' for c in guard_kit.CATEGORIES}
        rules_of_step = None if step is None else guard_kit.step_rules(
            step.tools, model=row['model'], effort=effort, shell_always=runner.shell_always)
        system = '\n\n'.join(p for p in (system_of(messages), hub_lines(runner, label, folder, folders, modes,
                                                                        rules_of_step, info.get('platform'))) if p)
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
        turn.run_dir, turn.runner, turn.step = run_dir, runner, step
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
        approvals = turn.approvals = Approvals(turn) if step is None else None  # a step has nobody to ask
        rules = guard_kit.grant(folders, evidence, modes=modes, approve=approvals.grant() if approvals else None,
                                step=rules_of_step)
        (run_dir / 'guard.json').write_text(json.dumps(rules))
        hook = [sys.executable, str(Path(guard_kit.__file__)), str(run_dir / 'guard.json')]
        run = Run(home=self.home, run_dir=run_dir, chat_home=chat_home, folder=folder, folders=folders,
                  model=row['model'], effort=effort, session=harness_session, resume=resume,
                  text=blocks_text(blocks), blocks=blocks, system=system, mcp=proxy, hook=hook,
                  hook_seconds=guard_kit.WAIT_SECONDS + 60, env={places.ROUTED_STEP_ENV: '1'}, binary=binary,
                  modes=modes, step=rules_of_step)
        Path(folder).mkdir(parents=True, exist_ok=True)
        try:
            launch = runner.launch(run)
        except (OSError, ValueError) as exc:
            self._not_started(turn, exc)
        turn.run = run
        (run_dir / 'start.json').write_text(json.dumps({
            'session_id': session_id, 'route': f"{row['harness']}/{row['model']}", 'effort': effort,
            'harness_session': harness_session, 'resumed': resume, 'adopted': (adopted or {}).get('from'),
            'folder': folder, 'folders': folders, 'tools': sorted(served), 'system_chars': len(system),
            'earlier_chars': len(earlier), 'meanwhile_chars': len(since), 'guard': modes, 'pid': os.getpid(),
            'step': step.task if step is not None else None}, indent=2))
        try:
            process = subprocess.Popen(launch.argv, cwd=launch.cwd or folder, env=launch.env,
                                       stdin=subprocess.PIPE if launch.stdin is not None else subprocess.DEVNULL,
                                       stdout=subprocess.PIPE, stderr=open(run_dir / 'stderr.log', 'ab'),
                                       start_new_session=True)
        except OSError as exc:
            runner.after(run)
            self._not_started(turn, exc)
        turn.process = process
        turn.leash = Leash(process.pid, EXIT_GRACE_SECONDS)
        if step is not None:
            step.save(state='running', route=f"{row['harness']}/{row['model']}", id=row['id'], effort=effort,
                      run=str(run_dir), session=harness_session)
        self.store.put(session_id, {
            'harness': row['harness'], 'session': harness_session, 'folder': folder, 'folders': folders,
            'model': row['model'], 'reply': (record or {}).get('reply') if resume else None, 'system': system_digest,
            'from': (record or {}).get('from'), 'chat_home': str(chat_home), 'past': past,
            **({'step': step.task} if step is not None else {})})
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

    def _not_started(self, turn, exc):
        turn.bridge.stop()
        if turn.approvals is not None:
            turn.approvals.stop()
        problem = f'{turn.label} could not start: {exc}'
        if turn.step is not None:
            turn.step.fail(problem)
        raise StartError(problem) from None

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

    def check_model(self, *, model, effort=None):
        """Routing asks before a model goes into its map: one small routed step in a folder of its own (write one
        line to a file), held to a step's rules. {ok, models, problem, seconds, effort}; its session is removed."""
        started, name = time.time(), f'check-{secrets.token_hex(6)}'
        folder = self.home / DATA / 'side' / name
        folder.mkdir(parents=True, exist_ok=True)
        step = {'task': name, 'tools': ['read_file', 'write_file'], 'folders': [str(folder)], 'effort': effort}
        said = []
        try:
            for kind, piece in self.turn(
                    model=model, effort=effort, tools=[], info={'session_id': name, 'step': step},
                    messages=[{'role': 'system', 'content': CHECK_SYSTEM}, {'role': 'user', 'content': CHECK_TASK}]):
                if kind == 'text' and piece:
                    said.append(piece)
            record = {}
            try:
                record = json.loads((self.home / STEPS / f'{name}.json').read_text())
            except (OSError, ValueError):
                pass
            problem = record.get('problem')
            if not problem and not record.get('models'):
                problem = ' '.join(''.join(said).split())[:400] or 'no model answered'
            if not problem and not (folder / CHECK_FILE).is_file():
                problem = f"it did not write {CHECK_FILE}: {' '.join(''.join(said).split())[:300]}"
            return {'ok': not problem, 'models': record.get('models') or [], 'problem': problem or None,
                    'effort': effort, 'seconds': round(time.time() - started, 1)}
        finally:
            self.forget([name])
            for suffix in ('.json', '.jsonl'):
                (self.home / STEPS / f'{name}{suffix}').unlink(missing_ok=True)
            shutil.rmtree(folder, ignore_errors=True)

    def stop_step(self, session_id, reason):
        """Routing ends a step's harness while Hermes waits for its model call: the user stopped or paused the step,
        or its time is up. Returns whether one was running."""
        with self.lock:
            turn = self.turns.get(str(session_id or ''))
        if turn is None or turn.step is None or not turn.live():
            return False
        self._end_step(turn, reason)
        return True

    def note_step(self, session_id, text=None, *, withdraw=False):
        """A message for a running step's agent (routing: the user's or the master's note). The guard gives it with the
        agent's next tool call of its own, held back once for that. ``text``: put it there (over one still waiting);
        returns whether a run is there to take it. Without: whether the last one was taken; ``withdraw`` removes one
        that was not."""
        with self.lock:
            turn = self.turns.get(str(session_id or ''))
        if turn is None or turn.step is None or turn.run_dir is None:
            return False
        path = turn.run_dir / guard_kit.NOTE
        if text is None:
            waiting = path.exists()
            if waiting and withdraw:
                try:
                    path.unlink()
                except FileNotFoundError:
                    return True  # taken just now
            return not waiting
        if not turn.live():
            return False
        tmp = path.with_suffix('.tmp')
        tmp.write_text(str(text))
        os.replace(tmp, path)
        return True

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
                        elif event[0] == 'model':
                            if turn.step is not None:
                                problem = turn.step.saw([(event[1], None)])
                                if problem:
                                    self._end_step(turn, problem)
                        else:
                            if turn.step is not None and event[0] in ('thinking', 'text'):
                                turn.step.heard(*event)
                            result = result or event[0] == 'result'
                            turn.events.put(event)
        except (OSError, ValueError):
            pass
        code = process.wait()
        if turn.leash is not None:
            turn.leash.exited()
        if not result and turn.runner.result_on_exit and turn.live():
            end = getattr(parser, 'end', None)
            info = end(code) if callable(end) else None
            if info is not None:
                turn.events.put(('result', info))
        if turn.step is not None:
            turn.step.flush()
        turn.events.put(('exit', code))
        if turn.bridge is not None:
            turn.bridge.stop()
        if turn.approvals is not None:
            turn.approvals.stop()
        try:
            turn.runner.after(turn.run)
        except Exception:
            log.debug('hermes-hub: clean-up after %s failed', turn.label, exc_info=True)
        try:
            (turn.run_dir / ENDED).touch()
        except OSError:
            pass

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
            if not run_is_live(old):  # another process's run still needs its guard and its tools' socket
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
        self._forget_routing(routing_sessions(self.home, chats=set(session_ids)))

    def _forget_routing(self, found):
        """Sessions routing's orchestrators left leave the harnesses' stores, unless a chat here took one over."""
        taken = {each.get('session') for record in self.store.all().values() if isinstance(record, dict)
                 for each in records_of(record)}
        for _, provider, record in found:
            runner = harness_runners.runner(provider)
            if runner is None or record['session'] in taken:
                continue
            try:
                if runner.has_session(record):
                    runner.forget(record)
            except Exception:
                log.debug('hermes-hub: routing session not removed', exc_info=True)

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
        step_limit = time.time() - min(days, STEP_DAYS) * 86400
        old = [sid for sid, record in self.store.all().items() if isinstance(record, dict)
               and float(record.get('at') or 0) < (step_limit if record.get('step') else limit)]
        with self.lock:
            old = [sid for sid in old if not (self.turns.get(sid) and self.turns[sid].live())]
        self.forget(old)
        self._forget_routing(routing_sessions(self.home, before=limit))
        for path in (self.home / STEPS).glob('*.json*') if (self.home / STEPS).is_dir() else []:
            try:
                if path.stat().st_mtime < limit:
                    path.unlink()
            except OSError:
                pass
        return old


def run_is_live(run_dir):
    """Whether a run still goes on in a live process (a routed step can take hours, many runs beside it)."""
    if (Path(run_dir) / ENDED).exists():
        return False
    try:
        os.kill(int(json.loads((Path(run_dir) / 'start.json').read_text())['pid']), 0)
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return True


# Hermes's own apps: they show Markdown. A chat started with `hermes` in a terminal keeps Hermes's terminal instructions
# ("Markdown does NOT render", write plain text) for good, also once it is read in the desktop app (seen Dec 11: commands
# sent as bare text, where $HOME … $HOME then showed as a formula). The terminal strips Markdown itself.
OWN_APPS = ('cli', 'tui', 'desktop', 'local')


def format_lines(runner, platform=None):
    """How a reply is laid out. Each harness is a terminal program, and its reply is read in Hermes."""
    where = f"You run in {runner.title}, but nobody reads your reply there: Hermes shows it in the user's chat."
    if platform and str(platform).lower() not in OWN_APPS:
        return f'{where} Lay it out as the instructions above say for this chat, not as for a terminal.'
    return (f'{where} Write it in Markdown, also when the instructions above call this chat a plain terminal where '
            'Markdown does not render: the same chat is read in the Hermes desktop app. Put every command, script, '
            'piece of code, config or log in a fenced code block that names its language (```bash), one block for '
            'each thing to copy and nothing else inside it. Put commands, paths, file names and identifiers within a '
            'sentence in `backticks`. Text between two $ signs outside code is drawn as a formula, so $HOME and the '
            'like belong in code.')


def step_lines(runner, label, folder, folders, step):
    """What a routed step's harness is told beside Hermes's own instructions for the card."""
    lacks = [name for power, name in (('subagents', 'starting subagents'), ('shell', 'running commands'),
                                      ('web_search', 'searching the web'), ('web_read', 'reading web pages'))
             if not step[power]]
    return '\n'.join([
        f'You are the model of one step of a workflow, running in {runner.title}. The instructions above are '
        "Hermes's own for this card: follow them as its model would.",
        f"{runner.tool_hint} Where those instructions name a Hermes tool (kanban_show, kanban_complete, memory…), call "
        'that one; Hermes runs it with its own rules. Use your own tools for files, the shell and the web. The card '
        'is done only when you call kanban_complete.',
        f"Work in {folder}; you may write only in {', '.join(folders)}.",
        'Nobody is here to approve anything. These are refused: '
        + '; '.join(list(guard_kit.CATEGORIES.values()) + lacks).replace("the chat's folders", 'these folders')
        + '. When one is refused, do not try it another way: say in your summary what is left.',
        'What you leave running in the background is stopped when you finish.',
        'Your summary and reports are read in Hermes as Markdown, not in a terminal: put commands, code and logs in '
        'fenced code blocks that name their language, and paths and identifiers in `backticks`.'])


def hub_lines(runner, label, folder, folders, modes=None, step=None, platform=None):
    if step:
        return step_lines(runner, label, folder, folders, step)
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
    lines.append(format_lines(runner, platform))
    return '\n'.join(lines)


def _tail(run_dir, lines=4):
    try:
        text = (Path(run_dir) / 'stderr.log').read_text(errors='replace').strip().splitlines()[-lines:]
    except (OSError, TypeError):
        return ''
    return ('\n\n' + '\n'.join(text)[-600:]) if text else ''


# --- wiring: one engine per process, Hermes's request middleware ------------------------------------------------

RUNNING = '_hermes_hub_running'  # in sys.modules: each Hermes home's engine, for the next load of this plugin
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
            _ENGINE = _take_over(Engine(hermes_home()))
        return _ENGINE


def _take_over(new):
    """Hermes loads its plugins again in a running gateway (a plugin added, switched or updated, and once after it
    starts), each time as new modules. The turns under way go to the new engine: without them the next model call of a
    chat would start its harness a second time, with the first left waiting for an answer that never comes."""
    kept = sys.modules.setdefault(RUNNING, types.ModuleType(RUNNING))  # outlives the plugin's own modules
    engines = kept.__dict__.setdefault('engines', {})
    old = engines.get(str(new.home))
    if old is not None:
        new.turns, new.lock, old.replaced = old.turns, old.lock, True
    engines[str(new.home)] = new
    return new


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
        profile.check_handler = engine().check_model  # agent-routing: its map's checks, and ending a step's harness
        profile.stop_handler = engine().stop_step
        profile.note_handler = engine().note_step
        profile.routes_source = lambda: routes(home)
        engine().catalog_listener = getattr(profile, 'refresh_efforts', None)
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


def _list_in_background(hub):
    def run():
        try:
            hub.refresh_catalog()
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
    if attach() and not in_kanban():  # only a loaded provider needs a live catalog
        _list_in_background(engine())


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
