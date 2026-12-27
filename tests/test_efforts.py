"""0.14.2: the efforts each harness itself offers, every one of them, and a menu entry for a level Hermes has no name
for (the user, Dec 14: Codex's 'persistent', above max and ultra)."""
import json
import stat

from conftest import BIN
from hermes_hub_plugin.hub import models
from hermes_hub_plugin.hub import runners as harness_runners
from hermes_hub_plugin.hub.runners import antigravity, claude, codex, dsh, ordered

from test_steps import SYSTEM, TOOLS, record, text

HERMES = {'none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max', 'ultra'}
PINNED = 'GPT-6.3-Astra-Persistent-in-Codex-CLI'


def test_a_level_the_hub_does_not_know_is_kept_where_the_harness_puts_it():
    assert ordered(['low', 'medium', 'high', 'xhigh', 'max', 'ultra', 'persistent'])[-2:] == ['ultra', 'persistent']
    assert ordered(['low', 'turbo', 'high']) == ['low', 'turbo', 'high'], 'an ordered list keeps its own order'
    assert ordered(['high', 'persistent', 'low', 'HIGH', '']) == ['low', 'high', 'persistent']


def test_codex_lists_every_level_of_its_model_cache_and_one_entry_per_level_hermes_cannot_name(tmp_path, monkeypatch):
    levels = ['low', 'medium', 'high', 'xhigh', 'max', 'ultra', 'persistent']
    (tmp_path / 'models_cache.json').write_text(json.dumps({'models': [
        {'slug': 'gpt-6.3-astra', 'visibility': 'list', 'default_reasoning_level': 'medium',
         'supported_reasoning_levels': [{'effort': e} for e in levels]},
        {'slug': 'gpt-6-luna', 'visibility': 'list', 'supported_reasoning_levels': [{'effort': 'low'}]}]}))
    monkeypatch.setattr(codex, 'user_home', lambda: tmp_path)
    runner = harness_runners.runner('codex-cli')
    item = runner.models()[0]
    assert item['efforts'] == levels
    row = models.row_of(runner, item)
    extra = models.pinned(runner, item, row, HERMES)
    assert [e['id'] for e in extra] == [PINNED] and extra[0]['fixed_effort'] == 'persistent'
    assert extra[0]['efforts'] == [] and extra[0]['model'] == 'gpt-6.3-astra'
    assert extra[0]['label'] == 'GPT 6.3 Astra (Persistent) in Codex CLI'
    assert models.pinned(runner, item, row, HERMES | {'persistent'}) == [], 'gone once Hermes learns the name'
    assert models.pinned(runner, runner.models()[1], models.row_of(runner, runner.models()[1]), HERMES) == []
    assert models.pick_effort('medium', extra[0]) == 'persistent' and models.pick_effort(None, extra[0]) == 'persistent'
    assert models.pick_effort('ultra', row) == 'ultra' and models.pick_effort('persistent', row) == 'persistent'


def test_hermes_names_its_own_levels():
    assert {'low', 'max', 'none'} <= models.hermes_levels()


def test_antigravity_takes_a_new_effort_suffix_only_beside_known_ones():
    found = antigravity.levels([
        ('gemini-4-neon-high', 'Gemini 4 Neon (High)'), ('gemini-4-neon-persistent', 'Gemini 4 Neon (Persistent)'),
        ('gemini-pro-orchestrator-neon', 'Orchestrator (Neon)'), ('gemini-pro-orchestrator', 'Orchestrator (Carbon)')])
    assert found == [('gemini-4-neon', 'high', 'Gemini 4 Neon'), ('gemini-4-neon', 'persistent', 'Gemini 4 Neon'),
                     ('gemini-pro-orchestrator-neon', None, 'Orchestrator (Neon)'),
                     ('gemini-pro-orchestrator', None, 'Orchestrator (Carbon)')]


def test_deepseek_harness_reads_its_efforts_from_its_own_schema(tmp_path, monkeypatch):
    schema = {'properties': {'llm': {'properties': {'reasoningEffort': {'anyOf': [
        {'const': 'off'}, {'const': 'low'}, {'const': 'high'}, {'const': 'max'}, {'const': 'persistent'}]}}},
        'other': {'const': 'not-an-effort'}}}
    fake = tmp_path / 'dsh'
    fake.write_text(f"#!/bin/sh\ncat <<'EOF'\n{json.dumps(schema)}\nEOF\n")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(harness_runners, '_CACHE', {})
    assert dsh.own_efforts(str(fake)) == ['low', 'high', 'max', 'persistent']
    monkeypatch.setattr(harness_runners, '_CACHE', {})
    assert dsh.own_efforts(None) == list(dsh.EFFORTS) and dsh.own_efforts(str(tmp_path / 'none')) == list(dsh.EFFORTS)


def test_claude_code_offers_its_own_levels_and_hermes_only_takes_away_what_a_model_lacks(monkeypatch):
    monkeypatch.setattr(claude, 'help_efforts', lambda: ['low', 'medium', 'high', 'xhigh', 'max', 'ultra'])
    monkeypatch.setattr(claude, 'hermes_claude_models', lambda: [
        ('claude-opus-5-5', ['low', 'medium', 'high', 'xhigh', 'max']), ('claude-opus-4-6', ['low', 'medium', 'high', 'max'])])
    found = {row['model']: row['efforts'] for row in harness_runners.runner('claude-code').models()}
    assert found['claude-opus-5-5'] == ['low', 'medium', 'high', 'xhigh', 'max', 'ultra']
    assert found['claude-opus-4-6'] == ['low', 'medium', 'high', 'max', 'ultra']


def test_a_routed_step_on_a_fixed_level_entry_runs_at_that_level(home, tmp_path, monkeypatch):
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(tmp_path / 'claude'))
    monkeypatch.setattr(models, 'STEP_EVIDENCE_SECONDS', 1)
    (home / models.CATALOG).parent.mkdir(parents=True, exist_ok=True)
    (home / models.CATALOG).write_text(json.dumps({'routes': [{
        'id': 'Opus-5.5-(Persistent)-in-Claude-Code', 'label': 'Opus 5.5 (Persistent) in Claude Code',
        'harness': 'claude-code', 'model': 'claude-opus-5-5', 'efforts': [], 'fixed_effort': 'persistent'}]}))
    engine = models.Engine(home, binary=str(BIN / 'claude-model'), setting=lambda key: 'allow')
    folder = tmp_path / 'steps' / 'deep'
    folder.mkdir(parents=True)
    step = {'task': 't_1', 'tools': ['read_file'], 'folders': [str(folder)], 'effort': None}
    pieces = list(engine.turn(model='Opus-5.5-(Persistent)-in-Claude-Code', tools=TOOLS, effort=None,
                              messages=[SYSTEM, {'role': 'user', 'content': 'think it through'}],
                              info={'session_id': 'worker-1', 'folder': '/elsewhere', 'step': step}))
    assert text(pieces).startswith('Reply to: ')
    found = record(engine)
    assert (found['state'], found['problem'], found['effort']) == ('ended', None, 'persistent')
    run = json.loads((folder / '.fake-claude.jsonl').read_text().splitlines()[-1])
    assert 'CLAUDE_CODE_EFFORT_LEVEL' in run['env'], 'the harness was given an effort'


def test_old_persistent_id_still_runs_at_its_level_after_a_catalog_refresh(home):
    import pytest
    row = models.row_of(harness_runners.runner('codex-cli'), {'model': 'gpt-6.3-astra', 'efforts': ['max', 'persistent']})
    path = home / models.CATALOG
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({'routes': [row]}))
    for name in (PINNED, 'GPT 6.3 Astra (Persistent) in Codex CLI'):
        found, effort = models.resolve(home, name, 'medium')
        assert (found['model'], found['fixed_effort'], effort) == ('gpt-6.3-astra', 'persistent', 'persistent')
    row['efforts'].remove('persistent')
    path.write_text(json.dumps({'routes': [row]}))
    with pytest.raises(ValueError, match='no longer lists'):
        models.resolve(home, PINNED)


def test_codex_levels_in_hermes_picker_and_transport(home, monkeypatch):
    import pytest
    from test_models import provider_plugin
    monkeypatch.setenv('HERMES_HOME', str(home))
    plugin = provider_plugin()
    policy = pytest.importorskip('hermes_cli.reasoning_persistent')
    from agent import reasoning_effort
    from agent.transports.chat_completions import ChatCompletionsTransport
    from hermes_cli.inventory import _apply_capabilities
    from hermes_cli.main_provider_setup import _main_model_reasoning_efforts
    from test_runners import FAKE, log

    runner = harness_runners.runner('codex-cli')
    levels = ['low', 'medium', 'high', 'xhigh', 'max', 'ultra', 'persistent']
    item = {'model': 'gpt-6.3-astra', 'efforts': levels}
    row = models.row_of(runner, item)
    other = models.row_of(runner, {'model': 'gpt-6.2-sol', 'efforts': levels[:-1]})
    path = home / models.CATALOG
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({'routes': [row, other, *models.pinned(runner, item, row, HERMES)]}))
    profile = plugin.get_provider_profile(plugin.NAME)
    model = row['id']
    assert profile.fetch_models() == [model, other['id']]
    assert [m['id'] for m in profile.discover_models()] == profile.fetch_models()
    assert _main_model_reasoning_efforts(model, plugin.NAME) == levels
    rows = [dict(slug=plugin.NAME, models=profile.fetch_models())]
    _apply_capabilities(rows, metadata_config={})
    caps = rows[0]['capabilities']
    assert caps[model]['reasoning_efforts'] == levels and caps[model]['persistent_reasoning']
    assert caps[other['id']]['reasoning_efforts'] == levels[:-1] and not caps[other['id']].get('persistent_reasoning')
    assert policy.persistent_rejection('persistent', plugin.NAME, other['id'])
    assert policy.persistent_rejection('persistent', 'custom', model, 'https://example.invalid')
    assert reasoning_effort.route_effort('ultra', 'custom', model, 'chat_completions', 'https://example.invalid') == 'max'
    assert reasoning_effort.offered_effort_levels(plugin.NAME, model) == ('none', *levels)
    # Repeat discovery without stacking wrappers. Use the real Hermes transport and a recording Codex executable.
    wrapped = reasoning_effort.explicit_route_efforts
    plugin.effort_compat.install(plugin._codex_levels)
    assert reasoning_effort.explicit_route_efforts is wrapped
    monkeypatch.setenv('CODEX_HOME', str(home / 'test-codex'))
    engine = models.Engine(home, binaries={'codex-cli': FAKE}, setting=lambda key: 'allow')
    monkeypatch.setattr(profile, 'turn_handler', engine.turn)
    client = profile.create_client()
    messages = [SYSTEM]
    for level in ['ultra', 'persistent', 'max']:
        assert not policy.persistent_rejection(level, plugin.NAME, model, profile.base_url, 'chat_completions')
        assert reasoning_effort.session_effort_wire(level, plugin.NAME, model, 'chat_completions', profile.base_url) == level
        messages.append({'role': 'user', 'content': 'check ' + level})
        request = ChatCompletionsTransport().build_kwargs(
            model, messages, provider_profile=profile, base_url=profile.base_url, reasoning_config={'effort': level})
        assert request['reasoning_effort'] == level
        reply = client.chat.completions.create(**request, metadata={'hermes_hub': {'session_id': 'local-chat-9'}})
        messages.append({'role': 'assistant', 'content': reply.choices[0].message.content})
        args = log(engine)[-1]['args']
        assert args[args.index('-m') + 1] == 'gpt-6.3-astra'
        assert f'model_reasoning_effort="{level}"' in args
        assert ('resume' in args) == (level != 'ultra')


def test_effort_fallbacks_survive_a_partial_hermes_upgrade(home, monkeypatch):
    import pytest
    from test_models import provider_plugin
    monkeypatch.setenv('HERMES_HOME', str(home))
    plugin = provider_plugin()
    policy = pytest.importorskip('hermes_cli.reasoning_persistent')
    import hermes_cli
    from agent import codex_service_tiers, reasoning_effort

    monkeypatch.setattr(hermes_cli, '__version__', '99.0.0', raising=False)
    profile = plugin.get_provider_profile(plugin.NAME)
    profile.refresh_efforts([{'id': 'astra', 'harness': 'codex-cli', 'efforts': ['ultra', 'persistent']}])

    # A deleted helper and a new keyword on another helper must not disable the remaining fallbacks.
    monkeypatch.delattr(codex_service_tiers, 'persistent_offered')
    monkeypatch.setattr(policy, 'persistent_available', lambda provider, model, *, new_option: new_option)
    monkeypatch.setattr(reasoning_effort, 'explicit_route_efforts',
                        lambda provider, model, *, declared=(): declared)
    plugin.effort_compat.install(plugin._codex_levels)
    assert policy.persistent_available(plugin.NAME, 'astra', new_option=False)
    assert not policy.persistent_available('elsewhere', 'astra', new_option=False)
    assert policy.persistent_available('elsewhere', 'astra', new_option=True)
    assert reasoning_effort.explicit_route_efforts(plugin.NAME, 'astra') == ('ultra', 'persistent')
    assert reasoning_effort.explicit_route_efforts(plugin.NAME, 'astra', declared=('high',)) == ('high',)
    # A changed contract or a broken Hub lookup must leave Hermes's own answer alone.
    def renamed(route, model):
        return False

    assert plugin.effort_compat._fallback(renamed, plugin._codex_levels, persistent=True) is renamed
    monkeypatch.setattr(profile, 'supported_reasoning_efforts', lambda model: 1 / 0)
    assert not policy.persistent_available(plugin.NAME, 'astra', new_option=False)
    assert reasoning_effort.explicit_route_efforts(plugin.NAME, 'astra') == ()


def test_profile_effort_lookup_uses_only_the_last_catalog_snapshot(home, monkeypatch):
    from test_models import provider_plugin
    monkeypatch.setenv('HERMES_HOME', str(home))
    plugin = provider_plugin()
    profile = plugin.get_provider_profile(plugin.NAME)
    row = {'id': 'astra', 'harness': 'codex-cli', 'efforts': ['ultra', 'persistent']}
    profile.refresh_efforts([row, dict(row, id='empty', efforts=[])])
    monkeypatch.setattr(profile, '_routes', lambda: (_ for _ in ()).throw(AssertionError('unexpected catalog read')))
    assert profile.supported_reasoning_efforts('ASTRA') == ('ultra', 'persistent')
    assert profile.supported_reasoning_efforts('empty') == ()
    assert profile.supported_reasoning_efforts('unknown') is None
    engine = models.Engine(home)
    engine.catalog_listener = profile.refresh_efforts
    monkeypatch.setattr(models, 'write_catalog', lambda *_: {'routes': [dict(row, efforts=['ultra'])]})
    engine.refresh_catalog()
    assert profile.supported_reasoning_efforts('astra') == ('ultra',)
    assert profile.supported_reasoning_efforts('empty') is None


def test_registration_without_a_model_provider_does_not_launch_a_catalog_worker(monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(models, 'CTX', None)
    monkeypatch.setattr(models, 'attach', lambda: False)
    monkeypatch.setattr(models, 'engine', lambda: (_ for _ in ()).throw(AssertionError('no provider to serve')))
    models.register(SimpleNamespace())
