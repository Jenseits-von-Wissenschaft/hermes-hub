"""HB7: harness models as ordinary models of a Hermes chat: Hermes's prompt and recall in, Hermes tools as real tool
calls, one kept session per chat, a stop that stops the harness, no Kanban."""
import importlib.util
import json
import os
import sqlite3
import sys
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


def test_claude_codes_own_empty_turn_on_resume_is_not_taken_for_the_reply(engine):
    """Dec 9: a resumed session whose background command Claude Code stopped began with an empty result (no model
    call); the hub took it for the reply, said "no reply came back" and closed the turn under the running harness."""
    pieces = turn(engine, [SYSTEM, {'role': 'user', 'content': 'leftover from the last session'}])
    assert texts(pieces).startswith('Reply to: leftover'), 'the reply to the message, not the empty turn'
    assert ('stop', None) == pieces[-1]


def test_a_harness_that_cannot_start_says_why(engine):
    """Dec 21: Claude Code could not load the organisation's settings and refused to start; its reason came in
    ``errors`` with no ``result``, and the chat read "stopped with an error:" and nothing more."""
    said = texts(turn(engine, [SYSTEM, {'role': 'user', 'content': 'no settings today'}]))
    assert "stopped with an error: Claude Code couldn't reach Anthropic to load your organization's settings" in said
    assert 'run `claude` once in a terminal' in said
    said = texts(turn(engine, [SYSTEM, {'role': 'user', 'content': 'silent failure'}], session='local-chat-2'))
    assert 'stopped with an error and gave no reason.' in said and 'the reason on stderr only' in said


def test_the_usage_hermes_sees_is_the_context_of_claude_codes_last_call(engine):
    """Dec 9: the result's usage counts every call of the turn (4.3 million for 114 messages), and Hermes takes the
    prompt size for the chat's: it compacted the chat on every turn. Subagents' calls are not the chat's context."""
    pieces = turn(engine, [SYSTEM, {'role': 'user', 'content': 'two calls please'}])
    usage = next(p for k, p in pieces if k == 'usage')
    assert (usage['input_tokens'], usage['cache_creation_input_tokens'], usage['cache_read_input_tokens']) == \
        (3, 700, 50_500)
    assert usage['output_tokens'] == 100, 'the output of the whole turn'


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


def test_a_turn_goes_on_when_hermes_loads_the_plugin_again_between_its_tool_calls(engine, monkeypatch):
    """Dec 10: the gateway loaded its plugins again five seconds into a chat's turn; the harness was started a second
    time and the first one was left waiting."""
    monkeypatch.delitem(sys.modules, models.RUNNING, raising=False)
    models._take_over(engine)
    messages = [SYSTEM, {'role': 'user', 'content': 'please use tool memory now'}]
    call_id = next(p for k, p in turn(engine, messages) if k == 'tool_calls')[0][0]
    spec = importlib.util.spec_from_file_location('hermes_hub_plugin.hub.models_again', models.__file__)
    again = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, again)
    spec.loader.exec_module(again)
    reloaded = again._take_over(again.Engine(engine.home, binary=str(FAKE)))
    messages += [{'role': 'assistant', 'content': '', 'tool_calls': [
        {'id': call_id, 'type': 'function', 'function': {'name': 'memory', 'arguments': '{"q": "x"}'}}]},
        {'role': 'tool', 'tool_call_id': call_id, 'content': 'saved to memory'}]
    assert texts(turn(reloaded, messages)) == 'Hermes said: saved to memory'
    assert len(runs(engine)) == 1, 'the same run of the harness went on'
    assert engine.replaced and not reloaded.replaced
    sys.modules.pop(models.RUNNING, None)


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


def test_the_guard_follows_the_users_mode_per_category(tmp_path):
    def decide(command=None, path=None, modes=None, approve=None):
        rules = guard.grant([tmp_path / 'chat'], tmp_path / 'evidence.jsonl', modes=modes, approve=approve)
        if command:
            return guard.decide(rules, 'Bash', {'command': command}, str(tmp_path))
        return guard.decide(rules, 'Write', {'file_path': path}, str(tmp_path / 'chat'))
    assert decide('git push origin main', modes={'push': 'allow'}) == (True, None)
    allowed, reason = decide('git push origin main', modes={'push': 'refuse'})
    assert not allowed and 'pushing is refused' in reason and 'guard_push' in reason
    allowed, reason = decide('git push origin main')  # ask, and nobody to ask
    assert not allowed and 'needs your approval' in reason
    assert decide('hermes gateway restart', modes={'config': 'refuse'})[1].startswith('an account or config change')
    assert decide('git commit -m x') == (True, None)
    assert decide(path=str(tmp_path / 'chat' / 'a.md')) == (True, None)
    assert not decide(path=str(tmp_path / 'elsewhere.md'))[0]
    assert decide(path=str(tmp_path / 'elsewhere.md'), modes={'outside': 'allow'}) == (True, None)
    patch = '*** Begin Patch\n*** Add File: ../elsewhere.md\n+x\n*** End Patch'
    rules = guard.grant([tmp_path / 'chat'], tmp_path / 'evidence.jsonl', modes={'outside': 'refuse'})
    assert not guard.decide(rules, 'apply_patch', {'input': patch}, str(tmp_path / 'chat'))[0]


def test_the_menu_lists_every_installed_harness_and_takes_a_typed_model(home, monkeypatch):
    assert [r['id'] for r in models.routes(home)] == ['Opus-5.5-in-Claude-Code', 'Sonnet-5.5-in-Claude-Code']

    class Fake(models.harness_runners.Runner):
        harness, title, binary = 'opencode', 'OpenCode', 'opencode'

        def ready(self):
            return True

        def models(self):
            return [{'model': 'deepseek/deepseek-flash', 'label': 'DeepSeek Flash', 'efforts': ['low', 'high']}]

        def find(self, name):
            return {'model': 'x/' + name, 'efforts': []} if name == 'Other 1' else None
    monkeypatch.setattr(models.harness_runners, 'runners', lambda: [Fake()])
    monkeypatch.setattr(models.harness_runners, 'runner', lambda h: Fake())
    data = models.write_catalog(home)
    assert [r['id'] for r in data['routes']] == ['DeepSeek-Flash-in-OpenCode']
    assert models.resolve(home, 'DeepSeek-Flash-in-OpenCode', 'ultra') == (data['routes'][0], 'high')
    row, effort = models.resolve(home, 'Other 1 in OpenCode')
    assert row['model'] == 'x/Other 1' and effort is None
    with pytest.raises(ValueError):
        models.resolve(home, 'Nothing in OpenCode')


def provider_plugin():
    pytest.importorskip('providers')
    import importlib.util
    from conftest import ROOT
    spec = importlib.util.spec_from_file_location('hub_models_provider',
                                                  ROOT / 'plugin' / 'hermes-hub-models' / '__init__.py')
    plugin = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = plugin
    spec.loader.exec_module(plugin)
    return plugin


CHAT = [{'role': 'system', 'content': 's' * 4000}, {'role': 'user', 'content': [
    {'type': 'text', 'text': 'q' * 400}, {'type': 'image_url', 'image_url': {'url': 'data:...' + 'x' * 90000}}]}]


@pytest.mark.parametrize('stream', [True, False])
def test_a_harnesss_own_context_never_tells_hermes_that_the_chat_is_full(stream):
    """Dec 9 and Dec 10: a harness's figure (1.4 and 2.2 million tokens for 42 messages) made Hermes compress a short
    chat, find nothing to gain and start a new one. Hermes now gets the chat's own size beside the tokens used."""
    plugin = provider_plugin()
    profile = plugin.get_provider_profile('hermes-hub')

    def call(usage, messages=CHAT):
        profile.turn_handler = lambda **_: iter([('text', 'ok'), ('usage', usage), ('stop', None)])
        reply = plugin.Client().chat.completions.create(model=MODEL, messages=messages, stream=stream,
                                                        metadata={'hermes_hub': {'session_id': 's'}})
        return list(reply)[-1].usage if stream else reply.usage
    own = 1100 + plugin.IMAGE_TOKENS
    used = call({'input_tokens': 270629, 'cache_read_input_tokens': 1914859, 'output_tokens': 35815})
    assert used.prompt_tokens == 2185488 and used.completion_tokens == 35815, 'what the turn used stays as reported'
    assert (used.initial_prompt_tokens, used.initial_cached_tokens) == (own, own)
    small = call({'input_tokens': 100, 'cache_read_input_tokens': 50})
    assert (small.initial_prompt_tokens, small.initial_cached_tokens) == (150, 50), 'a smaller real figure is used'
    unknown = call({})
    assert (unknown.prompt_tokens, unknown.initial_prompt_tokens, unknown.initial_cached_tokens) == (0, own, 0)


def test_hermes_measures_a_hub_chat_by_its_own_size(tmp_path, monkeypatch):
    """Hermes's own accounting, with the figures of the Dec 10 reset."""
    plugin = provider_plugin()
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    run_agent = pytest.importorskip('run_agent')
    from types import SimpleNamespace
    from agent import turn_usage
    from agent.usage_anchor import anchored_context_tokens
    agent = run_agent.AIAgent(api_key='k', base_url='https://example.invalid/v1', provider='custom', model='m',
                              api_mode='chat_completions', session_id='t', platform='cli', quiet_mode=True,
                              skip_context_files=True, skip_memory=True, save_trajectories=False, enabled_toolsets=[])
    try:
        usage = plugin._usage({'input_tokens': 270629, 'cache_read_input_tokens': 1914859, 'output_tokens': 35815},
                              plugin._size(CHAT))
        turn_usage.record_response_usage(agent, SimpleNamespace(usage=usage, id=None, model='m'), messages=CHAT,
                                         api_call_count=1, api_duration=0.1, compression_attempts=0,
                                         max_compression_attempts=3)
        assert agent.context_compressor.last_prompt_tokens == plugin._size(CHAT)
        assert anchored_context_tokens(CHAT, agent._usage_anchor) == plugin._size(CHAT) + 35815
        assert agent.session_prompt_tokens == 2185488, 'the tokens used are still counted in full'
    finally:
        agent.close()


def test_the_provider_streams_tool_calls_hermes_can_read_and_refuses_side_jobs():
    plugin = provider_plugin()
    providers = pytest.importorskip('providers')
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


def test_routings_old_orchestrator_sessions_go_with_their_chat_or_after_30_days(engine, home, tmp_path, monkeypatch):
    """Routing 1.40 runs no harness and removes none of their sessions any more: the hub does it for what its
    orchestrators left, except a session a chat here goes on with."""
    from hermes_hub_plugin.hub.runners import claude
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(tmp_path / 'claude'))
    ledger = home / 'plugin-data' / 'agent-routing' / 'ledger.db'
    ledger.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(ledger)
    db.execute('CREATE TABLE orchestrators (orch_id TEXT, session_id TEXT, route_json TEXT, harness_session TEXT, '
               'last_run TEXT, project TEXT, created_at REAL, started_at REAL, ended_at REAL)')
    route, now, files = json.dumps({'provider': 'claude-code'}), time.time(), {}
    for orch, chat, at in (('o1', 'chat-gone', now), ('o2', 'chat-old', now - 40 * 86400), ('o3', 'chat-kept', now),
                           ('o4', 'chat-taken', now - 40 * 86400)):
        db.execute('INSERT INTO orchestrators VALUES (?,?,?,?,?,?,?,?,?)',
                   (orch, chat, route, f'session-{orch}', None, None, at, at, None))
        folder = home / 'plugin-data' / 'agent-routing' / 'orchestrators' / orch
        folder.mkdir(parents=True)
        store = claude.projects() / sorted(claude.project_keys(str(folder)))[0]
        store.mkdir(parents=True)
        files[orch] = store / f'session-{orch}.jsonl'
        files[orch].write_text('{}\n')
    db.commit()
    db.close()
    engine.store.put('chat-taken', {'harness': 'claude-code', 'session': 'session-o4', 'folder': str(home)})
    engine.forget(['chat-gone'])
    assert not files['o1'].exists() and files['o2'].exists()
    engine.sweep()
    assert [o for o in files if files[o].exists()] == ['o3', 'o4']


def test_a_reply_is_laid_out_for_the_app_that_shows_it_not_for_a_terminal(engine):
    terminal = {'role': 'system', 'content': 'You are in a plain terminal (CLI). Markdown does NOT render.'}
    list(engine.turn(model=MODEL, messages=[terminal, {'role': 'user', 'content': 'Hello'}], tools=TOOLS, effort='high',
                     info={'session_id': 'local-chat-1', 'platform': 'cli'}))
    args = runs(engine)[-1]['args']
    system = args[args.index('--append-system-prompt') + 1]
    assert system.index('Markdown does NOT render') < system.index('Write it in Markdown, also when'), 'the last word'
    runner = models.harness_runners.runner('claude-code')
    for platform in ('cli', 'desktop', 'tui', 'local', None):  # a chat started in a terminal is read in the app too
        lines = models.hub_lines(runner, 'Opus 5.5', '/w', ['/w'], platform=platform)
        assert '```bash' in lines and 'also when the instructions above call this chat a plain terminal' in lines
        assert 'Claude Code, but nobody reads your reply there' in lines
    for platform in ('whatsapp', 'telegram', 'cron'):  # these have rules of their own
        lines = models.hub_lines(runner, 'Opus 5.5', '/w', ['/w'], platform=platform)
        assert 'as the instructions above say for this chat, not as for a terminal' in lines and '```' not in lines


def test_a_process_from_before_an_update_leaves_the_model_list_alone(home, monkeypatch):
    monkeypatch.setattr(models, 'list_routes', lambda setting=None: [])
    path = home / models.CATALOG
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"schema": 3, "steps": {}, "new": 1}')
    monkeypatch.setattr(models, 'VERSION', '0.0.1')
    assert models.write_catalog(home)['new'] == 1
    assert 'new' in path.read_text(), 'the installed hub wrote it, and this process is older'
    monkeypatch.undo()
    assert 'steps' in models.write_catalog(home) and '"new"' not in path.read_text()
