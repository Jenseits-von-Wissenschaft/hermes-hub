"""0.7.0: each harness's choice (Off, When I ask, Always) applies at once, and "stop using my Hermes hub" ends it
for one session."""
import io
import json
from types import SimpleNamespace

import os

import pytest

from conftest import BIN, PLUGIN
from hermes_hub_plugin.hub import harnesses, priors_cli, runtime, serve, sessions, use
from hermes_hub_plugin.hub.harness_kit import proxy

PROCESS = {'pid': 4242, 'started': 'Fri Dec  4 20:00:00 2026'}


@pytest.fixture
def places(home, tmp_path):
    user = tmp_path / 'user'
    user.mkdir()
    return harnesses.Places(home, environ={'HOME': str(user), 'PATH': f"{BIN}:{os.environ['PATH']}"}, plugin_dir=PLUGIN)


def _none(query, **options):
    return [], None


def _text(output):
    return output['hookSpecificOutput']['additionalContext']


def test_the_choice_comes_from_use_json_then_the_hook_then_setup(home):
    assert use.choice(home, 'claude-code') == 'ask'  # nothing anywhere: the default
    (home / use.DATA).mkdir(parents=True, exist_ok=True)
    (home / use.DATA / use.SETUP).write_text(json.dumps({'claude-code': {'mode': 'always'}}))
    assert use.choice(home, 'claude-code') == 'always'
    assert use.choice(home, 'claude-code', 'ask') == 'ask'  # an older hook's --mode comes before setup.json
    use.set_one(home, 'claude-code', 'off')
    assert use.choice(home, 'claude-code', 'ask') == 'off' and use.read(home) == {'claude-code': 'off'}
    assert use.key('codex-cli') == 'use_codex_cli' and use.clean(' Always ') == 'always' and use.clean('on') is None
    assert use.clean(False) == 'off' and use.clean(None) is None
    settings = {'use_codex_cli': 'off', 'use_antigravity': 'bogus'}
    assert use.from_settings(home, harnesses.HARNESSES, settings.get) == {
        'codex-cli': 'off', 'claude-code': 'always', 'antigravity': 'ask', 'opencode': 'ask'}


def test_off_gives_nothing_from_either_hook(home):
    payload = {'session_id': 's1', 'cwd': '/tmp', 'source': 'startup', 'prompt': 'use my Hermes hub'}
    assert priors_cli.session('claude-code', payload, home=home, environ={}, mode='off') == (None, None)
    assert priors_cli.prompt('claude-code', payload, home=home, environ={}, mode='off', recaller=_none) == (None, None)
    assert not sessions.is_on(home, 'claude-code:s1')


def test_always_gives_every_new_session_the_priors_and_turns_it_on(home):
    payload = {'session_id': 's2', 'cwd': '/tmp', 'source': 'startup'}
    output, line = priors_cli.session('claude-code', payload, home=home, environ={}, mode='always', recaller=_none)
    assert _text(output).startswith(priors_cli.ALWAYS) and line['mode'] == 'always'
    assert sessions.is_on(home, 'claude-code:s2')
    output, _ = priors_cli.session('claude-code', dict(payload, source='compact'), home=home, environ={},
                                   mode='always', recaller=_none)
    assert _text(output).startswith(priors_cli.COMPACTED)
    assert priors_cli.session('claude-code', dict(payload, source='resume'), home=home, environ={}, mode='always',
                              recaller=_none)[0] is None


def test_stop_turns_the_hub_off_for_the_session_until_asked_again(home):
    for text in ('stop using my Hermes hub', "don't use my Hermes hub here", 'Don’t use my hermes hub',
                 'turn off my Hermes hub', 'please stop my hermes-hub'):
        assert priors_cli.stopping(text) and not priors_cli.asked(text), text
    payload = {'session_id': 's3', 'cwd': '/tmp', 'source': 'startup'}
    priors_cli.session('codex-cli', payload, home=home, environ={}, mode='always', recaller=_none)
    output, line = priors_cli.prompt('codex-cli', dict(payload, prompt='stop using my Hermes hub'), home=home,
                                     environ={}, mode='always')
    assert _text(output) == priors_cli.STOPPED and line['turned_off']
    assert not sessions.is_on(home, 'codex-cli:s3') and sessions.stopped(home, 'codex-cli:s3')
    # Always does not bring it back after a compaction; asking does
    assert priors_cli.session('codex-cli', dict(payload, source='compact'), home=home, environ={}, mode='always',
                              recaller=_none) == (None, None)
    output, line = priors_cli.prompt('codex-cli', dict(payload, prompt='use my Hermes hub again'), home=home,
                                     environ={}, mode='always', recaller=_none)
    assert _text(output).startswith(priors_cli.ASKED) and line['turned_on'] and sessions.is_on(home, 'codex-cli:s3')
    # stopping a session the hub was never on in says nothing, but keeps Always out of it
    output, line = priors_cli.prompt('codex-cli', {'session_id': 's4', 'prompt': 'without my Hermes hub, fix x'},
                                     home=home, environ={}, mode='always')
    assert output is None and line['turned_off'] and sessions.stopped(home, 'codex-cli:s4')


def test_a_stopped_session_is_not_on_for_the_server(home):
    sessions.turn_on(home, 'claude-code:a', harness='claude-code', cwd='/', process=PROCESS)
    assert sessions.on_for_process(home, 'claude-code', PROCESS)
    sessions.turn_off(home, 'claude-code:a', harness='claude-code', cwd='/', process=PROCESS)
    assert not sessions.on_for_process(home, 'claude-code', PROCESS)
    assert sessions.entry_for_process(home, 'claude-code', PROCESS) is None


def test_the_hook_goes_by_use_json_before_its_own_mode(home):
    use.set_one(home, 'claude-code', 'off')
    out = io.StringIO()
    assert priors_cli.main(['--harness', 'claude-code', '--mode', 'always', '--home', str(home)],
                           stdin=io.StringIO('{"session_id": "x", "cwd": "/"}'), stdout=out) == 0
    assert out.getvalue() == ''
    use.set_one(home, 'claude-code', 'always')
    assert priors_cli.main(['--harness', 'claude-code', '--mode', 'ask', '--home', str(home)],
                           stdin=io.StringIO('{"session_id": "y", "cwd": "/"}'), stdout=out) == 0
    assert 'additionalContext' in out.getvalue()
    use.set_one(home, 'codex-cli', 'off')
    check = io.StringIO()  # the setup check gives the priors whatever the choice, and logs nothing
    assert priors_cli.main(['--harness', 'codex-cli', '--check', '--home', str(home)], stdin=io.StringIO('{}'),
                           stdout=check) == 0
    assert 'additionalContext' in check.getvalue()
    assert [line['harness'] for line in priors_cli.recent(home)] == ['claude-code']


def test_the_server_refuses_a_harness_set_to_off(home):
    choice = {'claude-code': 'ask'}
    service = serve.Service(home, ['claude-code'], find_process=lambda harness, pid: PROCESS, delay=None,
                            choice=choice.get).start()
    try:
        sessions.turn_on(home, 'claude-code:s1', harness='claude-code', cwd='/', process=PROCESS)
        spec = proxy.read_spec(service.spec_path('claude-code'))
        choice['claude-code'] = 'off'
        text, is_error, _ = proxy.ask(spec, 'hermes_recall', {'query': 'x'})
        assert is_error and 'Off for Claude Code' in text
        calls = (serve.serve_dir(home, 'claude-code') / serve.CALLS).read_text()
        assert '"refused": "off-harness"' in calls
    finally:
        service.stop()


def test_the_mirror_copies_the_settings_for_the_hooks(home):
    settings = {}
    mirror = runtime.Mirror(home, settings.get)
    assert mirror.once() and use.read(home) == {h: 'ask' for h in harnesses.HARNESSES}
    assert not mirror.once()  # nothing changed: nothing written
    settings['use_antigravity'] = 'always'
    assert mirror.once() and use.read(home)['antigravity'] == 'always'


def test_the_manifest_offers_the_three_choices_per_harness():
    yaml = pytest.importorskip('yaml')
    schema = yaml.safe_load((PLUGIN / 'plugin.yaml').read_text())['config_schema']
    for harness in harnesses.HARNESSES:
        entry = schema[use.key(harness)]
        assert entry['type'] == 'str' and entry['choices'] == list(use.CHOICES) and entry['default'] == 'ask'


def test_hub_json_gives_the_page_what_it_shows_and_hub_says_it_in_text(places):
    from hermes_hub_plugin.hub import page
    store = {'tools_claude_code': ['web'], 'serving': True}
    ctx = SimpleNamespace(get_config=lambda key, default=None: store.get(key, default))
    harnesses.setup(places, 'claude-code', 'always')
    sessions.turn_on(places.home, 'claude-code:x', harness='claude-code', cwd='/')
    sessions.turn_off(places.home, 'claude-code:y', harness='claude-code', cwd='/')
    found = json.loads(page.command(lambda: places, ctx)('json'))
    rows = {row['harness']: row for row in found['harnesses']}
    assert [c['value'] for c in found['choices']] == list(use.CHOICES) and found['serving'] is True
    claude = rows['claude-code']
    assert claude['set_up'] and claude['choice'] == 'always' and claude['hooks_current'] is True
    assert claude['tools'] == ['web'] and claude['sessions_on'] == 1 and not rows['codex-cli']['set_up']
    assert found['catalogue'] is None and set(found['priors']) == {'style_chars', 'memory_chars', 'memory_files', 'recall'}
    text = page.command(lambda: places, ctx)('')
    assert 'Claude Code: Always' in text and 'Hermes tools on: web' in text and 'Codex CLI: not set up' in text


def test_the_page_ships_beside_the_plugin():
    script = (PLUGIN / 'desktop' / 'plugin.js').read_text()
    assert "'/hub json refresh'" in script and "'/hub json'" in script and "action: 'settings', key: ID" in script and 'registerSettingsPage' in script
    for prefix in ('use', 'tools'):
        assert f"settingKey('{prefix}', row.harness)" in script


def test_refresh_lists_the_tools_afresh_in_the_gateway_only(places, monkeypatch):
    from hermes_hub_plugin.hub import page
    ctx = SimpleNamespace(get_config=lambda key, default=None: default)
    monkeypatch.setattr(runtime, '_SERVICE', None)
    assert json.loads(page.command(lambda: places, ctx)('json refresh'))['refreshed'] is False
    asked = []
    monkeypatch.setattr(runtime, '_SERVICE', SimpleNamespace(tools=lambda fresh=False: asked.append(fresh)))
    found = json.loads(page.command(lambda: places, ctx)('json refresh'))
    assert found['refreshed'] is True and asked == [True] and 'refreshed' not in json.loads(page.command(lambda: places, ctx)('json'))
