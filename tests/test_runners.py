"""HB7, every harness: Codex CLI, Antigravity, DeepSeek Harness and OpenCode as models of a Hermes chat, the guard
asking Hermes in the chat, and a chat's harness sessions going with it."""
import json
import os
import subprocess
import time
from pathlib import Path

import pytest

from conftest import BIN
from hermes_hub_plugin.hub import models
from hermes_hub_plugin.hub.runners import antigravity, claude, dsh

FAKE = str(BIN / 'fake-harness')
SYSTEM = {'role': 'system', 'content': 'You are Hermes Agent. Prefer short answers.'}
ROWS = [
    {'id': 'GPT-6.2-Sol-in-Codex-CLI', 'label': 'GPT 6.2 Sol in Codex CLI', 'harness': 'codex-cli',
     'model': 'gpt-6.2-sol', 'efforts': ['low', 'medium', 'high', 'ultra'], 'default_effort': 'low'},
    {'id': 'Gemini-4-Neon-in-Antigravity', 'label': 'Gemini 4 Neon in Antigravity', 'harness': 'antigravity',
     'model': 'gemini-4-neon', 'efforts': ['low', 'high'], 'default_effort': 'high'},
    {'id': 'DeepSeek-Flash-in-DeepSeek-Harness', 'label': 'DeepSeek Flash in DeepSeek Harness',
     'harness': 'deepseek-harness', 'model': 'deepseek-flash', 'efforts': ['low', 'high', 'max'],
     'default_effort': 'high'},
    {'id': 'DeepSeek-Flash-in-OpenCode', 'label': 'DeepSeek Flash in OpenCode', 'harness': 'opencode',
     'model': 'deepseek/deepseek-flash', 'efforts': ['low', 'high'], 'default_effort': 'high'},
    {'id': 'Opus-5.5-in-Claude-Code', 'label': 'Opus 5.5 in Claude Code', 'harness': 'claude-code',
     'model': 'claude-opus-5-5', 'efforts': ['low', 'high'], 'default_effort': 'high'},
]


@pytest.fixture
def engine(home, tmp_path, monkeypatch):
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(tmp_path / 'claude'))
    user_codex = tmp_path / 'user-codex'
    user_codex.mkdir()
    (user_codex / 'auth.json').write_text('{"not": "read"}')
    monkeypatch.setenv('CODEX_HOME', str(user_codex))
    monkeypatch.setenv('HOME', str(tmp_path / 'user'))
    monkeypatch.setattr(antigravity, 'STORE', tmp_path / 'user' / '.gemini' / 'antigravity-cli')
    monkeypatch.setenv('DSH_HOME', str(tmp_path / 'dsh-home'))
    catalog = home / models.CATALOG
    catalog.parent.mkdir(parents=True, exist_ok=True)
    catalog.write_text(json.dumps({'schema': 2, 'routes': ROWS}))
    settings = {}
    asked = []

    def gate(title, ask):
        asked.append((title, ask.kind, ask.command, list(ask.hits)))
        return settings.get('answer', (True, None))
    made = models.Engine(home, binaries={h: FAKE for h in ('codex-cli', 'antigravity', 'deepseek-harness',
                                                            'opencode')} | {'claude-code': str(BIN / 'claude-model')},
                         setting=lambda key: settings.get(key), gate=gate)
    made.settings, made.asked = settings, asked
    return made


def turn(engine, model, words, session='local-chat-9', earlier=()):
    return list(engine.turn(model=model, messages=[SYSTEM, *earlier, {'role': 'user', 'content': words}],
                            tools=[{'type': 'function', 'function': {'name': 'memory', 'parameters': {}}}],
                            effort='high', info={'session_id': session}))


def text(pieces):
    return ''.join(p for k, p in pieces if k == 'text')


def log(engine, session='local-chat-9'):
    folder = Path(engine.store.get(session)['folder'])
    return [json.loads(line) for line in (folder / '.fake-harness.jsonl').read_text().splitlines()]


def test_codex_cli_runs_in_the_chats_own_codex_home_and_continues_its_thread(engine, tmp_path):
    pieces = turn(engine, 'GPT-6.2-Sol-in-Codex-CLI', 'Plan the release')
    assert text(pieces) == 'Reply to: Plan the release'
    assert ('thinking', '→ shell: ls\n') in pieces
    usage = next(p for k, p in pieces if k == 'usage')
    assert usage == {'input_tokens': 5, 'cache_read_input_tokens': 50, 'output_tokens': 7}, \
        'no record of its calls: the turn over its two calls, never the sum Hermes would read as the chat'
    run = log(engine)[-1]
    args = run['args']
    assert args[:2] == ['exec', '--json'] and args[-1] == '-' and '--ignore-user-config' in args
    assert any(a.startswith('developer_instructions=') and 'You are Hermes Agent' in a for a in args)
    assert any(a.startswith('mcp_servers.hermes.command=') for a in args)
    assert any(a.startswith('hooks.PreToolUse=') for a in args) and 'model_reasoning_effort="high"' in args
    assert 'sandbox_mode="danger-full-access"' in args  # outside is asked, so the guard decides
    record = engine.store.get('local-chat-9')
    home = Path(record['chat_home'])
    assert (home / 'auth.json').is_symlink() and 'ANTHROPIC_API_KEY' not in run['env']
    thread = record['session']
    turn(engine, 'GPT-6.2-Sol-in-Codex-CLI', 'Go on', earlier=[{'role': 'user', 'content': 'Plan the release'},
                                                              {'role': 'assistant', 'content': 'Reply to: x'}])
    args = log(engine)[-1]['args']
    assert args[:3] == ['exec', 'resume', '--json'] and args[-2:] == [thread, '-']
    engine.settings['guard_outside'] = 'refuse'
    turn(engine, 'GPT-6.2-Sol-in-Codex-CLI', 'Once more')
    args = log(engine)[-1]['args']
    assert 'sandbox_mode="workspace-write"' in args
    assert any(a.startswith('sandbox_workspace_write.writable_roots=') for a in args)


def test_antigravity_gets_hermes_instructions_once_and_its_plugin_only_while_it_runs(engine):
    pieces = turn(engine, 'Gemini-4-Neon-in-Antigravity', 'Hello there')
    assert text(pieces) == 'Reply to: Hello there'
    run = log(engine)[-1]
    assert run['plugin'] == ['.gitignore', 'hooks.json', 'mcp_config.json', 'plugin.json']
    assert "<hermes-instructions>\nYou are Hermes Agent" in run['text']
    assert run['args'][run['args'].index('--model') + 1] == 'gemini-4-neon'
    assert run['args'][run['args'].index('--effort') + 1] == 'high'
    folder = Path(engine.store.get('local-chat-9')['folder'])
    deadline = time.time() + 5
    while (folder / '.agents').exists() and time.time() < deadline:
        time.sleep(0.1)
    assert not (folder / '.agents').exists(), "the run's plugin is removed when the turn ends"
    conversation = engine.store.get('local-chat-9')['session']
    turn(engine, 'Gemini-4-Neon-in-Antigravity', 'And again')
    run = log(engine)[-1]
    assert run['args'][run['args'].index('--conversation') + 1] == conversation
    assert '<hermes-instructions>' not in run['text'] and run['text'].endswith('And again')


def test_deepseek_harness_keeps_its_session_in_the_chats_folder_and_continues_it(engine, tmp_path):
    (tmp_path / 'dsh-home').mkdir()
    pieces = turn(engine, 'DeepSeek-Flash-in-DeepSeek-Harness', 'Count to three')
    assert text(pieces) == 'Reply to: Count to three'
    run = log(engine)[-1]
    overlay = Path(run['args'][run['args'].index('--patch') + 1]).read_text()
    assert '"model": "deepseek-flash"' in overlay and '"reasoningEffort": "high"' in overlay
    assert '"session-log-deepseek", "disabled": true' in overlay and 'mcp-hermes' in overlay
    session = engine.store.get('local-chat-9')['session']
    assert session.startswith('session-')
    turn(engine, 'DeepSeek-Flash-in-DeepSeek-Harness', 'Four')
    args = log(engine)[-1]['args']
    assert args[args.index('--session-id') + 1] == session


def test_opencode_gets_the_runs_plugin_and_tools_and_ends_on_a_clean_exit(engine):
    pieces = turn(engine, 'DeepSeek-Flash-in-OpenCode', 'Say hi')
    assert text(pieces) == 'Reply to: Say hi'
    assert next(p for k, p in pieces if k == 'usage')['cache_read_input_tokens'] == 100
    run = log(engine)[-1]
    args = run['args']
    assert args[:5] == ['run', '--format', 'json', '--standalone', '--auto']
    assert args[args.index('-m') + 1] == 'deepseek/deepseek-flash#high'
    session = args[args.index('-s') + 1]
    assert session.startswith('ses_hub') and engine.store.get('local-chat-9')['session'] == session
    plugin = run['config']['plugins'][0]
    assert Path(plugin['package'], 'index.js').is_file() and 'You are Hermes Agent' in Path(
        plugin['options']['system_file']).read_text()
    assert 'hermes_chat' in run['config']['mcp']['servers']
    turn(engine, 'DeepSeek-Flash-in-OpenCode', 'Again')
    assert log(engine)[-1]['args'][log(engine)[-1]['args'].index('-s') + 1] == session


@pytest.mark.parametrize('model', ['Opus-5.5-in-Claude-Code', 'GPT-6.2-Sol-in-Codex-CLI',
                                   'Gemini-4-Neon-in-Antigravity', 'DeepSeek-Flash-in-OpenCode'])
def test_the_guard_asks_hermes_in_the_chat_and_follows_the_answer(engine, model, tmp_path):
    pieces = turn(engine, model, 'guard git push origin main')
    assert text(pieces) == 'guard allowed'
    assert engine.asked[-1][1:] == ('command', 'git push origin main', [('push', 'pushing')])
    engine.settings['answer'] = (False, 'You said no.')
    pieces = turn(engine, model, 'guard git push origin main', session='local-chat-10')
    assert 'guard refused' in text(pieces) and 'You said no.' in text(pieces)
    assert ('thinking', '· not approved: pushing\n') in pieces
    engine.settings['guard_push'] = 'refuse'
    asked = len(engine.asked)
    pieces = turn(engine, model, 'guard git push origin main', session='local-chat-11')
    assert 'pushing is refused' in text(pieces) and len(engine.asked) == asked, 'refused without asking'
    engine.settings.update(guard_push='allow', answer=(True, None))
    pieces = turn(engine, model, 'guard git push origin main', session='local-chat-12')
    assert text(pieces) == 'guard allowed'
    assert engine.asked[-1][3] == [], "Hermes's own command check still sees the command"


def test_a_chat_that_switches_harness_comes_back_to_its_first_session(engine):
    turn(engine, 'Opus-5.5-in-Claude-Code', 'First words')
    first = engine.store.get('local-chat-9')['session']
    turn(engine, 'GPT-6.2-Sol-in-Codex-CLI', 'Now Codex', earlier=[{'role': 'user', 'content': 'First words'},
                                                                  {'role': 'assistant', 'content': 'Reply to: x'}])
    record = engine.store.get('local-chat-9')
    assert record['harness'] == 'codex-cli' and record['past']['claude-code']['session'] == first
    assert first in engine.store.sessions()
    pieces = turn(engine, 'Opus-5.5-in-Claude-Code', 'Back again')
    record = engine.store.get('local-chat-9')
    assert record['harness'] == 'claude-code' and record['session'] == first
    assert 'codex-cli' in record['past'] and text(pieces).startswith('Reply to:')


def test_a_deleted_or_long_idle_chat_takes_its_harness_sessions_with_it(engine, tmp_path):
    turn(engine, 'Opus-5.5-in-Claude-Code', 'Keep this')
    record = engine.store.get('local-chat-9')
    assert claude.session_exists(record['session'], record['folder'])
    turn(engine, 'GPT-6.2-Sol-in-Codex-CLI', 'And this')
    codex_home = Path(engine.store.get('local-chat-9')['chat_home'])
    assert codex_home.is_dir()
    runs = engine.home / models.DATA / 'runs'
    turn(engine, 'Opus-5.5-in-Claude-Code', 'Another chat', session='local-chat-other')
    assert len(list(runs.glob('*-chat-9-*'))) == 2 and len(list(runs.iterdir())) == 3
    engine.forget(['local-chat-9'])
    assert engine.store.get('local-chat-9') is None
    assert not claude.session_exists(record['session'], record['folder']) and not codex_home.exists()
    assert [json.loads((p / 'start.json').read_text())['session_id'] for p in runs.iterdir()] == ['local-chat-other'], \
        "the chat's run logs went too"
    turn(engine, 'Opus-5.5-in-Claude-Code', 'Old chat', session='local-chat-old')
    engine.store.update('local-chat-old', at=time.time() - 31 * 86400)
    turn(engine, 'Opus-5.5-in-Claude-Code', 'New chat', session='local-chat-new')
    assert engine.sweep() == ['local-chat-old']
    assert engine.store.get('local-chat-new') is not None


def test_kept_routing_sessions_of_codex_and_deepseek_come_into_the_chat(engine, home, tmp_path):
    import sqlite3
    ledger = home / 'plugin-data' / 'agent-routing' / 'ledger.db'
    ledger.parent.mkdir(parents=True, exist_ok=True)
    run = tmp_path / 'routing-run'
    (run / 'codex-home' / 'sessions').mkdir(parents=True)
    (run / 'codex-home' / 'sessions' / 'rollout-x-0123456789abcdef.jsonl').write_text('{}\n')
    db = sqlite3.connect(ledger)
    db.execute('CREATE TABLE orchestrators (orch_id TEXT, session_id TEXT, route_json TEXT, harness_session TEXT, '
               'last_run TEXT, project TEXT, created_at REAL)')
    db.execute('INSERT INTO orchestrators VALUES (?,?,?,?,?,?,?)', ('aa11', 'local-chat-9', json.dumps(
        {'provider': 'codex-cli'}), '0123456789abcdef', str(run), None, 1.0))
    db.commit()
    db.close()
    turn(engine, 'GPT-6.2-Sol-in-Codex-CLI', 'Carry on')
    record = engine.store.get('local-chat-9')
    assert record['from'] == 'routing orchestrator aa11' and record['session'] == '0123456789abcdef'
    args = log(engine)[-1]['args']
    assert args[:2] == ['exec', 'resume'] and '0123456789abcdef' in args


def test_the_sessions_hermes_server_lists_nothing_in_a_run_hermes_started(tmp_path):
    """Antigravity loads the user's own hub plugin in a hub chat's run too: its `hermes` server stays out of the way."""
    spec = tmp_path / 'hermes-tools.json'
    spec.write_text(json.dumps({'tools': [{'name': 'hermes_recall', 'inputSchema': {'type': 'object'}}]}))
    tools = Path(__file__).resolve().parents[1] / 'plugin' / 'hermes-hub' / 'bin' / 'hermes-tools'
    ask = '{"jsonrpc":"2.0","id":1,"method":"tools/list"}\n'

    def listed(**env):
        base = {k: v for k, v in os.environ.items() if k != 'HERMES_ROUTED_STEP'}
        out = subprocess.run([str(tools), str(spec)], input=ask, capture_output=True, text=True, timeout=30,
                             env={**base, **env})
        return [t['name'] for t in json.loads(out.stdout)['result']['tools']]
    assert listed() == ['hermes_recall']
    assert listed(HERMES_ROUTED_STEP='1') == []


def test_codex_reports_the_context_of_its_last_call_from_its_own_record(engine):
    """Dec 9: harness usage summed over a turn's calls made Hermes see millions of tokens and compact every turn."""
    pieces = turn(engine, 'GPT-6.2-Sol-in-Codex-CLI', 'recorded calls')
    usage = next(p for k, p in pieces if k == 'usage')
    assert usage == {'input_tokens': 10, 'cache_read_input_tokens': 60, 'output_tokens': 7}


PROXY_VARS = ('HTTPS_PROXY', 'HTTP_PROXY', 'ALL_PROXY', 'NO_PROXY', 'https_proxy', 'http_proxy', 'all_proxy', 'no_proxy')


def test_a_harness_goes_through_the_proxy_the_system_uses(monkeypatch):
    """Dec 21: the gateway runs without proxy variables, so Codex CLI connected directly and got Facebook's
    certificate for chatgpt.com. The system's proxy (here what Clash Verge set) now reaches every harness."""
    import urllib.request
    from hermes_hub_plugin.hub import runners
    for name in PROXY_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(urllib.request, 'getproxies_macosx_sysconf',
                        lambda: {'http': 'http://127.0.0.1:7897', 'https': 'http://127.0.0.1:7897'}, raising=False)
    env = runners.harness_env({'EXTRA': '1'})
    assert env['HTTPS_PROXY'] == env['https_proxy'] == env['HTTP_PROXY'] == 'http://127.0.0.1:7897'
    assert env['NO_PROXY'] == 'localhost,127.0.0.1,::1' and env['EXTRA'] == '1'

    monkeypatch.setenv('NO_PROXY', 'corp.example')  # a lone NO_PROXY keeps its hosts and still gets the proxy
    env = runners.harness_env()
    assert env['HTTPS_PROXY'] == 'http://127.0.0.1:7897' and env['NO_PROXY'] == 'corp.example,localhost,127.0.0.1,::1'

    monkeypatch.setenv('HTTPS_PROXY', 'http://proxy.example:3128')  # Hermes's own variables win, passed as they are
    env = runners.harness_env()
    assert env['HTTPS_PROXY'] == 'http://proxy.example:3128' and 'HTTP_PROXY' not in env

    for name in PROXY_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(urllib.request, 'getproxies_macosx_sysconf', lambda: {}, raising=False)
    assert not set(PROXY_VARS) & set(runners.harness_env()), 'no proxy anywhere: none is made up'


def test_codex_clis_reconnect_notices_do_not_end_the_turn():
    """Dec 21: Codex CLI said "Reconnecting... 2/5" (a certificate for the wrong site), fell back to HTTPS and
    answered; the hub had ended the turn on the first notice and the answer was lost. Events as Codex CLI sent them."""
    from hermes_hub_plugin.hub.runners import codex
    stream = codex.Stream()
    cert = 'stream disconnected before completion: invalid peer certificate: certificate not valid for name "chatgpt.com"'
    events = [{'type': 'thread.started', 'thread_id': 't1'}, {'type': 'turn.started'}] + [
        {'type': 'error', 'message': f'Reconnecting... {n}/5 ({cert})'} for n in range(2, 6)] + [
        {'type': 'item.completed', 'item': {'id': 'item_2', 'type': 'error',
                                            'message': f'Falling back from WebSockets to HTTPS transport. {cert}'}},
        {'type': 'item.completed', 'item': {'id': 'item_3', 'type': 'agent_message', 'text': "Test received. I'm here."}},
        {'type': 'turn.completed', 'usage': {'input_tokens': 25205, 'cached_input_tokens': 9472, 'output_tokens': 10}}]
    out = [piece for event in events for piece in stream.feed(json.dumps(event))]
    assert [k for k, _ in out if k == 'result'] == ['result'] and out[-1][1]['ok'], 'one result: the answer'
    assert ''.join(p for k, p in out if k == 'text') == "Test received. I'm here."
    assert sum(1 for k, p in out if k == 'thinking' and p.startswith('↻ Reconnecting... ')) == 4

    stream = codex.Stream()  # the tries run out and the turn fails: the failure says why
    out = [piece for event in [{'type': 'turn.started'}, {'type': 'error', 'message': f'Reconnecting... 5/5 ({cert})'},
                               {'type': 'turn.failed', 'error': {}}] for piece in stream.feed(json.dumps(event))]
    assert out[-1][0] == 'result' and not out[-1][1]['ok'] and 'chatgpt.com' in out[-1][1]['text']
