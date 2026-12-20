"""Claude Code as a chat's model (``claude -p``, stream-json in and out, partial messages; probed on 2.1.332).

- One process per turn, the user's message on stdin; its input closes after the result, so it exits.
- Hermes's system prompt goes to ``--append-system-prompt`` on every call (Claude Code caches it).
- Sessions live in the user's own store (``~/.claude/projects/<folder>/<id>.jsonl``): ``--session-id`` starts one
  with the id the hub picks, ``--resume`` continues it in the same folder.
- Hermes tools: ``--mcp-config`` with the run's ``hermes`` server only (``--strict-mcp-config``).
- The guard: a PreToolUse hook in the run's ``--settings``; the project's own settings still load.
- Models: the Claude models Hermes lists for Anthropic (the user's plan), with the efforts Claude Code's help names.
"""
import json
import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path

from . import Launch, Runner, cached, detail, harness_env, ordered, pretty, which

ALLOWED = ('Read', 'Glob', 'Grep', 'TodoWrite', 'Write', 'Edit', 'MultiEdit', 'NotebookEdit', 'Bash', 'WebSearch',
           'WebFetch', 'Agent', 'Skill', 'mcp__hermes')
HERMES_PREFIX = 'mcp__hermes__'
DEFAULT_MODELS = ('claude-opus-5-5', 'claude-sonnet-5-5', 'claude-haiku-5-5', 'claude-fable-5-2')
EFFORTS = ('low', 'medium', 'high', 'xhigh', 'max')
COMPACT_WINDOW = 200_000  # tokens of history kept before Claude Code summarises it (agent-routing 1.34.0)
TOOL_SECONDS = 900


def projects():
    root = os.environ.get('CLAUDE_CONFIG_DIR')
    return Path(root) / 'projects' if root else Path.home() / '.claude' / 'projects'


def project_keys(folder):
    return {re.sub(r'[^A-Za-z0-9]', '-', str(p)) for p in (Path(folder).absolute(), Path(folder).resolve())}


def session_exists(session, folder):
    """Whether Claude Code has this session for this working folder (it keeps sessions per folder)."""
    if not re.fullmatch(r'[0-9A-Za-z-]{1,64}', str(session or '')) or not folder:
        return False
    return any((projects() / key / f'{session}.jsonl').is_file() for key in project_keys(folder))


def message(blocks):
    return json.dumps({'type': 'user', 'message': {'role': 'user', 'content': blocks}, 'parent_tool_use_id': None,
                       'session_id': ''}) + '\n'


def help_efforts():
    def compute():
        binary = which('claude')
        if not binary:
            return None
        try:
            text = subprocess.run([binary, '--help'], capture_output=True, text=True, timeout=30).stdout
        except (OSError, subprocess.SubprocessError):
            return None
        found = re.search(r'--effort\s+<level>.*?\(([a-z, ]+)\)', text, re.S)
        return ordered(level.strip() for level in found.group(1).split(',')) if found else None
    return cached('claude-efforts', 3600, compute) or list(EFFORTS)


FAMILIES = ('fable', 'opus', 'sonnet', 'haiku')
HERMES_LEVELS = ('low', 'medium', 'high', 'xhigh', 'max')  # the levels Hermes's table gives Claude models


def family_order(row):
    """Fable, Opus, Sonnet, Haiku, each newest first."""
    words = row['label'].lower().split()
    family = FAMILIES.index(words[0]) if words and words[0] in FAMILIES else len(FAMILIES)
    try:
        version = tuple(int(n) for n in (words[1] if len(words) > 1 else '0').split('.'))
    except ValueError:
        version = (0,)
    return family, tuple(-n for n in version) + (0,) * (3 - len(version))


def hermes_claude_models():
    """The Claude models Hermes lists for Anthropic, with the efforts each takes there; None outside Hermes."""
    try:
        from hermes_cli.models import curated_models_for_provider
        models = [m for m, _ in curated_models_for_provider('anthropic')]
    except Exception:
        return None
    try:
        from agent.anthropic_adapter import _supports_xhigh_effort
    except Exception:
        _supports_xhigh_effort = None
    out = []
    for model in models:
        levels = [level for level in HERMES_LEVELS if level != 'xhigh']
        if _supports_xhigh_effort is None or _supports_xhigh_effort(model):
            levels.insert(3, 'xhigh')
        out.append((model, levels))
    return out


CONTEXT_KEYS = ('input_tokens', 'cache_creation_input_tokens', 'cache_read_input_tokens')
# Claude Code that cannot load the organisation's settings refuses to start. On Dec 21 a Claude Code started in a
# terminal loaded them (and renewed the sign-in), and the hub's runs worked again.
STARTUP_HINTS = {'org_config_required_unavailable': (
    'Hermes hub: if your network is fine, run `claude` once in a terminal; when it starts there, it has loaded '
    'the settings, and the next message here works again.')}


def failure_reason(event):
    """Why a failed result ended the turn: Claude Code puts a start-up failure in ``errors`` and gives no
    ``result`` (Dec 21: the chat read "stopped with an error:" and nothing more)."""
    errors = event.get('errors') if isinstance(event.get('errors'), list) else []
    text = ' '.join(str(e).strip() for e in errors if str(e).strip())
    reason = str(event.get('startup_failure_reason') or '')
    if not text:
        text = reason.replace('_', ' ') if reason else ''
    hint = STARTUP_HINTS.get(reason)
    return f'{text}\n\n{hint}' if text and hint else text


class Stream:
    """Events from Claude Code's stream-json with partial messages. The main agent's words stream as they come;
    subagents' messages and every tool the harness runs itself are thinking; its calls of Hermes tools come back
    through the bridge instead."""

    def __init__(self):
        self.current, self.streamed, self.fresh, self.shown, self.thought = None, set(), False, False, False
        self.seen = set()  # the models that answered, each told once
        self.context = None  # the last top-level model call's usage: the context Claude Code works in now

    def _text(self, piece):
        out = []
        if self.fresh and self.shown:
            out.append(('text', '\n\n'))
        self.fresh, self.shown = False, True
        out.append(('text', piece))
        return out

    def _models(self, names):
        fresh = [n for n in names if n and n not in self.seen and n != '<synthetic>']
        self.seen.update(fresh)
        return [('model', str(n)) for n in fresh]

    def feed(self, line):
        try:
            event = json.loads(line)
        except ValueError:
            return []
        if not isinstance(event, dict):
            return []
        named = []
        if event.get('type') == 'assistant' and isinstance(event.get('message'), dict):
            named = self._models([event['message'].get('model')])
        elif event.get('type') == 'result' and isinstance(event.get('modelUsage'), dict):
            named = self._models(list(event['modelUsage']))
        return named + self._feed(event)

    def _feed(self, event):
        kind = event.get('type')
        if kind == 'system' and event.get('subtype') == 'init' and event.get('session_id'):
            return [('session', str(event['session_id']))]
        sub = event.get('parent_tool_use_id')
        if kind == 'assistant' and not sub:
            used = (event.get('message') or {}).get('usage')
            if isinstance(used, dict) and any(used.get(k) for k in CONTEXT_KEYS):
                self.context = used
        if kind == 'stream_event' and not sub:
            inner = event.get('event') if isinstance(event.get('event'), dict) else {}
            if inner.get('type') == 'message_start':
                self.current = (inner.get('message') or {}).get('id')
                self.fresh = True
                return []
            if inner.get('type') == 'content_block_start' and (inner.get('content_block') or {}).get('type') == \
                    'thinking' and self.thought:
                return [('thinking', '\n\n')]
            if inner.get('type') == 'content_block_delta':
                delta = inner.get('delta') if isinstance(inner.get('delta'), dict) else {}
                if delta.get('type') == 'text_delta' and delta.get('text'):
                    self.streamed.add(self.current)
                    return self._text(delta['text'])
                if delta.get('type') == 'thinking_delta' and delta.get('thinking'):
                    self.streamed.add(self.current)
                    self.thought = True
                    return [('thinking', delta['thinking'])]
            return []
        if kind == 'assistant' and isinstance(event.get('message'), dict):
            body = event['message']
            streamed = body.get('id') in self.streamed and not sub
            if not streamed and not sub:
                self.fresh = True
            out = []
            for block in body.get('content') or []:
                if not isinstance(block, dict):
                    continue
                if block.get('type') == 'text' and str(block.get('text') or '').strip():
                    if sub:
                        out.append(('thinking', f"↳ {' '.join(block['text'].split())[:600]}\n"))
                    elif not streamed:
                        out += self._text(block['text'])
                elif block.get('type') == 'thinking' and str(block.get('thinking') or '').strip() and not streamed:
                    out.append(('thinking', ('↳ ' if sub else '') + block['thinking'].strip() + '\n'))
                elif block.get('type') == 'tool_use':
                    name = str(block.get('name') or '')
                    if not name.startswith(HERMES_PREFIX):
                        out.append(('thinking', f"{'↳ ' if sub else ''}→ {name}{detail(block.get('input'))}\n"))
            return out
        if kind == 'result':
            if event.get('num_turns') == 0 and not event.get('is_error') and not event.get('result'):
                # Claude Code's own turn with no model call, before the message's (a resumed session's background
                # command it stopped): taken for the reply, it ended the chat's turn with nothing (Dec 9).
                return []
            usage = dict(event.get('usage')) if isinstance(event.get('usage'), dict) else {}
            if self.context:  # the result's input counts every call of the turn; Hermes reads it as the chat's size
                usage.update({k: int(self.context.get(k) or 0) for k in CONTEXT_KEYS})
            ok = event.get('subtype') == 'success' and not event.get('is_error')
            text = str(event.get('result') or '')
            if not ok and not text.strip():
                text = failure_reason(event)
            return [('result', {'ok': ok, 'text': text, 'usage': usage})]
        return []


class ClaudeCode(Runner):
    harness, title, binary = 'claude-code', 'Claude Code', 'claude'
    system_each_turn = True
    images = True
    tool_hint = "Hermes's tools are on your `hermes` MCP server (mcp__hermes__<name>)."

    def models(self):
        listed = hermes_claude_models()
        efforts = help_efforts()
        if not listed:
            listed = [(model, list(efforts)) for model in DEFAULT_MODELS]
        rows = {}
        for model, levels in listed:  # one row per name: Hermes lists 'claude-fable-5.1' and 'claude-fable-5-1'
            label = pretty(model)
            if label not in rows or '.' in rows[label]['model']:
                # Claude Code's own levels; of those Hermes's table knows, only the ones it gives this model
                # (Opus 4.6 has no xhigh). A level newer than Hermes's table stays.
                takes = [e for e in efforts if e in levels or e not in HERMES_LEVELS]
                rows[label] = {'model': model, 'label': label, 'default_effort': None, 'efforts': takes or efforts}
        return sorted(rows.values(), key=family_order)

    def new_session(self):
        return str(uuid.uuid4())

    def parser(self, run=None):
        return Stream()

    def has_session(self, record):
        return session_exists((record or {}).get('session'), (record or {}).get('folder'))

    def adopt(self, session, folder, last_run, chat_home):
        return session_exists(session, folder)

    def launch(self, run):
        binary = self.binary_of(run)
        env = harness_env(run.env)
        env['CLAUDE_CODE_DISABLE_AUTO_MEMORY'] = '1'
        if run.effort:
            env['CLAUDE_CODE_EFFORT_LEVEL'] = run.effort
        if run.side:
            argv = [binary, '-p', '--input-format', 'stream-json', '--output-format', 'stream-json', '--verbose',
                    '--model', run.model, '--tools', '', '--no-session-persistence', '--disable-slash-commands',
                    '--strict-mcp-config', '--setting-sources', 'project,local', '--permission-mode', 'dontAsk']
            if run.system:
                argv += ['--system-prompt', run.system]
            if run.effort:
                argv += ['--effort', run.effort]
            return Launch(argv, env, run.folder, stdin=message(run.blocks or [{'type': 'text', 'text': run.text}]))
        settings = {'permissions': {'allow': list(ALLOWED)}}
        if run.step:  # every request on the step's route, subagents' and Claude Code's own small ones too
            env.update({'CLAUDE_CODE_SUBAGENT_MODEL': run.model, 'CLAUDE_CODE_SUBAGENT_MODEL_FORCE': '1',
                        'ANTHROPIC_DEFAULT_HAIKU_MODEL': run.model, 'ANTHROPIC_DEFAULT_SONNET_MODEL': run.model,
                        'ANTHROPIC_DEFAULT_OPUS_MODEL': run.model})
        if run.hook:
            settings['hooks'] = {'PreToolUse': [{'matcher': '*', 'hooks': [
                {'type': 'command', 'command': run.hook[0], 'args': list(run.hook[1:]), 'timeout': run.hook_seconds,
                 'onFailure': 'block'}]}]}
        run_dir = Path(run.run_dir)
        (run_dir / 'claude-settings.json').write_text(json.dumps(settings, indent=2))
        servers = {'hermes': {'type': 'stdio', 'command': run.mcp[0], 'args': list(run.mcp[1:])}} if run.mcp else {}
        (run_dir / 'claude-mcp.json').write_text(json.dumps({'mcpServers': servers}, indent=2))
        argv = [binary, '-p', '--input-format', 'stream-json', '--output-format', 'stream-json', '--verbose',
                '--include-partial-messages', '--model', run.model, '--permission-mode', 'dontAsk',
                '--permission-prompts', 'none', '--allowedTools', ','.join(ALLOWED),
                '--settings', str(run_dir / 'claude-settings.json'), '--setting-sources', 'project,local',
                '--strict-mcp-config', '--mcp-config', str(run_dir / 'claude-mcp.json'),
                '--append-system-prompt', run.system]
        if run.effort:
            argv += ['--effort', run.effort]
        argv += ['--resume', run.session] if run.resume else ['--session-id', run.session]
        env.update({'CLAUDE_CODE_AUTO_COMPACT_WINDOW': str(COMPACT_WINDOW), 'MCP_TIMEOUT': '30000',
                    'MCP_TOOL_TIMEOUT': str(TOOL_SECONDS * 1000)})
        return Launch(argv, env, run.folder, stdin=message(run.blocks or [{'type': 'text', 'text': run.text}]),
                      keep_stdin=True)

    def forget(self, record):
        session, folder = (record or {}).get('session'), (record or {}).get('folder')
        if not re.fullmatch(r'[0-9A-Za-z-]{1,64}', str(session or '')) or not folder:
            return
        for key in project_keys(folder):
            store = projects() / key
            (store / f'{session}.jsonl').unlink(missing_ok=True)
            shutil.rmtree(store / str(session), ignore_errors=True)
            try:
                store.rmdir()  # only when nothing else is left there
            except OSError:
                pass


RUNNER = ClaudeCode()
