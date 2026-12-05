"""0.8.0: OpenCode, through one plugin file the hub writes, which OpenCode loads by itself (OpenCode 2.0.32)."""
import json
import os
import shutil
import subprocess

import pytest

from conftest import BIN, PLUGIN
from hermes_hub_plugin.hub import harnesses, priors_cli, serve, sessions, use
from hermes_hub_plugin.hub.harness_kit import proxy


@pytest.fixture
def places(home, tmp_path):
    user = tmp_path / 'user'
    binary = user / '.opencode' / 'bin' / 'opencode'  # OpenCode's installer's place, not on PATH
    binary.parent.mkdir(parents=True)
    binary.write_text('#!/bin/sh\nexit 0\n')
    binary.chmod(0o755)
    return harnesses.Places(home, environ={'HOME': str(user), 'PATH': f"{BIN}:/usr/bin:/bin"}, plugin_dir=PLUGIN)


def _none(query, **options):
    return [], None


def test_setup_writes_one_plugin_file_and_undo_removes_it(places):
    target = places.user / '.config' / 'opencode' / 'plugins' / 'hermes-hub.js'
    assert places.binary('opencode') == str(places.user / '.opencode' / 'bin' / 'opencode')
    assert any('opencode service restart' in line for line in harnesses.plan(places, 'opencode', 'ask'))
    report = harnesses.setup(places, 'opencode', 'ask')
    text = target.read_text()
    assert text.startswith(harnesses.OPENCODE_MARK) and harnesses.opencode_present(places)
    assert json.dumps(str(PLUGIN / 'bin' / 'hermes-priors')) in text and '"--home"' in text
    assert json.dumps(str(places.spec('opencode'))) in text and '"type": "local"' in text
    assert any('opencode service restart' in line for line in report['next']) and use.read(places.home) == {
        'opencode': 'ask'}
    row = {item['harness']: item for item in harnesses.status(places)}['opencode']
    assert row['set_up'] and row['entry_present'] is True and row['hooks_current'] is True and row['choice'] == 'ask'
    assert harnesses.setup(places, 'opencode')['mode'] == 'ask'  # again: refreshed, the choice kept
    done = harnesses.undo(places, 'opencode')['done']
    assert not target.exists() and any('removed' in line for line in done)
    assert 'opencode' not in harnesses.load_state(places.home)


def test_setup_leaves_a_plugin_file_that_is_not_the_hubs(places):
    target = harnesses.opencode_plugin(places)
    target.parent.mkdir(parents=True)
    target.write_text('export default {}\n')
    with pytest.raises(harnesses.SetupError, match='not from the hub'):
        harnesses.setup(places, 'opencode', 'ask')
    assert target.read_text() == 'export default {}\n'


def test_the_priors_for_opencode_say_what_to_keep(home):
    payload = {'session_id': 'ses_1', 'cwd': '/tmp', 'source': 'startup', 'prompt': 'fix the build'}
    assert priors_cli.session('opencode', payload, home=home, environ={}, mode='ask', recaller=_none) == (None, None)
    output, line = priors_cli.session('opencode', payload, home=home, environ={}, mode='always', recaller=_none)
    assert output['keep'] and not output['clear'] and output['system'].startswith(priors_cli.ALWAYS)
    assert sessions.is_on(home, 'opencode:ses_1') and line['mode'] == 'always'
    asked = dict(payload, session_id='ses_2', prompt='use my Hermes hub and fix the build')
    output, line = priors_cli.prompt('opencode', asked, home=home, environ={}, mode='ask', recaller=_none)
    assert output['keep'] and output['system'].startswith(priors_cli.ON_SINCE) and line['turned_on']
    output, _ = priors_cli.prompt('opencode', asked, home=home, environ={}, mode='ask', recaller=_none)
    assert not output['keep'] and output['system'].startswith(priors_cli.AGAIN)
    # OpenCode keeps the plugin's text out of the transcript: a resumed session the hub is on in gets it again
    output, _ = priors_cli.session('opencode', dict(asked, source='resume'), home=home, environ={}, mode='ask',
                                   recaller=_none)
    assert output['keep'] and output['system'].startswith(priors_cli.ON_SINCE)
    output, line = priors_cli.prompt('opencode', dict(asked, prompt='stop using my Hermes hub'), home=home,
                                     environ={}, mode='ask')
    assert output == {'system': priors_cli.STOPPED, 'keep': False, 'clear': True} and line['turned_off']
    assert priors_cli.session('opencode', dict(asked, source='resume'), home=home, environ={}, mode='always',
                              recaller=_none) == (None, None)


def test_the_server_goes_by_the_session_opencode_names_in_each_call(home):
    service = serve.Service(home, ['opencode'], find_process=lambda harness, pid: {'pid': 1, 'started': 'x'},
                            delay=None).start()
    try:
        spec = proxy.read_spec(service.spec_path('opencode'))
        sessions.turn_on(home, 'opencode:ses_on', harness='opencode', cwd='/')
        assert proxy.ask(spec, 'hermes_recall', {'query': 'x'}, {'ai.opencode/sessionID': 'ses_on'})[1] is False
        assert proxy.ask(spec, 'hermes_recall', {'query': 'x'}, {'ai.opencode/sessionID': 'ses_off'})[1] is True
        # one service runs every OpenCode session: no process stands for one, so no meta means no session
        assert proxy.ask(spec, 'hermes_recall', {'query': 'x'})[1] is True
    finally:
        service.stop()
    assert sessions.harness_process('opencode') is None


NODE_CHECK = r"""
import plugin from "./plugin.mjs"
const hooks = {}
const servers = {}
const ctx = {
  location: { directory: "/work" },
  mcp: { transform: (edit) => edit({ set: (name, config) => { servers[name] = config } }) },
  session: { hook: (name, callback) => { hooks[name] = callback } },
}
await plugin.setup(ctx)
const user = (id, text) => ({ id, role: "user", content: [{ type: "text", text }] })
const call = async (sessionID, messages) => {
  const event = { sessionID, messages, system: [] }
  await hooks.context(event)
  return event.system.map((part) => part.text)
}
const one = [user("m1", "hello")]
const two = [...one, { role: "assistant", content: [] }, user("m2", "please use my Hermes hub")]
const three = [...two, { role: "assistant", content: [] }, user("m3", "thanks")]
console.log(JSON.stringify({
  id: plugin.id,
  servers,
  first: await call("s1", one),
  same_turn: await call("s1", one),
  asked: await call("s1", two),
  next_turn: await call("s1", three),
  resumed: await call("s2", three),
}))
"""

FAKE_PRIORS = r"""#!/bin/sh
input=$(cat)
event=session
for arg in "$@"; do [ "$previous" = --event ] && event=$arg; previous=$arg; done
printf '%s %s\n' "$event" "$input" >> "$(dirname "$0")/calls.log"
if [ "$event" = session ]; then
  case "$input" in *'"source": "resume"'*|*'"source":"resume"'*) printf '{"system": "RESUMED", "keep": true}' ;;
  *) printf '{"system": "KEPT", "keep": true}' ;; esac
else
  printf '{"system": "TURN", "keep": false}'
fi
"""


@pytest.mark.skipif(not shutil.which('node'), reason='node is not installed')
def test_the_plugin_runs_the_priors_once_per_turn_and_keeps_what_it_should(places, tmp_path):
    folder = tmp_path / 'node'
    folder.mkdir()
    fake = folder / 'hermes-priors'
    fake.write_text(FAKE_PRIORS)
    fake.chmod(0o755)
    text = harnesses.opencode_text(places).replace(json.dumps(str(PLUGIN / 'bin' / 'hermes-priors')),
                                                   json.dumps(str(fake)))
    (folder / 'plugin.mjs').write_text(text)
    (folder / 'check.mjs').write_text(NODE_CHECK)
    done = subprocess.run(['node', 'check.mjs'], cwd=folder, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    found = json.loads(done.stdout)
    assert found['id'] == 'hermes-hub'
    assert found['servers']['hermes']['type'] == 'local'
    assert found['servers']['hermes']['command'] == [str(PLUGIN / 'bin' / 'hermes-tools'), str(places.spec('opencode'))]
    assert found['first'] == ['KEPT'] and found['same_turn'] == ['KEPT']
    assert found['asked'] == ['KEPT', 'TURN'] and found['next_turn'] == ['KEPT']
    assert found['resumed'] == ['RESUMED']  # a session first seen with earlier prompts: resumed
    calls = (folder / 'calls.log').read_text().splitlines()
    assert [line.split(' ', 1)[0] for line in calls] == ['session', 'prompt', 'session']
    first = json.loads(calls[0].split(' ', 1)[1])
    assert first == {'session_id': 's1', 'cwd': '/work', 'prompt': 'hello', 'source': 'startup'}
