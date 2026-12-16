"""DeepSeek Harness as a chat's model, experimental (``dsh --profile headless --json``; events probed on
0.2.2-rc.5, Dec 8; the overlay from agent-routing's adapter).

- One headless run per turn; ``--session-id`` continues the chat's session, kept in the chat's own session folder
  (the run's patch overlay points ``session-persistence-jsonl`` there). DeepSeek Harness also keeps a small session
  cache in ``~/.dsh/storages``, which goes when the chat does.
- The overlay: the model and its reasoning effort, the user's stored sign-in switched back on (never read), no
  session-log upload, no telemetry, Hermes's tools as the MCP server ``hermes``, and the guard through DeepSeek
  Harness's Claude Code hook bridge when the user added it to the headless profile (it fails open, so without the
  bridge the guard cannot stop a call). Its own file sandbox keeps writes to the chat's folder.
- No system prompt flag: Hermes's instructions open the session, and come again when they change.
- Text and thinking come whole per step; the ``final`` event ends the turn.
"""
import json
import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path

from . import Launch, Runner, cached, detail, harness_env, ordered, read_json, which
from ..harness_kit import guard, places

APP_BINARY = Path('/Applications/DeepSeek Harness.app/Contents/Resources/runtime/cli/bin/dsh')
INNER_PROVIDER = 'deepseek-official'
HOOK_PACKAGES = ('dsh-hooks-claude-code', 'dsh-hook-protocol')
KNOWN_MODELS = ('deepseek-flash',)
EFFORTS = ('low', 'high', 'max')  # until its own schema answers (``own_efforts``)


def dsh_home():
    return Path(os.environ.get('DSH_HOME') or Path.home() / '.dsh')


def hooks_installed():
    modules = dsh_home() / 'profiles' / 'headless' / 'node_modules' / '@deepseek-ai'
    return all((modules / name / 'package.json').exists() for name in HOOK_PACKAGES)


def _version(package):
    data = read_json(dsh_home() / 'profiles' / 'headless' / 'node_modules' / '@deepseek-ai' / package / 'package.json')
    return str((data or {}).get('version') or '') or None


def own_efforts(binary):
    """The reasoning efforts DeepSeek Harness takes, from its own config schema (``--dump-config-schema``: the
    ``reasoningEffort`` choices, 'off' left out); EFFORTS when it does not say."""
    def compute():
        if not binary:
            return None
        try:
            text = subprocess.run([binary, '--profile', 'headless', '--dump-config-schema'], capture_output=True,
                                  text=True, timeout=60, env=harness_env()).stdout
            schema = json.loads(text)
        except (OSError, subprocess.SubprocessError, ValueError):
            return None
        found = []

        def walk(node, inside=False):
            if isinstance(node, dict):
                for key, value in node.items():
                    if key == 'const' and inside and isinstance(value, str):
                        found.append(value)
                    walk(value, inside or key == 'reasoningEffort')
            elif isinstance(node, list):
                for value in node:
                    walk(value, inside)
        walk(schema)
        return ordered(level for level in found if level.lower() not in ('off', 'none')) or None
    return cached('dsh-efforts', 3600, compute) or list(EFFORTS)


def own_version(binary):
    """DeepSeek Harness's own version, from its command line."""
    def compute():
        try:
            text = subprocess.run([binary, '--version'], capture_output=True, text=True, timeout=30,
                                  env=harness_env()).stdout
        except (OSError, subprocess.SubprocessError):
            return None
        found = re.search(r'\d+\.\d+\.\d+[0-9A-Za-z.-]*', text)
        return found.group(0) if found else None
    return cached(f'dsh-version:{binary}', 3600, compute)


def bridge_problem(binary):
    """Why the guard cannot run in DeepSeek Harness, or None. It loads a bridge only of its own exact version, and
    starts without one that does not match (Dec 10: 0.2.1-rc.2 under 0.2.2-rc.5, so no call was checked)."""
    have, own = _version(HOOK_PACKAGES[0]) if hooks_installed() else None, own_version(binary) if binary else None
    if have and (own is None or have == own):
        return None
    at = f'@{own}' if own else ''
    return ((f'its Claude Code hook bridge is {have} and DeepSeek Harness {own}, which loads only its own version'
             if have else 'its Claude Code hook bridge is not installed')
            + f'. Add it with: {shlex.quote(str(binary or "dsh"))} plugin --profile headless add @deepseek-ai/dsh-hooks-claude-code{at} '
              f'@deepseek-ai/dsh-hook-protocol{at}')


def session_dir(root, session):
    if not re.fullmatch(r'session-[0-9A-Za-z-]{1,64}', str(session or '')) or not Path(root).is_dir():
        return None
    return next((p for p in Path(root).rglob(str(session)) if p.is_dir() or p.is_file()), None)


# Its tools by what a routed step's grant gives (guard.step_rules): those it was not given are not mounted.
STEP_ROWS = {'shell': ('tool-bash',), 'web_search': ('tool-web',), 'web_read': ('tool-web',),
             'subagents': ('tool-subagent', 'tool-subagent-fork', 'tool-workflow')}


class Stream:
    """``step``: a routed step's rules. The hook bridge fails open, so a call the guard refuses is looked for among
    the calls that ran: one that did ends the step (``violation``)."""

    def __init__(self, step=None):
        self.step, self.refusing = step, {}
        self.shown, self.usage = False, {'input_tokens': 0, 'cache_read_input_tokens': 0,
                                         'cache_creation_input_tokens': 0, 'output_tokens': 0}
        self.failed = None

    def feed(self, line):
        try:
            event = json.loads(line)
        except ValueError:
            return []
        if not isinstance(event, dict):
            return []
        kind = event.get('type')
        if kind == 'session' and event.get('sessionId'):
            return [('session', str(event['sessionId']))]
        if kind == 'thinking' and str(event.get('text') or '').strip():
            return [('thinking', str(event['text']).strip() + '\n')]
        if kind == 'text' and event.get('text'):
            piece = ('\n\n' if self.shown else '') + str(event['text'])
            self.shown = True
            return [('text', piece)]
        if kind == 'tool_result' and self.step:
            reason = self.refusing.pop(event.get('callId'), None)
            return [('violation', reason)] if reason and event.get('status') != 'error' else []
        if kind == 'tool_call':
            tool = str(event.get('tool') or '')
            if self.step:
                args = event.get('input') if isinstance(event.get('input'), dict) else {}
                reason = guard.step_problem(self.step, tool)
                hits = [] if reason else guard.command_hits({}, str(args.get('command') or '')) \
                    if tool in guard.SHELLS else []
                if reason or hits:
                    self.refusing[event.get('callId')] = reason or f'{hits[0][1]} is refused in a routed step'
            if 'hermes' in tool:
                return []  # a Hermes tool: it shows as this model's tool call
            args = event.get('input') if isinstance(event.get('input'), dict) else {}
            return [('thinking', f'→ {tool}{detail(args)}\n')]
        if kind == 'status' and event.get('phase') == 'step_end' and isinstance(event.get('usage'), dict):
            usage = event['usage']
            self.usage['input_tokens'] = int(usage.get('inputTokens') or 0)  # the context of the last step
            self.usage['cache_read_input_tokens'] = int(usage.get('cacheReadTokens') or 0)
            self.usage['cache_creation_input_tokens'] = int(usage.get('cacheWriteTokens') or 0)
            self.usage['output_tokens'] += int(usage.get('outputTokens') or 0)
            return []
        if kind == 'status' and event.get('phase') == 'turn_end':
            reason = event.get('reason') if isinstance(event.get('reason'), dict) else {}
            if reason.get('kind') == 'error':
                error = reason.get('error') if isinstance(reason.get('error'), dict) else {}
                self.failed = str(error.get('message') or error.get('code') or 'error')
            return []
        if kind == 'final':
            reason = event.get('reason') if isinstance(event.get('reason'), dict) else {}
            ok = reason.get('kind') == 'completed'
            text = str(event.get('text') or '') if ok else (self.failed or str(reason.get('kind') or 'error'))
            return [('result', {'ok': ok, 'text': text, 'usage': dict(self.usage)})]
        if kind == 'error':
            return [('result', {'ok': False, 'text': str(event.get('message') or event.get('code') or 'error'),
                                'usage': dict(self.usage)})]
        return []

    def end(self, code):
        return None


class DeepSeekHarness(Runner):
    harness, title, binary = 'deepseek-harness', 'DeepSeek Harness', 'dsh'

    def locate(self):
        return which('dsh', APP_BINARY)

    def ready(self):
        home = dsh_home()
        return bool(self.locate()) and ((home / '.credentials.yaml').exists() or (home / '.env').exists())

    def models(self):
        efforts = own_efforts(self.locate())
        return [{'model': model, 'efforts': efforts, 'default_effort': 'high'} for model in KNOWN_MODELS]

    def find(self, name):
        wanted = re.sub(r'[\s_-]+', '-', name.strip().lower())
        if wanted.startswith('deepseek-'):
            return {'model': wanted, 'efforts': own_efforts(self.locate()), 'default_effort': 'high'}
        return None

    def parser(self, run=None):
        return Stream(run.step if run is not None else None)

    def has_session(self, record):
        return session_dir(Path(record.get('chat_home') or '.') / 'sessions', record.get('session')) is not None

    def adopt(self, session, folder, last_run, chat_home):
        source = Path(str(last_run or '')) / 'sessions'
        if not last_run or session_dir(source, session) is None:
            return False
        shutil.copytree(source, Path(chat_home) / 'sessions', symlinks=True, dirs_exist_ok=True)
        return True

    def step_refusal(self):
        problem = bridge_problem(self.locate())
        return None if problem is None else f'DeepSeek Harness cannot be held to a routed step\'s rules: {problem}'

    def used(self, run):
        """Its session logs name the model and effort of every request (``request/header``, ``request/context``)."""
        found = []
        for path in sorted((Path(run.chat_home) / 'sessions').glob('*/session-*/session.v*.jsonl')):
            effort = None
            try:
                lines = path.read_text(errors='replace').splitlines()
            except OSError:
                continue
            for line in lines:
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                data = record.get('data') if isinstance(record, dict) and isinstance(record.get('data'), dict) else {}
                if isinstance(record, dict) and record.get('type') == 'request/header':
                    effort = ((data.get('header') or {}).get('config') or {}).get('reasoningEffort')
                elif isinstance(record, dict) and record.get('type') == 'request/context' and data.get('model'):
                    found.append((str(data['model']), effort))
        return found

    def _overlay(self, run, root):
        selection = {'provider': INNER_PROVIDER, 'model': run.model}
        if run.effort:
            selection['reasoningEffort'] = run.effort
        rows = [
            {'id': 'agent-default-model', 'name': '@deepseek-ai/dsh-agent-default-model', 'config': selection},
            {'id': 'credentials', 'disabled': False},
            {'id': 'authorization', 'disabled': False},
            {'id': 'deepseek-account', 'disabled': False},
            {'id': 'session-log-deepseek', 'disabled': True},
            {'id': 'session-persistence-jsonl', 'name': '@deepseek-ai/dsh-session-persistence-jsonl',
             'config': {'root': str(root), 'compression': 'none'}},
        ]
        if run.mcp and not run.side:
            rows.append({'insert': [{'id': 'mcp-hermes', 'name': '@deepseek-ai/dsh-mcp-client',
                                     'config': places.dsh_server('hermes', run.mcp)}]})
        if run.hook and not run.side and hooks_installed():
            config = Path(run.run_dir) / 'dsh-hooks.json'
            config.write_text(json.dumps({'hooks': {'PreToolUse': [{'matcher': '*', 'hooks': [
                {'type': 'command', 'command': ' '.join(shlex.quote(str(p)) for p in run.hook),
                 'timeout': int(run.hook_seconds)}]}]}}, indent=2))
            rows.append({'insert': [{'id': 'hooks-claude-code', 'name': '@deepseek-ai/dsh-hooks-claude-code',
                                     'config': {'configPath': str(config), 'projectDir': str(run.folder)}}]})
        if run.step:
            given = {row for power, names in STEP_ROWS.items() if run.step[power] for row in names}
            rows += [{'id': row, 'disabled': True} for row in sorted({r for rs in STEP_ROWS.values() for r in rs} - given)]
        if run.side:
            rows += [{'id': row, 'disabled': True} for row in ('tool-bash', 'tool-web', 'tool-subagent',
                                                               'tool-subagent-fork', 'tool-workflow')]
        return '\n'.join('- ' + json.dumps(row) for row in rows) + '\n'

    def launch(self, run):
        binary = self.binary_of(run)
        root = Path(run.chat_home) / 'sessions' if not run.side else Path(run.run_dir) / 'sessions'
        root.mkdir(parents=True, exist_ok=True)
        overlay = Path(run.run_dir) / 'hub.patch.yml'
        overlay.write_text(self._overlay(run, root))
        env = harness_env(dict(run.env, DSH_PERMISSION_MODE='workspace-write', DSH_TELEMETRY_MODE='DISABLED'))
        text = f'{run.system}\n\n{run.text}' if run.side and run.system else run.text
        argv = [binary, '--profile', 'headless', '--patch', str(overlay), '--json']
        if run.resume and not run.side:
            argv += ['--session-id', run.session]
        return Launch(argv + [text], env, run.folder)

    def after(self, run):
        if run is not None and run.side and run.session:
            self.forget({'session': run.session})

    def forget(self, record):
        """The session's folder goes with the chat's (the engine removes it); its cache entry goes here."""
        session = (record or {}).get('session')
        if re.fullmatch(r'session-[0-9A-Za-z-]{1,64}', str(session or '')):
            (dsh_home() / 'storages' / 'session_projcache' / 'sessions' / f'{session}.json').unlink(missing_ok=True)


RUNNER = DeepSeekHarness()
