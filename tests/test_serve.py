"""HB3 slice 1: the hub's server answers only sessions the user turned on, never more than SLOTS calls at once."""
import json
import threading

from hermes_hub_plugin.hub import harnesses, serve, sessions
from hermes_hub_plugin.hub.harness_kit import proxy

PROCESS = {'pid': 4242, 'started': 'Fri Dec  4 20:00:00 2026'}


def _service(home, **options):
    return serve.Service(home, ['claude-code', 'antigravity'], find_process=lambda harness, pid: PROCESS,
                         delay=None, **options).start()


def _ask(service, harness, name='hermes_recall', arguments=None, meta=None):
    spec = proxy.read_spec(service.spec_path(harness))
    text, is_error, _ = proxy.ask(spec, name, arguments or {'query': 'release plan'}, meta)
    return text, is_error


def test_a_session_that_is_not_on_is_refused_and_one_that_is_gets_recall(home):
    service = _service(home)
    try:
        text, is_error = _ask(service, 'claude-code')
        assert is_error and 'use my Hermes hub' in text
        sessions.turn_on(home, 'claude-code:s1', harness='claude-code', cwd='/', process=PROCESS)
        text, is_error = _ask(service, 'claude-code')
        assert not is_error and json.loads(text)['memories'] == []  # no Hindsight in the test home
        calls = [json.loads(line) for line in
                 (serve.serve_dir(home, 'claude-code') / serve.CALLS).read_text().splitlines()]
        assert [c.get('refused') for c in calls] == ['off-session', None] and 'release' not in json.dumps(calls)
        spec = proxy.read_spec(service.spec_path('claude-code'))
        assert [t['name'] for t in spec['tools']] == ['hermes_recall', 'hermes_tool', 'hermes_routing', 'hermes_save']
        assert spec['instructions'] == serve.INSTRUCTIONS
    finally:
        service.stop()


def test_antigravity_counts_the_conversation_id_it_sends(home):
    service = serve.Service(home, ['antigravity'], find_process=lambda harness, pid: None).start()
    try:
        sessions.turn_on(home, 'antigravity:c7', harness='antigravity', cwd='/')
        assert _ask(service, 'antigravity')[1] is True
        assert _ask(service, 'antigravity', meta={'antigravity.google/root_conversation_id': 'c7'})[1] is False
    finally:
        service.stop()


def test_past_the_limit_a_call_is_refused_at_once(home):
    service = _service(home, slots=1)
    sessions.turn_on(home, 'claude-code:s1', harness='claude-code', cwd='/', process=PROCESS)
    try:
        assert service.slots.acquire(blocking=False)  # one call running
        text, is_error = _ask(service, 'claude-code')
        assert is_error and 'busy' in text
        service.slots.release()
        assert _ask(service, 'claude-code')[1] is False
    finally:
        service.stop()


def test_switched_off_the_hub_answers_nothing(home):
    state = {'on': False}
    service = _service(home, serving=lambda: state['on'])
    sessions.turn_on(home, 'claude-code:s1', harness='claude-code', cwd='/', process=PROCESS)
    try:
        text, is_error = _ask(service, 'claude-code')
        assert is_error and text == serve.OFF
        state['on'] = True
        assert _ask(service, 'claude-code')[1] is False
    finally:
        service.stop()


def test_the_peer_pid_is_the_callers(home):
    seen = []
    service = serve.Service(home, ['codex-cli'], find_process=lambda harness, pid: seen.append(pid)).start()
    try:
        _ask(service, 'codex-cli')
    finally:
        service.stop()
    import os
    assert seen == [os.getpid()]


def _ctx(unloads):
    from types import SimpleNamespace
    return SimpleNamespace(get_config=lambda key, default=None: default, on_unload=unloads.append)


def _gateway_run(runner):
    from types import SimpleNamespace
    return {'gateway.run': SimpleNamespace(_gateway_runner_ref=lambda: runner['now'])}


def test_the_servers_start_in_the_gateway_process_only(home):
    import json
    import os
    from hermes_hub_plugin.hub import runtime
    unloads = []
    ctx = _ctx(unloads)
    gateway, elsewhere = _gateway_run({'now': object()}), _gateway_run({'now': None})
    assert runtime.start(ctx, home, environ={}, modules={}, wait=False) is None
    assert runtime.start(ctx, home, environ={'HERMES_KANBAN_TASK': 't'}, modules=gateway, wait=False) is None
    assert runtime.start(ctx, home, environ={}, modules=elsewhere, wait=False) is None, 'gateway.run loaded, no runner'
    (home / 'gateway.pid').write_text(json.dumps({'pid': os.getppid()}))
    assert runtime.start(ctx, home, environ={}, modules=gateway, wait=False) is None, 'Hermes records another gateway'
    (home / 'gateway.pid').write_text(json.dumps({'pid': os.getpid()}))
    service = runtime.start(ctx, home, environ={}, modules=gateway, wait=False)
    try:
        assert set(service.bridges) == set(harnesses.HARNESSES)
        assert runtime.start(ctx, home, environ={}, modules=gateway, wait=False) is service, 'once per process'
        assert runtime.read_status(home) == {**runtime.read_status(home), 'pid': os.getpid(),
                                             'harnesses': list(service.bridges)}
        assert proxy.read_spec(service.spec_path('codex-cli'))['tools'][0]['name'] == 'hermes_recall'
        for unload in unloads:
            unload()
        assert service.bridges == {}, 'unloading the plugin stops them'
    finally:
        service.stop()


def test_a_process_waits_until_it_holds_the_gateway_runner(home, monkeypatch):
    import os
    from hermes_hub_plugin.hub import runtime
    monkeypatch.setattr(runtime, 'POLL_SECONDS', 0.01)
    unloads, runner = [], {'now': None}
    thread = runtime.start(_ctx(unloads), home, environ={}, modules=_gateway_run(runner))
    try:
        thread.join(0.1)
        assert thread.is_alive() and runtime.read_status(home) == {}, 'no runner yet: no servers, no specs'
        runner['now'] = object()
        thread.join(5)
        assert not thread.is_alive() and runtime.read_status(home)['pid'] == os.getpid()
    finally:
        for unload in unloads:
            unload()
    monkeypatch.setattr(runtime, 'WAIT_SECONDS', 0.05)
    waiting = runtime.start(_ctx(unloads), home, environ={}, modules=_gateway_run({'now': None}))
    waiting.join(2)
    assert not waiting.is_alive(), 'a process that never holds the runner gives up'


def test_always_mode_turns_each_new_session_on(home):
    from hermes_hub_plugin.hub import priors_cli
    priors_cli.session('codex-cli', {'session_id': 'a1', 'cwd': '/', 'source': 'startup'}, home=home, environ={})
    assert sessions.is_on(home, 'codex-cli:a1')
