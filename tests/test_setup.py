"""hermes hub setup and undo: the hook in each harness's own config, backups first, and undo back to before."""
import json
import os
from types import SimpleNamespace

import pytest

from conftest import BIN, PLUGIN
from hermes_hub_plugin.hub import cli, harnesses, use


@pytest.fixture
def places(home, tmp_path):
    user = tmp_path / 'user'
    user.mkdir()
    environ = {'HOME': str(user), 'PATH': f"{BIN}:{os.environ['PATH']}"}
    return harnesses.Places(home, environ=environ, plugin_dir=PLUGIN)


def _hooks(places):
    return json.loads((places.codex / 'hooks.json').read_text())


def test_the_hook_command_runs_the_plugins_hermes_priors_and_names_a_non_default_home(places, tmp_path):
    command = places.hook_command('codex-cli')
    assert command.startswith(str(PLUGIN / 'bin' / 'hermes-priors')) and harnesses.MARK in command
    assert '--harness codex-cli --home' in command
    default = harnesses.Places(tmp_path / 'user' / '.hermes', environ=places.environ, plugin_dir=PLUGIN)
    assert '--home' not in default.hook_command('codex-cli')
    assert harnesses.canonical('codex') == 'codex-cli' and harnesses.canonical('agy') == 'antigravity'
    with pytest.raises(harnesses.SetupError):
        harnesses.canonical('kimi-code')


def test_codex_setup_creates_hooks_json_and_undo_removes_it(places):
    report = harnesses.setup(places, 'codex', 'always')
    group = _hooks(places)['hooks']['SessionStart'][0]
    assert group['matcher'] == 'startup|clear|compact' and '--mode' not in group['hooks'][0]['command']
    assert group['hooks'][0]['additionalContextLimit'] == 4000 and group['hooks'][0]['timeout'] == 15
    assert any('/hooks' in line for line in report['next']) and report['mode'] == 'always'
    assert harnesses.load_state(places.home)['codex-cli']['installed'] is True
    report = harnesses.undo(places, 'codex-cli')
    assert not (places.codex / 'hooks.json').exists() and 'removed (setup created it)' in report['done'][-2]
    assert not (places.codex / 'config.toml').exists()
    assert 'codex-cli' not in harnesses.load_state(places.home)


def test_codex_gets_both_hooks_with_no_mode_and_setup_sets_the_choice(places):
    places.codex.mkdir(parents=True)
    original = '{"hooks": {"UserPromptSubmit": [{"hooks": [{"type": "command", "command": "echo mine"}]}]}}'
    (places.codex / 'hooks.json').write_text(original)
    report = harnesses.setup(places, 'codex')  # ask is the default
    hooks = _hooks(places)['hooks']
    record = harnesses.load_state(places.home)['codex-cli']
    assert report['mode'] == 'ask' and record['mode'] == 'ask' and record['hooks'] == harnesses.HOOKS
    assert use.read(places.home) == {'codex-cli': 'ask'}
    mine, ours = hooks['UserPromptSubmit']
    assert mine['hooks'][0]['command'] == 'echo mine' and 'matcher' not in ours
    assert ours['hooks'][0]['command'].endswith('--harness codex-cli --event prompt --home ' + str(places.home))
    start = hooks['SessionStart'][0]
    assert start['matcher'] == 'startup|clear|compact' and '--mode' not in start['hooks'][0]['command']
    assert '--event' not in start['hooks'][0]['command']
    before = (places.codex / 'hooks.json').read_text()
    harnesses.setup(places, 'codex', 'always')  # the same hooks: only the choice changes
    assert (places.codex / 'hooks.json').read_text() == before and use.read(places.home) == {'codex-cli': 'always'}
    use.set_one(places.home, 'codex-cli', 'off')
    harnesses.setup(places, 'codex')  # again without a mode: keeps the choice
    assert use.read(places.home) == {'codex-cli': 'off'}
    assert harnesses.status(places)[0]['choice'] == 'off' and harnesses.status(places)[0]['hooks_current'] is True
    assert harnesses.codex_present(places)
    harnesses.undo(places, 'codex')
    assert (places.codex / 'hooks.json').read_text() == original
    with pytest.raises(harnesses.SetupError, match='unknown mode'):
        harnesses.setup(places, 'codex', 'sometimes')


def test_codex_keeps_the_users_hooks_and_undo_restores_the_file_byte_for_byte(places):
    places.codex.mkdir(parents=True)
    original = '{"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "echo mine"}]}],\n' \
               ' "PreToolUse": []}}'
    (places.codex / 'hooks.json').write_text(original)
    harnesses.setup(places, 'codex-cli')
    harnesses.setup(places, 'codex-cli')  # again: still one hub entry, and the first backup
    starts = _hooks(places)['hooks']['SessionStart']
    assert [g['hooks'][0]['command'] for g in starts][0] == 'echo mine' and len(starts) == 2
    report = harnesses.undo(places, 'codex-cli')
    assert (places.codex / 'hooks.json').read_text() == original
    assert 'restored from the backup' in report['done'][-2]


def test_codex_undo_keeps_changes_made_since_setup(places):
    harnesses.setup(places, 'codex-cli')
    data = _hooks(places)
    data['hooks']['Stop'] = [{'hooks': [{'type': 'command', 'command': 'echo later'}]}]
    (places.codex / 'hooks.json').write_text(json.dumps(data))
    report = harnesses.undo(places, 'codex-cli')
    assert _hooks(places) == {'hooks': {'Stop': [{'hooks': [{'type': 'command', 'command': 'echo later'}]}]}}
    assert 'stays without' in report['done'][-2]


def test_codex_setup_warns_when_hooks_are_switched_off(places):
    places.codex.mkdir(parents=True)
    (places.codex / 'config.toml').write_text('[features]\nhooks = false\n')
    report = harnesses.setup(places, 'codex-cli')
    assert any('turns hooks off' in line for line in report['next'])


def test_claude_setup_installs_the_plugin_with_claudes_own_commands_and_undo_restores(places):
    places.claude.mkdir(parents=True)
    original = '{\n  "model": "opus",\n  "enabledPlugins": {"other@x": true}\n}\n'
    (places.claude / 'settings.json').write_text(original)
    report = harnesses.setup(places, 'claude-code')
    plugin = harnesses.claude_marketplace(places) / 'plugins' / 'hermes-hub'
    hooks = json.loads((plugin / 'hooks' / 'hooks.json').read_text())['hooks']
    assert hooks['SessionStart'][0]['matcher'] == 'startup|clear|compact' and 'matcher' not in hooks['UserPromptSubmit'][0]
    assert '--harness claude-code --event prompt' in hooks['UserPromptSubmit'][0]['hooks'][0]['command']
    assert '--mode' not in json.dumps(hooks)
    assert any('use my Hermes hub' in line for line in report['next'])
    market = json.loads((harnesses.claude_marketplace(places) / '.claude-plugin' / 'marketplace.json').read_text())
    assert market['plugins'][0]['source'] == './plugins/hermes-hub' and market['name'] == 'hermes-hub'
    assert json.loads((places.claude / 'settings.json').read_text())['enabledPlugins']['hermes-hub@hermes-hub']
    calls = [json.loads(line) for line in (places.claude.parent / 'claude-calls.jsonl').read_text().splitlines()]
    assert [c[:3] for c in calls] == [['plugin', 'validate', str(plugin)],
                                      ['plugin', 'marketplace', 'add'], ['plugin', 'install', 'hermes-hub@hermes-hub']]
    assert len(report['done']) == 3
    harnesses.setup(places, 'claude-code')  # again: installed afresh, since Claude Code runs its own copy
    calls = [json.loads(line) for line in (places.claude.parent / 'claude-calls.jsonl').read_text().splitlines()]
    assert [c[1] for c in calls[3:]] == ['validate', 'uninstall', 'install']
    (places.claude / 'plugins' / 'cache' / 'hermes-hub' / 'hermes-hub' / '0.1.0').mkdir(parents=True)
    report = harnesses.undo(places, 'claude-code')
    assert (places.claude / 'settings.json').read_text() == original
    assert not (places.claude / 'plugins' / 'known_marketplaces.json').exists()
    assert not (places.claude / 'plugins' / 'installed_plugins.json').exists()
    assert not harnesses.claude_marketplace(places).exists()
    assert not (places.claude / 'plugins' / 'cache' / 'hermes-hub').exists()


def test_an_empty_plugin_record_that_was_there_before_is_restored_as_it_was(places):
    (places.claude / 'plugins').mkdir(parents=True)
    original = '{"version": 2, "plugins": {}}'
    (places.claude / 'plugins' / 'installed_plugins.json').write_text(original)
    harnesses.setup(places, 'claude-code')
    harnesses.undo(places, 'claude-code')
    assert (places.claude / 'plugins' / 'installed_plugins.json').read_text() == original


def test_antigravity_setup_installs_a_global_plugin_and_undo_takes_it_out(places):
    report = harnesses.setup(places, 'antigravity')
    installed = harnesses.agy_installed(places)
    hooks = json.loads((installed / 'hooks.json').read_text())
    command = hooks['hermes-hub']['PreInvocation'][0]['command']
    assert '--harness antigravity --event prompt' in command and command.startswith('test -x ')
    assert command.endswith("|| printf '{}'") and list(hooks['hermes-hub']) == ['PreInvocation', 'SessionStart']
    assert '--event' not in hooks['hermes-hub']['SessionStart'][0]['command']
    assert any('Antigravity app' in line for line in report['next'])
    harnesses.setup(places, 'antigravity', 'always')  # again: replaced, not refused
    hooks = json.loads((installed / 'hooks.json').read_text())
    assert list(hooks['hermes-hub']) == ['PreInvocation', 'SessionStart'] and use.read(places.home)['antigravity'] == 'always'
    harnesses.undo(places, 'antigravity')
    assert not installed.exists() and not (places.gemini / 'import_manifest.json').exists()


def test_antigravity_setup_refuses_a_plugin_folder_that_is_not_the_hubs(places):
    (harnesses.agy_installed(places)).mkdir(parents=True)
    with pytest.raises(harnesses.SetupError, match='not from the hub'):
        harnesses.setup(places, 'antigravity')


def test_backups_come_first_and_undo_without_setup_is_refused(places):
    places.codex.mkdir(parents=True)
    (places.codex / 'hooks.json').write_text('{"hooks": {}}')
    report = harnesses.setup(places, 'codex-cli')
    manifest = json.loads((harnesses.Path(report['backup']) / 'manifest.json').read_text())
    entry = manifest['files'][str(places.codex / 'hooks.json')]
    assert entry['existed'] and (harnesses.Path(report['backup']) / 'files' / entry['backup']).read_text() == \
        '{"hooks": {}}'
    with pytest.raises(harnesses.SetupError, match='was not set up'):
        harnesses.undo(places, 'claude-code')


def test_invalid_json_is_never_overwritten(places):
    places.codex.mkdir(parents=True)
    (places.codex / 'hooks.json').write_text('{broken')
    with pytest.raises(harnesses.SetupError, match='not valid JSON'):
        harnesses.setup(places, 'codex-cli')
    assert (places.codex / 'hooks.json').read_text() == '{broken'


def test_the_cli_shows_status_a_dry_run_and_setup(places, capsys):
    assert cli.run(SimpleNamespace(action='setup', harness='codex', dry_run=True, undo=False), places) == 0
    assert 'Dry run only' in capsys.readouterr().out and not (places.codex / 'hooks.json').exists()
    assert cli.run(SimpleNamespace(action='setup', harness='codex', dry_run=False, undo=False), places) == 0
    assert 'Next, yourself' in capsys.readouterr().out
    assert cli.run(SimpleNamespace(action='status'), places) == 0
    out = capsys.readouterr().out
    assert 'Codex CLI (codex-cli): set up just now, When I ask: say "use my Hermes hub"' in out and 'Hook: ok' in out
    assert 'Claude Code (claude-code): not set up' in out
    assert cli.run(SimpleNamespace(action='setup', harness='codex', dry_run=False, undo=True), places) == 0
    assert 'taken out' in capsys.readouterr().out
    assert cli.run(SimpleNamespace(action='undo', harness='codex'), places) == 1


def test_each_harness_gets_the_hermes_mcp_server_and_undo_takes_it_out(places):
    places.codex.mkdir(parents=True)
    original = '# mine\nmodel = "gpt-6.1-sol"\n\n[mcp_servers.other]\ncommand = "x"\n'
    (places.codex / 'config.toml').write_text(original)
    harnesses.setup(places, 'codex')
    harnesses.setup(places, 'codex')  # again: one block
    text = (places.codex / 'config.toml').read_text()
    import tomllib
    server = tomllib.loads(text)['mcp_servers']['hermes']
    assert text.count(harnesses.TOML_BEGIN) == 1 and text.startswith(original)
    assert server['command'].endswith('/bin/hermes-tools') and server['args'] == [str(places.spec('codex-cli'))]
    harnesses.undo(places, 'codex')
    assert (places.codex / 'config.toml').read_text() == original
    (places.codex / 'config.toml').write_text('[mcp_servers.hermes]\ncommand = "theirs"\n')
    with pytest.raises(harnesses.SetupError, match='not the hub'):
        harnesses.setup(places, 'codex')
    assert not harnesses.codex_present(places)  # refused before any write
    harnesses.setup(places, 'claude')
    mcp = json.loads((harnesses.claude_marketplace(places) / 'plugins' / 'hermes-hub' / '.mcp.json').read_text())
    assert mcp['mcpServers']['hermes'] == places.tools_server('claude-code')
    harnesses.setup(places, 'agy')
    mcp = json.loads((harnesses.agy_installed(places) / 'mcp_config.json').read_text())
    assert mcp['mcpServers']['hermes']['args'] == [str(places.spec('antigravity'))]


def test_a_file_an_earlier_setup_did_not_touch_gets_its_own_backup(places):
    places.codex.mkdir(parents=True)
    original = 'model = "gpt-6.1-sol"\n'
    (places.codex / 'config.toml').write_text(original)
    harnesses.setup(places, 'codex')
    state = harnesses.load_state(places.home)
    del state['codex-cli']['files'][str(places.codex / 'config.toml')]  # as a 0.2.0 setup recorded it
    (places.codex / 'config.toml').write_text(original)
    harnesses._save_state(places.home, state)
    harnesses.setup(places, 'codex')
    entry = harnesses.load_state(places.home)['codex-cli']['files'][str(places.codex / 'config.toml')]
    assert entry['folder'] != harnesses.load_state(places.home)['codex-cli']['backup']
    harnesses.undo(places, 'codex')
    assert (places.codex / 'config.toml').read_text() == original


def test_hermes_hub_use_sets_the_choice_in_the_setting_and_for_the_hooks(places, capsys):
    store = {}
    ctx = SimpleNamespace(get_config=lambda key, default=None: store.get(key, default), set_config=store.__setitem__)
    code, text = cli.set_use(places, ctx, 'claude', 'always')
    assert code == 0 and store == {'use_claude_code': 'always'} and use.read(places.home) == {'claude-code': 'always'}
    assert 'Not set up yet' in text
    harnesses.setup(places, 'claude-code')
    code, text = cli.set_use(places, ctx, 'claude-code', 'OFF')
    assert code == 0 and store['use_claude_code'] == 'off' and 'Not set up' not in text and 'Off' in text
    state = harnesses.load_state(places.home)
    state['claude-code']['hooks'] = 1  # hooks from 0.6.0 or earlier
    harnesses._save_state(places.home, state)
    assert 'once more' in cli.set_use(places, ctx, 'claude-code', 'ask')[1]
    assert 'Claude Code (claude-code): When I ask' in cli.use_text(places) and 'set up again' in cli.use_text(places)
    assert cli.set_use(places, ctx, 'claude-code', 'sometimes')[0] == 2 and cli.set_use(places, ctx, 'zed', 'off')[0] == 2
    assert cli.run(SimpleNamespace(action='use', harness=None), places, ctx) == 0
    assert 'Codex CLI (codex-cli): not set up' in capsys.readouterr().out
    assert cli.run(SimpleNamespace(action='setup', harness='claude', mode='always', dry_run=False, undo=False),
                   places, ctx) == 0
    assert store['use_claude_code'] == 'always' and use.read(places.home)['claude-code'] == 'always'
