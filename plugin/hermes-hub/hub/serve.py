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

Slice 1 serves ``hermes_recall`` (Hindsight, read only). ``hermes_tool`` and ``hermes_routing`` follow.
"""
import json
import socket
import struct
import threading
import time
from pathlib import Path

from . import NAME, sessions
from .harness_kit import priors
from .harness_kit import server as kit

DATA = Path('plugin-data') / NAME
SLOTS = 4  # calls running at once, all harnesses together
CALLS = 'calls.jsonl'
CALLS_KEEP = 500
PROCESS_SECONDS = 60  # how long a caller's harness process is remembered
SOL_LOCAL, LOCAL_PEERPID = 0, 0x002  # macOS <sys/un.h>; Python does not name them
OFF_SESSION = ("hermes: the user has not turned their Hermes hub on in this session. If they want Hermes here, "
               "they say \"use my Hermes hub\" in a prompt; do not ask them for it unless Hermes would clearly help.")
BUSY = 'hermes: Hermes is busy with other hub calls; try again in a moment.'
OFF = 'hermes: the user has switched their Hermes hub off in its settings.'
INSTRUCTIONS = ("Hermes, the user's own agent, for this session, but only once the user has asked for it with "
                "\"use my Hermes hub\". Read-only.")

RECALL = {
    'description': ("Search the user's Hermes memory (Hindsight) for what it knows about a question: their decisions, "
                    "preferences and facts about their projects. Read only; it runs no model."),
    'inputSchema': {'type': 'object', 'properties': {
        'query': {'type': 'string', 'description': 'what to look for, in a sentence'}}, 'required': ['query']}}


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


class HubBridge(kit.Bridge):
    """The kit's Bridge with the session gate and the shared limit on calls running at once."""

    def __init__(self, home, harness, slots, *, gate=True, find_process=None, serving=None, **options):
        folder = serve_dir(home, harness)
        folder.mkdir(parents=True, exist_ok=True)
        super().__init__(f'hub-{harness}', [], folder, folder / CALLS, label='hermes', subject='session',
                         audience="the user's sessions", scope='this session', host='Hermes',
                         server_info='hermes-hub', prefix='hub-', call_prefix='hub', **options)
        self.home, self.harness, self.slots, self.gate = Path(home), harness, slots, gate
        self.serving = serving or (lambda: True)
        self.find_process = find_process or sessions.harness_process
        self.known = {}  # peer pid -> (when, harness process)
        self.known_lock = threading.Lock()
        self.finding = threading.Lock()  # one lookup at a time: a burst starts no crowd of `ps` in the gateway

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

    def on(self, request):
        """Whether the call comes from a session the user turned the hub on in."""
        meta = request.get('meta') if isinstance(request.get('meta'), dict) else {}
        conversation = (meta.get('antigravity.google/root_conversation_id') or
                        meta.get('antigravity.google/conversation_id'))
        if self.harness == 'antigravity' and conversation and sessions.is_on(
                self.home, sessions.key('antigravity', {'conversationId': conversation})):
            return True
        return sessions.on_for_process(self.home, self.harness, self.process_of(request.get('peer_pid')))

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
        if self.gate and not self.on(request):
            self._note(request, 'off-session')
            return OFF_SESSION, True
        if not self.slots.acquire(blocking=False):
            self._note(request, 'busy')
            return BUSY, True
        try:
            return super().answer(request)
        finally:
            self.slots.release()


def _trim(path, keep=CALLS_KEEP):
    try:
        lines = Path(path).read_text(errors='replace').splitlines()
    except OSError:
        return
    if len(lines) > keep * 2:
        Path(path).write_text('\n'.join(lines[-keep:]) + '\n')


class Service:
    """The hub's servers in the gateway: one per harness set up, while serving is on."""

    def __init__(self, home, harnesses, *, slots=SLOTS, gate=True, find_process=None, serving=None):
        self.home, self.harnesses = Path(home), list(harnesses)
        self.slots = threading.BoundedSemaphore(slots)
        self.gate, self.find_process, self.serving = gate, find_process, serving
        self.bridges = {}

    def start(self):
        for harness in self.harnesses:
            if harness in self.bridges:
                continue
            bridge = HubBridge(self.home, harness, self.slots, gate=self.gate, find_process=self.find_process,
                               serving=self.serving, local={'hermes_recall': recall_tool(self.home)})
            _trim(bridge.evidence)
            bridge.start()
            self.bridges[harness] = bridge
        return self

    def stop(self):
        for bridge in self.bridges.values():
            bridge.stop()
        self.bridges = {}

    def spec_path(self, harness):
        return serve_dir(self.home, harness) / kit.SPEC_NAME
