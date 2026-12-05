"""HB3 slice 3: hermes_routing shows the user's routed work, through routing's own status, and what changed."""
import json

from hermes_hub_plugin.hub import routing_view, serve, sessions
from hermes_hub_plugin.hub.harness_kit import proxy

PROCESS = {'pid': 4242, 'started': 'Fri Dec  4 20:00:00 2026'}


def _step(status, summary=None, route=None, **more):
    return dict({'native_status': status, 'role': 'implement', 'summary': summary,
                 'route': route or {'provider': 'openai-codex', 'model': 'gpt-6.1-sol', 'effort': 'low'}}, **more)


def _status(**steps):
    running = {'workflow_id': 'wf-build', 'revision': 1, 'state': 'ACTIVE', 'mode': 'fixed',
               'steps': steps or {'plan': _step('done', 'Planned it.'), 'code': _step('running')}}
    ended = [{'workflow_id': f'wf-old{i}', 'revision': 1, 'state': 'COMPLETE', 'mode': 'fixed', 'steps': {}}
             for i in range(7)]
    return {'workflows': [running] + ended, 'last_dispatch_tick': 1796436000.0, 'registry': {'huge': 'x' * 5000}}


def test_the_summary_keeps_running_work_and_the_last_that_ended():
    answer = routing_view.summary(_status())
    assert [w['workflow_id'] for w in answer['running']] == ['wf-build']
    assert len(answer['ended_recently']) == routing_view.RECENT_ENDED and 'registry' not in json.dumps(answer)
    plan = answer['running'][0]['steps'][0]
    assert plan == {'id': 'plan', 'role': 'implement', 'route': 'openai-codex / gpt-6.1-sol / low', 'status': 'done',
                    'summary': 'Planned it.'}
    assert routing_view.summary(_status(), 'wf-build')['workflow']['workflow_id'] == 'wf-build'
    assert 'error' in routing_view.summary(_status(), 'wf-nope')


def test_updates_say_what_changed_since_the_last_look():
    watcher = routing_view.Watcher()
    assert watcher.look('s1', _status()) == (None, None)
    later = _status(plan=_step('done', 'Planned it.'), code=_step('done', 'Wrote the parser.', ended_at=1796436100))
    found, since = watcher.look('s1', later)
    assert since and found == [{'workflow_id': 'wf-build', 'step': 'code', 'change': 'step', 'from': 'running',
                                'to': 'done', 'route': 'openai-codex / gpt-6.1-sol / low',
                                'summary': 'Wrote the parser.', 'ended': routing_view._when(1796436100)}]
    assert watcher.look('s1', later)[0] == [] and watcher.look('s2', later)[0] is None


def _service(home, routing):
    service = serve.Service(home, ['claude-code'], find_process=lambda harness, pid: PROCESS, delay=None,
                            routing=routing).start()
    sessions.turn_on(home, 'claude-code:s1', harness='claude-code', cwd='/', process=PROCESS)
    return service


def _ask(service, **arguments):
    spec = proxy.read_spec(service.spec_path('claude-code'))
    text, is_error, _ = proxy.ask(spec, 'hermes_routing', arguments)
    return json.loads(text), is_error


def test_hermes_routing_reads_routing_status_only(home):
    state = {'status': _status(), 'calls': []}

    def routing(arguments):
        state['calls'].append(arguments)
        return json.dumps(state['status'])
    service = _service(home, routing)
    try:
        answer, is_error = _ask(service)
        assert not is_error and answer['running'][0]['workflow_id'] == 'wf-build'
        state['status'] = _status(plan=_step('done', 'Planned it.'), code=_step('done', 'Wrote it.'))
        answer, _ = _ask(service, action='updates')
        assert [c['step'] for c in answer['changes']] == ['code']
        answer, is_error = _ask(service, action='cancel', workflow_id='wf-build')
        assert is_error and 'status, updates, handoff and withdraw' in answer['error']
        assert all(call == {'action': 'status'} for call in state['calls']) and len(state['calls']) == 2
        log = (serve.serve_dir(home, 'claude-code') / serve.CALLS).read_text()
        assert [json.loads(line)['action'] for line in log.splitlines()] == ['status', 'updates', 'cancel']
    finally:
        service.stop()


def test_without_routing_the_tool_says_so(home):
    service = _service(home, lambda arguments: None)
    try:
        answer, is_error = _ask(service)
        assert is_error and answer['error'] == serve.NO_ROUTING
    finally:
        service.stop()


def test_a_handoff_is_proposed_through_routing_with_the_sessions_folder(home):
    calls = []

    def routing(arguments):
        calls.append(arguments)
        if arguments['action'] == 'handoff_propose':
            return json.dumps({'handoff_id': 'h-0123abcd', 'state': 'pending', 'start': '/routing handoff h-0123abcd'})
        if arguments['action'] == 'handoff_withdraw':
            return json.dumps({'handoff_id': arguments['handoff_id'], 'state': 'withdrawn'})
        return json.dumps(_status())
    service = serve.Service(home, ['claude-code'], find_process=lambda harness, pid: PROCESS, delay=None,
                            routing=routing).start()
    sessions.turn_on(home, 'claude-code:s1', harness='claude-code', cwd='/Users/u/Projects/parser', process=PROCESS)
    try:
        answer, is_error = _ask(service, action='handoff', text='Port the parser; Codex codes, Opus reviews.')
        assert not is_error and 'type /routing handoff h-0123abcd in a Hermes chat' in answer['tell_the_user']
        assert calls[0] == {'action': 'handoff_propose', 'text': 'Port the parser; Codex codes, Opus reviews.',
                            'origin': {'harness': 'claude-code', 'label': 'Claude Code',
                                       'cwd': '/Users/u/Projects/parser'}}
        answer, is_error = _ask(service, action='withdraw', handoff_id='h-0123abcd')
        assert not is_error and answer['state'] == 'withdrawn'
        assert _ask(service, action='handoff')[1] is True
        assert 'at most' in _ask(service, action='handoff', text='x' * 9000)[0]['error']
        assert len(calls) == 2
    finally:
        service.stop()


def test_an_older_routing_says_it_has_no_handoffs(home):
    service = _service(home, lambda arguments: json.dumps({'error': 'unsupported_action: handoff_propose'}))
    try:
        answer, is_error = _ask(service, action='handoff', text='do it')
        assert is_error and '1.26.0' in answer['error']
    finally:
        service.stop()


def test_pending_handoffs_show_in_the_status():
    status = dict(_status(), handoffs=[{'handoff_id': 'h-1', 'state': 'pending', 'created_at': 1796436000.0,
                                        'origin': {'label': 'Codex CLI'}, 'text': 'x'},
                                       {'handoff_id': 'h-2', 'state': 'started', 'created_at': 1796436000.0}])
    found = routing_view.summary(status)['pending_handoffs']
    assert [h['handoff_id'] for h in found] == ['h-1'] and 'created_at' not in found[0] and found[0]['created']
