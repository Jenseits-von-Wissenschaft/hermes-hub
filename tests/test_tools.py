"""HB3 slice 2: hermes_tool serves only the Hermes tools switched on for a harness, and never an approval."""
import json
from types import SimpleNamespace

import pytest

from hermes_hub_plugin.hub import cli, harnesses, serve, sessions, switches
from hermes_hub_plugin.hub.harness_kit import proxy, rules

PROCESS = {'pid': 4242, 'started': 'Fri Dec  4 20:00:00 2026'}
SCHEMA = {'type': 'object', 'properties': {'image_url': {'type': 'string'}}, 'required': ['image_url']}
TOOLS = {
    'vision_analyze': {'name': 'vision_analyze', 'toolset': 'vision', 'inputSchema': SCHEMA,
                       'description': 'Look at an image and answer a question about it. Supports URLs.'},
    'web_search': {'name': 'web_search', 'toolset': 'web', 'description': 'Search the web.'},
    'web_extract': {'name': 'web_extract', 'toolset': 'web', 'description': 'Read pages.'},
    'terminal': {'name': 'terminal', 'toolset': 'terminal', 'description': 'A stale entry: never served.'},
    'connections_search': {'name': 'connections_search', 'toolset': 'connections', 'description': 'Search.'},
    'connections_read': {'name': 'connections_read', 'toolset': 'connections', 'description': 'Read.'},
}


@pytest.fixture
def served(home, monkeypatch):
    monkeypatch.setattr(rules, 'toolset_of', lambda tool: TOOLS.get(tool, {}).get('toolset'))
    state = {'switches': [], 'calls': [], 'answer': json.dumps({'ok': True, 'seen': 'a cat'})}

    def call(name, arguments, call_id):
        state['calls'].append((name, arguments, call_id))
        return state['answer']
    service = serve.Service(home, ['claude-code'], find_process=lambda harness, pid: PROCESS, delay=None,
                            switched=lambda harness: state['switches'], find_tools=lambda: dict(TOOLS), call=call,
                            search=lambda queries: json.dumps({'actions': [], 'queries': queries})).start()
    sessions.turn_on(home, 'claude-code:s1', harness='claude-code', cwd='/', process=PROCESS)
    yield service, state
    service.stop()


def _tool(service, **arguments):
    spec = proxy.read_spec(service.spec_path('claude-code'))
    text, is_error, _ = proxy.ask(spec, 'hermes_tool', arguments)
    return json.loads(text), is_error


def test_switches_name_tools_toolsets_and_connections():
    assert switches.key('claude-code') == 'tools_claude_code'
    assert switches.clean('web, vision_analyze,web') == ['web', 'vision_analyze'] and switches.clean(None) == []
    on = switches.resolve(['web', 'vision_analyze', 'connections', 'nope', 'web_search'], TOOLS)
    assert on == ['web_extract', 'web_search', 'vision_analyze', 'connections_search', 'connections_read']
    assert switches.summary('One. Two.') == 'One.' and len(switches.summary('x' * 400)) == switches.SUMMARY_CHARS


def test_nothing_is_switched_on_at_first(served):
    service, state = served
    answer, is_error = _tool(service)
    assert not is_error and answer['tools'] == [] and 'hermes hub tools claude-code on' in answer['note']
    answer, is_error = _tool(service, name='vision_analyze', arguments={'image_url': 'x'})
    assert is_error and 'not switched on' in answer['error'] and state['calls'] == []
    answer, is_error = _tool(service, name='memory', arguments={})
    assert is_error and 'not a Hermes tool the hub serves' in answer['error']


def test_a_switched_on_tool_is_listed_described_and_run(served, home):
    service, state = served
    state['switches'] = ['vision']
    answer, _ = _tool(service)
    assert answer['tools'] == [{'name': 'vision_analyze', 'toolset': 'vision',
                                'summary': 'Look at an image and answer a question about it.'}]
    answer, is_error = _tool(service, name='vision_analyze', describe=True)
    assert not is_error and answer['arguments'] == SCHEMA and state['calls'] == []
    answer, is_error = _tool(service, name='vision_analyze', arguments={'image_url': 'https://example.test/secret.png'})
    assert not is_error and answer['seen'] == 'a cat'
    name, arguments, call_id = state['calls'][0]
    assert (name, arguments) == ('vision_analyze', {'image_url': 'https://example.test/secret.png'})
    assert call_id.startswith('hub-hub-claude-code-')
    log = (serve.serve_dir(home, 'claude-code') / serve.CALLS).read_text()
    lines = [json.loads(line) for line in log.splitlines()]
    assert [(line['action'], line.get('inner')) for line in lines] == [
        ('list', None), ('describe', 'vision_analyze'), ('run', 'vision_analyze')]
    assert 'secret' not in log and 'a cat' not in log


def test_never_served_tools_stay_off_even_when_switched_on(served):
    service, state = served
    state['switches'] = ['terminal']
    answer, is_error = _tool(service, name='terminal', arguments={'command': 'ls'})
    assert is_error and 'never served' in answer['error'] and state['calls'] == []


def test_connected_accounts_are_read_only(served):
    service, state = served
    state['switches'] = ['connections']
    answer, is_error = _tool(service, name='connections_search', arguments={'queries': ['gmail search']})
    assert not is_error and answer['queries'] == ['gmail search']
    answer, is_error = _tool(service, name='connections_read',
                             arguments={'name': 'connectors__gmail__GMAIL_SEND_EMAIL', 'arguments': {'to': 'x'}})
    assert is_error and 'not a read action' in answer['error'] and state['calls'] == []
    _tool(service, name='connections_read',
          arguments={'name': 'connectors__gmail__GMAIL_FETCH_EMAILS', 'arguments': {'max': 3}})
    assert state['calls'][0][:2] == ('connectors__gmail__GMAIL_FETCH_EMAILS', {'max': 3})


def test_an_approval_is_refused_and_said_plainly(served):
    service, state = served
    state['switches'] = ['web_search']
    state['answer'] = json.dumps({'error': '⚠️ This action is potentially dangerous (paid search). Asking the user '
                                           'for approval.'})
    answer, is_error = _tool(service, name='web_search', arguments={'query': 'q'})
    assert is_error and answer['error'] == serve.APPROVAL.format(name='web_search')
    assert 'paid search' in answer['hermes_said']


def test_the_session_gate_covers_hermes_tool(served, home):
    service, state = served
    sessions.path(home).unlink()
    state['switches'] = ['vision']
    spec = proxy.read_spec(service.spec_path('claude-code'))
    text, is_error, _ = proxy.ask(spec, 'hermes_tool', {'name': 'vision_analyze', 'arguments': {}})
    assert is_error and 'use my Hermes hub' in text and state['calls'] == []


def test_the_catalogue_and_the_tools_command(served, home):
    service, _ = served
    service.tools(fresh=True)
    rows = switches.read_catalogue(home)['tools']
    assert {row['name'] for row in rows} == set(TOOLS)
    store = {}
    ctx = SimpleNamespace(get_config=lambda key, default=None: store.get(key, default),
                          set_config=store.__setitem__)
    places = harnesses.Places(home)
    assert cli.switch_tools(places, ctx, 'claude-code', 'on', ['web', 'connections'])[0] == 0
    assert store == {'tools_claude_code': ['web', 'connections']}
    code, text = cli.switch_tools(places, ctx, 'claude-code', 'on', ['terminal'])
    assert code == 1 and 'never served' in text
    code, text = cli.switch_tools(places, ctx, 'claude-code', 'on', ['nope'])
    assert code == 1 and 'cannot serve nope' in text
    assert cli.switch_tools(places, ctx, 'claude-code', 'off', ['web'])[0] == 0
    assert store == {'tools_claude_code': ['connections']}
    text = cli.tools_text(places, ctx)
    assert 'Claude Code (claude-code): connections' in text and 'vision_analyze: Look at an image' in text
    assert cli.switch_tools(places, ctx, 'zed', 'on', ['web'])[0] == 2


def test_the_manifest_parses_and_declares_the_switches():
    yaml = pytest.importorskip('yaml')
    from conftest import PLUGIN
    manifest = yaml.safe_load((PLUGIN / 'plugin.yaml').read_text())
    from hermes_hub_plugin.hub import VERSION
    assert manifest['version'] == VERSION
    schema = manifest['config_schema']
    for harness in harnesses.HARNESSES:
        assert schema[switches.key(harness)]['type'] == 'list' and schema[switches.key(harness)]['default'] == []
