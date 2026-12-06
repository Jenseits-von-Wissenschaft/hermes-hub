"""HB3: the hub's MCP server for the user's own sessions, run in the Hermes gateway (docs/ROADMAP.md, "HB3 design").

One server per harness that is set up, each with its own socket and token (``harness_kit.server.Bridge``), and its
spec at a stable path, ``<home>/plugin-data/hermes-hub/serve/<harness>/hermes-tools.json``, that the harness's
``hermes`` MCP server (``bin/hermes-tools``, the kit's proxy) reads. A gateway restart writes a new socket and
token there, and running proxies read it again (kit 0.4.0).

- **On request.** A call is answered only for a session the user turned the hub on in (``sessions.py``): the
  server reads the caller's pid from the socket, finds the harness process it runs under, and looks for it among
  the sessions that are on; Antigravity's conversation id in the call's ``meta`` counts too.
- **Never holds the gateway.** Each connection is a thread of its own, at most ``SLOTS`` calls run at once, and a
  call past that is refused at once ("busy"). Nothing here runs on the gateway's event loop.
- **Records.** One line per call in ``serve/<harness>/calls.jsonl``: tool, ok, seconds, size, never arguments or
  results; refusals are marked.

Tools: ``hermes_recall`` (Hindsight, read only) and ``hermes_tool``, which lists, describes and runs the Hermes tools
the user switched on for the harness (``switches.py``). Those run through Hermes's own dispatch with its hooks, in a
context where no approval is ever granted: Hermes's gate finds no one to ask in a hub thread and refuses (see
``refusing_approvals``). ``hermes_routing`` shows the user's routed work while agent-routing is installed, through
routing's own ``routing_workflow`` tool and nothing else (decision 61; ``routing_view.py``): status and updates,
handoffs (routing 1.26.0), and steering (1.27.0; the user's choice on Dec 5): a note goes straight to a step, marked
as this session agent's; a stop or restart is a proposal the user confirms with ``/routing steer <id>``.
"""
import json
import os
import re
import socket
import struct
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from . import NAME, harnesses, routing_view, sessions, switches, writeback
from .harness_kit import priors, rules
from .harness_kit import server as kit

DATA = Path('plugin-data') / NAME
SLOTS = 4  # calls running at once, all harnesses together
CALLS = 'calls.jsonl'
CALLS_KEEP = 500
PROCESS_SECONDS = 60  # how long a caller's harness process is remembered
CATALOGUE_SECONDS = 60  # how long the list of tools the hub can serve is reused
CATALOGUE_DELAY = 30  # after the gateway starts, when the list is first written (MCP servers connect meanwhile)
SOL_LOCAL, LOCAL_PEERPID = 0, 0x002  # macOS <sys/un.h>; Python does not name them
OFF_SESSION = ("hermes: the user has not turned their Hermes hub on in this session. If they want Hermes here, "
               "they say \"use my Hermes hub\" in a prompt; do not ask them for it unless Hermes would clearly help.")
BUSY = 'hermes: Hermes is busy with other hub calls; try again in a moment.'
OFF = 'hermes: the user has switched their Hermes hub off in its settings.'
OFF_HARNESS = ('hermes: the user has set the Hermes hub to Off for {label}, so it serves nothing here. Do not ask '
               'them to change it unless Hermes would clearly help.')
INSTRUCTIONS = ("Hermes, the user's own agent, for this session, but only once the hub is on in it (the user said "
                "\"use my Hermes hub\", or chose Always for this harness): hermes_recall searches what Hermes remembers about the user; hermes_tool "
                "lists, describes and runs the Hermes tools the user switched on for this harness; hermes_routing "
                "shows the user's routed work (agent-routing), what changed since this session last looked, "
                "proposes work for routing that only the user can start, sends a note to a routed step, and "
                "proposes stopping or restarting one, which only the user can confirm; hermes_save keeps a note in "
                "Hermes's memory when the user asks for it.")
NO_ROUTING = ('hermes: agent-routing is not installed in Hermes, so there is no routed work to show. The rest of '
              'the hub works without it.')
APPROVAL = ("hermes: {name} needs the user's approval in Hermes, and the hub never asks for approvals, so it did not "
            "run. If the user wants it, they run it in Hermes itself.")

RECALL = {
    'description': ("Search the user's Hermes memory (Hindsight) for what it knows about a question: their decisions, "
                    "preferences and facts about their projects. Read only; it runs no model."),
    'inputSchema': {'type': 'object', 'properties': {
        'query': {'type': 'string', 'description': 'what to look for, in a sentence'}}, 'required': ['query']}}


TOOL = {
    'description': ("List, describe or run the Hermes tools the user switched on for this harness: tools they added to "
                    "Hermes such as image generation, vision, speech, video or MCP servers, and their connected "
                    "accounts, read only. With no arguments: the tools switched on. With name and describe: true: "
                    "that tool's description and arguments. With name and arguments: Hermes runs it, with the same "
                    "rules as for its own agents."),
    'inputSchema': {'type': 'object', 'properties': {
        'name': {'type': 'string', 'description': 'the Hermes tool; leave it out to list the tools switched on'},
        'describe': {'type': 'boolean', 'description': "true: give the tool's description and arguments, run nothing"},
        'arguments': {'type': 'object', 'description': "the tool's arguments, as its description gives them"}}}}


SAVE_WHERE = ('hindsight', 'memory', 'user')
SAVE_TEXT = 2000
SAVE = {
    'description': ("Save something to the user's Hermes memory, only when the user asks you to (\"save this to "
                    "Hermes\", \"keep this in my Hermes memory\"). where hindsight (the default): a note Hermes can "
                    "recall later, tagged with this harness and project. where memory: an entry in Hermes's own notes "
                    "(MEMORY.md: the environment, conventions, lessons). where user: an entry about the user "
                    "(USER.md: who they are, their preferences). One fact per call, in plain words, never a secret; "
                    "Hermes refuses entries over its limits or that look unsafe. This session's conversation is "
                    "kept in Hindsight anyway; save only what the user wants remembered as such."),
    'inputSchema': {'type': 'object', 'properties': {
        'text': {'type': 'string', 'description': f'what to keep, as one plain fact (at most {SAVE_TEXT} characters)'},
        'where': {'type': 'string', 'enum': list(SAVE_WHERE), 'description': 'hindsight (default), memory or user'}},
        'required': ['text']}}


def save_note(home, harness, session, cwd, text, where='hindsight', *, server=None, send=None, memory=None):
    """One hermes_save: (answer text, failed)."""
    text = ' '.join(str(text or '').split())
    if not text:
        return json.dumps({'error': 'hermes: nothing to save: text is empty'}), True
    if len(text) > SAVE_TEXT:
        return json.dumps({'error': f'hermes: at most {SAVE_TEXT} characters; save one fact per call'}), True
    if where not in SAVE_WHERE:
        return json.dumps({'error': f"hermes: where is one of {', '.join(SAVE_WHERE)}"}), True
    masked = writeback.redact(text)
    note = {'masked': True} if masked != text else {}
    if where == 'hindsight':
        server = server or priors.hindsight(home)
        if server is None:
            return json.dumps({'error': 'hermes: Hindsight is not the memory provider here, or its server is not local'}), True
        label = harnesses.LABELS.get(harness, harness)
        item = {'content': masked, 'document_id': writeback.document_id(session or f'{harness}:unknown') + '-notes',
                'context': f'a note the user asked to keep, from their {label} session in {cwd}',
                'tags': writeback.tags(harness, session or f'{harness}:unknown', cwd, 'kind:note'),
                'update_mode': 'append', 'timestamp': writeback._iso(time.time())}
        problem = (send or writeback.retain)(server, item)
        if problem:
            return json.dumps({'error': f'hermes: not saved: {problem}'}), True
        return json.dumps({'saved': 'hindsight', **note}), False
    if memory is None:
        from tools.memory_tool import load_on_disk_store, memory_tool
        memory = lambda target, content: memory_tool(action='add', target=target, content=content,
                                                     store=load_on_disk_store())
    with refusing_approvals():
        answer = memory(where, masked)
    try:
        parsed = json.loads(answer)
    except (TypeError, ValueError):
        parsed = {'result': str(answer)[:1000]}
    failed = isinstance(parsed, dict) and parsed.get('success') is False
    if isinstance(parsed, dict):
        parsed.update({'saved': None if failed else where, **note})
    return json.dumps(parsed), failed


ROUTING_ACTIONS = ('status', 'updates', 'handoff', 'note', 'stop', 'restart', 'withdraw')
ROUTING = {
    'description': ("The user's routed work in Hermes (agent-routing: workflows whose steps run on chosen models, many "
                    "in Codex CLI, Claude Code or Antigravity). action status (the default): the running workflows, "
                    "the last that ended and pending proposals, with each step's model, state and summary; with "
                    "workflow_id, that workflow in full. action updates: what changed since this session last looked. "
                    "action handoff: propose work for routing (text: the instruction, as the user would give it); only "
                    "the user can start it, by typing the command it returns in Hermes. action note: send a note to "
                    "one step at work or waiting (workflow_id, step_id, text); it reaches the agent at once, marked as "
                    "written by you, not by the user, so send one only when the user wants it. action stop or "
                    "restart: propose stopping one step, or restarting it with a note (text: the note; for stop, why); "
                    "only the user can confirm it, by typing the command it returns in Hermes. action withdraw: take "
                    "back a proposal not yet started or done (handoff_id or steer_id)."),
    'inputSchema': {'type': 'object', 'properties': {
        'action': {'type': 'string', 'enum': list(ROUTING_ACTIONS),
                   'description': 'status (default), updates, handoff, note, stop, restart or withdraw'},
        'workflow_id': {'type': 'string', 'description': 'status: one workflow in full; note, stop, restart: the '
                                                         'workflow of the step'},
        'step_id': {'type': 'string', 'description': 'note, stop, restart: the step, as status names it'},
        'text': {'type': 'string', 'description': 'handoff: the work for routing, as an instruction (at most 8000 '
                                                  'characters); note: the note; restart: the note the new agent '
                                                  'starts with; stop: why, optional (at most 4000 characters)'},
        'handoff_id': {'type': 'string', 'description': 'withdraw: the handoff to take back'},
        'steer_id': {'type': 'string', 'description': 'withdraw: the stop or restart to take back'}}}}
HANDOFF_TEXT = 8000
NOTE_TEXT = 4000


# The ``_meta`` keys that name the calling session: the Antigravity app runs many conversations in one process, and
# OpenCode every session in one background service (OpenCode 2.0.32 sends ``ai.opencode/sessionID`` with every
# tools/call, code mode too; probed on 2026-12-04). Where no process names a session (META_ONLY), the meta alone does.
META_SESSION = {'antigravity': ('antigravity.google/root_conversation_id', 'antigravity.google/conversation_id'),
                'opencode': ('ai.opencode/sessionID',)}
META_ONLY = ('opencode',)


def routing_call(arguments):
    """routing's ``routing_workflow`` tool through Hermes's dispatch, or None while agent-routing is not loaded."""
    from tools.registry import registry
    if 'routing_workflow' not in registry.get_all_tool_names():
        return None
    from model_tools import handle_function_call
    with refusing_approvals():
        return handle_function_call('routing_workflow', arguments, task_id='hub-routing',
                                    tool_call_id=f'hub-routing-{time.time():.3f}')


def serve_dir(home, harness):
    return Path(home) / DATA / 'serve' / harness


def peer_pid(conn):
    """The pid of the process at the other end of a Unix socket, or None."""
    try:
        return struct.unpack('i', conn.getsockopt(SOL_LOCAL, LOCAL_PEERPID, 4))[0]
    except (OSError, struct.error):
        pass
    try:  # Linux
        return struct.unpack('3i', conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('3i')))[0]
    except (AttributeError, OSError, struct.error):
        return None


def recall_tool(home):
    def run(arguments):
        found, problem = priors.recall(arguments.get('query'), home=home, max_chars=priors.LOOKUP_CHARS,
                                       seconds=priors.LOOKUP_SECONDS)
        answer = {'memories': found}
        if problem:
            answer['status'] = problem
        return json.dumps(answer)
    return {'definition': RECALL, 'run': run}


def servable():
    """The Hermes tools the hub can serve now, from Hermes's registry: {name: MCP definition + 'toolset'}."""
    from tools.registry import registry
    names = [name for name in registry.get_all_tool_names() if rules.bridgeable(name)]
    found = {}
    for tool in kit.definitions(names + [rules.CONNECTIONS]):
        tool['toolset'] = (rules.CONNECTIONS if tool['name'] in switches.CONNECTION_TOOLS
                           else rules.toolset_of(tool['name']) or '')
        found[tool['name']] = tool
    return found


@contextmanager
def refusing_approvals():
    """Run a hub call where Hermes's approval gate can grant nothing.

    Each hub call runs on a thread of its own, with none of a chat's context: no session, no platform, no gateway
    notifier. A tool that asks for approval (a plugin rule, say) then gets Hermes's own refusal: "approval
    required" with nobody to ask, or BLOCKED where no human is present (``tools/approval.py``). This also binds the
    interactive flag off, so a stray ``HERMES_INTERACTIVE`` can never route the question to a terminal panel. Only the
    user's own global choices still apply (approvals off, yolo)."""
    token = None
    try:
        from tools import approval_context
        token = approval_context.set_hermes_interactive_context(False)
    except Exception:
        approval_context = None
    try:
        yield
    finally:
        if token is not None:
            try:
                approval_context.reset_hermes_interactive_context(token)
            except Exception:
                pass


def _approval_note(name, text):
    """A refused approval, said plainly: Hermes's text says it is asking the user, but in the hub nobody is asked."""
    try:
        value = json.loads(text)
    except (TypeError, ValueError):
        return text
    error = value.get('error') if isinstance(value, dict) else None
    if isinstance(error, str) and re.search(r'approv', error, re.I):
        value['error'] = APPROVAL.format(name=name)
        value['hermes_said'] = ' '.join(error.split())[:300]
        return json.dumps(value)
    return text


class HubBridge(kit.Bridge):
    """The kit's Bridge with the session gate and the shared limit on calls running at once."""

    def __init__(self, home, harness, slots, *, gate=True, find_process=None, serving=None, switched=None,
                 catalogue=None, routing=None, choice=None, save_options=None, **options):
        folder = serve_dir(home, harness)
        folder.mkdir(parents=True, exist_ok=True)
        super().__init__(f'hub-{harness}', [], folder, folder / CALLS, label='hermes', subject='session',
                         audience="the user's sessions", scope='this session', host='Hermes',
                         server_info='hermes-hub', prefix='hub-', call_prefix='hub', **options)
        self.home, self.harness, self.slots, self.gate = Path(home), harness, slots, gate
        self.save_options = save_options or {}  # hermes_save's Hindsight and memory, in tests
        self.serving = serving or (lambda: True)
        self.switched = switched or (lambda: [])  # this harness's switches (switches.py)
        self.choice = choice or (lambda: 'ask')  # this harness's choice: off, ask or always (use.py)
        self.catalogue = catalogue or (lambda: {})  # the tools the hub can serve: {name: definition + toolset}
        self.routing = routing or (lambda arguments: None)  # routing_workflow, or None without agent-routing
        self.watcher = routing_view.Watcher()
        self.find_process = find_process or sessions.harness_process
        self.known = {}  # peer pid -> (when, harness process)
        self.known_lock = threading.Lock()
        self.finding = threading.Lock()  # one lookup at a time: a burst starts no crowd of `ps` in the gateway

    def start(self):
        """The kit's, with the hub's own instructions in the spec (hermes_tool runs tools: not only context)."""
        command = super().start()
        target = self.run_dir / kit.SPEC_NAME
        try:
            spec = json.loads(target.read_text())
            spec['instructions'] = INSTRUCTIONS
            spare = target.with_name(f'.{target.name}.{os.getpid()}')
            spare.write_text(json.dumps(spec))
            os.chmod(spare, 0o600)
            os.replace(spare, target)
        except (OSError, ValueError):
            pass
        return command

    def _serve(self, conn):  # the kit's, with the caller's pid
        with conn:
            data = b''
            while not data.endswith(b'\n'):
                chunk = conn.recv(65536)
                if not chunk:
                    return
                data += chunk
            try:
                request = json.loads(data.decode('utf-8', 'replace'))
            except ValueError:
                return
            if isinstance(request, dict):
                request['peer_pid'] = peer_pid(conn)
            text, is_error = self.answer(request)
            reply = {'result': text, 'error': is_error}
            if not self.trusted(request):
                reply['refused'] = True
            conn.sendall((json.dumps(reply) + '\n').encode())

    def process_of(self, pid):
        if not pid:
            return None
        now = time.time()
        with self.known_lock:
            seen = self.known.get(pid)
            if seen and now - seen[0] < PROCESS_SECONDS:
                return seen[1]
        with self.finding:
            with self.known_lock:  # found by another call while this one waited
                seen = self.known.get(pid)
                if seen and now - seen[0] < PROCESS_SECONDS:
                    return seen[1]
            process = self.find_process(self.harness, pid)
            with self.known_lock:
                self.known = {k: v for k, v in self.known.items() if now - v[0] < PROCESS_SECONDS}
                self.known[pid] = (now, process)
        return process

    def _meta_session(self, request):
        """The session a call names in its ``_meta`` (``sessions.json``'s key), or None: Antigravity's conversation,
        OpenCode's session."""
        meta = request.get('meta') if isinstance(request.get('meta'), dict) else {}
        for name in META_SESSION.get(self.harness, ()):
            if meta.get(name):
                return f'{self.harness}:{str(meta[name])[:120]}'
        return None

    def on(self, request):
        """Whether the call comes from a session the user turned the hub on in."""
        session = self._meta_session(request)
        if session and sessions.is_on(self.home, session):
            return True
        if self.harness in META_ONLY:
            return False
        return sessions.on_for_process(self.home, self.harness, self.process_of(request.get('peer_pid')))

    def caller_session(self, request):
        """The sessions.json entry of the calling session ({'cwd', ...}), or {}."""
        session = self._meta_session(request)
        if session:
            return sessions.load(self.home).get(session) or {}
        if self.harness in META_ONLY:
            return {}
        return sessions.entry_for_process(self.home, self.harness, self.process_of(request.get('peer_pid'))) or {}

    def caller(self, request):
        """Which session calls: the session its meta names, else its harness process (for updates)."""
        session = self._meta_session(request)
        if session:
            return session
        process = None if self.harness in META_ONLY else self.process_of(request.get('peer_pid'))
        return f"{self.harness}:{process['pid']}:{process['started']}" if process else f'{self.harness}:unknown'

    def _note(self, request, why):
        line = {'kind': 'bridge', 'tool': str(request.get('name') or '')[:80], 'ok': False, 'refused': why,
                'at': round(time.time(), 3)}
        try:
            with open(self.evidence, 'a') as handle:
                handle.write(json.dumps(line) + '\n')
        except OSError:
            pass

    def answer(self, request):
        if not self.trusted(request):
            return super().answer(request)
        if not self.serving():
            self._note(request, 'off')
            return OFF, True
        if self.choice() == 'off':
            self._note(request, 'off-harness')
            return OFF_HARNESS.format(label=harnesses.LABELS.get(self.harness, self.harness)), True
        if self.gate and not self.on(request):
            self._note(request, 'off-session')
            return OFF_SESSION, True
        if not self.slots.acquire(blocking=False):
            self._note(request, 'busy')
            return BUSY, True
        try:
            arguments = request.get('arguments') if isinstance(request.get('arguments'), dict) else {}
            if request.get('name') == 'hermes_tool':
                return self.hermes_tool(arguments)
            if request.get('name') == 'hermes_routing':
                return self.hermes_routing(arguments, request)
            if request.get('name') == 'hermes_save':
                return self.hermes_save(arguments, request)
            return super().answer(request)
        finally:
            self.slots.release()

    def hermes_tool(self, arguments):
        """(text, failed) for one hermes_tool call: list, describe or run; one record with the tool it named."""
        name = str(arguments.get('name') or '').strip()[:200]
        action = 'list' if not name else 'describe' if arguments.get('describe') is True else 'run'
        with self.lock:
            self.count += 1
            call_id = f'{self.call_prefix}-{self.task_id}-{self.count}'
        started = time.time()
        try:
            text = self._tool_text(name, action, arguments, call_id)
        except Exception as exc:  # the tool failed: the harness sees why
            text = json.dumps({'error': f'{name or "hermes_tool"} failed: {type(exc).__name__}: {exc}'[:1000]})
        return self._record('hermes_tool', action, started, text, inner=name)

    def hermes_save(self, arguments, request):
        """(text, failed) for one hermes_save; recorded with where it saved, never what."""
        started = time.time()
        entry = self.caller_session(request)
        where = str(arguments.get('where') or 'hindsight').strip().lower()
        try:
            text, failed = save_note(self.home, self.harness, self._meta_session(request) or self._session_key(request),
                                     entry.get('cwd') or '', arguments.get('text'), where, **self.save_options)
        except Exception as exc:
            text, failed = json.dumps({'error': f'hermes_save failed: {type(exc).__name__}: {exc}'[:1000]}), True
        self._record('hermes_save', where[:20], started, text)
        return text, failed

    def _session_key(self, request):
        """The recorded session of the calling process, as sessions.json keys it, or None."""
        if self.harness in META_ONLY:
            return None
        process = self.process_of(request.get('peer_pid'))
        found = [key for key, entry in sessions.load(self.home).items()
                 if entry.get('harness') == self.harness and process and entry.get('process') == process]
        return found[-1] if found else None

    def _record(self, tool, action, started, text, inner=None):
        """(text, failed), after one call record: tool, action, ok, seconds, size; never arguments or answers."""
        text = text if isinstance(text, str) else json.dumps(text)
        is_error = kit.failed(text)
        line = {'kind': 'bridge', 'tool': tool, 'action': action, 'ok': not is_error,
                'seconds': round(time.time() - started, 2), 'chars': len(text), 'at': round(time.time(), 3)}
        if inner:
            line['inner'] = inner[:80]
        try:
            with open(self.evidence, 'a') as handle:
                handle.write(json.dumps(line) + '\n')
        except OSError:
            pass
        return text, is_error

    def hermes_routing(self, arguments, request):
        """(text, failed) for one hermes_routing call: status or updates, from routing's own status."""
        action = arguments.get('action') or 'status'
        started = time.time()
        try:
            text = self._routing_text(str(action)[:40], arguments, request)
        except Exception as exc:
            text = json.dumps({'error': f'hermes_routing failed: {type(exc).__name__}: {exc}'[:1000]})
        return self._record('hermes_routing', str(action)[:40], started, text)

    def _routing_text(self, action, arguments, request):
        if action not in ROUTING_ACTIONS:
            return json.dumps({'error': f"hermes: hermes_routing has {', '.join(ROUTING_ACTIONS)}, not {action}"})
        if action in ('note', 'stop', 'restart') or (action == 'withdraw' and arguments.get('steer_id')):
            return self._steer_text(action, arguments, request)
        if action in ('handoff', 'withdraw'):
            return self._handoff_text(action, arguments, request)
        raw = self.routing({'action': 'status'})
        if raw is None:
            return json.dumps({'error': NO_ROUTING})
        try:
            status = json.loads(raw)
        except (TypeError, ValueError):
            status = {'error': str(raw)[:300]}
        if not isinstance(status, dict) or status.get('error'):
            problem = status.get('error') if isinstance(status, dict) else status
            return json.dumps({'error': f'hermes: routing could not give its status: {str(problem)[:300]}'})
        workflow_id = str(arguments.get('workflow_id') or '').strip()[:120]
        if action == 'status':
            if not workflow_id:
                self.watcher.look(self.caller(request), status)  # updates count from here
            return json.dumps(routing_view.summary(status, workflow_id or None))
        found, since = self.watcher.look(self.caller(request), status)
        if found is None:
            return json.dumps(dict(routing_view.summary(status), first_look=True,
                                   note='This session had not looked at routed work before; this is the status. '
                                        'Later updates give what changed.'))
        answer = {'since': routing_view._when(since), 'changes': found}
        if not found:
            answer['note'] = 'Nothing changed since then.'
        return json.dumps(answer)

    def _origin(self, request):
        origin = {'harness': self.harness, 'label': harnesses.LABELS.get(self.harness, self.harness)}
        cwd = self.caller_session(request).get('cwd')
        if cwd:
            origin['cwd'] = cwd
        return origin

    def _ask_routing(self, call, needs):
        """routing's answer to one call as a dict; ``needs``: the version that brought the action."""
        raw = self.routing(call)
        if raw is None:
            return {'error': NO_ROUTING}
        try:
            answer = json.loads(raw)
        except (TypeError, ValueError):
            answer = {'error': str(raw)[:300]}
        if not isinstance(answer, dict):
            answer = {'error': str(answer)[:300]}
        if 'unsupported_action' in str(answer.get('error') or ''):
            return {'error': f'hermes: this agent-routing cannot do that yet (it comes with {needs})'}
        return answer

    def _steer_text(self, action, arguments, request):
        """note: straight to the step, marked as this session's agent's; stop and restart: proposals the user
        confirms by typing /routing steer <id> in Hermes (routing 1.27.0)."""
        if action == 'withdraw':
            call = {'action': 'steer_withdraw', 'steer_id': str(arguments.get('steer_id') or '').strip()[:40]}
            return json.dumps(self._ask_routing(call, 'agent-routing 1.27.0'))
        workflow_id = str(arguments.get('workflow_id') or '').strip()[:120]
        step_id = str(arguments.get('step_id') or '').strip()[:120]
        text = str(arguments.get('text') or '').strip()
        if not workflow_id or not step_id:
            return json.dumps({'error': f'hermes: {action} needs workflow_id and step_id, as status names them'})
        if action in ('note', 'restart') and not text:
            what = 'the note' if action == 'note' else 'the note the new agent starts with'
            return json.dumps({'error': f'hermes: {action} needs text: {what}'})
        if len(text) > NOTE_TEXT:
            return json.dumps({'error': f'hermes: the text is at most {NOTE_TEXT} characters'})
        call = {'workflow_id': workflow_id, 'step_id': step_id, 'origin': self._origin(request)}
        if action == 'note':
            call.update(action='session_note', text=text)
        else:
            call.update(action='steer_propose', kind=action, **({'note': text} if text else {}))
        answer = self._ask_routing(call, 'agent-routing 1.27.0')
        if answer.get('steer_id'):
            confirm = answer.get('confirm') or '/routing steer ' + answer['steer_id']
            answer['tell_the_user'] = (f'Nothing happens until you type {confirm} in a Hermes chat; Hermes also shows '
                                       f"it on your next turn there. It expires in {answer.get('expires_in_hours') or 24} "
                                       'hours.')
        return json.dumps(answer)

    def _handoff_text(self, action, arguments, request):
        if action == 'withdraw':
            handoff_id = str(arguments.get('handoff_id') or '').strip()[:40]
            if not handoff_id:
                return json.dumps({'error': 'hermes: withdraw needs the handoff_id or steer_id the proposal returned'})
            call = {'action': 'handoff_withdraw', 'handoff_id': handoff_id}
        else:
            text = str(arguments.get('text') or '').strip()
            if not text:
                return json.dumps({'error': 'hermes: handoff needs text: the work for routing, as an instruction'})
            if len(text) > HANDOFF_TEXT:
                return json.dumps({'error': f'hermes: a handoff is at most {HANDOFF_TEXT} characters'})
            call = {'action': 'handoff_propose', 'text': text, 'origin': self._origin(request)}
        answer = self._ask_routing(call, 'agent-routing 1.26.0')
        if action == 'handoff' and answer.get('handoff_id'):
            answer['tell_the_user'] = (f"To start it, type {answer.get('start') or '/routing handoff ' + answer['handoff_id']} "
                                       'in a Hermes chat. Hermes also shows it on your next turn there.')
        return json.dumps(answer)

    def _tool_text(self, name, action, arguments, call_id):
        tools = self.catalogue()
        on = [tool for tool in switches.resolve(self.switched(), tools) if tool in tools]
        switch = f'hermes hub tools {self.harness} on'
        if action == 'list':
            rows = [{'name': tool, 'toolset': tools[tool].get('toolset') or '',
                     'summary': switches.summary(tools[tool].get('description'))} for tool in on]
            note = ("Call hermes_tool with a name and describe: true for a tool's arguments, then with the name and "
                    "its arguments to run it." if rows else
                    f"No Hermes tools are switched on for this harness. The user switches them on with `{switch} "
                    "<tool>` or in Settings → Plugins → hermes-hub; do not ask them unless a Hermes tool would "
                    "clearly help.")
            return json.dumps({'tools': rows, 'note': note})
        if name not in on:
            if name in tools:
                return json.dumps({'error': f'hermes: {name} is not switched on for this harness. The user can '
                                            f'switch it on with `{switch} {name}`.'})
            return json.dumps({'error': f'hermes: {name} is not a Hermes tool the hub serves. Call hermes_tool with '
                                        'no arguments for the tools switched on.'})
        if action == 'describe':
            tool = tools[name]
            return json.dumps({'name': name, 'description': tool.get('description') or '',
                               'arguments': tool.get('inputSchema') or {'type': 'object', 'properties': {}}})
        given = arguments.get('arguments') if isinstance(arguments.get('arguments'), dict) else {}
        if name not in switches.CONNECTION_TOOLS and not rules.bridgeable(name):  # a stale list: the rules decide
            return json.dumps({'error': f'hermes: {name} is never served to harnesses'})
        with refusing_approvals():
            if name == 'connections_search':
                queries = given.get('queries')
                return self.search(queries if isinstance(queries, list) else [str(queries or '')])
            if name == 'connections_read':
                read = str(given.get('name') or '')
                if not rules.connector_read(read):
                    return json.dumps({'error': f'hermes: {read or "this action"} is not a read action; connected '
                                                "accounts are read only for the user's sessions"})
                inner = given.get('arguments') if isinstance(given.get('arguments'), dict) else {}
                return _approval_note(read, self.call(read, inner, call_id))
            return _approval_note(name, self.call(name, given, call_id))


def _unreachable(arguments):  # HubBridge.answer runs these itself; the entry gives the kit their definitions
    return json.dumps({'error': 'hermes: this tool did not run'})


def _trim(path, keep=CALLS_KEEP):
    try:
        lines = Path(path).read_text(errors='replace').splitlines()
    except OSError:
        return
    if len(lines) > keep * 2:
        Path(path).write_text('\n'.join(lines[-keep:]) + '\n')


class Service:
    """The hub's servers in the gateway: one per harness set up, while serving is on."""

    def __init__(self, home, harnesses, *, slots=SLOTS, gate=True, find_process=None, serving=None, switched=None,
                 find_tools=None, delay=CATALOGUE_DELAY, routing=None, choice=None, **options):
        self.home, self.harnesses = Path(home), list(harnesses)
        self.options = options  # for each HubBridge (the kit's call and search, in tests)
        self.slots = threading.BoundedSemaphore(slots)
        self.gate, self.find_process, self.serving = gate, find_process, serving
        self.switched = switched or (lambda harness: [])  # harness -> its switches
        self.choice = choice or (lambda harness: 'ask')  # harness -> off, ask or always
        self.find_tools = find_tools or servable
        self.routing = routing or routing_call
        self.delay = delay
        self.found, self.found_at = {}, 0.0
        self.found_lock = threading.Lock()
        self.bridges = {}
        self.timer = None

    def tools(self, fresh=False):
        """The tools the hub can serve (from Hermes's registry, reused for a minute); each new list is recorded in
        ``serve/catalogue.json`` for ``hermes hub tools``."""
        with self.found_lock:
            if fresh or time.time() - self.found_at >= CATALOGUE_SECONDS:
                try:
                    found = self.find_tools()
                except Exception:
                    found = None
                if isinstance(found, dict):
                    if fresh or set(found) != set(self.found) or not self.found_at:
                        switches.write_catalogue(self.home, found.values())
                    self.found = found
                self.found_at = time.time()
            return self.found

    def _first_list(self):
        try:
            self.tools(fresh=True)
        except Exception:
            pass

    def start(self):
        for harness in self.harnesses:
            if harness in self.bridges:
                continue
            bridge = HubBridge(self.home, harness, self.slots, gate=self.gate, find_process=self.find_process,
                               serving=self.serving, switched=lambda harness=harness: self.switched(harness),
                               catalogue=self.tools, routing=self.routing,
                               choice=lambda harness=harness: self.choice(harness), **self.options,
                               local={'hermes_recall': recall_tool(self.home),
                                      'hermes_tool': {'definition': TOOL, 'run': _unreachable},
                                      'hermes_routing': {'definition': ROUTING, 'run': _unreachable},
                                      'hermes_save': {'definition': SAVE, 'run': _unreachable}})
            _trim(bridge.evidence)
            bridge.start()
            self.bridges[harness] = bridge
        if self.delay is not None and self.timer is None:
            self.timer = threading.Timer(self.delay, self._first_list)
            self.timer.daemon = True
            self.timer.start()
        return self

    def stop(self):
        if self.timer is not None:
            self.timer.cancel()
            self.timer = None
        for bridge in self.bridges.values():
            bridge.stop()
        self.bridges = {}

    def spec_path(self, harness):
        return serve_dir(self.home, harness) / kit.SPEC_NAME
