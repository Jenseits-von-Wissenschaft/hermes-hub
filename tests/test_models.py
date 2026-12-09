"""HB7: harness models as ordinary models of a Hermes chat: Hermes's prompt and recall in, Hermes tools as real tool
calls, one kept session per chat, a stop that stops the harness, no Kanban."""
import json
import os
import sqlite3
import time
from pathlib import Path

import pytest

from conftest import BIN
from hermes_hub_plugin.hub import models
from hermes_hub_plugin.hub.harness_kit import guard

FAKE = BIN / 'claude-model'
MODEL = 'Opus-5.5-in-Claude-Code'
TOOLS = [{'type': 'function', 'function': {'name': n, 'description': f'{n} tool', 'parameters': {
    'type': 'object', 'properties': {'q': {'type': 'string'}}}}} for n in ('memory', 'skill_view', 'terminal',
                                                                            'read_file', 'routing_workflow')]
SYSTEM = {'role': 'system', 'content': 'You are Hermes Agent. Prefer short answers.\n\n## Skills\n- agent-routing'}


@pytest.fixture
def engine(home, tmp_path, monkeypatch):
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(tmp_path / 'claude'))
    monkeypatch.setattr(models, 'claude_projects', lambda: tmp_path / 'claude' / 'projects')
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'sk-ant-not-for-the-harness')
    return models.Engine(home, binary=str(FAKE))


def turn(engine, messages, session='local-chat-1', folder=None):
    return list(engine.turn(model=MODEL, messages=messages, tools=TOOLS, effort='high',
                            info={'session_id': session, 'folder': folder}))


def runs(engine, session='local-chat-1'):
    record = engine.store.get(session)
    log = Path(record['folder']) / '.fake-claude.jsonl'
    return [json.loads(line) for line in log.read_text().splitlines()]


def texts(pieces, kind='text'):
    return ''.join(p for k, p in pieces if k == kind)


def test_a_chat_turn_gets_hermes_prompt_and_recall_and_the_next_message_continues_its_session(engine):
    user = {'role': 'user', 'content': 'Hello there\n\n<memory-context>The user drinks tea.</memory-context>'}
    pieces = turn(engine, [SYSTEM, user])
    assert texts(pieces).startswith('Reply to: ') and 'drinks tea' in texts(pieces)
    assert ('stop', None) == pieces[-1] and any(k == 'usage' for k, _ in pieces)
    first = runs(engine)[-1]
    system = first['args'][first['args'].index('--append-system-prompt') + 1]
    assert system.startswith('You are Hermes Agent. Prefer short answers.') and 'mcp__hermes__' in system
    assert '--session-id' in first['args'] and '--include-partial-messages' in first['args']
    assert 'ANTHROPIC_API_KEY' not in first['env'], "Hermes's keys never reach the harness"
    session = first['args'][first['args'].index('--session-id') + 1]
    reply = {'role': 'assistant', 'content': texts(pieces)}
    turn(engine, [SYSTEM, user, reply, {'role': 'user', 'content': 'And again'}])
    second = runs(engine)[-1]
    assert second['args'][second['args'].index('--resume') + 1] == session
    assert second['text'] == 'And again', 'a continued session gets the new message alone'


def test_a_hermes_tool_the_harness_calls_comes_back_as_this_models_tool_call(engine):
    messages = [SYSTEM, {'role': 'user', 'content': 'please use tool memory now'}]
    first = turn(engine, messages)
    calls = [p for k, p in first if k == 'tool_calls']
    assert len(calls) == 1 and calls[0][0][1] == 'memory' and json.loads(calls[0][0][2]) == {'q': 'x'}
    assert '→ Bash: ls' in texts(first, 'thinking') and 'mcp__hermes__memory' not in texts(first, 'thinking')
    call_id = calls[0][0][0]
    messages += [{'role': 'assistant', 'content': '', 'tool_calls': [
        {'id': call_id, 'type': 'function', 'function': {'name': 'memory', 'arguments': '{"q": "x"}'}}]},
        {'role': 'tool', 'tool_call_id': call_id, 'content': 'saved to memory'}]
    second = turn(engine, messages)
    assert texts(second) == 'Hermes said: saved to memory'
    assert len(runs(engine)) == 1, 'the same run of the harness went on'
    record = engine.store.get('local-chat-1')
    start = json.loads(next(engine.home.glob('plugin-data/hermes-hub/models/runs/*/start.json')).read_text())
    assert start['tools'] == ['memory', 'routing_workflow', 'skill_view'], 'not the tools the harness has itself'
    assert record['session']


def test_the_users_stop_stops_the_harness_and_keeps_its_session(engine):
    pieces = engine.turn(model=MODEL, messages=[SYSTEM, {'role': 'user', 'content': 'hang on this'}], tools=TOOLS,
                         effort='high', info={'session_id': 'local-chat-1'})
    for kind, piece in pieces:
        if kind == 'text':
            break
    current = engine.turns['local-chat-1']
    pieces.close()  # Hermes closes the stream when the user stops the turn
    deadline = time.time() + 15
    while current.process.poll() is None and time.time() < deadline:
        time.sleep(0.1)
    assert current.process.poll() is not None and current.state == 'stopped'
    turn(engine, [SYSTEM, {'role': 'user', 'content': 'hang on this'}, {'role': 'assistant', 'content': 'Working'},
                  {'role': 'user', 'content': 'Never mind'}])
    assert '--resume' in runs(engine)[-1]['args']


def test_a_harness_picked_mid_chat_is_told_what_was_said_before(engine):
    turn(engine, [SYSTEM, {'role': 'user', 'content': 'Plan the release'},
                  {'role': 'assistant', 'content': 'Ship on Friday.'}, {'role': 'user', 'content': 'Go on'}])
    text = runs(engine)[-1]['text']
    assert text.startswith("Earlier in this chat, before you took it over (Hermes's record):")
    assert 'The user: Plan the release' in text and 'Assistant: Ship on Friday.' in text
    assert text.endswith("The user's new message:\n\nGo on")


def test_a_kept_routing_orchestrator_session_of_the_chat_goes_on_here(engine, home, tmp_path):
    ledger = home / 'plugin-data' / 'agent-routing' / 'ledger.db'
    ledger.parent.mkdir(parents=True)
    db = sqlite3.connect(ledger)
    db.execute('CREATE TABLE orchestrators (orch_id TEXT, session_id TEXT, route_json TEXT, harness_session TEXT, '
               'project TEXT, created_at REAL)')
    db.execute('INSERT INTO orchestrators VALUES (?,?,?,?,?,?)', ('2158c558', 'local-chat-1', json.dumps(
        {'provider': 'claude-code', 'model': 'claude-opus-5-5'}), 'kept-1234', None, 1.0))
    db.commit()
    db.close()
    folder = home / 'plugin-data' / 'agent-routing' / 'orchestrators' / '2158c558'
    folder.mkdir(parents=True)
    import re
    store = tmp_path / 'claude' / 'projects' / re.sub(r'[^A-Za-z0-9]', '-', str(folder.resolve()))
    store.mkdir(parents=True)
    (store / 'kept-1234.jsonl').write_text('{}\n')
    turn(engine, [SYSTEM, {'role': 'user', 'content': 'Earlier words'}, {'role': 'assistant', 'content': 'Old'},
                  {'role': 'user', 'content': 'installed'}])
    run = runs(engine)[-1]
    assert run['args'][run['args'].index('--resume') + 1] == 'kept-1234'
    assert run['cwd'] == str(folder.resolve()) and run['text'] == 'installed'
    assert engine.store.get('local-chat-1')['from'] == 'routing orchestrator 2158c558'
    assert 'kept-1234' in engine.store.sessions()


def test_what_the_harness_leaves_running_after_its_reply_is_stopped(engine, monkeypatch):
    monkeypatch.setattr(models, 'EXIT_GRACE_SECONDS', 1)
    pieces = turn(engine, [SYSTEM, {'role': 'user', 'content': 'linger a while'}])
    assert pieces[-1] == ('stop', None), 'the reply came at once'
    folder = Path(engine.store.get('local-chat-1')['folder'])
    current = engine.turns['local-chat-1']
    deadline = time.time() + 20
    while current.process.poll() is None and time.time() < deadline:
        time.sleep(0.1)
    assert current.process.poll() is not None
    left = int((folder / '.fake-background.pid').read_text())
    deadline = time.time() + 10
    while time.time() < deadline:
        try:
            os.kill(left, 0)
        except ProcessLookupError:
            break
        time.sleep(0.1)
    else:
        pytest.fail('the background command outlived the turn')


def test_hermes_side_jobs_and_reviews_start_no_harness(engine):
    assert texts(turn(engine, [{'role': 'user', 'content': 'Review the conversation above and save memories'}])) \
        == models.REVIEW_REPLY
    assert engine.store.get('local-chat-1') is None


def test_hermes_side_jobs_on_the_chats_model_run_the_harness_once_without_tools_or_a_session(engine):
    text, usage = engine.side_job(model=MODEL, messages=[
        {'role': 'system', 'content': 'Write a short title for this chat.'},
        {'role': 'user', 'content': 'We talked about green tea'}])
    assert text == 'Title: tea' and usage['output_tokens'] == 7
    run = [json.loads(line) for line in (engine.home / models.DATA / 'side' / '.fake-claude.jsonl').read_text()
           .splitlines()][-1]
    args = run['args']
    assert args[args.index('--tools') + 1] == '' and '--no-session-persistence' in args
    assert args[args.index('--system-prompt') + 1] == 'Write a short title for this chat.'
    assert args[args.index('--effort') + 1] == 'low' and '--mcp-config' not in args
    assert engine.store.get('local-chat-1') is None and not engine.turns


def test_the_guard_refuses_pushing_and_writing_outside_the_chats_folders(tmp_path):
    rules = guard.grant([tmp_path / 'chat'], tmp_path / 'evidence.jsonl')
    shell = lambda command: {'tool_name': 'Bash', 'tool_input': {'command': command}, 'cwd': str(tmp_path)}
    assert 'pushing' in guard.problem(rules, shell('git push origin main'))
    assert 'account or config changes' in guard.problem(rules, shell('hermes gateway restart'))
    assert guard.problem(rules, shell('git commit -m x')) is None
    write = lambda path: {'tool_name': 'Write', 'tool_input': {'file_path': path}, 'cwd': str(tmp_path / 'chat')}
    assert guard.problem(rules, write(str(tmp_path / 'chat' / 'a.md'))) is None
    assert 'outside' in guard.problem(rules, write(str(tmp_path / 'elsewhere.md')))


def test_the_menu_lists_the_maps_claude_code_routes_or_opus_and_sonnet(home):
    assert [r['id'] for r in models.routes(home)] == ['Opus-5.5-in-Claude-Code', 'Sonnet-5.5-in-Claude-Code']
    catalog = home / 'plugin-data' / 'agent-routing' / 'orchestrator-models.json'
    catalog.parent.mkdir(parents=True)
    catalog.write_text(json.dumps({'routes': [
        {'id': 'Opus-5.5-in-Claude-Code', 'label': 'Opus 5.5 in Claude Code', 'route': 'claude-code/claude-opus-5-5',
         'efforts': ['low', 'high'], 'default_effort': 'high'},
        {'id': 'GPT-6.2-Sol-in-Codex-CLI', 'label': 'GPT 6.2 Sol in Codex CLI', 'route': 'codex-cli/gpt-6.2-sol'}]}))
    assert [r['id'] for r in models.routes(home)] == ['Opus-5.5-in-Claude-Code']
    assert models.resolve(home, 'Opus-5.5-in-Claude-Code', 'ultra') == (models.routes(home)[0], 'high')
    data = models.write_catalog(home)
    assert data['harnesses'] == ['claude-code']


def test_the_provider_streams_tool_calls_hermes_can_read_and_refuses_side_jobs():
    providers = pytest.importorskip('providers')
    import importlib.util
    from conftest import ROOT
    spec = importlib.util.spec_from_file_location('hub_models_provider',
                                                  ROOT / 'plugin' / 'hermes-hub-models' / '__init__.py')
    plugin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plugin)
    client = plugin.Client()
    with pytest.raises(ConnectionError):
        client.chat.completions.create(model=MODEL, messages=[], stream=True)
    profile = providers.get_provider_profile('hermes-hub')
    profile.turn_handler = lambda **_: iter([('thinking', 'checking'), ('text', 'Saving.'),
                                             ('tool_calls', [('call_1', 'memory', '{"q": "x"}')]), ('stop', None)])
    chunks = list(client.chat.completions.create(model=MODEL, messages=[], stream=True,
                                                 metadata={'hermes_hub': {'session_id': 's'}}))
    deltas = [c.choices[0].delta for c in chunks if c.choices]
    call = next(d.tool_calls[0] for d in deltas if d.tool_calls)
    assert (call.index, call.id, call.function.name, call.function.arguments) == (0, 'call_1', 'memory', '{"q": "x"}')
    assert [c.choices[0].finish_reason for c in chunks if c.choices][-1] == 'tool_calls'
    done = client.chat.completions.create(model=MODEL, messages=[], stream=False,
                                          metadata={'hermes_hub': {'session_id': 's'}})
    assert done.choices[0].finish_reason == 'tool_calls' and done.choices[0].message.tool_calls[0].id == 'call_1'
    profile.side_handler = lambda **_: ('Green tea chat', {'output_tokens': 3})
    title = client.chat.completions.create(model=MODEL, messages=[{'role': 'user', 'content': 'title?'}])
    assert title.choices[0].message.content == 'Green tea chat' and title.usage.completion_tokens == 3
    profile.side_handler = lambda **_: (_ for _ in ()).throw(models.StartError('no answer'))
    with pytest.raises(ConnectionError, match='no answer'):
        client.chat.completions.create(model=MODEL, messages=[{'role': 'user', 'content': 'title?'}])
