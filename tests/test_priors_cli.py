"""hermes-priors: what each harness's session-start hook prints, and that it never holds up or fails a session."""
import io
import json
import os
import subprocess

from conftest import PLUGIN, make_home
from hermes_hub_plugin.hub import priors_cli, sessions


def _recaller(seen):
    def recall(query, **options):
        seen.append((query, options))
        return [{'text': 'The user prefers small steps.', 'type': 'world', 'date': ''}], None
    return recall


def test_codex_and_claude_get_additional_context_recalled_for_the_repository(home, tmp_path):
    repo = tmp_path / 'hermes-hub'
    (repo / '.git').mkdir(parents=True)
    seen = []
    output, line = priors_cli.session('codex-cli', {'cwd': str(repo / 'docs'), 'source': 'startup'}, home=home,
                                      recaller=_recaller(seen), environ={})
    text = output['hookSpecificOutput']['additionalContext']
    assert output['hookSpecificOutput']['hookEventName'] == 'SessionStart'
    assert 'Prefer short answers' in text and 'The user prefers small steps.' in text
    assert seen[0][0] == 'work in the repository hermes-hub' and seen[0][1]['seconds'] == 4
    assert line['chars'] == len(text) and line['recalled'] == 1 and line['source'] == 'startup'
    assert 'Prefer' not in json.dumps(line)  # the log keeps sizes, never the text


def test_antigravity_gets_a_system_message_recalled_for_its_first_prompt(home):
    seen = []
    output, _ = priors_cli.session('antigravity', {'workspacePaths': ['/tmp/proj'], 'lastUserInput': 'fix the CI'},
                                   home=home, recaller=_recaller(seen), environ={})
    assert 'Prefer short answers' in output['injectSteps'][0]['systemMessage']['systemMessage']
    assert seen[0][0] == 'work in the folder proj; fix the CI'


def test_routed_steps_and_resumed_sessions_get_nothing(home):
    output, line = priors_cli.session('codex-cli', {'cwd': '/tmp'}, home=home, environ={'HERMES_ROUTED_STEP': 't1'})
    assert output is None and 'routed step' in line['skipped']
    output, line = priors_cli.session('claude-code', {'cwd': '/tmp', 'source': 'resume'}, home=home, environ={})
    assert output is None and 'resumed' in line['skipped']


def test_nothing_to_give_prints_nothing(tmp_path):
    empty = make_home(tmp_path / 'empty', soul=None, user=None, memory=None)
    output, line = priors_cli.session('codex-cli', {'cwd': '/'}, home=empty, environ={})
    assert output is None and 'no priors' in line['skipped']


def test_the_claude_code_block_stays_under_its_10000_character_cap(home):
    (home / 'memories' / 'MEMORY.md').write_text('note ' * 4000)
    output, _ = priors_cli.session('claude-code', {'cwd': '/'}, home=home, environ={})
    assert len(output['hookSpecificOutput']['additionalContext']) <= 9000


def test_main_logs_one_line_and_always_exits_zero(home, monkeypatch):
    out = io.StringIO()
    assert priors_cli.main(['--harness', 'claude-code', '--mode', 'always', '--home', str(home)],
                           stdin=io.StringIO('not json'), stdout=out) == 0
    assert 'additionalContext' in out.getvalue()
    assert [r['harness'] for r in priors_cli.recent(home)] == ['claude-code']
    monkeypatch.setattr(priors_cli, 'session', lambda *a, **k: 1 / 0)
    out = io.StringIO()
    assert priors_cli.main(['--harness', 'codex-cli', '--home', str(home)], stdin=io.StringIO('{}'), stdout=out) == 0
    assert out.getvalue() == '' and 'ZeroDivisionError' in priors_cli.recent(home)[-1]['error']
    assert priors_cli.main(['--harness', 'codex-cli', '--home', str(home), '--no-log'], stdin=io.StringIO('{}'),
                           stdout=io.StringIO()) == 0
    assert len(priors_cli.recent(home)) == 2
    assert priors_cli.main(['--bogus'], stdin=io.StringIO('{}'), stdout=io.StringIO()) == 2


def test_the_launcher_finds_a_python_and_prints_the_hook_json(home, tmp_path):
    environ = {'PATH': os.environ['PATH'], 'HOME': str(tmp_path), 'HERMES_HOME': str(tmp_path / 'no-venv')}
    done = subprocess.run([str(PLUGIN / 'bin' / 'hermes-priors'), '--harness', 'antigravity', '--mode', 'always',
                           '--home', str(home)], input='{"cwd": "/"}', capture_output=True, text=True, env=environ, timeout=30)
    assert done.returncode == 0
    assert 'Prefer short answers' in json.loads(done.stdout)['injectSteps'][0]['systemMessage']['systemMessage']
    broken = subprocess.run([str(PLUGIN / 'bin' / 'hermes-priors'), '--harness', 'nope'], input='{}',
                            capture_output=True, text=True, env=environ, timeout=30)
    assert broken.returncode == 0 and broken.stdout == ''


# --- ask mode: the prompt hook --------------------------------------------------------------------------------------

def test_the_hub_is_asked_for_with_my_hermes_hub_only():
    for text in ('use my Hermes hub', 'Please USE MY HERMES HUB to fix this', 'with my hermes-hub, check the CI',
                 'ask my\nHermes hub', 'consult my HermesHub'):
        assert priors_cli.asked(text), text
    for text in ('fix the Hermes hub tests', 'use the Hermes hub repo', 'my hermes notes', 'use my hermes hubs', '',
                 None):
        assert not priors_cli.asked(text), text


def test_asking_turns_the_hub_on_for_the_session_then_recalls_for_each_new_ask(home):
    seen = []
    payload = {'session_id': 's1', 'cwd': '/tmp/proj', 'prompt': 'use my Hermes hub to plan the release'}
    assert priors_cli.prompt('claude-code', dict(payload, prompt='plan the release'), home=home, environ={}) == \
        (None, None)  # not asked: nothing, and nothing to log
    assert not sessions.is_on(home, 'claude-code:s1')
    output, line = priors_cli.prompt('claude-code', payload, home=home, recaller=_recaller(seen), environ={})
    text = output['hookSpecificOutput']['additionalContext']
    assert output['hookSpecificOutput']['hookEventName'] == 'UserPromptSubmit'
    assert text.startswith(priors_cli.ASKED) and 'Prefer short answers' in text and line['turned_on']
    assert seen[0][0] == 'work in the folder proj; use my Hermes hub to plan the release'
    assert sessions.is_on(home, 'claude-code:s1') and not sessions.is_on(home, 'codex-cli:s1')
    output, line = priors_cli.prompt('claude-code', dict(payload, prompt='use my Hermes hub: what about CI?'),
                                     home=home, recaller=_recaller(seen), environ={})
    text = output['hookSpecificOutput']['additionalContext']
    assert text.startswith(priors_cli.AGAIN) and 'Prefer short answers' not in text
    assert 'The user prefers small steps.' in text and 'turned_on' not in line and line['recalled'] == 1


def test_turning_the_hub_on_gives_the_files_at_once_and_the_recall_with_the_next_prompt(home):
    seen, started = [], []

    def later(home_, key, focus):  # start_later's process, run here
        started.append((key, focus))
        priors_cli.recall_later(home_, key, focus, recaller=_recaller(seen))
    payload = {'session_id': 's9', 'cwd': '/tmp/proj', 'prompt': 'use my Hermes hub to plan the release'}
    output, line = priors_cli.prompt('claude-code', payload, home=home, recaller=_recaller(seen), environ={},
                                     later=later)
    text = output['hookSpecificOutput']['additionalContext']
    assert 'Prefer short answers' in text and text.endswith(priors_cli.RECALLING), 'the files now'
    assert 'The user prefers small steps.' not in text and line['later'] and line['turned_on']
    assert started == [('claude-code:s9', 'work in the folder proj; use my Hermes hub to plan the release')]
    assert priors_cli.prompt('claude-code', dict(payload, session_id='other', prompt='go on'), home=home,
                             environ={}) == (None, None), "another session's recall is not its own"
    output, line = priors_cli.prompt('claude-code', dict(payload, prompt='go on'), home=home, environ={})
    text = output['hookSpecificOutput']['additionalContext']
    assert text.startswith(priors_cli.LATER) and 'The user prefers small steps.' in text and line['later']
    assert priors_cli.prompt('claude-code', dict(payload, prompt='and then?'), home=home, environ={}) == (None, None)
    assert not list(priors_cli.later_dir(home).glob('*'))


def test_a_recall_nobody_picked_up_is_dropped_after_an_hour(home):
    priors_cli.recall_later(home, 'codex-cli:old', 'x', recaller=_recaller([]))
    assert priors_cli.take_later(home, 'codex-cli:else', now=__import__('time').time() + 3601) is None
    assert not list(priors_cli.later_dir(home).glob('*'))


def test_start_later_runs_the_recall_in_a_process_of_its_own(home):
    import time
    priors_cli.start_later(home, 'codex-cli:bg', 'work in the folder proj')
    deadline = time.time() + 20
    while time.time() < deadline and not list(priors_cli.later_dir(home).glob('*.json')):
        time.sleep(0.1)
    found = priors_cli.take_later(home, 'codex-cli:bg')
    assert found is not None and found['key'] == 'codex-cli:bg', 'written by the detached process'
    assert not list(priors_cli.later_dir(home).glob('*.pending'))


def test_antigravity_answers_on_a_turns_first_model_call_only(home):
    payload = {'conversationId': 'c1', 'workspacePaths': ['/tmp/proj'], 'lastUserInput': 'use my hermes hub please',
               'invocationNum': 2}
    assert priors_cli.prompt('antigravity', payload, home=home, recaller=_recaller([]), environ={}) == (None, None)
    output, line = priors_cli.prompt('antigravity', dict(payload, invocationNum=0), home=home,
                                     recaller=_recaller([]), environ={})
    assert output['injectSteps'][0]['systemMessage']['systemMessage'].startswith(priors_cli.ASKED)
    assert sessions.is_on(home, 'antigravity:c1') and line['event'] == 'prompt'


def test_in_ask_mode_only_sessions_the_hub_is_on_in_get_the_priors_after_a_compaction(home):
    payload = {'session_id': 's2', 'cwd': '/tmp', 'source': 'compact'}
    assert priors_cli.session('codex-cli', payload, home=home, environ={}, mode='ask') == (None, None)
    sessions.turn_on(home, 'codex-cli:s2', harness='codex-cli', cwd='/tmp')
    output, line = priors_cli.session('codex-cli', payload, home=home, environ={}, mode='ask')
    assert output['hookSpecificOutput']['additionalContext'].startswith(priors_cli.COMPACTED) and line['mode'] == 'ask'
    assert priors_cli.session('codex-cli', payload, home=home, environ={'HERMES_ROUTED_STEP': 't'}, mode='ask') == \
        (None, None)
    assert priors_cli.prompt('codex-cli', {'session_id': 's3', 'prompt': 'use my hermes hub'}, home=home,
                             environ={'HERMES_ROUTED_STEP': 't'}) == (None, None)


def test_the_session_record_keeps_the_newest(home, monkeypatch):
    monkeypatch.setattr(sessions, 'KEEP', 2)
    for number, at in enumerate((100.0, 300.0, 200.0)):
        sessions.turn_on(home, f'claude-code:s{number}', harness='claude-code', cwd='/', now=at)
    assert set(json.loads(sessions.path(home).read_text())) == {'claude-code:s1', 'claude-code:s2'}
    sessions.turn_on(home, 'claude-code:new', harness='claude-code', cwd='/', now=300.0 + 31 * 86400)
    assert set(json.loads(sessions.path(home).read_text())) == {'claude-code:new'}


def _launch(arguments, payload, home, tmp_path):
    environ = {'PATH': os.environ['PATH'], 'HOME': str(tmp_path), 'HERMES_HOME': str(tmp_path / 'no-venv')}
    return subprocess.run([str(PLUGIN / 'bin' / 'hermes-priors'), *arguments, '--home', str(home)],
                          input=json.dumps(payload), capture_output=True, text=True, env=environ, timeout=30)


def test_the_launcher_screens_prompts_and_antigravity_always_gets_json(home, tmp_path):
    ask = ['--mode', 'ask', '--event', 'prompt']
    done = _launch(['--harness', 'claude-code', *ask], {'session_id': 'x', 'prompt': 'fix the tests'}, home, tmp_path)
    assert done.returncode == 0 and done.stdout == ''
    done = _launch(['--harness', 'antigravity', *ask], {'lastUserInput': 'fix the tests'}, home, tmp_path)
    assert done.returncode == 0 and done.stdout == '{}'
    done = _launch(['--harness', 'antigravity', *ask], {'lastUserInput': 'my hermes notes', 'invocationNum': 0},
                   home, tmp_path)  # past the screen, but not asked: Python prints nothing, the launcher {}
    assert done.stdout == '{}'
    done = _launch(['--harness', 'codex-cli', *ask], {'session_id': 'y', 'cwd': '/', 'prompt': 'Use my Hermes hub'},
                   home, tmp_path)
    assert json.loads(done.stdout)['hookSpecificOutput']['hookEventName'] == 'UserPromptSubmit'
    assert [r.get('turned_on') for r in priors_cli.recent(home)] == [True]  # the screened prompts left no line
    priors_cli.recall_later(home, 'claude-code:z', 'x', recaller=_recaller([]))  # a finished background recall
    done = _launch(['--harness', 'claude-code', *ask], {'session_id': 'z', 'prompt': 'fix the tests'}, home, tmp_path)
    assert 'The user prefers small steps.' in json.loads(done.stdout)['hookSpecificOutput']['additionalContext']
    done = _launch(['--harness', 'claude-code', *ask], {'session_id': 'z', 'prompt': 'next'}, home, tmp_path)
    assert done.stdout == '', 'given once'


def test_the_harness_process_is_the_nearest_ancestor_named_like_the_harness(monkeypatch):
    table = {40: (30, 'Fri Dec  4 20:00:00 2026', 'sh'), 30: (20, 'Fri Dec  4 19:59:00 2026', 'claude'),
             20: (1, 'Fri Dec  4 08:00:00 2026', 'zsh')}
    monkeypatch.setattr(sessions, 'process_of', lambda pid: table.get(pid))
    assert sessions.harness_process('claude-code', 40) == {'pid': 30, 'started': 'Fri Dec  4 19:59:00 2026'}
    assert sessions.harness_process('codex-cli', 40) is None


def test_process_of_reads_this_process():
    parent, started, name = sessions.process_of(os.getpid())
    assert parent == os.getppid() and len(started.split()) == 5 and name


def test_a_session_is_on_for_its_harness_process_only(home):
    process = {'pid': 30, 'started': 'Fri Dec  4 19:59:00 2026'}
    sessions.turn_on(home, 'claude-code:s9', harness='claude-code', cwd='/', process=process)
    assert sessions.on_for_process(home, 'claude-code', dict(process))
    assert not sessions.on_for_process(home, 'claude-code', dict(process, started='Sat Dec  5 01:00:00 2026'))
    assert not sessions.on_for_process(home, 'codex-cli', process) and not sessions.on_for_process(home, 'x', None)
