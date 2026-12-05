"""HB3 slice 1: the hub's server answers only sessions the user turned on, never more than SLOTS calls at once."""
import json
import threading

from hermes_hub_plugin.hub import serve, sessions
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
        assert [t['name'] for t in spec['tools']] == ['hermes_recall', 'hermes_tool', 'hermes_routing']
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


def test_the_servers_start_in_the_gateway_only(home, monkeypatch):
    from types import SimpleNamespace
    from hermes_hub_plugin.hub import runtime
    unloads = []
    ctx = SimpleNamespace(get_config=lambda key, default=None: default, on_unload=unloads.append)
    assert runtime.start(ctx, home, environ={}, modules={}) is None
    assert runtime.start(ctx, home, environ={'HERMES_KANBAN_TASK': 't'}, modules={'gateway.run': 1}) is None
    service = runtime.start(ctx, home, environ={}, modules={'gateway.run': 1})
    try:
        assert set(service.bridges) == {'codex-cli', 'claude-code', 'antigravity'} and unloads[0] == service.stop
        assert len(unloads) == 2  # and the Mirror of the choices
        for stop in unloads:
            stop()
        service.start()
        assert runtime.read_status(home)['harnesses'] == list(service.bridges)
        assert proxy.read_spec(service.spec_path('codex-cli'))['tools'][0]['name'] == 'hermes_recall'
    finally:
        service.stop()


def test_always_mode_turns_each_new_session_on(home):
    from hermes_hub_plugin.hub import priors_cli
    priors_cli.session('codex-cli', {'session_id': 'a1', 'cwd': '/', 'source': 'startup'}, home=home, environ={})
    assert sessions.is_on(home, 'codex-cli:a1')
