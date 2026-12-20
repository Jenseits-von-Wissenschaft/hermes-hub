"""Codex CLI as a chat's model (``codex exec --json``; flags checked on 0.171.0, events from agent-routing's adapter).

- One ``exec`` per turn, the message on stdin (``-``); ``exec resume <thread>`` continues the chat's thread.
- Each chat has a Codex home of its own (``CODEX_HOME``), where its threads live: the user's sign-in (``auth.json``)
  linked there, never copied or read; the user's own ``config.toml`` is not loaded (``--ignore-user-config``), so
  everything else is on the command line.
- Hermes's system prompt is Codex's ``developer_instructions`` on every call.
- Hermes tools: the MCP server ``hermes`` (``-c mcp_servers.hermes.*``), its calls approved in advance; Hermes
  decides each one.
- The guard: Codex's PreToolUse hook (``-c hooks.PreToolUse=…``). Where the user refuses writing outside the chat's
  folders, Codex's own sandbox (workspace-write, network on) keeps every write there too; else it runs unsandboxed,
  as Hermes's own terminal does, with the guard asking.
- Models: the ones Codex lists in its model cache (``visibility: list``), with their reasoning levels.
"""
import base64
import json
import os
import re
import shlex
from pathlib import Path

from . import Launch, Runner, detail, harness_env, ordered, pretty, read_json
from ..harness_kit import places

COMPACT_WINDOW = 200_000
TOOL_ITEMS = ('command_execution', 'file_change', 'mcp_tool_call', 'web_search')
RETRYING = re.compile(r'Reconnecting\.\.\. *\d+/\d+')  # a notice: Codex CLI goes on, not an end


def user_home():
    return Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex')


def toml(value):
    return json.dumps(value, ensure_ascii=False)  # a JSON string, number, boolean or list is a TOML value too


def link_sign_in(home):
    home = Path(home)
    home.mkdir(parents=True, exist_ok=True)
    link = home / 'auth.json'
    if (user_home() / 'auth.json').exists() and not link.is_symlink():
        link.unlink(missing_ok=True)
        link.symlink_to(user_home() / 'auth.json')


def thread_file(home, thread):
    if not re.fullmatch(r'[0-9A-Za-z-]{8,64}', str(thread or '')):
        return None
    sessions = Path(home) / 'sessions'
    return next(iter(sessions.rglob(f'*{thread}*.jsonl')), None) if sessions.is_dir() else None


class Stream:
    """Events from ``codex exec --json``."""

    def __init__(self, home=None):
        self.texts, self.shown, self.thought = {}, False, False
        self.usage, self.home, self.thread, self.calls = {}, home, None, 1
        self.retrying = ''

    def _context(self, total_input, cached):
        """The context of the turn's last model call: ``turn.completed`` counts every call of the turn, and Hermes
        reads the prompt size as the chat's (Dec 9: 4.3 million "tokens" made it compact on every turn)."""
        path = thread_file(self.home, self.thread) if self.home and self.thread else None
        try:
            last = None
            for line in open(path) if path else ():
                if '"token_count"' in line:
                    payload = (json.loads(line).get('payload') or {})
                    info = payload.get('info') if isinstance(payload.get('info'), dict) else None
                    if info and isinstance(info.get('last_token_usage'), dict):
                        last = info['last_token_usage']
            if last:
                return int(last.get('input_tokens') or 0), int(last.get('cached_input_tokens') or 0)
        except (OSError, ValueError):
            pass
        return total_input // self.calls, cached // self.calls  # never more than the last call's

    def _text(self, item_id, text):
        before = self.texts.get(item_id)
        self.texts[item_id] = text
        if before is None:
            piece = ('\n\n' if self.shown else '') + text
        elif text.startswith(before):
            piece = text[len(before):]
        else:
            return []
        self.shown = True
        return [('text', piece)] if piece else []

    def feed(self, line):
        try:
            event = json.loads(line)
        except ValueError:
            return []
        if not isinstance(event, dict):
            return []
        kind = event.get('type') or ''
        item = event.get('item') if isinstance(event.get('item'), dict) else {}
        if kind == 'thread.started' and event.get('thread_id'):
            self.thread = str(event['thread_id'])
            return [('session', self.thread)]
        if item.get('type') == 'agent_message' and kind in ('item.updated', 'item.completed') and item.get('text'):
            return self._text(item.get('id'), str(item['text']))
        if item.get('type') == 'reasoning' and kind == 'item.completed' and str(item.get('text') or '').strip():
            return [('thinking', str(item['text']).strip() + '\n')]
        if kind == 'item.started' and item.get('type') in TOOL_ITEMS:
            self.calls += 1  # a tool call ends one model call; the next starts after it
            kind_ = item['type']
            if kind_ == 'mcp_tool_call':
                if item.get('server') == 'hermes':
                    return []  # a Hermes tool: it shows as this model's tool call
                return [('thinking', f"→ {item.get('server')}.{item.get('tool')}\n")]
            if kind_ == 'file_change':
                paths = [c.get('path') for c in item.get('changes') or [] if isinstance(c, dict) and c.get('path')]
                return [('thinking', f"→ edit: {', '.join(paths)[:200]}\n")]
            if kind_ == 'web_search':
                return [('thinking', f"→ web search{detail({'query': item.get('query')})}\n")]
            return [('thinking', f"→ shell{detail(item)}\n")]
        if kind == 'turn.completed':
            usage = event.get('usage') if isinstance(event.get('usage'), dict) else {}
            total, cached = self._context(int(usage.get('input_tokens') or 0), int(usage.get('cached_input_tokens') or 0))
            return [('result', {'ok': True, 'text': '', 'usage': {
                'input_tokens': max(0, total - cached),
                'cache_read_input_tokens': cached, 'output_tokens': int(usage.get('output_tokens') or 0)}})]
        if kind == 'error' and RETRYING.match(str(event.get('message') or '')):
            # Codex CLI tries again (then over HTTPS instead of a WebSocket) and may still answer (Dec 21: the turn
            # ended on "Reconnecting... 2/5" and the answer that came after it was lost)
            self.retrying = str(event['message'])
            return [('thinking', f"↻ {' '.join(self.retrying.split())[:220]}\n")]
        if kind in ('turn.failed', 'error'):
            error = event.get('error') if isinstance(event.get('error'), dict) else {}
            return [('result', {'ok': False, 'text': str(error.get('message') or event.get('message') or self.retrying
                                                         or kind), 'usage': {}})]
        return []

    def end(self, code):
        return None


class Codex(Runner):
    harness, title, binary = 'codex-cli', 'Codex CLI', 'codex'
    system_each_turn = True
    images = True
    shell_always = True
    tool_hint = "Hermes's tools are on your MCP server `hermes`."

    def models(self):
        data = read_json(user_home() / 'models_cache.json', {}) or {}
        out = []
        for item in data.get('models') or []:
            slug = item.get('slug') or item.get('id')
            if not slug or item.get('visibility') not in (None, 'list'):
                continue
            levels = ordered((level.get('effort') if isinstance(level, dict) else level)
                             for level in item.get('supported_reasoning_levels') or [])
            out.append({'model': slug, 'label': pretty(slug), 'efforts': levels,
                        'default_effort': item.get('default_reasoning_level')})
        return out

    def find(self, name):
        data = read_json(user_home() / 'models_cache.json', {}) or {}
        wanted = re.sub(r'[\s_-]+', '-', name.strip().lower())
        for item in data.get('models') or []:
            slug = str(item.get('slug') or '')
            if wanted in (slug.lower(), re.sub(r'[\s_-]+', '-', pretty(slug).lower()),
                          re.sub(r'[\s_-]+', '-', str(item.get('display_name') or '').lower())):
                levels = ordered((level.get('effort') if isinstance(level, dict) else level)
                                 for level in item.get('supported_reasoning_levels') or [])
                return {'model': slug, 'label': pretty(slug), 'efforts': levels,
                        'default_effort': item.get('default_reasoning_level')}
        return None

    def parser(self, run=None):
        return Stream(run.chat_home if run is not None else None)

    def has_session(self, record):
        return thread_file(record.get('chat_home'), record.get('session')) is not None

    def adopt(self, session, folder, last_run, chat_home):
        """Routing's orchestrator kept its thread in its last run's Codex home: it comes into the chat's."""
        source = Path(str(last_run or '')) / 'codex-home'
        if not last_run or not source.is_dir() or thread_file(source, session) is None:
            return False
        import shutil
        shutil.copytree(source, chat_home, symlinks=True, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns('auth.json', 'skills'))
        return thread_file(chat_home, session) is not None

    def _images(self, run):
        files = []
        for index, block in enumerate(run.blocks or []):
            source = block.get('source') if block.get('type') == 'image' else None
            if isinstance(source, dict) and source.get('type') == 'base64':
                ext = (source.get('media_type') or 'image/png').split('/')[-1].replace('jpeg', 'jpg')
                path = Path(run.run_dir) / f'image-{index}.{ext}'
                path.write_bytes(base64.b64decode(source.get('data') or ''))
                files.append(str(path))
        return files

    def launch(self, run):
        binary = self.binary_of(run)
        home = Path(run.chat_home)
        link_sign_in(home)
        env = harness_env(dict(run.env, CODEX_HOME=str(home)))
        flags = ['--json', '--skip-git-repo-check', '--ignore-user-config', '-m', run.model,
                 '-c', 'approval_policy="never"']
        if run.effort:
            flags += ['-c', f'model_reasoning_effort={toml(run.effort)}']
        if run.system:
            flags += ['-c', f'developer_instructions={toml(run.system)}']
        if run.side:
            flags += ['--ephemeral', '-c', 'sandbox_mode="read-only"', '-c', 'agents.enabled=false']
            return Launch([binary, 'exec'] + flags + ['-'], env, run.folder, stdin=run.text)
        command = ' '.join(shlex.quote(str(part)) for part in run.hook)
        flags += ['--dangerously-bypass-hook-trust', '-c',
                  f"hooks.PreToolUse=[{{matcher={toml('*')}, hooks=[{{type={toml('command')}, "
                  f"command={toml(command)}, timeout={int(run.hook_seconds)}}}]}}]",
                  '-c', f"agents.enabled={toml(not run.step or run.step['subagents'])}", '-c', f'model_auto_compact_token_limit={COMPACT_WINDOW}']
        if run.step and run.step['subagents']:
            flags += ['-c', f'agents.default_subagent_model={toml(run.model)}']
        if run.modes.get('outside') == 'refuse':
            flags += ['-c', 'sandbox_mode="workspace-write"', '-c', 'sandbox_workspace_write.network_access=true',
                      '-c', f'sandbox_workspace_write.writable_roots={toml(list(run.folders))}']
        else:
            flags += ['-c', 'sandbox_mode="danger-full-access"']
        if run.mcp:
            for name, value in places.codex_server(run.mcp).items():
                flags += ['-c', f'mcp_servers.hermes.{name}={toml(value)}']
        for image in self._images(run):
            flags.append(f'--image={image}')  # one value each: -i takes several and would swallow '-'
        if run.resume:
            argv = [binary, 'exec', 'resume'] + flags + [run.session, '-']
        else:
            argv = [binary, 'exec'] + flags + ['-']
        return Launch(argv, env, run.folder, stdin=run.text)

    def forget(self, record):
        """The chat's Codex home goes with the chat (the engine removes it); nothing of it is in the user's."""


RUNNER = Codex()
