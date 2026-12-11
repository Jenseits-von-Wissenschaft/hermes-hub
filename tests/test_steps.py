"""A routed step on a hub model (agent-routing 1.40, hermes-hub 0.14): the step's grant decides, not the user's guard
settings; the run must show that the route's model answered; nothing is asked, because nobody is there."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from conftest import BIN
from hermes_hub_plugin.hub import models
from hermes_hub_plugin.hub.harness_kit import guard
from hermes_hub_plugin.hub.runners import Run, antigravity, dsh

MODEL = 'Opus-5.5-in-Claude-Code'
SYSTEM = {'role': 'system', 'content': 'You are a Kanban worker.'}
TOOLS = [{'type': 'function', 'function': {'name': n, 'parameters': {'type': 'object', 'properties': {}}}}
         for n in ('kanban_show', 'kanban_complete')]


@pytest.fixture
def engine(home, tmp_path, monkeypatch):
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(tmp_path / 'claude'))
    monkeypatch.setattr(models, 'STEP_EVIDENCE_SECONDS', 1)
    # The user lets a chat's harness push and write anywhere; a routed step still may not.
    return models.Engine(home, binary=str(BIN / 'claude-model'), setting=lambda key: 'allow')


@pytest.fixture
def step(tmp_path):
    folder = tmp_path / 'steps' / 'draft'
    folder.mkdir(parents=True)
    return {'task': 't_1', 'tools': ['read_file', 'terminal'], 'folders': [str(folder)], 'effort': 'high'}


def turn(engine, step, words, *, effort='high', model=MODEL):
    return list(engine.turn(model=model, messages=[SYSTEM, {'role': 'user', 'content': words}], tools=TOOLS,
                            effort=effort, info={'session_id': 'worker-1', 'folder': '/elsewhere', 'step': step}))


def record(engine, task='t_1'):
    return json.loads((engine.home / models.STEPS / f'{task}.json').read_text())


def run_dir(engine):
    return next((engine.home / models.DATA / 'runs').iterdir())


def text(pieces):
    return ''.join(p for k, p in pieces if k == 'text')


def test_a_step_works_in_its_own_folder_under_its_own_rules_and_shows_its_model(engine, step):
    assert text(turn(engine, step, 'write the draft')).startswith('Reply to: ')
    rules = json.loads((run_dir(engine) / 'guard.json').read_text())
    folder = str(Path(step['folders'][0]).resolve())
    assert rules['write_folders'] == [folder] and rules['approve'] is None
    assert set(rules['modes'].values()) == {'refuse'}, "the user's `allow` is for their chats"
    run = json.loads((Path(folder) / '.fake-claude.jsonl').read_text().splitlines()[-1])
    assert run['cwd'] == folder and 'CLAUDE_CODE_SUBAGENT_MODEL_FORCE' in run['env']
    system = run['args'][run['args'].index('--append-system-prompt') + 1]
    assert 'one step of a workflow' in system and 'Nobody is here to approve' in system
    assert 'starting subagents' in system and 'running commands' not in system
    assert 'fenced code blocks' in system
    found = record(engine)
    assert (found['state'], found['problem'], found['models']) == ('ended', None, ['claude-opus-5-5'])
    assert found['route'] == 'claude-code/claude-opus-5-5' and found['effort'] == 'high'


def test_a_step_another_model_answered_is_stopped_before_it_completes_its_card(engine, step):
    pieces = turn(engine, step, 'off route, use tool kanban_complete')
    assert not any(k == 'tool_calls' for k, _ in pieces), 'Hermes never gets the call'
    found = record(engine)
    assert found['state'] == 'refused' and 'claude-haiku-5-5 instead of claude-opus-5-5' in found['problem']


def test_a_step_completes_its_card_through_hermes(engine, step):
    pieces = turn(engine, step, 'please use tool kanban_complete now')
    calls = [p for k, p in pieces if k == 'tool_calls']
    assert calls and calls[0][0][1] == 'kanban_complete' and record(engine)['models'] == ['claude-opus-5-5']
    assert record(engine)['last'] == 'Bash: ls', "its own latest tool, for routing's live view"
    said = [json.loads(line) for line in (engine.home / models.STEPS / 't_1.jsonl').read_text().splitlines()]
    assert {'tool': 'Bash', 'detail': 'ls'} in [t for r in said for t in r['tools']]
    assert all(r['agent'] == 'main' and r['at'] for r in said)
    engine.turns['worker-1'].stop('test over')


def test_what_a_steps_harness_says_is_kept_reply_by_reply(home, step):
    kept = models.Step(home, step)
    for kind, piece in (('thinking', 'Let me '), ('thinking', 'look.\n'), ('thinking', '→ Bash: ls -l\n'),
                        ('thinking', '→ Read: a.md\n'), ('text', 'Found '), ('text', 'it.'),
                        ('thinking', '↳ → Grep: x\n'), ('thinking', '↳ a helper spoke\n'), ('text', 'Done: yes.')):
        kept.heard(kind, piece)
    kept.flush()
    said = [json.loads(line) for line in kept.path.with_suffix('.jsonl').read_text().splitlines()]
    assert [(r['agent'], r['thought'], r['text'], [t['tool'] for t in r['tools']]) for r in said] == [
        ('main', 'Let me look.', '', ['Bash', 'Read']), ('main', '', 'Found it.', []), ('subagent', '', '', ['Grep']),
        ('subagent', '', 'a helper spoke', []), ('main', '', 'Done: yes.', [])]
    assert said[0]['tools'][0]['detail'] == 'ls -l'


def test_a_step_whose_guard_did_not_run_is_stopped_and_stays_stopped(engine, step):
    """Dec 10: DeepSeek Harness switched its hook bridge off after an update, and nothing said so."""
    pieces = turn(engine, step, 'unguarded, use tool kanban_show')
    assert not any(k == 'tool_calls' for k, _ in pieces)
    assert "without the step's guard" in record(engine)['problem']
    assert 'this step was stopped' in text(turn(engine, step, 'go on')), 'Hermes asks again: nothing runs'
    assert "without the step's guard" in record(engine)['problem']


def test_deepseek_harness_runs_steps_only_with_a_bridge_of_its_own_version(tmp_path, monkeypatch):
    monkeypatch.setenv('DSH_HOME', str(tmp_path))
    monkeypatch.setattr(dsh, 'own_version', lambda binary: '0.2.2-rc.5')
    assert 'not installed' in dsh.bridge_problem('dsh')
    for version in ('0.2.1-rc.2', '0.2.2-rc.5'):
        for name in dsh.HOOK_PACKAGES:
            folder = tmp_path / 'profiles' / 'headless' / 'node_modules' / '@deepseek-ai' / name
            folder.mkdir(parents=True, exist_ok=True)
            (folder / 'package.json').write_text(json.dumps({'version': version}))
        problem = dsh.bridge_problem('dsh')
        assert (problem is None) == (version == '0.2.2-rc.5')
        assert problem is None or 'dsh-hooks-claude-code@0.2.2-rc.5' in problem


def test_an_effort_is_never_changed_for_a_step(engine, step):
    assert 'nothing ran' in text(turn(engine, dict(step, effort='ultra'), 'go', effort='ultra'))
    assert 'ultra' in record(engine)['problem'] and not (engine.home / models.DATA / 'runs').exists()
    assert 'nothing ran' in text(turn(engine, step, 'go', effort='low')), 'the call and the step must agree'


def test_a_step_needs_a_folder_and_a_harness_that_can_be_checked(engine, step, home):
    assert 'no folder' in text(turn(engine, dict(step, folders=[]), 'go'))
    (home / models.CATALOG).parent.mkdir(parents=True, exist_ok=True)
    (home / models.CATALOG).write_text(json.dumps({'routes': [{
        'id': 'X-in-OpenCode', 'label': 'X in OpenCode', 'harness': 'opencode', 'model': 'p/x', 'efforts': ['high']}]}))
    engine.binaries['opencode'] = str(BIN / 'claude-model')
    assert 'which model answered' in text(turn(engine, step, 'go', model='X-in-OpenCode'))
    support = models.step_support()
    assert support['claude-code'] is True and support['codex-cli'] is True and 'OpenCode' in support['opencode']


def decide(step, tool, args=None, cwd='/work'):
    rules = guard.grant(['/work'], '/dev/null', step=step, modes={'push': 'allow'}, approve={'socket': 'x'})
    return guard.decide(rules, tool, args or {}, cwd)


def test_the_guard_gives_a_step_only_what_it_was_granted():
    bare = guard.step_rules([], model='m', effort='high')
    full = guard.step_rules(['terminal', 'web_search', 'web_extract', 'delegate_task'], model='m', effort='high')
    for tool in ('Bash', 'Agent', 'WebSearch', 'WebFetch', 'invoke_subagent', 'run_command'):
        assert not decide(bare, tool, {'command': 'ls', 'CommandLine': 'ls'})[0], tool
        assert decide(full, tool, {'command': 'ls', 'CommandLine': 'ls'})[0], tool
    assert decide(bare, 'Read', {'file_path': '/etc/hosts'}) == (True, None)
    assert decide(bare, 'mcp__hermes__kanban_complete') == (True, None)
    allowed, reason = decide(full, 'Bash', {'command': 'git push origin main'})
    assert not allowed and reason == 'pushing is refused in a routed step'
    assert not decide(full, 'Write', {'file_path': '/elsewhere/x'})[0]
    assert decide(guard.step_rules([], model='m', effort=None, shell_always=True), 'shell', {'command': 'cat a'})[0]


def test_antigravity_in_a_step_reaches_only_the_steps_hermes_tools_and_never_its_own_plugin():
    rules = guard.step_rules(['terminal'], model='gemini-4-neon', effort='high')
    assert decide(rules, 'call_mcp_tool', {'ServerName': guard.AGY_SERVER, 'ToolName': 'kanban_show'})[0]
    assert not decide(rules, 'call_mcp_tool', {'ServerName': 'hermes-hub_hermes', 'ToolName': 'x'})[0]
    assert not decide(rules, 'write_to_file', {'TargetFile': '/work/.agents/plugins/hermes-hub-chat/hooks.json'})[0]
    assert not decide(rules, 'run_command', {'CommandLine': 'rm -r .agents/plugins'})[0]
    assert not decide(rules, 'write_to_file', {'CodeContent': 'x'})[0]
    assert decide(rules, 'write_to_file', {'TargetFile': '/work/a.md', 'CodeContent': 'see .agents/plugins'})[0]
    assert guard.AGY_SERVER == antigravity.SERVER
    assert not decide(rules, 'browser_subagent')[0]


def test_the_guards_hook_records_the_model_and_stops_antigravity_off_its_route(tmp_path):
    grant = tmp_path / 'guard.json'
    evidence = tmp_path / 'evidence.jsonl'
    grant.write_text(json.dumps(guard.grant([tmp_path], evidence, step=guard.step_rules(
        ['terminal'], model='gemini-4-neon', effort='high'))))

    def hook(call):
        return subprocess.run([sys.executable, guard.__file__, str(grant)], input=json.dumps(call), text=True,
                              capture_output=True)
    assert json.loads(hook({'invocationNum': 1, 'modelName': 'gemini-4-neon-high'}).stdout) == {}
    off = json.loads(hook({'invocationNum': 2, 'modelName': 'gemini-4-neon-low'}).stdout)
    assert off['terminationBehavior'] == 'terminate' and 'effort' in off['errorMessage']
    hook({'tool_name': 'shell', 'tool_input': {'command': 'ls'}, 'model': 'gpt-6.2-sol', 'cwd': str(tmp_path)})
    hook({'tool_name': 'Bash', 'tool_input': {'command': 'ls'}, 'effort': {'level': 'max'}, 'cwd': str(tmp_path)})
    assert models.evidence_models(evidence) == [('gemini-4-neon', 'high'), ('gemini-4-neon', 'low'),
                                                ('gpt-6.2-sol', None)]


def test_deepseek_harness_gets_only_the_granted_tools_and_a_refused_call_that_ran_is_seen(tmp_path):
    rules = guard.step_rules(['web_search'], model='deepseek-flash', effort='high')
    overlay = dsh.RUNNER._overlay(Run(run_dir=tmp_path, folder=tmp_path, model='deepseek-flash', effort='high',
                                      step=rules), tmp_path)
    off = [row['id'] for row in map(lambda line: json.loads(line[2:]), overlay.splitlines()) if row.get('disabled')]
    assert 'tool-bash' in off and 'tool-subagent' in off and 'tool-web' not in off
    stream = dsh.Stream(guard.step_rules(['terminal'], model='deepseek-flash', effort='high'))
    call = {'type': 'tool_call', 'tool': 'bash', 'callId': 'c1', 'input': {'command': 'git push'}}
    stream.feed(json.dumps(call))
    assert stream.feed(json.dumps({'type': 'tool_result', 'callId': 'c1', 'status': 'error'})) == []
    stream.feed(json.dumps(call))
    assert stream.feed(json.dumps({'type': 'tool_result', 'callId': 'c1', 'status': 'ok'})) == [
        ('violation', 'pushing is refused in a routed step')]


def usage(chat_home, total, *, resume, conversation='c-1'):
    stream = antigravity.Stream(Run(chat_home=str(chat_home), resume=resume))
    stream.feed(json.dumps({'event': 'init', 'conversation_id': conversation}))
    for index in range(total.pop('tools', 0)):
        stream.feed(json.dumps({'event': 'step_update', 'step_update': {
            'conversation_id': conversation, 'step_index': index, 'step_type': 'tool', 'tool_name': 'view'}}))
    out = stream.feed(json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': 'ok', 'usage': total}}))
    return out[0][1]['usage']


def test_antigravitys_running_total_is_taken_apart_into_turns(tmp_path):
    """Dec 10: a result's usage is the conversation's so far. Read as one turn's, a chat of four turns showed
    2,185,488 tokens against a window of a million, and Hermes reset it."""
    first = usage(tmp_path, {'input_tokens': 1000, 'cache_read_tokens': 9000, 'output_tokens': 50}, resume=False)
    assert first == {'input_tokens': 1000, 'cache_read_input_tokens': 9000, 'output_tokens': 50}
    second = usage(tmp_path, {'input_tokens': 1600, 'cache_read_tokens': 39000, 'output_tokens': 80,
                              'thinking_tokens': 20, 'tools': 2}, resume=True)
    assert second == {'input_tokens': 200, 'cache_read_input_tokens': 10000, 'output_tokens': 50}
    assert set(usage(tmp_path, {'input_tokens': 5, 'cache_read_tokens': 5}, resume=True).values()) == {5, 0}, \
        'below the total before: taken as it is'
    unknown = usage(tmp_path / 'old', {'input_tokens': 270629, 'cache_read_tokens': 1914859}, resume=True)
    assert set(unknown.values()) == {0}, 'a chat from before 0.14: nothing this once'


def test_a_live_run_keeps_its_folder_however_many_runs_start_beside_it(engine, monkeypatch):
    monkeypatch.setattr(models, 'KEEP_RUNS', 1)
    root = engine.home / models.DATA / 'runs'
    for name, pid, ended in (('a-live', os.getpid(), False), ('b-over', os.getpid(), True), ('c-dead', 999999, False),
                             ('d-new', os.getpid(), False)):
        (root / name).mkdir(parents=True)
        (root / name / 'start.json').write_text(json.dumps({'pid': pid}))
        if ended:
            (root / name / models.ENDED).touch()
        time.sleep(0.02)
        os.utime(root / name)
    engine._run_dir('worker-2')
    assert {p.name for p in root.iterdir()} >= {'a-live', 'd-new'}
    assert not (root / 'b-over').exists() and not (root / 'c-dead').exists()


def test_two_processes_do_not_lose_each_others_chats(home):
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import conftest; "
            "from hermes_hub_plugin.hub import models; s = models.Store(sys.argv[2]); "
            "[s.put(f'{sys.argv[3]}-{i}', {'harness': 'claude-code'}) for i in range(40)]")
    here = str(Path(__file__).parent)
    running = [subprocess.Popen([sys.executable, '-c', code, here, str(home), name]) for name in ('a', 'b')]
    assert [p.wait(60) for p in running] == [0, 0]
    assert len(models.Store(home).all()) == 80


def test_the_provider_hands_routings_grant_on():
    pytest.importorskip('providers')
    import importlib.util
    from conftest import ROOT
    from providers import get_provider_profile
    spec = importlib.util.spec_from_file_location('hub_models_provider_steps',
                                                  ROOT / 'plugin' / 'hermes-hub-models' / '__init__.py')
    plugin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plugin)
    seen = []
    get_provider_profile('hermes-hub').turn_handler = lambda **kw: seen.append(kw['info']) or iter([('stop', None)])
    plugin.Client().chat.completions.create(model=MODEL, messages=[], metadata={
        'hermes_hub': {'session_id': 's'}, 'routed_step': {'task': 't_1'}})
    assert seen == [{'session_id': 's', 'step': {'task': 't_1'}}]


def test_a_model_is_checked_with_one_small_step_that_leaves_nothing_behind(engine, home):
    found = engine.check_model(model=MODEL, effort='high')
    assert not found['ok'] and 'did not write check.md' in found['problem'], 'the fake harness writes no file'
    assert found['models'] == ['claude-opus-5-5']
    assert not list((home / models.STEPS).glob('*')) and not list((home / models.DATA / 'side').glob('check-*'))
    assert engine.store.all() == {}
    assert 'takes low' in engine.check_model(model=MODEL, effort='ultra')['problem']


def test_routing_ends_a_steps_harness_while_hermes_waits_for_it(engine, step):
    import threading
    pieces, done = [], threading.Event()

    def read():
        pieces.extend(turn(engine, step, 'hang'))
        done.set()
    threading.Thread(target=read, daemon=True).start()
    until = time.time() + 10
    while time.time() < until and not (engine.turns.get('worker-1') and engine.turns['worker-1'].process):
        time.sleep(0.05)
    process = engine.turns['worker-1'].process
    assert not engine.stop_step('another', 'x')
    assert engine.stop_step('worker-1', 'the user stopped this agent')
    assert done.wait(15) and process.wait(10) is not None
    assert record(engine)['problem'] == 'the user stopped this agent'


def leashed(tmp_path, body, grace=30):
    """A process that starts a harness (here `sleep`), ties it to itself and then dies in its own way."""
    from hermes_hub_plugin.hub import leash
    code = ('import os, subprocess, sys, time\nsys.path.insert(0, sys.argv[1])\nfrom leash import Leash\n'
            "h = subprocess.Popen(['sleep', '60'], start_new_session=True)\n"
            f'l = Leash(h.pid, {grace})\nprint(h.pid, flush=True)\n{body}\n')
    owner = subprocess.Popen([sys.executable, '-c', code, str(Path(leash.__file__).parent)], stdout=subprocess.PIPE,
                             text=True)
    return owner, int(owner.stdout.readline()), leash


def test_a_harness_does_not_outlive_the_process_that_started_it(tmp_path):
    owner, harness, leash = leashed(tmp_path, 'time.sleep(60)')
    owner.kill()
    assert leash.wait_for_exit(harness, 10), 'a killed worker takes its harness with it'
    owner, harness, leash = leashed(tmp_path, 'l.replied(); time.sleep(0.2); os._exit(0)', grace=1)
    assert not leash.wait_for_exit(harness, 0.5), 'its reply is in: it gets a moment to exit by itself'
    assert leash.wait_for_exit(harness, 10)
    owner, harness, leash = leashed(tmp_path, 'l.exited(); os._exit(0)')
    assert owner.wait(10) == 0
    assert not leash.wait_for_exit(harness, 1), 'said to have exited: nothing is signalled'
    os.kill(harness, 9)


def test_a_note_for_a_steps_agent_comes_with_its_next_tool_call(engine, step, tmp_path):
    rules = guard.grant(step['folders'], tmp_path / 'evidence.jsonl',
                        step=guard.step_rules(['terminal'], model='claude-opus-5-5', effort='high'))
    grant = tmp_path / 'guard.json'
    grant.write_text(json.dumps(rules))

    def call(tool='Read', **extra):
        return subprocess.run([sys.executable, guard.__file__, str(grant)], text=True, capture_output=True,
                              input=json.dumps(dict({'tool_name': tool, 'tool_input': {}}, **extra)))
    (tmp_path / guard.NOTE).write_text('Use 2025 figures only.')
    assert call('WebSearch').returncode == 2, 'refused as before; the note waits for a call that would run'
    assert call(agent_id='sub-1').returncode == 0, "a subagent's call goes on"
    held = call()
    assert held.returncode == 2 and 'Use 2025 figures only.' in held.stderr and 'refused' not in held.stderr
    assert call().returncode == 0 and not list(tmp_path.glob(guard.NOTE + '*'))

    (tmp_path / guard.NOTE).write_text('Again.')
    agy = subprocess.run([sys.executable, guard.__file__, str(grant)], text=True, capture_output=True,
                         input=json.dumps({'toolCall': {'name': 'view_file', 'args': {}}}))
    answer = json.loads(agy.stdout)
    assert answer['decision'] == 'deny' and 'Again.' in answer['reason']


def test_routing_hands_a_note_to_a_run_and_takes_it_back(engine, step):
    import threading
    assert not engine.note_step('worker-1', 'nobody yet')
    threading.Thread(target=lambda: turn(engine, step, 'hang'), daemon=True).start()
    until = time.time() + 10
    while time.time() < until and not (engine.turns.get('worker-1') and engine.turns['worker-1'].process):
        time.sleep(0.05)
    assert engine.note_step('worker-1', 'first') and engine.note_step('worker-1', 'first, and second')
    note = engine.turns['worker-1'].run_dir / guard.NOTE
    assert note.read_text() == 'first, and second'
    assert not engine.note_step('worker-1'), 'still waiting'
    assert not engine.note_step('worker-1', withdraw=True) and not note.exists(), 'taken back, so not delivered'
    engine.note_step('worker-1', 'third')
    note.unlink()
    assert engine.note_step('worker-1') is True, 'the agent has it'
    engine.stop_step('worker-1', 'done here')
