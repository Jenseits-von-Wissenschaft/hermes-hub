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
