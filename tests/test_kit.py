"""harness_kit, the master copy: it stands alone (so it can move into agent-routing unchanged), reads Hermes's
config without PyYAML, and builds the priors a session starts with."""
import ast
import http.server
import io
import json
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from conftest import PLUGIN, make_home
from hermes_hub_plugin.hub.harness_kit import VERSION, context, places, priors, redact

KIT = PLUGIN / 'hub' / 'harness_kit'
MODULES = {path.stem for path in KIT.glob('*.py')}
CONFIG = """\
# Hermes config
model:
  default: none
memory:
  memory_enabled: true   # notes
  user_profile_enabled: false
  memory_char_limit: 4000
  provider: 'hindsight'
skills:
  disabled:
    - renters-insurance
    - "old-skill"
  creation_nudge_interval: 15
  external:
    deeper: ignored
platform_toolsets:
  cli: [web, vision]
"""


def _imports(path):
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield 0, alias.name, ()
        elif isinstance(node, ast.ImportFrom):
            yield node.level, node.module or '', tuple(alias.name for alias in node.names)


def test_the_kit_imports_nothing_from_the_plugin_that_carries_it():
    assert VERSION == '0.7.0' and {'rules', 'server', 'proxy', 'context', 'places', 'priors', 'redact',
                                 'guard'} <= MODULES
    for path in KIT.glob('*.py'):
        for level, module, names in _imports(path):
            assert level <= 1, f'{path.name} reaches outside harness_kit: {"." * level}{module}'
            if level == 1:
                assert (module in MODULES) or (not module and set(names) <= MODULES), (path.name, module, names)
            else:
                assert module.split('.')[0] not in ('hermes_hub_plugin', 'hub', 'agent_routing_plugin', 'routing')


def test_the_proxy_is_standard_library_only_and_runs_as_a_script(tmp_path):
    assert {module for _, module, _ in _imports(KIT / 'proxy.py')} <= {'json', 'socket', 'sys', 'threading'}
    spec = tmp_path / 'spec.json'
    spec.write_text(json.dumps({'socket': str(tmp_path / 'none'), 'token': 't', 'tools': [], 'instructions': 'hi'}))
    done = subprocess.run([sys.executable, '-I', str(KIT / 'proxy.py'), str(spec)], text=True, capture_output=True,
                          input=json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {}}) + '\n',
                          timeout=20)
    assert json.loads(done.stdout.splitlines()[0])['result']['instructions'] == 'hi'


def test_plain_yaml_reads_the_switches_as_pyyaml_does():
    plain = context.plain_yaml(CONFIG)
    assert plain['memory'] == {'memory_enabled': True, 'user_profile_enabled': False, 'memory_char_limit': 4000,
                               'provider': 'hindsight'}
    assert plain['skills']['disabled'] == ['renters-insurance', 'old-skill']
    assert plain['skills']['creation_nudge_interval'] == 15 and plain['platform_toolsets']['cli'] == ['web', 'vision']
    yaml = pytest.importorskip('yaml')
    full = yaml.safe_load(CONFIG)
    assert plain['memory'] == full['memory'] and plain['skills']['disabled'] == full['skills']['disabled']


def test_config_without_pyyaml_falls_back_to_the_plain_reader(tmp_path, monkeypatch):
    (tmp_path / 'config.yaml').write_text(CONFIG)
    monkeypatch.setitem(sys.modules, 'yaml', None)  # `import yaml` raises ImportError
    assert context.config(tmp_path)['memory']['provider'] == 'hindsight'
    assert context.config(tmp_path / 'missing') == {}


def test_focus_names_the_repository_or_folder_never_the_home_folder(tmp_path, monkeypatch):
    repo = tmp_path / 'work' / 'hermes-routing'
    (repo / '.git').mkdir(parents=True)
    (repo / 'docs').mkdir()
    assert priors.focus_for(repo / 'docs') == 'work in the repository hermes-routing'
    assert priors.focus_for(tmp_path / 'notes') == 'work in the folder notes'
    assert priors.focus_for(Path.home()) == ''
    assert priors.focus_for('', 'fix  the\nflaky test') == 'fix the flaky test'
    assert priors.focus_for(repo, 'x').endswith('; x')


def _memories(count, size):
    return [{'text': f'm{i} ' + 'x' * size, 'type': 'world', 'date': '2026-12-01'} for i in range(count)]


def test_the_limit_drops_recalled_memories_from_the_last_then_cuts_the_end(home):
    full = priors.build(home, focus='work', recaller=lambda *a, **k: (_memories(4, 300), None))
    assert full.count('- m') == 4 and 'Prefer short answers' in full and 'You are Hermes' not in full
    trimmed = priors.build(home, focus='work', limit=len(full) - 200,
                           recaller=lambda *a, **k: (_memories(4, 300), None))
    assert trimmed.count('- m') == 3 and len(trimmed) <= len(full) - 200
    cut = priors.build(home, limit=120)
    assert len(cut) == 120 and cut.endswith('…')


def test_priors_mask_secret_looking_text(home):
    (home / 'memories' / 'MEMORY.md').write_text('api_key: sk-abcdefghijklmnopqrstuvwxyz0123')
    block = priors.build(home)
    assert 'sk-abcdefghijklmnop' not in block and '[redacted]' in block
    assert redact.redact(redact.redact('token: abcdefghijkl')) == redact.redact('token: abcdefghijkl')


def test_each_harness_reads_the_session_context_in_its_own_shape():
    assert places.session_context('codex-cli', 'P') == places.session_context('claude-code', 'P') == {
        'hookSpecificOutput': {'hookEventName': 'SessionStart', 'additionalContext': 'P'}}
    assert places.session_context('antigravity', 'P') == {'injectSteps': [{'systemMessage': {'systemMessage': 'P'}}]}
    with pytest.raises(ValueError):
        places.session_context('kimi-code', 'P')
    assert places.ROUTED_STEP_ENV == 'HERMES_ROUTED_STEP'


class _Hindsight(http.server.BaseHTTPRequestHandler):
    seen = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['content-length'])))
        _Hindsight.seen.append((self.path, body))
        answer = json.dumps({'results': [{'text': 'The user keeps repos private.', 'type': 'world',
                                          'mentioned_at': '2026-11-02T10:00:00Z'}]}).encode()
        self.send_response(200)
        self.send_header('content-type', 'application/json')
        self.end_headers()
        self.wfile.write(answer)

    def log_message(self, *args):
        pass


@pytest.fixture
def hindsight(tmp_path):
    server = http.server.HTTPServer(('127.0.0.1', 0), _Hindsight)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    _Hindsight.seen = []
    yield f'http://127.0.0.1:{server.server_port}'
    server.shutdown()


def recall_home(root, url):
    home = make_home(root, config='memory:\n  provider: hindsight\n  memory_enabled: true\n')
    (home / 'hindsight').mkdir()
    (home / 'hindsight' / 'config.json').write_text(json.dumps({'api_url': url, 'bank_id': 'hermes'}))
    return home


def test_the_priors_recall_from_local_hindsight_for_the_repository(tmp_path, hindsight):
    home = recall_home(tmp_path / 'h', hindsight)
    block = priors.build(home, focus='work in the repository hermes-hub', seconds=5)
    assert '## Recalled for this work (Hindsight)\n- The user keeps repos private. (2026-11-02)' in block
    path, body = _Hindsight.seen[-1]
    assert path == '/v1/default/banks/hermes/memories/recall' and body['budget'] == 'low'
    assert body['query'] == 'work in the repository hermes-hub'


@pytest.mark.skipif(not Path('/usr/bin/python3').exists(), reason='no system python3')
def test_the_session_hook_runs_on_the_system_python_without_pyyaml(tmp_path, hindsight):
    """macOS's /usr/bin/python3 is 3.9 without PyYAML: the hook's last fallback."""
    home = recall_home(tmp_path / 'h', hindsight)
    repo = tmp_path / 'hermes-hub'
    (repo / '.git').mkdir(parents=True)
    done = subprocess.run(['/usr/bin/python3', '-I', str(PLUGIN / 'hub' / 'priors_cli.py'), '--harness',
                           'claude-code', '--mode', 'always', '--home', str(home)], input=json.dumps({'cwd': str(repo)}),
                          capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    text = json.loads(done.stdout)['hookSpecificOutput']['additionalContext']
    assert 'Prefer short answers' in text and 'The user keeps repos private.' in text


def _echo_bridge(tmp_path):
    from hermes_hub_plugin.hub.harness_kit import server
    bridge = server.Bridge('t', [], tmp_path, tmp_path / 'evidence.jsonl', local={'echo': {
        'definition': {'description': 'echo', 'inputSchema': {'type': 'object'}},
        'run': lambda arguments: json.dumps({'said': arguments.get('x')})}})
    bridge.start()
    return bridge


def test_the_proxy_reads_the_new_spec_when_the_server_restarted(tmp_path):
    from hermes_hub_plugin.hub.harness_kit import proxy, server
    spec_path = tmp_path / server.SPEC_NAME
    first = _echo_bridge(tmp_path)
    out = io.StringIO()
    client = proxy.Server(proxy.read_spec(spec_path), out=out, path=str(spec_path))
    first.stop()
    second = _echo_bridge(tmp_path)  # a new socket and token, and the spec rewritten
    try:
        client.call(1, {'name': 'echo', 'arguments': {'x': 1}, '_meta': {'conversation': 'c1'}})
    finally:
        second.stop()
    reply = json.loads(out.getvalue())['result']
    assert reply['isError'] is False and json.loads(reply['content'][0]['text']) == {'said': 1}
    assert second.answer({'token': 'stale', 'name': 'echo'})[1] is True


def test_a_proxy_without_its_spec_serves_no_tools(tmp_path):
    from hermes_hub_plugin.hub.harness_kit import proxy
    out = io.StringIO()
    proxy.Server(proxy.read_spec(tmp_path / 'none.json') or dict(proxy.IDLE), out=out).handle(
        {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'})
    assert json.loads(out.getvalue())['result']['tools'] == []


def test_a_memory_servers_tools_that_change_memory_are_never_served(monkeypatch):
    from hermes_hub_plugin.hub.harness_kit import rules
    toolsets = {'mcp__hindsight__list_memories': 'mcp-hindsight', 'mcp__hindsight__create_mental_model': 'mcp-hindsight',
                'mcp__hindsight__refresh_mental_model': 'mcp-hindsight', 'mcp__hindsight__get_memory': 'mcp-hindsight',
                'mcp__obsidian__create_note': 'mcp-obsidian'}
    monkeypatch.setattr(rules, 'toolset_of', toolsets.get)
    served = [tool for tool in toolsets if rules.bridgeable(tool)]
    assert served == ['mcp__hindsight__list_memories', 'mcp__hindsight__get_memory', 'mcp__obsidian__create_note']
