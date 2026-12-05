"""The Hermes side of the tool server: a private socket that a harness's MCP proxy (``proxy.py``) forwards calls to.

Each call runs through Hermes's own tool dispatch (``model_tools.handle_function_call``), so Hermes's hooks run
first, and with them whatever checks the carrying plugin registered. One token per server: a request without it is
refused. Every call leaves one evidence line (tool, ok, seconds), never its arguments or result.

The carrying plugin may add read-only tools of its own (``local``: a routed step's brief and notes, the priors):
they answer in this process without Hermes's dispatch, with the same token and evidence lines.

The wording of refusals and of the instructions the harness sees comes from the caller (``label``, ``subject``,
``audience``, ``scope``), so each plugin keeps its own voice.
"""
import json
import os
import secrets
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

from . import rules

PROXY = Path(__file__).with_name('proxy.py')
SPEC_NAME = 'hermes-tools.json'
BACKLOG = 128  # connections waiting to be accepted; past that a client's connect fails


def definitions(names):
    """MCP tool definitions for the served tools, from Hermes's registry (its schemas, as Hermes's agents see them)."""
    found = []
    plain = [n for n in names if n != rules.CONNECTIONS]
    try:
        from tools.registry import registry
        schemas = registry.get_definitions(set(plain), quiet=True)
    except Exception:
        schemas = []
    for schema in schemas:
        function = schema.get('function') if isinstance(schema, dict) else None
        if isinstance(function, dict) and function.get('name') in plain:
            found.append({'name': function['name'], 'description': str(function.get('description') or ''),
                          'inputSchema': function.get('parameters') or {'type': 'object', 'properties': {}}})
    if rules.CONNECTIONS in names:
        found += [dict(tool) for tool in rules.CONNECTION_TOOLS]
    return found


def hermes_call(task_id):
    """Run one tool call through Hermes's dispatch: hooks (with the carrying plugin's checks), then the tool."""
    def call(name, arguments, call_id):
        from model_tools import handle_function_call
        return handle_function_call(name, arguments, task_id=task_id, tool_call_id=call_id)
    return call


def search_connections(queries):
    """Read actions of the user's connected accounts matching the queries, from Hermes's connector search."""
    from tools.connectors.search import connector_entries_by_group
    groups, failure = connector_entries_by_group([str(q) for q in queries][:5])
    found, seen = [], set()
    for group in groups:
        for entry in group:
            if entry.name in seen or not rules.connector_read(entry.name):
                continue
            seen.add(entry.name)
            function = entry.schema.get('function') or {}
            found.append({'name': entry.name, 'description': entry.description[:400],
                          'parameters': function.get('parameters')})
    answer = {'actions': found}
    if failure:
        answer['status'] = failure
    return json.dumps(answer)


def failed(text):
    """Whether a tool's JSON answer reports an error."""
    try:
        value = json.loads(text)
    except (TypeError, ValueError):
        return False
    return isinstance(value, dict) and bool(value.get('error')) and not value.get('success')


class Bridge:
    """A private socket the harness's MCP proxy forwards calls to, while the client (a step, a session) runs.

    ``label`` starts every refusal; ``subject`` names the client ("step"); ``audience`` who connected accounts are
    read only for; ``scope`` whom Hermes runs the tools for, in the instructions the harness sees; ``host`` who
    answers, in the proxy's own failures; ``prefix`` the socket folder's name (Unix socket paths are short on macOS)."""

    def __init__(self, task_id, tools, run_dir, evidence, *, call=None, search=None, label='hermes',
                 subject='session', audience='these sessions', scope='this session', host='Hermes',
                 server_info='hermes-tools', prefix='hk-tools-', call_prefix='harness', local=None):
        self.task_id, self.tools = task_id, list(tools)
        # The carrying plugin's own read-only tools (context tools): {name: {'definition': MCP tool, 'run': f(args)}}.
        # They answer here, not through Hermes's dispatch, and leave the same evidence lines marked ``context``.
        self.local = dict(local or {})
        self.run_dir, self.evidence = Path(run_dir), evidence
        self.call = call or hermes_call(task_id)
        self.search = search or search_connections
        self.label, self.subject, self.audience, self.scope = label, subject, audience, scope
        self.host, self.server_info, self.prefix, self.call_prefix = host, server_info, prefix, call_prefix
        self.token = secrets.token_hex(16)
        self.folder = None
        self.listener = None
        self.count = 0
        self.lock = threading.Lock()

    def start(self):
        """Open the socket and write the spec the harness's MCP proxy reads. Returns the proxy's command."""
        # A short folder of its own (Unix socket paths are short on macOS), private to the user.
        self.folder = tempfile.mkdtemp(prefix=self.prefix, dir='/tmp' if os.path.isdir('/tmp') else None)
        os.chmod(self.folder, 0o700)
        path = os.path.join(self.folder, 's')
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.listener.bind(path)
        self.listener.listen(BACKLOG)
        threading.Thread(target=self._accept, daemon=True).start()
        names = [t for t in self.tools if t != rules.CONNECTIONS] + (
            [t['name'] for t in rules.CONNECTION_TOOLS] if rules.CONNECTIONS in self.tools else [])
        said = []
        if self.local:
            said.append(f"Read-only context from Hermes for {self.scope}: {', '.join(self.local)}.")
        if names:
            said.append(f"Tools the user added to Hermes, run by Hermes for {self.scope} with the same rules as its own "
                        f"agents: {', '.join(names)}.")
        tools = [dict(item['definition'], name=name) for name, item in self.local.items()] + definitions(self.tools)
        spec = {'socket': path, 'token': self.token, 'tools': tools, 'instructions': ' '.join(said),
                'label': self.label, 'subject': self.subject, 'host': self.host, 'server_info': self.server_info}
        spec_path = self.run_dir / SPEC_NAME
        spec_path.write_text(json.dumps(spec))
        os.chmod(spec_path, 0o600)
        return [sys.executable, str(PROXY), str(spec_path)]

    def stop(self):
        try:
            if self.listener is not None:
                self.listener.close()
        finally:
            if self.folder:
                for name in os.listdir(self.folder):
                    try:
                        os.unlink(os.path.join(self.folder, name))
                    except OSError:
                        pass
                try:
                    os.rmdir(self.folder)
                except OSError:
                    pass

    def _accept(self):
        while True:
            try:
                conn, _ = self.listener.accept()
            except OSError:
                return  # closed: the client ended
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn):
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
            text, is_error = self.answer(request)
            reply = {'result': text, 'error': is_error}
            if not self.trusted(request):
                reply['refused'] = True  # a proxy started before a restart reads the new token and tries again
            conn.sendall((json.dumps(reply) + '\n').encode())

    def trusted(self, request):
        return isinstance(request, dict) and secrets.compare_digest(str(request.get('token') or ''), self.token)

    def answer(self, request):
        """(result text, failed) for one forwarded call."""
        if not self.trusted(request):
            return f'{self.label}: this request is not from this {self.subject}', True
        name = str(request.get('name') or '')
        arguments = request.get('arguments') if isinstance(request.get('arguments'), dict) else {}
        with self.lock:
            self.count += 1
            call_id = f'{self.call_prefix}-{self.task_id}-{self.count}'
        started = time.time()
        try:
            if name in self.local:
                text = self.local[name]['run'](arguments)
            elif name == 'connections_search' and rules.CONNECTIONS in self.tools:
                queries = arguments.get('queries')
                text = self.search(queries if isinstance(queries, list) else [str(queries or '')])
            elif name == 'connections_read' and rules.CONNECTIONS in self.tools:
                action = str(arguments.get('name') or '')
                if not rules.connector_read(action):
                    text = json.dumps({'error': f'{self.label}: {action or "this action"} is not a read action; '
                                                f'connected accounts are read only for {self.audience}'})
                else:
                    inner = arguments.get('arguments') if isinstance(arguments.get('arguments'), dict) else {}
                    text = self.call(action, inner, call_id)
            elif name in self.tools and name != rules.CONNECTIONS:
                text = self.call(name, arguments, call_id)
            else:
                text = json.dumps({'error': f'{self.label}: {name} is not granted to this {self.subject}'})
        except Exception as exc:  # the tool failed: the harness sees why, the client goes on
            text = json.dumps({'error': f'{name} failed: {type(exc).__name__}: {exc}'[:1000]})
        text = text if isinstance(text, str) else json.dumps(text)
        is_error = failed(text)
        line = {'kind': 'bridge', 'tool': name, 'ok': not is_error, 'seconds': round(time.time() - started, 2),
                'chars': len(text), 'at': round(time.time(), 3)}  # the answer's size, never its text
        if name in self.local:
            line['context'] = True
        try:
            with open(self.evidence, 'a') as handle:
                handle.write(json.dumps(line) + '\n')
        except OSError:
            pass
        return text, is_error
