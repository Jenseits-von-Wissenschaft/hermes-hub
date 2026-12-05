"""The MCP server a harness starts over stdio for Hermes's tools (harness_kit; docs/EXECUTORS.md).

A harness starts it as one of its MCP servers:
    python3 proxy.py SPEC_JSON
It lists the Hermes tools its client was granted (vision, image generation, speech, crawl4ai, Obsidian, Hindsight…),
as the spec file names them, and forwards each call over a local socket to the Hermes process that serves them
(``server.py``). That process runs the call as Hermes runs its own agents' tool calls, with the carrying plugin's
checks first, and sends the result back. Nothing here runs a tool or holds a key; the socket is private to the user
and every request carries the server's token. Standard library only: it runs in the harness's environment, not in
Hermes, and imports nothing from its package.

The spec's ``label``, ``subject``, ``host`` and ``server_info`` set the wording of this proxy's own failures and its
server name, so each plugin keeps its own voice.

A long-lived serving process (the hub's, in the Hermes gateway) gets a new socket and token when it restarts, and
rewrites the spec: a call that finds no server, or is refused, reads the spec again and tries once more. A spec
that is not there yet gives a server with no tools (``idle``), so the harness does not report a failed server. The
``_meta`` of a call (Antigravity sends its conversation id there) goes along as ``meta``.
"""
import json
import socket
import sys
import threading

PROTOCOL = '2025-06-18'
CALL_SECONDS = 900  # image generation and crawls can take minutes; the harness's own tool timeout is set to match
SERVER = 'hermes'


def ask(spec, name, arguments, meta=None):
    """One call forwarded to the serving Hermes process: (text, is_error, retry), ``retry`` when no server answered
    or it refused the token (it may have restarted with a new one)."""
    label, subject, host = spec.get('label') or 'hermes', spec.get('subject') or 'session', spec.get('host') or 'Hermes'
    request = {'token': spec.get('token'), 'name': name, 'arguments': arguments}
    if isinstance(meta, dict):
        request['meta'] = meta
    request = json.dumps(request) + '\n'
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(CALL_SECONDS)
            conn.connect(spec['socket'])
            conn.sendall(request.encode())
            data = b''
            while not data.endswith(b'\n'):
                chunk = conn.recv(65536)
                if not chunk:
                    break
                data += chunk
    except (OSError, KeyError, TypeError) as exc:
        return f'{label}: {host} did not answer ({exc}); the {subject} may have ended', True, True
    try:
        answer = json.loads(data.decode('utf-8', 'replace'))
    except ValueError:
        return f'{label}: {host} sent no readable answer', True, False
    return str(answer.get('result') or ''), bool(answer.get('error')), bool(answer.get('refused'))


def read_spec(path):
    try:
        with open(path) as handle:
            spec = json.load(handle)
    except (OSError, ValueError):
        return None
    return spec if isinstance(spec, dict) and isinstance(spec.get('tools'), list) else None


IDLE = {'tools': [], 'instructions': 'Hermes is not serving tools here yet.'}


class Server:
    def __init__(self, spec, out=sys.stdout, path=None):
        self.spec, self.path = spec, path
        self.out = out
        self.lock = threading.Lock()
        self.names = {tool['name'] for tool in spec['tools']}

    def send(self, message):
        with self.lock:
            self.out.write(json.dumps(message) + '\n')
            self.out.flush()

    def reply(self, ident, result=None, error=None):
        message = {'jsonrpc': '2.0', 'id': ident}
        if error is not None:
            message['error'] = error
        else:
            message['result'] = result
        self.send(message)

    def call(self, ident, params):
        name = params.get('name')
        if name not in self.names:
            label, subject = self.spec.get('label') or 'hermes', self.spec.get('subject') or 'session'
            self.reply(ident, {'content': [{'type': 'text', 'text': f'{label}: {name} is not granted to this '
                                                                      f'{subject}'}], 'isError': True})
            return
        arguments = params.get('arguments') if isinstance(params.get('arguments'), dict) else {}
        meta = params.get('_meta') if isinstance(params.get('_meta'), dict) else None
        text, is_error, retry = ask(self.spec, name, arguments, meta)
        if retry and self.path:  # the serving process may have restarted: its new socket and token are in the spec
            fresh = read_spec(self.path)
            if fresh and (fresh.get('socket'), fresh.get('token')) != (self.spec.get('socket'), self.spec.get('token')):
                self.spec = fresh
                text, is_error, _ = ask(self.spec, name, arguments, meta)
        self.reply(ident, {'content': [{'type': 'text', 'text': text}], 'isError': is_error})

    def handle(self, message):
        method, ident = message.get('method'), message.get('id')
        params = message.get('params') if isinstance(message.get('params'), dict) else {}
        if ident is None:
            return  # a notification (initialized, cancelled): nothing to answer
        if method == 'initialize':
            version = params.get('protocolVersion') if isinstance(params.get('protocolVersion'), str) else PROTOCOL
            self.reply(ident, {'protocolVersion': version, 'capabilities': {'tools': {'listChanged': False}},
                               'serverInfo': {'name': self.spec.get('server_info') or 'hermes-tools', 'version': '1'},
                               'instructions': self.spec.get('instructions') or ''})
        elif method == 'ping':
            self.reply(ident, {})
        elif method == 'tools/list':
            self.reply(ident, {'tools': self.spec['tools']})
        elif method == 'tools/call':
            threading.Thread(target=self.call, args=(ident, params), daemon=True).start()
        else:
            self.reply(ident, error={'code': -32601, 'message': f'method not found: {method}'})

    def serve(self, lines):
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except ValueError:
                self.send({'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': 'parse error'}})
                continue
            for item in message if isinstance(message, list) else [message]:
                if isinstance(item, dict):
                    self.handle(item)


def main():
    Server(read_spec(sys.argv[1]) or dict(IDLE), path=sys.argv[1]).serve(sys.stdin)


if __name__ == '__main__':
    main()
