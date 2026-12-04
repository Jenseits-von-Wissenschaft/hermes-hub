"""hermes-priors: what each harness's session-start hook prints, and that it never holds up or fails a session."""
import io
import json
import os
import subprocess

from conftest import PLUGIN, make_home
from hermes_hub_plugin.hub import priors_cli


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
    assert priors_cli.main(['--harness', 'claude-code', '--home', str(home)], stdin=io.StringIO('not json'),
                           stdout=out) == 0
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
    done = subprocess.run([str(PLUGIN / 'bin' / 'hermes-priors'), '--harness', 'antigravity', '--home', str(home)],
                          input='{"cwd": "/"}', capture_output=True, text=True, env=environ, timeout=30)
    assert done.returncode == 0
    assert 'Prefer short answers' in json.loads(done.stdout)['injectSteps'][0]['systemMessage']['systemMessage']
    broken = subprocess.run([str(PLUGIN / 'bin' / 'hermes-priors'), '--harness', 'nope'], input='{}',
                            capture_output=True, text=True, env=environ, timeout=30)
    assert broken.returncode == 0 and broken.stdout == ''
