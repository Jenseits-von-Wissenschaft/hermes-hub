"""HB4: write-back. Hub sessions are kept in Hindsight as the conversation itself, from where each harness keeps it."""
import json
import sqlite3

from hermes_hub_plugin.hub import page, serve, sessions, writeback
from hermes_hub_plugin.hub.harness_kit import proxy

SERVER = ('http://127.0.0.1:8888', 'hermes')
PROCESS = {'pid': 4242, 'started': 'Sun Dec  6 20:00:00 2026'}


def _lines(path, items):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('\n'.join(json.dumps(item) for item in items) + '\n')
    return path


# --- reading each harness's transcript -------------------------------------------------------------------------------

def test_claude_code_keeps_typed_prompts_and_the_agents_text_only(tmp_path):
    path = _lines(tmp_path / 's1.jsonl', [
        {'type': 'user', 'timestamp': '2026-12-06T22:00:00Z', 'message': {'content': 'Fix the parser.'}},
        {'type': 'assistant', 'message': {'content': [{'type': 'thinking', 'thinking': 'secret plan'}]}},
        {'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'name': 'Read', 'input': {}}]}},
        {'type': 'user', 'message': {'content': [{'type': 'tool_result', 'content': 'file text'}]}},
        {'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 'Fixed: the loop was off by one.'}]}},
        {'type': 'user', 'isMeta': True, 'message': {'content': 'Caveat: meta'}},
        {'type': 'user', 'message': {'content': '<command-name>/clear</command-name>'}},
        {'type': 'user', 'isSidechain': True, 'message': {'content': 'a subagent prompt'}},
        {'type': 'user', 'message': {'content': '<task-notification>done</task-notification>'}},
        {'type': 'user', 'message': {'content': '<bash-input>ls</bash-input>'}},
        {'type': 'attachment', 'content': 'hook context'}])
    found = writeback.claude_code(path)
    assert [(m['role'], m['text']) for m in found] == [('user', 'Fix the parser.'),
                                                       ('agent', 'Fixed: the loop was off by one.')]


def test_codex_keeps_user_and_assistant_messages_not_developer_tools_or_injected_context(tmp_path):
    message = lambda role, kind, text: {'type': 'response_item', 'timestamp': '2026-12-06T22:00:00Z',
                                        'payload': {'type': 'message', 'role': role,
                                                    'content': [{'type': kind, 'text': text}]}}
    path = _lines(tmp_path / 'rollout-2026-12-06T22-00-00-th1.jsonl', [
        {'type': 'session_meta', 'payload': {'id': 'th1'}},
        message('developer', 'input_text', 'system rules'),
        message('user', 'input_text', '<environment_context>cwd</environment_context>'),
        message('user', 'input_text', 'Add a test.'),
        {'type': 'response_item', 'payload': {'type': 'function_call', 'name': 'shell'}},
        {'type': 'response_item', 'payload': {'type': 'reasoning', 'summary': []}},
        message('assistant', 'output_text', 'Added test_parser.')])
    assert [(m['role'], m['text']) for m in writeback.codex_cli(path)] == [('user', 'Add a test.'),
                                                                           ('agent', 'Added test_parser.')]


def test_antigravity_and_opencode(tmp_path):
    path = _lines(tmp_path / 'transcript.jsonl', [
        {'type': 'USER_INPUT', 'content': 'Rename it.', 'created_at': '2026-12-06T22:00:00Z'},
        {'type': 'PLANNER_RESPONSE', 'content': 'Renamed.', 'thinking': 'hmm'},
        {'type': 'TOOL_CALL', 'content': 'ls'}])
    assert [m['text'] for m in writeback.antigravity(path)] == ['Rename it.', 'Renamed.']
    db = tmp_path / 'opencode.db'
    con = sqlite3.connect(db)
    con.execute('create table session_message (id, session_id, type, seq, time_created, time_updated, data)')
    rows = [('a', 'ses_1', 'user', 1, 1796600000000, {'text': 'Explain it.'}),
            ('b', 'ses_1', 'assistant', 2, 1796600001000, {'content': [{'type': 'reasoning', 'text': 'x'},
                                                                       {'type': 'tool', 'name': 'read'},
                                                                       {'type': 'text', 'text': 'It parses.'}]}),
            ('c', 'ses_1', 'idle', 3, 1796600002000, {'outcome': 'ok'}),
            ('d', 'ses_2', 'user', 1, 1796600000000, {'text': 'another session'})]
    con.executemany('insert into session_message values (?, ?, ?, ?, ?, ?, ?)',
                    [(i, s, t, q, c, c, json.dumps(d)) for i, s, t, q, c, d in rows])
    con.commit()
    con.close()
    assert [(m['role'], m['text']) for m in writeback.opencode(db, 'ses_1')] == [('user', 'Explain it.'),
                                                                                 ('agent', 'It parses.')]


def test_the_transcript_is_found_where_each_harness_keeps_it(tmp_path):
    _lines(tmp_path / '.claude' / 'projects' / '-repo' / 'abc.jsonl',
           [{'type': 'user', 'message': {'content': 'hi'}}])
    _lines(tmp_path / '.codex' / 'sessions' / '2026' / '12' / '06' / 'rollout-2026-12-06T22-00-00-th9.jsonl',
           [{'type': 'response_item', 'payload': {'type': 'message', 'role': 'user',
                                                  'content': [{'type': 'input_text', 'text': 'hi'}]}}])
    assert writeback.transcript('claude-code', 'abc', tmp_path)[0]['text'] == 'hi'
    assert writeback.transcript('codex-cli', 'th9', tmp_path)[0]['text'] == 'hi'
    assert writeback.transcript('antigravity', 'nope', tmp_path) is None


# --- the sweep -------------------------------------------------------------------------------------------------------

class Bank:
    def __init__(self, fail=None):
        self.items, self.fail, self.deleted = [], fail, []

    def send(self, server, item):
        if self.fail:
            return self.fail
        self.items.append(item)
        return None

    def delete(self, server, doc):
        self.deleted.append(doc)
        return None


def _session(home, key, *, cwd='/Users/me/repo', at=None, stopped=False):
    harness = key.split(':', 1)[0]
    (sessions.turn_off if stopped else sessions.turn_on)(home, key, harness=harness, cwd=cwd, now=at)


def _talk(n):
    return [{'role': 'user' if i % 2 == 0 else 'agent', 'text': f'message {i} sk-abcdefghijklmnopqrstu' if i == 0
             else f'message {i}', 'at': 1796600000 + i} for i in range(n)]


def test_a_hub_session_is_sent_once_then_only_what_is_new_appended_to_its_document(home):
    writeback.save_state(home, {'since': 1000, 'sessions': {}})
    _session(home, 'claude-code:abc', at=2000)
    bank, talk = Bank(), _talk(2)
    settings = writeback.Settings()
    writeback.sweep(home, settings, server=SERVER, read=lambda h, s: talk, send=bank.send)
    writeback.sweep(home, settings, server=SERVER, read=lambda h, s: talk, send=bank.send)
    assert len(bank.items) == 1, 'nothing new: nothing sent'
    first = bank.items[0]
    assert first['document_id'] == 'harness-claude-code-abc' and first['update_mode'] == 'append'
    assert first['tags'] == ['source:harness', 'harness:claude-code', 'repo:repo', 'session:claude-code:abc']
    assert 'message 0' in first['content'] and 'Claude Code agent' in first['content']
    assert 'abcdefghijklmnopqrstu' not in first['content'], 'secrets are masked before anything is sent'
    talk += _talk(4)[2:]
    writeback.sweep(home, settings, server=SERVER, read=lambda h, s: talk, send=bank.send)
    assert 'message 0' not in bank.items[1]['content'] and 'message 3' in bank.items[1]['content']
    assert writeback.saved(home)[0]['messages'] == 4


def test_only_sessions_that_may_be_written_are(home):
    writeback.save_state(home, {'since': 1000, 'sessions': {}})
    _session(home, 'claude-code:early', at=500)
    _session(home, 'claude-code:stopped', at=2000, stopped=True)
    _session(home, 'codex-cli:offharness', at=2000)
    _session(home, 'antigravity:left-out', at=2000)
    _session(home, 'claude-code:client', at=2000, cwd='/Users/me/client/app')
    _session(home, 'claude-code:routed', at=2000, cwd='/Users/me/.hermes/plugin-data/agent-routing/harness-runs/t1')
    _session(home, 'claude-code:yes', at=2000)
    settings = writeback.Settings(
        lambda key: {'writeback_harnesses': ['claude-code', 'codex-cli'], 'writeback_skip': ['/Users/me/client']}.get(key),
        lambda harness: 'off' if harness == 'codex-cli' else 'ask')
    bank = Bank()
    writeback.sweep(home, settings, server=SERVER, read=lambda h, s: _talk(1), send=bank.send)
    assert [item['metadata']['session'] for item in bank.items] == ['claude-code:yes']
    switched_off = writeback.Settings(lambda key: False if key == 'writeback' else None)
    writeback.sweep(home, switched_off, server=SERVER, read=lambda h, s: _talk(3), send=bank.send)
    assert len(bank.items) == 1, 'write-back off: nothing more'


def test_the_first_gateway_with_write_back_starts_from_now(home):
    _session(home, 'claude-code:before', at=1000)
    sweeper = writeback.Sweeper(home, writeback.Settings())
    assert writeback.load_state(home)['since'] > 1000
    bank = Bank()
    writeback.sweep(home, writeback.Settings(), server=SERVER, read=lambda h, s: _talk(2), send=bank.send)
    assert bank.items == [], 'a session recorded before write-back (a setup check) is never written'
    sweeper.stop()


def test_a_failed_send_keeps_the_cursor_and_says_why_and_a_large_session_goes_in_parts(home):
    writeback.save_state(home, {'since': 1000, 'sessions': {}})
    _session(home, 'claude-code:abc', at=2000)
    writeback.sweep(home, writeback.Settings(), server=SERVER, read=lambda h, s: _talk(2),
                    send=Bank(fail='Hindsight did not answer (URLError)').send)
    mine = writeback.load_state(home)['sessions']['claude-code:abc']
    assert mine['sent'] == 0 and mine['problem'].startswith('Hindsight did not answer')
    big = [{'role': 'user', 'text': 'x' * 3000, 'at': 1796600000 + i} for i in range(30)]
    bank = Bank()
    writeback.sweep(home, writeback.Settings(), server=SERVER, read=lambda h, s: big, send=bank.send)
    sent = writeback.load_state(home)['sessions']['claude-code:abc']['sent']
    assert 0 < sent < 30 and len(bank.items[0]['content']) <= writeback.SEND_CHARS + 2000
    writeback.sweep(home, writeback.Settings(), server=SERVER, read=lambda h, s: big, send=bank.send)
    assert writeback.load_state(home)['sessions']['claude-code:abc']['sent'] > sent


def test_forget_deletes_the_document_and_saves_nothing_more(home):
    writeback.save_state(home, {'since': 1000, 'sessions': {}})
    _session(home, 'claude-code:abc', at=2000)
    bank = Bank()
    writeback.sweep(home, writeback.Settings(), server=SERVER, read=lambda h, s: _talk(2), send=bank.send)
    assert writeback.forget(home, 'claude-code:abc', server=SERVER, delete=bank.delete) is None
    assert bank.deleted == ['harness-claude-code-abc'] and writeback.saved(home) == []
    writeback.sweep(home, writeback.Settings(), server=SERVER, read=lambda h, s: _talk(4), send=bank.send)
    assert len(bank.items) == 1


def test_the_hub_page_shows_what_is_saved_and_hub_forget_needs_a_known_session(home, monkeypatch):
    writeback.save_state(home, {'since': 1000, 'sessions': {'claude-code:abc': {'sent': 3, 'at': 2000,
                                                                                'harness': 'claude-code',
                                                                                'cwd': '/Users/me/repo'}}})

    class Ctx:
        def get_config(self, key, default=None):
            return default

    class Places:
        pass
    places = Places()
    places.home = home
    monkeypatch.setattr(page.harnesses, 'status', lambda places: [])
    found = page.data(places, Ctx())
    assert found['writeback']['on'] and found['writeback']['saved'][0]['messages'] == 3
    run = page.command(lambda: places, Ctx())
    assert run('forget nope').startswith('Usage')
    monkeypatch.setattr(writeback, 'forget', lambda home, session: None)
    assert run('forget claude-code:abc').startswith('Forgot claude-code:abc')


# --- hermes_save -----------------------------------------------------------------------------------------------------

def test_hermes_save_keeps_a_note_in_hindsight_or_an_entry_in_memory_only_for_a_session_that_is_on(home):
    bank, written = Bank(), []

    def memory(target, content):
        written.append((target, content))
        return json.dumps({'success': True, 'message': 'Entry added.'})
    service = serve.Service(home, ['claude-code'], find_process=lambda harness, pid: PROCESS, delay=None,
                            save_options={'server': SERVER, 'send': bank.send, 'memory': memory}).start()
    try:
        spec = proxy.read_spec(service.spec_path('claude-code'))
        text, is_error, _ = proxy.ask(spec, 'hermes_save', {'text': 'Prefers short answers.'})
        assert is_error and 'use my Hermes hub' in text and not bank.items
        sessions.turn_on(home, 'claude-code:abc', harness='claude-code', cwd='/Users/me/repo', process=PROCESS)
        text, is_error, _ = proxy.ask(spec, 'hermes_save', {'text': 'The release is on Friday.'})
        assert not is_error and json.loads(text)['saved'] == 'hindsight'
        note = bank.items[0]
        assert note['content'] == 'The release is on Friday.' and 'kind:note' in note['tags']
        assert note['document_id'] == 'harness-claude-code-abc-notes' and 'repo:repo' in note['tags']
        text, is_error, _ = proxy.ask(spec, 'hermes_save', {'text': 'Writes Python.', 'where': 'user'})
        assert not is_error and written == [('user', 'Writes Python.')]
        text, is_error, _ = proxy.ask(spec, 'hermes_save', {'text': 'token: abcdefgh12345678', 'where': 'memory'})
        assert json.loads(text)['masked'] and 'abcdefgh12345678' not in written[-1][1]
        text, is_error, _ = proxy.ask(spec, 'hermes_save', {'text': 'x', 'where': 'elsewhere'})
        assert is_error
        calls = (serve.serve_dir(home, 'claude-code') / serve.CALLS).read_text()
        assert 'Friday' not in calls and 'Writes Python' not in calls, 'records never hold what was saved'
    finally:
        service.stop()
